# Cybertruck Thermal Battery Digital Twin (mockup)

React Three Fiber mockup built from your two GLB files. It uses simulated data and isn't connected to the backend yet.

## Run it
```
npm install
npm run dev
```
Then open the address it prints (usually http://localhost:5173).

- Click the truck to start the reveal. Use **← Back to vehicle** to reverse it.
- Use the **Normal / Warming / Hot module / Critical fault** buttons to change the fake thermal data.
- In the battery view, hover over a part to see its name.
- For screenshots, `?t=0.5&scenario=hot` freezes the timeline at any point.

## Files
- `public/models/cybertruck.glb`: your Sketchfab Cybertruck, compressed (62 MB → 5.6 MB).
- `public/models/ev_battery_shell.glb`: your battery GLB, used as the enclosure and tray.
- `src/scene/Truck.tsx`: vehicle materials and the X-ray transition.
- `src/scene/Battery.tsx`: pack placement, separation, enclosure fade, the added internal components, thermal colours, labels and fault indicator.
- `src/scene/Studio.tsx`: studio, floor and lights.
- `src/scene/CameraRig.tsx`: the three cameras and eased transitions.
- `src/anim.ts`: the 9-step reveal timeline.
- `src/sim.ts`: fake data and the thermal colour scale.
- `src/ui/Dashboard.tsx`: the left, right and bottom panels.
- `SPEC_CHECKLIST.md`: your spec, line by line.
- `screenshots/`: every reveal step and thermal state.

See `CREDITS.md` for model attribution.
