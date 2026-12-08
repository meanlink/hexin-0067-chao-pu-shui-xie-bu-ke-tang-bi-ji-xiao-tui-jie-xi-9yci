from hashlib import sha256
import json

import numpy as np
from sklearn.linear_model import LogisticRegression

from domain.person_period import covariates, expansion

MODEL_C = 4.0
MODEL_MAX_ITER = 500
MODEL_RANDOM_STATE = 67
FORECAST_MAX_MINUTE = 12

# 布纹 / 通风 / 层数的全部 16 个同批组合
COMBO_KEYS = [(weave, vent_open, layers)
              for weave in ("open", "dense")
              for vent_open in (False, True)
              for layers in (1, 2, 3, 4)]


def history_digest(history) -> str:
    return sha256(json.dumps(history, sort_keys=True).encode()).hexdigest()


def fit_model(history):
    features, events = expansion(history)
    model = LogisticRegression(C=MODEL_C, max_iter=MODEL_MAX_ITER, random_state=MODEL_RANDOM_STATE)
    model.fit(features, events)
    return model


def raw_curve(model, weave, vent_open, passes, minutes=range(1, FORECAST_MAX_MINUTE + 1)):
    """返回未舍入的 (minute, discrete_hazard, cumulative_faded_probability)。"""
    minutes = list(minutes)
    hazards = model.predict_proba(
        [covariates(minute, weave, vent_open, passes) for minute in minutes]
    )[:, 1]
    stable = 1 - np.cumprod(1 - hazards)
    return [(minute, float(hazard), float(prob))
            for minute, hazard, prob in zip(minutes, hazards, stable, strict=True)]


def curve_for(model, weave, vent_open, passes):
    return [(minute, round(hazard, 8), round(prob, 8))
            for minute, hazard, prob in raw_curve(model, weave, vent_open, passes)]


def curve_table(model, minutes=range(1, FORECAST_MAX_MINUTE + 1)):
    """一次性向量化算出全部 16 个同批组合的曲线，供 120 班批量排程复用。"""
    minutes = list(minutes)
    features = [covariates(minute, weave, vent_open, layers)
                for weave, vent_open, layers in COMBO_KEYS
                for minute in minutes]
    hazards = model.predict_proba(features)[:, 1].reshape(len(COMBO_KEYS), len(minutes))
    cumulative = 1 - np.cumprod(1 - hazards, axis=1)
    return {
        key: [
            {"minute": minute,
             "hazard": float(hazards[i, j]),
             "faded_probability": float(cumulative[i, j])}
            for j, minute in enumerate(minutes)
        ]
        for i, key in enumerate(COMBO_KEYS)
    }


def estimate(history, weave, vent_open, passes):
    observed = sum(row["observed_fade"] for row in history)
    if len(history) < 40 or min(observed, len(history) - observed) < 8:
        raise ValueError("Stable and censored reference runs are both required")
    model = fit_model(history)
    curve = curve_for(model, weave, vent_open, passes)
    due = next((minute for minute, _, p in curve if p >= 0.75), None)
    digest = history_digest(history)
    periods = sum(int(row["end_minute"]) for row in history)
    return due, curve, digest, len(history) - observed, periods
