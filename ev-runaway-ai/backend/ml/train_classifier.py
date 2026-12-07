"""Train the two Random Forests (fault_type, priority) and write the evaluation report.

    python -m ml.train_classifier              # train on synthetic, test on held-out synthetic runs
    python -m ml.train_classifier --eval-real  # also test the saved models on data/real/*.csv
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import joblib
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import (ConfusionMatrixDisplay, accuracy_score, classification_report,
                             confusion_matrix)

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config as C  # noqa: E402
from ml.features import FEATURES, build_dataset  # noqa: E402


def split_runs(df, frac, seed=0):
    runs = df.groupby("run_id")["run_class"].first()
    rng = np.random.default_rng(seed)
    test = []
    for _, ids in runs.groupby(runs):             # stratified by class, split by RUN
        ids = ids.index.to_numpy().copy(); rng.shuffle(ids)
        test += list(ids[: int(round(len(ids) * frac))])
    test = set(test)
    return df[~df.run_id.isin(test)], df[df.run_id.isin(test)]


def first_sustained(mask: np.ndarray, k: int) -> int | None:
    run = 0
    for i, m in enumerate(mask):
        run = run + 1 if m else 0
        if run >= k:
            return i - k + 1
    return None


def detection_report(test_feat: pd.DataFrame, pred: np.ndarray) -> tuple[pd.DataFrame, dict]:
    """Seconds after fault start until the classifier first (sustained) names the right fault,
    vs. the plain 55 °C alarm and the firmware CRITICAL status."""
    test_feat = test_feat.assign(pred=pred)
    rows, false_alarm_runs, n_normal = [], 0, 0
    k = C.DETECT_CONSECUTIVE_S
    for rid, r in test_feat.groupby("run_id"):
        cls = r.run_class.iloc[0]
        if cls == "normal":
            n_normal += 1
            if first_sustained((r.pred != "normal").to_numpy(), k) is not None:
                false_alarm_runs += 1
            continue
        fs = r.fault_start.iloc[0]
        after = r[r.t_s >= fs]
        def delay(mask):
            i = first_sustained(np.asarray(mask), k if mask is not None else 1)
            return None if i is None else float(after.t_s.iloc[i] - fs)
        rows.append(dict(
            run_id=rid, run_class=cls,
            ml_correct_s=delay((after.pred == cls).to_numpy()),
            ml_any_fault_s=delay((after.pred != "normal").to_numpy()),
            old55_alarm_s=(None if not (after.oldAlarm == 1).any()
                           else float(after.t_s[after.oldAlarm == 1].iloc[0] - fs)),
            fw_critical_s=(None if not (after.status == "CRITICAL").any()
                           else float(after.t_s[after.status == "CRITICAL"].iloc[0] - fs)),
        ))
    det = pd.DataFrame(rows)
    summary = {}
    for cls, g in det.groupby("run_class"):
        summary[cls] = {
            "runs": len(g),
            "ml_detected_pct": round(100 * g.ml_correct_s.notna().mean(), 1),
            "ml_median_s": _med(g.ml_correct_s),
            "ml_any_fault_median_s": _med(g.ml_any_fault_s),
            "old55_fired_pct": round(100 * g.old55_alarm_s.notna().mean(), 1),
            "old55_median_s": _med(g.old55_alarm_s),
            "fw_critical_fired_pct": round(100 * g.fw_critical_s.notna().mean(), 1),
            "fw_critical_median_s": _med(g.fw_critical_s),
        }
    summary["normal_runs_false_alarm_pct"] = round(100 * false_alarm_runs / max(n_normal, 1), 1)
    return det, summary


def _med(s):
    s = s.dropna()
    return None if s.empty else round(float(s.median()), 1)


def plot_cm(y, p, labels, title, path):
    cm = confusion_matrix(y, p, labels=labels, normalize="true")
    fig, ax = plt.subplots(figsize=(8, 7))
    ConfusionMatrixDisplay(cm, display_labels=labels).plot(ax=ax, cmap="Blues", values_format=".2f",
                                                           xticks_rotation=45, colorbar=False)
    ax.set_title(title); fig.tight_layout(); fig.savefig(path, dpi=120); plt.close(fig)


def plot_importance(model, path):
    imp = pd.Series(model.feature_importances_, FEATURES).sort_values()
    fig, ax = plt.subplots(figsize=(7, 6))
    imp.plot.barh(ax=ax, color="#2c7fb8"); ax.set_title("Random Forest feature importance (fault_type)")
    fig.tight_layout(); fig.savefig(path, dpi=120); plt.close(fig)


def evaluate(models, feat, tag):
    out = {}
    pf = models["fault"].predict(feat[FEATURES])
    pp = models["priority"].predict(feat[FEATURES])
    for name, y, p, labels in (("fault_type", feat.fault_type, pf, C.FAULT_CLASSES),
                               ("priority", feat.priority, pp, C.PRIORITY_LEVELS)):
        out[name] = {"accuracy": round(accuracy_score(y, p), 4),
                     "report": classification_report(y, p, labels=labels, output_dict=True, zero_division=0)}
        print(f"\n=== {tag}: {name}  accuracy={out[name]['accuracy']:.3f}")
        print(classification_report(y, p, labels=labels, zero_division=0, digits=3))
        plot_cm(y, p, labels, f"{tag}: {name} (row-normalised)", C.REPORTS_DIR / f"cm_{name}_{tag}.png")
    return out, pf


def eval_real(models):
    files = sorted(C.REAL_DIR.glob("*.csv"))
    if not files:
        print(f"No real recordings in {C.REAL_DIR} yet (record with ingest/recorder.py).")
        return
    runs = []
    for i, f in enumerate(files):
        d = pd.read_csv(f, comment="#")
        d["run_id"] = 100000 + i
        runs.append(d)
    feat = build_dataset(pd.concat(runs, ignore_index=True))
    res, pf = evaluate(models, feat, "real")
    det, summ = detection_report(feat, pf)
    print(json.dumps(summ, indent=2))
    json.dump({"metrics": res, "detection": summ}, open(C.REPORTS_DIR / "metrics_real.json", "w"), indent=2)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--eval-real", action="store_true")
    a = ap.parse_args()
    C.MODELS_DIR.mkdir(parents=True, exist_ok=True); C.REPORTS_DIR.mkdir(parents=True, exist_ok=True)

    if a.eval_real:
        eval_real({"fault": joblib.load(C.MODELS_DIR / "rf_fault.joblib"),
                   "priority": joblib.load(C.MODELS_DIR / "rf_priority.joblib")})
        return

    df = pd.read_parquet(C.SYNTH_DIR / "runs.parquet")
    train_df, test_df = split_runs(df, C.TEST_RUN_FRACTION)
    print(f"train runs={train_df.run_id.nunique()}  test runs={test_df.run_id.nunique()}  (split by run)")
    t0 = time.time()
    train = build_dataset(train_df, stride=C.TRAIN_ROW_STRIDE)
    if C.SIM_EXTRA_HARD_NORMAL_RUNS:          # extra tricky normal runs, TRAINING only (test runs unchanged)
        from sim.simulator import generate_hard_normal_runs
        extra = generate_hard_normal_runs(C.SIM_EXTRA_HARD_NORMAL_RUNS, start_id=int(df.run_id.max()) + 1)
        train = pd.concat([train, build_dataset(extra, stride=C.TRAIN_ROW_STRIDE)], ignore_index=True)
        print(f"+ {C.SIM_EXTRA_HARD_NORMAL_RUNS} extra hard-normal training runs")
    test = build_dataset(test_df, stride=1)          # every second, needed for detection timing
    print(f"features: train rows={len(train):,} test rows={len(test):,} ({time.time()-t0:.0f}s)")

    models = {}
    for key, target in (("fault", "fault_type"), ("priority", "priority")):
        t0 = time.time()
        m = RandomForestClassifier(**C.RF_PARAMS).fit(train[FEATURES], train[target])
        models[key] = m
        joblib.dump(m, C.MODELS_DIR / f"rf_{key}.joblib", compress=3)
        print(f"trained rf_{key} in {time.time()-t0:.0f}s")

    res, pf = evaluate(models, test, "synthetic")
    plot_importance(models["fault"], C.REPORTS_DIR / "feature_importance.png")
    # live-style smoothing: average class probabilities over the last SMOOTH_S seconds of each run
    proba = pd.DataFrame(models["fault"].predict_proba(test[FEATURES]), columns=models["fault"].classes_)
    proba = proba.groupby(test["run_id"].values).transform(lambda c: c.rolling(C.SMOOTH_S, min_periods=1).mean())
    ps = proba.idxmax(axis=1).to_numpy().copy()
    ps[(ps != "normal") & (proba.max(axis=1).to_numpy() < C.EVENT_CONFIDENCE_THRESHOLD)] = "normal"
    _, summ_raw = detection_report(test, pf)
    print(f"[raw per-second predictions] normal runs with a false alarm: {summ_raw['normal_runs_false_alarm_pct']}%")
    det, summ = detection_report(test, ps)
    summ["raw_unsmoothed"] = summ_raw
    det.to_csv(C.REPORTS_DIR / "detection_times.csv", index=False)
    print("\n=== Detection time (seconds after fault start; median over test runs)")
    print(pd.DataFrame({k: v for k, v in summ.items() if isinstance(v, dict) and k != 'raw_unsmoothed'}).T.to_string())
    print(f"Normal runs with a false alarm (>= {C.DETECT_CONSECUTIVE_S}s sustained): "
          f"{summ['normal_runs_false_alarm_pct']}%")
    json.dump({"metrics": res, "detection": summ,
               "feature_importance": dict(zip(FEATURES, models['fault'].feature_importances_.round(4)))},
              open(C.REPORTS_DIR / "metrics_synthetic.json", "w"), indent=2, default=float)
    print(f"\nReports -> {C.REPORTS_DIR}")


if __name__ == "__main__":
    main()
