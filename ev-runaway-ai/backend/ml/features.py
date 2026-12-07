"""Feature extraction.

The same function is used for training (whole run at once) and live use
(last HISTORY_S seconds), so the numbers the model sees are identical in both.
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config as C  # noqa: E402

FEATURES = [
    "T_max", "T2", "T2_rise_c_per_min", "T_rise_max_c_per_min", "neigh_diff_max",
    "vdrop_10s", "V_min", "V_below_others", "T2_rise_60s_c_per_min", "swell_now", "swell_slope", "swell_max_long",
    "hiss_now", "hiss_count_10s", "hiss_max_long", "temp_band", "time_above_45",
    "fw_total",
]


def _lag(s: pd.Series, k: int) -> pd.Series:
    return s.shift(k).fillna(s.iloc[0])


def features_for_run(df: pd.DataFrame) -> pd.DataFrame:
    """One feature row per input row (rows must be consecutive seconds of one run)."""
    W, L = C.FEATURE_WINDOW_S, C.HISTORY_S
    T = df[["T1", "T2", "T3"]]
    V = df[["V1", "V2", "V3"]]
    rate = 60.0 / W
    rise = pd.concat([(T[c] - _lag(T[c], W)) * rate for c in T], axis=1)
    neigh = pd.concat([T[c] - T.drop(columns=c).mean(axis=1) for c in T], axis=1)
    vfall = pd.concat([_lag(V[c], W) - V[c] for c in V], axis=1)
    swell_s = df["swell_pct"].rolling(3, min_periods=1).mean()
    hiss = df["hiss_s"]
    tmax = T.max(axis=1)

    f = pd.DataFrame(index=df.index)
    f["T_max"] = tmax
    f["T2"] = T["T2"]
    f["T2_rise_c_per_min"] = rise["T2"]
    f["T_rise_max_c_per_min"] = rise.max(axis=1)
    f["neigh_diff_max"] = neigh.max(axis=1)
    f["vdrop_10s"] = vfall.max(axis=1)
    f["V_min"] = V.min(axis=1)
    f["V_below_others"] = pd.concat([V.drop(columns=c).mean(axis=1) - V[c] for c in V], axis=1).max(axis=1)
    f["T2_rise_60s_c_per_min"] = T["T2"].rolling(5, min_periods=1).mean().pipe(lambda s: s - _lag(s, 60))
    f["swell_now"] = swell_s
    f["swell_slope"] = (swell_s - _lag(swell_s, W)) / W
    f["swell_max_long"] = swell_s.rolling(L, min_periods=1).max()
    f["hiss_now"] = hiss
    f["hiss_count_10s"] = (hiss > 0).rolling(W, min_periods=1).sum()
    f["hiss_max_long"] = hiss.rolling(L, min_periods=1).max()
    f["temp_band"] = np.select([tmax >= 55, tmax >= 45], [2, 1], 0)
    f["time_above_45"] = (tmax >= 45).rolling(L, min_periods=1).sum()
    f["fw_total"] = df["total"] if "total" in df else 0
    return f[FEATURES].astype(float)


def features_last(window_df: pd.DataFrame) -> pd.Series:
    """Features for the newest row of a live window (pass the last HISTORY_S rows)."""
    return features_for_run(window_df.reset_index(drop=True)).iloc[-1]


def priority_labels(run: pd.DataFrame) -> pd.Series:
    """Ground-truth priority per row (see PRIORITY RULE in config.py)."""
    base = run["fault_type"].map(C.PRIORITY_BASE)
    tmax = run[["T1", "T2", "T3"]].max(axis=1)
    faulty = run["fault_type"] != "normal"
    vented = (run["hiss_s"].where(faulty, 0).cummax() >= C.PRIORITY_RUNAWAY_VENT_HISS_S)
    crit = faulty & ((tmax >= C.PRIORITY_CRITICAL_TEMP_C) |
                     ((run["fault_type"] == "full_runaway") & vented))
    return base.where(~crit, "critical")


def build_dataset(df: pd.DataFrame, stride: int = 1) -> pd.DataFrame:
    """Features + labels for every run in a long dataframe (needs run_id, fault_type)."""
    parts = []
    for _, run in df.groupby("run_id", sort=False):
        run = run.reset_index(drop=True)
        f = features_for_run(run)
        f["fault_type"] = run["fault_type"]
        f["priority"] = priority_labels(run)
        for c in ("run_id", "run_class", "fault_start", "t_s", "oldAlarm", "status"):
            if c in run:
                f[c] = run[c].values
        parts.append(f.iloc[::stride])
    return pd.concat(parts, ignore_index=True)
