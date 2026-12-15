"""Farmer mode: soil moisture, water balance (rain vs evapotranspiration), spray window, simple advisories. Metric only."""

from datetime import date, timedelta

import weather_core as core

HOURLY = ("temperature_2m,relative_humidity_2m,wind_speed_10m,precipitation_probability,precipitation,"
          "soil_moisture_3_to_9cm,soil_moisture_9_to_27cm")


def _spray_window(h):
    """First stretch (max 4 h) of calm, dry, not-too-hot hours: wind 3-15 km/h, humidity 40%+, 32 C or less, no rain for 4 h."""
    n = len(h["time"])
    ok = []
    for i in range(n):
        wind, hum, temp = h["wind_speed_10m"][i], h["relative_humidity_2m"][i], h["temperature_2m"][i]
        chance = max([x or 0 for x in h["precipitation_probability"][i:i + 4]] or [0])
        wet = any((x or 0) > 0.1 for x in h["precipitation"][i:i + 4])
        ok.append(None not in (wind, hum, temp) and 3 <= wind <= 15 and hum >= 40 and temp <= 32 and chance < 30 and not wet)
    for i in range(n):
        if ok[i]:
            j = i
            while j + 1 < n and ok[j + 1] and j - i < 3:
                j += 1
            return h["time"][i], h["time"][j]
    return None


def _label(start, end, today):
    day = {today: "Today", (date.fromisoformat(today) + timedelta(days=1)).isoformat(): "Tomorrow"}.get(start[:10], start[:10])
    return f"{day} {start[11:16]} to {(int(end[11:13]) + 1) % 24:02d}:00"


def get_farm(lat, lon):
    raw = core.get_json(core.FORECAST_URL, {"latitude": lat, "longitude": lon, "timezone": "auto", "forecast_hours": 48,
                                            "forecast_days": 7, "hourly": HOURLY,
                                            "daily": "precipitation_sum,et0_fao_evapotranspiration,temperature_2m_max"})
    try:
        h, d = raw["hourly"], raw["daily"]
        times = h["time"]
        rain7 = sum(x or 0 for x in d["precipitation_sum"])
        et7 = sum(x or 0 for x in d["et0_fao_evapotranspiration"])
        hottest = max([x for x in d["temperature_2m_max"][:3] if x is not None] or [0])
        rain48 = sum(x or 0 for x in h["precipitation"])
        soil = [x for x in (h["soil_moisture_3_to_9cm"][0], h["soil_moisture_9_to_27cm"][0]) if x is not None]
        window = _spray_window(h)
    except (KeyError, TypeError, IndexError):
        raise core.WeatherError("Farm data isn’t available for this place right now.")
    moisture = sum(soil) / len(soil) if soil else None
    state = "unknown" if moisture is None else "dry" if moisture < 0.15 else "getting dry" if moisture < 0.25 else "good" if moisture < 0.40 else "very wet"
    balance = round(et7 - rain7, 1)

    advice = []
    if rain48 >= 25:
        advice.append("🌧️ Heavy rain is expected within 48 hours: hold irrigation and make sure fields can drain.")
    elif balance > 15 and (moisture is None or moisture < 0.25):
        advice.append("💧 Little rain for the water your crops will use: plan irrigation in the next 2 to 3 days.")
    elif moisture is not None and moisture < 0.15:
        advice.append("💧 Soil is dry: irrigate soon, in the early morning or evening.")
    else:
        advice.append("✅ Water looks adequate for now: no extra irrigation needed.")
    advice.append(f"🧪 Best spray window: {_label(window[0], window[1], times[0][:10])} (light wind, no rain, not too hot)."
                  if window else "🧪 No good spray window in the next 48 hours (wind, rain or heat): wait.")
    if hottest >= 38:
        advice.append("🔥 Very hot days ahead: irrigate in the evening and use mulch to protect roots.")
    return {"moisture_pct": None if moisture is None else round(moisture * 100), "moisture_state": state,
            "rain7": round(rain7, 1), "et7": round(et7, 1), "balance": balance, "advice": advice,
            "note": "General guidance. Soil type and crop stage change what is right, so check with your local KVK or agriculture officer."}
