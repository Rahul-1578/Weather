"""
Unit tests - koi real internet call nahi hoti (requests.get mock hota hai).

Run:
    python -m unittest discover -s tests -v
    # ya agar pytest install hai:
    pytest -v
"""

import contextlib
import importlib.util
import io
import os
import math
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ["RATE_LIMIT"] = "0"  # the tests make many requests; one test switches the limiter on

import requests  # noqa: E402

import weather_app  # noqa: E402
import accounts  # noqa: E402
import ask  # noqa: E402
import aqi_forecast  # noqa: E402
import farm  # noqa: E402
import hazards  # noqa: E402
import marine  # noqa: E402
import ml_predict  # noqa: E402
import nowcast  # noqa: E402
import outlook  # noqa: E402
import push_service  # noqa: E402
import route  # noqa: E402
import telegram_bot  # noqa: E402
import sync_db  # noqa: E402
import trip  # noqa: E402
import wind  # noqa: E402
import weather_core as core  # noqa: E402

try:
    from matplotlib.figure import Figure
except ImportError:  # pragma: no cover
    Figure = None

try:
    import web_app
except ImportError:  # Flask installed nahi
    web_app = None


# --------------------------------------------------------------------------
# fake API
# --------------------------------------------------------------------------
HOURS = [f"2026-11-{18 + i // 24}T{i % 24:02d}:00" for i in range(72)]

CITIES = {
    "bhubaneswar": ("Bhubaneswar", "Odisha", "India", 20.27, 85.84, 29.1, 132),
    "delhi": ("Delhi", "Delhi", "India", 28.65, 77.23, 24.0, 210),
    "mumbai": ("Mumbai", "Maharashtra", "India", 19.07, 72.88, 31.5, 60),
}


def forecast_json(temp=29.1):
    return {
        "current": {"time": "2026-11-18T14:15", "temperature_2m": temp, "relative_humidity_2m": 55,
                    "apparent_temperature": temp + 2, "precipitation": 0.0, "weather_code": 2,
                    "surface_pressure": 1011.2, "wind_speed_10m": 9.4, "wind_direction_10m": 200, "is_day": 1},
        "hourly": {"time": HOURS,
                   "temperature_2m": [round(temp - 3 + 5 * math.sin((i - 8) / 24 * 2 * math.pi), 1) for i in range(72)],
                   "precipitation_probability": [None if i == 20 else (i * 7) % 90 for i in range(72)],
                   "weather_code": [2] * 72},
        "daily": {"time": ["2026-11-18", "2026-11-19"], "weather_code": [2, 61],
                  "temperature_2m_max": [temp + 1, temp - 1], "temperature_2m_min": [temp - 9, temp - 10],
                  "precipitation_probability_max": [10, 70], "uv_index_max": [6.4, None],
                  "sunrise": ["2026-11-18T06:00", "2026-11-19T06:01"],
                  "sunset": ["2026-11-18T17:20", "2026-11-19T17:19"]},
    }


class FakeAPI:
    """requests.get ki jagah. calls me har URL type ka count rehta hai."""

    def __init__(self):
        self.calls = {"geo": 0, "forecast": 0, "aq": 0, "ip": 0}
        self.fail_all = False       # connection error
        self.fail_aq = False
        self.ip_primary_fails = False

    def _response(self, payload):
        r = Mock()
        r.raise_for_status = lambda: None
        r.json = lambda: payload
        return r

    def __call__(self, url, params=None, timeout=None):
        if self.fail_all:
            raise requests.exceptions.ConnectionError()
        if "geocoding" in url:
            self.calls["geo"] += 1
            key = params["name"].lower()
            if key not in CITIES:
                return self._response({})  # koi result nahi
            name, region, country, lat, lon, _, _ = CITIES[key]
            return self._response({"results": [{"name": name, "admin1": region, "country": country,
                                                "latitude": lat, "longitude": lon}]})
        if "air-quality" in url:
            self.calls["aq"] += 1
            if self.fail_aq:
                raise requests.exceptions.Timeout()
            aqi = next(v[6] for v in CITIES.values() if abs(v[3] - params["latitude"]) < 0.01)
            return self._response({"current": {"us_aqi": aqi, "pm2_5": 48.2, "pm10": 90.1,
                                               "nitrogen_dioxide": 20.5, "ozone": 55.0}})
        if "open-meteo.com/v1/forecast" in url and params.get("past_days"):
            self.calls["yday"] = self.calls.get("yday", 0) + 1
            return self._response({"hourly": {"time": [], "temperature_2m": []},
                                   "daily": {"temperature_2m_max": [30], "temperature_2m_min": [20]}})
        if "open-meteo.com/v1/forecast" in url:
            self.calls["forecast"] += 1
            temp = next(v[5] for v in CITIES.values() if abs(v[3] - params["latitude"]) < 0.01)
            return self._response(forecast_json(temp))
        if "ipwho.is" in url or "ipapi.co" in url:
            self.calls["ip"] += 1
            if "ipwho.is" in url:
                if self.ip_primary_fails:
                    return self._response({"success": False})
                return self._response({"success": True, "city": "Bhubaneswar", "region": "Odisha",
                                       "country": "India", "latitude": 20.27, "longitude": 85.84})
            return self._response({"city": "Delhi", "region": "Delhi", "country_name": "India",
                                   "latitude": 28.65, "longitude": 77.23})
        raise AssertionError(f"unexpected URL {url}")


class BaseCase(unittest.TestCase):
    """Har test ko apni temp JSON files aur fake API milti hai."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        for name, filename in (("DATA_FILE", "data.json"), ("CACHE_FILE", "cache.json")):
            p = patch.object(core, name, self.tmp / filename)
            p.start()
            self.addCleanup(p.stop)
        self.api = FakeAPI()
        p = patch("weather_core.requests.get", self.api)
        p.start()
        self.addCleanup(p.stop)


# --------------------------------------------------------------------------
class TestHelpers(unittest.TestCase):
    def test_compass(self):
        self.assertEqual(core.compass(0), "N")
        self.assertEqual(core.compass(90), "E")
        self.assertEqual(core.compass(200), "SSW")
        self.assertEqual(core.compass(359), "N")

    def test_aqi_level_boundaries(self):
        self.assertEqual(core.aqi_level(50)[1], "Good")
        self.assertEqual(core.aqi_level(51)[1], "Moderate")
        self.assertEqual(core.aqi_level(201)[1], "Very unhealthy")
        self.assertEqual(core.aqi_level(999)[1], "Hazardous")

    def test_uv_info(self):
        self.assertIsNone(core.uv_info(None))
        self.assertEqual(core.uv_info(2)["label"], "Low")
        self.assertEqual(core.uv_info(6.4)["label"], "High")
        self.assertEqual(core.uv_info(12)["label"], "Extreme")

    def test_text_color_for(self):
        self.assertEqual(core.text_color_for("#ffffff"), "#111111")
        self.assertEqual(core.text_color_for("#7b1f1f"), "#ffffff")

    def test_place_labels(self):
        p = {"name": "Pune", "region": "MH", "country": "India", "lat": 1, "lon": 2}
        self.assertEqual(core.place_title(p), "Pune, MH, India")
        self.assertEqual(core.place_short(p), "Pune, India")
        self.assertEqual(core.place_short({"name": "X", "lat": 0, "lon": 0}), "X")


class TestApiLayer(BaseCase):
    def test_get_json_error_kinds(self):
        cases = [
            (requests.exceptions.Timeout(), "network"),
            (requests.exceptions.ConnectionError(), "network"),
            (requests.exceptions.HTTPError("500"), "api"),
        ]
        for exc, kind in cases:
            with patch("weather_core.requests.get", side_effect=exc):
                with self.assertRaises(core.WeatherError) as ctx:
                    core.get_json("http://x", {})
                self.assertEqual(ctx.exception.kind, kind)

    def test_get_json_invalid_json(self):
        bad = Mock()
        bad.raise_for_status = lambda: None
        bad.json = Mock(side_effect=ValueError("bad"))
        with patch("weather_core.requests.get", return_value=bad):
            with self.assertRaises(core.WeatherError) as ctx:
                core.get_json("http://x", {})
        self.assertEqual(ctx.exception.kind, "api")

    def test_geocode_found(self):
        place = core.geocode("Bhubaneswar")
        self.assertEqual(place["name"], "Bhubaneswar")
        self.assertAlmostEqual(place["lat"], 20.27)

    def test_geocode_not_found_and_empty(self):
        with self.assertRaises(core.WeatherError) as ctx:
            core.geocode("Atlantis")
        self.assertEqual(ctx.exception.kind, "not_found")
        with self.assertRaises(core.WeatherError) as ctx:
            core.geocode("   ")
        self.assertEqual(ctx.exception.kind, "input")

    def test_geocode_offline_uses_cached_place(self):
        core.geocode("Delhi")             # cache me save
        self.api.fail_all = True
        self.assertEqual(core.geocode("delhi")["name"], "Delhi")
        with self.assertRaises(core.WeatherError):
            core.geocode("Mumbai")        # kabhi search nahi hui

    def test_air_quality_failure_returns_none(self):
        self.api.fail_aq = True
        self.assertIsNone(core.fetch_air_quality(20.27, 85.84))

    def test_air_quality_null_value_returns_none(self):
        with patch("weather_core.get_json", return_value={"current": {"us_aqi": None}}):
            self.assertIsNone(core.fetch_air_quality(1, 1))

    def test_air_quality_ok(self):
        aq = core.fetch_air_quality(20.27, 85.84)
        self.assertEqual(aq["aqi"], 132)
        self.assertEqual(aq["label"], "Unhealthy for sensitive groups")
        self.assertIn("text_color", aq)

    def test_detect_location_primary(self):
        self.assertEqual(core.detect_location()["name"], "Bhubaneswar")

    def test_detect_location_fallback(self):
        self.api.ip_primary_fails = True
        place = core.detect_location()
        self.assertEqual(place["name"], "Delhi")
        self.assertEqual(place["country"], "India")
        self.assertEqual(self.api.calls["ip"], 2)

    def test_detect_location_all_fail(self):
        self.api.fail_all = True
        with self.assertRaises(core.WeatherError):
            core.detect_location()


class TestReport(BaseCase):
    def test_build_hourly_starts_at_current_hour(self):
        hourly = core.build_hourly(forecast_json())
        self.assertEqual(len(hourly), 24)
        self.assertEqual(hourly[0]["label"], "14:00")

    def test_build_hourly_none_rain_becomes_zero(self):
        raw = forecast_json()
        raw["current"]["time"] = "2026-11-18T20:00"
        self.assertEqual(core.build_hourly(raw)[0]["rain"], 0)

    def test_build_report_fields(self):
        place = core.geocode("Bhubaneswar")
        report = core.get_report_for_place(place, use_cache=False)
        self.assertEqual(report["title"], "Bhubaneswar, Odisha, India")
        self.assertEqual(report["current"]["wind_dir"], "SSW")
        self.assertEqual(report["days"][0]["uv"], 6.4)
        self.assertEqual(report["days"][1]["uv"], "-")      # None -> "-"
        self.assertEqual(report["uv"]["label"], "High")
        self.assertEqual(report["aqi"]["aqi"], 132)
        self.assertFalse(report["offline"])

    def test_report_survives_aqi_failure(self):
        self.api.fail_aq = True
        report = core.get_report("Bhubaneswar", use_cache=False)
        self.assertIsNone(report["aqi"])

    def test_imperial_units(self):
        report = core.get_report("Bhubaneswar", "imperial", use_cache=False)
        self.assertEqual(report["units"]["temp"], "°F")


class TestCache(BaseCase):
    def test_fresh_cache_skips_network(self):
        core.get_report("Bhubaneswar")
        calls = dict(self.api.calls)
        report = core.get_report("Bhubaneswar")
        self.assertTrue(report["cached"])
        self.assertFalse(report["offline"])
        self.assertEqual(self.api.calls["forecast"], calls["forecast"])

    def test_force_refetches(self):
        core.get_report("Bhubaneswar")
        core.get_report("Bhubaneswar", force=True)
        self.assertEqual(self.api.calls["forecast"], 2)

    def test_expired_cache_refetches(self):
        core.get_report("Bhubaneswar")
        later = core.time.time() + core.CACHE_TTL + 5
        with patch.object(core.time, "time", return_value=later):
            core.get_report("Bhubaneswar")
        self.assertEqual(self.api.calls["forecast"], 2)

    def test_offline_falls_back_to_cache(self):
        core.get_report("Bhubaneswar")
        self.api.fail_all = True
        report = core.get_report("Bhubaneswar", force=True)
        self.assertTrue(report["offline"])
        self.assertTrue(report["cached"])
        self.assertEqual(report["title"], "Bhubaneswar, Odisha, India")

    def test_offline_without_cache_raises(self):
        place = {"name": "X", "region": "", "country": "", "lat": 1.0, "lon": 1.0}
        self.api.fail_all = True
        with self.assertRaises(core.WeatherError):
            core.get_report_for_place(place)

    def test_use_cache_false_writes_nothing(self):
        core.get_report("Bhubaneswar", use_cache=False)
        self.assertFalse(core.CACHE_FILE.exists())

    def test_corrupt_cache_file_is_ignored(self):
        core.CACHE_FILE.write_text("{not json", encoding="utf-8")
        report = core.get_report("Bhubaneswar")
        self.assertFalse(report["cached"])

    def test_cache_prunes_to_max(self):
        base = core.get_report("Bhubaneswar", use_cache=False)
        for i in range(core.MAX_CACHE + 5):
            r = dict(base)
            r["fetched_at"] = 1000 + i
            core._cache_put_report(f"k{i}", r)
        self.assertEqual(len(core.load_cache()["reports"]), core.MAX_CACHE)


class TestStore(BaseCase):
    def place(self, n):
        return {"name": f"C{n}", "region": "", "country": "", "lat": float(n), "lon": float(n)}

    def test_defaults_when_no_file(self):
        d = core.load_data()
        self.assertEqual(d, {"favorites": [], "history": [], "units": "metric", "theme": "light"})

    def test_favorite_toggle(self):
        d = core.load_data()
        self.assertTrue(core.toggle_favorite(d, self.place(1)))
        self.assertTrue(core.is_favorite(d, self.place(1)))
        self.assertFalse(core.toggle_favorite(d, self.place(1)))
        self.assertEqual(d["favorites"], [])

    def test_history_dedupe_and_limit(self):
        d = core.load_data()
        for i in range(12):
            core.add_history(d, self.place(i))
        core.add_history(d, self.place(5))
        self.assertEqual(len(d["history"]), core.MAX_HISTORY)
        self.assertEqual(d["history"][0]["name"], "C5")
        self.assertEqual([p["name"] for p in d["history"]].count("C5"), 1)

    def test_save_and_reload(self):
        d = core.load_data()
        core.toggle_favorite(d, self.place(3))
        d["theme"], d["units"] = "dark", "imperial"
        core.save_data(d)
        again = core.load_data()
        self.assertEqual(again["favorites"][0]["name"], "C3")
        self.assertEqual((again["theme"], again["units"]), ("dark", "imperial"))

    def test_corrupt_and_invalid_data(self):
        core.DATA_FILE.write_text("{broken", encoding="utf-8")
        self.assertEqual(core.load_data()["history"], [])
        core.DATA_FILE.write_text('{"favorites": [1, {"name": "A"}], "theme": "neon", "units": "x"}', encoding="utf-8")
        d = core.load_data()
        self.assertEqual((d["favorites"], d["theme"], d["units"]), ([], "light", "metric"))


class TestCompare(BaseCase):
    def test_compare_rows_and_summary(self):
        reports, errors = core.compare_cities(["Bhubaneswar", "Delhi", "Mumbai"], use_cache=False)
        self.assertEqual(errors, [])
        self.assertEqual([r["place"]["name"] for r in reports], ["Bhubaneswar", "Delhi", "Mumbai"])
        rows = core.comparison_rows(reports)
        self.assertEqual(list(rows[0].keys()), core.COMPARE_COLUMNS)
        self.assertEqual(rows[1]["AQI"], "210 (Very unhealthy)")
        summary = core.comparison_summary(reports)
        self.assertIn("Sabse garam: Mumbai", summary)
        self.assertIn("Sabse thanda: Delhi", summary)
        self.assertIn("Sabse saaf hawa: Mumbai", summary)

    def test_partial_failure(self):
        reports, errors = core.compare_cities(["Delhi", "Atlantis", "Mumbai"], use_cache=False)
        self.assertEqual(len(reports), 2)
        self.assertEqual(errors[0][0], "Atlantis")

    def test_input_validation(self):
        for names in (["Delhi"], ["Delhi", "delhi", " "], []):
            with self.assertRaises(core.WeatherError) as ctx:
                core.compare_cities(names)
            self.assertEqual(ctx.exception.kind, "input")
        with self.assertRaises(core.WeatherError):
            core.compare_cities([f"C{i}" for i in range(core.MAX_COMPARE + 1)])

    def test_all_fail_raises(self):
        with self.assertRaises(core.WeatherError):
            core.compare_cities(["Nowhere1", "Nowhere2"], use_cache=False)

    def test_summary_needs_two(self):
        self.assertEqual(core.comparison_summary([]), "")


@unittest.skipIf(Figure is None, "matplotlib installed nahi")
class TestCharts(BaseCase):
    def test_charts_render_in_both_themes(self):
        reports, _ = core.compare_cities(["Delhi", "Mumbai"], use_cache=False)
        for theme in ("light", "dark"):
            fig = Figure(figsize=(6, 3))
            core.draw_chart(fig, reports[0], theme)
            self.assertEqual(len(fig.axes), 2)     # temperature + rain axes
            fig2 = Figure(figsize=(6, 3))
            core.draw_compare_chart(fig2, reports, theme)
            self.assertEqual(len(fig2.axes[0].lines), 2)

    def test_empty_inputs_do_not_crash(self):
        fig = Figure()
        core.draw_compare_chart(fig, [], "dark")
        report = core.get_report("Delhi", use_cache=False)
        report["hourly"] = []
        core.draw_chart(fig, report)

    def test_hourly_summary(self):
        report = core.get_report("Delhi", use_cache=False)
        text = core.hourly_summary(report)
        self.assertTrue(text.startswith("High "))
        self.assertIn("Low ", text)


class TestCLI(BaseCase):
    def capture(self, fn, *args):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            fn(*args)
        return buf.getvalue()

    def test_print_report(self):
        out = self.capture(weather_app.print_report, core.get_report("Bhubaneswar", use_cache=False))
        for text in ("Bhubaneswar, Odisha, India", "AQI 132", "UV (max)", "7-Day Forecast", "Next 24 hours"):
            self.assertIn(text, out)

    def test_print_report_offline_banner(self):
        core.get_report("Bhubaneswar")
        self.api.fail_all = True
        out = self.capture(weather_app.print_report, core.get_report("Bhubaneswar", force=True))
        self.assertIn("[OFFLINE]", out)

    def test_print_comparison(self):
        reports, errors = core.compare_cities(["Delhi", "Mumbai", "Atlantis"], use_cache=False)
        out = self.capture(weather_app.print_comparison, reports, errors)
        self.assertIn("Delhi", out)
        self.assertIn("[!] Atlantis", out)


@unittest.skipIf(web_app is None, "Flask installed nahi")
class TestWeb(BaseCase):
    def setUp(self):
        super().setUp()
        web_app._mem.clear()
        self.client = web_app.app.test_client()

    def test_index_page(self):
        res = self.client.get("/")
        self.assertEqual(res.status_code, 200)
        self.assertIn(b"Weather Forecast", res.data)

    def test_api_weather_by_city(self):
        res = self.client.get("/api/weather?city=Bhubaneswar&units=imperial")
        data = res.get_json()
        self.assertEqual(res.status_code, 200)
        self.assertEqual(data["title"], "Bhubaneswar, Odisha, India")
        self.assertEqual(data["units"]["temp"], "°F")
        self.assertTrue(data["hourly_summary"].startswith("High"))

    def test_api_weather_by_coordinates(self):
        res = self.client.get("/api/weather?lat=28.65&lon=77.23&name=Home")
        self.assertEqual(res.get_json()["place"]["name"], "Home")

    def test_api_errors(self):
        self.assertEqual(self.client.get("/api/weather?city=Atlantis").status_code, 404)
        self.assertEqual(self.client.get("/api/weather?city=").status_code, 400)
        self.assertEqual(self.client.get("/api/weather?lat=abc&lon=1").status_code, 400)
        self.assertEqual(self.client.get("/api/weather?lat=95&lon=1").status_code, 400)
        self.api.fail_all = True
        self.assertEqual(self.client.get("/api/weather?city=Delhi").status_code, 502)

    def test_memory_cache_avoids_second_api_call(self):
        self.client.get("/api/weather?city=Delhi")
        self.client.get("/api/weather?city=Delhi")
        self.assertEqual(self.api.calls["forecast"], 1)

    def test_api_compare(self):
        res = self.client.get("/api/compare?cities=Delhi,Mumbai,Atlantis")
        data = res.get_json()
        self.assertEqual(len(data["rows"]), 2)
        self.assertEqual(data["errors"][0]["city"], "Atlantis")
        self.assertEqual(self.client.get("/api/compare?cities=Delhi").status_code, 400)

    @unittest.skipIf(Figure is None, "matplotlib installed nahi")
    def test_chart_endpoints_return_png(self):
        for url in ("/chart/hourly.png?city=Delhi&theme=dark", "/chart/compare.png?cities=Delhi,Mumbai"):
            res = self.client.get(url)
            self.assertEqual(res.status_code, 200)
            self.assertEqual(res.mimetype, "image/png")
            self.assertTrue(res.data.startswith(b"\x89PNG"))


class TestSuggestAndSummary(BaseCase):
    def test_suggest_places(self):
        self.assertEqual(core.suggest_places("D"), [])
        self.assertEqual(core.suggest_places("Delhi")[0]["name"], "Delhi")
        self.api.fail_all = True
        self.assertEqual(core.suggest_places("Delhi"), [])

    def test_summary_tips(self):
        report = core.get_report("Delhi", use_cache=False)       # rain later, UV 6.4, AQI 210
        s = core.summary_tips(report)
        self.assertIn("Rain is likely around 9 PM.", s["headline"])
        self.assertEqual(len(s["tips"]), 3)
        calm = dict(report, hourly=[dict(h, rain=0) for h in report["hourly"]], uv=None, aqi=None)
        self.assertIn("No rain expected", core.summary_tips(calm)["headline"])
        self.assertIn("comfortable", core.summary_tips(calm)["tips"][0])


class TestYesterday(BaseCase):
    def test_fetch_yesterday(self):
        times = [f"2026-11-{17 + i // 24}T{i % 24:02d}:00" for i in range(48)]
        payload = {"hourly": {"time": times, "temperature_2m": list(range(48))},
                   "daily": {"temperature_2m_max": [30], "temperature_2m_min": [20]}}
        with patch("weather_core.get_json", return_value=payload):
            y = core.fetch_yesterday(1, 1, "metric", "2026-11-18T14:15")
        self.assertEqual((y["temp"], y["delta"], y["tmax"], y["tmin"]), (14, 24, 30, 20))

    def test_fetch_yesterday_failure_is_none(self):
        with patch("weather_core.get_json", side_effect=core.WeatherError("x")):
            self.assertIsNone(core.fetch_yesterday(1, 1, "metric", "2026-11-18T14:15"))
        self.assertIsNone(core.get_report("Delhi", use_cache=False)["yesterday"])  # fake API has no past hours


@unittest.skipIf(web_app is None, "Flask installed nahi")
class TestWebPwa(BaseCase):
    def setUp(self):
        super().setUp()
        web_app._mem.clear()
        self.client = web_app.app.test_client()

    def test_suggest_endpoint(self):
        self.assertEqual(len(self.client.get("/api/suggest?q=Delhi").get_json()), 1)
        self.assertEqual(self.client.get("/api/suggest?q=x").get_json(), [])

    def test_weather_includes_summary(self):
        data = self.client.get("/api/weather?city=Delhi").get_json()
        self.assertIn("headline", data["summary"])

    def test_pwa_files(self):
        sw = self.client.get("/sw.js")
        self.assertEqual(sw.status_code, 200)
        self.assertIn("javascript", sw.mimetype)
        manifest = self.client.get("/manifest.webmanifest")
        self.assertEqual(manifest.get_json()["display"], "standalone")
        self.assertEqual([s["url"] for s in manifest.get_json()["shortcuts"]], ["/?tab=cities", "/?tab=radar", "/?tab=compare"])
        self.assertTrue(self.client.get("/healthz").get_json()["ok"])


def daily_payload(n=62):
    wave = [math.sin(i / 5) for i in range(n)]
    return {"daily": {"time": [f"d{i}" for i in range(n)],
                      "temperature_2m_max": [30 + 3 * w for w in wave], "temperature_2m_min": [20 + 3 * w for w in wave]}}


def outlook_fake(url, params=None, timeout=None):
    if "archive" in url:
        d0, d1 = date.fromisoformat(params["start_date"]), date.fromisoformat(params["end_date"])
        days = [d0 + timedelta(i) for i in range((d1 - d0).days + 1)]
        hi = [25 + 5 * math.sin(2 * math.pi * d.timetuple().tm_yday / 365) for d in days]
        return {"daily": {"time": [d.isoformat() for d in days], "temperature_2m_max": hi,
                          "temperature_2m_min": [h - 10 for h in hi],
                          "precipitation_sum": [2.0 if d.day % 2 else 0.0 for d in days]}}
    days = [date(2026, 11, 6) + timedelta(i) for i in range(30)]  # 14 past days + 16 forecast days
    return {"daily": {"time": [d.isoformat() for d in days], "temperature_2m_max": [30.0] * 30,
                      "temperature_2m_min": [20.0] * 30, "precipitation_probability_max": [40] * 30}}


class TestOutlook(BaseCase):
    def test_outlook_30(self):
        with patch("weather_core.get_json", side_effect=outlook_fake):
            r = outlook.outlook_30(1, 1)
        self.assertEqual(len(r["days"]), 30)
        self.assertEqual([x["source"] for x in r["days"]].count("forecast"), 16)
        self.assertEqual(r["days"][0]["date"], "2026-11-20")
        self.assertEqual(r["days"][16]["source"], "estimate")
        self.assertEqual(len(r["weeks"]), 5)
        self.assertGreater(r["anomaly"], 0)  # 30 degrees is far above the fake November normal

    def test_outlook_needs_full_forecast(self):
        with patch("weather_core.get_json", return_value={"daily": {"time": ["2026-11-20"]}}), self.assertRaises(core.WeatherError):
            outlook.outlook_30(1, 1)


def farm_payload(wet_first=3, rain_mm=0.0, soil=0.12, et=5.0):
    base = date(2026, 11, 18)
    times = [f"{(base + timedelta(days=(14 + i) // 24)).isoformat()}T{(14 + i) % 24:02d}:00" for i in range(48)]
    return {"hourly": {"time": times, "temperature_2m": [28.0] * 48, "relative_humidity_2m": [60] * 48, "wind_speed_10m": [8.0] * 48,
                       "precipitation_probability": [0] * 48, "precipitation": [1.0 if i < wet_first else rain_mm for i in range(48)],
                       "soil_moisture_3_to_9cm": [soil] * 48, "soil_moisture_9_to_27cm": [soil] * 48},
            "daily": {"precipitation_sum": [0.0] * 7, "et0_fao_evapotranspiration": [et] * 7, "temperature_2m_max": [39.0] * 7}}


GOOD_ENV = {"GOOGLE_CLIENT_ID": "cid", "SECRET_KEY": "k", "SMTP_HOST": "h", "SMTP_USER": "u", "SMTP_PASSWORD": "p", "SMTP_FROM": "me@example.com"}


class TestNormalsAndMapLayers(BaseCase):
    def test_normal_today_and_records(self):
        doy = date.today().timetuple().tm_yday
        spike = {}

        def fake(url, params=None, timeout=None):
            d0, d1 = date.fromisoformat(params["start_date"]), date.fromisoformat(params["end_date"])
            hot, cold = d0.year + 2, d0.year + 4
            spike.update(hot=hot, cold=cold)
            days = [d0 + timedelta(i) for i in range((d1 - d0).days + 1)]
            on = lambda d, year: d.year == year and d.timetuple().tm_yday == doy
            return {"daily": {"time": [d.isoformat() for d in days], "temperature_2m_max": [41.0 if on(d, hot) else 30.0 for d in days],
                              "temperature_2m_min": [2.0 if on(d, cold) else 20.0 for d in days]}}
        with patch("weather_core.get_json", side_effect=fake):
            r = outlook.normal_today(1, 1)
        self.assertEqual((r["record_high"], r["record_low"]), ({"value": 41.0, "year": spike["hot"]}, {"value": 2.0, "year": spike["cold"]}))
        self.assertTrue(30 < r["normal_high"] < 31 and 8 <= r["years"] <= 11)
        with patch("weather_core.get_json", return_value={"daily": {"time": ["2020-01-01"], "temperature_2m_max": [1], "temperature_2m_min": [0]}}), \
                self.assertRaises(core.WeatherError):
            outlook.normal_today(1, 1)

    def test_scalar_grid_and_endpoint(self):
        items = [{"current": {"temperature_2m": 31.234}}] * 95 + [{"current": {}}]
        with patch("weather_core.get_json", return_value=items):
            g = wind.get_scalar_grid(10, 70, 30, 90, "temperature")
        self.assertEqual((len(g["values"]), g["values"][0], g["values"][-1]), (96, 31.2, None))
        with self.assertRaises(core.WeatherError):
            wind.get_scalar_grid(10, 70, 30, 90, "snow")
        if web_app is not None:
            web_app._mem.clear()
            client = web_app.app.test_client()
            with patch("weather_core.get_json", return_value=items):
                self.assertEqual(len(client.get("/api/grid?south=10&west=70&north=30&east=90&kind=cloud").get_json()["values"]), 96)
            self.assertEqual(client.get("/api/grid?south=10&west=70&north=30&east=90&kind=snow").status_code, 400)


class TestHazardsHeatAndAi(BaseCase):
    def test_hazards(self):
        near = {"properties": {"eventtype": "TC", "name": "Cyclone Test", "alertlevel": "Orange", "country": "India",
                               "severitydata": {"severitytext": "Max wind 120 km/h"}, "url": {"report": "https://www.gdacs.org/r"}},
                "geometry": {"coordinates": [85.9, 19.9]}}
        far = {"properties": {"eventtype": "FL", "alertlevel": "Green"}, "geometry": {"coordinates": [10.0, 50.0]}}
        polygon = {"properties": {"eventtype": "TC", "alertlevel": "Red"}, "geometry": {"coordinates": [[[1, 2]], [[3, 4]]]}}
        quake = {"properties": {"mag": 4.1, "place": "Bay of Bengal", "time": 1700000000000, "url": "javascript:alert(1)"}, "geometry": {"coordinates": [86.0, 20.0, 10]}}
        flood = {"daily": {"time": ["d1", "d2", "d3"], "river_discharge": [100.0, 400.0, 250.0], "river_discharge_mean": [100.0] * 3}}

        def fake(url, params=None, timeout=None):
            return {"features": [near, far, polygon]} if "gdacs" in url else {"features": [quake]} if "usgs" in url else flood
        with patch("weather_core.get_json", side_effect=fake):
            h = hazards.get_hazards(20.27, 85.84)
        self.assertEqual([(e["type"], e["level"]) for e in h["events"]], [("Tropical cyclone", "orange")])
        self.assertLess(h["events"][0]["km"], 100)
        self.assertEqual((h["quakes"][0]["mag"], h["quakes"][0]["url"]), (4.1, ""))  # unsafe links are dropped
        self.assertEqual((h["river"]["level"], h["river"]["rising"]), ("high", True))
        with patch("weather_core.get_json", side_effect=core.WeatherError("404")):
            self.assertEqual(hazards.get_hazards(1, 1)["events"], [])  # quiet window: GDACS answers 404

    def test_wet_bulb_and_alert(self):
        self.assertEqual(round(core.wet_bulb(20, 50), 1), 13.7)  # Stull's published example
        r = core.get_report("Delhi", use_cache=False)
        r["current"] = dict(r["current"], temp=36.0, humidity=80)
        self.assertIn("Dangerous heat and humidity", [a["title"] for a in core.weather_alerts(r)])

    def test_ask_uses_claude_only_with_a_key_and_falls_back(self):
        r = core.get_report("Delhi", use_cache=False)
        reply = Mock()
        reply.raise_for_status = lambda: None
        reply.json = lambda: {"content": [{"type": "text", "text": "Yes, carry an umbrella."}]}
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "k"}), patch("ask.requests.post", return_value=reply) as post:
            self.assertEqual(ask.answer_smart("Will it rain?", r), ("Yes, carry an umbrella.", "ai"))
        self.assertEqual(post.call_args.kwargs["headers"]["x-api-key"], "k")
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": "k"}), patch("ask.requests.post", side_effect=Exception("down")):
            self.assertEqual(ask.answer_smart("Will it rain tomorrow?", r)[1], "rules")
        with patch.dict(os.environ, {"ANTHROPIC_API_KEY": ""}):
            self.assertEqual(ask.answer_smart("Will it rain tomorrow?", r)[1], "rules")


class TestRealAppFeatures(BaseCase):
    def setUp(self):
        super().setUp()
        p = patch.object(sync_db, "DB_FILE", self.tmp / "sync.db")
        p.start()
        self.addCleanup(p.stop)

    def test_ask_understands_english_hindi_and_sports(self):
        r = core.get_report("Delhi", use_cache=False)
        for q in ("Will it rain tomorrow?", "kal baarish hogi", "कल बारिश"):
            self.assertIn("Tomorrow in Delhi: 70%", ask.answer(q, r))
        self.assertTrue(ask.answer("Can I go running?", r).startswith("Running in Delhi:"))
        self.assertTrue(ask.answer("is there a cricket match chance", r).startswith("Outdoor plans in Delhi:"))
        self.assertIn("sunrise 06:00", ask.answer("when is sunrise", r))
        self.assertIn("Feels like", ask.answer("what should I wear", r))
        self.assertIn("Try asking", ask.answer("hmm", r))

    def test_route_weather(self):
        times = [f"2026-11-{18 + (14 + i) // 24}T{(14 + i) % 24:02d}:00" for i in range(24)]
        stop = lambda rain: {"hourly": {"time": times, "temperature_2m": [30.0] * 24, "precipitation_probability": [rain] * 24, "weather_code": [0] * 24}}
        origin, dest = {"name": "Bhubaneswar", "lat": 20.27, "lon": 85.84}, {"name": "Puri", "lat": 19.81, "lon": 85.83}
        with patch("weather_core.get_json", return_value=[stop(0), stop(0), stop(80), stop(0), stop(0)]):
            r = route.route_weather(origin, dest)
        self.assertEqual((len(r["stops"]), r["stops"][0]["km"]), (5, 0))
        self.assertIn("Rain is likely near km", r["headline"])
        with self.assertRaises(core.WeatherError):
            route.route_weather(origin, origin)

    def test_telegram_commands(self):
        geo, rep = (lambda c: core.geocode(c, use_cache=False)), (lambda p: core.get_report("Delhi", use_cache=False))
        say = lambda text: telegram_bot.handle(7, text, geocode=geo, get_report=rep)
        self.assertIn("First choose a city", say("/weather"))
        self.assertIn("Saved Delhi", say("/city Delhi"))
        self.assertIn("Delhi", say("/weather"))
        self.assertIn("Tomorrow in Delhi", say("/ask will it rain tomorrow"))
        self.assertIn("off", say("/daily off"))
        self.assertEqual(telegram_bot._row(7)["daily"], 0)
        self.assertTrue(say("/start").startswith("Hi!"))
        self.assertIn("didn", say("blah"))

    def test_push_notification_preferences(self):
        sub = {"endpoint": "https://push.example/p", "keys": {}}
        place = {"name": "Delhi", "lat": 28.65, "lon": 77.23}
        wet = lambda p, u: dict(core.get_report("Delhi", use_cache=False), hourly=[dict(h, rain=90) for h in core.get_report("Delhi", use_cache=False)["hourly"]])
        titles = lambda: [t for t in sent]
        sent = []
        push_service.subscribe(sub, place, "metric", prefs={"rain": False, "daily_hour": 13})  # no rain alerts, morning summary at 13:00
        push_service.run_once(get_report=wet, sender=lambda s, payload: sent.append(payload["title"]))
        self.assertEqual(len(sent), 1)
        self.assertIn("Today in Delhi", sent[0])
        push_service.subscribe(sub, place, "metric", prefs={"quiet_start": 12, "quiet_end": 16, "daily": False})  # 14:00 is quiet
        sent.clear()
        with push_service.closing(push_service._conn()) as con, con:
            con.execute("UPDATE push_subs SET last_rain = '', last_daily = ''")
        push_service.run_once(get_report=wet, sender=lambda s, payload: sent.append(payload["title"]))
        self.assertEqual(titles(), [])
        self.assertEqual(push_service.clean_prefs({"rain": 1, "quiet_start": 30, "daily_hour": True, "junk": 1}), {"rain": True})


class TestAccounts(BaseCase):
    def setUp(self):
        super().setUp()
        for p in (patch.object(sync_db, "DB_FILE", self.tmp / "sync.db"), patch.dict(os.environ, GOOD_ENV)):
            p.start()
            self.addCleanup(p.stop)

    def token_reply(self, **over):
        data = {"aud": "cid", "sub": "123", "iss": "accounts.google.com", "email_verified": "true", "email": "a@b.com", "name": "Asha"}
        return Mock(status_code=200, json=lambda: dict(data, **over))

    def test_verify_google(self):
        with patch("accounts.requests.get", return_value=self.token_reply()):
            self.assertEqual(accounts.verify_google("t")["email"], "a@b.com")
        for bad in ({"aud": "other"}, {"email_verified": "false"}, {"iss": "evil.com"}, {"sub": ""}):
            with patch("accounts.requests.get", return_value=self.token_reply(**bad)), self.assertRaises(ValueError):
                accounts.verify_google("t")
        with patch.dict(os.environ, {"SECRET_KEY": ""}), self.assertRaises(ValueError):
            accounts.verify_google("t")  # no fixed SECRET_KEY: sign-in stays off

    def test_sync_code_is_valid_and_stable(self):
        self.assertTrue(sync_db.CODE_RE.match(accounts.sync_code("123")))
        self.assertEqual(accounts.sync_code("123"), accounts.sync_code("123"))
        self.assertNotEqual(accounts.sync_code("123"), accounts.sync_code("124"))

    def test_daily_email_flow(self):
        user, place = {"sub": "123", "email": "a@b.com"}, {"name": "Delhi", "lat": 28.65, "lon": 77.23}
        accounts.subscribe(user, place, "metric", hour=13)  # the fake report says it is 14:15 there
        self.assertTrue(accounts.is_subscribed("123"))
        sent = []
        get = lambda p, u: core.get_report("Delhi", use_cache=False)
        self.assertEqual(accounts.run_once(get_report=get, sender=sent.append), 1)
        self.assertEqual(accounts.run_once(get_report=get, sender=sent.append), 0)  # once per local day
        self.assertEqual((sent[0]["To"], "Delhi" in sent[0]["Subject"]), ("a@b.com", True))
        accounts.unsubscribe("123")
        self.assertFalse(accounts.is_subscribed("123"))


@unittest.skipIf(importlib.util.find_spec("sklearn") is None, "scikit-learn installed nahi")
class TestGradientBoosting(BaseCase):
    def test_second_model_is_compared(self):
        with patch("weather_core.get_json", return_value=daily_payload()):
            r = ml_predict.predict_tomorrow(1, 1)
        self.assertIn("Gradient boosting", r["compared"])
        self.assertIn(r["model"], ("Ridge regression", "Gradient boosting"))


class TestOutfitTripWind(BaseCase):
    def test_outfit(self):
        r = dict(core.get_report("Delhi", use_cache=False), uv={"value": 8}, aqi={"aqi": 200})
        r["current"] = dict(r["current"], feels_like=36.0, temp=34.0)
        r["hourly"] = [dict(h, rain=70, temp=34 - i, gust=45) for i, h in enumerate(r["hourly"])]
        text = " ".join(i["text"] for i in core.outfit(r)["items"])
        for word in ("cotton", "Umbrella", "Sunglasses", "windproof", "mask", "extra layer"):
            self.assertIn(word, text)
        cold = dict(r, current=dict(r["current"], feels_like=3.0, temp=3.0), uv=None, aqi=None,
                    hourly=[dict(h, rain=0, temp=3, gust=0) for h in r["hourly"]])
        self.assertEqual([i["text"] for i in core.outfit(cold)["items"]], ["Heavy winter clothes, gloves and a cap."])

    def test_best_months(self):
        days = [date(2016, 1, 1) + timedelta(i) for i in range(3650)]

        def fake(url, params=None, timeout=None):
            hi = [28.0 if d.month in (11, 12, 1, 2) else 38.0 for d in days]
            return {"daily": {"time": [d.isoformat() for d in days], "temperature_2m_max": hi,
                              "temperature_2m_min": [h - 10 for h in hi], "precipitation_sum": [0.0] * len(days)}}
        with patch("weather_core.get_json", side_effect=fake):
            r = trip.best_months(1, 1)
        self.assertEqual(len(r["months"]), 12)
        cool = {"November", "December", "January", "February"}
        self.assertTrue(set(r["best"]) <= cool)
        self.assertNotIn(r["worst"], cool)

    def test_wind_grid_vectors(self):
        west = [{"current": {"wind_speed_10m": 10.0, "wind_direction_10m": 270}}] + [{"current": {"wind_speed_10m": 0.0, "wind_direction_10m": 0}}] * 95
        with patch("weather_core.get_json", return_value=west):
            g = wind.get_wind_grid(10, 70, 30, 90)
        self.assertEqual((len(g["u"]), g["u"][0], round(g["v"][0], 1)), (96, 10.0, 0.0))  # from the west blows east
        north = [{"current": {"wind_speed_10m": 10.0, "wind_direction_10m": 0}}] * 96
        with patch("weather_core.get_json", return_value=north):
            g = wind.get_wind_grid(10, 70, 30, 90)
        self.assertEqual((round(g["u"][0], 1), g["v"][0]), (0.0, -10.0))  # from the north blows south
        with patch("weather_core.get_json", return_value=west[:5]), self.assertRaises(core.WeatherError):
            wind.get_wind_grid(10, 70, 30, 90)


class TestActivitiesAqiPast(BaseCase):
    def test_activity_scores(self):
        day = {"sunrise": "06:00", "sunset": "18:00", "tmax": 25, "tmin": 15}
        nice = self.report_with([{"label": "08:00", "temp": 18, "rain": 0, "icon": "☀️", "gust": 10}] * 6, day)
        scores = {a["name"]: a for a in core.activity_scores(nice)}
        self.assertEqual((scores["Running"]["label"], scores["Drying clothes"]["label"]), ("Great", "Good"))
        wet = self.report_with([{"label": "08:00", "temp": 18, "rain": 90, "icon": "🌧️", "gust": 50}] * 6, day)
        self.assertEqual({a["name"]: a for a in core.activity_scores(wet)}["Drying clothes"]["label"], "Poor")
        night = self.report_with([{"label": "23:00", "temp": 18, "rain": 0, "icon": "☀️", "gust": 5}] * 6, day)
        self.assertEqual({a["name"]: a for a in core.activity_scores(night)}["Drying clothes"]["score"], 0)

    def report_with(self, hourly, day):
        return dict(core.get_report("Delhi", use_cache=False), hourly=hourly, days=[day], aqi=None)

    def test_aqi_forecast_and_pollen(self):
        raw = {"hourly": {"time": ["2026-11-18T14:00", "2026-11-18T15:00", "2026-11-18T16:00"], "us_aqi": [50, 180, None],
                          "grass_pollen": [5, 60, None], "birch_pollen": [None, None, None]}}
        with patch("weather_core.get_json", return_value=raw):
            r = aqi_forecast.get_aqi_forecast(1, 1)
        self.assertEqual((r["best"]["aqi"], r["worst"]["aqi"], len(r["hours"])), (50, 180, 2))
        self.assertEqual(r["pollen"], {"Grass": {"peak": 60, "level": "high"}})
        with patch("weather_core.get_json", return_value={}), self.assertRaises(core.WeatherError):
            aqi_forecast.get_aqi_forecast(1, 1)

    def test_past_vs_normal(self):
        days = [date(2026, 10, 21) + timedelta(i) for i in range(31)]  # 30 past days + today

        def fake(url, params=None, timeout=None):
            if "archive" in url:
                return outlook_fake(url, params)
            return {"daily": {"time": [d.isoformat() for d in days], "temperature_2m_max": [30.0] * 31, "temperature_2m_min": [20.0] * 31}}
        with patch("weather_core.get_json", side_effect=fake):
            r = outlook.past_vs_normal(1, 1)
        self.assertEqual(len(r["days"]), 30)
        self.assertGreater(r["anomaly"], 0)


class TestMarineFarm(BaseCase):
    def test_marine_states_units_and_inland(self):
        raw = {"current": {"wave_height": 1.0, "wave_direction": 135, "wave_period": 8.4, "sea_surface_temperature": 28.0},
               "hourly": {"wave_height": [1.0, 2.8, None]}}
        with patch("weather_core.get_json", return_value=raw):
            m, f = marine.get_marine(1, 1), marine.get_marine(1, 1, "imperial")
        self.assertEqual((m["state"], m["level"], m["from"], m["peak"], m["unit"]), ("Slight sea", "calm", "SE", 2.8, "m"))
        self.assertEqual((f["unit"], f["height"], f["sst"]), ("ft", 3.3, 82.4))
        with patch("weather_core.get_json", return_value={"current": {"wave_height": None}}):
            self.assertFalse(marine.get_marine(1, 1)["available"])
        with patch("weather_core.get_json", side_effect=core.WeatherError("400")):
            self.assertFalse(marine.get_marine(1, 1)["available"])
        rough = {"current": {"wave_height": 3.0}, "hourly": {"wave_height": [3.0]}}
        with patch("weather_core.get_json", return_value=rough):
            self.assertEqual(marine.get_marine(1, 1)["level"], "rough")

    def test_farm_irrigation_spray_and_heat(self):
        with patch("weather_core.get_json", return_value=farm_payload()):
            r = farm.get_farm(1, 1)
        text = " ".join(r["advice"])
        self.assertIn("plan irrigation", text)
        self.assertIn("Today 17:00 to 21:00", text)       # first 3 hours are wet, so the window starts after them
        self.assertIn("Very hot", text)
        self.assertEqual((r["moisture_pct"], r["moisture_state"], r["balance"]), (12, "dry", 35.0))

    def test_farm_heavy_rain_holds_irrigation_and_bad_data(self):
        with patch("weather_core.get_json", return_value=farm_payload(wet_first=48, rain_mm=1.0)):
            self.assertIn("hold irrigation", " ".join(farm.get_farm(1, 1)["advice"]))
        with patch("weather_core.get_json", return_value={"hourly": {}}), self.assertRaises(core.WeatherError):
            farm.get_farm(1, 1)


class TestAlertsNowcastPush(BaseCase):
    def setUp(self):
        super().setUp()
        p = patch.object(sync_db, "DB_FILE", self.tmp / "sync.db")
        p.start()
        self.addCleanup(p.stop)

    def report(self, **over):
        return dict(core.get_report("Delhi", use_cache=False), **over)

    def test_alerts_levels_and_order(self):
        r = self.report(hourly=[{"label": "21:00", "temp": 30, "rain": 90, "icon": "⛈️", "gust": 100}] * 3,
                        days=[{"date": "Fri, 20 Nov", "tmax": 46, "tmin": 3}], aqi={"aqi": 250}, uv={"value": 12})
        a = core.weather_alerts(r)
        self.assertEqual([x["level"] for x in a], sorted([x["level"] for x in a], key=["red", "orange", "yellow"].index))
        titles = {x["title"] for x in a}
        self.assertTrue({"Thunderstorm risk", "Severe winds", "Heavy rain likely", "Severe heatwave", "Cold wave", "Very unhealthy air", "Extreme UV"} <= titles)

    def test_alerts_respect_imperial_units_and_quiet_days(self):
        calm = self.report(units=core.UNITS["imperial"], hourly=[{"label": "10:00", "temp": 70, "rain": 0, "icon": "☀️", "gust": 10}],
                           days=[{"date": "x", "tmax": 80, "tmin": 60}], aqi=None, uv=None)  # 80 F is mild
        self.assertEqual(core.weather_alerts(calm), [])
        hot = dict(calm, units=core.UNITS["imperial"], days=[{"date": "x", "tmax": 106, "tmin": 80}])  # 106 F is about 41 C
        self.assertEqual(core.weather_alerts(hot)[0]["title"], "Heatwave")

    def test_nowcast_headlines(self):
        def run(values):
            raw = {"minutely_15": {"time": [f"2026-11-18T14:{i * 15 % 60:02d}" for i in range(8)], "precipitation": values}}
            with patch("weather_core.get_json", return_value=raw):
                return nowcast.get_nowcast(1, 1)
        self.assertIn("start in about 30 minutes", run([0, 0, 0.5, 0.5, 0, 0, 0, 0])["headline"])
        self.assertIn("ease in about 30 minutes", run([0.5, 0.5, 0, 0, 0, 0, 0, 0])["headline"])
        self.assertIn("continue", run([0.5] * 8)["headline"])
        self.assertIn("No rain", run([0] * 8)["headline"])
        with patch("weather_core.get_json", return_value={}), self.assertRaises(core.WeatherError):
            nowcast.get_nowcast(1, 1)

    def test_push_messages_dedupe_and_cleanup(self):
        sub = {"endpoint": "https://push.example/abc", "keys": {"p256dh": "x", "auth": "y"}}
        place = {"name": "Delhi", "lat": 28.65, "lon": 77.23}
        push_service.subscribe(sub, place, "metric", daily_hour=13)
        with self.assertRaises(ValueError):
            push_service.subscribe({"endpoint": "http://insecure"}, place, "metric")
        sent = []
        wet = lambda p, u: self.report(hourly=[dict(h, rain=90) for h in self.report()["hourly"]])
        self.assertEqual(push_service.run_once(get_report=wet, sender=lambda s, payload: sent.append(payload["title"])), 2)  # rain + morning summary
        self.assertTrue(any("Rain alert" in t for t in sent) and any("Today in Delhi" in t for t in sent))
        self.assertEqual(push_service.run_once(get_report=wet, sender=lambda s, payload: sent.append(payload)), 0)  # same messages are not repeated

        class Gone(Exception):
            response = type("R", (), {"status_code": 410})()
        push_service.subscribe(dict(sub, endpoint="https://push.example/old"), place, "metric")
        def boom(s, payload):
            raise Gone()
        push_service.run_once(get_report=wet, sender=boom)
        with push_service.closing(push_service._conn()) as con:
            left = [r["endpoint"] for r in con.execute("SELECT endpoint FROM push_subs")]
        self.assertEqual(left, ["https://push.example/abc"])  # the expired one was removed


class TestSyncAndPredict(BaseCase):
    def setUp(self):
        super().setUp()
        p = patch.object(sync_db, "DB_FILE", self.tmp / "sync.db")
        p.start()
        self.addCleanup(p.stop)

    def place(self, n):
        return {"name": f"C{n}", "lat": float(n), "lon": float(n)}

    def test_sync_replace_and_merge(self):
        code = "abcd-1234-wxyz"
        self.assertEqual(sync_db.load(code), {"favorites": [], "history": []})
        sync_db.save(code, [self.place(1)], [self.place(2)])
        merged = sync_db.save(code, [self.place(3)], [self.place(2), self.place(4)], merge=True)
        self.assertEqual([p["name"] for p in merged["favorites"]], ["C3", "C1"])
        self.assertEqual([p["name"] for p in merged["history"]], ["C2", "C4"])
        self.assertEqual(sync_db.save(code, [], []), {"favorites": [], "history": []})

    def test_sync_drops_bad_items(self):
        bad = [{"name": "ok", "lat": 1, "lon": 2}, {"name": "bad"}, "junk", {"name": "x", "lat": "nan?", "lon": 1}]
        self.assertEqual([p["name"] for p in sync_db.save("abcd-1234-wxyz", bad, [])["favorites"]], ["ok"])

    def test_predict_tomorrow(self):
        raw = daily_payload()
        with patch("weather_core.get_json", return_value=raw):
            r = ml_predict.predict_tomorrow(1, 1)
        self.assertEqual(r["official"], raw["daily"]["temperature_2m_max"][-1])
        self.assertIsInstance(r["ml"], float)
        self.assertEqual(r["days_used"], 54)

    def test_predict_needs_enough_clean_data(self):
        for raw in (daily_payload(20), {"nope": 1}):
            with patch("weather_core.get_json", return_value=raw), self.assertRaises(core.WeatherError):
                ml_predict.predict_tomorrow(1, 1)
        holes = daily_payload()
        holes["daily"]["temperature_2m_max"][10] = None
        with patch("weather_core.get_json", return_value=holes), self.assertRaises(core.WeatherError):
            ml_predict.predict_tomorrow(1, 1)


@unittest.skipIf(web_app is None, "Flask installed nahi")
class TestWebSyncPredict(BaseCase):
    def setUp(self):
        super().setUp()
        p = patch.object(sync_db, "DB_FILE", self.tmp / "sync.db")
        p.start()
        self.addCleanup(p.stop)
        web_app._mem.clear()
        self.client = web_app.app.test_client()

    def test_sync_endpoints(self):
        url = "/api/sync/abcd-1234-wxyz"
        self.assertEqual(self.client.get(url).get_json()["favorites"], [])
        body = {"favorites": [{"name": "Delhi", "lat": 28.6, "lon": 77.2}], "history": []}
        self.assertEqual(self.client.put(url, json=body).get_json()["favorites"][0]["name"], "Delhi")
        self.assertEqual(len(self.client.get(url).get_json()["favorites"]), 1)
        self.assertEqual(self.client.get("/api/sync/short").status_code, 400)

    def test_outlook_endpoint(self):
        with patch("weather_core.get_json", side_effect=outlook_fake):
            res = self.client.get("/api/outlook?lat=1&lon=2")
        self.assertEqual(len(res.get_json()["days"]), 30)

    def test_weather_has_alerts_and_nowcast_and_push_disabled(self):
        self.assertIsInstance(self.client.get("/api/weather?city=Delhi").get_json()["alerts"], list)
        raw = {"minutely_15": {"time": ["2026-11-18T14:00"] * 8, "precipitation": [0] * 8}}
        with patch("weather_core.get_json", return_value=raw):
            self.assertIn("No rain", self.client.get("/api/nowcast?lat=1&lon=2").get_json()["headline"])
        self.assertEqual(self.client.get("/api/push/key").get_json()["publicKey"], "")
        self.assertEqual(self.client.post("/api/push/subscribe", json={}).status_code, 501)

    def test_docs_headers_cors_and_rate_limit(self):
        self.assertIn("/api/weather", self.client.get("/openapi.json").get_json()["paths"])
        self.assertIn(b"swagger", self.client.get("/docs").data)
        res = self.client.get("/api/config")
        self.assertEqual(res.headers["X-Content-Type-Options"], "nosniff")
        self.assertIn("Content-Security-Policy-Report-Only", res.headers)
        with patch.dict(os.environ, {"CSP_ENFORCE": "1", "CORS_ORIGIN": "https://example.com"}):
            res = self.client.get("/api/config")
        self.assertIn("Content-Security-Policy", res.headers)
        self.assertEqual(res.headers["Access-Control-Allow-Origin"], "https://example.com")
        web_app._hits.clear()
        with patch.dict(os.environ, {"RATE_LIMIT": "1"}):
            codes = [self.client.get("/api/ask?city=Delhi&q=rain").status_code for _ in range(11)]
        web_app._hits.clear()
        self.assertEqual((codes[:10] == [200] * 10, codes[10]), (True, 429))

    def test_hazards_endpoint(self):
        with patch("weather_core.get_json", side_effect=core.WeatherError("x")):
            self.assertEqual(self.client.get("/api/hazards?lat=20&lon=85").get_json()["events"], [])

    def test_ask_and_route_endpoints(self):
        self.assertIn("Tomorrow in Delhi", self.client.get("/api/ask?city=Delhi&q=rain+tomorrow").get_json()["answer"])
        self.assertEqual(self.client.get("/api/ask?city=Delhi&q=").status_code, 400)
        self.assertEqual(self.client.get("/api/route?from=Delhi&to=Delhi").status_code, 400)

    def test_account_endpoints(self):
        with patch.dict(os.environ, GOOD_ENV):
            self.assertIsNone(self.client.get("/api/me").get_json()["user"])
            self.assertEqual(self.client.get("/api/sync/me").status_code, 401)
            self.assertEqual(self.client.post("/api/email/subscribe", json={}).status_code, 401)
            self.assertEqual(self.client.get("/api/config").get_json()["googleClientId"], "cid")
            user = {"sub": "123", "email": "a@b.com", "name": "Asha"}
            with patch("accounts.verify_google", return_value=user):
                self.assertEqual(self.client.post("/api/auth/google", json={"credential": "x"}).get_json()["user"]["email"], "a@b.com")
            self.assertEqual(self.client.get("/api/me").get_json()["user"]["name"], "Asha")
            body = {"favorites": [{"name": "Delhi", "lat": 28.6, "lon": 77.2}], "history": []}
            self.assertEqual(self.client.put("/api/sync/me", json=body).status_code, 200)
            self.assertEqual(len(self.client.get("/api/sync/me").get_json()["favorites"]), 1)
            place = {"name": "Delhi", "lat": 28.6, "lon": 77.2}
            self.assertEqual(self.client.post("/api/email/subscribe", json={"place": place}).status_code, 200)
            self.assertTrue(self.client.get("/api/me").get_json()["user"]["emailSubscribed"])
            self.client.post("/api/auth/logout")
            self.assertIsNone(self.client.get("/api/me").get_json()["user"])
        with patch("accounts.requests.get", side_effect=Exception("no network")):
            pass  # sign-in without configuration is refused:
        self.assertEqual(self.client.post("/api/auth/google", json={"credential": "x"}).status_code, 401)

    def test_assetlinks(self):
        self.assertEqual(self.client.get("/.well-known/assetlinks.json").status_code, 404)
        with patch.dict(os.environ, {"ASSETLINKS_JSON": "[]"}):
            self.assertEqual(self.client.get("/.well-known/assetlinks.json").get_data(as_text=True), "[]")

    def test_wind_and_outfit_endpoints(self):
        items = [{"current": {"wind_speed_10m": 5.0, "wind_direction_10m": 90}}] * 96
        with patch("weather_core.get_json", return_value=items):
            self.assertEqual(len(self.client.get("/api/wind?south=10&west=70&north=30&east=90").get_json()["u"]), 96)
        self.assertEqual(self.client.get("/api/wind?south=10&west=70&north=5&east=90").status_code, 400)
        self.assertIn("items", self.client.get("/api/weather?city=Delhi").get_json()["outfit"])

    def test_privacy_robots_and_activities(self):
        self.assertIn(b"Privacy policy", self.client.get("/privacy").data)
        self.assertIn("Disallow: /api/", self.client.get("/robots.txt").get_data(as_text=True))
        self.assertEqual(len(self.client.get("/api/weather?city=Delhi").get_json()["activities"]), 4)

    def test_marine_and_farm_endpoints(self):
        with patch("weather_core.get_json", return_value={"current": {}}):
            self.assertFalse(self.client.get("/api/marine?lat=1&lon=2").get_json()["available"])
        with patch("weather_core.get_json", return_value=farm_payload()):
            self.assertIn("advice", self.client.get("/api/farm?lat=1&lon=2").get_json())

    def test_fresh_param_bypasses_memory_cache(self):
        self.client.get("/api/weather?city=Delhi")
        self.client.get("/api/weather?city=Delhi")
        self.assertEqual(self.api.calls["forecast"], 1)
        self.client.get("/api/weather?city=Delhi&fresh=1")
        self.assertEqual(self.api.calls["forecast"], 2)

    def test_predict_endpoint(self):
        with patch("weather_core.get_json", return_value=daily_payload()):
            res = self.client.get("/api/predict?lat=1&lon=2")
        self.assertEqual(res.status_code, 200)
        self.assertIn("ml", res.get_json())


if __name__ == "__main__":
    unittest.main()
