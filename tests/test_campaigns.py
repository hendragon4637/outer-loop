import json
import tempfile
import unittest
from pathlib import Path
# Import submodule without eagerly loading optional LangGraph production dependencies.
import sys, types
root = Path(__file__).resolve().parents[1] / 'outer_loop'
for name, location in [('outer_loop',root),('outer_loop.intelligence',root/'intelligence')]:
    mod=types.ModuleType(name);mod.__path__=[str(location)];sys.modules.setdefault(name,mod)
from outer_loop.intelligence.campaigns import CampaignStore, DOMAINS, scenario, step, run

class CampaignTests(unittest.TestCase):
    def setUp(self):
        # Historical executor tests exercise the legacy command path, which strict refuses by design.
        import os; self._g = os.environ.get('OUTER_LOOP_RUNTIME_GUARDS'); os.environ['OUTER_LOOP_RUNTIME_GUARDS'] = 'observe'
        self.addCleanup(lambda: os.environ.pop('OUTER_LOOP_RUNTIME_GUARDS', None) if self._g is None else os.environ.__setitem__('OUTER_LOOP_RUNTIME_GUARDS', self._g))
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.store=CampaignStore(self.tmp.name)
        self.cid=self.store.create('software_engineering',{'system_prompt':'Use evidence'},limit=3)
    def test_domain_templates(self):
        for domain in DOMAINS:
            case=scenario(domain,0)
            self.assertTrue(case['synthetic']);self.assertEqual(case['domain'],domain)
    def test_iterations_and_completion(self):
        results=run(self.store,self.cid,4)
        self.assertEqual([x['status'] for x in results],['completed_iteration']*3+['completed'])
        self.assertEqual(len(self.store.history(self.cid)),3)
        h=self.store.history(self.cid)[0]
        self.assertEqual(self.store.read_blob(h['assessment_blob'])['candidate']['independent_domain_quality'],'not_evaluated')
        self.assertEqual(self.store.get(self.cid)['status'],'completed')
    def test_pause_resume(self):
        self.store.set_status(self.cid,'paused')
        self.assertEqual(step(self.store,self.cid)['status'],'paused')
        self.store.set_status(self.cid,'running')
        self.assertEqual(step(self.store,self.cid)['status'],'completed_iteration')
    def test_hash_tamper(self):
        h=self.store.blob({'a':1});p=self.store.blobs/(h+'.json');p.write_text('{"a":2}')
        with self.assertRaises(IOError):self.store.read_blob(h)
    def test_failed_executor_recovery(self):
        bad=self.store.create('software_engineering',{'system_prompt':'x'},
                              {'type':'command','argv':['/bin/false']},limit=2)
        with self.assertRaises(RuntimeError):step(self.store,bad)
        self.assertEqual(step(self.store,bad)['status'],'interrupted_requires_reconciliation')
        self.store.reconcile_failed(bad,reason='sandbox failure; preserve trace')
        self.assertEqual(self.store.get(bad)['iteration'],1)
        self.assertEqual(self.store.history(bad)[0]['status'],'reconciled_skipped')
    def test_requires_explicit_command(self):
        with self.assertRaises(ValueError):self.store.create('software_engineering',{'x':1},{'type':'command','argv':['python']})
    def test_no_production_adoption(self):
        step(self.store,self.cid)
        self.assertTrue(all(p['status']=='candidate_only' for p in self._proposals()))
    def _proposals(self):
        with self.store.connect() as c:return [dict(x) for x in c.execute('SELECT * FROM proposals')]
if __name__=='__main__':unittest.main()
