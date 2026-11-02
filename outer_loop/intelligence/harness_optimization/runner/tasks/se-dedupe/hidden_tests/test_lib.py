import unittest
from lib import dedupe

class T(unittest.TestCase):
    def test_order(self): self.assertEqual(dedupe([3, 1, 3, 2, 1]), [3, 1, 2])
    def test_empty(self): self.assertEqual(dedupe([]), [])
    def test_strings(self): self.assertEqual(dedupe(['b', 'a', 'b', 'c', 'a']), ['b', 'a', 'c'])
    def test_no_mutation(self):
        src = [2, 2, 1]; dedupe(src); self.assertEqual(src, [2, 2, 1])
