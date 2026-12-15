"""Wind field for the animated wind layer on the map: a grid of wind vectors from Open-Meteo (one multi-location request)."""

import math

import weather_core as core


def get_wind_grid(south, west, north, east, cols=12, rows=8):
    lats = [south + (north - south) * i / (rows - 1) for i in range(rows)]
    lons = [west + (east - west) * j / (cols - 1) for j in range(cols)]
    points = [(la, lo) for la in lats for lo in lons]  # row by row, starting at the south edge
    raw = core.get_json(core.FORECAST_URL, {"latitude": ",".join(f"{la:.3f}" for la, _ in points),
                                            "longitude": ",".join(f"{lo:.3f}" for _, lo in points),
                                            "current": "wind_speed_10m,wind_direction_10m", "wind_speed_unit": "ms"})
    items = [raw] if isinstance(raw, dict) else raw
    if not isinstance(items, list) or len(items) != len(points):
        raise core.WeatherError("Wind data isn’t available right now.")
    u, v = [], []
    for item in items:
        cur = (item.get("current") if isinstance(item, dict) else None) or {}
        speed, direction = cur.get("wind_speed_10m"), cur.get("wind_direction_10m")
        if speed is None or direction is None:
            u.append(0.0)
            v.append(0.0)
            continue
        rad = math.radians(direction)  # the direction the wind comes FROM; u points east, v points north
        u.append(round(-speed * math.sin(rad), 2))
        v.append(round(-speed * math.cos(rad), 2))
    return {"south": south, "west": west, "north": north, "east": east, "cols": cols, "rows": rows, "u": u, "v": v}


SCALARS = {"temperature": "temperature_2m", "cloud": "cloud_cover", "rain": "precipitation"}  # the map-value layers


def get_scalar_grid(south, west, north, east, kind, cols=12, rows=8):
    """A grid of one current value (temperature in C, cloud cover in %, rain in mm/h) for the map."""
    var = SCALARS.get(kind)
    if not var:
        raise core.WeatherError("Choose temperature, cloud or rain.", "input")
    lats = [south + (north - south) * i / (rows - 1) for i in range(rows)]
    lons = [west + (east - west) * j / (cols - 1) for j in range(cols)]
    points = [(la, lo) for la in lats for lo in lons]  # row by row, starting at the south edge
    raw = core.get_json(core.FORECAST_URL, {"latitude": ",".join(f"{la:.3f}" for la, _ in points),
                                            "longitude": ",".join(f"{lo:.3f}" for _, lo in points), "current": var})
    items = [raw] if isinstance(raw, dict) else raw
    if not isinstance(items, list) or len(items) != len(points):
        raise core.WeatherError("Map data isn’t available right now.")
    values = []
    for item in items:
        v = ((item.get("current") if isinstance(item, dict) else None) or {}).get(var)
        values.append(None if v is None else round(v, 1))
    return {"kind": kind, "south": south, "west": west, "north": north, "east": east, "cols": cols, "rows": rows, "values": values}
