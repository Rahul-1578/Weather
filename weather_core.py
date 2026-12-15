"""
weather_core.py
---------------
Shared logic for the desktop app (weather_app.py) and the web app (web_app.py).
Is file me koi GUI/Flask code nahi hai, isliye isko test karna aasaan hai.

APIs (free, no API key) :
  - Open-Meteo Geocoding / Forecast / Air Quality
  - ipwho.is (fallback: ipapi.co)  -> IP se approximate location
"""

import json
import math
import os
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

import requests

GEO_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
AQ_URL = "https://air-quality-api.open-meteo.com/v1/air-quality"
IP_GEO_URLS = ["https://ipwho.is/", "https://ipapi.co/json/"]
TIMEOUT = 10  # seconds

CACHE_TTL = 600     # 10 min tak cached report fresh maana jayega
MAX_CACHE = 20      # kitne reports cache me rakhne hain
MAX_HISTORY = 8
MAX_COMPARE = 5


def app_dir():
    """JSON files kahan save hongi: env override > exe ka folder > project folder."""
    override = os.environ.get("WEATHER_APP_DIR")
    if override:
        return Path(override)
    if getattr(sys, "frozen", False):  # PyInstaller .exe
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent


DATA_FILE = app_dir() / "weather_data.json"    # favorites, history, settings
CACHE_FILE = app_dir() / "weather_cache.json"  # offline cache

UNITS = {
    "metric": {"temp": "°C", "wind": "km/h", "pressure": "hPa", "precip": "mm"},
    "imperial": {"temp": "°F", "wind": "mph", "pressure": "hPa", "precip": "mm"},
}

# WMO weather interpretation codes -> (description, icon)
WMO_CODES = {
    0: ("Clear sky", "☀️"), 1: ("Mainly clear", "🌤️"), 2: ("Partly cloudy", "⛅"),
    3: ("Overcast", "☁️"), 45: ("Fog", "🌫️"), 48: ("Rime fog", "🌫️"),
    51: ("Light drizzle", "🌦️"), 53: ("Moderate drizzle", "🌦️"), 55: ("Dense drizzle", "🌦️"),
    56: ("Freezing drizzle", "🌧️"), 57: ("Heavy freezing drizzle", "🌧️"),
    61: ("Slight rain", "🌧️"), 63: ("Moderate rain", "🌧️"), 65: ("Heavy rain", "🌧️"),
    66: ("Freezing rain", "🌧️"), 67: ("Heavy freezing rain", "🌧️"),
    71: ("Slight snow", "🌨️"), 73: ("Moderate snow", "🌨️"), 75: ("Heavy snow", "❄️"),
    77: ("Snow grains", "❄️"), 80: ("Slight rain showers", "🌦️"),
    81: ("Moderate rain showers", "🌧️"), 82: ("Violent rain showers", "⛈️"),
    85: ("Slight snow showers", "🌨️"), 86: ("Heavy snow showers", "❄️"),
    95: ("Thunderstorm", "⛈️"), 96: ("Thunderstorm with hail", "⛈️"),
    99: ("Thunderstorm with heavy hail", "⛈️"),
}

# US AQI scale: (upper limit, label, colour, tip)
AQI_LEVELS = [
    (50, "Good", "#2e9e4f", "Hawa saaf hai, bahar jaana safe hai."),
    (100, "Moderate", "#b8a400", "Theek hai, par bahut sensitive log dhyan rakhein."),
    (150, "Unhealthy for sensitive groups", "#e07b00", "Asthma wale, bachhe aur buzurg bahar kam time bitayein."),
    (200, "Unhealthy", "#d93025", "Bahar zyada der na rahein, mask pehnein."),
    (300, "Very unhealthy", "#8e24aa", "Bahar jaane se bachein."),
    (float("inf"), "Hazardous", "#7b1f1f", "Ghar ke andar rahein."),
]

UV_LEVELS = [
    (2, "Low", "Koi khaas precaution nahi chahiye."),
    (5, "Moderate", "Dhoop me sunscreen ya cap use karein."),
    (7, "High", "Sunscreen lagayein, dopahar ki dhoop se bachein."),
    (10, "Very high", "Sunscreen + cap zaroori, bahar kam rahein."),
    (float("inf"), "Extreme", "Dhoop me bilkul na nikalein."),
]

# UI + chart colours (desktop GUI aur matplotlib charts dono use karte hain)
THEMES = {
    "light": {
        "bg": "#f3f4f6", "fg": "#1f2937", "card": "#ffffff", "border": "#d1d5db",
        "button": "#e5e7eb", "accent": "#2563eb", "accent_fg": "#ffffff",
        "muted": "#6b7280", "warn": "#b45309",
        "grid": "#d1d5db", "line": "#d9534f", "bar": "#4a90d9",
    },
    "dark": {
        "bg": "#1e1f24", "fg": "#e5e7eb", "card": "#2a2c33", "border": "#3f4350",
        "button": "#363944", "accent": "#3b82f6", "accent_fg": "#ffffff",
        "muted": "#9ca3af", "warn": "#fbbf24",
        "grid": "#4b5060", "line": "#ff7b72", "bar": "#58a6ff",
    },
}

COMPARE_COLUMNS = ["City", "Temp", "Feels like", "Condition", "Humidity",
                   "Wind", "Rain today", "UV", "AQI"]


class WeatherError(Exception):
    """User-friendly error. kind: input | not_found | network | api"""

    def __init__(self, message, kind="api"):
        super().__init__(message)
        self.kind = kind


# --------------------------------------------------------------------------
# small helpers
# --------------------------------------------------------------------------
def wet_bulb(t_c, rh):
    """Wet-bulb temperature in C (Stull 2011) from air temperature in C and relative humidity in percent."""
    return (t_c * math.atan(0.151977 * (rh + 8.313659) ** 0.5) + math.atan(t_c + rh) - math.atan(rh - 1.676331)
            + 0.00391838 * rh ** 1.5 * math.atan(0.023101 * rh) - 4.686035)


def compass(degrees):
    points = ["N", "NNE", "NE", "ENE", "E", "ESE", "SE", "SSE",
              "S", "SSW", "SW", "WSW", "W", "WNW", "NW", "NNW"]
    return points[int((degrees % 360) / 22.5 + 0.5) % 16]


def place_title(place):
    return ", ".join(p for p in (place["name"], place.get("region"), place.get("country")) if p)


def place_short(place):
    return ", ".join(p for p in (place["name"], place.get("country")) if p)


def text_color_for(hex_color):
    """Coloured badge ke upar readable text colour (black/white)."""
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    luminance = 0.299 * r + 0.587 * g + 0.114 * b
    return "#111111" if luminance > 150 else "#ffffff"


def aqi_level(value):
    return next(lvl for lvl in AQI_LEVELS if value <= lvl[0])


def uv_info(value):
    if value is None:
        return None
    _, label, tip = next(lvl for lvl in UV_LEVELS if value <= lvl[0])
    return {"value": value, "label": label, "tip": tip}


def format_time(ts):
    return datetime.fromtimestamp(ts).strftime("%d %b, %H:%M")


# --------------------------------------------------------------------------
# API layer
# --------------------------------------------------------------------------
def get_json(url, params):
    try:
        response = requests.get(url, params=params, timeout=TIMEOUT)
        response.raise_for_status()
        return response.json()
    except requests.exceptions.Timeout:
        raise WeatherError("Server ne time par response nahi diya. Dobara try karo.", "network")
    except requests.exceptions.ConnectionError:
        raise WeatherError("Internet connection nahi hai. Check karke dobara try karo.", "network")
    except requests.exceptions.HTTPError as err:
        raise WeatherError(f"API error: {err}", "api")
    except ValueError:
        raise WeatherError("API se galat response aaya (invalid JSON).", "api")


def geocode(city, use_cache=True):
    """City name -> place dict. Internet na ho to pehle search ki hui city cache se milti hai."""
    city = city.strip()
    if not city:
        raise WeatherError("Pehle city ka naam daalo.", "input")
    key = city.lower()
    try:
        data = get_json(GEO_URL, {"name": city, "count": 1, "language": "en", "format": "json"})
    except WeatherError:
        if use_cache:
            cached = load_cache()["places"].get(key)
            if isinstance(cached, dict) and {"name", "lat", "lon"} <= cached.keys():
                return cached
        raise
    results = data.get("results")
    if not results:
        raise WeatherError(f"'{city}' naam ka shehar nahi mila.", "not_found")
    r = results[0]
    place = {
        "name": r["name"],
        "region": r.get("admin1", ""),
        "country": r.get("country", ""),
        "lat": r["latitude"],
        "lon": r["longitude"],
    }
    if use_cache:
        _cache_put_place(key, place)
    return place


def _place_from_ip(d):
    try:
        lat, lon = float(d["latitude"]), float(d["longitude"])
    except (KeyError, TypeError, ValueError):
        return None
    return {
        "name": d.get("city") or d.get("region") or "My location",
        "region": d.get("region") or "",
        "country": d.get("country") or d.get("country_name") or "",
        "lat": lat,
        "lon": lon,
    }


def detect_location():
    """IP address se approximate location (city level). Pehla API fail ho to doosra try hota hai."""
    for url in IP_GEO_URLS:
        try:
            d = get_json(url, {})
        except WeatherError:
            continue
        if isinstance(d, dict) and d.get("success", True) is not False and not d.get("error"):
            place = _place_from_ip(d)
            if place:
                return place
    raise WeatherError("Location detect nahi ho paayi. City ka naam khud daalo.", "network")


def fetch_weather(lat, lon, units="metric"):
    """Current conditions + hourly + 7-day forecast."""
    params = {
        "latitude": lat,
        "longitude": lon,
        "current": ",".join([
            "temperature_2m", "relative_humidity_2m", "apparent_temperature",
            "precipitation", "weather_code", "surface_pressure",
            "wind_speed_10m", "wind_direction_10m", "is_day", "dew_point_2m", "visibility",
        ]),
        "hourly": "temperature_2m,precipitation_probability,weather_code,wind_gusts_10m,apparent_temperature,relative_humidity_2m,wind_speed_10m,precipitation",
        "daily": ",".join([
            "weather_code", "temperature_2m_max", "temperature_2m_min",
            "precipitation_probability_max", "uv_index_max", "sunrise", "sunset",
        ]),
        "temperature_unit": "fahrenheit" if units == "imperial" else "celsius",
        "wind_speed_unit": "mph" if units == "imperial" else "kmh",
        "timezone": "auto",
        "forecast_days": 7,
    }
    return get_json(FORECAST_URL, params)


def fetch_air_quality(lat, lon):
    """Current air quality (US AQI + pollutants). Kuch bhi fail ho to None (app chalti rahe)."""
    try:
        raw = get_json(AQ_URL, {
            "latitude": lat,
            "longitude": lon,
            "current": "us_aqi,pm10,pm2_5,nitrogen_dioxide,ozone",
            "timezone": "auto",
        })
    except WeatherError:
        return None
    cur = raw.get("current") if isinstance(raw, dict) else None
    value = (cur or {}).get("us_aqi")
    if value is None:
        return None
    _, label, color, tip = aqi_level(value)
    return {
        "aqi": round(value),
        "label": label,
        "color": color,
        "text_color": text_color_for(color),
        "tip": tip,
        "pm2_5": cur.get("pm2_5"),
        "pm10": cur.get("pm10"),
        "no2": cur.get("nitrogen_dioxide"),
        "ozone": cur.get("ozone"),
    }


def fetch_yesterday(lat, lon, units, now_iso):
    """Yesterday's high/low and the temperature at this hour yesterday (None if unavailable)."""
    try:
        raw = get_json(FORECAST_URL, {
            "latitude": lat, "longitude": lon, "hourly": "temperature_2m",
            "daily": "temperature_2m_max,temperature_2m_min", "past_days": 1, "forecast_days": 1,
            "temperature_unit": "fahrenheit" if units == "imperial" else "celsius", "timezone": "auto"})
        times, temps = raw["hourly"]["time"], raw["hourly"]["temperature_2m"]
        i = times.index(now_iso[:13] + ":00")
        if i < 24 or temps[i] is None or temps[i - 24] is None:
            return None
        return {"temp": temps[i - 24], "delta": round(temps[i] - temps[i - 24], 1),
                "tmax": raw["daily"]["temperature_2m_max"][0], "tmin": raw["daily"]["temperature_2m_min"][0]}
    except (WeatherError, KeyError, ValueError, IndexError, TypeError):
        return None


# --------------------------------------------------------------------------
# Data shaping
# --------------------------------------------------------------------------
def build_hourly(raw, hours=24):
    """Next `hours` hours, current hour se shuru (local time)."""
    h = raw["hourly"]
    now_hour = raw["current"]["time"][:13] + ":00"
    start = next((i for i, t in enumerate(h["time"]) if t >= now_hour), 0)
    col = lambda name: h.get(name) or [None] * len(h["time"])
    feels, humid, wind, mm = col("apparent_temperature"), col("relative_humidity_2m"), col("wind_speed_10m"), col("precipitation")
    out = []
    for i in range(start, min(start + hours, len(h["time"]))):
        icon = WMO_CODES.get(h["weather_code"][i], ("", "❓"))[1]
        out.append({
            "label": h["time"][i][11:16],
            "temp": h["temperature_2m"][i],
            "rain": h["precipitation_probability"][i] or 0,
            "icon": icon,
            "gust": (h.get("wind_gusts_10m") or [None] * len(h["time"]))[i],
            "feels": feels[i], "humidity": humid[i], "wind": wind[i], "mm": mm[i],
        })
    return out


def build_report(place, raw, aqi, units="metric"):
    cur, daily = raw["current"], raw["daily"]
    desc, icon = WMO_CODES.get(cur["weather_code"], ("Unknown", "❓"))

    current = {
        "temp": cur["temperature_2m"],
        "feels_like": cur["apparent_temperature"],
        "humidity": cur["relative_humidity_2m"],
        "wind": cur["wind_speed_10m"],
        "wind_dir": compass(cur["wind_direction_10m"]),
        "pressure": cur["surface_pressure"],
        "precip": cur["precipitation"],
        "desc": desc,
        "icon": icon,
        "updated": cur["time"].replace("T", " "),
        "dew_point": cur.get("dew_point_2m"),
        "visibility": cur.get("visibility"),
    }

    days = []
    for i, date in enumerate(daily["time"]):
        d_desc, d_icon = WMO_CODES.get(daily["weather_code"][i], ("Unknown", "❓"))
        uv = daily["uv_index_max"][i]
        days.append({
            "date": datetime.strptime(date, "%Y-%m-%d").strftime("%a, %d %b"),
            "desc": d_desc,
            "icon": d_icon,
            "tmax": daily["temperature_2m_max"][i],
            "tmin": daily["temperature_2m_min"][i],
            "rain": daily["precipitation_probability_max"][i],
            "uv": "-" if uv is None else round(uv, 1),
            "sunrise": daily["sunrise"][i].split("T")[1],
            "sunset": daily["sunset"][i].split("T")[1],
        })

    return {
        "place": place,
        "title": place_title(place),
        "current": current,
        "hourly": build_hourly(raw),
        "days": days,
        "aqi": aqi,
        "uv": uv_info(daily["uv_index_max"][0]),
        "units": UNITS[units],
        "cached": False,
        "offline": False,
        "fetched_at": time.time(),
    }


# --------------------------------------------------------------------------
# JSON files: atomic write helper
# --------------------------------------------------------------------------
def _write_json(path, obj):
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(obj, f, indent=2, ensure_ascii=False)
        os.replace(tmp, path)
    except OSError:
        pass  # read-only folder etc. - app phir bhi chalna chahiye


def _read_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, ValueError, OSError):
        return None


# --------------------------------------------------------------------------
# Cache (offline mode)
# --------------------------------------------------------------------------
_cache_lock = threading.Lock()
_REPORT_KEYS = {"place", "title", "current", "hourly", "days", "units", "aqi", "uv"}


def cache_key(place, units):
    return f"{round(place['lat'], 2)},{round(place['lon'], 2)},{units}"


def load_cache():
    raw = _read_json(CACHE_FILE)
    cache = {"places": {}, "reports": {}}
    if isinstance(raw, dict):
        if isinstance(raw.get("places"), dict):
            cache["places"] = raw["places"]
        if isinstance(raw.get("reports"), dict):
            cache["reports"] = raw["reports"]
    return cache


def _valid_entry(entry):
    return (isinstance(entry, dict)
            and isinstance(entry.get("fetched_at"), (int, float))
            and isinstance(entry.get("report"), dict)
            and _REPORT_KEYS <= entry["report"].keys())


def _cache_put_place(key, place):
    with _cache_lock:
        cache = load_cache()
        cache["places"][key] = place
        _write_json(CACHE_FILE, cache)


def _cache_put_report(key, report):
    with _cache_lock:
        cache = load_cache()
        cache["reports"][key] = {"fetched_at": report["fetched_at"], "report": report}
        valid = {k: v for k, v in cache["reports"].items() if _valid_entry(v)}
        newest = sorted(valid, key=lambda k: valid[k]["fetched_at"], reverse=True)[:MAX_CACHE]
        cache["reports"] = {k: valid[k] for k in newest}
        _write_json(CACHE_FILE, cache)


def _from_cache(entry, offline):
    report = dict(entry["report"])
    report["cached"] = True
    report["offline"] = offline
    report["fetched_at"] = entry["fetched_at"]
    return report


def get_report_for_place(place, units="metric", force=False, use_cache=True):
    """
    Weather report for a place.
      - cache fresh (< CACHE_TTL) aur force=False  -> cache se (no network)
      - warna API se fetch karke cache update
      - API fail ho aur purana cache ho            -> cache se, report["offline"] = True
    """
    entry = None
    if use_cache:
        candidate = load_cache()["reports"].get(cache_key(place, units))
        entry = candidate if _valid_entry(candidate) else None
        if entry and not force and time.time() - entry["fetched_at"] < CACHE_TTL:
            return _from_cache(entry, offline=False)
    try:
        raw = fetch_weather(place["lat"], place["lon"], units)
        aqi = fetch_air_quality(place["lat"], place["lon"])
        report = build_report(place, raw, aqi, units)
        report["yesterday"] = fetch_yesterday(place["lat"], place["lon"], units, raw["current"]["time"])
    except WeatherError:
        if entry:
            return _from_cache(entry, offline=True)
        raise
    if use_cache:
        _cache_put_report(cache_key(place, units), report)
    return report


def get_report(city, units="metric", force=False, use_cache=True):
    place = geocode(city, use_cache=use_cache)
    return get_report_for_place(place, units, force=force, use_cache=use_cache)


def suggest_places(query, count=5):
    """Autocomplete: up to `count` matching places (empty list if query is short or API fails)."""
    query = query.strip()
    if len(query) < 2:
        return []
    try:
        data = get_json(GEO_URL, {"name": query, "count": count, "language": "en", "format": "json"})
    except WeatherError:
        return []
    return [{"name": r["name"], "region": r.get("admin1", ""), "country": r.get("country", ""),
             "lat": r["latitude"], "lon": r["longitude"]} for r in data.get("results") or []]


def _h12(label):
    n = int(label[:2])
    return f"{n % 12 or 12} {'AM' if n < 12 else 'PM'}"


def summary_tips(report):
    """Plain-English headline + practical tips from an existing report (no extra API calls)."""
    c, u, hours = report["current"], report["units"], report["hourly"]
    temp_c = (c["temp"] - 32) * 5 / 9 if u["temp"] == "°F" else c["temp"]
    wind_kmh = c["wind"] * 1.609 if u["wind"] == "mph" else c["wind"]
    rainy = next((h for h in hours if h["rain"] >= 50), None)
    max_rain = max((h["rain"] for h in hours), default=0)
    if rainy:
        rain_line = f"Rain is likely around {_h12(rainy['label'])}."
    elif max_rain >= 30:
        rain_line = f"A small chance of rain ({max_rain}%) later today."
    else:
        rain_line = "No rain expected in the next 24 hours."
    tips = []
    if rainy:
        tips.append("☂️ Carry an umbrella.")
    if report["uv"] and report["uv"]["value"] >= 6:
        tips.append("🧴 UV is high today: sunscreen and a cap help.")
    if report["aqi"] and report["aqi"]["aqi"] > 100:
        tips.append("😷 Air quality is poor: consider a mask and limit time outdoors.")
    if temp_c >= 35:
        tips.append("💧 It’s very hot: drink plenty of water and avoid the midday sun.")
    elif temp_c <= 10:
        tips.append("🧥 It’s cold: wear a warm jacket.")
    if wind_kmh >= 30:
        tips.append("🌬️ It’s windy: secure loose items.")
    if not tips:
        tips.append("✅ Conditions look comfortable. Enjoy your day!")
    return {"headline": f"{c['desc']} now at {round(c['temp'])}{u['temp']}. {rain_line}", "tips": tips}


def weather_alerts(report):
    """Automatic warnings computed from forecast numbers. NOT official warnings (those come from IMD etc.)."""
    u, hours, days = report["units"], report["hourly"], report["days"]
    to_c = (lambda t: (t - 32) * 5 / 9) if u["temp"] == "°F" else (lambda t: t)
    to_kmh = (lambda v: v * 1.609) if u["wind"] == "mph" else (lambda v: v)
    out = []

    def add(level, icon, title, detail):
        out.append({"level": level, "icon": icon, "title": title, "detail": detail})

    storm = next((h for h in hours if h["icon"] == "⛈️"), None)
    if storm:
        add("red", "⛈️", "Thunderstorm risk", f"Thunderstorms or violent showers are possible around {_h12(storm['label'])}. "
            "Stay indoors, away from open fields and tall trees.")
    gusts = [(to_kmh(h["gust"]), h) for h in hours if h.get("gust") is not None]
    if gusts:
        speed, at = max(gusts, key=lambda g: g[0])
        if speed >= 90:
            add("red", "🌪️", "Severe winds", f"Gusts up to {round(speed)} km/h around {_h12(at['label'])}. Secure property and avoid travel.")
        elif speed >= 60:
            add("orange", "💨", "Damaging winds", f"Gusts up to {round(speed)} km/h around {_h12(at['label'])}. Secure loose objects.")
    run = best = 0
    for h in hours:
        run = run + 1 if h["rain"] >= 80 else 0
        best = max(best, run)
    if best >= 3:
        add("orange", "🌧️", "Heavy rain likely", f"Rain is very likely for {best} hours or more in a row. Expect waterlogging and slow traffic.")
    hot = next((d for d in days[:3] if to_c(d["tmax"]) >= 40), None)
    if hot:
        peak = max(to_c(d["tmax"]) for d in days[:3])
        add("red" if peak >= 45 else "orange", "🔥", "Severe heatwave" if peak >= 45 else "Heatwave",
            f"Highs of {round(peak)}°C expected from {hot['date']}. Avoid the midday sun and drink plenty of water.")
    cold = next((d for d in days[:3] if to_c(d["tmin"]) <= 4), None)
    if cold:
        add("yellow", "🥶", "Cold wave", f"Lows near {round(min(to_c(d['tmin']) for d in days[:3]))}°C expected. Dress warmly, especially children and the elderly.")
    if report["aqi"] and report["aqi"]["aqi"] >= 200:
        add("red" if report["aqi"]["aqi"] >= 300 else "orange", "😷", "Very unhealthy air",
            f"AQI is {report['aqi']['aqi']}. Limit time outdoors and wear a mask.")
    tw = wet_bulb(to_c(report["current"]["temp"]), report["current"]["humidity"])
    if tw >= 29:
        add("red" if tw >= 31 else "orange", "🥵", "Dangerous heat and humidity" if tw >= 31 else "High heat stress",
            f"Wet-bulb temperature is {round(tw)}°C. Rest in the shade, drink water often and avoid hard outdoor work.")
    if report["uv"] and report["uv"]["value"] >= 11:
        add("yellow", "☀️", "Extreme UV", "Skin can burn in minutes. Use sunscreen and cover up.")
    order = {"red": 0, "orange": 1, "yellow": 2}
    return sorted(out, key=lambda a: order[a["level"]])


def activity_scores(report):
    """Score (0-100) for four activities over the next 18 hours, with the best hour for each."""
    hours, aqi, day = report["hourly"][:18], report["aqi"], report["days"][0]
    to_c = (lambda t: (t - 32) * 5 / 9) if report["units"]["temp"] == "°F" else (lambda t: t)
    to_kmh = (lambda v: v * 1.609) if report["units"]["wind"] == "mph" else (lambda v: v)
    mins = lambda s: int(s[:2]) * 60 + int(s[3:5])
    dark = lambda label: mins(label) < mins(day["sunrise"]) or mins(label) >= mins(day["sunset"])
    smog = max(0, ((aqi or {}).get("aqi", 0) - 100) * 0.3)

    def score(kind, h):
        t, rain, gust = to_c(h["temp"]), h["rain"], to_kmh(h.get("gust") or 0)
        if kind == "dry":  # drying clothes: needs daylight, warmth and no rain
            return 0 if dark(h["label"]) else 100 - rain * 1.2 - max(0, 28 - t) * 3 - (25 if h["icon"] in ("☁️", "🌫️") else 0)
        low, high = {"run": (12, 22), "cycle": (15, 27), "event": (20, 30)}[kind]
        wind = max(0, gust - (35 if kind == "run" else 25)) * (1.2 if kind == "cycle" else 0.8)
        night = (25 if kind == "cycle" else 10) if dark(h["label"]) else 0
        storm = 60 if h["icon"] == "⛈️" else 0
        return 100 - max(0, low - t, t - high) * 4 - rain * (0.9 if kind == "event" else 0.6) - wind - storm - smog - night

    out = []
    for key, icon, name in (("run", "🏃", "Running"), ("cycle", "🚴", "Cycling"), ("event", "🧺", "Outdoor plans"), ("dry", "👕", "Drying clothes")):
        scored = [(max(0, min(100, round(score(key, h)))), h) for h in hours]
        best, at = max(scored, key=lambda x: x[0])
        out.append({"icon": icon, "name": name, "score": best, "label": "Great" if best >= 75 else "Good" if best >= 55 else "Fair" if best >= 35 else "Poor",
                    "best_time": _h12(at["label"]) if best >= 35 else None})
    return out


def outfit(report):
    """What to wear: feels-like temperature, rain, UV, wind, air quality and the evening drop."""
    c, u, hours = report["current"], report["units"], report["hourly"][:12]
    to_c = (lambda t: (t - 32) * 5 / 9) if u["temp"] == "°F" else (lambda t: t)
    to_kmh = (lambda v: v * 1.609) if u["wind"] == "mph" else (lambda v: v)
    feels = to_c(c["feels_like"])
    items = [("🩳", "Very light cotton clothes and a hat. Carry water.") if feels >= 35 else
             ("👕", "T-shirt and light trousers or shorts.") if feels >= 28 else
             ("👔", "A light shirt is enough.") if feels >= 20 else
             ("🧥", "A light jacket or sweater.") if feels >= 12 else
             ("🧥", "A warm jacket, plus a cap or scarf.") if feels >= 5 else
             ("🧣", "Heavy winter clothes, gloves and a cap.")]
    rain = max((h["rain"] for h in hours), default=0)
    if rain >= 50:
        items.append(("☂️", "Umbrella or raincoat, and shoes that can get wet."))
    elif rain >= 30:
        items.append(("🌂", "A small umbrella in your bag."))
    if report["uv"] and report["uv"]["value"] >= 6:
        items.append(("🕶️", "Sunglasses, sunscreen and a cap."))
    if max((to_kmh(h.get("gust") or 0) for h in hours), default=0) >= 40:
        items.append(("🌬️", "A windproof layer; hold on to hats and scarves."))
    if report["aqi"] and report["aqi"]["aqi"] > 150:
        items.append(("😷", "A well-fitting mask (N95) outdoors."))
    drop = to_c(c["temp"]) - min((to_c(h["temp"]) for h in hours), default=to_c(c["temp"]))
    if drop >= 6:
        items.append(("🧶", f"It cools by about {round(drop)}° in the next 12 hours: carry an extra layer."))
    return {"headline": f"Feels like {round(c['feels_like'])}{u['temp']}. Dress for it:", "items": [{"icon": i, "text": t} for i, t in items]}


# --------------------------------------------------------------------------
# Multi-city comparison
# --------------------------------------------------------------------------
def compare_cities(names, units="metric", force=False, use_cache=True):
    """2-5 cities ek saath (threads). Returns (reports, errors[(name, message)])."""
    unique = []
    for n in names:
        n = n.strip()
        if n and n.lower() not in [u.lower() for u in unique]:
            unique.append(n)
    if len(unique) < 2:
        raise WeatherError("Kam se kam 2 cities daalo (comma se alag karke).", "input")
    if len(unique) > MAX_COMPARE:
        raise WeatherError(f"Ek baar me maximum {MAX_COMPARE} cities compare kar sakte ho.", "input")

    def one(name):
        try:
            return get_report(name, units, force=force, use_cache=use_cache), None
        except WeatherError as err:
            return None, str(err)

    with ThreadPoolExecutor(max_workers=len(unique)) as pool:
        results = list(pool.map(one, unique))

    reports = [r for r, _ in results if r]
    errors = [(n, e) for n, (r, e) in zip(unique, results) if e]
    if not reports:
        raise WeatherError("Kisi bhi city ka data nahi mil paya. " + errors[0][1], "api")
    return reports, errors


def comparison_rows(reports):
    rows = []
    for r in reports:
        u, c, aq = r["units"], r["current"], r["aqi"]
        rows.append({
            "City": place_short(r["place"]),
            "Temp": f"{c['temp']}{u['temp']}",
            "Feels like": f"{c['feels_like']}{u['temp']}",
            "Condition": f"{c['icon']} {c['desc']}",
            "Humidity": f"{c['humidity']}%",
            "Wind": f"{c['wind']} {u['wind']}",
            "Rain today": f"{r['days'][0]['rain']}%",
            "UV": str(r["uv"]["value"]) if r["uv"] else "-",
            "AQI": f"{aq['aqi']} ({aq['label']})" if aq else "-",
        })
    return rows


def comparison_summary(reports):
    if len(reports) < 2:
        return ""
    hot = max(reports, key=lambda r: r["current"]["temp"])
    cold = min(reports, key=lambda r: r["current"]["temp"])
    t = hot["units"]["temp"]
    parts = [f"Sabse garam: {hot['place']['name']} ({hot['current']['temp']}{t})",
             f"Sabse thanda: {cold['place']['name']} ({cold['current']['temp']}{t})"]
    with_aq = [r for r in reports if r["aqi"]]
    if with_aq:
        clean = min(with_aq, key=lambda r: r["aqi"]["aqi"])
        parts.append(f"Sabse saaf hawa: {clean['place']['name']} (AQI {clean['aqi']['aqi']})")
    return "   |   ".join(parts)


# --------------------------------------------------------------------------
# Favorites, history, settings (weather_data.json)
# --------------------------------------------------------------------------
def load_data():
    raw = _read_json(DATA_FILE)
    if not isinstance(raw, dict):
        raw = {}

    def clean(items):
        if not isinstance(items, list):
            return []
        return [p for p in items if isinstance(p, dict) and {"name", "lat", "lon"} <= p.keys()]

    return {
        "favorites": clean(raw.get("favorites", [])),
        "history": clean(raw.get("history", [])),
        "units": raw.get("units") if raw.get("units") in UNITS else "metric",
        "theme": raw.get("theme") if raw.get("theme") in THEMES else "light",
    }


def save_data(data):
    _write_json(DATA_FILE, data)


def same_place(a, b):
    return round(a["lat"], 2) == round(b["lat"], 2) and round(a["lon"], 2) == round(b["lon"], 2)


def is_favorite(data, place):
    return any(same_place(p, place) for p in data["favorites"])


def toggle_favorite(data, place):
    """Add/remove a favorite. Returns True if the place is a favorite now."""
    if is_favorite(data, place):
        data["favorites"] = [p for p in data["favorites"] if not same_place(p, place)]
        return False
    data["favorites"].append(dict(place))
    return True


def add_history(data, place):
    data["history"] = [p for p in data["history"] if not same_place(p, place)]
    data["history"].insert(0, dict(place))
    del data["history"][MAX_HISTORY:]


# --------------------------------------------------------------------------
# Charts (matplotlib Figure fill karte hain - Tkinter/Flask se independent)
# --------------------------------------------------------------------------
def _style_axes(fig, axes, t):
    fig.patch.set_facecolor(t["card"])
    for ax in axes:
        ax.set_facecolor(t["card"])
        ax.tick_params(colors=t["fg"])
        for spine in ax.spines.values():
            spine.set_color(t["border"])


def draw_chart(fig, report, theme="light"):
    """Next 24 hours: temperature line + rain-chance bars."""
    t = THEMES.get(theme, THEMES["light"])
    fig.clear()
    hours = report["hourly"]
    if not hours:
        return
    unit = report["units"]["temp"]
    xs = list(range(len(hours)))
    temps = [h["temp"] for h in hours]
    rain = [h["rain"] for h in hours]

    ax = fig.add_subplot(111)
    ax_rain = ax.twinx()
    ax_rain.bar(xs, rain, color=t["bar"], alpha=0.3, width=0.8)
    ax_rain.set_ylim(0, 100)
    ax_rain.set_ylabel("Rain chance (%)", color=t["fg"])

    ax.set_zorder(ax_rain.get_zorder() + 1)  # temperature line bars ke upar
    ax.plot(xs, temps, color=t["line"], marker="o", linewidth=2)
    ax.set_ylabel(f"Temperature ({unit})", color=t["fg"])
    ax.grid(color=t["grid"], alpha=0.5)
    ax.margins(y=0.18)  # max/min labels ke liye jagah

    ticks = xs[::3]
    ax.set_xticks(ticks)
    ax.set_xticklabels([hours[i]["label"] for i in ticks])

    for idx in {temps.index(max(temps)), temps.index(min(temps))}:
        ax.annotate(f"{temps[idx]}{unit}", (xs[idx], temps[idx]), textcoords="offset points",
                    xytext=(0, 9), ha="center", fontsize=9, color=t["fg"])

    ax.set_title(f"Next 24 hours - {report['title']}", fontsize=11, color=t["fg"])
    _style_axes(fig, (ax, ax_rain), t)
    ax.patch.set_visible(False)  # neeche wale ax_rain ke bars dikhein
    fig.tight_layout()


def draw_compare_chart(fig, reports, theme="light"):
    """7-day max temperature, har city ki ek line."""
    t = THEMES.get(theme, THEMES["light"])
    fig.clear()
    if not reports:
        return
    palette = ["#e4572e", "#2a9d8f", "#3a86ff", "#9b5de5", "#f4a261"]
    unit = reports[0]["units"]["temp"]
    ax = fig.add_subplot(111)
    for i, r in enumerate(reports):
        ax.plot(range(len(r["days"])), [d["tmax"] for d in r["days"]], marker="o",
                linewidth=2, color=palette[i % len(palette)], label=r["place"]["name"])
    days = reports[0]["days"]
    ax.set_xticks(range(len(days)))
    ax.set_xticklabels([" ".join(d["date"].replace(",", "").split()[:2]) for d in days])
    ax.set_ylabel(f"Max temperature ({unit})", color=t["fg"])
    ax.set_title("7-day max temperature comparison", fontsize=11, color=t["fg"])
    ax.grid(color=t["grid"], alpha=0.5)
    ax.legend(facecolor=t["card"], edgecolor=t["border"], labelcolor=t["fg"])
    _style_axes(fig, (ax,), t)
    fig.tight_layout()


def hourly_summary(report):
    hours, unit = report["hourly"], report["units"]["temp"]
    if not hours:
        return ""
    hi = max(hours, key=lambda h: h["temp"])
    lo = min(hours, key=lambda h: h["temp"])
    wet = max(hours, key=lambda h: h["rain"])
    text = (f"High {hi['temp']}{unit} at {hi['label']}   |   "
            f"Low {lo['temp']}{unit} at {lo['label']}")
    if wet["rain"] > 0:
        text += f"   |   Max rain chance {wet['rain']}% at {wet['label']}"
    return text
