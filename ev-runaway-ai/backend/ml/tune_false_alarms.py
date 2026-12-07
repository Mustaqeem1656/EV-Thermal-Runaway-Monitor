"""Fix 3: try ways to cut false alarms on normal runs and compare them on the SAME held-out test runs.

    python -m ml.tune_false_alarms            # runs every variant, prints the before/after table
    python -m ml.tune_false_alarms --save     # also saves the winning models to models/

Variants
  A  baseline: current data, current RF settings, no confidence threshold
  B  A + confidence threshold (picked on a validation slice of the TRAIN runs, never on the test runs)
  C  extra "hard normal" training runs (warm room, fan blips, short noises, slow drift) + threshold
  D  C + more trees (class_weight="balanced" is already on)
The test runs are the original held-out 20 % and are never used for training or for choosing anything.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import accuracy_score

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config as C  # noqa: E402
from ml.features import FEATURES, build_dataset  # noqa: E402
from ml.train_classifier import detection_report, split_runs  # noqa: E402
from sim.simulator import generate_hard_normal_runs  # noqa: E402


def smoothed_pred(model, feat: pd.DataFrame, threshold: float) -> np.ndarray:
    """Same as the live pipeline: 5 s probability average, then the confidence threshold."""
    proba = pd.DataFrame(model.predict_proba(feat[FEATURES]), columns=model.classes_)
    proba = proba.groupby(feat["run_id"].values).transform(lambda c: c.rolling(C.SMOOTH_S, min_periods=1).mean())
    pred = proba.idxmax(axis=1).to_numpy().copy()
    pred[(pred != "normal") & (proba.max(axis=1).to_numpy() < threshold)] = "normal"
    return pred


def summarise(model_f, model_p, test, threshold) -> dict:
    ps = smoothed_pred(model_f, test, threshold)
    det, summ = detection_report(test, ps)
    pp = model_p.predict(test[FEATURES])
    faults = det.dropna(subset=["ml_correct_s"])
    return {
        "false_alarm_pct": summ["normal_runs_false_alarm_pct"],
        "fault_acc_pct": round(100 * accuracy_score(test.fault_type, ps), 1),
        "priority_acc_pct": round(100 * accuracy_score(test.priority, pp), 1),
        "detected_pct": round(100 * det.ml_correct_s.notna().mean(), 1),
        "mean_detect_s": round(float(faults.ml_correct_s.mean()), 1),
        "mean_any_fault_s": round(float(det.ml_any_fault_s.dropna().mean()), 1),
        "per_class": {k: v for k, v in summ.items() if isinstance(v, dict)},
    }


def pick_threshold(model_f, val, max_extra_delay_s=3.0) -> float:
    """Highest threshold whose mean detection time on the VALIDATION runs is at most
    max_extra_delay_s slower than with no threshold, and that still detects every fault run it did before."""
    base = summarise_val(model_f, val, 0.0)
    best = 0.0
    for thr in np.arange(0.30, 0.71, 0.05):
        s = summarise_val(model_f, val, thr)
        print(f"    val thr={thr:.2f}: false alarms {s['fa']:.1f}%  mean detect {s['det']:.1f}s  detected {s['found']:.1f}%")
        if s["det"] <= base["det"] + max_extra_delay_s and s["found"] >= base["found"] - 0.5:
            best = float(round(thr, 2))
    return best


def summarise_val(model_f, val, thr):
    det, summ = detection_report(val, smoothed_pred(model_f, val, thr))
    return {"fa": summ["normal_runs_false_alarm_pct"], "det": float(det.ml_correct_s.dropna().mean()),
            "found": 100 * det.ml_correct_s.notna().mean()}


def train(train_feat, n_estimators, class_weight="balanced"):
    params = dict(C.RF_PARAMS, n_estimators=n_estimators, class_weight=class_weight)
    return (RandomForestClassifier(**params).fit(train_feat[FEATURES], train_feat.fault_type),
            RandomForestClassifier(**params).fit(train_feat[FEATURES], train_feat.priority))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--save", action="store_true")
    ap.add_argument("--save-variant", default="F", choices=["C", "D", "E", "F"])
    a = ap.parse_args()
    df = pd.read_parquet(C.SYNTH_DIR / "runs.parquet")
    train_df, test_df = split_runs(df, C.TEST_RUN_FRACTION)          # identical split to train_classifier.py
    tr_df, val_df = split_runs(train_df, 0.15, seed=1)                # validation slice for picking the threshold
    print(f"train runs={tr_df.run_id.nunique()} val runs={val_df.run_id.nunique()} test runs={test_df.run_id.nunique()}")
    t0 = time.time()
    cache = C.SYNTH_DIR / "tuning_features"
    if (cache / "extra.parquet").exists():
        test, val, tr, extra = (pd.read_parquet(cache / f"{k}.parquet") for k in ("test", "val", "tr", "extra"))
    else:
        test = build_dataset(test_df)
        val = build_dataset(val_df)
        tr = build_dataset(tr_df, stride=C.TRAIN_ROW_STRIDE)
        extra_df = generate_hard_normal_runs(C.SIM_EXTRA_HARD_NORMAL_RUNS, start_id=int(df.run_id.max()) + 1)
        extra = build_dataset(extra_df, stride=C.TRAIN_ROW_STRIDE)
        cache.mkdir(exist_ok=True)
        for k, d in (("test", test), ("val", val), ("tr", tr), ("extra", extra)):
            d.to_parquet(cache / f"{k}.parquet")
    print(f"features ready in {time.time() - t0:.0f}s (+{extra.run_id.nunique()} extra hard-normal runs)")

    results, models = {}, {}
    # A / B: original data
    t0 = time.time(); mf, mp = train(tr, C.RF_PARAMS["n_estimators"]); print(f"A trained {time.time()-t0:.0f}s")
    results["A baseline"] = summarise(mf, mp, test, 0.0)
    thr = pick_threshold(mf, val); print(f"  B threshold picked: {thr}")
    results[f"B + threshold {thr}"] = summarise(mf, mp, test, thr)
    # C: + hard normals
    tr_c = pd.concat([tr, extra], ignore_index=True)
    t0 = time.time(); mf, mp = train(tr_c, C.RF_PARAMS["n_estimators"]); print(f"C trained {time.time()-t0:.0f}s")
    results["C + hard normals (no threshold)"] = summarise(mf, mp, test, 0.0)
    thr_c = pick_threshold(mf, val); print(f"  C threshold picked: {thr_c}")
    results[f"C + hard normals + threshold {thr_c}"] = summarise(mf, mp, test, thr_c)
    models["C"] = (mf, mp, thr_c)
    # D: + more trees
    t0 = time.time(); mf, mp = train(tr_c, C.RF_N_ESTIMATORS_TUNED); print(f"D trained {time.time()-t0:.0f}s")
    thr_d = pick_threshold(mf, val); print(f"  D threshold picked: {thr_d}")
    results[f"D + {C.RF_N_ESTIMATORS_TUNED} trees + threshold {thr_d}"] = summarise(mf, mp, test, thr_d)
    models["D"] = (mf, mp, thr_d)
    # E / F: no class balancing (extra normal runs then really add weight to "normal")
    t0 = time.time(); mf, mp = train(tr, C.RF_PARAMS["n_estimators"], None); print(f"E trained {time.time()-t0:.0f}s")
    thr_e = pick_threshold(mf, val); print(f"  E threshold picked: {thr_e}")
    results[f"E unbalanced + threshold {thr_e}"] = summarise(mf, mp, test, thr_e)
    models["E"] = (mf, mp, thr_e)
    t0 = time.time(); mf, mp = train(tr_c, C.RF_N_ESTIMATORS_TUNED, None); print(f"F trained {time.time()-t0:.0f}s")
    results["F unbalanced + hard normals + more trees (no thr)"] = summarise(mf, mp, test, 0.0)
    thr_f = pick_threshold(mf, val); print(f"  F threshold picked: {thr_f}")
    results[f"F unbalanced + hard normals + more trees + thr {thr_f}"] = summarise(mf, mp, test, thr_f)
    models["F"] = (mf, mp, thr_f)

    table = pd.DataFrame({k: {c: v[c] for c in ("false_alarm_pct", "fault_acc_pct", "priority_acc_pct",
                                                "detected_pct", "mean_detect_s", "mean_any_fault_s")}
                          for k, v in results.items()}).T
    print("\n=== same 602 held-out test runs ===\n" + table.to_string())
    C.REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    json.dump(results, open(C.REPORTS_DIR / "false_alarm_tuning.json", "w"), indent=2, default=float)
    table.to_csv(C.REPORTS_DIR / "false_alarm_tuning.csv")
    if a.save:
        key = a.save_variant
        mf, mp, thr = models[key]
        for m in (mf, mp):
            m.set_params(n_jobs=-1)
        joblib.dump(mf, C.MODELS_DIR / "rf_fault.joblib", compress=3)
        joblib.dump(mp, C.MODELS_DIR / "rf_priority.joblib", compress=3)
        print(f"saved variant {key} models (threshold {thr}; set EVENT_CONFIDENCE_THRESHOLD in config.py)")


if __name__ == "__main__":
    main()
