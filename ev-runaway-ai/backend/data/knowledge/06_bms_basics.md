# BMS basics

> **Disclaimer:** general guidance for a college demo rig using simulated cells. Not a certified safety procedure. Real lithium-ion incidents must follow the manufacturer's and local fire-service procedures.

A Battery Management System (BMS) protects a pack by monitoring cell voltages, currents and temperatures, and by disconnecting the pack when limits are exceeded (over-voltage, under-voltage, over-current, over-temperature). It also balances cells and estimates state of charge.

Typical BMS protection uses fixed limits. This project adds **trend-based** early warning: rise rates, neighbour differences, swelling and venting sound. These signals can reveal a fault before a fixed limit is reached.

In this rig, the ESP32 plays the role of the BMS protection layer. The Python backend is a monitoring and diagnosis layer on top of it. It explains what is happening and keeps a record, but it does not control the hardware.
