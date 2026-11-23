import unittest
from canary import normalize_tags


class CanaryAcceptance(unittest.TestCase):
    def test_empty(self):
        self.assertEqual(normalize_tags(" , , "), [])

    def test_normalize(self):
        self.assertEqual(normalize_tags(" Food, DATA, food "), ["data", "food"])

    def test_deduplicate_and_sort(self):
        self.assertEqual(normalize_tags("z, a, A,  b, Z"), ["a", "b", "z"])


if __name__ == "__main__":
    unittest.main()
