"""Live classifier: predict(window_df) -> {fault_type, priority, confidence, top_features}."""
from __future__ import annotations

import sys
from functools import lru_cache
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config as C  # noqa: E402
from ml.features import FEATURES, features_last  # noqa: E402


@lru_cache(maxsize=1)
def _models():
    models = (joblib.load(C.MODELS_DIR / "rf_fault.joblib"), joblib.load(C.MODELS_DIR / "rf_priority.joblib"))
    for m in models:
        m.set_params(n_jobs=1)     # one row at a time: threads only add overhead
    return models


def predict(window_df: pd.DataFrame) -> dict:
    """window_df: the most recent readings (ideally the last HISTORY_S seconds), ESP32 columns."""
    rf_fault, rf_prio = _models()
    feats = features_last(window_df)
    x = pd.DataFrame([feats[FEATURES]])
    pf = rf_fault.predict_proba(x)[0]
    pp = rf_prio.predict_proba(x)[0]
    i = int(np.argmax(pf))
    # "top features": most important features overall, with their current values
    order = np.argsort(rf_fault.feature_importances_)[::-1][:4]
    return {
        "fault_type": str(rf_fault.classes_[i]),
        "priority": str(rf_prio.classes_[int(np.argmax(pp))]),
        "confidence": round(float(pf[i]), 3),
        "probabilities": {str(c): round(float(p), 3) for c, p in zip(rf_fault.classes_, pf)},
        "priority_probabilities": {str(c): round(float(p), 3) for c, p in zip(rf_prio.classes_, pp)},
        "top_features": {FEATURES[j]: round(float(feats[FEATURES[j]]), 3) for j in order},
        "features": {k: round(float(v), 3) for k, v in feats.items()},
    }
