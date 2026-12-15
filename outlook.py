"""
30-day outlook.
Days 1-16  : official forecast (Open-Meteo gives at most 16 days).
Days 17-30 : estimate = climate normal for that date (average of the last 10 years, +/-3 days)
             nudged by how far the last 14 days were from normal; the nudge fades over time.
Beyond ~2 weeks no model can predict individual days, so the estimate is a trend, not a forecast.
"""

import math
from datetime import date, timedelta

import weather_core as core

ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
YEARS, WINDOW, PAST, FORECAST = 10, 3, 14, 16


def _climatology(daily):
    """{(month, day): {"tmax": [...], "tmin": [...], "wet": [...]}} from archive daily data."""
    table = {}
    for t, hi, lo, rain in zip(daily["time"], daily["temperature_2m_max"], daily["temperature_2m_min"],
                               daily["precipitation_sum"]):
        if hi is None or lo is None:
            continue
        d = date.fromisoformat(t)
        e = table.setdefault((d.month, d.day), {"tmax": [], "tmin": [], "wet": []})
        e["tmax"].append(hi)
        e["tmin"].append(lo)
        e["wet"].append(1.0 if (rain or 0) >= 1 else 0.0)
    return table


def _normal(table, day):
    """Climate normal for a date: mean over +/-WINDOW days across all years (None if no data)."""
    vals = {"tmax": [], "tmin": [], "wet": []}
    for off in range(-WINDOW, WINDOW + 1):
        near = day + timedelta(days=off)
        e = table.get((near.month, near.day))
        if e:
            for k in vals:
                vals[k] += e[k]
    return {k: sum(v) / len(v) for k, v in vals.items()} if vals["tmax"] else None


def outlook_30(lat, lon, units="metric"):
    unit_param = "fahrenheit" if units == "imperial" else "celsius"
    fc = core.get_json(core.FORECAST_URL, {
        "latitude": lat, "longitude": lon, "timezone": "auto", "past_days": PAST, "forecast_days": FORECAST,
        "temperature_unit": unit_param,
        "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max"})
    try:
        d = fc["daily"]
        times, hi, lo, pop = d["time"], d["temperature_2m_max"], d["temperature_2m_min"], d["precipitation_probability_max"]
    except (KeyError, TypeError):
        raise core.WeatherError("Outlook data is unavailable right now.")
    if len(times) < PAST + FORECAST:
        raise core.WeatherError("Outlook data is unavailable right now.")

    first = date.fromisoformat(times[PAST])  # today at the place
    end = first - timedelta(days=7)           # the archive lags a few days behind
    ar = core.get_json(ARCHIVE_URL, {
        "latitude": lat, "longitude": lon, "timezone": "auto", "temperature_unit": unit_param,
        "start_date": (end - timedelta(days=365 * YEARS)).isoformat(), "end_date": end.isoformat(),
        "daily": "temperature_2m_max,temperature_2m_min,precipitation_sum"})
    try:
        table = _climatology(ar["daily"])
    except (KeyError, TypeError):
        raise core.WeatherError("Climate history is unavailable for this place.")

    # how much warmer/cooler than normal were the last 14 days?
    hot, cold = [], []
    for i in range(PAST):
        n = _normal(table, date.fromisoformat(times[i]))
        if n and hi[i] is not None and lo[i] is not None:
            hot.append(hi[i] - n["tmax"])
            cold.append(lo[i] - n["tmin"])
    anom_hi = sum(hot) / len(hot) if hot else 0.0
    anom_lo = sum(cold) / len(cold) if cold else 0.0

    days = []
    for i in range(PAST, PAST + FORECAST):
        n = _normal(table, date.fromisoformat(times[i]))
        if n is None:
            raise core.WeatherError("Not enough climate history for this place.")
        days.append({"date": times[i], "source": "forecast", "rain": pop[i] or 0,
                     "tmax": round(hi[i] if hi[i] is not None else n["tmax"], 1),
                     "tmin": round(lo[i] if lo[i] is not None else n["tmin"], 1)})
    for k in range(30 - FORECAST):
        day = first + timedelta(days=FORECAST + k)
        n = _normal(table, day)
        if n is None:
            raise core.WeatherError("Not enough climate history for this place.")
        w = 0.6 * math.exp(-k / 7)  # the recent anomaly fades with time
        days.append({"date": day.isoformat(), "source": "estimate", "rain": round(n["wet"] * 100),
                     "tmax": round(n["tmax"] + w * anom_hi, 1), "tmin": round(n["tmin"] + w * anom_lo, 1)})

    weeks = []
    for a in range(0, 30, 7):
        chunk = days[a:a + 7]
        weeks.append({"label": f"Days {a + 1}–{a + len(chunk)}",
                      "tmax": round(sum(x["tmax"] for x in chunk) / len(chunk), 1),
                      "tmin": round(sum(x["tmin"] for x in chunk) / len(chunk), 1),
                      "rainy_days": round(sum(x["rain"] for x in chunk) / 100, 1)})

    unit = core.UNITS[units]["temp"]
    anom = (anom_hi + anom_lo) / 2
    nudge = f", nudged by the last two weeks being {abs(anom):.1f}{unit} {'warmer' if anom > 0 else 'cooler'} than normal" if abs(anom) >= 0.5 else ""
    return {"unit": unit, "days": days, "weeks": weeks, "anomaly": round(anom, 1),
            "note": (f"Days 1–{FORECAST} are the official forecast. Beyond about two weeks no model can predict individual days, "
                     f"so days {FORECAST + 1}–30 show what is typical for those dates over the last {YEARS} years{nudge}. "
                     "Treat them as a trend, not a forecast.")}


def past_vs_normal(lat, lon, units="metric", days=30):
    """The last `days` days (highs and lows) next to the normal for those dates (10-year average)."""
    unit_param = "fahrenheit" if units == "imperial" else "celsius"
    fc = core.get_json(core.FORECAST_URL, {"latitude": lat, "longitude": lon, "timezone": "auto", "past_days": days, "forecast_days": 1,
                                           "temperature_unit": unit_param, "daily": "temperature_2m_max,temperature_2m_min"})
    try:
        d = fc["daily"]
        times, hi, lo = d["time"], d["temperature_2m_max"], d["temperature_2m_min"]
        end = date.fromisoformat(times[min(days, len(times) - 1)]) - timedelta(days=7)
    except (KeyError, TypeError, IndexError):
        raise core.WeatherError("Past weather data is unavailable right now.")
    ar = core.get_json(ARCHIVE_URL, {"latitude": lat, "longitude": lon, "timezone": "auto", "temperature_unit": unit_param,
                                     "start_date": (end - timedelta(days=365 * YEARS)).isoformat(), "end_date": end.isoformat(),
                                     "daily": "temperature_2m_max,temperature_2m_min,precipitation_sum"})
    try:
        table = _climatology(ar["daily"])
    except (KeyError, TypeError):
        raise core.WeatherError("Climate history is unavailable for this place.")
    rows = []
    for i, t in enumerate(times[:days]):
        n = _normal(table, date.fromisoformat(t))
        if n and hi[i] is not None and lo[i] is not None:
            rows.append({"date": t, "tmax": round(hi[i], 1), "tmin": round(lo[i], 1), "nmax": round(n["tmax"], 1), "nmin": round(n["tmin"], 1)})
    if len(rows) < 10:
        raise core.WeatherError("Not enough history for this place.")
    anomaly = sum((r["tmax"] - r["nmax"] + r["tmin"] - r["nmin"]) / 2 for r in rows) / len(rows)
    return {"unit": core.UNITS[units]["temp"], "days": rows, "anomaly": round(anomaly, 1)}


def normal_today(lat, lon, units="metric", window=3):
    """Average and record highs/lows for today's date (+/- `window` days) over the last 10 years."""
    unit_param = "fahrenheit" if units == "imperial" else "celsius"
    today = date.today()
    end = today - timedelta(days=7)
    ar = core.get_json(ARCHIVE_URL, {"latitude": lat, "longitude": lon, "timezone": "auto", "temperature_unit": unit_param,
                                     "start_date": (end - timedelta(days=365 * YEARS)).isoformat(), "end_date": end.isoformat(),
                                     "daily": "temperature_2m_max,temperature_2m_min"})
    try:
        d = ar["daily"]
        rows = list(zip(d["time"], d["temperature_2m_max"], d["temperature_2m_min"]))
    except (KeyError, TypeError):
        raise core.WeatherError("Climate history is unavailable for this place.")
    doy = today.timetuple().tm_yday
    highs, lows = [], []
    for t, hi, lo in rows:
        if hi is None or lo is None:
            continue
        day = date.fromisoformat(t)
        gap = abs(day.timetuple().tm_yday - doy)
        if min(gap, 365 - gap) <= window:
            highs.append((hi, day.year))
            lows.append((lo, day.year))
    if len(highs) < 20:
        raise core.WeatherError("Not enough history for this place.")
    top, bottom = max(highs), min(lows)
    return {"unit": core.UNITS[units]["temp"], "years": len({y for _, y in highs}),
            "normal_high": round(sum(h for h, _ in highs) / len(highs), 1), "normal_low": round(sum(v for v, _ in lows) / len(lows), 1),
            "record_high": {"value": round(top[0], 1), "year": top[1]}, "record_low": {"value": round(bottom[0], 1), "year": bottom[1]}}
