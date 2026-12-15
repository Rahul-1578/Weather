"""Hourly air-quality outlook for the next 48 hours, plus pollen where the model has it (mostly Europe)."""

import weather_core as core

POLLEN = ["alder_pollen", "birch_pollen", "grass_pollen", "mugwort_pollen", "olive_pollen", "ragweed_pollen"]


def get_aqi_forecast(lat, lon):
    raw = core.get_json(core.AQ_URL, {"latitude": lat, "longitude": lon, "timezone": "auto", "forecast_hours": 48,
                                      "hourly": ",".join(["us_aqi"] + POLLEN)})
    try:
        h = raw["hourly"]
        times, aqi = h["time"], h["us_aqi"]
    except (KeyError, TypeError):
        raise core.WeatherError("The air quality forecast isn’t available right now.")
    hours = [{"label": t[11:16], "aqi": round(a), "color": core.aqi_level(a)[2]} for t, a in zip(times, aqi) if a is not None]
    if not hours:
        raise core.WeatherError("The air quality forecast isn’t available right now.")
    pollen = {}
    for key in POLLEN:
        values = [v for v in (h.get(key) or []) if v is not None]
        if values and max(values) > 0:
            peak = max(values)
            pollen[key.replace("_pollen", "").title()] = {"peak": round(peak), "level": "very high" if peak >= 200 else "high" if peak >= 50 else "moderate" if peak >= 10 else "low"}
    return {"hours": hours, "best": min(hours, key=lambda x: x["aqi"]), "worst": max(hours, key=lambda x: x["aqi"]), "pollen": pollen}
