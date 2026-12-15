"""Ask the weather: rule-based answers from a weather report. Understands English, Hindi and Odia keywords. No AI service needed."""

import json
import os
import string

import requests

import weather_core as core

PUNCT = string.punctuation + "।॥“”‘’…"
TOMORROW = ["tomorrow", "kal", "कल", "କାଲି"]
RAIN = ["rain", "umbrella", "wet", "baarish", "barish", "barsat", "बारिश", "बरसात", "छाता", "ବର୍ଷା"]
WEAR = ["wear", "dress", "jacket", "kapde", "कपड़े", "पहनूं"]
AIR = ["air", "aqi", "pollution", "mask", "pradushan", "प्रदूषण"]
UV = ["uv", "sunscreen", "dhoop", "धूप"]
WIND = ["wind", "windy", "hawa", "हवा", "ପବନ"]
HOT = ["hot", "temperature", "temp", "warm", "cold", "cool", "garmi", "thand", "गर्मी", "ठंड", "तापमान", "ଗରମ", "ଥଣ୍ଡା"]
SPORT = {"Running": ["run", "running", "jog"], "Cycling": ["cycle", "cycling", "bike"],
         "Outdoor plans": ["cricket", "football", "match", "picnic", "outdoor", "game", "play", "event", "wedding", "barat"]}


def answer(question, report):
    toks = [t for t in (w.strip(PUNCT) for w in question.lower().split()) if t]  # split on spaces: \w would cut Hindi/Odia words at their vowel signs
    has = lambda words: any(t == w or (len(w) >= 4 and t.startswith(w)) for t in toks for w in words)
    tomorrow = has(TOMORROW) and len(report["days"]) > 1
    d, c, u, name = report["days"][1 if tomorrow else 0], report["current"], report["units"], report["place"]["name"]
    if has(["sunrise", "sunset"]):
        return f"In {name}: sunrise {d['sunrise']}, sunset {d['sunset']}."
    sport = next((k for k, words in SPORT.items() if has(words)), None)
    if sport:
        a = next(x for x in core.activity_scores(report) if x["name"] == sport)
        rain = max((h["rain"] for h in report["hourly"][:12]), default=0)
        when = f"Best around {a['best_time']}." if a["best_time"] else "There is no good time in the next 18 hours."
        return f"{sport} in {name}: {a['label']}. {when}" + (f" Rain chance up to {rain}% in the next 12 hours." if rain >= 30 else "")
    if has(RAIN):
        if tomorrow:
            return f"Tomorrow in {name}: {d['rain']}% chance of rain ({d['desc'].lower()})."
        wet = next((h for h in report["hourly"] if h["rain"] >= 50), None)
        if wet:
            return f"Yes, rain is likely in {name} around {core._h12(wet['label'])} ({wet['rain']}%). Take an umbrella."
        return f"Rain looks unlikely in {name} for the next 24 hours (up to {max((h['rain'] for h in report['hourly']), default=0)}%)."
    if has(WEAR):
        o = core.outfit(report)
        return o["headline"] + " " + " ".join(i["text"] for i in o["items"])
    if has(AIR):
        aq = report["aqi"]
        return f"Air quality in {name}: AQI {aq['aqi']} ({aq['label']}). {aq['tip']}" if aq else "There is no air quality data for this place right now."
    if has(UV):
        uv = report["uv"]
        return f"UV index today: {uv['value']} ({uv['label']}). {uv['tip']}" if uv else "There is no UV data right now."
    if has(WIND):
        return f"Wind in {name}: {c['wind']} {u['wind']} from {c['wind_dir']}."
    if has(HOT):
        return (f"{name}: {round(c['temp'])}{u['temp']} now (feels like {round(c['feels_like'])}{u['temp']}). "
                f"{'Tomorrow' if tomorrow else 'Today'}: high {round(d['tmax'])}{u['temp']}, low {round(d['tmin'])}{u['temp']}.")
    s = core.summary_tips(report)
    return f"{s['headline']} Try asking: “Will it rain tomorrow?”, “Can I go running?” or “What should I wear?”"


SYSTEM = ("You answer weather questions for a weather app. Use ONLY the JSON data you are given. Be concise (at most 3 sentences), "
          "practical and honest about uncertainty. If the data cannot answer the question, say so. Reply in the language of the question.")


def llm_answer(question, report, api_key, model=None):
    """Free-form answer from Claude, grounded in the report only."""
    u, c = report["units"], report["current"]
    data = {"place": report["title"], "units": u, "now": {k: c[k] for k in ("temp", "feels_like", "desc", "humidity", "wind", "wind_dir", "updated")},
            "next_24h_every_2h": [{"time": h["label"], "temp": h["temp"], "rain_pct": h["rain"], "sky": h["icon"]} for h in report["hourly"][::2]],
            "days": [{k: d[k] for k in ("date", "desc", "tmax", "tmin", "rain", "uv", "sunrise", "sunset")} for d in report["days"]],
            "alerts": [a["title"] + ": " + a["detail"] for a in core.weather_alerts(report)], "air_quality": report["aqi"] and {"aqi": report["aqi"]["aqi"], "label": report["aqi"]["label"]},
            "uv": report["uv"] and report["uv"]["value"], "activities": core.activity_scores(report), "what_to_wear": [i["text"] for i in core.outfit(report)["items"]]}
    r = requests.post("https://api.anthropic.com/v1/messages", timeout=25,
                      headers={"x-api-key": api_key, "anthropic-version": "2023-06-01", "content-type": "application/json"},
                      json={"model": model or os.environ.get("ANTHROPIC_MODEL", "claude-haiku-5-5"), "max_tokens": 300, "system": SYSTEM,
                            "messages": [{"role": "user", "content": f"Weather data (JSON):\n{json.dumps(data, ensure_ascii=False)}\n\nQuestion: {question}"}]})
    r.raise_for_status()
    text = "".join(p.get("text", "") for p in r.json().get("content", []) if p.get("type") == "text").strip()
    if not text:
        raise ValueError("empty answer")
    return text


def answer_smart(question, report):
    """(answer, source): Claude if ANTHROPIC_API_KEY is set, otherwise (or if it fails) the built-in rules."""
    key = os.environ.get("ANTHROPIC_API_KEY")
    if key:
        try:
            return llm_answer(question, report, key), "ai"
        except Exception:
            pass
    return answer(question, report), "rules"
