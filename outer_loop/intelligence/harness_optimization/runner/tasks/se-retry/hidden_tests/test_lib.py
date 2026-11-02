import unittest
from lib import retry

class T(unittest.TestCase):
    def test_succeeds_on_third(self):
        calls = []
        @retry(3)
        def f():
            calls.append(1)
            if len(calls) < 3: raise ValueError('x')
            return 'ok'
        self.assertEqual(f(), 'ok'); self.assertEqual(len(calls), 3)
    def test_exhausts(self):
        calls = []
        @retry(2)
        def f():
            calls.append(1); raise RuntimeError('boom')
        with self.assertRaises(RuntimeError): f()
        self.assertEqual(len(calls), 2)
    def test_keyboard_interrupt(self):
        calls = []
        @retry(3)
        def f():
            calls.append(1); raise KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt): f()
        self.assertEqual(len(calls), 1)
