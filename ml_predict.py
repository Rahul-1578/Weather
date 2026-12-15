"""
Tiny machine-learning demo: predict tomorrow's high temperature.

Model : ridge regression (numpy) on the previous 3 days' highs, yesterday's low and the 7-day mean high.
Data  : last 60 days from Open-Meteo (one API call), trained fresh for each place.
Check : on the last 14 days we compare the model's error with the naive guess "tomorrow = today".
"""

import numpy as np


import weather_core as core

TEST_DAYS = 14


def _features(tmax, tmin, i):
    """Features for day i, using only days before i."""
    return [1.0, tmax[i - 1], tmax[i - 2], tmax[i - 3], tmin[i - 1], sum(tmax[i - 7:i]) / 7]


def _fit(X, y, alpha=1.0):
    X, y = np.asarray(X, float), np.asarray(y, float)
    penalty = alpha * np.eye(X.shape[1])
    penalty[0, 0] = 0  # intercept is not penalised
    return np.linalg.solve(X.T @ X + penalty, X.T @ y)


def predict_tomorrow(lat, lon, units="metric"):
    raw = core.get_json(core.FORECAST_URL, {
        "latitude": lat, "longitude": lon, "daily": "temperature_2m_max,temperature_2m_min",
        "past_days": 60, "forecast_days": 2, "timezone": "auto",
        "temperature_unit": "fahrenheit" if units == "imperial" else "celsius"})
    try:
        daily = raw["daily"]
        tmax, tmin, day = daily["temperature_2m_max"], daily["temperature_2m_min"], daily["time"][-1]
    except (KeyError, TypeError, IndexError):
        raise core.WeatherError("Prediction data is unavailable right now.")
    if len(tmax) < 40 or None in tmax or None in tmin:
        raise core.WeatherError("Not enough weather history for this place to build a prediction.")

    hmax, hmin = tmax[:-1], tmin[:-1]  # history up to today; tmax[-1] is the official forecast for tomorrow
    rows = range(7, len(hmax))
    X = np.array([_features(hmax, hmin, i) for i in rows])
    y = np.array([hmax[i] for i in rows])
    cut = len(y) - TEST_DAYS
    ridge_mae = float(np.mean(np.abs(X[cut:] @ _fit(X[:cut], y[:cut]) - y[cut:])))
    base_mae = float(np.mean(np.abs(X[cut:, 1] - y[cut:])))  # naive: tomorrow = today
    x_new = np.asarray(_features(hmax, hmin, len(hmax)))
    name, ml_mae, pred = "Ridge regression", ridge_mae, float(x_new @ _fit(X, y))
    compared = {"Ridge regression": round(ridge_mae, 2), "Guess: tomorrow = today": round(base_mae, 2)}
    try:  # optional: pip install scikit-learn (imported here because it is slow to load)
        from sklearn.ensemble import GradientBoostingRegressor
    except ImportError:
        GradientBoostingRegressor = None
    if GradientBoostingRegressor is not None:  # try a second model on the same 14 test days and keep the better one
        make = lambda: GradientBoostingRegressor(n_estimators=80, max_depth=2, learning_rate=0.08, random_state=0)
        gb_mae = float(np.mean(np.abs(make().fit(X[:cut, 1:], y[:cut]).predict(X[cut:, 1:]) - y[cut:])))
        compared["Gradient boosting"] = round(gb_mae, 2)
        if gb_mae < ridge_mae:
            name, ml_mae, pred = "Gradient boosting", gb_mae, float(make().fit(X[:, 1:], y).predict(x_new[1:].reshape(1, -1))[0])

    unit = core.UNITS[units]["temp"]
    return {
        "date": day, "unit": unit, "ml": round(pred, 1), "official": tmax[-1], "diff": round(pred - tmax[-1], 1),
        "ml_mae": round(ml_mae, 2), "model": name, "compared": compared, "baseline_mae": round(base_mae, 2), "days_used": len(y),
        "note": (f"The {name.lower()} model learned from the last {len(y)} days. Over the last {TEST_DAYS} days its average error was "
                 f"{ml_mae:.1f}{unit}, versus {base_mae:.1f}{unit} for simply guessing that tomorrow equals today. "
                 "This is a learning demo; the official forecast is usually more accurate."),
    }
