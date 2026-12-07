# SPEC checklist: Cybertruck Thermal Battery Digital Twin (mockup)

DONE = visible in the named screenshot. PARTIAL = present, with a stated gap. NOT DONE = missing, with the reason.
Screenshots are in `screenshots/`. They were taken in a software renderer, so lighting looks flatter than it will on your RTX 5050.

## 1. Overall appearance
| Item | Status | Evidence / note |
|---|---|---|
| Photorealistic Tesla Cybertruck | PARTIAL | Your Sketchfab model (TAIGA-ZOE) with new materials, shown in 01. Its realism is limited by the source model's textures and its slightly oversized wheels. |
| Dark graphite / black industrial studio | DONE | 01 |
| Reflective black floor with subtle illuminated grid | DONE | 01, 03 |
| Premium futuristic engineering aesthetic | DONE | 01, 09 |
| Blue ambient lighting with amber battery accents | DONE | 01 (blue rim, amber under the pack), 03 |
| Minimal clutter | DONE | 01 |

## 2. Vehicle appearance
| Item | Status | Evidence / note |
|---|---|---|
| Brushed stainless-steel silver exterior | DONE | 01 |
| Dark smoked glass | DONE | 01 |
| Matte black tyres | DONE | 01 |
| Satin graphite alloy wheels | PARTIAL | The wheels come from the model's texture. Tyres and wheels share one material, so they can't be tuned separately. |
| Cool-white emissive headlights | DONE | 01 (light bar) |
| Dark metallic underbody | DONE | 04 |
| Realistic reflections, not over-glossy | DONE | 01 |

## 3. X-ray transition
| Item | Status | Evidence / note |
|---|---|---|
| Body gradually becomes translucent glass | DONE | 03: glass silhouette, with a fresnel glass shell on every panel plus glowing edge lines tracing the Cybertruck outline |
| Transparent doors, windows, panels | DONE | 03 |
| Visible chassis, suspension, underbody | DONE | 03, 04 (axles and tyres stay more opaque) |
| Battery pack highlighted in amber | DONE | 03 |
| Rest of vehicle slightly dimmed | DONE | 03 |
| Smooth camera move toward underbody | DONE | 03 → 04, eased |

## 4. Battery pack appearance
| Item | Status | Evidence / note |
|---|---|---|
| Dark graphite metallic enclosure | DONE | 03, 05 (your GLB, re-tinted) |
| Silver aluminium cooling plates | DONE | 09 (under each row of modules) |
| Individually distinguishable modules and cells | DONE | 09: 8 modules, 45 cells each |
| Orange HV cables and connectors | DONE | 09 |
| Blue coolant channels and pipes | DONE | 09 (perimeter loop plus plate channels) |
| Mounting brackets and structural frame | DONE | 09 (cross-members and brackets) plus the mounting feet on your GLB |
| Detailed BMS board and connections | PARTIAL | 09: PCB with chips, headers and sense wiring to every sensor. It's simpler than a real BMS. |

## 5. Battery components (all are separate objects)
| # | Component | Status |
|---|---|---|
| 1 | Enclosure and structural tray | DONE: your GLB |
| 2 | Individual cells | DONE (added) |
| 3 | Modules | DONE (added) |
| 4 | Busbars and connectors | DONE (added) |
| 5 | BMS | DONE (added) |
| 6 | Cooling plates | DONE (added) |
| 7 | Coolant inlet/outlet pipes | DONE (added) |
| 8 | Orange HV cables | DONE (added) |
| 9 | Temperature sensors | DONE (added, one per module) |
| 10 | Mounting brackets and insulation | DONE (added) |

Your battery GLB was a single solid mesh. As agreed, it's used as the enclosure, and items 2–10 were added as separate parts. Hover over any part in the battery view to see its name.

## 6. Reveal animation
| Step | Status | Screenshot |
|---|---|---|
| 1 Complete Cybertruck displayed | DONE | 01 |
| 2 User clicks vehicle | DONE | click handler, with a hint shown in 01 |
| 3 Exterior turns to glass | DONE | 03 |
| 4 Camera beneath passenger cabin | DONE | 04 |
| 5 Pack separates slightly | DONE | 05 (drops 0.24 m) |
| 6 Enclosure fades | DONE | 06 |
| 7 Cells, modules, cooling visible | DONE | 07 |
| 8 Camera zooms into battery | DONE | 08 |
| 9 Thermal dashboard appears | DONE | 09 |
| Back reverses the sequence | DONE | "← Back to vehicle" button |

## 7. Thermal visualisation
| Item | Status | Evidence |
|---|---|---|
| 6-step colour scale (deep blue → cyan → green → yellow → orange → red) | DONE | 09 blue, 10 warming, 11 hot, 12 critical; legend in the bottom panel |
| Per-cell-group temperature | DONE | per module, 09–12 |
| Highlighted abnormal modules | DONE | 11, 12 (pulsing outline and glow) |
| Floating temperature labels | DONE | 09–12 |
| Animated coolant flow | DONE | moving texture on the pipes. Live only, so it doesn't show in a still. |
| Fault-location indicator | DONE | 12 (pulsing ring plus a "CRITICAL FAULT · M6" tag) |

## 8. Lighting and rendering
| Item | Status | Note |
|---|---|---|
| Key softbox above | DONE | environment light former |
| Blue rim lights behind and beside | DONE | |
| Amber light under the battery | DONE | |
| Dark studio, reflective grid floor | DONE | |
| Cycles cinematic / Eevee preview renders | NOT DONE | Blender on your laptop wasn't reachable from here (the Blender connection kept retrying), so all lighting was done in three.js. Cycles stills can be added later. |

## 9. Cameras
| Item | Status |
|---|---|
| Vehicle: 3/4 front | DONE (01) |
| Underbody: low angle under cabin | DONE (04) |
| Battery: close-up of modules | DONE (09) |
| Smooth eased transitions | DONE |

## 10. Dashboard
| Item | Status |
|---|---|
| Dark graphite, minimal premium UI | DONE (09) |
| Large central 3D view | DONE |
| Left: vehicle info, battery health, status | DONE |
| Right: temperatures, fault alerts, diagnostics | DONE |
| Bottom: cells, cooling, BMS, power flow, temperature history | DONE |

## 11. Colour palette
All five hex values are used exactly: #101820, #172B3A, #26B8FF, #FF9D36, #FF4545. DONE.

## 12. Technical implementation
| Item | Status | Note |
|---|---|---|
| Separate controllable objects (body, chassis, enclosure, modules, thermal) | DONE | |
| Interactive selection, transparency, camera, inspection (hover), heatmap | DONE | |
| Live sensor data | PARTIAL | A simulator with 4 scenarios stands in, as the brief asked. The backend connection comes in the merge step. |
| Fault diagnostic charts | DONE | history chart plus diagnostics |
| Blender asset prep / GLB export | PARTIAL | The truck was compressed from 62 MB to 5.6 MB with gltf-transform, keeping all names. The battery internals are built in code, not exported from Blender. |

## Added on request
- **Rotate and zoom:** drag to rotate, scroll to zoom, right-drag to pan. This works whenever the reveal is resting (vehicle view or battery view). Playing the reveal blends smoothly from wherever you left the camera. Screenshots 13 and 14.

## Not verified
- **FPS on your RTX 5050.** It can only be measured on your laptop. The heaviest parts are the reflective floor and the 380k-triangle truck. If it drops below 45 FPS, lower the reflector resolution in `src/scene/Studio.tsx`.
