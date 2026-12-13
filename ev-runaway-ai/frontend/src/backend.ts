// Live connection to the Python backend (FastAPI on :8000): WebSocket /ws/live + a few REST calls.
// When the backend is not reachable the dashboard falls back to the built-in simulator (sim.ts).
// MONITORING ONLY: the dashboard never sends anything that could reconnect the pack. The only
// POSTs are /api/sim/start and /api/sim/stop, which switch the *backend simulator* fault.
import { useSyncExternalStore } from 'react'
import { LIVE_MODULES, live } from './sim'

const q = new URLSearchParams(location.search)
export const API = q.get('api') || `http://${location.hostname || '127.0.0.1'}:8000`
const WS = API.replace(/^http/, 'ws') + '/ws/live'

export type ConnState = 'live' | 'disconnected' | 'simulator' | 'replay'
export interface Reading {
  t_s: number
  T1: number; T2: number; T3: number
  V1: number; V2: number; V3: number
  swell_pct: number
  hiss_s: number
  status: 'NORMAL' | 'SUSPICIOUS' | 'CRITICAL' | string
  packOn?: number
  fan_on?: number
  fan_detected?: boolean | null // ESP32 mic check of the fan: null = not tested yet
  rx_ts?: number // backend receive time of the ESP32 line (epoch s, ms precision)
  rx_seq?: number // backend row id: one per ESP32 data line, used to drop duplicates
  rx_boot?: number // backend run id: rx_seq restarts at 1 when the backend restarts
  at: number // receive time in ms (rx_ts, or browser time if the backend did not stamp it)
}
export interface Classification {
  fault_type: string
  priority: string
  confidence: number
  top_features?: Record<string, number>
}
export interface BEvent {
  id: number
  ts: number
  t_s?: number
  fault_type: string
  priority: string
  confidence: number
  source: string // llm | rag_cache | template | template_fallback
  report_source?: string | null
  report: string | null
  status: string // generating | done
  llm_ms?: number | null
  total_ms?: number | null
  rag_lookup_ms?: number | null
  consistency?: string | null
  rag_match?: string | null
}
export interface SerialLine { seq: number; ts: number; kind: string; line: string }
export interface Alert { id: string; at: number; lvl: 'critical' | 'warning' | 'info'; msg: string; tag: string; eventId?: number }

export const store = {
  reachable: false, // backend answered (WebSocket open)
  connection: { state: 'disconnected' as ConnState, port: null as string | null, source: null as string | null },
  readings: [] as Reading[], // newest last, last 600
  serial: [] as SerialLine[], // newest last, last 500
  events: [] as BEvent[], // newest first
  classification: null as Classification | null,
  consistency: null as string | null,
  alerts: [] as Alert[], // newest first
  selectedEventId: null as number | null,
  rightTab: 'modules' as 'modules' | 'cell' | 'report',
  version: 0,
}

const subs = new Set<() => void>()
let pending = false
function emit() {
  if (pending) return
  pending = true
  requestAnimationFrame(() => {
    pending = false
    store.version++
    subs.forEach((f) => f())
  })
}
export const useStore = () =>
  useSyncExternalStore(
    (f) => (subs.add(f), () => subs.delete(f)),
    () => store.version,
  )

function addAlert(a: Omit<Alert, 'id'>) {
  store.alerts = [{ ...a, id: `${a.at}-${Math.random()}` }, ...store.alerts].slice(0, 60)
}

// push one reading into the shared `live` object that the 3D scene and cards read
function applyReading(r: Reading) {
  const T = [r.T1, r.T2, r.T3], V = [r.V1, r.V2, r.V3]
  LIVE_MODULES.forEach((m, k) => (live.temps[m] = T[k]))
  live.volts = V
  live.swell = r.swell_pct
  live.hiss = r.hiss_s
  live.history = [...live.history, Math.max(...T)].slice(-300)
}

let lastStatus: string | null = null
let lastPack: number | null = null
let lastSwell: number | null = null
let lastFanMissing = false
let lastConn: ConnState | null = null
const toReading = (raw: any, fallbackAt: number): Reading => ({ ...raw, at: raw.rx_ts != null ? raw.rx_ts * 1000 : fallbackAt })
// Duplicate = a row with the same (rx_boot, rx_seq) AND the same ESP32 t_s is already in the buffer.
// Never compare against a running max: rx_seq restarts at 1 when the backend restarts, and that froze the table.
const isDup = (r: Reading) => r.rx_seq != null && store.readings.some((x) => x.rx_seq === r.rx_seq && x.rx_boot === r.rx_boot && x.t_s === r.t_s)
const seqKey = (r: Reading) => (r.rx_seq != null ? `${r.rx_boot ?? 0}:${r.rx_seq}` : `at${r.at}`)

function onReading(msg: any) {
  const r = toReading(msg.reading, Date.now())
  if (isDup(r)) return // already have it (e.g. from /api/history)
  store.readings = [...store.readings.slice(-599), r]
  applyReading(r)
  if (msg.classification) store.classification = msg.classification
  if (msg.connection) setConnection(msg.connection)
  if (lastStatus !== null && r.status !== lastStatus) {
    const lvl = r.status === 'CRITICAL' ? 'critical' : r.status === 'SUSPICIOUS' ? 'warning' : 'info'
    addAlert({ at: r.at, lvl, msg: `ESP32 status ${lastStatus} → ${r.status}`, tag: r.status === 'NORMAL' ? 'Cleared' : r.status.charAt(0) + r.status.slice(1).toLowerCase() })
  }
  if (lastPack === 1 && r.packOn === 0) addAlert({ at: r.at, lvl: 'critical', msg: 'Firmware cut the pack (relay open)', tag: 'Pack cut' })
  if (lastPack === 0 && r.packOn === 1) addAlert({ at: r.at, lvl: 'info', msg: 'Pack connected again (by the ESP32)', tag: 'Pack on' })
  const sw = (v: number) => (v >= SWELL_SERIOUS ? 2 : v >= SWELL_WARN ? 1 : 0)
  if (lastSwell !== null && sw(r.swell_pct) > sw(lastSwell))
    addAlert({ at: r.at, lvl: sw(r.swell_pct) === 2 ? 'critical' : 'warning', msg: `M6 (cell 2) swelling ${r.swell_pct.toFixed(0)} %`, tag: 'Swelling' })
  lastSwell = r.swell_pct
  const fanMissing = !!r.fan_on && r.fan_detected === false
  if (fanMissing && !lastFanMissing) addAlert({ at: r.at, lvl: 'warning', msg: 'Fan is on but NOT detected by the mic', tag: 'Fan' })
  lastFanMissing = fanMissing
  lastStatus = r.status
  lastPack = r.packOn ?? null
}

function setConnection(c: any) {
  store.connection = { state: c.state, port: c.port ?? null, source: c.source ?? null }
  if (lastConn && lastConn !== c.state && (c.state === 'disconnected' || lastConn === 'disconnected'))
    addAlert({ at: Date.now(), lvl: c.state === 'disconnected' ? 'warning' : 'info', msg: c.state === 'disconnected' ? `ESP32 disconnected${c.port ? ' (' + c.port + ')' : ''} · retrying every 2 s` : `ESP32 connected${c.port ? ' (' + c.port + ')' : ''}`, tag: 'USB' })
  lastConn = c.state
}

// ESP32 info lines about the fan mic check -> alerts
function onSerial(l: SerialLine) {
  store.serial = [...store.serial.slice(-499), l]
  if (l.kind !== 'info') return
  let m = ''
  try { m = JSON.parse(l.line).msg ?? '' } catch { return }
  if (/fan.*not detected/i.test(m)) addAlert({ at: l.ts * 1000, lvl: 'warning', msg: m.replace(/^WARNING:\s*/i, ''), tag: 'Fan' })
  else if (/^fan detected/i.test(m)) addAlert({ at: l.ts * 1000, lvl: 'info', msg: m, tag: 'Fan' })
}

const PRIO_LVL = (p: string): Alert['lvl'] => (p === 'critical' ? 'critical' : p === 'high' || p === 'medium' ? 'warning' : 'info')
export const prettyFault = (f: string) => f.replace(/_/g, ' ').replace(/^\w/, (c) => c.toUpperCase())

function onEvent(e: BEvent) {
  const i = store.events.findIndex((x) => x.id === e.id)
  if (i >= 0) {
    store.events = store.events.map((x) => (x.id === e.id ? { ...x, ...e } : x))
  } else {
    store.events = [e, ...store.events].slice(0, 100)
    addAlert({ at: Date.now(), lvl: PRIO_LVL(e.priority), msg: `AI: ${prettyFault(e.fault_type)} · ${e.priority}`, tag: 'Event', eventId: e.id })
  }
  if (e.consistency) store.consistency = e.consistency
}

let ws: WebSocket | null = null
let started = false
export function startBackend() {
  if (started) return
  started = true
  connect()
}

async function loadInitial() {
  try {
    const [ev, sl, hist] = await Promise.all([
      fetch(`${API}/api/events?limit=50`).then((r) => r.json()),
      fetch(`${API}/api/serial-log?limit=500`).then((r) => r.json()),
      fetch(`${API}/api/history?seconds=300`).then((r) => r.json()),
    ])
    store.events = ev.events
    store.serial = sl.lines
    const now = Date.now()
    const rs: Reading[] = hist.readings.map((r: any, i: number, a: any[]) => toReading(r, now - (a.length - 1 - i) * 1000))
    if (rs.length && store.readings.length < rs.length) {
      // merge with what already came over the WebSocket: one row per rx_seq, in receive order
      const bySeq = new Map<string, Reading>()
      for (const r of [...rs, ...store.readings]) bySeq.set(seqKey(r), r)
      store.readings = [...bySeq.values()].sort((a, b) => a.at - b.at || (a.rx_seq ?? 0) - (b.rx_seq ?? 0)).slice(-600)
      live.history = rs.map((r) => Math.max(r.T1, r.T2, r.T3)).slice(-300)
      applyReading(rs[rs.length - 1])
      live.history = live.history.slice(0, -1)
      lastStatus = rs[rs.length - 1].status
      lastPack = rs[rs.length - 1].packOn ?? null
    }
    emit()
  } catch {
    /* backend going away; WebSocket handler will notice */
  }
}

function connect() {
  try {
    ws = new WebSocket(WS)
  } catch {
    setTimeout(connect, 2000)
    return
  }
  ws.onopen = () => {
    store.reachable = true
    loadInitial()
    emit()
  }
  ws.onmessage = (m) => {
    const msg = JSON.parse(m.data)
    if (msg.type === 'reading') onReading(msg)
    else if (msg.type === 'event') onEvent(msg.event)
    else if (msg.type === 'serial') onSerial(msg.line)
    else if (msg.type === 'connection') setConnection(msg.connection)
    emit()
  }
  ws.onclose = () => {
    if (store.reachable) addAlert({ at: Date.now(), lvl: 'warning', msg: 'Backend not reachable · using built-in simulator', tag: 'Offline' })
    store.reachable = false
    ws = null
    emit()
    setTimeout(connect, 2000)
  }
  ws.onerror = () => ws?.close()
}

// Scenario pills drive the *backend* simulator when the backend runs in simulator mode
// swelling thresholds, same as the ESP32 firmware and backend config (FW_SWELL_PCT)
export const SWELL_WARN = 25
export const SWELL_SERIOUS = 50

export const SCENARIO_FAULT: Record<string, string> = { normal: 'normal', warming: 'swelling', hot: 'overheating', critical: 'full_runaway' }
export function scenarioOfSource(src: string | null): string | null {
  const f = src?.startsWith('sim:') ? src.slice(4) : null
  return f ? Object.keys(SCENARIO_FAULT).find((k) => SCENARIO_FAULT[k] === f) ?? null : null
}
export function setBackendScenario(s: string) {
  fetch(`${API}/api/sim/start`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ fault_type: SCENARIO_FAULT[s] || 'normal', speed: 1 }) }).catch(() => {})
}

export function selectEvent(id: number | null) {
  store.selectedEventId = id
  emit()
}

// ------------------------------------------------------------------ helpers for the cards
export const SECTIONS = ['STATUS', 'WHAT IS HAPPENING', 'LIKELY CAUSE', 'IMMEDIATE ACTIONS', 'INSPECTION / NEXT STEPS', 'CONFIDENCE & NOTES']
export function splitReport(text: string): { title: string; body: string }[] {
  const re = new RegExp(`^\\s*(${SECTIONS.map((s) => s.replace(/[/&]/g, (c) => '\\' + c)).join('|')})\\s*:`, 'gim')
  const out: { title: string; body: string }[] = []
  const hits = [...text.matchAll(re)]
  if (!hits.length) return [{ title: 'Report', body: text.trim() }]
  const pre = text.slice(0, hits[0].index).trim()
  if (pre) out.push({ title: 'Report', body: pre })
  hits.forEach((h, i) => {
    const end = i + 1 < hits.length ? hits[i + 1].index : text.length
    out.push({ title: h[1].toUpperCase(), body: text.slice(h.index! + h[0].length, end).trim() })
  })
  return out
}

export function sourceTag(e: BEvent): string {
  if (e.status === 'generating') return 'Writing report · Qwen fine-tuned…'
  const s = (v?: number | null) => (v == null ? '' : v >= 1000 ? `${(v / 1000).toFixed(1)} s` : `${Math.round(v)} ms`)
  const src = e.report_source || e.source
  if (src === 'llm') return `New diagnosis · Qwen fine-tuned · ${s(e.total_ms ?? e.llm_ms)}`
  if (src === 'rag_cache') return `From memory · ${s(e.total_ms ?? e.rag_lookup_ms)}`
  if (src === 'template_fallback') return `Template (LLM fallback) · ${s(e.total_ms)}`
  return `Template · ${s(e.total_ms)}`
}

// per-cell numbers for the Cell parameters card (k = 0,1,2 -> cell 1,2,3)
export function cellStats(k: number) {
  const rs = store.readings
  if (!rs.length) return null
  const key = (n: string) => `${n}${k + 1}` as keyof Reading
  const now = rs[rs.length - 1]
  const ago = rs[Math.max(0, rs.length - 11)]
  const dt = Math.max(1, (now.t_s ?? 0) - (ago.t_s ?? 0)) || 10
  const T = now[key('T')] as number, V = now[key('V')] as number
  const others = [0, 1, 2].filter((j) => j !== k).map((j) => now[`T${j + 1}` as keyof Reading] as number)
  return {
    T,
    V,
    rise: rs.length > 1 ? ((T - (ago[key('T')] as number)) / dt) * 60 : 0,
    dV10: rs.length > 1 ? V - (ago[key('V')] as number) : 0,
    neigh: T - (others[0] + others[1]) / 2,
    swell: k === 1 ? now.swell_pct : null,
    histT: rs.slice(-120).map((r) => r[key('T')] as number),
    histV: rs.slice(-120).map((r) => r[key('V')] as number),
    now,
  }
}

export function readingsCsv(): string {
  const head = 'rx_time,t_s,T M5 (Cell 1) C,T M6 (Cell 2) C,T M7 (Cell 3) C,V M5 (Cell 1) V,V M6 (Cell 2) V,V M7 (Cell 3) V,Swell M6 (Cell 2) %,Hiss pack s,Status,Pack on,Fan on,Fan detected'
  const rows = store.readings.map((r) =>
    [new Date(r.at).toISOString(), r.t_s, r.T1, r.T2, r.T3, r.V1, r.V2, r.V3, r.swell_pct, r.hiss_s, r.status, r.packOn ?? '', r.fan_on ?? '', r.fan_detected ?? ''].join(','),
  )
  return [head, ...rows].join('\n')
}

// select a live module (index 4/5/6) -> highlight in 3D + open the Cell tab
export function selectModule(i: number | null) {
  live.selected = i != null && LIVE_MODULES.includes(i) ? i : null
  if (live.selected != null) store.rightTab = 'cell'
  emit()
}
export function setRightTab(t: 'modules' | 'cell' | 'report') {
  store.rightTab = t
  emit()
}
