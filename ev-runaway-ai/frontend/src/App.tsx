import { Canvas } from '@react-three/fiber'
import { Suspense, useEffect, useRef, useState } from 'react'
import { anim, fixedShot, initialScenario, phases } from './anim'
import { CAMS } from './scene/CameraRig'
import { Battery } from './scene/Battery'
import { CameraRig } from './scene/CameraRig'
import { Studio } from './scene/Studio'
import { Truck } from './scene/Truck'
import { live, liveMax, targetExtras, targetTemps, type Scenario } from './sim'
import { Dashboard } from './ui/Dashboard'
import { scenarioOfSource, setBackendScenario, startBackend, store, useStore } from './backend'

export default function App() {
  const [scenario, setScenario] = useState<Scenario>(initialScenario)
  const [, setTick] = useState(0)
  const [ui, setUi] = useState({ t: anim.t, dash: phases(anim.t).dash })

  useEffect(() => startBackend(), [])
  useStore()
  // ?scenario=... in the URL forces the built-in simulator (repeatable screenshots)
  const online = store.reachable && !new URLSearchParams(location.search).has('scenario')
  const prevScenario = useRef(scenario)

  // show which fault the backend simulator is running (e.g. after a page reload)
  const srcScenario = online ? scenarioOfSource(store.connection.source) : null
  useEffect(() => {
    if (srcScenario && srcScenario !== scenario) {
      prevScenario.current = srcScenario as Scenario
      setScenario(srcScenario as Scenario)
    }
  }, [srcScenario])

  // backend simulator mode: the scenario pills switch the backend's simulated fault
  useEffect(() => {
    if (prevScenario.current === scenario) return // only when the user clicks a pill
    prevScenario.current = scenario
    if (online && store.connection.state === 'simulator') setBackendScenario(scenario)
  }, [scenario, online])

  // fallback: built-in fake data, 1 Hz, only while the backend is not reachable
  useEffect(() => {
    if (online) return
    const target = targetTemps(scenario)
    const ex = targetExtras(scenario)
    if (fixedShot && !online) {
      live.temps = target.slice()
      live.volts = ex.volts.slice()
      live.swell = ex.swell
      live.hiss = ex.hiss
      const peak = liveMax()
      live.history = Array.from({ length: 70 }, (_, i) => 26 + (peak - 26) * Math.pow(i / 69, 2.2) + Math.sin(i * 1.7) * 0.6)
      setTick((x) => x + 1)
      return
    }
    const id = setInterval(() => {
      live.temps = live.temps.map((T, i) => T + (target[i] - T) * 0.18 + (Math.random() - 0.5) * 0.25)
      live.volts = live.volts.map((v, i) => v + (ex.volts[i] - v) * 0.3 + (Math.random() - 0.5) * 0.004)
      live.swell += (ex.swell - live.swell) * 0.3
      live.hiss = ex.hiss > 0 ? live.hiss + 1 : 0
      live.history = [...live.history, liveMax()].slice(-90)
      setTick((x) => x + 1)
    }, 1000)
    return () => clearInterval(id)
  }, [scenario, online])

  // mirror the 3D timeline into React for the overlay
  useEffect(() => {
    let raf = 0
    const loop = () => {
      const d = phases(anim.t).dash
      setUi((u) => (Math.abs(u.t - anim.t) > 0.005 || Math.abs(u.dash - d) > 0.01 ? { t: anim.t, dash: d } : u))
      raf = requestAnimationFrame(loop)
    }
    loop()
    return () => cancelAnimationFrame(raf)
  }, [])

  return (
    <div className="app">
      <Canvas shadows dpr={[1, 2]} camera={{ fov: 32, near: 0.05, far: 80, position: CAMS.vehicle.pos.toArray() }} gl={{ antialias: true, preserveDrawingBuffer: true }}>
        <Suspense fallback={null}>
          <Studio />
          <Truck onSelect={() => anim.t < 0.01 && (anim.target = 1)} />
          <Battery />
          <CameraRig />
        </Suspense>
      </Canvas>
      <Dashboard t={ui.t} dash={ui.dash} scenario={scenario} setScenario={setScenario} onBack={() => (anim.target = 0)} online={online} />
    </div>
  )
}
