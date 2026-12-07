# Overheating and heat propagation

> **Disclaimer:** general guidance for a college demo rig using simulated cells. Not a certified safety procedure. Real lithium-ion incidents must follow the manufacturer's and local fire-service procedures.

One cell heating faster than its neighbours is a local fault (internal short, high-resistance joint or a damaged cell). Heat then spreads to neighbouring cells by conduction, with a lag. In this rig, the neighbours typically rise by only 20-30 % of the hot cell's rise.

Warning thresholds used in this rig: a rise of 2 °C/min or more (suspicious) or 5 °C/min or more (serious); 45 °C or more (warm); 55 °C or more (hot); above 60 °C the firmware always cuts the pack.

Actions: confirm the pack is disconnected, confirm the fan is running, and keep monitoring the rise rate. A falling rise rate after the cut means the cell is cooling down.
