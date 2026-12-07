"""Consistency check between the classifier and the raw sensor evidence.

Three jobs:
  1. build_evidence()      what the sensors actually show (swelling / venting / heating / voltage drop)
  2. check_consistency()   does the classifier's fault type claim a sign the sensors do NOT show?
  3. check_report()        post-check of a written report: every number must be a real reading
                           and it must not claim venting / swelling / heating that is absent.
Plus evidence_report(): an honest template that only describes what the sensors show.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import config as C  # noqa: E402

SIGNS = ("swelling", "venting", "heating", "voltage_drop")

# which sensor signs each fault type claims (it must not be named without them)
REQUIRED_SIGNS = {
    "normal": (),
    "swelling": ("swelling",),
    "venting": ("venting",),
    "overheating": ("heating",),
    "voltage_drop": ("voltage_drop",),
    "swelling_venting": ("swelling", "venting"),
    "full_runaway": ("venting",),     # a runaway is only confirmed once the cell has vented
}


# ------------------------------------------------------------------ 1. evidence
def build_evidence(reading: dict, features: dict) -> dict:
    """Signs seen in the raw readings. 'hiss/swell seen' look at the whole event window (last 2 min)."""
    f = features
    swell_max = max(float(f.get("swell_max_long", 0)), float(reading.get("swell_pct", 0)))
    hiss_max = max(int(f.get("hiss_max_long", 0)), int(reading.get("hiss_s", 0)))
    # the 10 s rise is noisy (+-1 C/min from sensor noise alone), so it only counts when the
    # smoothed 60 s rise agrees that T2 is going up; a sustained 60 s rise counts on its own
    rise10, rise60 = float(f.get("T2_rise_c_per_min", 0)), float(f.get("T2_rise_60s_c_per_min", 0))
    t2_rise = max(rise60, rise10 if rise60 >= C.EVIDENCE_RISE60_CONFIRM_C else 0.0)
    # a rise below the heating threshold is sensor noise / drift: T2 is "stable" and its rise is 0
    t2_rising = t2_rise >= C.EVIDENCE_RISE_C_PER_MIN
    if not t2_rising:
        t2_rise = 0.0
    neigh = float(f.get("neigh_diff_max", 0))
    vdrop = max(float(f.get("vdrop_10s", 0)), float(f.get("V_below_others", 0)))
    swell_now = float(reading.get("swell_pct", 0))
    if swell_max >= C.EVIDENCE_SWELL_PCT and swell_now <= swell_max - C.EVIDENCE_DEFLATE_PCT and float(f.get("swell_slope", 0)) <= 0:
        swell_trend = "falling"        # swelled earlier, now going down (deflating)
    elif float(f.get("swell_slope", 0)) > 0.2:
        swell_trend = "rising"
    else:
        swell_trend = "steady"
    return {
        "swelling": swell_max >= C.EVIDENCE_SWELL_PCT,
        "venting": hiss_max >= C.EVIDENCE_HISS_S,
        "heating": t2_rise >= C.EVIDENCE_RISE_C_PER_MIN or neigh >= C.EVIDENCE_NEIGH_DIFF_C,
        "voltage_drop": vdrop >= C.EVIDENCE_VDROP_V,
        "T2_trend": "rising" if t2_rising else "stable",
        "swell_trend": swell_trend,
        "values": {"swell_max_pct": round(swell_max, 1), "swell_now_pct": round(float(reading.get("swell_pct", 0)), 1),
                   "hiss_max_s": hiss_max, "T2_rise_c_per_min": round(t2_rise, 1),
                   "neigh_diff_c": round(neigh, 1), "vdrop_v": round(vdrop, 3)},
    }


# ------------------------------------------------------------------ 2. classifier vs evidence
def check_consistency(fault_type: str, evidence: dict) -> dict:
    missing = [s for s in REQUIRED_SIGNS.get(fault_type, ()) if not evidence[s]]
    return {"consistency": "mismatch" if missing else "ok", "missing_signs": missing}


def lowered_confidence(conf: float) -> float:
    return round(conf * C.MISMATCH_CONFIDENCE_FACTOR, 3)


def evidence_lines(evidence: dict) -> str:
    v = evidence["values"]
    yes = lambda b: "YES" if b else "NO"  # noqa: E731
    return (f"swelling {yes(evidence['swelling'])} (max {v['swell_max_pct']:.1f}%, now {v['swell_now_pct']:.1f}%); "
            f"venting {yes(evidence['venting'])} (max hiss {v['hiss_max_s']} s); "
            f"heating {yes(evidence['heating'])} ("
            + (f"T2 rise {v['T2_rise_c_per_min']:.1f} C/min" if evidence.get("T2_trend") == "rising" else "T2 stable")
            + f", neighbour diff {v['neigh_diff_c']:.1f} C); "
            f"voltage drop {yes(evidence['voltage_drop'])} ({v['vdrop_v']:.3f} V)")


def mismatch_instruction(fault_type: str, evidence: dict, missing: list[str]) -> str:
    """Extra lines added to the LLM prompt when the classifier and the sensors disagree."""
    return ("EVIDENCE CHECK: MISMATCH. The classifier says " + fault_type + " but the sensors do NOT show: "
            + ", ".join(m.replace("_", " ") for m in missing) + ".\n"
            "SENSOR EVIDENCE: " + evidence_lines(evidence) + "\n"
            "INSTRUCTION: Describe ONLY what the sensors show. Do not say the cell vented, swelled or is heating "
            "unless the evidence says YES. Start STATUS with 'UNCERTAIN' and say the diagnosis is uncertain.")


# ------------------------------------------------------------------ 3. report post-check
_NUM = re.compile(r"(?<![A-Za-z])\d+(?:\.\d+)?")
# numbers that appear in the fixed report wording (step numbers, "cell 2", "55 C limit", "10-30 s", ...)
ALLOWED_CONSTANTS = {0, 1, 2, 3, 4, 5, 6, 10, 30, 45, 50, 55, 60}
_CLAIM_SECTIONS = ("STATUS", "WHAT IS HAPPENING", "LIKELY CAUSE")
_NEGATION = re.compile(r"\b(no|not|never|none|without|absent|yet to|nor)\b|n't", re.I)
_CLAIM_WORDS = {
    "venting": re.compile(r"\b(vents|vented|venting|vent has|gas (?:escap|releas)\w*|released gas|ruptur\w*)\b", re.I),
    "swelling": re.compile(r"\b(swelling|swelled|swells|swollen|bulg\w*)\b", re.I),
    "heating": re.compile(r"\b(heating|overheat\w*|self-heat\w*|hotter than|heating at|rising at)\b", re.I),
}


def _known_values(reading: dict, result: dict, evidence: dict | None) -> list[float]:
    vals: list[float] = []
    for d in (reading, result.get("features", {}), (evidence or {}).get("values", {}),
              result.get("probabilities", {})):
        for v in d.values():
            if isinstance(v, (int, float)) and not isinstance(v, bool):
                vals.append(abs(float(v)))
    for k in ("confidence", "confidence_raw"):
        if isinstance(result.get(k), (int, float)):
            vals.append(float(result[k]))
    return vals


def _matches(num_txt: str, known: list[float]) -> bool:
    x = float(num_txt)
    if x in ALLOWED_CONSTANTS:
        return True
    decimals = len(num_txt.split(".")[1]) if "." in num_txt else 0
    tol = 0.5 * 10 ** -decimals + 1e-6            # "26.5" matches 26.46..26.55; "27" matches 26.5..27.5
    return any(abs(x - v) <= tol for v in known)


def _sections(report: str) -> dict:
    out, cur = {}, None
    for line in report.splitlines():
        m = re.match(r"\s*([A-Z /&]+):\s*(.*)", line)
        if m and m.group(1).strip() in ("STATUS", "WHAT IS HAPPENING", "LIKELY CAUSE", "IMMEDIATE ACTIONS",
                                        "INSPECTION / NEXT STEPS", "CONFIDENCE & NOTES"):
            cur = m.group(1).strip(); out[cur] = m.group(2)
        elif cur:
            out[cur] += " " + line
    return out


def check_report(report: str, reading: dict, result: dict, evidence: dict,
                 require_uncertain: bool = False) -> dict:
    """-> {"ok": bool, "problems": [...]}"""
    problems = []
    known = _known_values(reading, result, evidence)
    bad = sorted({n for n in _NUM.findall(report) if not _matches(n, known)}, key=float)
    if bad:
        problems.append("numbers not in the readings: " + ", ".join(bad))

    secs = _sections(report)
    claim_text = " ".join(secs.get(s, "") for s in _CLAIM_SECTIONS) if secs else report
    for sentence in re.split(r"(?<=[.;:!?])\s+", claim_text):
        for sign, pat in _CLAIM_WORDS.items():
            if not evidence[sign] and pat.search(sentence) and not _NEGATION.search(sentence):
                problems.append(f"claims {sign} but the sensors do not show it: '{sentence.strip()[:80]}'")
    if require_uncertain and "uncertain" not in report.lower():
        problems.append("classifier/sensor mismatch but the report does not say the diagnosis is uncertain")
    return {"ok": not problems, "problems": problems}


# ------------------------------------------------------------------ honest template for mismatches
def evidence_report(reading: dict, result: dict, evidence: dict, missing: list[str]) -> str:
    """Describes only what the sensors show, and says the diagnosis is uncertain."""
    v = evidence["values"]
    seen, absent = [], []
    (seen if evidence["swelling"] else absent).append(
        f"swelling on cell 2 (flex sensor now {v['swell_now_pct']:.1f} %, max {v['swell_max_pct']:.1f} % in the last 2 min)"
        if evidence["swelling"] else "swelling")
    (seen if evidence["venting"] else absent).append(
        f"venting hiss (longest {v['hiss_max_s']} s)" if evidence["venting"] else "venting hiss")
    (seen if evidence["heating"] else absent).append(
        ("abnormal heating (" + (f"T2 rise {v['T2_rise_c_per_min']:.1f} C/min, " if evidence.get("T2_trend") == "rising"
                                 else "T2 stable, ") + f"neighbour difference {v['neigh_diff_c']:.1f} C)")
        if evidence["heating"] else "abnormal heating")
    (seen if evidence["voltage_drop"] else absent).append(
        f"a voltage drop ({v['vdrop_v']:.3f} V)" if evidence["voltage_drop"] else "voltage drop")
    t_max = max(reading["T1"], reading["T2"], reading["T3"])
    what = (f"The sensors show {'; '.join(seen) if seen else 'no clear fault sign'}. "
            f"There is no {', no '.join(absent)}. " if absent else
            f"The sensors show {'; '.join(seen)}. ")
    what += f"Temperatures are {reading['T1']:.1f}/{reading['T2']:.1f}/{reading['T3']:.1f} C (hottest {t_max:.1f} C)."
    fault = result["fault_type"]
    pack = ("The firmware has already cut the pack; keep it disconnected." if int(reading.get("packOn", 1)) == 0
            else "The firmware has not cut the pack; it acts on its own thresholds.")
    return (f"STATUS: UNCERTAIN - {result['priority'].upper()}\n"
            f"WHAT IS HAPPENING: {what}\n"
            f"LIKELY CAUSE: Diagnosis uncertain. The classifier suggested {fault.replace('_', ' ')}, but the sensors "
            f"do not show {' or '.join(m.replace('_', ' ') for m in missing)}, so this is not confirmed.\n"
            f"IMMEDIATE ACTIONS: 1. Monitor closely and re-check in the next 10-30 s. "
            f"2. Keep people at a safe distance from the rig until the readings settle. 3. {pack}\n"
            f"INSPECTION / NEXT STEPS: If the signs above persist, inspect cell 2 once it is cool and at rest.\n"
            f"CONFIDENCE & NOTES: Classifier confidence lowered to {result['confidence']:.2f} because it disagrees "
            f"with the sensor evidence. Monitoring only: safety actions are handled by the ESP32 firmware.")
