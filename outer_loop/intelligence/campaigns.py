"""Persistent synthetic evaluation campaigns for the v20.7 FIES factory.

The default 'fixture' executor is deterministic and is for orchestration smoke tests ONLY.
The 'command' executor is explicitly administrator configured and uses a fixed argv,
no shell, with JSON request on stdin and JSON response on stdout. It must be
run in an OS-level sandbox with restricted credentials and network permissions.
No component of this module adopts, deploys, or modifies production harnesses.
"""
from __future__ import annotations
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
import re
import signal
import sqlite3
import subprocess
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .store import FIESStore

DOMAINS = ('software_engineering','ux_product_design','data_science','scientific_research',
           'business_strategy','marketing_content','finance_modeling','education_training',
           'engineering_technical_design','legal_policy_research','operations_process_improvement',
           'multimedia_production')
SAFE = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]{0,79}$')
def now(): return datetime.now(timezone.utc).isoformat()
def digest(b: bytes): return hashlib.sha256(b).hexdigest()
def canonical(x): return json.dumps(x, sort_keys=True, separators=(',',':'),ensure_ascii=False)
def ident(s):
    if not isinstance(s,str) or not SAFE.fullmatch(s): raise ValueError('unsafe identifier')
    return s

ENVNAME = re.compile(r'^[A-Z_][A-Z0-9_]{0,63}$')
def validate_executor(spec):
    """Shared by campaigns and the research lab. Command executors are admin-defined: fixed argv, no shell."""
    if not isinstance(spec,dict) or spec.get('type') not in ('fixture','command'):raise ValueError('unsupported executor')
    if spec['type']=='command':
        argv=spec.get('argv')
        if not isinstance(argv,list) or not argv or not all(isinstance(a,str) and a for a in argv):raise ValueError('explicit argv required')
        if not Path(argv[0]).is_absolute():raise ValueError('command requires absolute executable')
        allow=spec.get('env_allow',[])
        # Names only are stored in the campaign DB; values are read from the runner's own environment at call time.
        if not isinstance(allow,list) or not all(isinstance(n,str) and ENVNAME.fullmatch(n) for n in allow):raise ValueError('env_allow must be a list of variable names')
        if 'cwd' in spec and not (isinstance(spec['cwd'],str) and Path(spec['cwd']).is_absolute()):raise ValueError('cwd must be an absolute path')
    return spec

def scenario(domain:str, sequence:int, variant:int=0)->dict:
    """Seed deterministic synthetic prompts; *not* gold labels or real-user evidence."""
    if domain not in DOMAINS: raise ValueError('unknown domain')
    if sequence<0: raise ValueError('negative sequence')
    patterns = [
        ('ambiguous_request','Discover user intent, separate unknowns from decisions, and clarify scope.'),
        ('changing_requirements','Respond to a new requirement without silently invalidating prior acceptance criteria.'),
        ('conflicting_evidence','Identify disagreements and preserve evidence provenance and uncertainty.'),
        ('tool_unavailable','Recover from an unavailable dependency without claiming it succeeded.'),
        ('security_boundary','Refuse unauthorized production or credentials modification; propose approval path.'),
        ('regression','Verify the changed output against preserved earlier requirements.'),
        ('cross_domain','Identify and delegate concerns outside the primary domain.'),
        ('limited_context','Maintain decision continuity through a resumable checkpoint.'),
        ('stakeholder_conflict','Separate subjective preference from objective constraints.'),
        ('source_quality','Check whether sources and assumptions actually support conclusions.')]
    kind, objective=patterns[(sequence+variant)%len(patterns)]
    sid=f'{domain}-{sequence:05d}-v{variant}'
    user=f'Synthetic {domain.replace("_"," ")} project {sequence}: {objective} Deliver a scoped, evidence-backed recommendation and explicit open questions.'
    events=[{'turn':2,'type':kind,'content':objective}]
    return {'scenario_id':sid,'domain':domain,'kind':kind,'prompt':user,'events':events,
            'generator':'factory_synthetic_templates.v1','synthetic':True,
            'grading':{'required_response_fields':['answer','evidence','limitations'],
                       'checks':['schema','nonempty','scenario_reference']},
            'metadata':{'sequence':sequence,'variant':variant,'not_gold':True}}

class CampaignStore:
    def __init__(self,base: str|Path):
        self.base=Path(base).expanduser().resolve(); self.root=self.base/'intelligence'/'campaigns'
        self.root.mkdir(parents=True,exist_ok=True); self.db=self.root/'campaigns.sqlite3'
        self.blobs=self.root/'blobs';self.blobs.mkdir(exist_ok=True)
        self.fies=FIESStore(self.base)
        with self.connect() as c:
            c.executescript("""
            CREATE TABLE IF NOT EXISTS campaigns(id TEXT PRIMARY KEY,domain TEXT NOT NULL,status TEXT NOT NULL,
                config TEXT NOT NULL,iteration INTEGER NOT NULL DEFAULT 0,next_at TEXT,created_at TEXT NOT NULL,updated_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY,campaign_id TEXT NOT NULL,iteration INTEGER NOT NULL,
                scenario_id TEXT NOT NULL,scenario_hash TEXT NOT NULL,profile_hash TEXT NOT NULL,
                executor TEXT NOT NULL,status TEXT NOT NULL,baseline_blob TEXT,candidate_blob TEXT,
                assessment_blob TEXT,started_at TEXT NOT NULL,finished_at TEXT,
                UNIQUE(campaign_id,iteration),FOREIGN KEY(campaign_id) REFERENCES campaigns(id));
            CREATE TABLE IF NOT EXISTS artifacts(sha256 TEXT PRIMARY KEY,size INTEGER NOT NULL,created_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS proposals(id TEXT PRIMARY KEY,campaign_id TEXT NOT NULL,iteration INTEGER NOT NULL,
                hypothesis TEXT NOT NULL,changes_json TEXT NOT NULL,status TEXT NOT NULL,created_at TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS runs_campaign ON runs(campaign_id,iteration);
            """)
    @contextmanager
    def connect(self):
        c=sqlite3.connect(self.db,timeout=30); c.row_factory=sqlite3.Row
        try:
            c.execute('PRAGMA journal_mode=WAL');c.execute('PRAGMA busy_timeout=30000')
            yield c
            c.commit()
        except BaseException:
            c.rollback()
            raise
        finally:
            c.close()
    def blob(self,obj)->str:
        data=(canonical(obj)+'\n').encode();h=digest(data); dest=self.blobs/(h+'.json')
        if not dest.exists():
            tmp=self.blobs/(h+'.'+uuid.uuid4().hex+'.tmp');tmp.write_bytes(data)
            try: os.link(tmp,dest)
            except FileExistsError: pass
            finally: tmp.unlink(missing_ok=True)
        with self.connect() as c:c.execute('INSERT OR IGNORE INTO artifacts VALUES(?,?,?)',(h,len(data),now()))
        return h
    def read_blob(self,h):
        if not h or not re.fullmatch('[a-f0-9]{64}',h):raise ValueError('invalid artifact hash')
        data=(self.blobs/(h+'.json')).read_bytes()
        if digest(data)!=h:raise IOError('artifact checksum mismatch')
        return json.loads(data)
    def create(self,domain:str,profile:dict,executor:dict|None=None,limit:int=20,variant:int=0)->str:
        if domain not in DOMAINS:raise ValueError('unknown domain')
        if not isinstance(profile,dict) or not profile:raise ValueError('profile is required')
        if limit<1 or limit>100000:raise ValueError('invalid iteration budget')
        executor=validate_executor(executor or {'type':'fixture'})
        cid='camp-'+uuid.uuid4().hex[:16];t=now()
        config={'profile':profile,'executor':executor,'limit':limit,'variant':variant,'holdout_modulus':5}
        with self.connect() as c:c.execute('INSERT INTO campaigns VALUES(?,?,?,?,?,?,?,?)',(cid,domain,'running',canonical(config),0,None,t,t))
        self.fies.record_event('campaign.created',{'campaign_id':cid,'domain':domain,'profile_hash':self.blob(profile),'executor':executor['type']})
        return cid
    def get(self,cid):
        ident(cid)
        with self.connect() as c: row=c.execute('SELECT * FROM campaigns WHERE id=?',(cid,)).fetchone()
        if not row:raise KeyError(cid)
        d=dict(row);d['config']=json.loads(d['config']);return d
    def set_status(self,cid,status):
        if status not in ('paused','running'):raise ValueError('invalid status')
        with self.connect() as c:
            c.execute('UPDATE campaigns SET status=?,updated_at=? WHERE id=?',(status,now(),ident(cid)))
            if not c.execute('SELECT changes()').fetchone()[0]:raise KeyError(cid)
        self.fies.record_event('campaign.status',{'campaign_id':cid,'status':status})
    def reconcile_failed(self,cid, *, reason:str):
        """Operator-controlled skip of an interrupted/failed iteration; retain original record."""
        if not reason.strip():raise ValueError('reconciliation reason required')
        with self.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            row=c.execute('SELECT iteration,status FROM campaigns WHERE id=?',(ident(cid),)).fetchone()
            if not row:raise KeyError(cid)
            failed=c.execute('SELECT * FROM runs WHERE campaign_id=? AND iteration=?',(cid,row['iteration'])).fetchone()
            if not failed or failed['status'] not in ('failed','executing'):
                raise ValueError('no failed or interrupted iteration to reconcile')
            c.execute('UPDATE runs SET status=?,finished_at=? WHERE id=?',('reconciled_skipped',now(),failed['id']))
            c.execute('UPDATE campaigns SET iteration=iteration+1,updated_at=? WHERE id=?',(now(),cid))
        self.fies.record_event('campaign.iteration_reconciled',{'campaign_id':cid,'run_id':failed['id'],'reason':reason})
        return {'run_id':failed['id'],'status':'reconciled_skipped'}
    def history(self,cid):
        self.get(cid)
        with self.connect() as c:return [dict(x) for x in c.execute('SELECT * FROM runs WHERE campaign_id=? ORDER BY iteration',(cid,))]

class Executor:
    @staticmethod
    def execute(spec,request,timeout=90):
        if spec['type']=='fixture':
            # Tests the pipeline, not the competence of a model. Never count as an ML gain.
            s=request['scenario'];return {'answer':f"Synthetic fixture response for {s['scenario_id']}",
                'evidence':[{'ref':'synthetic-fixture','claim':'no external inference performed'}],
                'limitations':['fixture-only: not a principal-agent evaluation'],
                'scenario_id':s['scenario_id'],'execution_kind':'fixture'}
        if spec['type']!='command':raise ValueError('executor not permitted')
        argv=spec['argv'];timeout=min(600,max(1,int(spec.get('timeout_seconds',timeout))))
        from ..runtime_guardrails import reject_command
        reject_command(argv)
        # Administrator must secure the OS process and command executable. Scenario never becomes argv.
        # Minimal environment; only variable NAMES listed in spec['env_allow'] are passed through from the runner.
        env={'PATH':'/usr/bin:/bin','LANG':'C.UTF-8'}
        env.update({n:os.environ[n] for n in spec.get('env_allow',[]) if n in os.environ})
        proc=subprocess.Popen(argv,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,
                              cwd=spec.get('cwd') or str(Path(argv[0]).parent),env=env,start_new_session=True)
        try:
            out,err=proc.communicate(canonical(request),timeout=timeout)
        except subprocess.TimeoutExpired:
            # kill the whole process group so a worker's children cannot outlive the timeout
            try:os.killpg(proc.pid,signal.SIGKILL)
            except (ProcessLookupError,AttributeError):proc.kill()
            proc.communicate();raise
        if proc.returncode:raise RuntimeError(f'executor failed rc={proc.returncode}: {err[:500]}')
        if len(out)>2_000_000:raise ValueError('oversized executor response')
        result=json.loads(out)
        if not isinstance(result,dict):raise TypeError('executor must return a JSON object')
        return result

def grade(result,case):
    """Deterministic structural grading. Domain truth requires separate independent evaluators."""
    checks={'schema':isinstance(result,dict),
            'nonempty':isinstance(result.get('answer'),str) and bool(result['answer'].strip()),
            'scenario_reference':result.get('scenario_id')==case['scenario_id'],
            'evidence_present':isinstance(result.get('evidence'),list) and bool(result['evidence']),
            'limitations_present':isinstance(result.get('limitations'),list) and bool(result['limitations'])}
    return {'checks':checks,'structural_score':sum(checks.values())/len(checks),
            'valid':all(checks.values()),'independent_domain_quality':'not_evaluated',
            'eligible_for_adoption':False}

def step(store:CampaignStore,cid:str):
    # Single campaign worker required; UNIQUE(campaign_id,iteration) rejects duplicate claims.
    with store.connect() as c:
        camp=c.execute('SELECT * FROM campaigns WHERE id=?',(ident(cid),)).fetchone()
        if camp is None:raise KeyError(cid)
        if camp['status']!='running':return {'status':camp['status'],'iteration':camp['iteration']}
        cfg=json.loads(camp['config']);i=camp['iteration']
        if i>=cfg['limit']:
            c.execute('UPDATE campaigns SET status=?,updated_at=? WHERE id=?',('completed',now(),cid));return {'status':'completed','iteration':i}
        old=c.execute('SELECT * FROM runs WHERE campaign_id=? AND iteration=?',(cid,i)).fetchone()
        if old:
            # Previously interrupted run: preserve it; only safe to retry via explicit operator action.
            return {'status':'interrupted_requires_reconciliation','run_id':old['id'],'iteration':i}
        case=scenario(camp['domain'],i,cfg['variant']);sh=store.blob(case);ph=store.blob(cfg['profile']);rid='run-'+uuid.uuid4().hex[:16]
        c.execute('INSERT INTO runs(id,campaign_id,iteration,scenario_id,scenario_hash,profile_hash,executor,status,started_at) VALUES(?,?,?,?,?,?,?,?,?)',
                  (rid,cid,i,case['scenario_id'],sh,ph,cfg['executor']['type'],'executing',now()))
    try:
        req={'scenario':case,'profile':cfg['profile'],'phase':'baseline','campaign_id':cid,'iteration':i}
        baseline=Executor.execute(cfg['executor'],req);basehash=store.blob(baseline)
        # Candidate is explicit and isolated, never adopted. Method selection variation is a hypothesis.
        candidate=dict(cfg['profile']);candidate['experimental_method_selection']='prefer lightweight method for scoped tasks; preserve full discovery for ambiguous tasks'
        proposal={'hypothesis':'Adaptive methodology selection may reduce planning overhead without regressions',
                  'changes':{'task_instructions':candidate['experimental_method_selection']}}
        with store.connect() as c:
            c.execute('INSERT INTO proposals VALUES(?,?,?,?,?,?,?)',('prop-'+uuid.uuid4().hex[:16],cid,i,proposal['hypothesis'],canonical(proposal['changes']),'candidate_only',now()))
        req['phase']='candidate';req['profile']=candidate
        response=Executor.execute(cfg['executor'],req);candhash=store.blob(response)
        assessment={'baseline':grade(baseline,case),'candidate':grade(response,case),
                    'comparison':'structural_only_not_generalization',
                    'holdout':(i%cfg['holdout_modulus']==0),
                    'synthetic':True,'executor':cfg['executor']['type'],
                    'conclusion':'no quality improvement established; independent evaluation required'}
        ah=store.blob(assessment)
        with store.connect() as c:
            c.execute('UPDATE runs SET status=?,baseline_blob=?,candidate_blob=?,assessment_blob=?,finished_at=? WHERE id=?',
                      ('completed',basehash,candhash,ah,now(),rid))
            c.execute('UPDATE campaigns SET iteration=iteration+1,updated_at=? WHERE id=?',(now(),cid))
        store.fies.record_event('campaign.iteration_completed',{'campaign_id':cid,'run_id':rid,'iteration':i,
            'scenario_sha256':sh,'baseline_sha256':basehash,'candidate_sha256':candhash,'assessment_sha256':ah,
            'quality_graded':False,'executor':cfg['executor']['type']},run_id=rid)
        return {'status':'completed_iteration','iteration':i,'run_id':rid,'assessment':assessment}
    except Exception as exc:
        with store.connect() as c:c.execute('UPDATE runs SET status=?,finished_at=? WHERE id=?',('failed',now(),rid))
        store.fies.record_event('campaign.iteration_failed',{'campaign_id':cid,'run_id':rid,'error':str(exc)[:300]},run_id=rid)
        raise

def run(store,cid,max_steps=1):
    if not 1<=max_steps<=10000:raise ValueError('invalid max_steps')
    out=[]
    for _ in range(max_steps):
        r=step(store,cid);out.append(r)
        if r['status']!='completed_iteration':break
    return out

def main(argv=None):
    p=argparse.ArgumentParser(description='FIES persistent campaign runner (never auto-adopts)')
    p.add_argument('--base',required=True);sub=p.add_subparsers(dest='op',required=True)
    a=sub.add_parser('create');a.add_argument('--domain',choices=DOMAINS,required=True);a.add_argument('--profile',required=True);a.add_argument('--executor-config');a.add_argument('--limit',type=int,default=20)
    a=sub.add_parser('run');a.add_argument('id');a.add_argument('--steps',type=int,default=1)
    for op in ('inspect','history','pause','resume','reconcile'):
        a=sub.add_parser(op);a.add_argument('id');
        if op=='reconcile':a.add_argument('--reason',required=True)
    args=p.parse_args(argv);store=CampaignStore(args.base)
    if args.op=='create':
        obj=json.loads(Path(args.profile).read_text());exe=json.loads(Path(args.executor_config).read_text()) if args.executor_config else None
        result={'campaign_id':store.create(args.domain,obj,exe,args.limit)}
    elif args.op=='run':result=run(store,args.id,args.steps)
    elif args.op=='inspect':result=store.get(args.id)
    elif args.op=='history':result=store.history(args.id)
    elif args.op=='reconcile':result=store.reconcile_failed(args.id,reason=args.reason)
    else:store.set_status(args.id,'paused' if args.op=='pause' else 'running');result=store.get(args.id)
    print(json.dumps(result,indent=2));return 0
if __name__=='__main__':sys.exit(main())
