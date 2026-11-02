import unittest
from lib import slugify

class T(unittest.TestCase):
    def test_punct(self): self.assertEqual(slugify('Hello, World!'), 'hello-world')
    def test_spaces(self): self.assertEqual(slugify('  a   b  '), 'a-b')
    def test_symbols(self): self.assertEqual(slugify('C++ & Python'), 'c-python')
    def test_empty(self): self.assertEqual(slugify(''), '')
    def test_digits(self): self.assertEqual(slugify('Top 10 Tips'), 'top-10-tips')
