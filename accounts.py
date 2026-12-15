"""
Google sign-in (ID token check), account-based sync, and the daily email summary.
Needs env vars: GOOGLE_CLIENT_ID and SECRET_KEY (sign-in); SMTP_HOST, SMTP_USER, SMTP_PASSWORD, SMTP_FROM (email).
"""

import hashlib
import json
import os
import smtplib
import sqlite3
import threading
import time
from contextlib import closing
from email.message import EmailMessage

import requests

import sync_db
import weather_core as core

TOKENINFO = "https://oauth2.googleapis.com/tokeninfo"
DAILY_HOUR, DAILY_WINDOW, INTERVAL = 7, 3, 600


def client_id():
    """Sign-in only works with a fixed SECRET_KEY, otherwise each server worker would sign cookies differently."""
    return os.environ.get("GOOGLE_CLIENT_ID", "") if os.environ.get("SECRET_KEY") else ""


def email_enabled():
    return all(os.environ.get(k) for k in ("SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD", "SMTP_FROM"))


def verify_google(credential):
    """Ask Google to validate an ID token; returns {"sub", "email", "name"} or raises ValueError."""
    if not client_id():
        raise ValueError("Google sign-in isn’t set up on this server.")
    try:
        r = requests.get(TOKENINFO, params={"id_token": credential}, timeout=10)
        data = r.json()
    except (requests.RequestException, ValueError):
        raise ValueError("Couldn’t reach Google to check your sign-in.")
    if (r.status_code != 200 or data.get("aud") != client_id() or not data.get("sub")
            or data.get("iss") not in ("accounts.google.com", "https://accounts.google.com")
            or str(data.get("email_verified")).lower() != "true"):
        raise ValueError("That Google sign-in isn’t valid.")
    return {"sub": data["sub"], "email": data.get("email", ""), "name": data.get("name") or data.get("email", "")}


def sync_code(sub):
    """Private sync code for an account (never shown to the user)."""
    return "acct-" + hashlib.sha256(sub.encode()).hexdigest()[:24]


def _conn():
    con = sqlite3.connect(sync_db.DB_FILE)
    con.row_factory = sqlite3.Row
    con.execute("CREATE TABLE IF NOT EXISTS email_subs (sub TEXT PRIMARY KEY, email TEXT NOT NULL, place TEXT NOT NULL, "
                "units TEXT NOT NULL, daily_hour INTEGER NOT NULL, last_daily TEXT NOT NULL DEFAULT '')")
    return con


def subscribe(user, place, units, hour=DAILY_HOUR):
    places = sync_db.clean([place], 1)
    if not places or not user.get("email"):
        raise ValueError("Open a city first.")
    with closing(_conn()) as con, con:
        con.execute("INSERT INTO email_subs (sub, email, place, units, daily_hour) VALUES (?, ?, ?, ?, ?) "
                    "ON CONFLICT(sub) DO UPDATE SET email = excluded.email, place = excluded.place, units = excluded.units, "
                    "daily_hour = excluded.daily_hour", (user["sub"], user["email"], json.dumps(places[0]),
                                                         "imperial" if units == "imperial" else "metric", hour))


def unsubscribe(sub):
    with closing(_conn()) as con, con:
        con.execute("DELETE FROM email_subs WHERE sub = ?", (sub,))


def is_subscribed(sub):
    with closing(_conn()) as con:
        return con.execute("SELECT 1 FROM email_subs WHERE sub = ?", (sub,)).fetchone() is not None


def build_message(report, to_addr, from_addr):
    s, alerts, today, unit = core.summary_tips(report), core.weather_alerts(report), report["days"][0], report["units"]["temp"]
    lines = [f"Good morning! Today in {report['title']}:", "", s["headline"], f"High {round(today['tmax'])}{unit}, low {round(today['tmin'])}{unit}.", ""]
    lines += [f"- {t}" for t in s["tips"]]
    if alerts:
        lines += ["", "Heads up (automatic, not official warnings):"] + [f"- {a['title']}: {a['detail']}" for a in alerts[:3]]
    lines += ["", "Turn this email off in the app: Settings, Account."]
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = f"☀️ {report['place']['name']}: {s['headline']}"[:150], from_addr, to_addr
    msg.set_content("\n".join(lines))
    return msg


def send_smtp(msg):
    with smtplib.SMTP(os.environ["SMTP_HOST"], int(os.environ.get("SMTP_PORT", "587")), timeout=20) as server:
        server.starttls()
        server.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
        server.send_message(msg)


def run_once(get_report=None, sender=send_smtp):
    """Send today's summary to every subscriber whose local morning has come; returns how many were sent."""
    get_report = get_report or (lambda place, units: core.get_report_for_place(place, units, use_cache=False))
    with closing(_conn()) as con:
        rows = [dict(r) for r in con.execute("SELECT * FROM email_subs")]
    sent = 0
    for row in rows:
        try:
            report = get_report(json.loads(row["place"]), row["units"])
        except core.WeatherError:
            continue
        stamp = report["current"]["updated"]  # local time at the city
        day, hour = stamp[:10], int(stamp[11:13])
        if not (row["daily_hour"] <= hour < row["daily_hour"] + DAILY_WINDOW) or row["last_daily"] == day:
            continue
        with closing(_conn()) as con, con:  # claim first, so two workers never send twice
            claimed = con.execute("UPDATE email_subs SET last_daily = ? WHERE sub = ? AND last_daily != ?", (day, row["sub"], day)).rowcount
        if claimed:
            try:
                sender(build_message(report, row["email"], os.environ.get("SMTP_FROM", "")))
                sent += 1
            except Exception:
                pass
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
