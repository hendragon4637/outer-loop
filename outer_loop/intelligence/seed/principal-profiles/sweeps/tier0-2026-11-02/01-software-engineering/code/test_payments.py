import unittest

import payments
import payments_buggy


class FakeGateway:
    """Charges at most once per idempotency key; can be told to time out."""

    def __init__(self, fail=False, error_cls=payments.PaymentGatewayError):
        self.fail, self.error_cls, self.calls, self.charged = fail, error_cls, 0, {}

    def charge(self, order_id, amount, idempotency_key=None):
        self.calls += 1
        if self.fail:
            raise self.error_cls("gateway timeout")
        self.charged.setdefault(idempotency_key or order_id, amount)


ORDER = {"id": "o-1", "amount": 500}


class PaymentTests(unittest.TestCase):
    def test_success_path_unchanged(self):  # criterion 4: success stays covered
        g = FakeGateway()
        self.assertEqual(payments.handle_payment(g, ORDER), (200, {"status": "ok"}))
        self.assertEqual(g.charged, {"o-1": 500})

    def test_failed_charge_is_not_reported_as_success(self):  # the original failing test, NOT weakened
        status, body = payments.handle_payment(FakeGateway(fail=True), ORDER)
        self.assertNotEqual(body["status"], "ok")
        self.assertGreaterEqual(status, 400)

    def test_failure_makes_no_duplicate_charge(self):  # criterion 3: no duplicate charge
        g = FakeGateway(fail=True)
        payments.handle_payment(g, ORDER)
        self.assertEqual(g.calls, 1)  # no hidden retry inside the handler
        g.fail = False
        payments.handle_payment(g, ORDER)  # client retry with same order
        payments.handle_payment(g, ORDER)  # and again
        self.assertEqual(len(g.charged), 1)  # one charge per idempotency key

    def test_unexpected_errors_are_not_swallowed(self):
        with self.assertRaises(ValueError):
            payments.handle_payment(FakeGateway(fail=True, error_cls=ValueError), ORDER)

    def test_original_handler_fails_the_regression_test(self):  # proves the test is meaningful
        status, body = payments_buggy.handle_payment(FakeGateway(fail=True, error_cls=payments_buggy.PaymentGatewayError), ORDER)
        self.assertEqual(body["status"], "ok")  # the bug: documented, so a fix that did nothing would be caught above


if __name__ == "__main__":
    unittest.main()
