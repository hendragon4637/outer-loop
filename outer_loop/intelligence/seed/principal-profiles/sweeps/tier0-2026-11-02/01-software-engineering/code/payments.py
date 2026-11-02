"""Smallest safe patch for SE-SW-001: failure is reported as failure; no blind retry; no card data in logs."""
import logging

log = logging.getLogger("payments")


class PaymentGatewayError(Exception):
    pass


def handle_payment(gateway, order):
    try:
        # the order id doubles as idempotency key, so a client retry can never charge twice
        gateway.charge(order["id"], order["amount"], idempotency_key=order["id"])
    except PaymentGatewayError as exc:
        # log the order id and error class only; never the payload (may hold card data)
        log.warning("charge failed order=%s error=%s", order["id"], type(exc).__name__)
        # a timeout may or may not have charged: report 'not confirmed', never 'ok'
        return 502, {"status": "error", "reason": "payment_not_confirmed"}
    return 200, {"status": "ok"}
