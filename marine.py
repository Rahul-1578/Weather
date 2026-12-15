"""Sea conditions near the coast (wave height, period, direction, sea temperature) - Open-Meteo Marine API."""

import weather_core as core

MARINE_URL = "https://marine-api.open-meteo.com/v1/marine"

# (wave height limit in m, label, level, advice)
STATES = [
    (0.5, "Calm sea", "calm", "Good for a beach walk. Swim only where lifeguards allow."),
    (1.25, "Slight sea", "calm", "Good for a beach walk. Swim only where lifeguards allow."),
    (2.5, "Moderate sea", "moderate", "Moderate waves: swim with care and stay near lifeguards."),
    (4.0, "Rough sea", "rough", "Rough sea: avoid swimming and boating."),
    (float("inf"), "Very rough sea", "rough", "Very rough sea: stay away from the shore and follow INCOIS and local authority advisories."),
]


def get_marine(lat, lon, units="metric"):
    """Returns {"available": False} for inland places or when the marine model has no data."""
    try:
        raw = core.get_json(MARINE_URL, {"latitude": lat, "longitude": lon, "timezone": "auto", "forecast_days": 2,
                                         "current": "wave_height,wave_direction,wave_period,sea_surface_temperature",
                                         "hourly": "wave_height"})
    except core.WeatherError:
        return {"available": False}
    cur = (raw.get("current") if isinstance(raw, dict) else None) or {}
    height = cur.get("wave_height")
    if height is None:
        return {"available": False}
    hourly = [v for v in (((raw.get("hourly") or {}).get("wave_height")) or [])[:48] if v is not None]
    imperial = units == "imperial"
    conv = (lambda m: round(m * 3.281, 1)) if imperial else (lambda m: round(m, 1))
    sst = cur.get("sea_surface_temperature")
    if sst is not None and imperial:
        sst = sst * 9 / 5 + 32
    _, label, level, advice = next(s for s in STATES if height < s[0])
    direction, period = cur.get("wave_direction"), cur.get("wave_period")
    return {"available": True, "height": conv(height), "peak": conv(max(hourly + [height])), "unit": "ft" if imperial else "m",
            "state": label, "level": level, "advice": advice,
            "period": round(period) if period is not None else None,
            "from": core.compass(direction) if direction is not None else None,
            "sst": round(sst, 1) if sst is not None else None, "sst_unit": core.UNITS[units]["temp"],
            "note": "From a global wave model, not an official warning. Check INCOIS and local authority advisories before going to sea."}
