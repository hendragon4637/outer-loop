import { Canvas, useFrame } from '@react-three/fiber';
import { OrbitControls, RoundedBox, Grid } from '@react-three/drei';
import { Suspense, useRef } from 'react';
import { Mesh, Group, Vector3 } from 'three';
import { STATIONS, type StationId } from './types';

type Props={selected:StationId|null; onSelect:(id:StationId)=>void; pulse:boolean; reducedMotion:boolean};
function Machine({station,selected,onSelect,pulse,reducedMotion}:{station:(typeof STATIONS)[number];selected:boolean;onSelect:()=>void;pulse:boolean;reducedMotion:boolean}){
 const signal=useRef<Mesh>(null);const root=useRef<Group>(null);
 useFrame(({clock})=>{if(!signal.current||!root.current)return;const phase=clock.getElapsedTime();signal.current.scale.setScalar(selected&&pulse&&!reducedMotion?1+0.1*Math.sin(phase*3):1);root.current.position.y=selected&&!reducedMotion?0.05*Math.sin(phase*1.4):0;});
 return <group position={station.position}><group ref={root} onClick={e=>{e.stopPropagation();onSelect();}}>
 <RoundedBox args={[3.3,0.42,2.65]} radius={0.16} smoothness={4} position={[0,0.23,0]}><meshStandardMaterial color={selected?'#273f4e':'#182d38'} metalness={0.6} roughness={0.45}/></RoundedBox>
 <RoundedBox args={[2.6,1.25,1.85]} radius={0.12} smoothness={4} position={[0,1.04,0]}><meshStandardMaterial color={'#193340'} metalness={0.5} roughness={0.4}/></RoundedBox>
 <RoundedBox args={[2.15,0.69,0.11]} radius={0.04} smoothness={4} position={[0,1.21,0.97]}><meshStandardMaterial color={station.color} emissive={station.color} emissiveIntensity={selected?0.34:0.08}/></RoundedBox>
 <mesh position={[0,2.0,0]} ref={signal}><sphereGeometry args={[0.19,16,16]}/><meshStandardMaterial color={station.color} emissive={station.color} emissiveIntensity={selected?2:0.16}/></mesh>
 </group></group>
}
function Conveyors(){const a=STATIONS.map(s=>new Vector3(...s.position));return <>{a.map((start,i)=>{const end=a[(i+1)%a.length]; const center=start.clone().add(end).multiplyScalar(0.5);const dx=end.x-start.x,dz=end.z-start.z;return <group key={i} position={[center.x,0.14,center.z]} rotation={[0,-Math.atan2(dz,dx),0]}><mesh><boxGeometry args={[Math.hypot(dx,dz)-2.6,0.12,0.28]}/><meshStandardMaterial color="#31566b" metalness={0.45} roughness={0.35}/></mesh></group>})}</>}
function Factory({selected,onSelect,pulse,reducedMotion}:Props){return <>
 <color attach="background" args={['#0c1b24']}/><fog attach="fog" args={['#0c1b24',20,42]}/>
 <ambientLight intensity={0.9}/><hemisphereLight color="#b4e4eb" groundColor="#17202a" intensity={1.3}/>
 <directionalLight position={[7,13,8]} intensity={3} color="#d5f3ff"/>
 <Grid args={[28,20]} position={[0,0,0]} cellSize={1} sectionSize={5} cellColor="#254252" sectionColor="#356879" fadeDistance={30} fadeStrength={1.5} infiniteGrid={false}/>
 <mesh receiveShadow position={[0,-0.16,0]}><boxGeometry args={[23,0.28,16]}/><meshStandardMaterial color="#102531" metalness={0.45} roughness={0.75}/></mesh>
 <Conveyors/>
 {STATIONS.map(s=><Machine key={s.id} station={s} selected={s.id===selected} onSelect={()=>onSelect(s.id)} pulse={pulse} reducedMotion={reducedMotion}/>)}
 <OrbitControls enablePan={false} makeDefault minDistance={13} maxDistance={36} maxPolarAngle={1.35} minPolarAngle={0.38} target={[0,0,0]}/>
 </>}
export function FactoryScene(props:Props){return <div className="canvas-wrap"><Canvas shadows={false} frameloop={props.reducedMotion?'demand':'always'} camera={{position:[14,17,18],fov:43,near:0.1,far:90}} gl={{antialias:true,alpha:false,powerPreference:'low-power'}}><Suspense fallback={null}><Factory {...props}/></Suspense></Canvas><span className="canvas-legend">DRAG TO ORBIT · SCROLL TO ZOOM · SELECT A STATION</span></div>}
