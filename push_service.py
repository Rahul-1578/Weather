"""
Web Push: rain alert, morning summary and severe-weather alert, delivered even when the app is closed.
Needs VAPID keys (python make_vapid.py) in VAPID_PUBLIC_KEY / VAPID_PRIVATE_KEY and `pip install pywebpush`.
Subscriptions live in the same SQLite file as sync_db. A background thread checks every 10 minutes.
"""

import json
import os
import sqlite3
import threading
import time
from contextlib import closing

import sync_db
import weather_core as core

DAILY_HOUR, DAILY_WINDOW, INTERVAL = 7, 3, 600  # morning summary between 07:00 and 09:59 local time of the city


def enabled():
    return bool(os.environ.get("VAPID_PRIVATE_KEY") and os.environ.get("VAPID_PUBLIC_KEY"))


def _conn():
    con = sqlite3.connect(sync_db.DB_FILE)
    con.row_factory = sqlite3.Row
    con.execute("CREATE TABLE IF NOT EXISTS push_subs (endpoint TEXT PRIMARY KEY, sub TEXT NOT NULL, place TEXT NOT NULL, "
                "units TEXT NOT NULL, daily_hour INTEGER NOT NULL, last_rain TEXT NOT NULL DEFAULT '', "
                "last_daily TEXT NOT NULL DEFAULT '', last_alert TEXT NOT NULL DEFAULT '', prefs TEXT NOT NULL DEFAULT '{}')")
    try:  # databases made before preferences existed
        con.execute("ALTER TABLE push_subs ADD COLUMN prefs TEXT NOT NULL DEFAULT '{}'")
    except sqlite3.OperationalError:
        pass
    return con


def clean_prefs(prefs):
    """Keep only known, well-formed notification settings."""
    prefs = prefs if isinstance(prefs, dict) else {}
    hour = lambda v: v if isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 23 else None
    out = {k: bool(prefs[k]) for k in ("rain", "severe", "daily") if k in prefs}
    out.update({k: hour(prefs.get(k)) for k in ("daily_hour", "quiet_start", "quiet_end") if hour(prefs.get(k)) is not None})
    return out


def subscribe(sub, place, units, daily_hour=DAILY_HOUR, prefs=None):
    places = sync_db.clean([place], 1)
    if not (isinstance(sub, dict) and str(sub.get("endpoint", "")).startswith("https://") and places):
        raise ValueError("That push subscription isn’t valid.")
    with closing(_conn()) as con, con:
        con.execute("INSERT INTO push_subs (endpoint, sub, place, units, daily_hour, prefs) VALUES (?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT(endpoint) DO UPDATE SET sub = excluded.sub, place = excluded.place, "
                    "units = excluded.units, daily_hour = excluded.daily_hour, prefs = excluded.prefs",
                    (sub["endpoint"], json.dumps(sub), json.dumps(places[0]),
                     "imperial" if units == "imperial" else "metric", daily_hour, json.dumps(clean_prefs(prefs))))


def unsubscribe(endpoint):
    with closing(_conn()) as con, con:
        con.execute("DELETE FROM push_subs WHERE endpoint = ?", (endpoint,))


def messages_for(report, row):
    """[(column, dedupe_key, payload)] still to send for one subscription."""
    name, stamp = report["place"]["name"], report["current"]["updated"]  # stamp = local time at the city
    date, hour = stamp[:10], int(stamp[11:13])
    prefs = row.get("prefs") or {}
    prefs = json.loads(prefs or "{}") if isinstance(prefs, str) else prefs
    qs, qe = prefs.get("quiet_start"), prefs.get("quiet_end")
    quiet = isinstance(qs, int) and isinstance(qe, int) and qs != qe and ((qs <= hour < qe) if qs < qe else (hour >= qs or hour < qe))
    daily_hour = prefs.get("daily_hour", row["daily_hour"])
    out = []
    soon = next((h for h in report["hourly"][:4] if h["rain"] >= 60), None)
    if soon and prefs.get("rain", True) and not quiet and row["last_rain"] != f"{date}T{soon['label']}":
        out.append(("last_rain", f"{date}T{soon['label']}", {
            "title": f"🌧️ Rain alert: {name}",
            "body": f"Rain likely around {core._h12(soon['label'])} ({soon['rain']}%). Carry an umbrella."}))
    red = next((a for a in core.weather_alerts(report) if a["level"] == "red"), None)
    if red and prefs.get("severe", True) and not quiet and row["last_alert"] != f"{date}:{red['title']}":
        out.append(("last_alert", f"{date}:{red['title']}", {"title": f"{red['icon']} {red['title']}: {name}", "body": red["detail"]}))
    if prefs.get("daily", True) and daily_hour <= hour < daily_hour + DAILY_WINDOW and row["last_daily"] != date:
        s = core.summary_tips(report)
        out.append(("last_daily", date, {"title": f"☀️ Today in {name}", "body": f"{s['headline']} {s['tips'][0]}"}))
    return out


def send_webpush(sub, payload):
    from pywebpush import webpush
    webpush(subscription_info=sub, data=json.dumps(payload), vapid_private_key=os.environ["VAPID_PRIVATE_KEY"],
            vapid_claims={"sub": os.environ.get("VAPID_SUBJECT", "mailto:admin@example.com")})


def run_once(get_report=None, sender=send_webpush):
    """Check every subscription once; returns how many pushes were sent."""
    get_report = get_report or (lambda place, units: core.get_report_for_place(place, units, use_cache=False))
    with closing(_conn()) as con:
        rows = [dict(r) for r in con.execute("SELECT * FROM push_subs")]
    reports, sent = {}, 0
    for row in rows:
        place = json.loads(row["place"])
        try:
            key = (core.cache_key(place, row["units"]))
            reports[key] = reports.get(key) or get_report(place, row["units"])
        except core.WeatherError:
            continue
        for column, dedupe, payload in messages_for(reports[key], row):
            with closing(_conn()) as con, con:  # claim first, so two server workers never send the same message twice
                claimed = con.execute(f"UPDATE push_subs SET {column} = ? WHERE endpoint = ? AND {column} != ?",
                                      (dedupe, row["endpoint"], dedupe)).rowcount
            if not claimed:
                continue
            try:
                sender(json.loads(row["sub"]), dict(payload, url="/"))
                sent += 1
            except Exception as err:  # expired subscription: the push service answers 404/410
                if getattr(getattr(err, "response", None), "status_code", None) in (404, 410):
                    unsubscribe(row["endpoint"])
                    break
    return sent


_started = False


def start_worker():
    global _started
    if _started:
        return
    _started = True

    def loop():
        while True:
            try:
                run_once()
            except Exception:
                pass
            time.sleep(INTERVAL)

    threading.Thread(target=loop, daemon=True).start()
