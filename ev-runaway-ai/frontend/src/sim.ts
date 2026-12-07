// Fake thermal data for the mockup (no backend connection yet).
export type Scenario = 'normal' | 'warming' | 'hot' | 'critical'

export const MODULE_COUNT = 8 // 4 along the truck x 2 across
export const FAULT_MODULE = 5
// Real hardware: cell 1/2/3 -> modules M5/M6/M7 (index 4/5/6). The rest have no sensor.
export const LIVE_MODULES = [4, 5, 6] // M6 (index 5) is the module that develops the fault

// SPEC section 7 colour scale
export const THERMAL_STOPS: { t: number; c: string; label: string }[] = [
  { t: 25, c: '#4f6f7a', label: 'Cool / Normal' }, // muted slate blue
  { t: 33, c: '#7fa39a', label: 'Mildly warm' }, // sage
  { t: 40, c: '#a7ad74', label: 'Moderate' }, // olive
  { t: 47, c: '#d8c27a', label: 'Elevated' }, // sand
  { t: 54, c: '#d59a55', label: 'Hot' }, // amber
  { t: 60, c: '#cf6150', label: 'Critical fault' }, // muted red
]

function hexToRgb(h: string) {
  const n = parseInt(h.slice(1), 16)
  return [(n >> 16) & 255, (n >> 8) & 255, n & 255]
}
export function thermalColor(t: number): string {
  const s = THERMAL_STOPS
  if (t <= s[0].t) return s[0].c
  if (t >= s[s.length - 1].t) return s[s.length - 1].c
  for (let i = 0; i < s.length - 1; i++) {
    if (t >= s[i].t && t <= s[i + 1].t) {
      const k = (t - s[i].t) / (s[i + 1].t - s[i].t)
      const a = hexToRgb(s[i].c), b = hexToRgb(s[i + 1].c)
      const m = a.map((v, j) => Math.round(v + (b[j] - v) * k))
      return '#' + m.map((v) => v.toString(16).padStart(2, '0')).join('')
    }
  }
  return s[0].c
}
export function thermalZone(t: number): string {
  let z = THERMAL_STOPS[0].label
  for (const s of THERMAL_STOPS) if (t >= s.t) z = s.label
  return z
}

// Target temperatures per module for each scenario
const NEIGHBOURS = [4, 6, 1] // modules next to M6
export function targetTemps(sc: Scenario): number[] {
  return Array.from({ length: MODULE_COUNT }, (_, i) => {
    const base = 25.5 + (i % 3) * 0.6
    if (sc === 'normal') return base
    if (sc === 'warming') return 34 + (i % 4) * 0.8 + (i === FAULT_MODULE ? 4 : 0)
    if (sc === 'hot') return i === FAULT_MODULE ? 53 : NEIGHBOURS.includes(i) ? 43 : 36 + (i % 3)
    return i === FAULT_MODULE ? 68 : NEIGHBOURS.includes(i) ? 52 : 41 + (i % 3)
  })
}

export function statusOf(maxT: number): 'NORMAL' | 'WARNING' | 'HOT' | 'CRITICAL' {
  if (maxT >= 60) return 'CRITICAL'
  if (maxT >= 50) return 'HOT'
  if (maxT >= 38) return 'WARNING'
  return 'NORMAL'
}

// Mutable live data shared between the 3D scene and the UI
export const live = {
  temps: targetTemps('normal'),
  history: [] as number[],
  volts: [3.7, 3.7, 3.7], // cells 1-3 (pots)
  swell: 0, // % (flex sensor on cell 2)
  hiss: 0, // seconds (INMP441)
  selected: null as number | null, // module index picked in the UI or 3D view (highlighted)
}

// Extra simulated sensor values per scenario (pots, flex, mic)
export function targetExtras(sc: Scenario) {
  if (sc === 'normal') return { volts: [3.7, 3.7, 3.71], swell: 1, hiss: 0 }
  if (sc === 'warming') return { volts: [3.69, 3.66, 3.7], swell: 4, hiss: 0 }
  if (sc === 'hot') return { volts: [3.7, 3.52, 3.71], swell: 9, hiss: 0 }
  return { volts: [3.69, 3.31, 3.7], swell: 26, hiss: 5 }
}

export const liveMax = () => Math.max(...LIVE_MODULES.map((i) => live.temps[i]))
