"""Build the instruction dataset (Qwen chat format JSONL) for LoRA fine-tuning.

Input  = the SAME prompt the live pipeline sends: compact snapshot (readings + features + classifier
         output + EVIDENCE line + 2-3 knowledge chunks), plus the EVIDENCE CHECK: MISMATCH instruction
         when the classifier claims a sign the sensors do not show.
Output = an evidence-driven report: every sentence follows the evidence dict used by the post-check
         (llm.consistency.build_evidence). A sign is only described as present when the evidence says
         YES; absent signs are left out or stated as absent ("No venting hiss detected", "Temperature
         stable"). Mismatches always get an UNCERTAIN report.

Every target report is run through the live post-check (check_report) before it is written; any that
fail are dropped and the pass rate is printed (it must be 100 %).

    python -m llm.make_finetune_data
"""
from __future__ import annotations

import json
import random
import sys
from collections import Counter
from pathlib import Path

import joblib
import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config as C  # noqa: E402
from llm.consistency import (REQUIRED_SIGNS, build_evidence, check_consistency, check_report,  # noqa: E402
                             lowered_confidence, mismatch_instruction)
from llm.prompting import chat_messages, format_snapshot  # noqa: E402
from llm.templates import ACTIONS, CAUSE, INSPECT, PACK_LINE, UNCERTAIN_CONF  # noqa: E402
from ml.features import FEATURES, features_for_run  # noqa: E402
from rag.build_kb import query_for, retrieve  # noqa: E402

N_EXAMPLES = 1500
EVAL_FRACTION = 0.1
# minimum share of the hard cases the old adapter got wrong (taken first, the rest is balanced by fault)
QUOTA = {"mismatch": 300, "deflating": 150, "swelling_only": 150, "noisy_stable": 150, "low_conf": 120}


# ====================================================================== evidence-driven report writer
def _f1(x):
    return f"{float(x):.1f}"


def _what(reading: dict, res: dict, ev: dict, rng: random.Random) -> str:
    v, f = ev["values"], res["features"]
    sw, vent, heat, vd = ev["swelling"], ev["venting"], ev["heating"], ev["voltage_drop"]
    out = []
    # stage sentence (only names signs that are present; absent ones are negated)
    if sw and vent and heat:
        out.append("Thermal runaway sequence: swelling, venting and heating have all been seen on cell 2.")
    elif sw and vent:
        out.append(rng.choice(["Two runaway stages have been seen (swelling, then venting), but the hot stage has not started.",
                               "Cell 2 has gone through swelling and venting; there is no abnormal heating yet."]))
    elif sw and not (vent or heat or vd) and ev["swell_trend"] != "falling":
        out.append(rng.choice(["This is the early swelling stage only: no venting and no abnormal heating yet.",
                               "Only the early sign is present: cell 2 is swollen, with no venting hiss and no heating."]))

    # swelling
    if sw:
        if ev["swell_trend"] == "falling":
            out.append(rng.choice([
                f"Cell 2 swelled to a peak of {_f1(v['swell_max_pct'])} % but the flex sensor is now going down "
                f"({_f1(v['swell_now_pct'])} %), so the swelling is easing.",
                f"The flex sensor on cell 2 peaked at {_f1(v['swell_max_pct'])} % in the last 2 min and has dropped "
                f"back to {_f1(v['swell_now_pct'])} %: the cell is deflating."]))
        elif ev["swell_trend"] == "rising":
            out.append(f"Cell 2 is swelling: the flex sensor reads {_f1(v['swell_now_pct'])} % and is still rising "
                       f"(peak {_f1(v['swell_max_pct'])} % in the last 2 min).")
        else:
            out.append(f"Cell 2 is swollen: the flex sensor reads {_f1(v['swell_now_pct'])} % "
                       f"(peak {_f1(v['swell_max_pct'])} % in the last 2 min).")
    elif vent or heat or vd or res["fault_type"] != "normal" or rng.random() < 0.5:
        out.append(f"No swelling (flex sensor {_f1(v['swell_now_pct'])} %).")

    # venting
    if vent:
        hiss_now = int(reading.get("hiss_s", 0))
        if hiss_now >= 1:
            out.append(f"Venting hiss detected: {hiss_now} s of continuous hiss right now "
                       f"(longest {v['hiss_max_s']} s in the last 2 min).")
        else:
            out.append(rng.choice([f"The cell has vented: a {v['hiss_max_s']} s hiss was heard in the last 2 min and it has now stopped.",
                                   f"A venting hiss of {v['hiss_max_s']} s was heard in the last 2 min; it is quiet now."]))
    else:
        out.append(rng.choice(["No venting hiss detected.", "There is no venting hiss."]))

    # heating (a T2 rise below the threshold is noise: T2 is stable)
    if heat:
        if ev["T2_trend"] == "rising" and v["neigh_diff_c"] >= C.EVIDENCE_NEIGH_DIFF_C:
            out.append(f"Cell 2 is heating: T2 is {_f1(reading['T2'])} C, rising at {_f1(v['T2_rise_c_per_min'])} C/min "
                       f"and {_f1(v['neigh_diff_c'])} C above its neighbours.")
        elif ev["T2_trend"] == "rising":
            out.append(f"Cell 2 is heating at {_f1(v['T2_rise_c_per_min'])} C/min (T2 {_f1(reading['T2'])} C).")
        else:
            out.append(f"Cell 2 is {_f1(v['neigh_diff_c'])} C hotter than its neighbours (T2 {_f1(reading['T2'])} C), "
                       f"although its temperature is not climbing fast right now.")
    else:
        out.append(rng.choice([f"Temperature stable (hottest cell {_f1(f['T_max'])} C).",
                               f"Temperatures are stable; the hottest cell is {_f1(f['T_max'])} C.",
                               f"There is no abnormal heating: temperature is stable at {_f1(f['T_max'])} C on the hottest cell."]))
        if abs(float(f.get("T2_rise_c_per_min", 0))) >= 0.5 and rng.random() < 0.6:
            out.append("Small temperature changes are sensor noise, not heating.")

    # voltage
    if vd:
        out.append(f"One cell's voltage is {v['vdrop_v']:.3f} V low (V1/V2/V3 = "
                   f"{reading['V1']:.3f}/{reading['V2']:.3f}/{reading['V3']:.3f} V).")
    elif rng.random() < 0.5:
        out.append("Voltages are balanced.")
    out.append(f"Temperatures are {_f1(reading['T1'])}/{_f1(reading['T2'])}/{_f1(reading['T3'])} C.")
    return " ".join(out)


def _stage_name(ev: dict) -> str:
    if ev["swelling"] and ev["swell_trend"] == "falling" and not ev["venting"]:
        return "a cell that swelled and is now deflating"
    if ev["swelling"] and not (ev["venting"] or ev["heating"]):
        return "the early swelling stage"
    if ev["swelling"] and ev["venting"] and not ev["heating"]:
        return "swelling followed by venting, before the hot stage"
    if ev["voltage_drop"] and not (ev["swelling"] or ev["venting"] or ev["heating"]):
        return "an electrical fault on one cell"
    if not (ev["swelling"] or ev["venting"] or ev["heating"] or ev["voltage_drop"]):
        return "no clear fault"
    return "only the signs listed above"


def _cause(res: dict, ev: dict, mismatch: bool, missing: list[str], rng: random.Random) -> str:
    fault = res["fault_type"]
    if mismatch:
        return (f"Diagnosis uncertain. The classifier suggested {fault.replace('_', ' ')}, but the sensors do not show "
                f"{' or '.join(m.replace('_', ' ') for m in missing)}, so this is not confirmed. "
                f"The readings fit {_stage_name(ev)}.")
    if fault == "normal":
        return rng.choice(CAUSE["normal"])
    if fault == "full_runaway" and not ev["heating"]:
        return ("Gas built up inside the cell and was released. This is the sequence that leads to thermal runaway; "
                "a fast temperature rise may come next.")
    if fault == "swelling" and ev["swell_trend"] == "falling":
        return ("Gas built up inside cell 2 earlier. The falling flex reading suggests the pressure is easing, "
                "but a cell that has swollen stays damaged.")
    return rng.choice(CAUSE[fault])


def evidence_driven_report(reading: dict, res: dict, ev: dict, mismatch: bool, missing: list[str],
                           rng: random.Random) -> str:
    fault, prio, conf = res["fault_type"], res["priority"], res["confidence"]
    uncertain = mismatch or (conf < UNCERTAIN_CONF and fault != "normal")
    probs = sorted(res.get("probabilities", {}).items(), key=lambda kv: -kv[1])
    runner = probs[1] if len(probs) > 1 else (None, 0.0)
    pack = int(reading.get("packOn", 1))

    what = _what(reading, res, ev, rng)
    if uncertain and not mismatch:
        what = "Signals are mixed and the diagnosis is uncertain. " + what

    if mismatch:
        actions = ["Monitor closely and re-check in the next 10-30 s.",
                   "Keep people at a safe distance from the rig until the readings settle."]
        if ev["venting"]:
            actions.append("Ventilate the area and keep ignition sources away.")
        elif ev["swelling"]:
            actions.append("Do not press, puncture or flatten the swollen cell.")
    else:
        actions = list(ACTIONS[fault])
        if fault == "full_runaway" and not ev["heating"]:
            actions = [a.replace(" while it is heating", "") for a in actions]
        if uncertain:
            actions = ["Monitor closely; do not take further action on this reading alone."] + actions[:2]
    if fault != "normal":
        actions.append(rng.choice(PACK_LINE[pack]))
    actions_txt = " ".join(f"{i}. {a}" for i, a in enumerate(actions, 1))

    if mismatch:
        inspect = rng.choice(["If the signs above persist, inspect cell 2 once it is cool and at rest.",
                              "Re-check the sensors (flex, microphone, thermistors) and inspect cell 2 when it is cool and at rest."])
    elif ev["swelling"] and ev["swell_trend"] == "falling":
        inspect = ("Even though the flex reading is going down, quarantine cell 2 after it cools; "
                   "a cell that has swollen should not go back into service.")
    else:
        inspect = rng.choice(INSPECT[fault])

    notes = []
    if mismatch:
        # only the lowered value is in the prompt, so only that one may be quoted
        notes.append(f"Classifier confidence lowered to {conf:.2f} because it disagrees with the sensor evidence")
    else:
        notes.append(f"Classifier confidence {conf:.2f}")
    if runner[0]:
        notes.append(f"runner-up {runner[0]} ({runner[1]:.2f})")
    if uncertain and not mismatch:
        notes.append(rng.choice(["uncertain: monitor and re-check in the next 10-30 s",
                                 "low confidence: treat as a possible early sign and keep watching"]))
    t_max = float(res["features"]["T_max"])
    if fault != "normal" and int(reading.get("oldAlarm", 0)) == 0 and t_max < 55:
        notes.append(rng.choice(["the plain 55 C alarm has not fired; this is an early warning",
                                 f"hottest cell is {t_max:.1f} C, below the old 55 C limit"]))
    notes.append(rng.choice(["Monitoring only: safety actions are handled by the ESP32 firmware.",
                             "This report is advisory; the firmware controls the relay, fan and buzzer."]))

    status = ("UNCERTAIN - " + prio.upper()) if uncertain else prio.upper()
    return (f"STATUS: {status}\n"
            f"WHAT IS HAPPENING: {what}\n"
            f"LIKELY CAUSE: {_cause(res, ev, mismatch, missing, rng)}\n"
            f"IMMEDIATE ACTIONS: {actions_txt}\n"
            f"INSPECTION / NEXT STEPS: {inspect}\n"
            f"CONFIDENCE & NOTES: {'; '.join(notes[:-1])}. {notes[-1]}")


# ====================================================================== sample selection
def _clean(reading: dict) -> dict:
    """Only the ESP32 columns, as plain Python types (what the live pipeline sees)."""
    out = {}
    for k in C.CSV_COLUMNS:
        x = reading[k]
        out[k] = x.item() if hasattr(x, "item") else x
    return out


def category(res: dict, ev: dict, mismatch: bool) -> str:
    f = res["features"]
    if mismatch:
        return "mismatch"
    if ev["swelling"] and ev["swell_trend"] == "falling":
        return "deflating"
    if ev["swelling"] and not (ev["venting"] or ev["heating"] or ev["voltage_drop"]):
        return "swelling_only"
    if not ev["heating"] and (abs(float(f["T2_rise_c_per_min"])) >= 0.5 or float(f["T2_rise_60s_c_per_min"]) > 0.2):
        return "noisy_stable"
    if res["confidence"] < UNCERTAIN_CONF and res["fault_type"] != "normal":
        return "low_conf"
    return "other"


def forced_mismatch(res: dict, ev: dict, rng: random.Random) -> dict | None:
    """Same readings, but the classifier claims a fault whose signs the sensors do NOT show
    (mostly a runaway on a cell that only swelled / is deflating / shows noise)."""
    options = [f for f in ("full_runaway", "full_runaway", "swelling_venting", "venting", "overheating", "swelling")
               if check_consistency(f, ev)["consistency"] == "mismatch" and f != res["fault_type"]]
    if not options:
        return None
    fault = rng.choice(options)
    top = round(rng.uniform(0.30, 0.65), 3)
    runner = res["fault_type"] if res["fault_type"] != fault else "swelling"
    second = round(rng.uniform(0.15, min(top, 1 - top)), 3)
    probs = {c: 0.0 for c in C.FAULT_CLASSES}
    probs[fault], probs[runner] = top, second
    rest = [c for c in C.FAULT_CLASSES if c not in (fault, runner)]
    for c in rest:
        probs[c] = round((1 - top - second) / len(rest), 3)
    prio = rng.choice(["high", "critical", "critical"] if fault in ("full_runaway", "swelling_venting") else ["high", "medium"])
    return dict(res, fault_type=fault, priority=prio, confidence=top, probabilities=probs)


def main(n=N_EXAMPLES, seed=0):
    rng = np.random.default_rng(seed)
    pyrng = random.Random(seed)
    df = pd.read_parquet(C.SYNTH_DIR / "runs.parquet")
    rf_f = joblib.load(C.MODELS_DIR / "rf_fault.joblib")
    rf_p = joblib.load(C.MODELS_DIR / "rf_priority.joblib")
    order = np.argsort(rf_f.feature_importances_)[::-1][:4]

    run_ids = rng.choice(df.run_id.unique(), size=1500, replace=False)
    cand = []
    for rid in run_ids:
        run = df[df.run_id == rid].reset_index(drop=True)
        feats = features_for_run(run)
        fs = run.fault_start.iloc[0]
        idx = list(rng.choice(np.arange(len(run)), 2, replace=False))
        if fs >= 0:   # bias towards rows after the fault started (incl. late rows: deflating / post-vent)
            idx += list(rng.integers(fs, len(run), 4))
        for i in idx:
            cand.append((_clean(run.iloc[i].to_dict()), feats.iloc[i]))

    X = pd.DataFrame([c[1][FEATURES] for c in cand])
    pf, pp = rf_f.predict_proba(X), rf_p.predict_proba(X)
    pool = []
    for (reading, feat), prf, prp in zip(cand, pf, pp):
        i = int(np.argmax(prf))
        res = {"fault_type": str(rf_f.classes_[i]), "priority": str(rf_p.classes_[int(np.argmax(prp))]),
               "confidence": round(float(prf[i]), 3),
               "probabilities": {str(c): round(float(p), 3) for c, p in zip(rf_f.classes_, prf)},
               "top_features": {FEATURES[j]: float(feat[FEATURES[j]]) for j in order},
               "features": {k: round(float(v), 3) for k, v in feat.items()}}
        pool.append((reading, res))

    # tag every candidate; add forced mismatches on the swelling-only / deflating / noisy readings
    tagged = []
    for reading, res in pool:
        ev = build_evidence(reading, res["features"])
        cat = category(res, ev, check_consistency(res["fault_type"], ev)["consistency"] == "mismatch")
        tagged.append((reading, res, cat))
        if cat in ("swelling_only", "deflating", "noisy_stable") and pyrng.random() < 0.5:
            fm = forced_mismatch(res, ev, pyrng)
            if fm:
                tagged.append((reading, fm, "mismatch"))
    print("candidate pool:", dict(Counter(t[2] for t in tagged)))

    chosen, used = [], set()
    for cat, q in QUOTA.items():
        lst = [i for i, t in enumerate(tagged) if t[2] == cat]
        for i in pyrng.sample(lst, min(q, len(lst))):
            chosen.append(i); used.add(i)
    rest = [i for i in range(len(tagged)) if i not in used]
    per = max(0, (n - len(chosen)) // len(C.FAULT_CLASSES))
    for f in C.FAULT_CLASSES:
        lst = [i for i in rest if tagged[i][1]["fault_type"] == f]
        chosen += pyrng.sample(lst, min(per, len(lst)))
    pyrng.shuffle(chosen)

    kb_cache: dict = {}
    rows, n_checked, n_pass, fails = [], 0, 0, Counter()
    for i in chosen[:n]:
        reading, res, cat = tagged[i]
        ev = build_evidence(reading, res["features"])
        cons = check_consistency(res["fault_type"], ev)
        mismatch = cons["consistency"] == "mismatch"
        if mismatch:   # exactly what api/pipeline.py does before asking the LLM
            res = dict(res, confidence_raw=res["confidence"], confidence=lowered_confidence(res["confidence"]))
        key = (res["fault_type"], res["priority"])
        if key not in kb_cache:
            kb_cache[key] = retrieve(query_for(*key), 3)
        k = kb_cache[key][: pyrng.choice([2, 3])]
        snap = format_snapshot(reading, res, k)
        if mismatch:
            snap += "\n" + mismatch_instruction(res["fault_type"], ev, cons["missing_signs"])
        report = evidence_driven_report(reading, res, ev, mismatch, cons["missing_signs"], pyrng)
        # gate: the target must pass the SAME post-check the live pipeline applies
        n_checked += 1
        chk = check_report(report, reading, res, ev, require_uncertain=mismatch)
        if not chk["ok"]:
            fails[chk["problems"][0][:60]] += 1
            continue
        n_pass += 1
        rows.append({"messages": chat_messages(snap, report),
                     "fault_type": res["fault_type"], "priority": res["priority"],
                     "confidence": round(res["confidence"], 3), "category": cat, "mismatch": mismatch,
                     # kept so the evaluation can rebuild the live snapshot and run the post-check
                     "reading": reading, "result": {k2: res[k2] for k2 in
                                                    ("fault_type", "priority", "confidence", "probabilities",
                                                     "features", "confidence_raw") if k2 in res},
                     "knowledge": k})

    print(f"\nPOST-CHECK on generated target reports: {n_pass}/{n_checked} passed "
          f"({100 * n_pass / max(n_checked, 1):.1f} %)")
    for p, c in fails.most_common(10):
        print(f"   dropped {c}: {p}")
    for r in rows:   # re-verify what is written (must be 100 %)
        ev = build_evidence(r["reading"], r["result"]["features"])
        assert check_report(r["messages"][2]["content"], r["reading"], r["result"], ev,
                            require_uncertain=r["mismatch"])["ok"]
    print(f"written examples pass rate: 100.0 % ({len(rows)}/{len(rows)})")

    C.FINETUNE_DIR.mkdir(parents=True, exist_ok=True)
    n_eval = int(len(rows) * EVAL_FRACTION)
    for name, part in (("eval.jsonl", rows[:n_eval]), ("train.jsonl", rows[n_eval:])):
        with open(C.FINETUNE_DIR / name, "w", encoding="utf-8") as fh:
            for r in part:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    s = pd.DataFrame(rows)
    print(f"{len(rows)} examples -> train {len(rows)-n_eval}, eval {n_eval}  ({C.FINETUNE_DIR})")
    print(s.fault_type.value_counts().to_string())
    print(s.category.value_counts().to_string())
    print(f"mismatch examples: {int(s.mismatch.sum())}   low-confidence: {(s.confidence < UNCERTAIN_CONF).sum()}")
    for cat in ("mismatch", "deflating", "noisy_stable"):
        r = next(r for r in rows if r["category"] == cat)
        print(f"\n--- example ({cat}) ---\n" + r["messages"][1]["content"] + "\n>>>\n" + r["messages"][2]["content"])


if __name__ == "__main__":
    main()
