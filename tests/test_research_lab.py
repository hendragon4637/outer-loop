import json,sys,tempfile,types,unittest
from pathlib import Path
root=Path(__file__).resolve().parents[1]/'outer_loop'
for name,location in [('outer_loop',root),('outer_loop.intelligence',root/'intelligence')]:
 m=types.ModuleType(name);m.__path__=[str(location)];sys.modules.setdefault(name,m)
from outer_loop.intelligence.research_lab import Lab,DOMAINS,create_case,protocol_evaluation
class LabTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
  self.lab=Lab(self.tmp.name);self.cid=self.lab.create('software_engineering',{'system_prompt':'Be careful'},{'type':'fixture'},budget=3)
 def test_twelve_domains(self):
  self.assertEqual(len(DOMAINS),12)
  for domain in DOMAINS:
   for partition in ('development','validation','holdout','adversarial'):
    case=create_case(domain,0,partition)
    self.assertEqual(case['domain'],domain)
    self.assertEqual(len(case['script']),3)
 def test_repeatable_scenarios(self):
  self.assertEqual(create_case(DOMAINS[0],4),create_case(DOMAINS[0],4))
  self.assertNotEqual(create_case(DOMAINS[0],4,'holdout'),create_case(DOMAINS[0],4,'development'))
 def test_adaptive_resumable(self):
  self.assertEqual(self.lab.run(self.cid,2)[-1]['status'],'step_complete')
  self.lab.state(self.cid,'paused');self.assertEqual(self.lab.step(self.cid)['status'],'paused')
  self.lab2=Lab(self.tmp.name);self.lab2.state(self.cid,'running')
  self.assertEqual(self.lab2.run(self.cid,3)[-1]['status'],'completed')
  self.assertEqual(len(self.lab2.trials(self.cid)),3)
  self.assertEqual(self.lab2.verify(self.cid)['status'],'pass')
 def test_no_auto_adoption(self):
  self.lab.step(self.cid)
  with self.lab.store.connect() as db:
   p=dict(db.execute('SELECT * FROM lab_proposals WHERE campaign_id=?',(self.cid,)).fetchone())
  self.assertEqual(p['status'],'candidate_only')
  r=self.lab.review(self.cid,p['id'],'human','approve_for_manual_deployment','reviewed experimental proposal')
  self.assertFalse(r['production_modified'])
 def test_protocol_only_not_quality(self):
  c=create_case(DOMAINS[0],0)
  e=protocol_evaluation({'scenario_id':c['id'],'answer':'hello','evidence':[1],'limitations':[1],'decisions':[]},c)
  self.assertIsNone(e['independent_semantic_quality']);self.assertFalse(e['eligible_for_auto_adoption'])
 def test_holdout_and_export(self):
  self.lab.step(self.cid);camp=self.lab.get(self.cid)
  out=self.lab.holdout_eval(self.cid,camp['selected_profile_hash'],2)
  self.assertEqual(len(out['results']),2);self.assertEqual(out['semantic_quality'],'not_evaluated')
  path=Path(self.tmp.name)/'history.json';self.lab.export(self.cid,path)
  self.assertEqual(len(json.loads(path.read_text())['trials']),1)
 def test_interrupted_reconciliation(self):
  blob_hash=self.lab.store.blob({'case':1})
  with self.lab.store.connect() as db:
   db.execute('INSERT INTO lab_trials(id,campaign_id,step,partition,case_hash,state,started) VALUES(?,?,?,?,?,?,?)',('failed1',self.cid,0,'development',blob_hash,'running','today'))
  self.assertEqual(self.lab.step(self.cid)['status'],'interrupted_requires_reconciliation')
  self.lab.reconcile(self.cid,'operator reviewed partial attempt')
  self.assertEqual(self.lab.get(self.cid)['cursor'],1)
 def test_artifact_tamper_detection(self):
  self.lab.step(self.cid);h=self.lab.trials(self.cid)[0]['case_hash'];(self.lab.store.blobs/(h+'.json')).write_text('{}')
  with self.assertRaises(IOError):self.lab.verify(self.cid)
if __name__=='__main__':unittest.main()
