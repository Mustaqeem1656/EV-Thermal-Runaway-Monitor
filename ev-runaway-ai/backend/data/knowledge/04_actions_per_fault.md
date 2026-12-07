# Immediate actions by fault type

> **Disclaimer:** general guidance for a college demo rig using simulated cells. Not a certified safety procedure. Real lithium-ion incidents must follow the manufacturer's and local fire-service procedures.

General rule: in this system the ESP32 firmware performs all safety actions (relay cut, fan, buzzer). The monitoring software never reconnects the pack. People should keep their distance and never touch a suspect cell with bare hands.

- **swelling:** Stop charging or discharging (confirm the relay has cut if the score is high). Do not press, puncture or try to flatten the cell. Keep the area ventilated and watch for hiss or heat.
- **venting:** Assume flammable and toxic gas is present. Keep people away and ventilate. Keep ignition sources away. Confirm that the pack is disconnected and the fan is running.
- **overheating:** Confirm the load or charger is disconnected. Check that the cooling fan is running. Watch the rise rate; if it keeps climbing, evacuate the immediate area.
- **voltage_drop:** Treat it as a possible internal short or a bad connection. Stop using the pack, check the wiring and connectors after the pack is isolated, and watch the temperature for the next minutes.
- **swelling_venting:** Two runaway stages have been seen. Isolate the pack, evacuate the immediate area, ventilate, and prepare a suitable extinguisher. Do not handle the cell.
- **full_runaway:** Highest severity. Confirm the pack is cut, evacuate, and call for help according to lab rules. Do not attempt to move the pack while it is heating.
