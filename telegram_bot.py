"""
Telegram bot: /city, /weather, /ask, /daily, /rain, plus rain alerts and a morning summary.
Needs TELEGRAM_BOT_TOKEN (create a bot with @BotFather). It polls Telegram, so run it in ONE process only
(set TELEGRAM_POLLING=0 on any other server instance).
"""

import json
import os
import sqlite3
import threading
import time
from contextlib import closing

import requests

import ask
import push_service
import sync_db
import weather_core as core

HELP = ("Hi! I send weather on Telegram.\n/city Delhi : choose your city\n/weather : today's weather\n"
        "/ask Will it rain tomorrow? : ask a question\n/daily on|off : morning summary\n/rain on|off : rain alerts")


def enabled():
    return bool(os.environ.get("TELEGRAM_BOT_TOKEN"))


def _api(method, **params):
    return requests.post(f"https://api.telegram.org/bot{os.environ['TELEGRAM_BOT_TOKEN']}/{method}", json=params, timeout=40).json()


def send(chat_id, text):
    _api("sendMessage", chat_id=chat_id, text=text[:4000])


def _conn():
    con = sqlite3.connect(sync_db.DB_FILE)
    con.row_factory = sqlite3.Row
    con.execute("CREATE TABLE IF NOT EXISTS tg_subs (chat_id INTEGER PRIMARY KEY, place TEXT NOT NULL DEFAULT '', daily INTEGER NOT NULL DEFAULT 1, "
                "rain INTEGER NOT NULL DEFAULT 1, last_rain TEXT NOT NULL DEFAULT '', last_daily TEXT NOT NULL DEFAULT '', last_alert TEXT NOT NULL DEFAULT '')")
    return con


def _row(chat_id):
    with closing(_conn()) as con, con:
        con.execute("INSERT OR IGNORE INTO tg_subs (chat_id) VALUES (?)", (chat_id,))
        return dict(con.execute("SELECT * FROM tg_subs WHERE chat_id = ?", (chat_id,)).fetchone())


def _set(chat_id, column, value):
    assert column in ("place", "daily", "rain", "last_rain", "last_daily", "last_alert")
    with closing(_conn()) as con, con:
        con.execute(f"UPDATE tg_subs SET {column} = ? WHERE chat_id = ?", (value, chat_id))


def handle(chat_id, text, geocode=None, get_report=None):
    """Reply text for one incoming message."""
    geocode = geocode or (lambda c: core.geocode(c, use_cache=False))
    get_report = get_report or (lambda p: core.get_report_for_place(p, "metric", use_cache=False))
    cmd, _, arg = text.strip().partition(" ")
    cmd, arg, row = cmd.split("@")[0].lower(), arg.strip(), _row(chat_id)
    if cmd in ("/start", "/help"):
        return HELP
    if cmd == "/city":
        if not arg:
            return "Tell me the city, for example: /city Bhubaneswar"
        try:
            place = geocode(arg)
        except core.WeatherError as err:
            return str(err)
        _set(chat_id, "place", json.dumps(place))
        return f"Saved {core.place_title(place)}. Try /weather."
    if cmd in ("/daily", "/rain"):
        on = arg.lower() != "off"
        _set(chat_id, cmd[1:], 1 if on else 0)
        return f"{'Morning summary' if cmd == '/daily' else 'Rain alerts'} {'on' if on else 'off'}."
    if cmd in ("/weather", "/ask"):
        if not row["place"]:
            return "First choose a city, for example: /city Bhubaneswar"
        try:
            report = get_report(json.loads(row["place"]))
        except core.WeatherError as err:
            return str(err)
        if cmd == "/ask":
            return ask.answer_smart(arg or "weather", report)[0]
        s, d = core.summary_tips(report), report["days"][0]
        return f"{report['title']}\n{s['headline']}\nHigh {round(d['tmax'])}°, low {round(d['tmin'])}°.\n" + "\n".join(s["tips"])
    return "I didn’t get that. Send /help."


def notify_due(get_report=None, sender=send):
    """Rain alerts, severe-weather alerts and the morning summary for everyone who chose a city."""
    get_report = get_report or (lambda p: core.get_report_for_place(p, "metric", use_cache=False))
    with closing(_conn()) as con:
        rows = [dict(r) for r in con.execute("SELECT * FROM tg_subs WHERE place != ''")]
    sent = 0
    for row in rows:
        try:
            report = get_report(json.loads(row["place"]))
        except core.WeatherError:
            continue
        shape = dict(row, daily_hour=7, prefs={"rain": bool(row["rain"]), "daily": bool(row["daily"])})
        for column, key, payload in push_service.messages_for(report, shape):
            with closing(_conn()) as con, con:  # claim first, so a restart never repeats a message
                claimed = con.execute(f"UPDATE tg_subs SET {column} = ? WHERE chat_id = ? AND {column} != ?", (key, row["chat_id"], key)).rowcount
            if claimed:
                try:
                    sender(row["chat_id"], f"{payload['title']}\n{payload['body']}")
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
        offset, last = 0, 0.0
        while True:
            try:
                for update in _api("getUpdates", offset=offset, timeout=25).get("result", []):
                    offset = update["update_id"] + 1
                    msg = update.get("message") or {}
                    if msg.get("text"):
                        send(msg["chat"]["id"], handle(msg["chat"]["id"], msg["text"]))
                if time.time() - last > 600:
                    last = time.time()
                    notify_due()
            except Exception:
                time.sleep(5)

    threading.Thread(target=loop, daemon=True).start()
