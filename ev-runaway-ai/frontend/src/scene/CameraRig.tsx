import { OrbitControls } from '@react-three/drei'
import { useFrame, useThree } from '@react-three/fiber'
import { useRef } from 'react'
import * as THREE from 'three'
import type { OrbitControls as OC } from 'three-stdlib'
import { anim, phases, ss } from '../anim'

// SPEC section 9: three camera positions, smooth eased transitions
export const CAMS = {
  vehicle: { pos: new THREE.Vector3(-6.2, 2.05, 5.0), target: new THREE.Vector3(0, 0.85, 0) }, // 3/4 front
  underbody: { pos: new THREE.Vector3(-0.9, 0.34, 4.9), target: new THREE.Vector3(-0.1, 0.42, 0) }, // low angle under cabin
  battery: { pos: new THREE.Vector3(-2.05, 1.75, 2.15), target: new THREE.Vector3(0.0, 0.12, 0.05) }, // close-up of modules
}

const path = (t: number, pos: THREE.Vector3, tgt: THREE.Vector3) => {
  const ph = phases(t)
  pos.copy(CAMS.vehicle.pos).lerp(CAMS.underbody.pos, ph.camUnder).lerp(CAMS.battery.pos, ph.camBattery)
  tgt.copy(CAMS.vehicle.target).lerp(CAMS.underbody.target, ph.camUnder).lerp(CAMS.battery.target, ph.camBattery)
}

const p = new THREE.Vector3()
const t = new THREE.Vector3()

// When the reveal is resting (start or end), the user can rotate and zoom freely.
// When it plays, the camera blends from wherever the user left it onto the scripted path.
export function CameraRig() {
  const { camera } = useThree()
  const controls = useRef<OC>(null!)
  const move = useRef({ init: false, moving: false, t0: 0, fromPos: new THREE.Vector3(), fromTgt: new THREE.Vector3() })

  useFrame((_, dt) => {
    const c = controls.current
    if (!c) return
    const m = move.current
    const idle = anim.t === anim.target

    if (!idle && !m.moving) {
      // a transition just started: remember the user's camera
      m.moving = true
      m.t0 = anim.t
      m.fromPos.copy(camera.position)
      m.fromTgt.copy(c.target)
      c.enabled = false
    }

    if (!idle) {
      const step = dt / anim.duration
      if (anim.t < anim.target) anim.t = Math.min(anim.target, anim.t + step)
      else anim.t = Math.max(anim.target, anim.t - step * 1.3)
      path(anim.t, p, t)
      const w = ss(0, 0.14, Math.abs(anim.t - m.t0)) // blend user view -> scripted path
      camera.position.copy(m.fromPos).lerp(p, w)
      c.target.copy(m.fromTgt).lerp(t, w)
      camera.lookAt(c.target)
      return
    }

    if (m.moving || !m.init) {
      // just arrived (or first frame): hand control back to the user
      path(anim.t, p, t)
      if (!m.init) camera.position.copy(p)
      m.init = true
      m.moving = false
      c.target.copy(t)
      c.enabled = true
      c.update()
    }
  })

  return (
    <OrbitControls
      ref={controls}
      makeDefault
      enableDamping
      dampingFactor={0.08}
      enablePan
      minDistance={0.8}
      maxDistance={14}
      maxPolarAngle={Math.PI / 2 - 0.04}
      rotateSpeed={0.7}
      zoomSpeed={0.9}
    />
  )
}
