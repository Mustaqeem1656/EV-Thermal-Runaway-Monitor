"""Fix 1: the classifier is checked against the raw sensors, and every report is post-checked."""
import re

import numpy as np
import pandas as pd

import config as C
from api.pipeline import Pipeline
from llm.consistency import build_evidence, check_consistency, check_report
from ml.features import features_last

PROBS = {k: 0.0 for k in C.FAULT_CLASSES}


def _rows(n, swell, hiss, t2=26.5):
    """n seconds of ESP32 rows. swell / hiss / t2 may be arrays."""
    swell, hiss, t2 = (np.broadcast_to(np.asarray(x, float), (n,)) for x in (swell, hiss, t2))
    return [dict(t_s=i, T1=26.0, T2=float(t2[i]), T3=26.1, V1=3.70, V2=3.70, V3=3.71,
                 swell_pct=float(swell[i]), hiss_s=int(hiss[i]), S1=0, S2=1, S3=0, total=1,
                 status="SUSPICIOUS", oldAlarm=0, packOn=1) for i in range(n)]


def _fixed_classifier(fault, prio, conf=0.49):
    def predict(window: pd.DataFrame):
        feats = features_last(window)
        return {"fault_type": fault, "priority": prio, "confidence": conf,
                "probabilities": {**PROBS, fault: conf, "swelling": round((1 - conf) / 2, 3)},
                "priority_probabilities": {prio: 1.0}, "top_features": {},
                "features": {k: round(float(v), 3) for k, v in feats.items()}}
    return predict


class ScriptedLLM:
    def __init__(self, text):
        self.text, self.calls, self.snapshots = text, 0, []

    def __call__(self, snapshot, knowledge):
        self.calls += 1; self.snapshots.append(snapshot)
        return self.text(snapshot) if callable(self.text) else self.text


def _run(rows, predict, llm, rag, log):
    p = Pipeline(predict_fn=predict, reporter_fn=llm, rag=rag, knowledge_fn=lambda f, p: ["kb"],
                 event_log=log, async_llm=False)
    for r in rows:
        p.process(r)
    return log.list()


# the deflating cell from the old demo: swelled to 36 %, now going down, never vented, not heating
DEFLATING = _rows(60, swell=np.linspace(36.6, 17.0, 60), hiss=0)
BAD_RUNAWAY_REPORT = (
    "STATUS: CRITICAL\n"
    "WHAT IS HAPPENING: Thermal runaway sequence: cell 2 swelled (peak 36.6 %), vented (0 s hiss) and is now "
    "heating at 1.8 C/min (26.5 C, 0.7 C above its neighbours).\n"
    "LIKELY CAUSE: Self-accelerating heating after venting. This is the late stage of runaway.\n"
    "IMMEDIATE ACTIONS: 1. Evacuate the immediate area.\n"
    "CONFIDENCE & NOTES: Classifier confidence 0.49.")


def test_deflating_cell_is_flagged_and_falls_back(fake_rag, tmp_event_log):
    llm = ScriptedLLM(BAD_RUNAWAY_REPORT)
    ev = _run(DEFLATING, _fixed_classifier("full_runaway", "critical"), llm, fake_rag, tmp_event_log)
    assert len(ev) == 1
    e = ev[0]
    assert e["consistency"] == "mismatch"
    assert e["evidence"]["venting"] is False and e["evidence"]["swelling"] is True
    assert "venting" in e["evidence"]["missing_signs"]
    assert e["confidence"] < e["confidence_raw"] == 0.49          # shown confidence lowered
    assert "EVIDENCE CHECK: MISMATCH" in llm.snapshots[0]["extra_instruction"]
    assert e["report_source"] == "template_fallback" and e["source"] == "template_fallback"
    assert not e["report_check"]["ok"]
    assert "UNCERTAIN" in e["report"] and "vented" not in e["report"]
    assert "There is no venting hiss" in e["report"]
    assert fake_rag.cases == {}                                     # mismatched -> never cached


def test_deflating_cell_honest_llm_report_is_kept_but_not_cached(fake_rag, tmp_event_log):
    honest = ("STATUS: UNCERTAIN - CRITICAL\n"
              "WHAT IS HAPPENING: The flex sensor on cell 2 shows swelling that peaked at 36.6 % and is going down. "
              "There is no venting hiss and no abnormal heating.\n"
              "LIKELY CAUSE: Diagnosis uncertain; the sensors do not confirm a runaway.\n"
              "IMMEDIATE ACTIONS: 1. Monitor closely.\nCONFIDENCE & NOTES: Uncertain.")
    ev = _run(DEFLATING, _fixed_classifier("full_runaway", "critical"), ScriptedLLM(honest), fake_rag,
              tmp_event_log)
    e = ev[0]
    assert e["consistency"] == "mismatch" and e["report_source"] == "llm", e["report_check"]
    assert e["report"].startswith("STATUS: UNCERTAIN")
    assert fake_rag.cases == {}


VENTING = _rows(40, swell=1.0, hiss=[0] * 5 + list(range(1, 36)))


def test_correct_venting_case_passes_and_is_cached(fake_rag, tmp_event_log):
    def report(snap):
        r = snap["reading"]
        return ("STATUS: HIGH\n"
                f"WHAT IS HAPPENING: Venting detected: the microphone has heard {r['hiss_s']} s of continuous hiss. "
                f"Temperatures are still {r['T1']:.1f}/{r['T2']:.1f}/{r['T3']:.1f} C and swell is {r['swell_pct']:.1f} %.\n"
                "LIKELY CAUSE: The cell's vent has opened, releasing gas.\n"
                "IMMEDIATE ACTIONS: 1. Keep people away. 2. Ventilate the area.\n"
                f"CONFIDENCE & NOTES: Classifier confidence {snap['result']['confidence']:.2f}; "
                "the plain 55 C alarm has not fired.")
    llm = ScriptedLLM(report)
    ev = _run(VENTING, _fixed_classifier("venting", "high", 0.8), llm, fake_rag, tmp_event_log)
    e = ev[0]
    assert e["consistency"] == "ok" and e["evidence"]["venting"] is True
    assert e["confidence"] == 0.8 and e["confidence_raw"] is None
    assert "extra_instruction" not in llm.snapshots[0]
    assert e["report_check"]["ok"], e["report_check"]
    assert e["report_source"] == "llm" and e["source"] == "llm"
    assert len(fake_rag.cases) == 1


def test_invented_number_falls_back_to_template(fake_rag, tmp_event_log):
    invented = ("STATUS: HIGH\nWHAT IS HAPPENING: Venting detected: 42 s of continuous hiss, cell at 71.3 C.\n"
                "LIKELY CAUSE: The vent opened.\nIMMEDIATE ACTIONS: 1. Keep people away.")
    ev = _run(VENTING, _fixed_classifier("venting", "high", 0.8), ScriptedLLM(invented), fake_rag, tmp_event_log)
    e = ev[0]
    assert e["consistency"] == "ok"
    assert e["report_source"] == "template_fallback"
    assert any("42" in p and "71.3" in p for p in e["report_check"]["problems"])
    assert "42" not in re.findall(r"[0-9.]+", e["report"]) and "hiss of 7 s" in e["report"]
    # the invented LLM text is never cached; only the verified template that replaced it
    assert [c["report"] for c in fake_rag.cases.values()] == [e["report"]]


def test_post_check_unit():
    reading = VENTING[-1]
    feats = features_last(pd.DataFrame(VENTING)).to_dict()
    result = {"features": feats, "confidence": 0.8, "probabilities": {"venting": 0.8}}
    evidence = build_evidence(reading, feats)
    assert check_consistency("venting", evidence)["consistency"] == "ok"
    assert check_consistency("overheating", evidence) == {"consistency": "mismatch", "missing_signs": ["heating"]}
    # rounding is allowed, made-up values are not
    assert check_report(f"WHAT IS HAPPENING: hiss {reading['hiss_s']} s, T2 {reading['T2']:.0f} C.",
                        reading, result, evidence)["ok"]
    assert not check_report("WHAT IS HAPPENING: hiss 99 s.", reading, result, evidence)["ok"]
    # negated mentions are fine, positive claims of an absent sign are not
    assert check_report("WHAT IS HAPPENING: There is no swelling.", reading, result, evidence)["ok"]
    assert not check_report("WHAT IS HAPPENING: Cell 2 is swelling.", reading, result, evidence)["ok"]


def test_runaway_template_before_heating_passes_its_own_check():
    """Swelled + vented but not hot yet: the template must not claim heating (so it can be cached)."""
    from llm.templates import template_report
    rows = _rows(60, swell=np.linspace(5, 28, 60), hiss=[0] * 30 + list(range(1, 10)) + [0] * 21)
    reading = rows[-1]
    feats = features_last(pd.DataFrame(rows)).to_dict()
    result = {"fault_type": "full_runaway", "priority": "critical", "confidence": 0.55, "features": feats,
              "probabilities": {"full_runaway": 0.55, "swelling_venting": 0.45}}
    evidence = build_evidence(reading, feats)
    assert evidence["venting"] and not evidence["heating"]
    rep = template_report(reading, result)
    assert "not rising fast" in rep
    assert check_report(rep, reading, result, evidence)["ok"], check_report(rep, reading, result, evidence)
