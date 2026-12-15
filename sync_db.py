"""
SQLite storage for "Sync across devices".
No login: each user gets a private random sync code; whoever has the code sees the same favorites/recent lists.
"""

import json
import os
import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path

import weather_core as core

DB_FILE = Path(os.environ.get("WEATHER_DB") or core.app_dir() / "weather_sync.db")
CODE_RE = re.compile(r"^[A-Za-z0-9_-]{8,40}$")
MAX_FAVORITES = 50


def _conn():
    con = sqlite3.connect(DB_FILE)
    con.execute("CREATE TABLE IF NOT EXISTS sync (code TEXT PRIMARY KEY, favorites TEXT NOT NULL, "
                "history TEXT NOT NULL, updated REAL NOT NULL)")
    return con


def clean(items, limit):
    """Keep only well-formed places (never trust client data)."""
    out = []
    for p in items if isinstance(items, list) else []:
        try:
            out.append({"name": str(p["name"])[:80], "region": str(p.get("region", ""))[:80],
                        "country": str(p.get("country", ""))[:80], "lat": float(p["lat"]), "lon": float(p["lon"])})
        except (KeyError, TypeError, ValueError, AttributeError):
            continue
        if len(out) >= limit:
            break
    return out


def _union(first, second):
    out = list(first)
    for p in second:
        if not any(core.same_place(p, q) for q in out):
            out.append(p)
    return out


def load(code):
    with closing(_conn()) as con:
        row = con.execute("SELECT favorites, history FROM sync WHERE code = ?", (code,)).fetchone()
    return {"favorites": json.loads(row[0]), "history": json.loads(row[1])} if row else {"favorites": [], "history": []}


def save(code, favorites, history, merge=False):
    """merge=False replaces what is stored; merge=True unions it with what is stored."""
    favorites, history = clean(favorites, MAX_FAVORITES), clean(history, core.MAX_HISTORY)
    if merge:
        old = load(code)
        favorites = _union(favorites, old["favorites"])[:MAX_FAVORITES]
        history = _union(history, old["history"])[:core.MAX_HISTORY]
    with closing(_conn()) as con, con:
        con.execute("INSERT INTO sync VALUES (?, ?, ?, ?) ON CONFLICT(code) DO UPDATE SET "
                    "favorites = excluded.favorites, history = excluded.history, updated = excluded.updated",
                    (code, json.dumps(favorites), json.dumps(history), time.time()))
    return {"favorites": favorites, "history": history}
