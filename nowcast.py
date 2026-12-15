"""
"Rain starts in 25 minutes": next 2 hours from Open-Meteo 15-minute precipitation.
Outside Europe/North America those 15-minute values are interpolated from the hourly forecast,
so the timing is approximate there (the note says so).
"""

import weather_core as core

STEPS = 8        # 8 x 15 min = 2 hours
WET_MM = 0.1     # mm per 15 min that counts as rain


def get_nowcast(lat, lon):
    raw = core.get_json(core.FORECAST_URL, {"latitude": lat, "longitude": lon, "minutely_15": "precipitation",
                                            "forecast_minutely_15": STEPS, "timezone": "auto"})
    try:
        times, mm = raw["minutely_15"]["time"], raw["minutely_15"]["precipitation"]
    except (KeyError, TypeError):
        raise core.WeatherError("Short-range rain data isn’t available here right now.")
    steps = [{"label": t[11:16], "mm": round(v or 0, 2)} for t, v in zip(times, mm)][:STEPS]
    if not steps:
        raise core.WeatherError("Short-range rain data isn’t available here right now.")
    wet = [s["mm"] >= WET_MM for s in steps]
    if wet[0]:
        k = next((i for i, w in enumerate(wet) if not w), None)
        headline = f"Rain should ease in about {k * 15} minutes." if k else "Rain is expected to continue for the next 2 hours."
    else:
        k = next((i for i, w in enumerate(wet) if w), None)
        headline = f"Rain may start in about {k * 15} minutes." if k else "No rain expected in the next 2 hours."
    peak = max(s["mm"] for s in steps) * 4  # mm per hour
    return {"steps": steps, "headline": headline, "peak_mm_per_h": round(peak, 1),
            "intensity": "heavy" if peak >= 7.6 else "moderate" if peak >= 2.5 else "light" if peak >= 0.4 else "none",
            "note": "Estimated from 15-minute forecast data. Outside Europe and North America it is interpolated from the hourly forecast, so timing is approximate."}
