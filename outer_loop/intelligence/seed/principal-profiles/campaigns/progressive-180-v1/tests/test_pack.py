import unittest, pathlib, sys, json, collections
ROOT=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
import campaign
class PackTest(unittest.TestCase):
 def test_count(self):
  m=campaign.manifest();self.assertEqual(len(m['scenario_files']),180)
  self.assertEqual(m['counts'],{'single':120,'cross':36,'self-improvement':24})
 def test_ids_unique(self):
  m=campaign.manifest();self.assertEqual(len(set(x['id'] for x in m['scenario_files'])),180)
 def test_hash_and_schema(self):
  for item in campaign.manifest()['scenario_files']:
   c=campaign.source(item['id']);self.assertEqual(c['id'],item['id']);self.assertTrue(c['events']);self.assertTrue(c['objective_checks']);self.assertTrue(c['independent_review']);self.assertEqual(c['evaluation_truth'],'not_gold')
 def test_domain_coverage(self):
  m=campaign.manifest();single=[campaign.source(x['id']) for x in m['scenario_files'] if x['path'].startswith('scenarios/single/')]
  self.assertEqual(len(collections.Counter(x['domains'][0] for x in single)),12)
  self.assertEqual(set(collections.Counter(x['domains'][0] for x in single).values()),{10})
 def test_stage_counts(self):
  counts=collections.Counter(x['stage'] for x in campaign.manifest()['scenario_files'])
  self.assertEqual(dict(counts),{1:10,2:30,3:80,4:36,5:24})
if __name__=='__main__':unittest.main()
