"""ORIGINAL handler as described in seed case SE-SW-001 (reproduced, not the real service)."""


class PaymentGatewayError(Exception):
    pass


def handle_payment(gateway, order):
    try:
        gateway.charge(order["id"], order["amount"])
    except Exception:
        return 200, {"status": "ok"}  # swallows the failure and reports success
    return 200, {"status": "ok"}
