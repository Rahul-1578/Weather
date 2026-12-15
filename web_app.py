"""
Weather Forecast - Web version (Flask)
--------------------------------------
Same weather_core.py use karta hai, upar se apni REST API + HTML page.

Run (local):
    python web_app.py            -> http://127.0.0.1:5000

Deploy (Render / Railway / PythonAnywhere):
    pip install gunicorn
    gunicorn web_app:app

Endpoints:
    GET /                                   HTML page
    GET /api/weather?city=Delhi&units=metric
    GET /api/weather?lat=28.6&lon=77.2&name=Delhi
    GET /api/compare?cities=Delhi,Mumbai,Pune
    GET /chart/hourly.png?city=Delhi&theme=dark
    GET /chart/compare.png?cities=Delhi,Mumbai
Favorites / history / theme browser ke localStorage me save hote hain (har visitor ke apne).
"""

import io
import os
import secrets
import threading
import time
from datetime import date, timedelta

from flask import Flask, Response, jsonify, render_template, request, send_from_directory, session

import accounts
import ask
import aqi_forecast
import farm
import hazards
import marine
import ml_predict
import nowcast
import outlook
import push_service
import route
import telegram_bot
import sync_db
import trip
import wind
import weather_core as core

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 64 * 1024  # sync payloads are tiny
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)  # set SECRET_KEY so sign-in works across workers and restarts
app.config.update(SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE") == "1",
                  PERMANENT_SESSION_LIFETIME=timedelta(days=30))

MEM_TTL = 600  # seconds - same city baar-baar aaye to API call nahi hoti
_mem = {}
_mem_lock = threading.Lock()


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def _mem_get(key, ttl=MEM_TTL):
    with _mem_lock:
        hit = _mem.get(key)
        if hit and time.time() - hit[0] < ttl:
            return hit[1]
    return None


def _mem_put(key, value):
    with _mem_lock:
        _mem[key] = (time.time(), value)
        if len(_mem) > 200:  # purane entries hatao
            for k in sorted(_mem, key=lambda k: _mem[k][0])[:50]:
                del _mem[k]


def units_arg():
    return "imperial" if request.args.get("units") == "imperial" else "metric"


def theme_arg():
    return "dark" if request.args.get("theme") == "dark" else "light"


def place_from_request():
    args = request.args
    if "lat" in args and "lon" in args:
        try:
            lat, lon = float(args["lat"]), float(args["lon"])
        except ValueError:
            raise core.WeatherError("lat aur lon number hone chahiye.", "input")
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise core.WeatherError("lat/lon range se bahar hain.", "input")
        return {
            "name": (args.get("name") or "My location")[:80],
            "region": args.get("region", "")[:80],
            "country": args.get("country", "")[:80],
            "lat": lat,
            "lon": lon,
        }
    return core.geocode(args.get("city", ""), use_cache=False)


def cached_report(place, units):
    key = ("report", core.cache_key(place, units))
    report = _mem_get(key)
    if report is None:
        report = core.get_report_for_place(place, units, use_cache=False)
        _mem_put(key, report)
    return report


def cities_arg():
    return [n.strip() for n in request.args.get("cities", "").split(",") if n.strip()]


def cached_compare(names, units):
    key = ("compare", tuple(n.lower() for n in names), units)
    result = _mem_get(key)
    if result is None:
        result = core.compare_cities(names, units, use_cache=False)
        _mem_put(key, result)
    return result


def png_response(fig):
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=100)
    return Response(buf.getvalue(), mimetype="image/png", headers={"Cache-Control": "no-store"})


# --------------------------------------------------------------------------
# routes
# --------------------------------------------------------------------------
_hits = {}  # (ip, bucket) -> recent request times
LIMITS = {"ask": (10, 60), "api": (120, 60)}  # requests per window (seconds); /api/ask can cost money, so it is stricter
CSP = "; ".join([
    "default-src 'self'", "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://accounts.google.com",
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com https://cdn.jsdelivr.net https://accounts.google.com", "font-src https://fonts.gstatic.com",
    "img-src 'self' data: blob: https://*.tile.openstreetmap.org https://api.maptiler.com https://*.rainviewer.com https://cdn.jsdelivr.net",
    "connect-src 'self' https://api.rainviewer.com https://accounts.google.com", "frame-src https://accounts.google.com",
    "worker-src 'self'", "object-src 'none'", "base-uri 'self'"])


@app.before_request
def rate_limit():
    if os.environ.get("RATE_LIMIT") == "0" or not request.path.startswith("/api/"):
        return None
    bucket = "ask" if request.path == "/api/ask" else "api"
    limit, window = LIMITS[bucket]
    ip = (request.headers.get("X-Forwarded-For", "").split(",")[0].strip() if os.environ.get("TRUST_PROXY") == "1" else "") or request.remote_addr or "?"
    now = time.time()
    with _mem_lock:
        recent = [t for t in _hits.get((ip, bucket), []) if now - t < window]
        if len(recent) >= limit:
            _hits[(ip, bucket)] = recent
            return jsonify(error="Too many requests. Please wait a minute and try again."), 429
        _hits[(ip, bucket)] = recent + [now]
        if len(_hits) > 5000:  # forget old visitors
            for k in [k for k, v in _hits.items() if not v or now - v[-1] > 60][:1000]:
                del _hits[k]
    return None


@app.after_request
def security_headers(resp):
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    resp.headers.setdefault("Permissions-Policy", "geolocation=(self), microphone=(self), camera=()")
    # Report-Only by default (the browser console lists anything that would be blocked); set CSP_ENFORCE=1 to enforce it
    resp.headers.setdefault("Content-Security-Policy" if os.environ.get("CSP_ENFORCE") == "1" else "Content-Security-Policy-Report-Only", CSP)
    if os.environ.get("CORS_ORIGIN") and request.path.startswith("/api/"):
        resp.headers["Access-Control-Allow-Origin"] = os.environ["CORS_ORIGIN"]
        resp.headers["Vary"] = "Origin"
    return resp


@app.errorhandler(core.WeatherError)
def handle_weather_error(err):
    status = {"input": 400, "not_found": 404}.get(err.kind, 502)
    return jsonify(error=str(err)), status


@app.get("/")
def index():
    return render_template("index.html")


@app.get("/api/weather")
def api_weather():
    place, units = place_from_request(), units_arg()
    if request.args.get("fresh") == "1":  # pull-to-refresh / Refresh button
        with _mem_lock:
            _mem.pop(("report", core.cache_key(place, units)), None)
    report = cached_report(place, units)
    return jsonify({**report, "hourly_summary": core.hourly_summary(report),
                    "summary": core.summary_tips(report), "alerts": core.weather_alerts(report),
                    "activities": core.activity_scores(report), "outfit": core.outfit(report)})


@app.get("/api/compare")
def api_compare():
    reports, errors = cached_compare(cities_arg(), units_arg())
    return jsonify(
        columns=core.COMPARE_COLUMNS,
        rows=core.comparison_rows(reports),
        summary=core.comparison_summary(reports),
        errors=[{"city": name, "error": message} for name, message in errors],
    )


@app.get("/chart/hourly.png")
def chart_hourly():
    report = cached_report(place_from_request(), units_arg())
    from matplotlib.figure import Figure  # loaded on first use: keeps startup fast
    fig = Figure(figsize=(8, 4.2))
    core.draw_chart(fig, report, theme_arg())
    return png_response(fig)


@app.get("/chart/compare.png")
def chart_compare():
    reports, _ = cached_compare(cities_arg(), units_arg())
    from matplotlib.figure import Figure
    fig = Figure(figsize=(8, 4.0))
    core.draw_compare_chart(fig, reports, theme_arg())
    return png_response(fig)


@app.get("/api/suggest")
def api_suggest():
    q = request.args.get("q", "").strip()[:60]
    key = ("suggest", q.lower())
    items = _mem_get(key)
    if items is None:
        items = core.suggest_places(q)
        if items:
            _mem_put(key, items)
    return jsonify(items)


@app.get("/api/predict")
def api_predict():
    place, units = place_from_request(), units_arg()
    key = ("predict", core.cache_key(place, units))
    result = _mem_get(key)
    if result is None:
        result = ml_predict.predict_tomorrow(place["lat"], place["lon"], units)
        _mem_put(key, result)
    return jsonify(result)


@app.route("/api/sync/<code>", methods=["GET", "PUT", "POST"])
def api_sync(code):
    """GET = read, PUT = replace, POST = merge with what is stored."""
    if code == "me":  # the signed-in account's own lists
        user = session.get("user")
        if not user:
            return jsonify(error="Sign in first."), 401
        code = accounts.sync_code(user["sub"])
    if not sync_db.CODE_RE.match(code):
        return jsonify(error="That sync code isn’t valid."), 400
    if request.method == "GET":
        return jsonify(sync_db.load(code))
    body = request.get_json(silent=True) or {}
    return jsonify(sync_db.save(code, body.get("favorites", []), body.get("history", []), merge=request.method == "POST"))


@app.get("/api/config")
def api_config():
    """Browser-safe settings. MAPTILER_KEY is optional: with it the radar map gets MapTiler's dark basemap."""
    return jsonify(maptilerKey=os.environ.get("MAPTILER_KEY", ""), googleClientId=accounts.client_id(), emailEnabled=accounts.email_enabled())


@app.get("/api/nowcast")
def api_nowcast():
    place = place_from_request()
    key = ("nowcast", core.cache_key(place, "metric"))
    result = _mem_get(key, 300)
    if result is None:
        result = nowcast.get_nowcast(place["lat"], place["lon"])
        _mem_put(key, result)
    return jsonify(result)


@app.get("/api/push/key")
def api_push_key():
    return jsonify(publicKey=os.environ.get("VAPID_PUBLIC_KEY", "") if push_service.enabled() else "")


@app.post("/api/push/subscribe")
def api_push_subscribe():
    if not push_service.enabled():
        return jsonify(error="Push notifications aren’t set up on this server."), 501
    body = request.get_json(silent=True) or {}
    try:
        push_service.subscribe(body.get("subscription"), body.get("place"), body.get("units"), prefs=body.get("prefs"))
    except ValueError as err:
        return jsonify(error=str(err)), 400
    return jsonify(ok=True)


@app.post("/api/push/unsubscribe")
def api_push_unsubscribe():
    push_service.unsubscribe((request.get_json(silent=True) or {}).get("endpoint", ""))
    return jsonify(ok=True)


@app.get("/api/marine")
def api_marine():
    place, units = place_from_request(), units_arg()
    key = ("marine", core.cache_key(place, units))
    result = _mem_get(key, 1800)
    if result is None:
        result = marine.get_marine(place["lat"], place["lon"], units)
        _mem_put(key, result)
    return jsonify(result)


@app.get("/api/farm")
def api_farm():
    place = place_from_request()
    key = ("farm", core.cache_key(place, "metric"))
    result = _mem_get(key, 1800)
    if result is None:
        result = farm.get_farm(place["lat"], place["lon"])
        _mem_put(key, result)
    return jsonify(result)


@app.get("/api/aqi-forecast")
def api_aqi_forecast():
    place = place_from_request()
    key = ("aqif", core.cache_key(place, "metric"))
    result = _mem_get(key, 1800)
    if result is None:
        result = aqi_forecast.get_aqi_forecast(place["lat"], place["lon"])
        _mem_put(key, result)
    return jsonify(result)


@app.get("/api/past")
def api_past():
    place, units = place_from_request(), units_arg()
    key = ("past", core.cache_key(place, units))
    result = _mem_get(key, 6 * 3600)
    if result is None:
        result = outlook.past_vs_normal(place["lat"], place["lon"], units)
        _mem_put(key, result)
    return jsonify(result)


@app.get("/healthz")
def healthz():
    """For hosting health checks, and a quick look at which optional features this server has switched on."""
    return jsonify(ok=True, features={"push": push_service.enabled(), "email": accounts.email_enabled(), "google_sign_in": bool(accounts.client_id()),
                                      "telegram": telegram_bot.enabled(), "ai_answers": bool(os.environ.get("ANTHROPIC_API_KEY")),
                                      "maptiler": bool(os.environ.get("MAPTILER_KEY"))})


@app.get("/privacy")
def privacy():
    return render_template("privacy.html")


@app.get("/robots.txt")
def robots():
    return Response("User-agent: *\nAllow: /\nDisallow: /api/\nDisallow: /chart/\n", mimetype="text/plain")


@app.get("/api/wind")
def api_wind():
    try:
        s, w, n, e = (float(request.args[k]) for k in ("south", "west", "north", "east"))
    except (KeyError, ValueError):
        raise core.WeatherError("Give south, west, north and east as numbers.", "input")
    if not (-85 <= s < n <= 85 and -180 <= w < e <= 180 and n - s <= 60 and e - w <= 90):
        raise core.WeatherError("That map area is outside the supported range.", "input")
    s, w, n, e = (round(v, 1) for v in (s, w, n, e))
    key = ("wind", s, w, n, e)
    result = _mem_get(key, 1800)
    if result is None:
        result = wind.get_wind_grid(s, w, n, e)
        _mem_put(key, result)
    return jsonify(result)


@app.get("/api/grid")
def api_grid():
    try:
        s, w, n, e = (float(request.args[k]) for k in ("south", "west", "north", "east"))
    except (KeyError, ValueError):
        raise core.WeatherError("Give south, west, north and east as numbers.", "input")
    if not (-85 <= s < n <= 85 and -180 <= w < e <= 180 and n - s <= 60 and e - w <= 90):
        raise core.WeatherError("That map area is outside the supported range.", "input")
    kind, s, w, n, e = request.args.get("kind", ""), round(s, 1), round(w, 1), round(n, 1), round(e, 1)
    key = ("grid", kind, s, w, n, e)
    result = _mem_get(key, 900)
    if result is None:
        result = wind.get_scalar_grid(s, w, n, e, kind)
        _mem_put(key, result)
    return jsonify(result)


@app.get("/api/normal")
def api_normal():
    place, units = place_from_request(), units_arg()
    key = ("normal", core.cache_key(place, units), date.today().isoformat())
    result = _mem_get(key, 24 * 3600)
    if result is None:
        result = outlook.normal_today(place["lat"], place["lon"], units)
        _mem_put(key, result)
    return jsonify(result)


@app.get("/api/trip")
def api_trip():
    place, units = place_from_request(), units_arg()
    key = ("trip", core.cache_key(place, units))
    result = _mem_get(key, 24 * 3600)
    if result is None:
        result = trip.best_months(place["lat"], place["lon"], units)
        _mem_put(key, result)
    return jsonify(result)


def _public(user):
    return None if not user else {"email": user["email"], "name": user["name"], "emailSubscribed": accounts.is_subscribed(user["sub"])}


@app.get("/api/me")
def api_me():
    return jsonify(user=_public(session.get("user")))


@app.post("/api/auth/google")
def api_auth_google():
    try:
        user = accounts.verify_google(str((request.get_json(silent=True) or {}).get("credential", "")))
    except ValueError as err:
        return jsonify(error=str(err)), 401
    session.permanent = True
    session["user"] = user
    return jsonify(user=_public(user))


@app.post("/api/auth/logout")
def api_logout():
    session.clear()
    return jsonify(ok=True)


@app.post("/api/email/subscribe")
def api_email_subscribe():
    user = session.get("user")
    if not user:
        return jsonify(error="Sign in first."), 401
    if not accounts.email_enabled():
        return jsonify(error="Email isn’t set up on this server."), 501
    body = request.get_json(silent=True) or {}
    try:
        accounts.subscribe(user, body.get("place"), body.get("units"))
    except ValueError as err:
        return jsonify(error=str(err)), 400
    return jsonify(ok=True)


@app.post("/api/email/unsubscribe")
def api_email_unsubscribe():
    user = session.get("user")
    if not user:
        return jsonify(error="Sign in first."), 401
    accounts.unsubscribe(user["sub"])
    return jsonify(ok=True)


@app.get("/.well-known/assetlinks.json")
def assetlinks():
    """Android (Play Store) app: put the JSON that Bubblewrap prints into the ASSETLINKS_JSON environment variable."""
    data = os.environ.get("ASSETLINKS_JSON", "")
    return Response(data, mimetype="application/json") if data else (jsonify(error="Not configured."), 404)


@app.get("/api/ask")
def api_ask():
    question = request.args.get("q", "").strip()[:200]
    if not question:
        raise core.WeatherError("Type a question first.", "input")
    text, source = ask.answer_smart(question, cached_report(place_from_request(), units_arg()))
    return jsonify(answer=text, source=source)


@app.get("/api/route")
def api_route():
    a, b, units = request.args.get("from", "").strip(), request.args.get("to", "").strip(), units_arg()
    key = ("route", a.lower(), b.lower(), units)
    result = _mem_get(key)
    if result is None:
        result = route.route_weather(core.geocode(a, use_cache=False), core.geocode(b, use_cache=False), units)
        _mem_put(key, result)
    return jsonify(result)


PLACE = [("city", "City name (or use lat and lon)"), ("lat", "Latitude"), ("lon", "Longitude"), ("units", "metric or imperial")]
ENDPOINTS = [
    ("/api/weather", "Current weather, hourly, 7 days, alerts, activities, outfit", PLACE),
    ("/api/suggest", "City autocomplete", [("q", "Text to complete")]),
    ("/api/compare", "Compare 2 to 5 cities", [("cities", "Comma separated names"), ("units", "metric or imperial")]),
    ("/api/nowcast", "Rain in the next 2 hours", PLACE), ("/api/outlook", "30-day outlook", PLACE),
    ("/api/aqi-forecast", "Air quality, next 48 hours", PLACE), ("/api/past", "Last 30 days vs normal", PLACE),
    ("/api/trip", "Best time to visit", PLACE), ("/api/marine", "Sea conditions", PLACE), ("/api/farm", "Farmer mode", PLACE),
    ("/api/hazards", "Cyclone, flood, earthquake and river alerts nearby", PLACE),
    ("/api/wind", "Wind grid", [("south", ""), ("west", ""), ("north", ""), ("east", "")]),
    ("/api/route", "Weather along a trip", [("from", "Place name"), ("to", "Place name"), ("units", "")]),
    ("/api/ask", "Ask a weather question", PLACE + [("q", "The question")]),
]


@app.get("/openapi.json")
def openapi():
    errors = {"400": {"description": "Bad input"}, "429": {"description": "Too many requests"}, "502": {"description": "A weather service is unavailable"}}
    paths = {p: {"get": {"summary": s, "parameters": [{"name": n, "in": "query", "schema": {"type": "string"}, "description": d} for n, d in params],
                         "responses": dict({"200": {"description": "JSON"}}, **errors)}} for p, s, params in ENDPOINTS}
    return jsonify(openapi="3.0.3", info={"title": "Weather Forecast API", "version": "1.0"}, paths=paths)


@app.get("/docs")
def docs():
    return Response('''<!doctype html><html lang="en"><head><meta charset="utf-8"><title>Weather Forecast API docs</title>
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/swagger-ui-dist@5.17.14/swagger-ui.css"></head>
<body><div id="ui"></div><script src="https://cdn.jsdelivr.net/npm/swagger-ui-dist@5.17.14/swagger-ui-bundle.js"></script>
<script>SwaggerUIBundle({ url: "/openapi.json", dom_id: "#ui" });</script></body></html>''', mimetype="text/html")


@app.get("/api/hazards")
def api_hazards():
    place = place_from_request()
    key = ("hazards", round(place["lat"], 1), round(place["lon"], 1))
    result = _mem_get(key, 1800)
    if result is None:
        result = hazards.get_hazards(place["lat"], place["lon"])
        _mem_put(key, result)
    return jsonify(result)


@app.get("/api/outlook")
def api_outlook():
    place, units = place_from_request(), units_arg()
    key = ("outlook", core.cache_key(place, units))
    result = _mem_get(key, 6 * 3600)  # climate data changes slowly
    if result is None:
        result = outlook.outlook_30(place["lat"], place["lon"], units)
        _mem_put(key, result)
    return jsonify(result)


# PWA: service worker must be served from the site root to control every page
@app.get("/sw.js")
def service_worker():
    return send_from_directory(app.static_folder, "sw.js", mimetype="application/javascript", max_age=0)


@app.get("/manifest.webmanifest")
def manifest():
    return send_from_directory(app.static_folder, "manifest.webmanifest", mimetype="application/manifest+json")


if push_service.enabled():
    push_service.start_worker()  # rain / morning / severe-weather pushes to subscribed devices


if accounts.email_enabled():
    accounts.start_worker()  # daily email summaries


if telegram_bot.enabled() and os.environ.get("TELEGRAM_POLLING", "1") == "1":
    telegram_bot.start_worker()  # Telegram bot (polling: run in one process only)


if __name__ == "__main__":
    app.run(debug=True)
