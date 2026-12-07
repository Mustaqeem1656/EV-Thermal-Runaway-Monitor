import { Html, useGLTF } from '@react-three/drei'
import { useFrame } from '@react-three/fiber'
import { useLayoutEffect, useMemo, useRef } from 'react'
import * as THREE from 'three'
import { anim, phases } from '../anim'
import { setHover } from '../hover'
import { LIVE_MODULES, live, MODULE_COUNT, thermalColor } from '../sim'
import { selectModule } from '../backend'

// Pack placement under the passenger cabin, between the axles (metres)
export const PACK_POS = new THREE.Vector3(-0.125, 0.43, 0)
export const PACK_DROP = 0.24 // SPEC 6.5: separates slightly from the chassis

// Your downloaded GLB is 1.90 x 0.32 x 1.05; fitted to the truck floor
const SHELL_SCALE: [number, number, number] = [1.05, 0.57, 1.54]
const INTERNAL_SCALE: [number, number, number] = [1.1, 1, 1.1]

// Module layout: 4 along the truck (x) x 2 across (z). Index = row*4 + col.
const MOD = { w: 0.31, d: 0.56, h: 0.085, xs: [-0.42, -0.08, 0.26, 0.6], zs: [-0.31, 0.31], y: -0.01 }
export const moduleCenter = (i: number) =>
  new THREE.Vector3(MOD.xs[i % 4], MOD.y, MOD.zs[Math.floor(i / 4)])

// ---------- shared materials (SPEC section 4) ----------
function useMaterials() {
  return useMemo(() => {
    const flowCanvas = document.createElement('canvas')
    flowCanvas.width = 128
    flowCanvas.height = 8
    const g = flowCanvas.getContext('2d')!
    const grad = g.createLinearGradient(0, 0, 128, 0)
    grad.addColorStop(0, '#2f4a52')
    grad.addColorStop(0.45, '#7fa7b0')
    grad.addColorStop(0.55, '#dfeae6')
    grad.addColorStop(1, '#2f4a52')
    g.fillStyle = grad
    g.fillRect(0, 0, 128, 8)
    const flowTex = new THREE.CanvasTexture(flowCanvas)
    flowTex.wrapS = flowTex.wrapT = THREE.RepeatWrapping
    flowTex.repeat.set(10, 1)
    flowTex.colorSpace = THREE.SRGBColorSpace

    const m = {
      aluminium: new THREE.MeshStandardMaterial({ color: '#c9ced4', metalness: 0.95, roughness: 0.28 }),
      graphite: new THREE.MeshStandardMaterial({ color: '#2b3036', metalness: 0.8, roughness: 0.4 }),
      plate: new THREE.MeshStandardMaterial({ color: '#d9dde2', metalness: 1, roughness: 0.22 }),
      hv: new THREE.MeshStandardMaterial({ color: '#d5813f', metalness: 0.1, roughness: 0.45, emissive: '#c8702e', emissiveIntensity: 0.2 }),
      hvConn: new THREE.MeshStandardMaterial({ color: '#d98a4a', metalness: 0.3, roughness: 0.4 }),
      coolant: new THREE.MeshStandardMaterial({ color: '#5f8a94', metalness: 0.2, roughness: 0.25, map: flowTex, emissive: '#7fa7b0', emissiveMap: flowTex, emissiveIntensity: 0.9 }),
      busbar: new THREE.MeshStandardMaterial({ color: '#d08a5a', metalness: 1, roughness: 0.3 }),
      pcb: new THREE.MeshStandardMaterial({ color: '#0f3d2c', metalness: 0.2, roughness: 0.6 }),
      chip: new THREE.MeshStandardMaterial({ color: '#111316', metalness: 0.3, roughness: 0.5 }),
      pin: new THREE.MeshStandardMaterial({ color: '#e8e2c8', metalness: 0.6, roughness: 0.4 }),
      insulation: new THREE.MeshStandardMaterial({ color: '#3a3f45', metalness: 0.0, roughness: 0.95 }),
      sensor: new THREE.MeshStandardMaterial({ color: '#15181c', metalness: 0.4, roughness: 0.5 }),
      wire: new THREE.MeshStandardMaterial({ color: '#202428', metalness: 0.1, roughness: 0.7 }),
    }
    return { m, flowTex }
  }, [])
}

const tube = (pts: [number, number, number][], r: number, seg = 64) =>
  new THREE.TubeGeometry(new THREE.CatmullRomCurve3(pts.map((p) => new THREE.Vector3(...p)), false, 'catmullrom', 0.2), seg, r, 10, false)

// ---------- one battery module: aluminium housing + individual cells ----------
function Module({ index, cellMat, m }: { index: number; cellMat: THREE.MeshStandardMaterial; m: Record<string, THREE.MeshStandardMaterial> }) {
  const c = moduleCenter(index)
  const cellsRef = useRef<THREE.InstancedMesh>(null!)
  const nx = 5, nz = 9, pitch = 0.058, r = 0.024, h = 0.07
  useLayoutEffect(() => {
    const d = new THREE.Object3D()
    let k = 0
    for (let a = 0; a < nx; a++)
      for (let b = 0; b < nz; b++) {
        d.position.set((a - (nx - 1) / 2) * pitch, 0, (b - (nz - 1) / 2) * pitch)
        d.updateMatrix()
        cellsRef.current.setMatrixAt(k++, d.matrix)
      }
    cellsRef.current.instanceMatrix.needsUpdate = true
    cellsRef.current.computeBoundingSphere()
  }, [])
  const name = `Battery module M${index + 1} (${nx * nz} cells)`
  return (
    <group position={c} onPointerOver={(e) => (e.stopPropagation(), setHover(name))} onPointerOut={() => setHover(null)} onClick={(e) => { if (LIVE_MODULES.includes(index)) { e.stopPropagation(); selectModule(index) } }}>
      <instancedMesh ref={cellsRef} args={[undefined, undefined, nx * nz]} material={cellMat}>
        <cylinderGeometry args={[r, r, h, 18]} />
      </instancedMesh>
      {/* housing: side plates and end plates */}
      {[-1, 1].map((s) => (
        <mesh key={'s' + s} position={[0, 0, s * (MOD.d / 2)]} userData={{ part: 'housing' }}>
          <boxGeometry args={[MOD.w, MOD.h, 0.008]} />
          <primitive object={m.aluminium} attach="material" />
        </mesh>
      ))}
      {[-1, 1].map((s) => (
        <mesh key={'e' + s} position={[s * (MOD.w / 2), 0, 0]}>
          <boxGeometry args={[0.008, MOD.h, MOD.d]} />
          <primitive object={m.graphite} attach="material" />
        </mesh>
      ))}
    </group>
  )
}

export function Battery() {
  const { scene } = useGLTF('/models/ev_battery_shell.glb')
  const mats = useMaterials()
  const { m, flowTex } = mats
  const pack = useRef<THREE.Group>(null!)
  const internals = useRef<THREE.Group>(null!)
  const faultRing = useRef<THREE.Mesh>(null!)
  const labelRefs = useRef<(HTMLDivElement | null)[]>([])
  const faultLabel = useRef<HTMLDivElement>(null!)
  const outlineRefs = useRef<(THREE.LineSegments | null)[]>([])

  // Your GLB = enclosure + structural tray (graphite / aluminium look)
  const shell = useMemo(() => {
    const s = scene.clone(true)
    const mats: THREE.MeshStandardMaterial[] = []
    s.traverse((o) => {
      const mesh = o as THREE.Mesh
      if (!mesh.isMesh) return
      const src = mesh.material as THREE.MeshStandardMaterial
      const mm = src.clone()
      mm.color.set('#8d949c') // darkens the painted texture toward graphite
      mm.metalness = 0.85
      mm.roughness = 0.42
      mm.emissive = new THREE.Color('#d59a55')
      mesh.material = mm
      mesh.castShadow = true
      mats.push(mm)
    })
    return { s, mats }
  }, [scene])

  const cellMats = useMemo(
    () => Array.from({ length: MODULE_COUNT }, () => new THREE.MeshStandardMaterial({ color: '#0b3d91', metalness: 0.55, roughness: 0.35, emissive: '#0b3d91', emissiveIntensity: 0.35 })),
    [],
  )

  // geometry for pipes and cables
  const geo = useMemo(() => {
    const y = 0.045
    return {
      // coolant manifold: inlet front-left, runs along both long sides, outlet front-right
      coolantL: tube([[-1.0, 0.02, -0.12], [-0.82, 0.02, -0.12], [-0.74, 0.02, -0.66], [0.82, 0.02, -0.66], [0.84, 0.02, -0.05]], 0.016, 160),
      coolantR: tube([[0.84, 0.02, 0.05], [0.82, 0.02, 0.66], [-0.74, 0.02, 0.66], [-0.82, 0.02, 0.12], [-1.0, 0.02, 0.12]], 0.016, 160),
      // cooling channels on each plate (thin tubes between cell rows, visible under the gaps)
      channels: [-0.31, 0.31].flatMap((z) => [-0.2, 0, 0.2].map((dz) => tube([[-0.6, -0.052, z + dz], [0.78, -0.052, z + dz]], 0.006, 40))),
      // HV cables: BMS junction -> along centre spine -> rear loop, plus/minus
      hvA: tube([[-0.86, y, -0.035], [-0.7, y, -0.035], [-0.6, y + 0.01, -0.03], [0.7, y + 0.01, -0.03], [0.78, y, -0.12], [0.78, y, -0.4]], 0.011, 140),
      hvB: tube([[-0.86, y, 0.035], [-0.7, y, 0.035], [-0.6, y + 0.01, 0.03], [0.7, y + 0.01, 0.03], [0.78, y, 0.12], [0.78, y, 0.4]], 0.011, 140),
      hvOut: tube([[-0.86, y, 0], [-0.95, y, 0], [-1.02, 0.0, 0]], 0.016, 30),
    }
  }, [])

  const allInternalMats = useMemo(() => {
    const set = new Set<THREE.Material>([...Object.values(m), ...cellMats])
    return [...set] as THREE.MeshStandardMaterial[]
  }, [m, cellMats])

  useFrame((state, dt) => {
    const p = phases(anim.t)
    // 5. pack separates from chassis
    pack.current.position.set(PACK_POS.x, PACK_POS.y - PACK_DROP * p.drop, PACK_POS.z)
    // 3. battery highlighted amber during x-ray; 6. enclosure fades away
    for (const mm of shell.mats) {
      mm.emissiveIntensity = 0.12 * p.xray * (1 - p.enclosure)
      mm.transparent = p.enclosure > 0.001
      mm.opacity = 1 - 0.9 * p.enclosure
      mm.depthWrite = p.enclosure < 0.5
    }
    // 7. internals become visible
    internals.current.visible = p.internals > 0.001
    for (const mm of allInternalMats) {
      mm.transparent = p.internals < 0.999
      mm.opacity = p.internals
    }
    // animated coolant flow
    flowTex.offset.x -= dt * 0.6
    // thermal colours per module (SPEC 7)
    const t = state.clock.elapsedTime
    let maxI = 0
    maxI = LIVE_MODULES[0]
    live.temps.forEach((T, i) => {
      const isLive = LIVE_MODULES.includes(i)
      if (!isLive) {
        cellMats[i].color.set('#3d3e38'); cellMats[i].emissive.set('#000000'); cellMats[i].emissiveIntensity = 0
        const lab0 = labelRefs.current[i]; if (lab0) lab0.style.opacity = '0'
        const ol0 = outlineRefs.current[i]; if (ol0) ol0.visible = false
        return
      }
      if (T > live.temps[maxI]) maxI = i
      const col = new THREE.Color(thermalColor(T))
      cellMats[i].color.copy(col)
      cellMats[i].emissive.copy(col)
      cellMats[i].emissiveIntensity = 0.3 + (T >= 47 ? 0.4 + 0.3 * Math.sin(t * 6) : 0) + (live.selected === i ? 0.35 + 0.15 * Math.sin(t * 3) : 0)
      const lab = labelRefs.current[i]
      if (lab) {
        lab.textContent = `M${i + 1} · Cell ${i - 3}  ${T.toFixed(1)} °C`
        lab.style.borderColor = live.selected === i ? '#efe9dc' : thermalColor(T)
        lab.style.background = live.selected === i ? '#efe9dc' : ''
        lab.style.color = live.selected === i ? '#1a1b18' : ''
        lab.style.opacity = String(Math.min(p.internals, p.camBattery))
      }
      const ol = outlineRefs.current[i]
      if (ol) {
        const sel = live.selected === i
        ol.visible = (T >= 47 || sel) && p.internals > 0.5
        ;(ol.material as THREE.LineBasicMaterial).opacity = sel ? 0.75 + 0.25 * Math.sin(t * 3) : 0.5 + 0.5 * Math.sin(t * 6)
        ;(ol.material as THREE.LineBasicMaterial).color.set(sel ? '#efe9dc' : thermalColor(T))
      }
    })
    // fault location indicator on the hottest module
    const hot = live.temps[maxI]
    const showFault = hot >= 50 && p.camBattery > 0.5
    faultRing.current.visible = showFault
    if (showFault) {
      const c = moduleCenter(maxI)
      faultRing.current.position.set(c.x, 0.07, c.z)
      const s = 1 + 0.15 * Math.sin(t * 5)
      faultRing.current.scale.set(s, s, s)
      ;(faultRing.current.material as THREE.MeshBasicMaterial).color.set(hot >= 60 ? '#cf6150' : '#d59a55')
    }
    if (faultLabel.current) {
      faultLabel.current.style.display = showFault ? 'block' : 'none'
      faultLabel.current.textContent = `${hot >= 60 ? 'CRITICAL FAULT' : 'HOT MODULE'} · M${maxI + 1}`
      faultLabel.current.style.background = hot >= 60 ? '#FF4545' : '#FF9D36'
    }
    faultAnchor.current.position.set(moduleCenter(maxI).x, 0.2, moduleCenter(maxI).z)
  })
  const faultAnchor = useRef<THREE.Group>(null!)

  const hover = (name: string) => ({
    onPointerOver: (e: any) => (e.stopPropagation(), setHover(name)),
    onPointerOut: () => setHover(null),
  })

  return (
    <group ref={pack} position={PACK_POS}>
      {/* 1. Enclosure + structural tray = your downloaded GLB */}
      <group scale={SHELL_SCALE} {...hover('Battery enclosure and structural tray')}>
        <primitive object={shell.s} />
      </group>

      {/* amber battery lighting beneath the vehicle (SPEC 8) */}
      <pointLight position={[0, -0.38, 0]} color="#d59a55" intensity={0.9} distance={2.5} />

      <group ref={internals} scale={INTERNAL_SCALE}>
        {/* 3. modules with 2. individual cells */}
        {Array.from({ length: MODULE_COUNT }, (_, i) => (
          <Module key={i} index={i} cellMat={cellMats[i]} m={m} />
        ))}

        {/* abnormal-module highlight outlines */}
        {Array.from({ length: MODULE_COUNT }, (_, i) => {
          const c = moduleCenter(i)
          return (
            <lineSegments key={'ol' + i} ref={(el) => void (outlineRefs.current[i] = el)} position={c} visible={false}>
              <edgesGeometry args={[new THREE.BoxGeometry(MOD.w + 0.03, MOD.h + 0.03, MOD.d + 0.03)]} />
              <lineBasicMaterial transparent color="#FF4545" />
            </lineSegments>
          )
        })}

        {/* 6. cooling plates under each row + channels */}
        {MOD.zs.map((z) => (
          <mesh key={'pl' + z} position={[0.09, -0.06, z]} {...hover('Aluminium cooling plate')}>
            <boxGeometry args={[1.42, 0.012, 0.62]} />
            <primitive object={m.plate} attach="material" />
          </mesh>
        ))}
        {geo.channels.map((g, i) => (
          <mesh key={'ch' + i} geometry={g} material={m.coolant} {...hover('Coolant channel (cooling plate)')} />
        ))}

        {/* 7. coolant inlet / outlet pipes (animated flow) */}
        <mesh geometry={geo.coolantL} material={m.coolant} {...hover('Coolant inlet pipe → cold side')} />
        <mesh geometry={geo.coolantR} material={m.coolant} {...hover('Coolant outlet pipe ← warm side')} />

        {/* 8. high-voltage orange cables + connectors */}
        <mesh geometry={geo.hvA} material={m.hv} {...hover('HV cable (+)')} />
        <mesh geometry={geo.hvB} material={m.hv} {...hover('HV cable (−)')} />
        <mesh geometry={geo.hvOut} material={m.hv} {...hover('HV main output to drive unit')} />
        {[[-0.86, 0.045, 0], [0.78, 0.045, -0.4], [0.78, 0.045, 0.4], [-1.02, 0.0, 0]].map((p, i) => (
          <mesh key={'cn' + i} position={p as any} material={m.hvConn} {...hover('HV connector')}>
            <boxGeometry args={[0.05, 0.035, 0.05]} />
          </mesh>
        ))}

        {/* 4. busbars across module gaps */}
        {MOD.zs.flatMap((z) =>
          [0, 1, 2].flatMap((k) =>
            [-0.18, 0.18].map((dz) => (
              <mesh key={`bb${z}${k}${dz}`} position={[(MOD.xs[k] + MOD.xs[k + 1]) / 2, 0.038, z + dz]} material={m.busbar} {...hover('Busbar (module-to-module)')}>
                <boxGeometry args={[0.12, 0.006, 0.03]} />
              </mesh>
            )),
          ),
        )}

        {/* 5. BMS board at the front of the pack */}
        <group position={[-0.74, 0.0, 0]} {...hover('Battery Management System (BMS)')}>
          <mesh material={m.pcb}>
            <boxGeometry args={[0.13, 0.01, 0.46]} />
          </mesh>
          {[-0.16, -0.06, 0.05, 0.15].map((z, i) => (
            <mesh key={'ic' + i} position={[0.01, 0.011, z]} material={m.chip}>
              <boxGeometry args={[0.05, 0.012, 0.05]} />
            </mesh>
          ))}
          {[-0.2, 0.2].map((z) => (
            <mesh key={'hd' + z} position={[0.045, 0.014, z]} material={m.pin}>
              <boxGeometry args={[0.02, 0.018, 0.06]} />
            </mesh>
          ))}
          <mesh position={[-0.03, 0.012, 0.0]} material={m.graphite}>
            <boxGeometry args={[0.03, 0.014, 0.1]} />
          </mesh>
        </group>

        {/* 9. temperature sensors on each module + sense wiring to the BMS */}
        {Array.from({ length: MODULE_COUNT }, (_, i) => {
          const c = moduleCenter(i)
          return (
            <group key={'ts' + i}>
              <mesh position={[c.x - 0.1, 0.044, c.z]} material={m.sensor} {...hover(`Temperature sensor T${i + 1}`)}>
                <cylinderGeometry args={[0.014, 0.014, 0.01, 16]} />
              </mesh>
              <mesh geometry={tube([[c.x - 0.1, 0.05, c.z], [c.x - 0.16, 0.055, c.z * 0.9], [-0.6, 0.03, c.z * 0.5], [-0.7, 0.012, c.z * 0.35]], 0.003, 30)} material={m.wire} />
            </group>
          )
        })}

        {/* 10. structural cross-members, mounting brackets and insulation */}
        {[-0.25, 0.09, 0.43].map((x) => (
          <mesh key={'cm' + x} position={[x, -0.02, 0]} material={m.aluminium} {...hover('Structural cross-member')}>
            <boxGeometry args={[0.022, 0.06, 1.3]} />
          </mesh>
        ))}
        <mesh position={[0.09, -0.01, 0]} material={m.insulation} {...hover('Insulation barrier')}>
          <boxGeometry args={[1.42, 0.07, 0.012]} />
        </mesh>
        {MOD.xs.flatMap((x) =>
          [-0.62, 0.62].map((z) => (
            <mesh key={`mb${x}${z}`} position={[x, -0.03, z]} material={m.graphite} {...hover('Module mounting bracket')}>
              <boxGeometry args={[0.06, 0.05, 0.025]} />
            </mesh>
          )),
        )}

        {/* floating temperature labels (SPEC 7) */}
        {Array.from({ length: MODULE_COUNT }, (_, i) => {
          const c = moduleCenter(i)
          return (
            <Html key={'lb' + i} position={[c.x, 0.13, c.z]} center zIndexRange={[20, 0]}>
              <div className="temp-label" ref={(el) => void (labelRefs.current[i] = el)} />
            </Html>
          )
        })}

        {/* fault-location indicator */}
        <mesh ref={faultRing} rotation-x={-Math.PI / 2} visible={false}>
          <ringGeometry args={[0.2, 0.225, 48]} />
          <meshBasicMaterial color="#cf6150" transparent opacity={0.9} side={THREE.DoubleSide} />
        </mesh>
        <group ref={faultAnchor}>
          <Html center zIndexRange={[30, 0]}>
            <div className="fault-label" ref={faultLabel} style={{ display: 'none' }} />
          </Html>
        </group>
      </group>
    </group>
  )
}

useGLTF.preload('/models/ev_battery_shell.glb')
