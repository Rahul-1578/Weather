# Weather Forecast App (Python)

Live REST APIs ([Open-Meteo](https://open-meteo.com), no API key) se real-time weather, hourly chart,
air quality (AQI), UV index aur 7-day forecast. Teen tarah se chalta hai: **Desktop GUI**, **Terminal (CLI)** aur **Web app**.

## Features
| # | Feature | Kahan |
|---|---------|-------|
| 1 | Next-24-hours chart (temperature line + rain-chance bars, matplotlib) | GUI, Web |
| 2 | Air Quality (US AQI, PM2.5/PM10/O3/NO2, health tip) + UV index | GUI, Web, CLI |
| 3 | Favorites + recent searches (JSON file / browser localStorage) | GUI, Web |
| 4 | Auto-detect location (IP se desktop par, browser GPS se web par) | GUI `📍`, CLI `--here`, Web `📍` |
| 5 | Multi-city comparison (2-5 cities, table + 7-day chart + summary) | GUI, Web, CLI `--compare` |
| 6 | Dark / Light theme (UI + charts), choice yaad rehti hai | GUI, Web |
| 7 | Cache + offline mode (10 min fresh cache; internet na ho to last saved data + banner) | GUI, CLI, Web (browser cache) |
| 8 | Unit tests (52 tests, koi real internet call nahi) | `tests/` |
| 9 | Single `.exe` banana (PyInstaller) | `build_exe.bat` |
| 10 | Web version (Flask REST API + HTML page) | `web_app.py` |

Baaki: current weather (temp, feels-like, humidity, wind, pressure), 7-day forecast (high/low, rain %, UV, sunrise/sunset),
°C/°F toggle, background threads (GUI freeze nahi hota), friendly error messages.

## Project structure
```
weather_core.py      saara logic: API calls, data shaping, cache, favorites store, compare, charts (no GUI)
weather_app.py       Tkinter GUI + terminal CLI
web_app.py           Flask app: REST API + chart images
templates/index.html web page (HTML + CSS + vanilla JS)
tests/test_weather.py  unit tests
build_exe.bat        Windows .exe builder
requirements*.txt, Procfile
```

## Setup
```
pip install -r requirements.txt
```
(Sirf desktop chahiye to `pip install requests matplotlib` kaafi hai. Linux par GUI ke liye `sudo apt install python3-tk` bhi lag sakta hai.)

## Run
**Desktop GUI**
```
python weather_app.py
```
**Terminal**
```
python weather_app.py --cli Bhubaneswar
python weather_app.py --here                         # IP se apni location
python weather_app.py --compare Delhi Mumbai Kolkata
python weather_app.py --cli Delhi --units imperial
```
**Web** (http://127.0.0.1:5000)
```
python web_app.py
```
Web endpoints:
```
GET /api/weather?city=Delhi&units=metric        (ya ?lat=..&lon=..&name=..)
GET /api/compare?cities=Delhi,Mumbai,Pune
GET /chart/hourly.png?city=Delhi&theme=dark
GET /chart/compare.png?cities=Delhi,Mumbai
```

## Tests
```
python -m unittest discover -s tests -v
# ya: pip install pytest && pytest -v
```
Tests me `requests.get` mock hota hai, to internet ki zaroorat nahi. Covered: API errors, geocoding, AQI/UV logic,
hourly/7-day shaping, cache (fresh / expired / offline fallback / corrupt file), favorites + history,
multi-city compare (partial failure), charts (dono themes), CLI output, aur Flask endpoints (status codes, PNG).

## .exe banana (Windows)
```
build_exe.bat
```
Ya manually:
```
pip install pyinstaller
python -m PyInstaller --onefile --windowed --name WeatherApp weather_app.py
```
`dist\WeatherApp.exe` banega. `weather_data.json` (favorites/settings) aur `weather_cache.json` exe ke folder me save hoti hain.

## Web deploy (live link)
Render / Railway / PythonAnywhere par repo connect karo:
- Build: `pip install -r requirements.txt`
- Start: `gunicorn web_app:app`  (Procfile me already hai)

Note: location button browser ke GPS se kaam karta hai, jo sirf **HTTPS** (ya localhost) par chalta hai. Deploy karne wale platforms HTTPS dete hain.

## Web app extras
- **Today at a glance:** plain-English summary + tips (umbrella, sunscreen, mask, heat, cold, wind) from the forecast data.
- **City autocomplete:** suggestions while typing (`/api/suggest`), exact coordinates so same-name cities don't get mixed up.
- **Installable (PWA):** manifest + service worker, "Install app" button, offline shell and last-viewed data. Needs HTTPS or localhost.
- **Rain radar:** Leaflet map with animated past-2-hours radar from [RainViewer](https://www.rainviewer.com) (free for personal/educational use; attribution is shown in the app).

## More web app features
- **Rain alerts:** browser notification when rain is likely in the next 4 hours (works while the app/tab is open; no background push server).
- **Compared with yesterday:** warmer/cooler than this time yesterday, plus yesterday's high/low.
- **More tiles:** moon phase, dew point, visibility, wind compass.
- **Languages:** English / Hindi / Odia for the interface, tips and common weather conditions.
- **Share card:** saves or shares (WhatsApp etc. on phones) the current weather as an image.
- **Voice search:** tap the mic and say a city (needs Chrome/Edge/Safari with speech recognition).

## Backend, DevOps and ML
- **Sync across devices (SQLite):** "☁️ Sync" creates a private code; entering it on another device shows the same favorites and recent searches (`sync_db.py`, `/api/sync/<code>`). There is no login, so anyone with the code can see those lists.
- **Docker:** `docker compose up --build` then open http://localhost:8000. The database lives in the `weather-data` volume. Plain `docker build -t weather-forecast-app .` also works (for Render, Railway, Fly.io).
- **GitHub Actions:** `.github/workflows/ci.yml` runs the tests on Python 3.11 and 3.12 and builds the Docker image on every push and pull request.
- **ML demo:** `ml_predict.py` trains a ridge-regression model (numpy) on the last 60 days and predicts tomorrow's high. The page shows it next to the official forecast, with the model's recent error versus the naive "tomorrow = today" guess.

## 30-day outlook
`outlook.py` builds a 30-day view: days 1-16 are the official forecast (the API's maximum); days 17-30 are estimated from the climate of the last 10 years for those dates, nudged by how far the last 2 weeks were from normal. Shown as a chart with a solid (forecast) and dashed (estimate) part, plus weekly summaries. Individual days beyond ~2 weeks cannot be predicted by any model, so treat the estimate as a trend.

## Radar map: API key (optional)
The rain radar works without any key (OpenStreetMap base map). For a dark base map, get a free [MapTiler](https://cloud.maptiler.com) key (Account, then Keys) and start the app with it:
```
# PowerShell (VS Code terminal)
$env:MAPTILER_KEY="your_key_here"
python web_app.py
```
Free MapTiler keys are for personal / non-commercial use. Allow only your own site under the key's "Allowed HTTP origins" (for local testing: `http://127.0.0.1:5000`), because browsers can see the key.

## Real-app features
- **Severe-weather warnings:** red/orange/yellow banner for thunderstorms, damaging winds, heavy rain, heatwave, cold wave, very poor air and extreme UV. They are computed from forecast numbers, so they are *not* official warnings: follow IMD and local authorities.
- **Next 2 hours (nowcast):** "Rain may start in about 30 minutes" with a 15-minute bar chart. Outside Europe and North America the 15-minute data is interpolated from the hourly forecast, so timing is approximate.
- **My cities:** the "Cities" tab shows your saved cities as cards (temperature, condition, sky colours), sortable; tap one to open it.
- **Background push notifications:** rain alert, morning summary (07:00 to 09:59 local time of the city) and red severe-weather alerts, even when the app is closed.
  1. `pip install pywebpush`
  2. `python make_vapid.py` and set the three variables it prints (`VAPID_PUBLIC_KEY`, `VAPID_PRIVATE_KEY`, `VAPID_SUBJECT`)
  3. Start the app, open it, tap "📲 Push: off" and allow notifications. Works on `localhost` and HTTPS. On iPhone it only works for the installed app (Add to Home Screen).
  Push follows the city that was open when you turned it on. A background thread checks every 10 minutes while the server is running.

## Look and feel
- **Animated weather icons:** SVG icons with CSS animation (rotating sun rays, twinkling stars, falling rain and snow, lightning flash, drifting fog) for the current weather, hourly strip, 7-day list and city cards. Motion is switched off when the device asks for reduced motion.
- **Sun path:** arc from sunrise to sunset with the sun's current position, time left, daylight length and golden hours.
- **Loading polish:** shimmer skeletons on first load, fade-in transitions, and pull-to-refresh on phones (or the "Refresh" button), which bypasses the 10-minute server cache.

## Settings, sea and farmer tools
- **Welcome screen + Settings (⚙️):** first-run explanation of why location is needed; settings for wind unit (km/h, m/s, mph, knots), pressure (hPa, inHg, mmHg), 12/24-hour time, farmer mode, clearing saved cities, and an about section.
- **Sea conditions:** wave height, period, direction, sea temperature and a safety hint, only shown near the coast (Marine API; not an official warning, check INCOIS).
- **Farmer mode (turn on in Settings):** soil moisture, 7-day rain vs crop water use, irrigation advice, best spray window (light wind, no rain, not too hot) and heat/rain advisories. General guidance only: ask your local KVK or agriculture officer.

## Everyday tools and polish
- **Activity scores:** running, cycling, outdoor plans and drying clothes, each rated Great/Good/Fair/Poor with the best hour of the next 18 (temperature, rain, wind, air quality, daylight, thunderstorms).
- **Tap an hour** in the hourly strip for details: feels like, rain amount, wind, gusts, humidity.
- **Air quality outlook (48 hours)** as a coloured bar chart, plus pollen where the model has it (mostly Europe, so usually empty in India).
- **Last 30 days vs normal:** this year's highs and lows against the 10-year average for each date.
- **Accessibility:** large text, high contrast, and "Read aloud" (browser speech; Odia voices are rare, so it may fall back to English).
- **Privacy policy** at `/privacy`, `robots.txt`, page description and icon for better Lighthouse/SEO scores.
- **Browser smoke test:** `pip install playwright`, `playwright install chromium`, run the app, then `python e2e_smoke.py` (saves `screenshot.png`).

## Deploy for a live link (Render, free)
1. Put the project on GitHub (the `.github` CI runs your tests).
2. On render.com: **New, Blueprint**, pick the repository. `render.yaml` and the `Dockerfile` do the rest.
3. Open the `https://....onrender.com` address. HTTPS makes location, install (PWA) and push work.
The free plan sleeps when idle (first load takes ~30 s) and has no permanent disk, so Sync/Push data resets on redeploy.

## Android app (Play Store) with Bubblewrap
Needs the deployed HTTPS address and a Google Play developer account (one-time fee).
```
npm i -g @bubblewrap/cli
bubblewrap init --manifest https://YOUR-APP-URL/manifest.webmanifest
bubblewrap build
```
This produces an `.aab` to upload; Bubblewrap also prints the `assetlinks.json` you must serve at `/.well-known/assetlinks.json`.

## Real-app experience
- **Desktop app window:** `run_desktop.bat` (or `python desktop_app.py`) starts the server and opens the app in its own Edge/Chrome *app-mode* window: no tabs, no address bar, own taskbar icon, saved cities and settings kept between runs. Closing the window stops the app. The old Tk version is `run_classic_desktop.bat`.
- **Wide-screen dashboard:** on laptops and monitors (1000 px and wider) the weather screen becomes a two-column dashboard instead of a phone-width column.
- **Swipe between saved cities** (touch) or press the left/right arrow keys, with page dots under the temperature. Keyboard: `/` search, `r` refresh, `1` to `4` switch tabs.
- **Launch splash screen**, temperature in the window title/taskbar, browser/status-bar colour that follows the sky, and a small vibration on pull-to-refresh.

## More tools
- **What to wear:** clothes, umbrella, sunglasses, windproof layer, mask and "carry a layer" from feels-like temperature, rain, UV, wind, air quality and the evening drop.
- **Best time to visit:** 12-month comfort chart for the place (10-year average temperature and rain), with the 3 most and the least comfortable months.
- **Animated wind flow:** on the Radar tab tick "Show wind flow" to see moving wind streamlines over the map (a 12 x 8 grid of wind vectors from Open-Meteo, re-fetched when you pan or zoom).
- Not included (needs your own accounts): Google sign-in and a daily email summary. They need a Google OAuth client ID, an email provider (SMTP) and a user database.

## Accounts, email, better ML, Android
- **Google sign-in + daily email:** in Google Cloud Console create an *OAuth client ID* (Web) and add your site (`http://localhost:5000` and the deployed address) under *Authorized JavaScript origins*. Then set `GOOGLE_CLIENT_ID` and a long random `SECRET_KEY`; for HTTPS also `SESSION_COOKIE_SECURE=1`. Signed-in users get account sync (their lists follow them, no code needed) and can switch on a daily summary email (about 7 AM local time of the chosen city). Email needs `SMTP_HOST`, `SMTP_PORT` (default 587), `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM` (for Gmail use an app password). Only Google-verified addresses can subscribe, and only their own.
- **Better ML:** `pip install -r requirements-ml.txt` adds a gradient-boosting model. The app tests it against ridge regression and "tomorrow = today" on the last 14 days and uses the better one; the card lists all errors.
- **Android app:** `android/twa-manifest.json` is a Bubblewrap template (replace `YOUR-APP.onrender.com` and the package id). Then `cd android`, `bubblewrap build`, upload the `.aab` to Play Console, and put the `assetlinks.json` text Bubblewrap prints into the `ASSETLINKS_JSON` environment variable (served at `/.well-known/assetlinks.json`).

## Real-app extras
- **Ask the weather:** type or tap a question ("Will it rain tomorrow?", "Can I go running?", "What should I wear?"; English, Hindi and Odia keywords work). Rule-based, answers come from the forecast data. Answers are in English.
- **Route weather:** Compare tab: from and to, weather at 5 points on the way at the time you pass each (straight line, 50 km/h assumed).
- **Notification settings:** Settings, Notification settings: rain, severe and morning-summary toggles, summary time, quiet hours. Sent to the server for push.
- **Telegram bot:** create a bot with @BotFather, set `TELEGRAM_BOT_TOKEN`, start the app. Commands: `/city Delhi`, `/weather`, `/ask Will it rain tomorrow?`, `/daily on|off`, `/rain on|off`, plus automatic rain/severe alerts and a morning summary. It polls Telegram, so only one running instance should have it (set `TELEGRAM_POLLING=0` on others).
- **More Hindi/Odia:** Cities tab, Ask and Route titles and the Ask box.

## Safety, speed and developer extras
- **Hazards nearby:** GDACS cyclone and flood alerts within 800 km, USGS earthquakes (M3+, 500 km, 7 days) and river flow from the Open-Meteo Flood API, in one card. All free and key-free; automatic summaries, not official warnings.
- **Heat stress:** wet-bulb temperature (temperature plus humidity) as a tile and, when high, a red/orange alert.
- **Ask with Claude:** set `ANTHROPIC_API_KEY` (optional `ANTHROPIC_MODEL`, default `claude-haiku-5-5`) and free-form questions in any language are answered by Claude using only the forecast data. Without a key, or if the call fails, the built-in rules answer. `/api/ask` is limited to 10 requests per minute per IP.
- **API docs:** `/docs` (Swagger UI) and `/openapi.json`. **Rate limit:** 120 API requests per minute per IP (429 after that); behind a proxy set `TRUST_PROXY=1`; `RATE_LIMIT=0` turns it off.
- **Security headers:** nosniff, frame denial, referrer and permissions policies, and a Content-Security-Policy. The CSP is *Report-Only* by default (the browser console lists anything it would block); after checking the console set `CSP_ENFORCE=1`. `CORS_ORIGIN=https://your-site` allows that origin to call `/api/*`.
- **CI:** tests with coverage on Python 3.11 and 3.12, a ruff check for syntax errors and undefined names, an optional Playwright browser job, and a Docker build.
- **Lazy loading:** the heavy cards (30-day outlook, past 30 days, air-quality outlook, best time to visit, sea, farm, ML) load only when you scroll near them.

## More to explore
- **Compared with normal:** today's forecast high against the 10-year average for these dates, plus the record high and low (and their years) for the last 10 years.
- **Map values:** on the Radar tab, "Map values" paints temperature, cloud cover or rain over the map as a 12 x 8 grid of numbers (re-fetched when you pan or zoom). It can be combined with radar and the wind flow.
- **Much more Hindi and Odia:** Settings, the welcome screen, the notification settings, card titles and buttons are translated on the fly when you pick a language (and back to English). Odia is a best-effort translation, please have it checked by a native speaker. Question chips and some technical labels stay in English.

## Themes and app shortcuts
- **Themes:** Settings, Theme: Auto (the sky follows the weather, the default), Midnight, Sunset, Forest, Ocean and Black (OLED). The choice is remembered and also colours the phone's status bar.
- **Home-screen shortcuts:** after installing the app, long-press its icon for "My cities", "Rain radar" and "Compare cities". `/healthz` shows which optional features (push, email, Google sign-in, Telegram, AI answers, MapTiler) the server has switched on.

## Privacy / limitations
- Desktop par "My location" IP address se approximate (city-level) location nikalta hai: iske liye `ipwho.is` (fallback `ipapi.co`) ko request jaati hai.
- Web par favorites/history/theme har visitor ke **apne browser** (localStorage) me rehte hain, server par nahi.
- AQI = US AQI scale. Offline mode me sirf wahi city dikhti hai jo pehle ek baar online dekhi ho.
- Weather data: Open-Meteo (free, non-commercial use).

## Tech
Python 3, requests, tkinter, matplotlib, Flask, threading / concurrent.futures, json, argparse, unittest, PyInstaller, REST/JSON
