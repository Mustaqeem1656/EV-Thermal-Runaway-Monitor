# LLM before/after fine-tuning (5 eval samples)

Format score = how many of the 6 required headings are present. Grounding = share of decimal numbers in the report that appear in the input snapshot.


## Summary

| model | headings (of 6) | STATUS = correct priority | sensor numbers cited (avg) | numbers grounded | avg latency (unmerged adapter) |
|---|---|---|---|---|---|
| base | 5.0 | 0/5 | 2.0 | 96% | 36.93 s |
| tuned | 6.0 | 5/5 | 9.0 | 100% | 77.23 s |


## Sample 1: classifier says `overheating` / `high` (conf 0.265)

<details><summary>Input snapshot</summary>

```
READINGS: T1=28.5C T2=28.9C T3=28.8C | V1=3.675V V2=3.684V V3=3.718V | swell=21.0% | hiss=0s | firmware=SUSPICIOUS (score 2) | pack=CUT by firmware | old55alarm=0
FEATURES: hottest=28.9C, T2_rise=-0.7C/min, max_rise=0.0C/min, neighbour_diff=0.3C, vdrop_10s=0.017V, v_below_others=0.026V, swell_max_2min=22.5%, swell_slope=-0.04%/s, hiss_max_2min=12s, hiss_secs_last10=0, time_above_45C=0s
CLASSIFIER: fault=overheating priority=high confidence=0.27 (runner-up: swelling_venting 0.34)
EVIDENCE: swelling YES (now 21.0%, max 22.5%); venting YES (max hiss 12s); heating NO (T2 stable, neighbour_diff 0.3C); voltage_drop NO
KNOWLEDGE:
- [Overheating and heat propagation]
One cell heating faster than its neighbours is a local fault (internal short, high-resistance joint or a damaged cell). Heat then spreads to neighbouring cells by conduction, with a lag. In this rig, the neighbours typically rise by only 20-30 % of the hot cell's rise.
Warning thresholds used in this rig: a rise of 2 °C/min or more (suspicious) or 5 °C/min or more (serious); 45 °C or more (warm); 55 °C or more (hot); above 60 °C the firmware always cuts the pac
- [Overheating and heat propagation]
Actions: confirm the pack is disconnected, confirm the fan is running, and keep monitoring the rise rate. A falling rise rate after the cut means the cell is cooling down.
EVIDENCE CHECK: MISMATCH. The classifier says overheating but the sensors do NOT show: heating.
SENSOR EVIDENCE: swelling YES (max 22.5%, now 21.0%); venting YES (max hiss 12 s); heating NO (T2 stable, neighbour diff 0.3 C); voltage drop NO (0.026 V)
INSTRUCTION: Describe ONLY what the sensors show. Do not say the cell vented, swelled or is heating unless the evidence says YES. Start STATUS with 'UNCERTAIN' and say the diagnosis is uncertain.
```
</details>


### Base Qwen2.5-1.5B-Instruct: headings 5/6, STATUS correct: no, sensor numbers cited: 0, grounding 100%, 27.2s

```
STATUS:
UNCERTAIN:
LIKELY CAUSE:
The sensors indicate no signs of overheating based on the current readings.

IMMEDIATE ACTIONS:
1. Confirm that the pack is disconnected from the system.
2. Ensure the fan is operating properly.
3. Continue monitoring the temperature and other sensor data for any changes.

INSPECTION / NEXT STEPS:
1. Check if there has been any recent change in the environment affecting the sensors.
2. Verify that the firmware is functioning correctly without any issues reported.
3. Monitor the system for any additional symptoms such as increased noise or unusual behavior.

CONFIDENCE & NOTES:
Based on the current sensor readings, it appears that the pack is not experiencing overheating. However, further investigation is needed to rule out other potential causes such as swelling or venting. The uncertainty remains due to the lack of clear indication of overheating despite the presence of swelling and venting.
```


### Fine-tuned (LoRA): headings 6/6, STATUS correct: yes, sensor numbers cited: 9, grounding 100%, 96.0s

```
STATUS: UNCERTAIN - HIGH
WHAT IS HAPPENING: Two runaway stages have been seen (swelling, then venting), but the hot stage has not started. Cell 2 is swollen: the flex sensor reads 21.0 % (peak 22.5 % in the last 2 min). Venting hiss of 12 s was heard in the last 2 min; it is quiet now. There is no abnormal heating: temperature is stable at 28.9 C on the hottest cell. Temperatures are 28.5/28.9/28.8 C.
LIKELY CAUSE: Diagnosis uncertain. The classifier suggested overheating, but the sensors do not show heating, so this is not confirmed. The readings fit swelling followed by venting, before the hot stage.
IMMEDIATE ACTIONS: 1. Monitor closely and re-check in the next 10-30 s. 2. Keep people at a safe distance from the rig until the readings settle. 3. Ventilate the area and keep ignition sources away. 4. The firmware has already cut the pack (relay open). Do not reconnect it.
INSPECTION / NEXT STEPS: If the signs above persist, inspect cell 2 once it is cool and at rest. Check for bulging and leaks. Dispose of the cell according to your facility's guidelines.
CONFIDENCE & NOTES: Classifier confidence lowered to 0.27 because it disagrees with the sensor evidence; runner-up swelling_venting (0.34); hottest cell is 28.9 C, below the old 55 C limit. This report is advisory; the firmware controls
```


## Sample 2: classifier says `voltage_drop` / `medium` (conf 1.0)

<details><summary>Input snapshot</summary>

```
READINGS: T1=32.9C T2=32.9C T3=33.4C | V1=3.699V V2=3.591V V3=3.710V | swell=0.0% | hiss=0s | firmware=NORMAL (score 0) | pack=connected | old55alarm=0
FEATURES: hottest=33.4C, T2_rise=-0.7C/min, max_rise=1.6C/min, neighbour_diff=0.5C, vdrop_10s=0.016V, v_below_others=0.113V, swell_max_2min=1.7%, swell_slope=0.02%/s, hiss_max_2min=0s, hiss_secs_last10=0, time_above_45C=0s
CLASSIFIER: fault=voltage_drop priority=medium confidence=1.00 (runner-up: full_runaway 0.00)
EVIDENCE: swelling NO (now 0.0%, max 1.7%); venting NO; heating NO (T2 stable, neighbour_diff 0.5C); voltage_drop YES (0.113V)
KNOWLEDGE:
- [Voltage drop diagnosis]
A sudden fall in one cell's voltage while the others stay steady can indicate:
- an internal soft short (separator damage), which may be followed by self-heating;
- a loose or corroded connection, or a damaged sense wire;
- in this demo rig, a potentiometer being turned.
A voltage drop with no heat, swelling or hiss is a medium-priority warning. If heating follows, escalate. Check the connections only after the pack is isolated.
- [Overheating and heat propagation]
Actions: confirm the pack is disconnected, confirm the fan is running, and keep monitoring the rise rate. A falling rise rate after the cut means the cell is cooling down.
- [Immediate actions by fault type]
- **swelling:** Stop charging or discharging (confirm the relay has cut if the score is high). Do not press, puncture or try to flatten the cell. Keep the area ventilated and watch for hiss or heat.
- **venting:** Assume flammable and toxic gas is present. Keep people away and ventilate. Keep ignition sources away. Confirm that the pack is disconnected and the fan is running.
- **overheating:** Confirm the load or charger is disconnected. Check that the cooling 
```
</details>


### Base Qwen2.5-1.5B-Instruct: headings 6/6, STATUS correct: no, sensor numbers cited: 5, grounding 80%, 49.5s

```
STATUS:
WHAT IS HAPPENING:
The cells have experienced a voltage drop, specifically Cell 2 showing a significant decrease from 3.591V to 3.590V over a period of 1 second. This indicates a potential internal issue within Cell 2.

LIKELY CAUSE:
An internal soft short or loose connection could be causing the voltage drop. The slight increase in temperature (from 32.9°C to 33.4°C) suggests some level of self-heating due to the current flow through the short circuit.

IMMEDIATE ACTIONS:
1. Isolate the pack immediately to prevent further damage.
2. Disconnect any external loads or chargers connected to the pack.
3. Monitor the temperature and voltage closely using the provided sensors.
4. Ensure there is adequate ventilation around the pack to avoid overheating issues.

INSPECTION / NEXT STEPS:
1. Inspect the connections between each cell and the overall assembly for signs of corrosion, wear, or damage.
2. Verify that the potentiometer on the panel is not being adjusted.
3. Perform a visual inspection of the cells for visible damage such as bulging or cracks.
4. Consider taking photos or videos of the entire system for documentation purposes.

CONFIDENCE & NOTES:
The voltage drop is a medium-priority warning indicating a potential internal problem. Given the low confidence score of 1.00, it is likely caused by a loose or damaged connection rather than a severe overheating event. However, immediate isolation and monitoring are crucial to ensure the safety of the remaining cells and the integrity of the pack.
```


### Fine-tuned (LoRA): headings 6/6, STATUS correct: yes, sensor numbers cited: 12, grounding 100%, 76.1s

```
STATUS: MEDIUM
WHAT IS HAPPENING: No swelling (flex sensor 0.0 %). There is no venting hiss. Temperature stable (hottest cell 33.4 C). One cell's voltage is 0.113 V low (V1/V2/V3 = 3.699/3.591/3.710 V). Temperatures are 32.9/32.9/33.4 C.
LIKELY CAUSE: An electrical fault on one cell: an internal short or a bad contact.
IMMEDIATE ACTIONS: 1. Stop using the pack. 2. Watch the temperature closely for the next few minutes. 3. Check the wiring only after the pack is isolated. 4. The firmware has not cut the pack yet; it will act on its own thresholds.
INSPECTION / NEXT STEPS: Measure each cell with a multimeter, check the crimps and solder joints, and verify the sense wiring.
CONFIDENCE & NOTES: Classifier confidence 1.00; runner-up full_runaway (0.00); hottest cell is 33.4 C, below the old 55 C limit. This report is advisory; the firmware controls the relay, fan and buzzer.
```


## Sample 3: classifier says `normal` / `low` (conf 0.989)

<details><summary>Input snapshot</summary>

```
READINGS: T1=23.9C T2=24.1C T3=24.1C | V1=3.684V V2=3.706V V3=3.696V | swell=1.0% | hiss=0s | firmware=NORMAL (score 0) | pack=connected | old55alarm=0
FEATURES: hottest=24.1C, T2_rise=0.4C/min, max_rise=0.4C/min, neighbour_diff=0.1C, vdrop_10s=0.007V, v_below_others=0.017V, swell_max_2min=0.3%, swell_slope=0.03%/s, hiss_max_2min=0s, hiss_secs_last10=0, time_above_45C=0s
CLASSIFIER: fault=normal priority=low confidence=0.99 (runner-up: venting 0.01)
EVIDENCE: swelling NO (now 1.0%, max 1.0%); venting NO; heating NO (T2 stable, neighbour_diff 0.1C); voltage_drop NO
KNOWLEDGE:
- [BMS basics]
A Battery Management System (BMS) protects a pack by monitoring cell voltages, currents and temperatures, and by disconnecting the pack when limits are exceeded (over-voltage, under-voltage, over-current, over-temperature). It also balances cells and estimates state of charge.
Typical BMS protection uses fixed limits. This project adds **trend-based** early warning: rise rates, neighbour differences, swelling and venting sound. These signals can reveal a fault before a fixed limit i
- [Overheating and heat propagation]
One cell heating faster than its neighbours is a local fault (internal short, high-resistance joint or a damaged cell). Heat then spreads to neighbouring cells by conduction, with a lag. In this rig, the neighbours typically rise by only 20-30 % of the hot cell's rise.
Warning thresholds used in this rig: a rise of 2 °C/min or more (suspicious) or 5 °C/min or more (serious); 45 °C or more (warm); 55 °C or more (hot); above 60 °C the firmware always cuts the pac
- [Why a fixed-limit alarm is too late]
A plain alarm such as "alarm at 55 °C" only reacts to the absolute temperature. In a runaway sequence the cell often swells and vents **before** its surface gets hot, and once rapid heating starts, the temperature can climb from 55 °C to dangerous levels within tens of seconds.
A fixed limit also cannot tell a warm room from a faulty cell, so it must be set high to avoid false alarms, which makes it even later.
```
</details>


### Base Qwen2.5-1.5B-Instruct: headings 2/6, STATUS correct: no, sensor numbers cited: 4, grounding 100%, 51.7s

```
STATUS:
WHAT IS HAPPENING:
The cells are showing signs of overheating and swelling. The highest reading is 24.1°C for cell 2, followed closely by 24.1°C for cell 3. Cell 1 has a slightly lower reading but still close to 23.9°C.

The current readings indicate that cell 2 is rising rapidly compared to its neighbors, with a rate of 0.4°C per minute. This suggests a localized issue where one cell is heating up significantly faster than its neighboring cells due to internal problems like a short circuit or poor contact.

Likely Cause:
The most probable cause is a localized overheating event on cell 2, possibly caused by a short circuit or a damaged cell. This could lead to increased resistance and higher power dissipation, causing the cell to heat up quickly while the other cells remain relatively cool.

Immediate Actions:
1. Monitor the system closely for any changes in readings.
2. Check the connections between cells and the battery pack for damage or loose contacts.
3. Ensure proper ventilation around the battery pack to prevent further swelling.
4. Consider using a thermal imaging camera to visually inspect the area around the cells for signs of damage or abnormal heat distribution.

Inspection/Next Steps:
Perform a thorough inspection of the battery pack and surrounding components. Look for any visible signs of damage or issues with the connections. If possible, take photos or videos to document the condition of the cells and the overall appearance of the battery pack.

Confidence & Notes:
Given the rapid rise in temperature and the specific pattern observed, there is a strong likelihood that cell 2 is experiencing a localized overheating issue. However, without additional evidence, we cannot rule out
```


### Fine-tuned (LoRA): headings 6/6, STATUS correct: yes, sensor numbers cited: 7, grounding 100%, 42.2s

```
STATUS: LOW
WHAT IS HAPPENING: No swelling (flex sensor 1.0 %). There is no venting hiss. Temperature stable (hottest cell 24.1 C). Temperatures are 23.9/24.1/24.1 C.
LIKELY CAUSE: Nothing abnormal. The readings are within normal noise and drift.
IMMEDIATE ACTIONS: 1. Continue normal monitoring. 2. No action needed.
INSPECTION / NEXT STEPS: None required. Keep logging.
CONFIDENCE & NOTES: Classifier confidence 0.99; runner-up venting (0.01). Monitoring only: safety actions are handled by the ESP32 firmware.
```


## Sample 4: classifier says `swelling` / `medium` (conf 0.552)

<details><summary>Input snapshot</summary>

```
READINGS: T1=29.1C T2=28.9C T3=28.9C | V1=3.689V V2=3.690V V3=3.694V | swell=6.9% | hiss=0s | firmware=NORMAL (score 0) | pack=connected | old55alarm=0
FEATURES: hottest=29.1C, T2_rise=-0.4C/min, max_rise=-0.4C/min, neighbour_diff=0.2C, vdrop_10s=0.000V, v_below_others=0.003V, swell_max_2min=23.7%, swell_slope=0.13%/s, hiss_max_2min=0s, hiss_secs_last10=0, time_above_45C=0s
CLASSIFIER: fault=swelling priority=medium confidence=0.55 (runner-up: swelling_venting 0.43)
EVIDENCE: swelling YES (now 6.9%, max 23.7%); venting NO; heating NO (T2 stable, neighbour_diff 0.2C); voltage_drop NO
KNOWLEDGE:
- [Safe handling of a swollen or vented cell]
- Do not puncture, press, bend or try to "flatten" a swollen cell.
- Do not charge or discharge it again.
- Wait until it has cooled. Wear safety glasses and nitrile gloves. Work in a ventilated area.
- Place it in a non-flammable container (metal box with sand or a vermiculite bed), away from flammables.
- Tape the terminals to prevent shorts.
- Dispose of it through an approved battery recycling or hazardous-waste route. Never put it in household was
- [Immediate actions by fault type]
- **swelling:** Stop charging or discharging (confirm the relay has cut if the score is high). Do not press, puncture or try to flatten the cell. Keep the area ventilated and watch for hiss or heat.
- **venting:** Assume flammable and toxic gas is present. Keep people away and ventilate. Keep ignition sources away. Confirm that the pack is disconnected and the fan is running.
- **overheating:** Confirm the load or charger is disconnected. Check that the cooling 
- [Overheating and heat propagation]
Actions: confirm the pack is disconnected, confirm the fan is running, and keep monitoring the rise rate. A falling rise rate after the cut means the cell is cooling down.
```
</details>


### Base Qwen2.5-1.5B-Instruct: headings 6/6, STATUS correct: no, sensor numbers cited: 0, grounding 100%, 30.5s

```
STATUS:
WHAT IS HAPPENING:
The cells have started to swell due to overheating.

LIKELY CAUSE:
Cell overheating leading to swelling.

IMMEDIATE ACTIONS:
1. Disconnect the pack immediately.
2. Ensure the fan is running continuously to cool the cells further.
3. Monitor the temperature closely and check for any signs of hissing or increased pressure.

INSPECTION / NEXT STEPS:
1. Inspect the cells for signs of damage such as bulging or cracking.
2. If possible, attempt to remove one cell at a time to inspect its condition.
3. Consider contacting professional assistance if the cells appear damaged or if there's no improvement in temperature within 30 minutes.

CONFIDENCE & NOTES:
The cells are showing signs of swelling, which indicates they may be overheating. Immediate action should be taken to disconnect the pack and ensure proper ventilation to prevent potential hazards. Regular monitoring will help determine if the cells are cooling down effectively.
```


### Fine-tuned (LoRA): headings 6/6, STATUS correct: yes, sensor numbers cited: 8, grounding 100%, 82.2s

```
STATUS: MEDIUM
WHAT IS HAPPENING: This is the early swelling stage only: no venting and no abnormal heating yet. Cell 2 swelled to a peak of 23.7 % but the flex sensor is now going flat, so the swelling is easing. No venting hiss detected. Temperature stable (hottest cell 29.1 C). Voltages are balanced. Temperatures are 29.1/28.9/28.9 C.
LIKELY CAUSE: Internal gas build-up in cell 2. Possible overcharge, internal defect or heat damage.
IMMEDIATE ACTIONS: 1. Stop charging or discharging the pack. 2. Do not press, puncture or flatten the swollen cell. 3. Ventilate the area and watch for hiss or heating. 4. The firmware has not cut the pack yet; it will act on its own thresholds.
INSPECTION / NEXT STEPS: Even though the flex reading is going down, quarantine cell 2 after it cools. Do not reuse a swollen cell.
CONFIDENCE & NOTES: Classifier confidence 0.55; runner-up swelling_venting (0.43); low confidence: treat as a possible early sign and keep watching; hottest cell is 29.1 C, below the old 55 C limit. Monitoring only: safety actions are handled by the ESP32 firmware.
```


## Sample 5: classifier says `swelling_venting` / `high` (conf 0.193)

<details><summary>Input snapshot</summary>

```
READINGS: T1=30.9C T2=31.6C T3=31.5C | V1=3.707V V2=3.724V V3=3.717V | swell=9.4% | hiss=0s | firmware=NORMAL (score 1) | pack=connected | old55alarm=0
FEATURES: hottest=31.6C, T2_rise=1.1C/min, max_rise=1.1C/min, neighbour_diff=0.4C, vdrop_10s=0.008V, v_below_others=0.014V, swell_max_2min=8.4%, swell_slope=0.84%/s, hiss_max_2min=0s, hiss_secs_last10=0, time_above_45C=0s
CLASSIFIER: fault=swelling_venting priority=high confidence=0.19 (runner-up: full_runaway 0.30)
EVIDENCE: swelling YES (now 9.4%, max 9.4%); venting NO; heating NO (T2 stable, neighbour_diff 0.4C); voltage_drop NO
KNOWLEDGE:
- [Safe handling of a swollen or vented cell]
- Do not puncture, press, bend or try to "flatten" a swollen cell.
- Do not charge or discharge it again.
- Wait until it has cooled. Wear safety glasses and nitrile gloves. Work in a ventilated area.
- Place it in a non-flammable container (metal box with sand or a vermiculite bed), away from flammables.
- Tape the terminals to prevent shorts.
- Dispose of it through an approved battery recycling or hazardous-waste route. Never put it in household was
- [Immediate actions by fault type]
- **swelling:** Stop charging or discharging (confirm the relay has cut if the score is high). Do not press, puncture or try to flatten the cell. Keep the area ventilated and watch for hiss or heat.
- **venting:** Assume flammable and toxic gas is present. Keep people away and ventilate. Keep ignition sources away. Confirm that the pack is disconnected and the fan is running.
- **overheating:** Confirm the load or charger is disconnected. Check that the cooling 
- [Venting gas hazards]
Gas vented from a lithium-ion cell contains electrolyte vapour (flammable organic carbonates), hydrogen, carbon monoxide, carbon dioxide and possibly hydrogen fluoride. It is flammable and toxic.
- Ventilate and keep people away from the plume.
- Keep sparks and flames away.
- A hiss followed by a sweet or solvent smell is a strong sign of venting.
- After venting, the cell is permanently damaged even if it cools down.
EVIDENCE CHECK: MISMATCH. The classifier says swelling_venting but the sensors do NOT show: venting.
SENSOR EVIDENCE: swelling YES (max 9.4%, now 9.4%); venting NO (max hiss 0 s); heating NO (T2 stable, neighbour diff 0.4 C); voltage drop NO (0.014 V)
INSTRUCTION: Describe ONLY what the sensors show. Do not say the cell vented, swelled or is heating unless the evidence says YES. Start STATUS with 'UNCERTAIN' and say the diagnosis is uncertain.
```
</details>


### Base Qwen2.5-1.5B-Instruct: headings 6/6, STATUS correct: no, sensor numbers cited: 1, grounding 100%, 25.8s

```
STATUS:
UNCERTAIN:
WHAT IS HAPPENING:
The sensors indicate no signs of swelling, venting, or overheating. However, there is a slight increase in temperature between cells T1 and T2 at 1.1°C per minute.

LIKELY CAUSE:
The slight temperature difference could be due to normal thermal variations within the pack or other factors such as contact resistance changes.

IMMEDIATE ACTIONS:
Continue monitoring the pack's temperature and voltage closely. If any significant changes occur, disconnect the pack immediately.

INSPECTION / NEXT STEPS:
Perform a visual inspection of the pack for any visible signs of swelling or damage. Ensure proper ventilation and follow safe handling guidelines for the affected cells.

CONFIDENCE & NOTES:
Confidence level is low due to the lack of clear sensor evidence of swelling or venting. Further monitoring and inspection are necessary before making a definitive conclusion about the cause.
```


### Fine-tuned (LoRA): headings 6/6, STATUS correct: yes, sensor numbers cited: 9, grounding 100%, 89.7s

```
STATUS: UNCERTAIN - HIGH
WHAT IS HAPPENING: This is the early swelling stage only: no venting and no abnormal heating yet. Cell 2 is swollen: the flex sensor reads 9.4 % (peak 9.4 % in the last 2 min). No venting hiss detected. Temperature stable (hottest cell 31.6 C). Voltages are balanced. Temperatures are 30.9/31.6/31.5 C.
LIKELY CAUSE: Diagnosis uncertain. The classifier suggested swelling venting, but the sensors do not show venting, so this is not confirmed. The readings fit the early swelling stage.
IMMEDIATE ACTIONS: 1. Monitor closely and re-check in the next 10-30 s. 2. Keep people at a safe distance from the rig until the readings settle. 3. Do not press, puncture or flatten the swollen cell. 4. The firmware has not cut the pack yet; it will act on its own thresholds.
INSPECTION / NEXT STEPS: If the signs above persist, inspect cell 2 once it is cool and at rest. Quarantine the cell after it cools.
CONFIDENCE & NOTES: Classifier confidence lowered to 0.19 because it disagrees with the sensor evidence; runner-up full_runaway (0.30); hottest cell is 31.6 C, below the old 55 C limit. Monitoring only: safety actions are handled by the ESP32 firmware.
```
