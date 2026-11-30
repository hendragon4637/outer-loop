export const stationIds = ['intake','principal','builder','evaluator','gate','fies','learning','delivery'] as const;
export type StationId = typeof stationIds[number];
export type EvidenceEvent = { at:string; station:StationId; type:string; ref:string };
export type Snapshot = { schema:'factory-twin/1'; mode:'historical_replay'|'demo_fixture'; generated_at:string; source:string; counts:{input:number;verified:number;mapped:number;unmapped_or_invalid:number;shown:number;omitted_by_cap:number}; integrity_drops:Record<string,number>; stations:StationId[]; events:EvidenceEvent[]; limitations:string[] };
export const STATIONS:{id:StationId;name:string;area:string;description:string;color:string;position:[number,number,number]}[] = [
{id:'intake',name:'Intake',area:'01',description:'User requests, scope and validated inputs',color:'#79c3e0',position:[-7,0,-4]},
{id:'principal',name:'Principal',area:'02',description:'Claude Desktop coordination and planning',color:'#c8aeff',position:[-2.35,0,-4]},
{id:'builder',name:'Inner Loop',area:'03',description:'Guarded implementation and worktrees',color:'#efbb78',position:[2.35,0,-4]},
{id:'evaluator',name:'Evaluation',area:'04',description:'Checks and structured quality evidence',color:'#f195a0',position:[7,0,-4]},
{id:'gate',name:'Promotion',area:'05',description:'Security, policy and owner gates',color:'#f1d58d',position:[7,0,3]},
{id:'fies',name:'FIES',area:'06',description:'Immutable evidence and provenance',color:'#73dac5',position:[2.35,0,3]},
{id:'learning',name:'Learning',area:'07',description:'Read-only learning eligibility and review',color:'#87b7ff',position:[-2.35,0,3]},
{id:'delivery',name:'Delivery',area:'08',description:'Source artifacts and owner-visible outputs',color:'#7dd6a0',position:[-7,0,3]}
];
export function isSnapshot(value:unknown):value is Snapshot {
 if(!value || typeof value!=='object') return false;
 const s=value as Partial<Snapshot>;
 return s.schema==='factory-twin/1' && (s.mode==='historical_replay'||s.mode==='demo_fixture')
 && typeof s.generated_at==='string' && typeof s.source==='string'
 && !!s.counts && typeof s.counts.verified==='number' && !!s.integrity_drops && typeof s.integrity_drops==='object'
 && Array.isArray(s.events) && s.events.length<=1200 && s.events.every(e=>e && typeof e.ref==='string'
 && /^[a-f0-9]{16}$/.test(e.ref) && stationIds.includes(e.station) && typeof e.at==='string'
 && !Number.isNaN(Date.parse(e.at)) && typeof e.type==='string' && /^[\w.\-]{1,96}$/.test(e.type));
}
