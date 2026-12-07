# What each sensor signal means

> **Disclaimer:** general guidance for a college demo rig using simulated cells. Not a certified safety procedure. Real lithium-ion incidents must follow the manufacturer's and local fire-service procedures.

- **T1-T3 (DS18B20 temperature, °C):** cell surface temperature. Room level is about 22-34 °C. A single cell much hotter than its neighbours points to a local fault in that cell rather than a warm room.
- **Temperature rise rate (°C/min over 10 s):** the most useful early heat signal. 2 °C/min or more is suspicious; 5 °C/min or more is serious.
- **Neighbour difference:** the hottest cell minus the average of the others. 3 °C or more is suspicious and 6 °C or more is serious.
- **V1-V3 (cell voltage, nominal 3.7 V):** a sudden drop of 0.05 V or more in 10 s on one cell suggests an internal short or a connection problem.
- **swell_pct:** bend of a flex sensor on cell 2 compared with its resting value. 25 % or more is suspicious (firmware +1); 50 % or more indicates serious swelling (firmware +2).
- **hiss_s:** consecutive seconds of loud hiss on the MAX9814 microphone. One isolated second is often a cough or a door. 3 s or more of hiss suggests venting.
- **status / total:** the firmware's rule score (0-1 NORMAL, 2-3 SUSPICIOUS, 4 or more CRITICAL).
- **oldAlarm:** a plain 55 °C fixed-limit alarm, kept for comparison.
- **packOn:** 1 means the relay connects the pack; 0 means the firmware has cut it.
