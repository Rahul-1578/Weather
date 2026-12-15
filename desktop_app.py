"""
Weather Forecast as a desktop app.
Starts the server and opens the web app in its own window (no tabs, no address bar) using
Microsoft Edge or Chrome "app mode", so it looks and behaves like an installed app.

Run:  python desktop_app.py      (or double-click run_desktop.bat)
"""

import os
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path
from urllib.request import urlopen

PORT = int(os.environ.get("PORT", "5000"))
URL = f"http://127.0.0.1:{PORT}"
PROFILE = Path.home() / ".weather_forecast_app" / "profile"  # keeps saved cities and settings between runs

CANDIDATES = [  # Windows/Mac install paths first, then command names (Linux)
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "msedge", "google-chrome", "chromium", "chromium-browser", "chrome",
]


def find_browser():
    for candidate in CANDIDATES:
        if os.path.isfile(candidate):
            return candidate
        found = shutil.which(candidate)
        if found:
            return found
    return None


def serve():
    from web_app import app
    app.run(host="127.0.0.1", port=PORT, debug=False, use_reloader=False)


def wait_until_up():
    for _ in range(120):  # up to 30 s on a slow computer
        try:
            urlopen(URL + "/api/config", timeout=1)
            return True
        except Exception:
            time.sleep(0.25)
    return False


def main():
    threading.Thread(target=serve, daemon=True).start()
    if not wait_until_up():
        sys.exit("The server did not start. Run  python web_app.py  to see the error.")
    exe = find_browser()
    if exe:
        PROFILE.mkdir(parents=True, exist_ok=True)
        started = time.time()
        subprocess.Popen([exe, f"--app={URL}", "--window-size=460,880", f"--user-data-dir={PROFILE}", "--no-first-run"]).wait()
        if time.time() - started > 3:
            return  # the window was closed: stop the server too
    else:
        print("Edge or Chrome not found: opening your default browser instead.")
        webbrowser.open(URL)
    print(f"Running at {URL}. Press Ctrl+C to stop.")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
