import { useEffect, useRef, useState } from 'react'
import { useHover } from '../hover'
import { LIVE_MODULES, live, liveMax, type Scenario } from '../sim'
import { cellStats, prettyFault, readingsCsv, selectEvent, selectModule, setRightTab, sourceTag, SWELL_SERIOUS, SWELL_WARN, splitReport, store, type Alert } from '../backend'

// Ivory / dusty olive / graphite panels (design inspired by the Transcope dashboard)
const C = { ivory: '#efe9dc', ivory2: '#cfc8b8', muted: '#8f8b80', olive: '#8e8f67', olive2: '#b4b48a', amber: '#d59a55', red: '#cf6150', track: '#3a3b35' }

const SCENARIOS: { id: Scenario; label: string }[] = [
  { id: 'normal', label: 'Normal' },
  { id: 'warming', label: 'Warming' },
  { id: 'hot', label: 'Hot module' },
  { id: 'critical', label: 'Critical fault' },
]

type Level = 'NORMAL' | 'WARMING' | 'HOT' | 'CRITICAL'
const levelOf = (t: number): Level => (t >= 60 ? 'CRITICAL' : t >= 50 ? 'HOT' : t >= 38 ? 'WARMING' : 'NORMAL')
const levelColor = (l: Level) => (l === 'CRITICAL' ? C.red : l === 'HOT' ? C.amber : l === 'WARMING' ? '#d8c27a' : C.olive2)
const cellOf = (i: number) => i - LIVE_MODULES[0] + 1

function Gauge({ value }: { value: number }) {
  const len = 250
  const t = value / 100
  // point on the quadratic curve M10 80 Q130 40 250 80
  const x = (1 - t) * (1 - t) * 10 + 2 * (1 - t) * t * 130 + t * t * 250
  const y = (1 - t) * (1 - t) * 80 + 2 * (1 - t) * t * 40 + t * t * 80
  return (
    <svg width="260" height="96" viewBox="0 0 260 96">
      <defs>
        <linearGradient id="soc" x1="0" x2="1">
          <stop offset="0" stopColor="#5f6045" />
          <stop offset=".6" stopColor={C.olive2} />
          <stop offset="1" stopColor={C.amber} />
        </linearGradient>
      </defs>
      <path d="M10 80 Q130 40 250 80" stroke={C.track} strokeWidth="4" fill="none" strokeLinecap="round" />
      <path d="M10 80 Q130 40 250 80" stroke="url(#soc)" strokeWidth="4" fill="none" strokeLinecap="round" pathLength={len} strokeDasharray={len} strokeDashoffset={len * (1 - t)} />
      <circle cx={x} cy={y} r="7" fill={C.ivory} />
      <rect x={x - 22} y={y - 36} width="44" height="22" rx="11" fill={C.ivory} />
      <text x={x} y={y - 21} fontSize="12" fontWeight="700" textAnchor="middle" fill="#1a1b18">{value}%</text>
      <text x="10" y="95" fontSize="11" fill={C.muted}>0%</text>
      <text x="250" y="95" fontSize="11" fill={C.muted} textAnchor="end">100%</text>
    </svg>
  )
}

function Ticks({ value }: { value: number | null }) {
  const n = 24
  const on = value == null ? 0 : Math.max(0, Math.min(n, Math.round(((value - 20) / 50) * n)))
  const hot = value != null && value >= 50
  return (
    <div className="ticks">
      {Array.from({ length: n }, (_, i) => (
        <i key={i} style={{ background: i < on ? (hot ? C.amber : C.ivory) : C.track }} />
      ))}
    </div>
  )
}

function History({ data }: { data: number[] }) {
  const W = 420, H = 84
  const n = Math.max(data.length, 2)
  const bw = W / 70
  const y45 = H - ((45 - 20) / 40) * H
  return (
    <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" className="hist">
      {data.slice(-70).map((v, i, arr) => {
        const bh = Math.max(2, Math.min(H, ((v - 20) / 40) * H))
        const recent = i > arr.length - 25
        return <rect key={i} x={i * bw} y={H - bh} width={bw - 2} height={bh} rx="1" fill={v >= 50 ? C.amber : recent ? C.ivory : '#6b6c5c'} />
      })}
      <line x1="0" x2={W} y1={y45} y2={y45} stroke={C.olive} strokeDasharray="3 4" />
      {n < 3 && null}
    </svg>
  )
}

const hhmm = (ms: number, sec = false) => {
  const d = new Date(ms)
  const p = (n: number) => String(n).padStart(2, '0')
  return `${p(d.getHours())}:${p(d.getMinutes())}${sec ? ':' + p(d.getSeconds()) : ''}`
}
const hhmmss = (ms: number) => `${hhmm(ms, true)}.${String(Math.floor(ms % 1000)).padStart(3, '0')}`
const espColor = (s?: string) => (s === 'CRITICAL' ? C.red : s === 'SUSPICIOUS' ? C.amber : C.olive2)
const swellColor = (v?: number) => (v == null ? undefined : v >= SWELL_SERIOUS ? C.red : v >= SWELL_WARN ? C.amber : undefined)
const fanText = (on: boolean, det?: boolean | null) => (!on ? 'Fan off' : det === true ? 'Fan on · detected' : det === false ? 'Fan on · NOT detected' : 'Fan on')
const consColor = (c?: string | null) => (c === 'mismatch' ? C.amber : c ? C.olive2 : C.muted)

function Spark({ data, color, unit, digits = 1 }: { data: number[]; color: string; unit: string; digits?: number }) {
  const W = 280, H = 44
  if (data.length < 2) return <div className="lbl">collecting…</div>
  const lo = Math.min(...data), hi = Math.max(...data)
  const span = Math.max(hi - lo, digits === 1 ? 1 : 0.02)
  const pts = data.map((v, i) => `${(i / (data.length - 1)) * W},${H - 4 - ((v - lo) / span) * (H - 8)}`).join(' ')
  return (
    <div className="spark">
      <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none"><polyline points={pts} fill="none" stroke={color} strokeWidth="2" strokeLinejoin="round" /></svg>
      <span className="lbl">{lo.toFixed(digits)}–{hi.toFixed(digits)} {unit}</span>
    </div>
  )
}

function CellCard() {
  const i = live.selected
  if (i == null)
    return (
      <div className="lbl" style={{ padding: '8px 0' }}>
        Click a live module (M5, M6 or M7) in the Modules tab or on the 3D pack to see that cell’s parameters.
        <div style={{ display: 'flex', gap: 8, marginTop: 14 }}>
          {LIVE_MODULES.map((m) => <button key={m} className="chip" onClick={() => selectModule(m)}>M{m + 1} · Cell {cellOf(m)}</button>)}
        </div>
      </div>
    )
  const k = i - LIVE_MODULES[0]
  const st = cellStats(k)
  if (!st) return <div className="lbl">Waiting for the first reading…</div>
  const pack = st.now
  return (
    <div>
      <div style={{ display: 'flex', gap: 6, marginBottom: 12 }}>
        {LIVE_MODULES.map((m) => <button key={m} className={'chip' + (m === i ? ' on' : '')} onClick={() => selectModule(m)}>M{m + 1}</button>)}
      </div>
      <div className="lbl">M{i + 1} · Cell {k + 1}</div>
      <div style={{ display: 'flex', alignItems: 'baseline', gap: 10, margin: '4px 0 8px' }}>
        <div className="big" style={{ fontSize: 34, color: levelColor(levelOf(st.T)) }}>{st.T.toFixed(1)}<span style={{ fontSize: 16, color: C.muted }}> °C</span></div>
        <span className="pill" style={{ background: st.rise >= 2 ? '#d59a5522' : '#2a2b26', color: st.rise >= 2 ? C.amber : C.ivory2 }}>{st.rise >= 0 ? '+' : ''}{st.rise.toFixed(1)} °C/min</span>
      </div>
      <div className="row"><span>Voltage</span><b>{st.V.toFixed(3)} V</b></div>
      <div className="row"><span>Voltage change · 10 s</span><b style={{ color: st.dV10 <= -0.05 ? C.amber : undefined }}>{st.dV10 >= 0 ? '+' : ''}{st.dV10.toFixed(3)} V</b></div>
      <div className="row"><span>Hotter than neighbours</span><b style={{ color: st.neigh >= 3 ? C.amber : undefined }}>{st.neigh >= 0 ? '+' : ''}{st.neigh.toFixed(1)} °C</b></div>
      {st.swell != null && <div className="row"><span>Swelling (flex)</span><b style={{ color: swellColor(st.swell) }}>{st.swell.toFixed(1)} %</b></div>}
      <Spark data={st.histT} color={C.ivory} unit="°C" />
      <Spark data={st.histV} color={C.olive2} unit="V" digits={3} />
      <div className="lbl" style={{ margin: '8px 0 2px' }}>Pack level</div>
      <div className="row"><span>Hiss (one mic, whole pack)</span><b>{pack.hiss_s} s</b></div>
      <div className="row"><span>ESP32 status</span><b style={{ color: espColor(pack.status) }}>{pack.status}</b></div>
      <div className="row"><span>Fan · Pack</span><b style={{ color: pack.fan_on && pack.fan_detected === false ? C.amber : undefined }}>{fanText(!!pack.fan_on, pack.fan_detected)} · {pack.packOn === 0 ? 'Cut (relay open)' : 'Connected'}</b></div>
    </div>
  )
}

function ReportCard() {
  const ev = store.events.find((e) => e.id === store.selectedEventId) || store.events[0]
  if (!ev) return <div className="lbl" style={{ padding: '8px 0' }}>No diagnosis yet. A report appears here as soon as the AI raises an event.</div>
  const gen = ev.status === 'generating'
  return (
    <div>
      <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginBottom: 10 }}>
        <span className="pill" style={{ background: gen ? '#d59a5522' : '#b4b48a22', color: gen ? C.amber : C.olive2 }}>{sourceTag(ev)}</span>
        {ev.consistency && <span className="pill" style={{ color: consColor(ev.consistency) }}>{ev.consistency === 'mismatch' ? '⚠ Sensors disagree' : '✓ Sensors agree'}</span>}
      </div>
      <div className="lbl" style={{ marginBottom: 8 }}>
        #{ev.id} · {hhmm(ev.ts * 1000, true)} · {prettyFault(ev.fault_type)} · <b style={{ color: ev.priority === 'critical' ? C.red : ev.priority === 'high' ? C.amber : C.ivory2 }}>{ev.priority}</b> · conf {ev.confidence?.toFixed(2)}
        {store.selectedEventId != null && <button className="link" onClick={() => selectEvent(null)}>latest</button>}
      </div>
      {gen ? (
        <div className="writing"><span /><span /><span /> The language model is writing the report…</div>
      ) : (
        splitReport(ev.report || '').map((sec, j) => (
          <div key={j} className="rsec">
            <div className="rh">{sec.title}</div>
            <div className="rb">{sec.body}</div>
          </div>
        ))
      )}
      {store.events.length > 1 && (
        <>
          <div className="lbl" style={{ margin: '12px 0 4px' }}>Earlier events</div>
          {store.events.slice(0, 8).map((e) => (
            <div key={e.id} className={'evrow' + (e.id === ev.id ? ' on' : '')} onClick={() => selectEvent(e.id)}>
              <span className="lbl">{hhmm(e.ts * 1000)}</span><span>{prettyFault(e.fault_type)}</span><span className="lbl">{e.priority}</span>
            </div>
          ))}
        </>
      )}
    </div>
  )
}

function LogCard() {
  const [mode, setMode] = useState<'readings' | 'serial'>('readings')
  const [paused, setPaused] = useState(false)
  const frozen = useRef<{ r: typeof store.readings; s: typeof store.serial } | null>(null)
  if (paused && !frozen.current) frozen.current = { r: store.readings, s: store.serial }
  if (!paused) frozen.current = null
  const rs = (frozen.current?.r ?? store.readings).slice(-200).reverse()
  const sl = frozen.current?.s ?? store.serial
  const serialRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (!paused && mode === 'serial' && serialRef.current) serialRef.current.scrollTop = serialRef.current.scrollHeight
  })
  const exportCsv = () => {
    const a = document.createElement('a')
    a.href = URL.createObjectURL(new Blob([readingsCsv()], { type: 'text/csv' }))
    a.download = `esp32_readings_${new Date().toISOString().slice(0, 19).replace(/[:T]/g, '-')}.csv`
    a.click()
  }
  return (
    <div className="logcard">
      <div className="logbar">
        <div className="tabs" style={{ margin: 0 }}>
          <button className={mode === 'readings' ? 'on' : ''} onClick={() => setMode('readings')}>Readings</button>
          <button className={mode === 'serial' ? 'on' : ''} onClick={() => setMode('serial')}>Serial monitor</button>
        </div>
        <span className="lbl">{mode === 'readings' ? `${rs.length} rows · newest first` : `${sl.length} lines · raw ESP32 output`}</span>
        <div style={{ display: 'flex', gap: 6 }}>
          <button className="chip" onClick={() => setPaused(!paused)}>{paused ? '▶ Resume' : '❚❚ Pause'}</button>
          {mode === 'readings' && <button className="chip" onClick={exportCsv}>CSV</button>}
        </div>
      </div>
      {mode === 'readings' ? (
        <div className="logscroll">
          <table className="logt">
            <colgroup>
              <col className="c-time" /><col className="c-ts" />
              <col /><col /><col /><col /><col /><col /><col className="c-swell" /><col className="c-hiss" /><col className="c-status" />
            </colgroup>
            <thead>
              <tr>
                <th title="Time the backend received this ESP32 line">Received</th>
                <th title="ESP32 uptime t_s (seconds)">t_s</th>
                <th title="Temperature M5 · Cell 1 (°C)">T M5</th><th title="Temperature M6 · Cell 2 (°C)">T M6</th><th title="Temperature M7 · Cell 3 (°C)">T M7</th>
                <th title="Voltage M5 · Cell 1 (V)">V M5</th><th title="Voltage M6 · Cell 2 (V)">V M6</th><th title="Voltage M7 · Cell 3 (V)">V M7</th>
                <th title="Swelling M6 · Cell 2, flex sensor (%)">Swell M6 %</th>
                <th title="Hiss (gas venting) duration, pack (s)">Hiss</th>
                <th className="st">Status</th>
              </tr>
            </thead>
            <tbody>
              {rs.map((r, j) => (
                <tr key={`${r.rx_boot ?? 0}:${r.rx_seq ?? 'x'}:${r.at}:${j}`}>
                  <td>{hhmmss(r.at)}</td><td>{r.t_s}</td>
                  <td>{r.T1.toFixed(1)}</td><td>{r.T2.toFixed(1)}</td><td>{r.T3.toFixed(1)}</td>
                  <td>{r.V1.toFixed(3)}</td><td>{r.V2.toFixed(3)}</td><td>{r.V3.toFixed(3)}</td>
                  <td style={{ color: swellColor(r.swell_pct) }}>{r.swell_pct?.toFixed(1)}</td>
                  <td>{r.hiss_s}</td>
                  <td className="st" style={{ color: espColor(r.status) }}>{r.status}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {!rs.length && <div className="lbl" style={{ padding: 8 }}>No readings yet.</div>}
        </div>
      ) : (
        <div className="logscroll serialmon" ref={serialRef}>
          {sl.length === 0 && <div className="lbl">No serial lines (the serial monitor only shows lines in live ESP32 mode).</div>}
          {sl.map((l) => (
            <div key={l.seq} className={'sl ' + l.kind}><span className="sts">{hhmm(l.ts * 1000, true)} -&gt; </span>{l.line}</div>
          ))}
        </div>
      )}
    </div>
  )
}

// UI scale: the overlay is designed at 1360x860 CSS px and zoomed to the viewport, times the user's S / M / L choice
const SIZES = { S: 0.9, M: 1, L: 1.15 } as const
type Size = keyof typeof SIZES
function useUiScale() {
  const [size, setSize] = useState<Size>(() => (localStorage.getItem('uiSize') as Size) in SIZES ? (localStorage.getItem('uiSize') as Size) : 'M')
  useEffect(() => {
    localStorage.setItem('uiSize', size)
    const apply = () => {
      const fit = Math.min(innerWidth / 1360, innerHeight / 860)
      // M = exactly fits the window (panels keep their share, the 3D view stays in the middle)
      const z = Math.max(0.75, Math.min(fit * SIZES[size], 2))
      document.documentElement.style.setProperty('--ui', z.toFixed(3))
    }
    apply()
    addEventListener('resize', apply)
    return () => removeEventListener('resize', apply)
  }, [size])
  return [size, setSize] as const
}

export function Dashboard({ t, dash, scenario, setScenario, onBack, online }: { t: number; dash: number; scenario: Scenario; setScenario: (s: Scenario) => void; onBack: () => void; online: boolean }) {
  const hover = useHover()
  const [uiSize, setUiSize] = useUiScale()
  const [tab, setTab] = useState<'all' | 'warning' | 'critical'>('all')
  const [bottomTab, setBottomTab] = useState<'overview' | 'log'>('overview')
  const rightTab = store.rightTab

  const maxT = liveMax()
  const hotI = LIVE_MODULES.reduce((a, i) => (live.temps[i] > live.temps[a] ? i : a), LIVE_MODULES[0])
  const others = LIVE_MODULES.filter((i) => i !== hotI).map((i) => live.temps[i])
  const neighDiff = maxT - others.reduce((a, b) => a + b, 0) / others.length
  const level = levelOf(maxT)
  const hist = live.history
  const rate = hist.length > 10 ? ((hist[hist.length - 1] - hist[hist.length - 11]) / 10) * 60 : 0
  const vdrop = 3.7 - Math.min(...live.volts)

  // ----- values: backend (live / backend simulator) or built-in fallback
  const conn = store.connection
  const last = store.readings[store.readings.length - 1]
  const hasLive = online && !!last
  const esp = hasLive ? last.status : null
  const fanOn = hasLive ? !!last.fan_on : level !== 'NORMAL' || live.swell >= SWELL_WARN || live.hiss >= 3
  const fanMissing = hasLive && fanOn && last.fan_detected === false
  const fanLabel = hasLive ? fanText(fanOn, last.fan_detected) : fanOn ? 'Fan on' : 'Fan off'
  const contactorsOpen = hasLive ? last.packOn === 0 : level === 'CRITICAL'
  const statusWord = hasLive ? (esp === 'NORMAL' ? 'Normal' : esp === 'SUSPICIOUS' ? 'Suspicious' : 'Critical') : level === 'NORMAL' ? 'Normal' : level === 'WARMING' ? 'Warming' : level === 'HOT' ? 'Hot' : 'Critical'
  const statusColor = hasLive ? espColor(esp!) : levelColor(level)
  const cls = store.classification
  const diagnosis = online
    ? cls ? `${prettyFault(cls.fault_type)} · ${cls.priority.charAt(0).toUpperCase() + cls.priority.slice(1)} · ${Math.round(cls.confidence * 100)}%` : 'Warming up (10 s)…'
    : level === 'CRITICAL' ? 'Thermal runaway · Critical' : level === 'HOT' ? 'Overheating · High' : level === 'WARMING' ? 'Warming · Medium' : 'Normal · Low'
  const lastEv = store.events[0]
  const reportRow = online ? (lastEv ? sourceTag(lastEv) : 'No event yet') : 'From memory · 30 ms'

  const now = new Date()
  const ts = (minAgo: number) => hhmm(now.getTime() - minAgo * 60000)
  let alerts: (Omit<Alert, 'id' | 'at'> & { time: string; key: string })[] = []
  if (online) {
    alerts = store.alerts.map((a) => ({ ...a, time: hhmm(a.at), key: a.id }))
    if (!alerts.length) alerts.push({ lvl: 'info', time: ts(0), msg: conn.state === 'disconnected' ? 'Waiting for the ESP32…' : 'No alerts since the dashboard opened', tag: 'OK', key: 'ok' })
  } else {
    const fake: typeof alerts = []
    const add = (lvl: Alert['lvl'], time: string, msg: string, tag: string) => fake.push({ lvl, time, msg, tag, key: msg })
    if (level === 'CRITICAL') add('critical', ts(0), `Cell ${cellOf(hotI)} above 60 °C — pack isolated`, 'Critical')
    if (live.hiss >= 3) add('critical', ts(0), `Venting hiss for ${live.hiss.toFixed(0)} s`, 'Venting')
    if (live.swell >= SWELL_WARN) add(live.swell >= SWELL_SERIOUS ? 'critical' : 'warning', ts(1), `Cell 2 swelling ${live.swell.toFixed(0)} %`, 'Swelling')
    if (neighDiff >= 3) add('warning', ts(1), `M${hotI + 1} ${neighDiff.toFixed(0)} °C hotter than neighbours`, 'Hot')
    if (rate >= 2) add('warning', ts(1), `Cell ${cellOf(hotI)} rising +${rate.toFixed(1)} °C/min`, 'Rising')
    if (vdrop >= 0.15) add('warning', ts(2), `Cell 2 voltage dropped ${vdrop.toFixed(2)} V`, 'Voltage')
    if (fanOn) add('info', ts(2), 'Cooling fan switched on', 'Action')
    if (fake.length === 0) add('info', ts(0), 'All live cells within normal range', 'OK')
    alerts = fake
  }
  const shown = alerts.filter((a) => tab === 'all' || a.lvl === tab).slice(0, 4)
  const tagColor = (l: string) => (l === 'critical' ? C.red : l === 'warning' ? C.amber : C.olive2)
  const openEvent = (id?: number) => {
    if (id == null) return
    selectEvent(id)
    setRightTab('report')
  }

  // connection pill
  const connPill = !online
    ? { text: 'Simulator', dot: C.olive2, sub: 'offline' }
    : conn.state === 'live' ? { text: `ESP32 · live (${conn.port})`, dot: C.olive2, sub: '' }
    : conn.state === 'disconnected' ? { text: 'Disconnected', dot: C.red, sub: '' }
    : conn.state === 'replay' ? { text: 'Replay', dot: C.amber, sub: '' }
    : { text: 'Simulator', dot: C.olive2, sub: '' }
  const showScenarios = !online || conn.state === 'simulator'

  // pack health: in live mode only values that are really measured (avg cell voltage -> rough SOC)
  const vAvg = live.volts.reduce((a, b) => a + b, 0) / live.volts.length
  const soc = Math.round(Math.max(0, Math.min(100, ((vAvg - 3.0) / 1.2) * 100)))

  const panel = { opacity: dash, pointerEvents: dash > 0.5 ? ('auto' as const) : ('none' as const), transform: `translateY(${(1 - dash) * 12}px)` }

  return (
    <div className="overlay">
      {/* top bar */}
      <div className="topbar">
        <div className="brand">
          <div className="logo"><i /></div>
          Thermal Twin.
        </div>
        {showScenarios ? (
          <div className="nav">
            {SCENARIOS.map((s) => (
              <button key={s.id} className={scenario === s.id ? 'on' : ''} onClick={() => setScenario(s.id)}>{s.label}</button>
            ))}
          </div>
        ) : <div />}
        <div className="topright">
          <div className="nav sizes" title="UI size">
            {(Object.keys(SIZES) as Size[]).map((s) => (
              <button key={s} className={uiSize === s ? 'on' : ''} onClick={() => setUiSize(s)} aria-label={`UI size ${s}`}>{s}</button>
            ))}
          </div>
          <div className="live" title={conn.source || 'built-in simulator (backend not reachable)'}>
            <span className="dot" style={{ background: connPill.dot, boxShadow: `0 0 0 3px ${connPill.dot}33` }} />{connPill.text}
          </div>
          {t > 0.01 && (
            <button className="circ" onClick={onBack} aria-label="Back to vehicle" title="Back to vehicle">←</button>
          )}
        </div>
      </div>

      {t < 0.01 && <div className="hint">Click the vehicle to inspect the battery · drag to rotate · scroll to zoom</div>}
      {hover && t > 0.6 && <div className="inspect">{hover}</div>}

      {/* LEFT */}
      <div className="card" style={{ left: 20, top: 88, width: 300, ...panel }}>
        <h2>Pack health <small>↗</small></h2>
        <div style={{ display: 'flex', justifyContent: 'center' }}><Gauge value={online ? soc : 78} /></div>
        <div className="lbl" style={{ textAlign: 'center', margin: '4px 0 12px' }}>{online ? 'State of charge · estimated from cell voltage' : 'State of charge · SOH 96%'}</div>
        <div className="pills">
          {online ? (
            <>
              <span className="pill">{(vAvg * 3).toFixed(2)} V</span>
              <span className="pill">{hasLive && last.packOn === 0 ? 'Pack cut' : 'Pack on'}</span>
              <span className="pill">8 modules · 3 live</span>
            </>
          ) : (
            <>
              <span className="pill">812 V</span>
              <span className="pill">−42 A</span>
              <span className="pill">8 modules · 3 live</span>
            </>
          )}
        </div>
      </div>

      <div className="card" style={{ left: 20, top: 367, width: 300, ...panel }}>
        <h2>System status <small>↗</small></h2>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', flexWrap: 'wrap', gap: 8, marginBottom: 10 }}>
          <div className="big" style={{ color: statusColor, fontSize: statusWord.length > 8 ? 32 : undefined }}>{statusWord}</div>
          <span className="pill" title={fanMissing ? 'The ESP32 switched the fan on but the microphone cannot hear it' : undefined} style={{ background: fanMissing ? '#d59a5544' : fanOn ? '#d59a5522' : '#2a2b26', color: fanOn ? C.amber : C.ivory2, whiteSpace: 'nowrap' }}>{fanMissing && '⚠ '}{fanLabel}</span>
        </div>
        <div className="row"><span>Contactors</span><b>{contactorsOpen ? 'Open (isolated)' : 'Closed'}</b></div>
        <div className="row"><span>Hottest cell</span><b>M{hotI + 1} · Cell {cellOf(hotI)}</b></div>
        <div className="row"><span>AI diagnosis</span><b>{diagnosis}</b></div>
        <div className="row"><span>Report</span><b style={{ color: C.olive2, cursor: lastEv ? 'pointer' : undefined }} onClick={() => openEvent(lastEv?.id)}>{reportRow}</b></div>
        {online && store.consistency && <div className="row"><span>Consistency</span><b style={{ color: consColor(store.consistency) }}>{store.consistency}</b></div>}
      </div>

      {/* RIGHT: Modules / Cell / Report */}
      <div className="card rightcard" style={{ right: 20, top: 88, width: 330, ...panel }}>
        <div className="tabs">
          {(['modules', 'cell', 'report'] as const).map((k) => (
            <button key={k} className={rightTab === k ? 'on' : ''} onClick={() => setRightTab(k)}>
              {k === 'modules' ? 'Modules' : k === 'cell' ? 'Cell' : 'Report'}
              {k === 'report' && lastEv?.status === 'generating' ? ' ·' : ''}
            </button>
          ))}
        </div>
        <div className="rightbody">
          {rightTab === 'modules' && (
            <>
              <div className="lbl" style={{ marginBottom: 6 }}>Module temperatures · click a live module</div>
              {live.temps.map((T, i) => {
                const isLive = LIVE_MODULES.includes(i)
                const noData = online && !hasLive
                const l = levelOf(T)
                return (
                  <div key={i} className={'trow' + (isLive ? ' click' : ' na') + (live.selected === i ? ' sel' : '')} onClick={() => isLive && selectModule(i)}>
                    <span>M{i + 1} {isLive && <span className="lbl">Cell {cellOf(i)}</span>}</span>
                    <b>{isLive && !noData ? `${T.toFixed(1)}°` : '—'}</b>
                    <Ticks value={isLive && !noData ? T : null} />
                    <span className="lbl" style={{ textAlign: 'right', color: isLive && !noData && l !== 'NORMAL' ? levelColor(l) : undefined }}>
                      {isLive ? (noData ? 'no data' : l === 'NORMAL' ? 'Normal' : l.charAt(0) + l.slice(1).toLowerCase()) : 'no sensor'}
                    </span>
                  </div>
                )
              })}
            </>
          )}
          {rightTab === 'cell' && (online ? <CellCard /> : <div className="lbl">Cell parameters need the backend (live ESP32 or backend simulator). Start start_live.bat or start_demo.bat.</div>)}
          {rightTab === 'report' && <ReportCard />}
        </div>
      </div>

      <div className="card" style={{ right: 20, top: 512, width: 330, ...panel }}>
        <h2>Alerts <small>↗</small></h2>
        <div className="tabs">
          {(['all', 'warning', 'critical'] as const).map((k) => (
            <button key={k} className={tab === k ? 'on' : ''} onClick={() => setTab(k)}>{k.charAt(0).toUpperCase() + k.slice(1)}</button>
          ))}
        </div>
        {shown.length === 0 && <div className="al"><span className="lbl">—</span><span className="lbl">No {tab} alerts</span><span /></div>}
        {shown.map((a) => (
          <div key={a.key} className={'al' + (a.eventId != null ? ' click' : '')} onClick={() => openEvent(a.eventId)}>
            <span className="lbl">{a.time}</span>
            <span>{a.msg}</span>
            <span style={{ color: tagColor(a.lvl), fontWeight: 600 }}>{a.tag}</span>
          </div>
        ))}
      </div>

      {/* BOTTOM: Overview / Log */}
      <div className={'card bottom' + (bottomTab === 'log' ? ' tall' : '')} style={panel}>
        <div className="tabs vtabs">
          <button className={bottomTab === 'overview' ? 'on' : ''} onClick={() => setBottomTab('overview')}>Overview</button>
          <button className={bottomTab === 'log' ? 'on' : ''} onClick={() => setBottomTab('log')}>Log</button>
        </div>
        {bottomTab === 'log' ? (
          <LogCard />
        ) : (
          <>
            <div style={{ minWidth: 150 }}>
              <div className="lbl">Hottest cell</div>
              <div className="big" style={{ margin: '8px 0 6px' }}>
                {maxT.toFixed(1)}
                <span style={{ fontSize: 20, color: C.muted }}> °C</span>
              </div>
              <span className="pill" style={{ background: rate >= 2 ? '#d59a5522' : '#2a2b26', color: rate >= 2 ? C.amber : C.ivory2 }}>
                {rate >= 0 ? '+' : ''}{rate.toFixed(1)} °C/min
              </span>
            </div>
            <div style={{ flex: 1, display: 'flex', flexDirection: 'column', minWidth: 0 }}>
              <div className="lbl">Temperature history · last 5 min</div>
              <History data={hist} />
            </div>
            <div className="sec">
              <div className="lbl">Swelling M6 · hiss pack</div>
              <div className="mid"><span style={{ color: swellColor(live.swell) }}>{live.swell.toFixed(0)}%</span> · {live.hiss.toFixed(0)} s</div>
              <div className="lbl">Flex (cell 2) + INMP441 mic</div>
            </div>
            <div className="sec">
              <div className="lbl">Cell voltage</div>
              <div className="volts">
                {live.volts.map((v, i) => (
                  <span key={i} style={{ color: 3.7 - v >= 0.15 ? C.amber : undefined }}>
                    {v.toFixed(2)}{i < 2 ? ' · ' : ' V'}
                  </span>
                ))}
              </div>
              <div className="lbl">M5 · M6 · M7</div>
            </div>
          </>
        )}
      </div>
    </div>
  )
}
