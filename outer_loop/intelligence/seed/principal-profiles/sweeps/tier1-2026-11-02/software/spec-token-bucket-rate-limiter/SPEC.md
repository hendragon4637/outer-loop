---
id: SPEC-token-bucket-rate-limiter
companions: []
sources: []
---

> **Canonical contract.** This SPEC is the complete contract for what to build, test, and validate. Produced by following the `bmad-method:bmad-spec` skill by hand in headless mode (the skill's `_bmad/scripts` helpers are not present in this repo).

# Token-bucket rate limiter (`ratelimit.py`)

## Why

A pilot feature with a small, fully testable contract, chosen to exercise the Principal's software path end to end (spec, tests first, implementation, PR, independent review). It stands in for any caller that must cap request rate per key while still allowing short bursts. Affected: any service that calls it; no real service uses it yet.

## Capabilities

- **CAP-1**
  - **intent:** A caller can ask whether an action costing N tokens is allowed for a key right now, and the limiter consumes the tokens only if it is.
  - **success:** With capacity 5 and a frozen clock, five `allow("k")` calls return True and the sixth returns False; a denied call consumes nothing.
- **CAP-2**
  - **intent:** Tokens refill continuously at a fixed rate up to the burst capacity.
  - **success:** With rate 2 tokens/s, capacity 5, empty bucket, advancing the clock by 1.5 s allows exactly 3 tokens' worth; advancing by 100 s never yields more than 5.
- **CAP-3**
  - **intent:** A caller can learn how long to wait before an action of cost N would be allowed.
  - **success:** `retry_after` returns 0 when allowed now, otherwise the exact seconds until enough tokens exist (e.g. 0.5 s for 1 token at 2/s from empty); returns `None` when cost exceeds capacity.
- **CAP-4**
  - **intent:** Time comes from an injectable clock so behaviour is deterministic under test.
  - **success:** Every behaviour above is verified with a fake clock and no sleeping; the default clock is `time.monotonic`.
- **CAP-5**
  - **intent:** Each key has an independent bucket.
  - **success:** Exhausting key "a" leaves key "b" at full capacity.

## Constraints

- Python standard library only; no third-party dependency.
- The limiter never sleeps or blocks; it only answers.
- A clock that moves backwards must not mint tokens or raise (treat elapsed time as zero).
- A cost greater than capacity can never be allowed (it would be unsatisfiable); cost must be positive.
- Invalid construction (rate <= 0, capacity <= 0) raises `ValueError`.
- Concurrent callers must not over-allow: `allow` is atomic per limiter.

## Non-goals

- Distributed or persistent state across processes.
- Async API, sliding-window or leaky-bucket variants.
- Eviction of idle keys (memory growth is the caller's concern).

## Success signal

The test suite derived from CAP-1 to CAP-5 and the constraints passes against the implementation, fails against a deliberately broken implementation (mutation check), and an independent reviewer finds no blocking defect.

## Assumptions

- Tokens are floats; cost defaults to 1.
- Buckets start full.
- Exceptions on bad `cost` (<= 0) are `ValueError`.

## Open Questions

- Should denied calls with an unsatisfiable cost (> capacity) raise instead of returning False? Spec chooses False plus `retry_after` = None.
