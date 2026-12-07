# Why a fixed-limit alarm is too late

> **Disclaimer:** general guidance for a college demo rig using simulated cells. Not a certified safety procedure. Real lithium-ion incidents must follow the manufacturer's and local fire-service procedures.

A plain alarm such as "alarm at 55 °C" only reacts to the absolute temperature. In a runaway sequence the cell often swells and vents **before** its surface gets hot, and once rapid heating starts, the temperature can climb from 55 °C to dangerous levels within tens of seconds.

A fixed limit also cannot tell a warm room from a faulty cell, so it must be set high to avoid false alarms, which makes it even later.

Trend and multi-signal detection (rise rate, neighbour difference, swelling, hiss, voltage drop) can flag the fault minutes earlier. In this project's synthetic tests, the 55 °C alarm almost never fired during the early stages, while the classifier identified the fault within seconds.
