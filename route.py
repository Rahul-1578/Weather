"""Weather along a trip: 5 points on the straight line between two places, each at the time you would pass it."""

import math

import weather_core as core

SPEED_KMH, SAMPLES = 50, 5


def _km(a, b):
    p1, p2 = math.radians(a["lat"]), math.radians(b["lat"])
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(b["lon"] - a["lon"]) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def route_weather(origin, dest, units="metric"):
    total = _km(origin, dest)
    if not 1 <= total <= 1500:
        raise core.WeatherError("Choose two different places up to 1500 km apart.", "input")
    pts = [(origin["lat"] + (dest["lat"] - origin["lat"]) * i / (SAMPLES - 1), origin["lon"] + (dest["lon"] - origin["lon"]) * i / (SAMPLES - 1))
           for i in range(SAMPLES)]
    raw = core.get_json(core.FORECAST_URL, {
        "latitude": ",".join(f"{la:.3f}" for la, _ in pts), "longitude": ",".join(f"{lo:.3f}" for _, lo in pts),
        "hourly": "temperature_2m,precipitation_probability,weather_code", "forecast_hours": 24, "timezone": "auto",
        "temperature_unit": "fahrenheit" if units == "imperial" else "celsius"})
    items = [raw] if isinstance(raw, dict) else raw
    if not isinstance(items, list) or len(items) != SAMPLES:
        raise core.WeatherError("Route weather isn’t available right now.")
    stops = []
    try:
        for i, item in enumerate(items):
            km = total * i / (SAMPLES - 1)
            h = item["hourly"]
            k = min(round(km / SPEED_KMH), len(h["time"]) - 1)  # hours from now until we pass this point
            desc, icon = core.WMO_CODES.get(h["weather_code"][k], ("Unknown", "❓"))
            stops.append({"km": round(km), "eta": h["time"][k][11:16], "temp": h["temperature_2m"][k],
                          "rain": h["precipitation_probability"][k] or 0, "icon": icon, "desc": desc})
    except (KeyError, TypeError, IndexError):
        raise core.WeatherError("Route weather isn’t available right now.")
    wet = next((s for s in stops if s["rain"] >= 50), None)
    return {"from": origin["name"], "to": dest["name"], "km": round(total), "hours": round(total / SPEED_KMH, 1), "stops": stops,
            "unit": core.UNITS[units]["temp"],
            "headline": f"Rain is likely near km {wet['km']} around {core._h12(wet['eta'])}." if wet else "No rain expected along the way.",
            "note": "A straight line between the two places at 50 km/h. Real roads and speeds differ."}
