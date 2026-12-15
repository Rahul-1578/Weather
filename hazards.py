"""
Hazards near a place: GDACS cyclone and flood alerts, USGS earthquakes, and river flow (Open-Meteo Flood API).
All free, no keys. These are automatic summaries of public feeds: follow IMD, OSDMA and local authorities.
"""

import math
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone

import weather_core as core

GDACS_URL = "https://www.gdacs.org/gdacsapi/api/events/geteventlist/SEARCH"
USGS_URL = "https://earthquake.usgs.gov/fdsnws/event/1/query"
FLOOD_URL = "https://flood-api.open-meteo.com/v1/flood"
EVENT_NAMES = {"TC": "Tropical cyclone", "FL": "Flood"}


def _km(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def _https(url):
    return url if isinstance(url, str) and url.startswith("https://") else ""


def gdacs_events(lat, lon, radius_km=800, days=10):
    today = date.today()
    try:
        data = core.get_json(GDACS_URL, {"eventlist": "TC;FL", "alertlevel": "Green;Orange;Red",
                                         "fromdate": (today - timedelta(days=days)).isoformat(), "todate": today.isoformat()})
    except core.WeatherError:
        return []  # GDACS answers 404 when nothing happened in the window
    out = []
    for f in (data.get("features") or []) if isinstance(data, dict) else []:
        try:
            props, (elon, elat) = f["properties"], f["geometry"]["coordinates"][:2]
            elon, elat = float(elon), float(elat)  # polygons (nested lists) are skipped
        except (KeyError, TypeError, ValueError):
            continue
        km = _km(lat, lon, elat, elon)
        if km <= radius_km:
            out.append({"type": EVENT_NAMES.get(props.get("eventtype"), props.get("eventtype") or "Event"), "name": props.get("name") or "",
                        "level": str(props.get("alertlevel", "")).lower(), "country": props.get("country") or "", "km": round(km),
                        "info": (props.get("severitydata") or {}).get("severitytext", ""), "url": _https((props.get("url") or {}).get("report"))})
    return sorted(out, key=lambda e: ({"red": 0, "orange": 1}.get(e["level"], 2), e["km"]))[:5]


def quakes(lat, lon, radius_km=500, days=7, min_mag=3.0):
    try:
        data = core.get_json(USGS_URL, {"format": "geojson", "latitude": lat, "longitude": lon, "maxradiuskm": radius_km,
                                        "starttime": (date.today() - timedelta(days=days)).isoformat(), "minmagnitude": min_mag,
                                        "orderby": "time", "limit": 10})
    except core.WeatherError:
        return []
    out = []
    for f in (data.get("features") or []) if isinstance(data, dict) else []:
        try:
            p, (elon, elat) = f["properties"], f["geometry"]["coordinates"][:2]
            when = datetime.fromtimestamp(p["time"] / 1000, timezone.utc).strftime("%d %b %H:%M UTC")
            out.append({"mag": p.get("mag"), "place": p.get("place") or "", "time": when, "km": round(_km(lat, lon, float(elat), float(elon))), "url": _https(p.get("url"))})
        except (KeyError, TypeError, ValueError):
            continue
    return out


def river(lat, lon):
    """River discharge of the nearest river cell for the next 14 days compared with its normal (None if no river data)."""
    try:
        raw = core.get_json(FLOOD_URL, {"latitude": lat, "longitude": lon, "forecast_days": 14,
                                        "daily": "river_discharge,river_discharge_mean,river_discharge_max"})
    except core.WeatherError:
        return None
    d = (raw.get("daily") if isinstance(raw, dict) else None) or {}
    flow, means = d.get("river_discharge") or [], [m for m in (d.get("river_discharge_mean") or []) if m is not None]
    vals = [v for v in flow if v is not None]
    if not vals or not means:
        return None
    peak, normal = max(vals), (sum(means) / len(means)) or 1
    ratio = peak / normal
    return {"now": round(vals[0]), "peak": round(peak), "peak_date": d["time"][flow.index(peak)], "normal": round(normal),
            "level": "high" if ratio >= 2.5 else "elevated" if ratio >= 1.5 else "normal", "rising": peak > vals[0] * 1.2}


def get_hazards(lat, lon):
    with ThreadPoolExecutor(max_workers=3) as pool:
        ev, qk, rv = pool.submit(gdacs_events, lat, lon), pool.submit(quakes, lat, lon), pool.submit(river, lat, lon)
        events, quake_list, flow = ev.result(), qk.result(), rv.result()
    return {"events": events, "quakes": quake_list, "river": flow,
            "note": "Automatic summaries of GDACS, USGS and a global river model, not official warnings. Follow IMD, OSDMA and local authorities."}
