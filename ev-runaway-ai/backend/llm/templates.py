"""Template report writer.

Used for two things:
  1. making the fine-tuning answers (lots of varied wording, always the real numbers), and
  2. the quick 'template' message the live pipeline logs for low/medium priority events.
"""
from __future__ import annotations

import random

from llm.consistency import build_evidence

UNCERTAIN_CONF = 0.55

WHAT = {
    "normal": [
        "All three cells look normal: hottest cell {T_max:.1f} C, rise {max_rise:.1f} C/min, swell {swell:.1f} %, no sustained hiss.",
        "No fault pattern. Temperatures are {T1:.1f}/{T2:.1f}/{T3:.1f} C and steady ({max_rise:.1f} C/min), voltages are balanced and the flex sensor reads {swell:.1f} %.",
    ],
    "swelling": [
        "Cell 2 is swelling: the flex sensor shows {swell:.1f} % (peak {swell_max:.1f} % in the last 2 min), changing at {swell_slope:.2f} %/s. There is no venting hiss yet (max {hiss_max} s) and the hottest cell is {T_max:.1f} C.",
        "The swell sensor on cell 2 reads {swell:.1f} % (up to {swell_max:.1f} % recently), which means gas is building inside the cell. Temperature is {T2:.1f} C on cell 2 and hiss is {hiss_max} s, so the cell has not vented.",
    ],
    "venting": [
        "Venting detected: the microphone has heard {hiss_max} s of continuous hiss (hiss in {hiss10} of the last 10 s). Temperatures are still {T1:.1f}/{T2:.1f}/{T3:.1f} C and swell is {swell:.1f} %.",
        "A sustained hiss of {hiss_max} s indicates gas escaping from a cell. Heating has not started yet (hottest {T_max:.1f} C, {max_rise:.1f} C/min).",
    ],
    "overheating": [
        "Cell 2 is overheating: {T2:.1f} C, rising at {T2_rise:.1f} C/min and {neigh:.1f} C hotter than its neighbours. There is no swelling ({swell:.1f} %) or venting ({hiss_max} s hiss).",
        "Abnormal heating is happening in one cell: the hottest is {T_max:.1f} C, with a rise of {max_rise:.1f} C/min and a neighbour difference of {neigh:.1f} C. The neighbours ({T1:.1f}/{T3:.1f} C) are rising more slowly, which is consistent with heat conducting out of cell 2.",
    ],
    "voltage_drop": [
        "Cell 2's voltage has dropped: {V2:.3f} V, which is {vbelow:.3f} V below the other cells (fall in the last 10 s: {vdrop:.3f} V). Temperature is steady at {T_max:.1f} C, with no swell or hiss.",
        "One cell is {vbelow:.3f} V below the others (V1/V2/V3 = {V1:.3f}/{V2:.3f}/{V3:.3f} V). There is no heating ({max_rise:.1f} C/min), swelling ({swell:.1f} %) or hiss.",
    ],
    "swelling_venting": [
        "Cell 2 has swollen (peak {swell_max:.1f} %) and has now vented: {hiss_max} s of hiss. Temperature is still {T_max:.1f} C. Two stages of thermal runaway have been seen.",
        "Swelling of {swell_max:.1f} % was followed by a {hiss_max} s venting hiss. The cell is not yet heating fast ({max_rise:.1f} C/min), but this is the runaway sequence.",
    ],
    "full_runaway": [
        "Thermal runaway sequence: cell 2 swelled (peak {swell_max:.1f} %), vented ({hiss_max} s hiss) and is now heating at {T2_rise:.1f} C/min ({T2:.1f} C, {neigh:.1f} C above its neighbours).",
        "All the runaway stages are present: swelling up to {swell_max:.1f} %, a venting hiss of {hiss_max} s, and the hottest cell at {T_max:.1f} C rising at {max_rise:.1f} C/min.",
    ],
}

WHAT_RUNAWAY_NOT_HEATING = (
    "Runaway sequence under way: cell 2 swelled (peak {swell_max:.1f} %) and vented ({hiss_max} s hiss). "
    "The temperature is not rising fast yet ({T_max:.1f} C, {max_rise:.1f} C/min), so the hot stage has not started.")
CAUSE_RUNAWAY_NOT_HEATING = ("Gas built up inside the cell and was released. This is the sequence that leads to "
                             "thermal runaway; a fast temperature rise may come next.")

CAUSE = {
    "normal": ["No fault. Small changes are consistent with room temperature drift and sensor noise.",
               "Nothing abnormal. The readings are within normal noise and drift."],
    "swelling": ["Gas generated inside the cell (electrolyte decomposition), often from overcharge, internal damage or ageing. This is an early stage of runaway.",
                 "Internal gas build-up in cell 2. Possible overcharge, internal defect or heat damage."],
    "venting": ["The cell's vent has opened, or the casing has ruptured, releasing flammable and toxic electrolyte gas.",
                "Pressure inside a cell exceeded its vent limit and gas escaped."],
    "overheating": ["A local fault in cell 2 (internal short or high-resistance joint) is producing heat. A warm room would heat all cells evenly.",
                    "Self-heating in one cell. The neighbours lag behind, so the heat source is in cell 2."],
    "voltage_drop": ["A possible internal soft short, or a loose or damaged connection on cell 2. On this rig it can also be the potentiometer being turned.",
                     "An electrical fault on one cell: an internal short or a bad contact."],
    "swelling_venting": ["Runaway is progressing: gas built up inside the cell and has now been released.",
                         "Gas generation followed by venting in cell 2: the runaway chain is under way."],
    "full_runaway": ["Thermal runaway is underway in cell 2: decomposition reactions are producing heat faster than the cell can shed it.",
                     "Self-accelerating heating after venting. This is the late stage of runaway."],
}

ACTIONS = {
    "normal": ["Continue normal monitoring.", "No action needed."],
    "swelling": ["Stop charging or discharging the pack.", "Do not press, puncture or flatten the swollen cell.",
                 "Ventilate the area and watch for hiss or heating."],
    "venting": ["Keep people away from the rig and ventilate the area.", "Keep sparks and flames away; the gas is flammable and toxic.",
                "Make sure the pack stays disconnected and the fan is running."],
    "overheating": ["Make sure the charger or load stays disconnected.", "Check that the cooling fan is running.",
                    "Watch the rise rate; if it keeps climbing, clear the immediate area."],
    "voltage_drop": ["Stop using the pack.", "Watch the temperature closely for the next few minutes.",
                     "Check the wiring only after the pack is isolated."],
    "swelling_venting": ["Keep the pack isolated and clear the immediate area.", "Ventilate and keep ignition sources away.",
                         "Have a suitable extinguisher ready; do not handle the cell."],
    "full_runaway": ["Evacuate the immediate area and follow the lab's emergency procedure.", "Do not touch or move the pack while it is heating.",
                     "Keep ventilation running; keep ignition sources away."],
}

INSPECT = {
    "normal": ["None required. Keep logging.", "Routine checks only."],
    "swelling": ["When the cell is cool: check for bulging and leaks, and quarantine the cell. Check the flex sensor's resting value.",
                 "Quarantine cell 2 after it cools; do not return a swollen cell to service."],
    "venting": ["After the hiss stops and the cell is cool: check for residue and smell, and quarantine the cell. Review the hiss log.",
                "Treat the cell as permanently damaged. Inspect it only after it has cooled and the area is ventilated."],
    "overheating": ["After cooling: check the connectors and joints on cell 2 for heat marks, and compare cell voltages.",
                    "Inspect cell 2's wiring and contact resistance once it is at room temperature. Check the sensor attachment."],
    "voltage_drop": ["Measure each cell with a multimeter, check the crimps and solder joints, and check the sense wiring.",
                     "Compare cell voltages after a rest. Quarantine the cell if it stays low."],
    "swelling_venting": ["Do not reuse the cell. After it cools: inspect, bag it, and send it for hazardous-waste disposal.",
                         "Inspect only after full cool-down, and record the event with the logged data."],
    "full_runaway": ["After the event is fully over and cooled: do not reuse any cell in the pack; document the logs and inspect for propagation.",
                     "Post-event: quarantine all cells, review the data timeline, and check the neighbouring cells for heat damage."],
}

PACK_LINE = {1: ["The firmware has not cut the pack yet; it will act on its own thresholds.",
                 "The pack relay is still closed; the firmware decides when to cut it."],
             0: ["The firmware has already cut the pack (relay open). Do not reconnect it.",
                 "The pack has been disconnected by the firmware; keep it disconnected."]}


def _vals(reading: dict, result: dict) -> dict:
    f = result["features"]
    return dict(T1=reading["T1"], T2=reading["T2"], T3=reading["T3"], V1=reading["V1"], V2=reading["V2"],
                V3=reading["V3"], swell=reading["swell_pct"], hiss=int(reading["hiss_s"]),
                T_max=f["T_max"], max_rise=f["T_rise_max_c_per_min"], T2_rise=f["T2_rise_c_per_min"],
                neigh=f["neigh_diff_max"], vdrop=f["vdrop_10s"], vbelow=f["V_below_others"],
                swell_max=f["swell_max_long"], swell_slope=f["swell_slope"],
                hiss_max=int(f["hiss_max_long"]), hiss10=int(f["hiss_count_10s"]))


def template_report(reading: dict, result: dict, rng: random.Random | None = None) -> str:
    rng = rng or random.Random(0)
    fault, prio, conf = result["fault_type"], result["priority"], result["confidence"]
    v = _vals(reading, result)
    probs = sorted(result.get("probabilities", {}).items(), key=lambda kv: -kv[1])
    runner = probs[1] if len(probs) > 1 else (None, 0.0)
    uncertain = conf < UNCERTAIN_CONF

    what = rng.choice(WHAT[fault]).format(**v)
    cause = rng.choice(CAUSE[fault])
    # full_runaway before the heating stage: don't claim heating the sensors don't show
    if fault == "full_runaway" and not build_evidence(reading, result["features"])["heating"]:
        what = WHAT_RUNAWAY_NOT_HEATING.format(**v)
        cause = CAUSE_RUNAWAY_NOT_HEATING
    if uncertain and fault != "normal":
        what = "Signals are mixed and the diagnosis is uncertain. " + what
    actions = list(ACTIONS[fault])
    if uncertain:
        actions = ["Monitor closely; do not take further action on this reading alone."] + actions[:2]
    if fault != "normal":
        actions.append(rng.choice(PACK_LINE[int(reading.get("packOn", 1))]))
    actions_txt = " ".join(f"{i}. {a}" for i, a in enumerate(actions, 1))

    notes = [f"Classifier confidence {conf:.2f}"]
    if runner[0]:
        notes.append(f"runner-up {runner[0]} ({runner[1]:.2f})")
    if uncertain:
        notes.append(rng.choice(["uncertain: monitor and re-check in the next 10-30 s",
                                 "low confidence: treat as a possible early sign and keep watching"]))
    if fault != "normal" and reading.get("oldAlarm", 0) == 0 and v["T_max"] < 55:
        notes.append(rng.choice(["the plain 55 C alarm has not fired; this is an early warning",
                                 f"hottest cell is {v['T_max']:.1f} C, below the old 55 C limit"]))
    notes.append(rng.choice(["Monitoring only: safety actions are handled by the ESP32 firmware.",
                             "This report is advisory; the firmware controls the relay, fan and buzzer."]))

    status = "UNCERTAIN - " + prio.upper() if uncertain and fault != "normal" else prio.upper()
    return (f"STATUS: {status}\n"
            f"WHAT IS HAPPENING: {what}\n"
            f"LIKELY CAUSE: {cause}\n"
            f"IMMEDIATE ACTIONS: {actions_txt}\n"
            f"INSPECTION / NEXT STEPS: {rng.choice(INSPECT[fault])}\n"
            f"CONFIDENCE & NOTES: {'; '.join(notes[:-1])}. {notes[-1]}")
