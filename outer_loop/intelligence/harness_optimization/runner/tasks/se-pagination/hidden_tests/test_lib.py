import unittest
from lib import paginate

class T(unittest.TestCase):
    def test_first(self): self.assertEqual(paginate(list(range(10)), 1, 3), [0, 1, 2])
    def test_last_partial(self): self.assertEqual(paginate(list(range(10)), 4, 3), [9])
    def test_past_end(self): self.assertEqual(paginate(list(range(10)), 5, 3), [])
    def test_bad_page(self):
        with self.assertRaises(ValueError): paginate([1], 0, 3)
    def test_bad_size(self):
        with self.assertRaises(ValueError): paginate([1], 1, 0)
