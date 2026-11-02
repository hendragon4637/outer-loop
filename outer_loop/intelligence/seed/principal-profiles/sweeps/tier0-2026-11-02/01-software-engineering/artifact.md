# SE-SW-001 — payment handler reports success on a failed charge

Worker role: Claude in the Principal's own session (human device). Method per playbook 01 step 5 (bug/regression): reproduce with a test, fix, then independent review. Matt Pocock `diagnosing-bugs` and `code-review` are visible on the account but were **not invoked** (one-shot paper task). Spec Kit excluded by owner; BMAD not needed for a one-function fix (no-framework rule: small task goes straight to the minimal tool, same gates).

## Root cause
`handle_payment` wraps `gateway.charge()` in `except Exception: return {"status": "ok"}`. Two defects:
1. **Swallowed exception**: `PaymentGatewayError` (and everything else) is caught and discarded.
2. **False success contract**: the caller receives HTTP 200 `{"status":"ok"}` for a charge that did not complete (gateway timeout), so the order proceeds unpaid, and the broad `except` hides programming errors too.

## Smallest safe patch (`code/payments.py`)
- Catch only `PaymentGatewayError`; return `502 {"status":"error","reason":"payment_not_confirmed"}`. Failure semantics preserved: callers can distinguish failure from success. Other exceptions propagate.
- A timeout is ambiguous (the gateway may have charged), so the message is "not confirmed", never "ok", and the handler does **not** retry. The order id is passed as an idempotency key so a client retry cannot double-charge.
- Log only order id and error class. No payload, no card data.
- The failing test `test_failed_charge_is_not_reported_as_success` is unchanged and kept.

## Regression tests (`code/test_payments.py`)
success path unchanged; failed charge is not success and status >= 400; failure causes exactly one gateway call and repeated client retries yield one charge per idempotency key; unexpected errors are not swallowed; the original handler (`payments_buggy.py`) is shown to fail the regression assertion.

## Residual risks / for the human
The real gateway client must honour `idempotency_key`; this is assumed, not verified. Reconciling "not confirmed" charges later (gateway lookup) is out of scope. Merge needs human approval; independent code review pending (Outer Loop / owner).
