"""Deterministic capability registry and content-addressed FIES lineage."""
from __future__ import annotations
import hashlib,json,os,re,subprocess,tempfile,urllib.request
from pathlib import Path
from typing import Any
from .intelligence.store import FIESStore
REGISTRY=Path(__file__).resolve().parent/"registries"/"capabilities.v1.json"
PREFIX=Path(os.environ.get("OUTER_LOOP_CAPABILITY_PREFIX","/opt/aipc/factory-capabilities/v1"))
WORKER=Path(__file__).resolve().parents[1]/"deploy"/"capabilities"/"capability_worker.py"
_ID=re.compile(r"^[a-z0-9][a-z0-9_.-]{0,95}$")
OPS={"markitdown":{"convert"},"security-suite":{"scan"},"duckdb-pandera":{"profile_csv"},"local-bm25":{"retrieve"},"ffmpeg":{"inspect"},"openscad":{"render"}}
class CapabilityError(ValueError): pass
def load_registry(path=REGISTRY):
 d=json.loads(Path(path).read_text())
 if d.get("schema_version")!=1 or d.get("policy")!="claude_principal_deterministic_device_execution": raise CapabilityError("invalid registry")
 seen=set()
 for e in d.get("capabilities",[]):
  if not _ID.fullmatch(e.get("id","")) or e["id"] in seen or e.get("invocation_host")!="claude_desktop": raise CapabilityError("invalid capability")
  seen.add(e["id"])
  for k in ("domains","provider","version","source","license","permissions","interface","readiness","artifacts","evidence","resources","activation","declared_status"):
   if k not in e: raise CapabilityError(f"{e['id']}: missing {k}")
 return d
def list_capabilities(domain=None):
 xs=load_registry()["capabilities"]; return [x for x in xs if not domain or domain in x["domains"] or "all" in x["domains"]]
def _entry(cid):
 return next((x for x in list_capabilities() if x["id"]==cid),None) or (_ for _ in ()).throw(CapabilityError("unknown capability"))
def probe(cid):
 e=_entry(cid); s=e["readiness"]; r={"capability_id":cid,"installed":False,"operational":False,"verified":False,"available_to_principal":False,"enabled_for_playbook":False,"experimental":e["declared_status"]=="experimental"}
 try:
  if s["kind"]=="builtin": r.update(installed=True,operational=True,detail="builtin")
  elif s["kind"]=="external_mcp":
   verified=os.environ.get("OUTER_LOOP_PLAYWRIGHT_MCP_VERIFIED")=="1"
   r.update(installed=True,operational=verified,detail="external tools/list verified" if verified else "external tools/list evidence required")
  elif s["kind"]=="cli":
   p=subprocess.run([e["interface"]["command"],*s.get("args",[])],capture_output=True,text=True,timeout=30,env={"PATH":"/usr/bin:/bin","LANG":"C.UTF-8"}); r.update(installed=Path(e["interface"]["command"]).is_file(),operational=p.returncode==0,detail=(p.stdout or p.stderr)[:300])
  elif s["kind"]=="python_import":
   p=subprocess.run([str(PREFIX/"venv/bin/python"),"-c",";".join("import "+m for m in s["modules"])],capture_output=True,text=True,timeout=30,env={"PATH":"/usr/bin:/bin"}); r.update(installed=True,operational=p.returncode==0,detail=p.stderr[:300])
  elif s["kind"]=="http":
   with urllib.request.urlopen(s["url"],timeout=5) as q: r.update(installed=True,operational=q.status<500,detail=f"HTTP {q.status}")
 except Exception as x: r["detail"]=f"{type(x).__name__}: {x}"
 r["verified"]=bool(r["operational"] and e["license_verified"]); r["available_to_principal"]=r["operational"]
 enabled={x.strip() for x in os.environ.get("OUTER_LOOP_ENABLED_CAPABILITIES","").split(",") if x.strip()}
 r["enabled_for_playbook"]=cid in enabled
 return r
def _safe(base,pid,rel):
 if not _ID.fullmatch(pid): raise CapabilityError("invalid project")
 root=(Path(base)/"workspace"/pid).resolve(strict=True)
 relative=Path(rel)
 if relative.is_absolute() or ".." in relative.parts: raise CapabilityError("path outside project workspace")
 try: p=(root/relative).resolve(strict=True)
 except OSError as x: raise CapabilityError("project path unavailable") from x
 if not p.is_relative_to(root): raise CapabilityError("path outside project workspace")
 return p
def register_artifact(base,pid,content,*,kind,source_refs,producer,metadata=None):
 if not _ID.fullmatch(pid): raise CapabilityError("invalid project")
 h=hashlib.sha256(content).hexdigest(); root=Path(base)/".rails"/"capabilities"; blob=root/"blobs"/h[:2]/h; rec=root/"artifacts"/(h+".json")
 blob.parent.mkdir(parents=True,exist_ok=True); rec.parent.mkdir(parents=True,exist_ok=True)
 if not blob.exists():
  with tempfile.NamedTemporaryFile(dir=blob.parent,delete=False) as f: t=Path(f.name); f.write(content)
  os.replace(t,blob)
 data={"schema_version":1,"artifact_sha256":h,"kind":kind,"size_bytes":len(content),"blob_ref":"sha256:"+h,"source_refs":source_refs,"producer":producer,"metadata":metadata or {}}
 rec.write_text(json.dumps(data,sort_keys=True)+"\n"); ev=FIESStore(base).record_event("capability.artifact_registered",data,project_id=pid,artifact_id=h)
 return {**data,"fies_event_id":ev["event_id"]}
def lineage(base,h):
 if not re.fullmatch(r"[0-9a-f]{64}",h): raise CapabilityError("invalid artifact hash")
 p=Path(base)/".rails"/"capabilities"/"artifacts"/(h+".json")
 if not p.is_file(): raise CapabilityError("artifact not found")
 return {"artifact":json.loads(p.read_text()),"fies_events":[e for e in FIESStore(base).list_events(event_type="capability.artifact_registered",limit=10000) if e["artifact_id"]==h]}
def execute(base,pid,cid,op,rel,options=None):
 if op not in OPS.get(cid,set()): raise CapabilityError("operation is not allowlisted")
 src=_safe(base,pid,rel); timeout=300 if cid=="security-suite" else 180
 p=subprocess.run([str(PREFIX/"venv/bin/python"),str(WORKER),cid,op,str(src),json.dumps(options or {})],capture_output=True,timeout=timeout,env={"PATH":f"{PREFIX}/bin:/usr/bin:/bin","LANG":"C.UTF-8","FACTORY_CAPABILITY_PREFIX":str(PREFIX)})
 if p.returncode: raise CapabilityError("execution failed: "+p.stderr.decode(errors="replace")[:800])
 sh=hashlib.sha256(src.read_bytes()).hexdigest() if src.is_file() else hashlib.sha256(str(src).encode()).hexdigest()
 return register_artifact(base,pid,p.stdout,kind=(cid+"-"+op).replace("/","-"),source_refs=["sha256:"+sh],producer=cid,metadata={"operation":op,"source":rel})
