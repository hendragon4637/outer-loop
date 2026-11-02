import unittest
from lib import merge_intervals

class T(unittest.TestCase):
    def test_overlap(self): self.assertEqual(merge_intervals([(1, 3), (2, 6), (8, 10)]), [(1, 6), (8, 10)])
    def test_touch(self): self.assertEqual(merge_intervals([(1, 2), (2, 3)]), [(1, 3)])
    def test_unsorted(self): self.assertEqual(merge_intervals([(5, 6), (1, 2)]), [(1, 2), (5, 6)])
    def test_nested(self): self.assertEqual(merge_intervals([(1, 10), (2, 3)]), [(1, 10)])
    def test_empty(self): self.assertEqual(merge_intervals([]), [])
