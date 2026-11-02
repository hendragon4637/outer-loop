"""Evidence-gated harness optimization inspired by Harness².

This module records experiments and candidate harnesses; it does not execute
models, grant tool permissions, edit protected policy, or adopt candidates.
"""
from __future__ import annotations
import hashlib, json, re, uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

EDITABLE_COMPONENTS = {"system_prompt", "task_instructions", "tool_guidance", "memory_guidance", "subagent_guidance", "skills", "scripts", "plugins"}
PROTECTED_COMPONENTS = {"guardrails", "security_policy", "privacy_policy", "approval_policy", "evaluation_policy", "acceptance_criteria", "credentials", "permissions", "deployment_policy"}


def _now(): return datetime.now(timezone.utc).isoformat()
def _hash(obj): return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
def _id(v):
    if not isinstance(v, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", v): raise ValueError("identifier must be 1-64 safe characters")
    return v

class HarnessOptimizationManager:
    """Local experiment ledger with immutable baseline and append-only probes."""
    def __init__(self, base_dir: str | Path):
        self.base = Path(base_dir).expanduser().resolve()
        self.root = self.base / "intelligence" / "harness_optimization"
        self.experiments = self.root / "experiments"
        self.experiences = self.root / "experiences"
        self.experiments.mkdir(parents=True, exist_ok=True)
        self.experiences.mkdir(parents=True, exist_ok=True)
        import importlib.util
        store_path = Path(__file__).with_name("store.py")
        spec = importlib.util.spec_from_file_location("harness_fies_store", store_path)
        if spec is None or spec.loader is None:
            raise RuntimeError("could not load FIES store")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        self.fies = module.FIESStore(self.base)

    def _path(self, eid): return self.experiments / (_id(eid) + ".json")
    def _load(self, eid):
        f=self._path(eid)
        if not f.is_file(): raise FileNotFoundError(f"unknown harness experiment: {eid}")
        return json.loads(f.read_text(encoding="utf-8"))
    def _save(self, obj):
        f=self._path(obj["experiment_id"]); tmp=f.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(obj, indent=2, sort_keys=True)+"\n", encoding="utf-8"); tmp.replace(f)
    def _event(self, kind, exp, payload):
        self.fies.record_event("harness."+kind, {"experiment_id":exp["experiment_id"], **payload}, goal_version=exp.get("goal_version"))

    def create(self, *, name: str, task_ref: str, goal_version: str, baseline: dict[str, Any],
               dataset_id: str, dataset_version: str, domain: str="software_engineering", budget: int=3):
        if not all(isinstance(x,str) and x.strip() for x in (name,task_ref,goal_version,dataset_id,dataset_version,domain)): raise ValueError("name, task_ref, goal_version, dataset and domain are required")
        if not isinstance(baseline,dict) or not baseline: raise ValueError("baseline harness must be a non-empty object")
        if budget < 1 or budget > 5: raise ValueError("pilot budget must be 1..5 candidate harnesses")
        forbidden=PROTECTED_COMPONENTS.intersection(baseline)
        if forbidden: raise ValueError("baseline must reference protected controls externally, not embed editable copies: "+", ".join(sorted(forbidden)))
        eid=str(uuid.uuid4())
        exp={"experiment_id":eid,"name":name,"task_ref":task_ref,"goal_version":goal_version,"domain":domain,
             "dataset":{"id":dataset_id,"version":dataset_version},"baseline":baseline,"baseline_sha256":_hash(baseline),
             "budget":budget,"candidates":[],"probes":[],"composition":None,"evaluation":None,
             "status":"candidate_generation","created_at":_now(),"updated_at":_now(),
             "authority":{"may_edit":sorted(EDITABLE_COMPONENTS),"may_edit_protected":False,"may_execute":False,"may_adopt":False,"may_push":False,"may_merge":False,"may_deploy":False}}
        self._save(exp); self._event("experiment_created",exp,{"name":name,"domain":domain,"baseline_sha256":exp["baseline_sha256"],"dataset":exp["dataset"]})
        return exp

    def propose(self, eid: str, *, label: str, rationale: str, changes: dict[str, Any]):
        e=self._load(eid)
        if e["status"] not in {"candidate_generation","probing"}: raise ValueError("experiment is not accepting candidates")
        if len(e["candidates"])>=e["budget"]: raise ValueError("candidate budget exhausted")
        if not label.strip() or not rationale.strip() or not isinstance(changes,dict) or not changes: raise ValueError("label, rationale and non-empty changes required")
        bad=set(changes)-EDITABLE_COMPONENTS
        if bad: raise PermissionError("components are not editable by harness optimizer: "+", ".join(sorted(bad)))
        cid="hc-"+str(uuid.uuid4())
        candidate={"candidate_id":cid,"label":label,"rationale":rationale,"changes":changes,"changes_sha256":_hash(changes),"created_at":_now(),"probe_ids":[]}
        e["candidates"].append(candidate); e["status"]="probing"; e["updated_at"]=_now(); self._save(e)
        self._event("candidate_proposed",e,{"candidate_id":cid,"changes_sha256":candidate["changes_sha256"],"components":sorted(changes)})
        return candidate

    def record_probe(self,eid: str, *, candidate_id: str, run_id: str, input_sha256: str,
                     harness_sha256: str, outcome: str, metrics: dict[str, Any], trace_ref: str,
                     cost: dict[str, Any] | None=None):
        e=self._load(eid); c=next((x for x in e["candidates"] if x["candidate_id"]==candidate_id),None)
        if c is None: raise KeyError("candidate not found")
        if outcome not in {"success","failure","timeout","error","blocked"}: raise ValueError("invalid probe outcome")
        if not all(isinstance(x,str) and x.strip() for x in (run_id,input_sha256,harness_sha256,trace_ref)): raise ValueError("run_id, hashes and trace_ref are required")
        if not isinstance(metrics,dict): raise ValueError("metrics must be an object")
        probe={"probe_id":"hp-"+str(uuid.uuid4()),"candidate_id":candidate_id,"run_id":run_id,"input_sha256":input_sha256,
               "harness_sha256":harness_sha256,"outcome":outcome,"metrics":metrics,"trace_ref":trace_ref,"cost":cost or {},"recorded_at":_now()}
        e["probes"].append(probe); c["probe_ids"].append(probe["probe_id"]); e["updated_at"]=_now(); self._save(e)
        self._event("probe_recorded",e,{k:v for k,v in probe.items() if k!="metrics"}|{"metrics":metrics})
        return probe

    def compose(self,eid: str, *, candidate_ids: list[str], rationale: str):
        e=self._load(eid)
        if not candidate_ids or len(set(candidate_ids))!=len(candidate_ids): raise ValueError("unique candidate_ids required")
        selected=[c for c in e["candidates"] if c["candidate_id"] in candidate_ids]
        if len(selected)!=len(candidate_ids): raise KeyError("unknown candidate id")
        if any(not c["probe_ids"] for c in selected): raise ValueError("every composed candidate must have at least one recorded probe")
        composition={"composition_id":"compose-"+str(uuid.uuid4()),"candidate_ids":candidate_ids,"rationale":rationale,
                     "status":"candidate_only","created_at":_now(),"sha256":_hash({"candidate_ids":candidate_ids,"rationale":rationale})}
        e["composition"]=composition; e["status"]="awaiting_evaluation"; e["updated_at"]=_now(); self._save(e)
        self._event("composition_created",e,composition)
        return composition

    def evaluate(self,eid: str, *, baseline_metrics: dict[str,Any], candidate_metrics: dict[str,Any],
                 checks: dict[str,bool], heldout_dataset: str, evaluator_ref: str, notes: str=""):
        e=self._load(eid)
        if not e.get("composition"): raise ValueError("compose a candidate before evaluation")
        if not heldout_dataset or not evaluator_ref: raise ValueError("heldout_dataset and evaluator_ref required")
        if not isinstance(checks,dict) or not checks: raise ValueError("explicit evaluation checks required")
        ev={"evaluation_id":"he-"+str(uuid.uuid4()),"baseline_metrics":baseline_metrics,"candidate_metrics":candidate_metrics,
            "checks":checks,"all_checks_passed":all(v is True for v in checks.values()),"heldout_dataset":heldout_dataset,
            "evaluator_ref":evaluator_ref,"notes":notes,"independent_review_required":True,"created_at":_now()}
        e["evaluation"]=ev; e["status"]="awaiting_independent_review" if ev["all_checks_passed"] else "rejected_by_gates"; e["updated_at"]=_now(); self._save(e)
        self._event("evaluation_recorded",e,ev)
        return ev

    def request_adoption_review(self,eid: str, *, reviewer: str, rationale: str):
        e=self._load(eid)
        if e["status"]!="awaiting_independent_review" or not e.get("evaluation",{}).get("all_checks_passed"):
            raise PermissionError("adoption review requires a composed candidate and all recorded evaluation checks passing")
        if not reviewer.strip() or not rationale.strip(): raise ValueError("reviewer and rationale required")
        request={"review_id":"hr-"+str(uuid.uuid4()),"reviewer":reviewer,"rationale":rationale,"decision":"pending_human_authorization","created_at":_now()}
        e["review_request"]=request; e["status"]="pending_human_authorization"; e["updated_at"]=_now(); self._save(e)
        self._event("adoption_review_requested",e,request)
        return request

    def publish_experience(self,eid: str, *, approved_by: str, approval_ref: str, lesson: str, scope: str):
        e=self._load(eid)
        if e["status"]!="pending_human_authorization": raise PermissionError("human review request must exist")
        if not approved_by.strip() or not approval_ref.strip() or not lesson.strip() or not scope.strip(): raise ValueError("human approval reference, lesson and scope required")
        exp={"experience_id":"hx-"+str(uuid.uuid4()),"experiment_id":eid,"domain":e["domain"],"scope":scope,"lesson":lesson,
             "baseline_sha256":e["baseline_sha256"],"evaluation_id":e["evaluation"]["evaluation_id"],"approval":{"approved_by":approved_by,"approval_ref":approval_ref},
             "status":"human_approved_reusable_experience","created_at":_now()}
        exp["sha256"]=_hash(exp); path=self.experiences/(exp["experience_id"]+".json")
        with path.open("x",encoding="utf-8") as f: json.dump(exp,f,indent=2,sort_keys=True); f.write("\n")
        e["status"]="experience_published"; e["updated_at"]=_now(); self._save(e); self._event("experience_published",e,exp)
        return {**exp,"path":str(path)}

    def inspect(self,eid: str): return self._load(eid)
    def list_experiments(self,limit: int=100):
        if limit<1 or limit>1000: raise ValueError("limit must be 1..1000")
        rows=[json.loads(p.read_text(encoding="utf-8")) for p in self.experiments.glob("*.json")]
        rows.sort(key=lambda x:x["created_at"],reverse=True)
        return [{k:v for k,v in x.items() if k not in {"baseline","candidates","probes"}} for x in rows[:limit]]
