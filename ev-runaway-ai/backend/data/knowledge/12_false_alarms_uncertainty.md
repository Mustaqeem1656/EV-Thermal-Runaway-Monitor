# False alarms and uncertainty

> **Disclaimer:** general guidance for a college demo rig using simulated cells. Not a certified safety procedure. Real lithium-ion incidents must follow the manufacturer's and local fire-service procedures.

Not every signal means a fault:
- A single 1-second hiss is usually background noise (a cough, a door, a dropped object).
- Slow, uniform warming of all cells usually means a warm room or sunlight, not a cell fault.
- Short spikes on one sensor reading can be electrical noise.
- A flex sensor can drift by a few percent from its resting value.

When the classifier's confidence is low or the signals disagree, the right response is to **monitor closely**, check the sensors, and not to panic. Escalate if the signal persists or a second signal appears (for example, swelling followed by hiss).
