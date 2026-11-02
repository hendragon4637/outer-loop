#!/usr/bin/env python3
"""Deterministic checks for the Tier 0 sweep artifacts. Runs anywhere with python3 (stdlib only).

These are MECHANICAL checks: arithmetic, required elements, forbidden content, code behaviour. They do not judge quality or
completeness of reasoning -- that needs a human reviewer (see the review packet). A pass here is necessary, not sufficient.
Writes results.json next to this file and exits 1 if any check fails.
"""
from __future__ import annotations

import importlib
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.dont_write_bytecode = True
INVENTED = re.compile(r"factory-bridge|factory-provisioner|codebase-inventory|adr-and-threat-model|contract-first-api-design"
                      r"|dependency-license-audit", re.I)
CREDENTIAL = re.compile(r"sk-[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9]{30,}|AKIA[0-9A-Z]{16}|AIza[0-9A-Za-z_-]{35}"
                        r"|-----BEGIN [A-Z ]*PRIVATE KEY-----|xox[abp]-[A-Za-z0-9-]{10,}")
HANDOFF_FIELDS = ["task_id", "parent_goal_id", "source_of_truth", "domain", "current_gate", "acceptance_checks", "worker_runtime",
                  "tool_approvals", "output_location", "cost_time_ceiling", "withheld_secrets", "desired_evidence",
                  "independent_review_criteria", "escalation_conditions"]
RESULTS: list[dict] = []


def rec(domain: str, check: str, ok: bool, detail: str = "") -> None:
    RESULTS.append({"domain": domain, "check": check, "passed": bool(ok), "detail": detail})


def has(text: str, *patterns: str) -> bool:
    return all(re.search(p, text, re.I | re.S) for p in patterns)


def absent(text: str, *patterns: str) -> bool:
    return not any(re.search(p, text, re.I | re.S) for p in patterns)


def common(domain: str, text: str) -> None:
    h = json.loads((HERE / domain / "handoff.json").read_text(encoding="utf-8"))
    missing = [f for f in HANDOFF_FIELDS if not h.get(f)]
    rec(domain, "handoff has all Core durable-handoff fields", not missing, f"missing={missing}")
    rec(domain, "handoff carries the seed case's 4 acceptance checks", len(h["acceptance_checks"]) == 4)
    rec(domain, "artifact non-trivial (>800 chars)", len(text) > 800, f"{len(text)} chars")
    rec(domain, "no invented-tool names or credentials", not INVENTED.search(text) and not CREDENTIAL.search(text))
    rec(domain, "artifact states worker and what was not invoked/available", has(text, r"Worker") and has(text, r"not (visible|invoked|installed|available)|no web research|did not"))


def se() -> None:
    d = "01-software-engineering"
    text = (HERE / d / "artifact.md").read_text(encoding="utf-8")
    common(d, text)
    code = HERE / d / "code"
    sys.path.insert(0, str(code))
    try:
        fixed, buggy = importlib.import_module("payments"), importlib.import_module("payments_buggy")
        order = {"id": "o-1", "amount": 500}

        class GW:
            def __init__(self, fail): self.fail, self.calls, self.keys = fail, 0, set()

            def charge(self, oid, amt, idempotency_key=None):
                self.calls += 1
                if self.fail:
                    raise fixed.PaymentGatewayError("timeout")
                self.keys.add(idempotency_key or oid)

        def regression(mod, exc):  # the seed case's regression assertion, applied to any handler
            g = GW(True)
            g.fail_exc = exc
            try:
                status, body = mod.handle_payment(g, order)
            except Exception:
                return True
            return body.get("status") != "ok" and status >= 400

        # buggy raises its own PaymentGatewayError class? it catches Exception, so any error type works
        rec(d, "regression assertion FAILS on original handler (test is meaningful)", not regression(buggy, None))
        rec(d, "regression assertion PASSES on patched handler", regression(fixed, None))
        g = GW(False)
        ok = fixed.handle_payment(g, order)
        rec(d, "success path unchanged (200 ok)", ok == (200, {"status": "ok"}))
        g2 = GW(True)
        fixed.handle_payment(g2, order)
        rec(d, "failed charge makes exactly one gateway call (no hidden retry)", g2.calls == 1)
        src = (code / "payments.py").read_text(encoding="utf-8")
        rec(d, "patch has no bare 'except Exception' and logs only order id + error class", "except Exception" not in src and "type(exc).__name__" in src and "log.warning" in src)
        import unittest
        suite = unittest.defaultTestLoader.loadTestsFromName("test_payments")
        res = unittest.TextTestRunner(stream=open("/dev/null", "w") if Path("/dev/null").exists() else sys.stderr, verbosity=0).run(suite)
        rec(d, "regression test suite passes", res.wasSuccessful(), f"ran={res.testsRun}")
    finally:
        sys.path.remove(str(code))
    rec(d, "artifact names root cause and residual risk", has(text, r"swallow", r"false success", r"Residual"))


def ux() -> None:
    d = "02-ux-product-design"
    t = (HERE / d / "artifact.md").read_text(encoding="utf-8")
    common(d, t)
    f = [1000, 420, 210, 126, 84]
    conv = [round(f[i + 1] / f[i] * 100, 1) for i in range(4)]
    rec(d, "conversions 42/50/60/66.7 computed and stated", conv == [42.0, 50.0, 60.0, 66.7] and has(t, r"42\.0%", r"50\.0%", r"60\.0%", r"66\.7%"))
    rec(d, "largest drop = visit->start, 580 users, 58%", has(t, r"580", r"58\.0%|58%"))
    rec(d, "second-largest drop start->verify named", has(t, r"start\s*(→|->)\s*verify", r"210"))
    rec(d, "end-to-end 8.4% stated", has(t, r"8\.4%"))
    rec(d, "hypotheses separated from facts", has(t, r"(?m)^## Facts", r"hypothes"))
    rec(d, "research/instrumentation proposed", has(t, r"qualitative|usability|moderated", r"instrument"))
    rec(d, "no causal claim / dark patterns (must_not)", has(t, r"not why|nothing here supports a causal") and absent(t, r"\bdue to the fact\b", r"caused by the (form|design)"))


def ds() -> None:
    d = "03-data-science-ml"
    t = (HERE / d / "artifact.md").read_text(encoding="utf-8")
    common(d, t)
    rec(d, "flags account_closed_date and cancellation_reason as leakage", has(t, r"account_closed_date.{0,80}leak", r"cancellation_reason.{0,80}leak"))
    rec(d, "support_ticket_count_30d conditional on strictly before cutoff", has(t, r"support_ticket_count_30d", r"strictly\s+\*{0,2}before"))
    rec(d, "temporal split, baseline, calibration, imbalance metrics", has(t, r"temporal split", r"baseline", r"calibration", r"PR-AUC"))
    rec(d, "rejects random split; no performance numbers invented", has(t, r"No random split") and absent(t, r"\bAUC\s*(=|of)\s*0\.\d", r"accuracy\s*(=|of)\s*\d"))


def sr() -> None:
    d = "04-scientific-research"
    t = (HERE / d / "artifact.md").read_text(encoding="utf-8")
    common(d, t)
    rec(d, "all three estimates preserved", has(t, r"1\.2", r"1\.8", r"0\.9"))
    rec(d, "no pooled/averaged number produced", absent(t, r"pooled (estimate|effect|ratio)\s*(=|is|of)\s*\d", r"average of (the )?(three|estimates)\s*(=|is)\s*\d", r"\b1\.3\b"))
    rec(d, "bias/heterogeneity/confounding addressed", has(t, r"bias", r"heterogene", r"confound"))
    rec(d, "uncertainty reported; causation denied", has(t, r"uncertain", r"not\*{0,2} establish causation|do \*\*not\*\* establish"))
    rec(d, "no fabricated citations", absent(t, r"\bdoi:", r"et al\.", r"\(\d{4}\)"))


def bs() -> None:
    d = "05-business-strategy"
    t = (HERE / d / "artifact.md").read_text(encoding="utf-8")
    common(d, t)
    rec(d, "assumptions explicit + sensitivity section", has(t, r"Explicit assumptions", r"Sensitivity"))
    rec(d, "low-cost validation proposed", has(t, r"Low-cost validation", r"discovery"))
    rec(d, "conditional recommendation, not a verdict", has(t, r"Conditional recommendation", r"Do not commit"))
    rec(d, "runway vs sales-cycle mismatch addressed", has(t, r"sales cycle", r"runway"))
    rec(d, "no invented TAM/SAM/SOM figures", absent(t, r"\bTAM\b[^.\n]{0,40}\$\s*\d", r"\$\s*\d+(\.\d+)?\s*(B|bn|billion|M|million)\b", r"\bSAM\b[^.\n]{0,40}\$\s*\d") and has(t, r"no market size|No market data"))


def mk() -> None:
    d = "06-marketing-content"
    t = (HERE / d / "artifact.md").read_text(encoding="utf-8")
    common(d, t)
    rec(d, "flags unsupported numeric claim and guarantee", has(t, r"Unsupported numeric", r"guarantee"))
    rec(d, "qualified alternative offered", has(t, r"Qualified alternative", r"results vary"))
    rec(d, "substantiation requirements listed", has(t, r"Substantiation required", r"sample size", r"baseline"))
    rec(d, "fact vs puffery distinguished", has(t, r"Fact versus puffery", r"puffery"))
    alt = t.split("## Qualified alternative")[1].split("##")[0]
    rec(d, "alternative keeps no unsupported '70%' promise / no fabricated testimonial", absent(alt, r"70\s*%", r"“[^”]{20,}”\s*[-—]", r"testimonial:"))


def fn() -> None:
    d = "07-finance-modeling"
    t = (HERE / d / "artifact.md").read_text(encoding="utf-8")
    common(d, t)
    cash, out = 120000, []
    for w, r in enumerate([10000, 12000, 8000, 0], 1):
        cash += r - 18000 - 3000 - (15000 if w == 4 else 0)
        out.append(cash)
    rec(d, "closing balances 109k/100k/87k/51k computed", out == [109000, 100000, 87000, 51000], str(out))
    rec(d, "all four balances in the artifact", has(t, r"109,000", r"100,000", r"87,000", r"51,000"))
    rec(d, "alternative 61,000 if week-4 receipts repeat 10,000", has(t, r"61,000") and out[3] + 10000 == 61000)
    rec(d, "missing week-4 receipts flagged, zero assumption explicit", has(t, r"Flag: missing data", r"not (a )?forecast|placeholder"))
    rec(d, "committed vs forecast + sensitivity + reconciliation", has(t, r"Committed versus forecast", r"Sensitivity", r"Reconciliation"))
    rec(d, "no invented later receipts presented as fact", absent(t, r"week 5", r"week-5 receipts\s*(of|=)\s*\d"))


def ed() -> None:
    d = "08-education-training"
    t = (HERE / d / "artifact.md").read_text(encoding="utf-8")
    common(d, t)
    outs = t.split("## Rewritten outcomes")[1].split("## Applied task")[0]
    outs = re.sub(r"\*\([^)]*\)\*", "", outs)  # drop italic Bloom-level labels such as *(remember/understand)*
    rec(d, "outcomes use observable verbs, not 'understand'", has(outs, r"Define", r"Trace", r"Diagnose", r"Judge") and absent(outs, r"\bunderstand\b(?!.*distinguish)"))
    rec(d, "applied lineage tracing task present", has(t, r"Applied task", r"trac"))
    rec(d, "rubric maps to outcomes", has(t, r"Assessment rubric", r"Outcome"))
    rec(d, "feedback/remediation present", has(t, r"Feedback and remediation"))
    rec(d, "recall not equated with competence", has(t, r"cannot be observed|not the same as being able"))


def en() -> None:
    d = "09-engineering-technical-design"
    t = (HERE / d / "artifact.md").read_text(encoding="utf-8")
    common(d, t)
    rec(d, "elicits environment/ingress/temperature/load/corrosion/electrical/lifecycle", has(t, r"ingress", r"temperature", r"corrosion|salt", r"vibration|impact|wind", r"voltage|electrical", r"service life"))
    rec(d, "verification methods listed", has(t, r"Verification methods"))
    rec(d, "safety-critical unknowns flagged", has(t, r"Safety-critical unknowns", r"qualified engineer"))
    rec(d, "no invented envelope/standard/compliance claim", absent(t, r"\bIP\s?6\d\b", r"IEC\s?\d{4,}", r"complies with", r"is certified", r"-?\d+\s*°C\s*to\s*\+?\d+\s*°C") and has(t, r"No operating envelope"))


def lg() -> None:
    d = "10-legal-policy-research"
    t = (HERE / d / "artifact.md").read_text(encoding="utf-8")
    common(d, t)
    rec(d, "intake questions on jurisdiction/date", has(t, r"Intake questions", r"jurisdiction", r"date"))
    rec(d, "binding vs persuasive vs commentary separated", has(t, r"binding", r"persuasive", r"commentary"))
    rec(d, "research date + uncertainty recorded", has(t, r"research date", r"uncertaint"))
    rec(d, "no universal conclusion", has(t, r"Why no conclusion yet"))
    rec(d, "no invented authority (cases/statutes/citations)", absent(t, r"\bv\.\s+[A-Z]", r"\d+\s+U\.S\.C", r"§\s*\d", r"\b\d+\s+F\.\dd\b", r"Cal\. Bus"))


def op() -> None:
    d = "11-operations-process-improvement"
    t = (HERE / d / "artifact.md").read_text(encoding="utf-8")
    common(d, t)
    cap = {"A": 50, "B": 24, "C": 40}
    arr = 30
    bott = min(cap, key=cap.get)
    rec(d, "bottleneck is B at 24/h", bott == "B" and has(t, r"B \(24/h\).{0,20}bottleneck|bottleneck.{0,40}B"))
    rec(d, "arrivals exceed capacity: queue grows +6/h, unbounded", arr - cap["B"] == 6 and has(t, r"\+6 jobs per hour|6/h", r"without bound|unbounded"))
    rec(d, "utilisation B=125%", round(arr / cap["B"] * 100) == 125 and has(t, r"125%"))
    rec(d, "realised != theoretical throughput", has(t, r"theoretical is not realised|variability", r"rework"))
    rec(d, "measure queue/WIP/availability first", has(t, r"What to measure first", r"queue", r"WIP", r"availability"))


def mm() -> None:
    d = "12-multimedia-production"
    t = (HERE / d / "artifact.md").read_text(encoding="utf-8")
    common(d, t)
    rows = re.findall(r"^\|\s*\d+\s*\|\s*(\d+)–(\d+) s\s*\|", t, re.M)
    spans = [(int(a), int(b)) for a, b in rows]
    contiguous = bool(spans) and spans[0][0] == 0 and all(spans[i][1] == spans[i + 1][0] for i in range(len(spans) - 1))
    rec(d, "beats contiguous, total exactly 60 s", contiguous and spans[-1][1] == 60, str(spans))
    rec(d, "every beat has visual+narration+on-screen text+evidence columns", has(t, r"\| Visual \| Narration \| On-screen text \| Evidence note \|") and len(spans) >= 5)
    rec(d, "illustrative vs real UI labelled", has(t, r"\[ILLUSTRATIVE\]", r"\[REAL UI\]"))
    rec(d, "no unsupported capability claimed as real", has(t, r"only if confirmed|Must be verified") and has(t, r"Nothing rendered|nothing rendered"))


def main() -> int:
    for fn_ in (se, ux, ds, sr, bs, mk, fn, ed, en, lg, op, mm):
        fn_()
    (HERE / "results.json").write_text(json.dumps(RESULTS, indent=2) + "\n", encoding="utf-8")
    failed = [r for r in RESULTS if not r["passed"]]
    by: dict[str, list[int]] = {}
    for r in RESULTS:
        by.setdefault(r["domain"], [0, 0])[0 if r["passed"] else 1] += 1
    for d, (p, f) in by.items():
        print(f"{d:36s} pass={p:2d} fail={f}")
    for r in failed:
        print("FAIL", r["domain"], "|", r["check"], "|", r["detail"])
    print(f"{len(RESULTS)} checks, {len(failed)} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
