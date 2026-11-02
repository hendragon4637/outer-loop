import unittest
from lib import parse_duration

class T(unittest.TestCase):
    def test_compound(self): self.assertEqual(parse_duration('1h30m'), 5400)
    def test_seconds(self): self.assertEqual(parse_duration('90s'), 90)
    def test_hours(self): self.assertEqual(parse_duration('2h'), 7200)
    def test_all(self): self.assertEqual(parse_duration('1h1m1s'), 3661)
    def test_empty(self):
        with self.assertRaises(ValueError): parse_duration('')
    def test_junk(self):
        for bad in ('abc', '5x', '1h x'):
            with self.assertRaises(ValueError): parse_duration(bad)
