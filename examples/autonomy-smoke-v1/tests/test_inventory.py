import unittest
from inventory import Inventory


class InventorySmokeAcceptance(unittest.TestCase):
    def test_initial_availability(self):
        self.assertEqual(Inventory({"a": 5}).available("a"), 5)

    def test_reservation_deducts(self):
        inv = Inventory({"a": 5})
        receipt = inv.reserve("r1", "a", 2)
        self.assertEqual(receipt["quantity"], 2)
        self.assertEqual(inv.available("a"), 3)

    def test_idempotency(self):
        inv = Inventory({"a": 5})
        first = inv.reserve("r1", "a", 2)
        self.assertEqual(inv.reserve("r1", "a", 2), first)
        self.assertEqual(inv.available("a"), 3)

    def test_insufficient_stock(self):
        inv = Inventory({"a": 1})
        with self.assertRaises(ValueError): inv.reserve("r1", "a", 2)
        self.assertEqual(inv.available("a"), 1)

    def test_nonpositive_quantity(self):
        inv = Inventory({"a": 5})
        for q in (0, -1):
            with self.assertRaises(ValueError): inv.reserve("r1", "a", q)

    def test_release_restores_once(self):
        inv = Inventory({"a": 5})
        inv.reserve("r1", "a", 2)
        inv.release("r1")
        inv.release("r1")
        self.assertEqual(inv.available("a"), 5)

    def test_conflicting_idempotency_key_fails(self):
        inv = Inventory({"a": 5})
        inv.reserve("r1", "a", 1)
        with self.assertRaises(ValueError): inv.reserve("r1", "a", 2)

    def test_unknown_item_rejected(self):
        inv = Inventory({"a": 5})
        with self.assertRaises(ValueError): inv.reserve("r1", "missing", 1)
