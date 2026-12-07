// Reveal timeline (SPEC section 6). t goes 0 -> 1 on click, 1 -> 0 on Back.
export const anim = { t: 0, target: 0, duration: 7.5 }

export const ss = (a: number, b: number, x: number) => {
  const k = Math.min(1, Math.max(0, (x - a) / (b - a)))
  return k * k * (3 - 2 * k) // eased
}

// Each step of SPEC 6, as a 0..1 weight from the timeline
export function phases(t: number) {
  return {
    xray: ss(0.02, 0.16, t), // 3. exterior -> transparent glass
    camUnder: ss(0.14, 0.38, t), // 4. camera beneath passenger cabin
    drop: ss(0.38, 0.52, t), // 5. pack separates from chassis
    enclosure: ss(0.52, 0.64, t), // 6. enclosure fades away
    internals: ss(0.58, 0.74, t), // 7. cells, modules, cooling visible
    camBattery: ss(0.7, 0.9, t), // 8. camera zooms into battery
    dash: ss(0.9, 1.0, t), // 9. dashboard appears
  }
}

// Read ?t=0.5&scenario=hot for repeatable screenshots
const q = new URLSearchParams(location.search)
if (q.has('t')) {
  anim.t = parseFloat(q.get('t')!)
  anim.target = anim.t
}
export const fixedShot = q.has('t')
export const initialScenario = (q.get('scenario') as any) || 'normal'
