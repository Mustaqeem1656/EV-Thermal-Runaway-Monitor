"""Shared prompt format: the same compact snapshot is used for fine-tuning and live reports."""
from __future__ import annotations

from llm.consistency import build_evidence

SYSTEM_PROMPT = (
    "You are the diagnosis assistant of an EV battery thermal-runaway early-warning monitor (demo rig, "
    "3 cells). You only monitor and explain; the ESP32 firmware performs all safety actions and you must "
    "never suggest reconnecting or re-enabling the pack. Use ONLY the numbers given in the snapshot, never "
    "invent readings. Answer in exactly this format:\n"
    "STATUS:\nWHAT IS HAPPENING:\nLIKELY CAUSE:\nIMMEDIATE ACTIONS:\nINSPECTION / NEXT STEPS:\nCONFIDENCE & NOTES:"
)


def evidence_summary(evidence: dict) -> str:
    """One line with the sensor evidence the report must follow (same dict as the post-check)."""
    v = evidence["values"]
    yn = lambda b: "YES" if b else "NO"  # noqa: E731
    swell = (f"swelling {yn(evidence['swelling'])} (now {v['swell_now_pct']:.1f}%, max {v['swell_max_pct']:.1f}%"
             + (", going down" if evidence.get("swell_trend") == "falling" else "") + ")")
    vent = f"venting {yn(evidence['venting'])}" + (f" (max hiss {v['hiss_max_s']}s)" if evidence["venting"] else "")
    if evidence.get("T2_trend") == "rising":
        temp = f"T2 rising {v['T2_rise_c_per_min']:.1f}C/min"
    else:
        temp = "T2 stable"
    heat = f"heating {yn(evidence['heating'])} ({temp}, neighbour_diff {v['neigh_diff_c']:.1f}C)"
    vd = f"voltage_drop {yn(evidence['voltage_drop'])}" + (f" ({v['vdrop_v']:.3f}V)" if evidence["voltage_drop"] else "")
    return f"EVIDENCE: {swell}; {vent}; {heat}; {vd}"


def format_snapshot(reading: dict, result: dict, knowledge: list[str], evidence_line: bool = True) -> str:
    """reading: one ESP32 row (dict). result: classifier.predict() output (needs 'features').
    evidence_line=False gives the older prompt (before the evidence-driven retrain)."""
    f = result["features"]
    probs = sorted(result.get("probabilities", {}).items(), key=lambda kv: -kv[1])
    second = f"{probs[1][0]} {probs[1][1]:.2f}" if len(probs) > 1 else "n/a"
    pack = "connected" if int(reading.get("packOn", 1)) == 1 else "CUT by firmware"
    lines = [
        f"READINGS: T1={reading['T1']:.1f}C T2={reading['T2']:.1f}C T3={reading['T3']:.1f}C | "
        f"V1={reading['V1']:.3f}V V2={reading['V2']:.3f}V V3={reading['V3']:.3f}V | "
        f"swell={reading['swell_pct']:.1f}% | hiss={int(reading['hiss_s'])}s | "
        f"firmware={reading.get('status', '?')} (score {reading.get('total', '?')}) | pack={pack} | "
        f"old55alarm={int(reading.get('oldAlarm', 0))}",
        f"FEATURES: hottest={f['T_max']:.1f}C, T2_rise={f['T2_rise_c_per_min']:.1f}C/min, "
        f"max_rise={f['T_rise_max_c_per_min']:.1f}C/min, neighbour_diff={f['neigh_diff_max']:.1f}C, "
        f"vdrop_10s={f['vdrop_10s']:.3f}V, v_below_others={f['V_below_others']:.3f}V, "
        f"swell_max_2min={f['swell_max_long']:.1f}%, swell_slope={f['swell_slope']:.2f}%/s, "
        f"hiss_max_2min={int(f['hiss_max_long'])}s, hiss_secs_last10={int(f['hiss_count_10s'])}, "
        f"time_above_45C={int(f['time_above_45'])}s",
        f"CLASSIFIER: fault={result['fault_type']} priority={result['priority']} "
        f"confidence={result['confidence']:.2f} (runner-up: {second})",
    ] + ([evidence_summary(build_evidence(reading, f))] if evidence_line else []) + [
        "KNOWLEDGE:",
    ] + [f"- {k.strip()[:500]}" for k in knowledge]
    return "\n".join(lines)


def chat_messages(snapshot_text: str, answer: str | None = None) -> list[dict]:
    msgs = [{"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": snapshot_text}]
    if answer is not None:
        msgs.append({"role": "assistant", "content": answer})
    return msgs
