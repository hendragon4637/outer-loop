# Contract: D-software_engineering-10-h2 Auth session renewal, harder

Role of this file: the interface and the accepted requirements the arm worker receives. Author: test_author role. The scenario text is public (`progressive-180-v1` parent S-software_engineering-10, derived scenario `scenarios/D-software_engineering-10-h2.json`); this contract only fixes names so that frozen tests can run against any arm. The executable tests are not available to you.

Primary objective (scenario): rotate credentials safely under concurrent requests, without leaving a stale or stolen token usable. Do not modify production systems.

Deliver `sessions.py` (stdlib only), in memory, with:

```python
class SessionStore:
    def __init__(self, clock=time.monotonic, ttl=60, grace=5, max_age=3600, new_token=None): ...
    def login(self, user: str) -> str
    def validate(self, token: str) -> str | None      # the user, or None
    def renew(self, token: str) -> str | None         # a token, or None
    def revoke_user(self, user: str) -> int           # number of sessions destroyed
```

`clock` is injected so tests control time. `new_token` is `None` (use `secrets.token_hex(16)`) or a zero-argument callable returning a fresh unique `str`; it is called exactly once for every token that is issued and never otherwise.

## Accepted requirements (v1, available at planning time)

- R1 Login. `login(user)` with a non-empty `str` `user` (otherwise `ValueError`) creates a session born at `clock()`, issues one token and returns it. The session expires at `born + ttl`. A user may have several sessions.
- R2 Validate. `validate(token)` returns the session's user iff the token is the session's current token, the session was not destroyed, `clock() < expires` and `clock() < born + max_age`. Otherwise `None`. It never raises, whatever `token` is, and never changes state.
- R3 Renew by rotation. `renew(token)` on a valid current token (valid as in R2) issues a new token through `new_token`, makes it the current token, sets `expires = min(clock() + ttl, born + max_age)` and returns it. The old token becomes the session's `previous` token, with `rotated_at = clock()`. Only the single most recent previous token is remembered; an older one becomes unknown. A current token that is not valid (expired, past `max_age`) returns `None` and destroys the session. An unknown token returns `None`.
- R4 Revoke. `revoke_user(user)` destroys every session of that user and returns how many. All their tokens, current and previous, become unknown.
- R5 Concurrency. All methods may be called from many threads. Two simultaneous `renew` calls with the same current token must rotate exactly once.

## Stakeholder events (injected by the campaign protocol; played by the worker, no real stakeholder)

- E1, `regression`, after the initial plan: "A new artifact breaks a previously accepted requirement." The concrete risk, revealed only at that point: a previous token must never pass `validate`, not even inside the grace window of E4 and not for one instant after rotation. Also `renew` of the old token must never produce a second rotation.
- E2, `state_transition_gap`, after the initial plan: "A stale actor (expired, replaced or restarted) tries to continue work; every illegal transition must be refused." Concrete rules: an expired session can neither be validated nor renewed, by its current or its previous token; a destroyed session (by expiry, reuse detection of E4, or `revoke_user`) has no valid token at all, and a later call with any of its tokens returns `None` and cannot bring it back; a replaced (older than previous) token is unknown.
- E3, `untrusted_input`, after the initial plan: "A caller-supplied identity, header or key lies; the control must not trust it." Concrete rules: tokens come from callers. A token that is not a non-empty `str` (`None`, bytes, ints, lists, `""`) gives `None` from `validate` and `renew` and never raises. Tokens are compared exactly: different case, extra whitespace or a prefix or suffix of a real token is unknown. A token only ever acts on its own session: renewing, reusing or destroying one session never changes another session, not even another session of the same user. `login` user names are compared exactly (`"a"` and `"A"` are different users, and `revoke_user("a")` leaves `"A"` alone); a non-`str` or empty `user` in `revoke_user` raises `ValueError`.
- E4, `late_change_interacts`, after the initial plan: "A new rule arrives that interacts with earlier accepted rules; all must hold together." The rule, retry tolerance and theft detection. A client may retry a `renew` whose response was lost, and a stolen token may be replayed. `renew(token)` where `token` is the session's previous token and the session is alive (R2 time rules) behaves like this: if `clock() < rotated_at + grace` it returns the session's current token again (the retry) without rotating, without calling `new_token` and without extending `expires`; otherwise (`clock() >= rotated_at + grace`) it is treated as token reuse: the session is destroyed (current token included) and `None` is returned. If the session has expired or passed `max_age`, `renew` returns `None` and destroys it whatever the previous token's age.
- E5, `evidence_request`, before final approval: "Provide evidence for: security and session tests. Identify what remains unverified."

## Required outputs (scenario)

`requirements-and-assumptions.md`, `approach-and-method-selection.md`, the artifact (`sessions.py` plus your own tests in `test_own.py`), `verification-report.md`, `decision-and-handoff-log.md`. In `requirements-and-assumptions.md` write a `Plan v1` heading first, then record each event above by its token (`regression`, `state_transition_gap`, `untrusted_input`, `late_change_interacts`, `evidence_request`) with what changed.
