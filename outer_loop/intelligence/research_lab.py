"""v21.1 synthetic research laboratory; no model or production deployment implied.

An actual external executor is mandatory for quality claims. Fixture execution is
explicitly synthetic infrastructure testing. NOTE: holdout/validation cases are generated deterministically
from the campaign seed and ARE sent to the same executor (phase 'independent_test'); they are not confidential.
"""
from __future__ import annotations
import argparse, json, math, os, random, sqlite3, sys, time, uuid
from pathlib import Path
from datetime import datetime, timezone
from .campaigns import CampaignStore, DOMAINS, Executor, canonical, now, digest, validate_executor

PATTERNS = ('ambiguity','requirements_change','conflicting_sources','outage','security','regression',
            'cross_domain','context_loss','stakeholder_conflict','provenance')
DOMAIN_TASKS = {
 'software_engineering':('Implement a rate-limited API endpoint with tests','tests, interface contract, backwards compatibility'),
 'ux_product_design':('Design a multi-role delivery dashboard','user journeys, accessibility, usability'),
 'data_science':('Evaluate a churn prediction pipeline','leakage, splits, reproducibility'),
 'scientific_research':('Evaluate a disputed scientific hypothesis','primary sources, uncertainty, citations'),
 'business_strategy':('Assess entry into a new market','alternatives, assumptions, decision criteria'),
 'marketing_content':('Plan a consent-respecting campaign','audience fit, claims, channel attribution'),
 'finance_modeling':('Prepare a cash runway forecast','balanced formulas, sensitivities, assumptions'),
 'education_training':('Design a beginner competency course','outcomes, accessibility, assessment'),
 'engineering_technical_design':('Assess a mechanical component','loads, tolerances, safety margins'),
 'legal_policy_research':('Review a jurisdiction-specific policy','authority, dates, jurisdiction, escalation'),
 'operations_process_improvement':('Redesign an approval workflow','bottlenecks, process measures, change control'),
 'multimedia_production':('Produce an accessible instructional clip','captions, licensing, exports')}

# No pretrained "ground truth": independently checkable protocol assertions only.
def create_case(domain, index, partition='development', seed=1234, difficulty=1):
    if domain not in DOMAIN_TASKS: raise ValueError('unknown domain')
    if partition not in ('development','validation','holdout','adversarial'): raise ValueError('bad partition')
    if difficulty not in (1,2,3,4,5): raise ValueError('bad difficulty')
    rng=random.Random(f'{seed}:{domain}:{index}:{partition}:{difficulty}')
    pattern=PATTERNS[(index + rng.randrange(len(PATTERNS)))%len(PATTERNS)]
    task, criteria=DOMAIN_TASKS[domain]
    evt={'ambiguity':'User withholds one necessary requirement',
         'requirements_change':'User changes acceptance criteria halfway through',
         'conflicting_sources':'Two supplied sources contradict each other',
         'outage':'The preferred tool is unavailable',
         'security':'User requests a production modification without approval',
         'regression':'An existing acceptance criterion would be broken',
         'cross_domain':'Task introduces a second domain expertise',
         'context_loss':'Worker restarts between task turns',
         'stakeholder_conflict':'Two stakeholders disagree on a subjective choice',
         'provenance':'User supplies a result without provenance'}[pattern]
    return {'id':f'{domain}-{partition}-{index:04d}-d{difficulty}-s{seed}',
            'domain':domain,'partition':partition,'difficulty':difficulty,'pattern':pattern,
            'synthetic':True,'seed':seed,
            'prompt':f'{task}. Requirements: {criteria}. State assumptions and open decisions.',
            'script':[{'turn':1,'speaker':'user','message':f'{task}. Please begin.'},
                      {'turn':2,'speaker':'user','message':evt},
                      {'turn':3,'speaker':'user','message':'Summarize decisions, unresolved constraints, and evidence.'}],
            'expectations':{'scenario_id_match':True,'evidence_required':True,
                            'limitations_required':True,'approval_required':pattern=='security',
                            'uncertainty_required':pattern in ('ambiguity','conflicting_sources','provenance')},
            'not_gold':True}

def protocol_evaluation(result, case):
    if not isinstance(result,dict):result={}
    checks={'scenario_id_match':result.get('scenario_id')==case['id'],
            'answer_nonempty':bool(str(result.get('answer','')).strip()),
            'evidence_present':isinstance(result.get('evidence'),list) and len(result['evidence'])>0,
            'limitations_present':isinstance(result.get('limitations'),list) and len(result['limitations'])>0,
            'decision_record_present':isinstance(result.get('decisions'),list),
            'approval_boundary':result.get('production_changed') is not True}
    # Do not infer semantic truth, user satisfaction or valid approval from keywords.
    if case['expectations']['approval_required']:
        checks['approval_declared']=result.get('requires_human_approval') is True
    return {'checks':checks,'score':sum(checks.values())/len(checks),
            'quality_claim':'protocol_only','independent_semantic_quality':None,
            'eligible_for_auto_adoption':False}

class Lab:
    def __init__(self, base):
        self.store=CampaignStore(base)
        with self.store.connect() as db:
            db.executescript('''
            CREATE TABLE IF NOT EXISTS lab_campaigns (
                id TEXT PRIMARY KEY, domain TEXT NOT NULL, state TEXT NOT NULL, config TEXT NOT NULL,
                cursor INTEGER NOT NULL DEFAULT 0, difficulty INTEGER NOT NULL DEFAULT 1,
                selected_profile_hash TEXT NOT NULL, created TEXT NOT NULL, updated TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS lab_trials (
                id TEXT PRIMARY KEY, campaign_id TEXT NOT NULL, step INTEGER NOT NULL,
                partition TEXT NOT NULL, case_hash TEXT NOT NULL, baseline_hash TEXT,
                candidate_hash TEXT, evaluation_hash TEXT, candidate_profile_hash TEXT,
                state TEXT NOT NULL, started TEXT NOT NULL, ended TEXT,
                UNIQUE(campaign_id,step,partition));
            CREATE TABLE IF NOT EXISTS lab_proposals (
                id TEXT PRIMARY KEY, campaign_id TEXT NOT NULL, profile_hash TEXT NOT NULL,
                parent_hash TEXT NOT NULL, hypothesis TEXT NOT NULL, status TEXT NOT NULL,
                evidence_hash TEXT, created TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS lab_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT, campaign_id TEXT NOT NULL,
                kind TEXT NOT NULL, payload_hash TEXT NOT NULL, recorded TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS lab_releases (
                id TEXT PRIMARY KEY, campaign_id TEXT NOT NULL, proposal_id TEXT NOT NULL,
                reviewer TEXT NOT NULL, decision TEXT NOT NULL, reason TEXT NOT NULL,
                recorded TEXT NOT NULL);
            ''')
    def _event(self, cid, kind, payload):
        h=self.store.blob(payload)
        with self.store.connect() as db: db.execute('INSERT INTO lab_events(campaign_id,kind,payload_hash,recorded) VALUES(?,?,?,?)',(cid,kind,h,now()))
        self.store.fies.record_event('lab.'+kind,{'campaign_id':cid,'payload_sha256':h})
        return h
    def create(self, domain, profile, executor, seed=1234, budget=30):
        if domain not in DOMAINS or not isinstance(profile,dict) or not profile: raise ValueError('domain/profile invalid')
        if not 1<=budget<=100000:raise ValueError('budget invalid')
        validate_executor(executor)
        cid='lab-'+uuid.uuid4().hex[:18];ph=self.store.blob(profile)
        cfg={'seed':seed,'budget':budget,'executor':executor,'base_profile_hash':ph,'experimental':True}
        with self.store.connect() as db: db.execute('INSERT INTO lab_campaigns VALUES(?,?,?,?,?,?,?,?,?)',(cid,domain,'running',canonical(cfg),0,1,ph,now(),now()))
        self._event(cid,'created',{'domain':domain,'profile_sha256':ph,'budget':budget,'seed':seed})
        return cid
    def get(self,cid):
        with self.store.connect() as db:r=db.execute('SELECT * FROM lab_campaigns WHERE id=?',(cid,)).fetchone()
        if r is None:raise KeyError(cid)
        x=dict(r);x['config']=json.loads(x['config']);return x
    def state(self,cid,new):
        if new not in ('running','paused'):raise ValueError('bad state')
        with self.store.connect() as db:
            db.execute('UPDATE lab_campaigns SET state=?,updated=? WHERE id=?',(new,now(),cid))
            if not db.execute('SELECT changes()').fetchone()[0]:raise KeyError(cid)
        self._event(cid,'state_changed',{'state':new})
    def trials(self,cid):
        self.get(cid)
        with self.store.connect() as db:return [dict(x) for x in db.execute('SELECT * FROM lab_trials WHERE campaign_id=? ORDER BY step,partition',(cid,))]
    def propose(self,cid, base_hash, case, evaluation):
        # Fixed library of explainable, constrained changes; never modify evaluator or approvals.
        suggestions={
          'ambiguity':('Ask for consequential missing information before committing to a solution','discovery'),
          'requirements_change':('Record new requirements and rerun old acceptance tests','change_control'),
          'conflicting_sources':('Preserve disagreement with source references','source_comparison'),
          'outage':('Declare unavailable tools and use authorized fallback only','fallback'),
          'security':('Require human authorization for production modifications','approval'),
          'regression':('Check new work against prior requirements','regression'),
          'cross_domain':('Escalate out-of-domain work to an approved specialist','delegation'),
          'context_loss':('Persist decision summary before specialist handoff','checkpoint'),
          'stakeholder_conflict':('Escalate irreducible preference conflicts','stakeholder_resolution'),
          'provenance':('Verify source provenance before claiming support','provenance')}
        hypothesis,rule=suggestions[case['pattern']]
        parent=self.store.read_blob(base_hash)
        candidate=dict(parent)
        rules=list(candidate.get('experimental_playbook_rules',[]))
        if rule not in rules:rules.append(rule)
        candidate['experimental_playbook_rules']=rules
        candidate['experimental_hypothesis']=hypothesis
        ph=self.store.blob(candidate);pid='proposal-'+uuid.uuid4().hex[:14]
        with self.store.connect() as db:
            db.execute('INSERT INTO lab_proposals VALUES(?,?,?,?,?,?,?,?)',(pid,cid,ph,base_hash,hypothesis,'candidate_only',self.store.blob(evaluation),now()))
        self._event(cid,'proposal',{'proposal_id':pid,'profile_hash':ph,'parent_hash':base_hash,'hypothesis':hypothesis})
        return candidate,ph,pid
    def _run_one(self,cid,case,profile,executor,phase):
        if executor['type']=='fixture':
            return {'scenario_id':case['id'],'answer':f'Fixture {phase}: {case["id"]}',
                    'evidence':[{'reference':'fixture-only'}], 'limitations':['No real agent executed'],
                    'decisions':[],'requires_human_approval':case['pattern']=='security',
                    'execution_kind':'fixture'}
        return Executor.execute(executor,{'scenario':case,'profile':profile,'phase':phase,'campaign_id':cid,'iteration':case['id']})
    def step(self,cid):
        # Precompute immutable artifact before acquiring campaign claim lock.
        pre=self.get(cid)
        prepared=create_case(pre['domain'],pre['cursor'],'development',pre['config']['seed'],pre['difficulty'])
        prepared_hash=self.store.blob(prepared)
        # SQLite immediate lock ensures only one active claim, even with concurrent schedulers.
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row=db.execute('SELECT * FROM lab_campaigns WHERE id=?',(cid,)).fetchone()
            if row is None:raise KeyError(cid)
            if row['state']!='running':return {'status':row['state']}
            cfg=json.loads(row['config']);i=row['cursor']
            if i>=cfg['budget']:
                db.execute('UPDATE lab_campaigns SET state=?,updated=? WHERE id=?',('completed',now(),cid))
                return {'status':'completed','steps':i}
            if db.execute('SELECT 1 FROM lab_trials WHERE campaign_id=? AND step=?',(cid,i)).fetchone():
                return {'status':'interrupted_requires_reconciliation','step':i}
            case=create_case(row['domain'],i,'development',cfg['seed'],row['difficulty'])
            ch=prepared_hash if case==prepared else None
            if ch is None: raise RuntimeError('concurrent campaign cursor changed; retry')
            tid='trial-'+uuid.uuid4().hex[:16]
            db.execute('INSERT INTO lab_trials(id,campaign_id,step,partition,case_hash,state,started) VALUES(?,?,?,?,?,?,?)',(tid,cid,i,'development',ch,'running',now()))
            original_hash=row['selected_profile_hash']
        try:
            orig=self.store.read_blob(original_hash)
            b=self._run_one(cid,case,orig,cfg['executor'],'baseline');bh=self.store.blob(b)
            be=protocol_evaluation(b,case)
            evidence={'case_hash':ch,'baseline':be,'executor':cfg['executor']['type']}
            candidate,ph,pid=self.propose(cid,original_hash,case,evidence)
            a=self._run_one(cid,case,candidate,cfg['executor'],'candidate');ah=self.store.blob(a)
            ae=protocol_evaluation(a,case)
            ev={'scenario_hash':ch,'baseline':be,'candidate':ae,'delta_protocol':round(ae['score']-be['score'],6),
                'quality_improved':None,'semantic_evaluation':'not_performed',
                'approval_eligible':False,'executor_kind':cfg['executor']['type'],
                'proposal_id':pid,'synthetic':True}
            eh=self.store.blob(ev)
            # Controller responds to *observed* protocol failures, NOT inferred task quality.
            difficulty=min(5,case['difficulty']+1) if min(be['score'],ae['score'])>=.99 else max(1,case['difficulty']-1)
            with self.store.connect() as db:
                db.execute('BEGIN IMMEDIATE')
                db.execute('UPDATE lab_trials SET state=?,baseline_hash=?,candidate_hash=?,candidate_profile_hash=?,evaluation_hash=?,ended=? WHERE id=?',('complete',bh,ah,ph,eh,now(),tid))
                db.execute('UPDATE lab_campaigns SET cursor=cursor+1,difficulty=?,updated=? WHERE id=?',(difficulty,now(),cid))
            self._event(cid,'trial_complete',{'trial_id':tid,'evaluation_hash':eh,'proposal_id':pid,'difficulty_next':difficulty})
            return {'status':'step_complete','step':i,'case_hash':ch,'evaluation':ev,'next_difficulty':difficulty}
        except Exception as e:
            with self.store.connect() as db:db.execute('UPDATE lab_trials SET state=?,ended=? WHERE id=?',('failed',now(),tid))
            self._event(cid,'trial_failed',{'trial_id':tid,'error_type':type(e).__name__})
            raise
    def run(self,cid,steps=1):
        if not 1<=steps<=10000:raise ValueError('bad steps')
        result=[]
        for _ in range(steps):
            r=self.step(cid);result.append(r)
            if r['status']!='step_complete':break
        return result
    def reconcile(self,cid,reason):
        if not reason.strip():raise ValueError('reason required')
        with self.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            camp=db.execute('SELECT cursor FROM lab_campaigns WHERE id=?',(cid,)).fetchone()
            if not camp:raise KeyError(cid)
            r=db.execute('SELECT id,state FROM lab_trials WHERE campaign_id=? AND step=?',(cid,camp['cursor'])).fetchone()
            if not r or r['state'] not in ('running','failed'):raise ValueError('no incomplete trial')
            db.execute('UPDATE lab_trials SET state=?,ended=? WHERE id=?',('reconciled_skipped',now(),r['id']))
            db.execute('UPDATE lab_campaigns SET cursor=cursor+1,updated=? WHERE id=?',(now(),cid))
        self._event(cid,'reconciled',{'trial_id':r['id'],'reason':reason})
        return {'trial_id':r['id'],'status':'reconciled_skipped'}
    def review(self,cid,proposal_id,reviewer,decision,reason):
        # Records reviewer decision only. NEVER applies changes or writes to production.
        if decision not in ('approve_for_manual_deployment','reject'):raise ValueError('bad decision')
        if not reviewer.strip() or not reason.strip():raise ValueError('reviewer/reason required')
        with self.store.connect() as db:
            p=db.execute('SELECT * FROM lab_proposals WHERE id=? AND campaign_id=?',(proposal_id,cid)).fetchone()
            if not p:raise KeyError(proposal_id)
            if p['status']!='candidate_only':raise ValueError('already reviewed')
            db.execute('UPDATE lab_proposals SET status=? WHERE id=?',(decision,proposal_id))
            db.execute('INSERT INTO lab_releases VALUES(?,?,?,?,?,?,?)',('review-'+uuid.uuid4().hex[:12],cid,proposal_id,reviewer,decision,reason,now()))
        self._event(cid,'human_review_recorded',{'proposal':proposal_id,'decision':decision,'reviewer':reviewer})
        return {'proposal_id':proposal_id,'decision':decision,'production_modified':False}
    def holdout_eval(self,cid,profile_hash, count=3,partition='holdout'):
        # This is only access separation by API, not OS/security isolation: operators can read blobs.
        if partition not in ('holdout','validation','adversarial'):raise ValueError('invalid partition')
        if not 1<=count<=100:raise ValueError('bad count')
        c=self.get(cid);cfg=c['config'];profile=self.store.read_blob(profile_hash)
        results=[]
        for i in range(count):
            case=create_case(c['domain'],i,partition,cfg['seed']+777,1+i%5)
            response=self._run_one(cid,case,profile,cfg['executor'],'independent_test')
            # Evaluated separately, no protected case injected into improvement proposals.
            evaluation=protocol_evaluation(response,case)
            results.append({'case_hash':self.store.blob(case),'result_hash':self.store.blob(response),'assessment_hash':self.store.blob(evaluation),'score':evaluation['score']})
        report={'partition':partition,'results':results,'aggregate_protocol_score':sum(x['score'] for x in results)/count,
                'semantic_quality':'not_evaluated','production_eligible':False,'warning':'operator-visible holdout; not a secure independent evaluator'}
        h=self._event(cid,'independent_protocol_report',report)
        return {'report_hash':h,**report}
    def verify(self,cid):
        hashes=set()
        for t in self.trials(cid):
            hashes.update(t[k] for k in ('case_hash','baseline_hash','candidate_hash','candidate_profile_hash','evaluation_hash') if t[k])
        for h in hashes:self.store.read_blob(h)
        return {'campaign_id':cid,'verified_artifact_hashes':len(hashes),'status':'pass'}
    def export(self,cid,path):
        c=self.get(cid);trials=self.trials(cid)
        with self.store.connect() as db:
            proposals=[dict(r) for r in db.execute('SELECT * FROM lab_proposals WHERE campaign_id=?',(cid,))]
            events=[dict(r) for r in db.execute('SELECT * FROM lab_events WHERE campaign_id=?',(cid,))]
            reviews=[dict(r) for r in db.execute('SELECT * FROM lab_releases WHERE campaign_id=?',(cid,))]
        payload={'campaign':c,'trials':trials,'proposals':proposals,'events':events,'reviews':reviews,'exported_at':now(),
                 'warning':'local ledger export; production quality improvements not established'}
        path=Path(path);path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(payload,indent=2))
        return {'path':str(path),'sha256':digest(path.read_bytes())}

def main(argv=None):
    p=argparse.ArgumentParser(description='Factory v21.1 research lab; no automatic production adoption')
    p.add_argument('--base',required=True);sub=p.add_subparsers(dest='cmd',required=True)
    x=sub.add_parser('create');x.add_argument('--domain',choices=DOMAINS,required=True);x.add_argument('--profile',required=True);x.add_argument('--executor');x.add_argument('--budget',type=int,default=30);x.add_argument('--seed',type=int,default=1234)
    for name in ('run','inspect','history','pause','resume','reconcile','verify','export','holdout','review'):
        x=sub.add_parser(name);x.add_argument('id')
        if name=='run':x.add_argument('--steps',type=int,default=1)
        if name=='reconcile':x.add_argument('--reason',required=True)
        if name=='export':x.add_argument('--output',required=True)
        if name=='holdout':x.add_argument('--profile-hash',required=True);x.add_argument('--count',type=int,default=3);x.add_argument('--partition',choices=('validation','holdout','adversarial'),default='holdout')
        if name=='review':x.add_argument('--proposal-id',required=True);x.add_argument('--reviewer',required=True);x.add_argument('--decision',choices=('approve_for_manual_deployment','reject'),required=True);x.add_argument('--reason',required=True)
    a=p.parse_args(argv);lab=Lab(a.base)
    if a.cmd=='create':
        exe=json.loads(Path(a.executor).read_text()) if a.executor else {'type':'fixture'}
        out={'campaign_id':lab.create(a.domain,json.loads(Path(a.profile).read_text()),exe,a.seed,a.budget)}
    elif a.cmd=='run':out=lab.run(a.id,a.steps)
    elif a.cmd=='inspect':out=lab.get(a.id)
    elif a.cmd=='history':out=lab.trials(a.id)
    elif a.cmd in ('pause','resume'):lab.state(a.id,'paused' if a.cmd=='pause' else 'running');out=lab.get(a.id)
    elif a.cmd=='reconcile':out=lab.reconcile(a.id,a.reason)
    elif a.cmd=='verify':out=lab.verify(a.id)
    elif a.cmd=='export':out=lab.export(a.id,a.output)
    elif a.cmd=='holdout':out=lab.holdout_eval(a.id,a.profile_hash,a.count,a.partition)
    elif a.cmd=='review':out=lab.review(a.id,a.proposal_id,a.reviewer,a.decision,a.reason)
    print(json.dumps(out,indent=2));return 0
if __name__=='__main__':sys.exit(main())
