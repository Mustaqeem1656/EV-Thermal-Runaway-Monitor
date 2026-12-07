import { useGLTF } from '@react-three/drei'
import { useFrame } from '@react-three/fiber'
import { useMemo } from 'react'
import * as THREE from 'three'
import { anim, phases } from '../anim'

// Sketchfab model units -> metres. Model is 337 units long; real Cybertruck is 5.68 m.
export const S = 5.68 / 337
export const GROUND_Y = -73 // tyre bottom in model units
export const CENTER_X = 10 // model x-centre in model units (front of the truck is -X)

type Role = 'body' | 'glass' | 'tyre' | 'lightW' | 'lightR' | 'lightO' | 'interior' | 'other'

function roleOf(matName: string): Role {
  if (matName === 'Bodyl') return 'body'
  if (matName === 'Glass' || matName === 'Glass_3') return 'glass'
  if (matName === 'Tire') return 'tyre'
  if (matName === 'Light_W' || matName === 'Light_B') return 'lightW'
  if (matName === 'Light_R') return 'lightR'
  if (matName === 'Light_O') return 'lightO'
  if (matName === 'In' || matName === 'material') return 'interior'
  return 'other'
}


export function Truck({ onSelect }: { onSelect: () => void }) {
  const { scene } = useGLTF('/models/cybertruck.glb')

  const parts = useMemo(() => {
    // build once per scene (React dev mode runs this twice; both runs must share the same materials)
    if (scene.userData.parts) return scene.userData.parts as typeof list
    const list: { mat: THREE.MeshPhysicalMaterial; role: Role; baseColor: THREE.Color; baseEm: THREE.Color; baseEmI: number; baseOpacity: number }[] = []
    const cache = new Map<THREE.Material, THREE.MeshPhysicalMaterial>()
    scene.traverse((o) => {
      const m = o as THREE.Mesh
      if (!m.isMesh) return
      m.castShadow = true
      const src = m.material as THREE.MeshStandardMaterial
      if (cache.has(src)) {
        m.material = cache.get(src)!
        return
      }
      const role = roleOf(src.name)
      const mat = new THREE.MeshPhysicalMaterial({
        name: src.name,
        map: src.map,
        normalMap: src.normalMap,
        roughnessMap: src.roughnessMap,
        metalnessMap: src.metalnessMap,
        aoMap: src.aoMap,
        emissiveMap: src.emissiveMap,
        side: src.side,
      })
      // SPEC section 2: vehicle appearance
      switch (role) {
        case 'body': // brushed stainless steel, realistic, not over-glossy
          mat.color.set('#ffffff')
          mat.metalness = 0.6
          mat.roughness = 0.36
          mat.envMapIntensity = 1.8
          break
        case 'glass': // dark smoked glass
          mat.map = null
          mat.color.set('#0c1216')
          mat.metalness = 0.4
          mat.roughness = 0.04
          mat.transparent = true
          mat.opacity = 0.82
          mat.envMapIntensity = 1.6
          break
        case 'tyre': // matte black rubber, graphite wheels (from texture)
          mat.color.set('#9a9da2')
          mat.metalness = 0.35
          mat.roughness = 0.78
          break
        case 'lightW': // cool-white emissive headlights
          mat.color.set('#ffffff')
          mat.emissive.set('#e6f4ff')
          mat.emissiveIntensity = 4
          break
        case 'lightR':
          mat.emissive.set('#ff2a2a')
          mat.emissiveIntensity = 2.5
          break
        case 'lightO':
          mat.emissive.set('#ff9d36')
          mat.emissiveIntensity = 2.5
          break
        case 'interior':
          mat.color.set('#5a5f66')
          mat.roughness = 0.8
          mat.metalness = 0.1
          break
        default:
          mat.color.copy(src.color)
          mat.metalness = src.metalness
          mat.roughness = src.roughness
      }
      cache.set(src, mat)
      m.material = mat
      list.push({ mat, role, baseColor: mat.color.clone(), baseEm: mat.emissive.clone(), baseEmI: mat.emissiveIntensity, baseOpacity: mat.opacity })
    })
    scene.userData.parts = list
    return list
  }, [scene])

  // SPEC section 3: glass X-ray of the Cybertruck silhouette.
  // Each part gets a glass "shell": a fresnel shader (clear in the middle, glowing
  // cyan at the silhouette) plus crisp edge lines tracing the panels.
  const glass = useMemo(() => {
    if (scene.userData.glass) return scene.userData.glass as { uK: { value: number }; edgeMat: THREE.LineBasicMaterial }
    const uK = { value: 0 }
    const mk = (strength: number) =>
      new THREE.ShaderMaterial({
        uniforms: { uK, uStrength: { value: strength }, uRim: { value: new THREE.Color('#efe9dc') }, uBody: { value: new THREE.Color('#c9c4b0') } },
        vertexShader: `
          varying vec3 vN; varying vec3 vV;
          void main(){
            vec4 mv = modelViewMatrix * vec4(position,1.0);
            vN = normalize(normalMatrix * normal); vV = normalize(-mv.xyz);
            gl_Position = projectionMatrix * mv;
          }`,
        fragmentShader: `
          uniform float uK; uniform float uStrength; uniform vec3 uRim; uniform vec3 uBody;
          varying vec3 vN; varying vec3 vV;
          void main(){
            float f = pow(1.0 - abs(dot(normalize(vN), normalize(vV))), 2.2);
            vec3 col = mix(uBody * 0.12, uRim * 1.15, f);
            float a = (0.03 + 0.5 * f) * uK * uStrength;
            gl_FragColor = vec4(col, a);
          }`,
        transparent: true,
        depthWrite: false,
        side: THREE.DoubleSide,
        blending: THREE.AdditiveBlending,
      })
    const shellMat = { body: mk(1), glass: mk(0.8), lights: mk(0.6), interior: mk(0.35), tyre: mk(0.6) }
    const edgeMat = new THREE.LineBasicMaterial({ color: '#d9d2bf', transparent: true, opacity: 0, depthWrite: false, blending: THREE.AdditiveBlending })
    const noRay = () => {}
    const meshes: THREE.Mesh[] = []
    scene.traverse((o) => (o as THREE.Mesh).isMesh && !o.userData.xray && meshes.push(o as THREE.Mesh))
    for (const m of meshes) {
      const role = roleOf((m.material as THREE.Material).name)
      const key = role === 'body' || role === 'other' ? 'body' : role === 'glass' ? 'glass' : role === 'tyre' ? 'tyre' : role === 'interior' ? 'interior' : 'lights'
      const shell = new THREE.Mesh(m.geometry, shellMat[key])
      shell.userData.xray = true
      shell.raycast = noRay
      shell.renderOrder = 5
      shell.visible = false
      m.add(shell)
      if (key === 'body' || key === 'glass' || key === 'lights') {
        const edges = new THREE.LineSegments(new THREE.EdgesGeometry(m.geometry, 28), edgeMat)
        edges.userData.xray = true
        edges.raycast = noRay
        edges.renderOrder = 6
        edges.visible = false
        m.add(edges)
      }
    }
    scene.userData.glass = { uK, edgeMat }
    return scene.userData.glass
  }, [scene])

  useFrame(() => {
    const k = phases(anim.t).xray
    glass.uK.value = k
    glass.edgeMat.opacity = 0.6 * k
    scene.traverse((o) => {
      if (o.userData.xray) o.visible = k > 0.001
    })
    for (const p of parts) {
      const { mat, role } = p
      // original surfaces dissolve away; tyres/axles stay faintly solid (visible chassis)
      const keep = role === 'tyre' ? 0.32 : 0
      mat.opacity = THREE.MathUtils.lerp(p.baseOpacity, keep, k)
      mat.transparent = k > 0.001 || p.baseOpacity < 1
      mat.depthWrite = k < 0.3
      mat.visible = mat.opacity > 0.01
      if (role === 'tyre' || role === 'other') mat.color.copy(p.baseColor).multiplyScalar(1 - 0.45 * k) // dimmed
      mat.needsUpdate = mat.transparent !== (mat as any)._wasT
      ;(mat as any)._wasT = mat.transparent
    }
  })

  return (
    <group
      scale={S}
      position={[-CENTER_X * S, -GROUND_Y * S, 0]}
      onClick={(e) => {
        e.stopPropagation()
        if (e.delta < 5) onSelect() // ignore clicks that were really a drag-to-rotate
      }}
      onPointerOver={() => (document.body.style.cursor = anim.t < 0.01 ? 'pointer' : 'default')}
      onPointerOut={() => (document.body.style.cursor = 'default')}
    >
      <primitive object={scene} />
    </group>
  )
}

useGLTF.preload('/models/cybertruck.glb')
