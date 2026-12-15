#!/usr/bin/env bash
# Weather Forecast - web app (Mac/Linux): bash run.sh
cd "$(dirname "$0")"
python3 -m pip install -r requirements.txt && python3 web_app.py
