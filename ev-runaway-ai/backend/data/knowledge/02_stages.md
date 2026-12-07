# Stages of thermal runaway

> **Disclaimer:** general guidance for a college demo rig using simulated cells. Not a certified safety procedure. Real lithium-ion incidents must follow the manufacturer's and local fire-service procedures.

1. **Abnormal condition / self-heating** - the cell warms slightly faster than its neighbours; voltage may sag. Signals: small temperature rise rate, neighbour difference growing, voltage drop.
2. **Swelling (gas generation)** - electrolyte decomposition produces gas inside the sealed cell; pouch cells bulge. Signal: flex/strain sensor bend (swell %).
3. **Venting** - the safety vent opens or the pouch ruptures and gas escapes with a hissing sound. Signal: microphone detects sustained hiss for several seconds. Vented gas is flammable and toxic.
4. **Rapid heating** - the temperature rise rate climbs to many °C per minute; the separator melts and internal shorts spread.
5. **Fire / propagation** - ignition of vented gas and electrolyte; heat spreads to neighbouring cells.

A monitor should act at stages 1-3. By stage 4 the time to respond is very short. In this rig the sequence swell -> vent -> heat is called **full_runaway**.
