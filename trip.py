"""Best time to visit: 10-year monthly climate for a place and a comfort score for each month."""

import calendar
from datetime import date, timedelta

import weather_core as core
from outlook import ARCHIVE_URL, YEARS


def best_months(lat, lon, units="metric"):
    unit_param = "fahrenheit" if units == "imperial" else "celsius"
    end = date.today() - timedelta(days=7)
    ar = core.get_json(ARCHIVE_URL, {"latitude": lat, "longitude": lon, "timezone": "auto", "temperature_unit": unit_param,
                                     "start_date": (end - timedelta(days=365 * YEARS)).isoformat(), "end_date": end.isoformat(),
                                     "daily": "temperature_2m_max,temperature_2m_min,precipitation_sum"})
    try:
        d = ar["daily"]
        rows = list(zip(d["time"], d["temperature_2m_max"], d["temperature_2m_min"], d["precipitation_sum"]))
    except (KeyError, TypeError):
        raise core.WeatherError("Climate history is unavailable for this place.")
    acc = {m: {"hi": [], "lo": [], "wet": []} for m in range(1, 13)}
    for t, hi, lo, rain in rows:
        if hi is not None and lo is not None:
            a = acc[int(t[5:7])]
            a["hi"].append(hi)
            a["lo"].append(lo)
            a["wet"].append(1.0 if (rain or 0) >= 1 else 0.0)
    to_c = (lambda t: (t - 32) * 5 / 9) if units == "imperial" else (lambda t: t)
    months = []
    for m in range(1, 13):
        a = acc[m]
        if not a["hi"]:
            continue
        hi, lo, wet = sum(a["hi"]) / len(a["hi"]), sum(a["lo"]) / len(a["lo"]), sum(a["wet"]) / len(a["wet"])
        mean_c = (to_c(hi) + to_c(lo)) / 2
        score = 100 - abs(mean_c - 23) * 5 - wet * 60 - max(0, to_c(hi) - 33) * 4  # likes 18-28 C, dry, not scorching
        months.append({"month": m, "name": calendar.month_name[m], "tmax": round(hi, 1), "tmin": round(lo, 1),
                       "rainy_days": round(wet * calendar.monthrange(2023, m)[1]), "score": max(0, min(100, round(score)))})
    if len(months) < 6:
        raise core.WeatherError("Not enough climate history for this place.")
    ranked = sorted(months, key=lambda x: -x["score"])
    return {"unit": core.UNITS[units]["temp"], "months": months, "best": [x["name"] for x in ranked[:3]], "worst": ranked[-1]["name"]}
