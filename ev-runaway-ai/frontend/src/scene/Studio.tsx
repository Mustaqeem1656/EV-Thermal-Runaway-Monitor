import { ContactShadows, Environment, Grid, Lightformer, MeshReflectorMaterial } from '@react-three/drei'

// SPEC section 1 + 8: dark industrial studio, reflective black floor with subtle grid,
// large softbox key light above, blue rim light behind/beside, amber under the battery (in Battery.tsx)
export function Studio() {
  return (
    <>
      <color attach="background" args={['#121311']} />
      <fog attach="fog" args={['#121311', 9, 26]} />

      <Environment resolution={256} frames={1}>
        {/* key: large softbox above the vehicle */}
        <Lightformer form="rect" intensity={6} color="#ffffff" position={[0, 6, 0]} rotation-x={Math.PI / 2} scale={[12, 5, 1]} />
        <Lightformer form="rect" intensity={2.2} color="#ffffff" position={[-6, 2.5, 6]} rotation-y={-Math.PI / 4} scale={[6, 3, 1]} />
        <Lightformer form="rect" intensity={1.2} color="#ffffff" position={[0, 1, 8]} scale={[10, 1.5, 1]} />
        {/* blue rim strips behind and beside */}
        <Lightformer form="rect" intensity={2.2} color="#b4b48a" position={[0, 2, -7]} scale={[14, 1.2, 1]} />
        <Lightformer form="rect" intensity={1.6} color="#8e8f67" position={[7, 1.5, 0]} rotation-y={-Math.PI / 2} scale={[10, 1, 1]} />
        <Lightformer form="rect" intensity={0.8} color="#efe9dc" position={[-7, 2, 3]} rotation-y={Math.PI / 2} scale={[6, 2, 1]} />
      </Environment>

      <ambientLight intensity={0.08} />
      <directionalLight position={[-3, 8, 4]} intensity={2.2} castShadow shadow-mapSize={[2048, 2048]} />
      <spotLight position={[0, 2.5, -6]} angle={0.6} penumbra={1} intensity={22} color="#b4b48a" />
      <spotLight position={[6, 2, 2]} angle={0.5} penumbra={1} intensity={14} color="#8e8f67" />

      {/* reflective black floor */}
      <mesh rotation-x={-Math.PI / 2} position={[0, 0, 0]} receiveShadow>
        <planeGeometry args={[60, 60]} />
        <MeshReflectorMaterial
          blur={[300, 80]}
          resolution={1024}
          mixBlur={1}
          mixStrength={18}
          roughness={0.85}
          depthScale={1.1}
          minDepthThreshold={0.4}
          maxDepthThreshold={1.4}
          color="#0b0b0a"
          metalness={0.6}
          mirror={0.5}
        />
      </mesh>
      {/* subtle illuminated grid */}
      <Grid
        position={[0, 0.002, 0]}
        args={[40, 40]}
        cellSize={0.5}
        cellThickness={0.6}
        cellColor="#262722"
        sectionSize={2.5}
        sectionThickness={1}
        sectionColor="#4a4b3a"
        fadeDistance={22}
        fadeStrength={1.4}
        infiniteGrid
      />
      <ContactShadows position={[0, 0.004, 0]} opacity={0.65} scale={10} blur={2.4} far={2} />
    </>
  )
}
