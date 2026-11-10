#!/usr/bin/env python3
"""FR-001 offline helper for the human reviewer/owner. Standard library + ssh-keygen only.

Run this on YOUR machine, not on the AI device. Subcommands:
  statement        build the canonical review statement you will sign
  owner-statement  build the canonical owner decision you will sign (different key!)
  verify           verify an exported evidence bundle against YOUR OWN public keys,
                   ignoring the device's trust registry (which the Principal can edit)
"""
import argparse
import base64
import hashlib
import json
import subprocess
import sys
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = "frozen-review/1"
NS_REVIEW = "outer-loop-frozen-review@v1"
NS_OWNER = "outer-loop-owner-authorization@v1"
EV_CANDIDATE = "frozen_review.candidate_registered"
EV_REVIEW = "frozen_review.review_recorded"
EV_OWNER = "frozen_review.owner_decision_recorded"


def canonical(v):
    return json.dumps(v, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def now():
    return datetime.now(timezone.utc).isoformat()


def write_exact(path, text):
    Path(path).write_text(text)  # no trailing newline: the signature covers exact bytes


def cmd_statement(a):
    req = json.loads(Path(a.packet).read_text())["request"]
    findings = json.loads(Path(a.findings).read_text())
    verdict = "pass" if findings and all(f.get("pass") is True for f in findings) else "fail"
    st = {"schema": SCHEMA, "type": "review", "request_id": req["request_id"], "project_id": req["project_id"],
          "artifact_commit_sha": req["artifact_commit_sha"], "artifact_sha256": req["artifact_sha256"],
          "criteria_sha256": req["criteria_sha256"], "reviewer_principal": a.reviewer_principal,
          "reviewer_session_id": a.session_id, "verdict": verdict, "findings": findings,
          "issued_at": now(), "nonce": uuid.uuid4().hex}
    write_exact(a.out, canonical(st))
    print(f"wrote {a.out} (verdict={verdict}). Sign it with:\n  ssh-keygen -Y sign -f <YOUR_REVIEWER_KEY> -n {NS_REVIEW} {a.out}")


def cmd_owner_statement(a):
    bundle = json.loads(Path(a.bundle).read_text())
    review = next(e for e in bundle["events"] if e["event_type"] == EV_REVIEW)["payload"]
    st = {"schema": SCHEMA, "type": "owner_authorization", "request_id": review["request_id"],
          "project_id": review["project_id"], "artifact_commit_sha": review["commit_sha"],
          "artifact_sha256": review["artifact_sha256"], "criteria_sha256": review["criteria_sha256"],
          "scope": "protected_promotion", "review_statement_sha256": review["statement_sha256"], "decision": a.decision,
          "owner_principal": a.owner_principal, "issued_at": now(), "nonce": uuid.uuid4().hex}
    write_exact(a.out, canonical(st))
    print(f"wrote {a.out}. Sign it with a DIFFERENT key than the reviewer key:\n"
          f"  ssh-keygen -Y sign -f <YOUR_OWNER_KEY> -n {NS_OWNER} {a.out}")


def ssh_verify(pubfile, principal, namespace, message, signature):
    parts = Path(pubfile).read_text().split()
    with tempfile.TemporaryDirectory() as td:
        allowed, sigf = Path(td) / "allowed", Path(td) / "s.sig"
        allowed.write_text(f"{principal} {parts[0]} {parts[1]}\n")
        sigf.write_text(signature)
        r = subprocess.run(["ssh-keygen", "-Y", "verify", "-f", str(allowed), "-I", principal, "-n", namespace,
                            "-s", str(sigf)], input=message.encode(), capture_output=True)
    return r.returncode == 0


def fingerprint(pubfile):
    blob = base64.b64decode(Path(pubfile).read_text().split()[1])
    return "SHA256:" + base64.b64encode(hashlib.sha256(blob).digest()).decode().rstrip("=")


def cmd_verify(a):
    bundle = json.loads(Path(a.bundle).read_text())
    ok = True

    def check(label, cond):
        nonlocal ok
        print(("PASS  " if cond else "FAIL  ") + label)
        ok = ok and bool(cond)

    cands = [e for e in bundle["events"] if e["event_type"] == EV_CANDIDATE]
    check("exactly one candidate_registered event", len(cands) == 1)
    if len(cands) != 1:
        return 1
    c = cands[0]["payload"]
    crit_sha = sha(canonical(sorted(c["criteria"], key=lambda x: x["id"])))
    check("criteria_sha256 recomputes from the recorded criteria", crit_sha == c["criteria_sha256"])
    rid = sha(canonical({"project_id": c["project_id"], "run_id": c["run_id"],
                         "artifact_commit_sha": c["artifact_commit_sha"], "artifact_sha256": c["artifact_sha256"],
                         "criteria_sha256": c["criteria_sha256"]}))
    check("request_id recomputes from its inputs", rid == c["request_id"] == bundle["request_id"])
    print(f"INFO  artifact check you must do yourself, in a clone of the repo:\n"
          f"      git ls-tree -r -z --full-tree {c['artifact_commit_sha']} | sha256sum   (expect {c['artifact_sha256']})")
    keys_differ = a.owner_pubkey is None or fingerprint(a.reviewer_pubkey) != fingerprint(a.owner_pubkey)
    check("reviewer key and owner key are different keys", keys_differ)

    def bound(obj):
        return all(obj.get(k) == c[k] for k in ("project_id", "artifact_commit_sha", "artifact_sha256",
                                                   "criteria_sha256", "request_id"))

    reviews = [e for e in bundle["events"] if e["event_type"] == EV_REVIEW]
    good_review = None
    for e in reviews:
        p = e["payload"]
        st = json.loads(p["statement"])
        good = (sha(p["statement"]) == p["statement_sha256"] and canonical(st) == p["statement"] and bound(st)
                and st["reviewer_principal"] == a.reviewer_principal
                and ssh_verify(a.reviewer_pubkey, a.reviewer_principal, NS_REVIEW, p["statement"], p["signature"]))
        check(f"review event {e['event_id']} (verdict={st.get('verdict')}) signed by YOUR reviewer key", good)
        if good and not good_review:
            good_review = p
    check("at least one review verified against your key", good_review is not None)
    if a.owner_pubkey:
        owners = [e for e in bundle["events"] if e["event_type"] == EV_OWNER]
        check("an owner decision exists", bool(owners))
        for e in owners:
            p = e["payload"]
            st = json.loads(p["statement"])
            good = (good_review is not None and sha(p["statement"]) == p["statement_sha256"]
                    and canonical(st) == p["statement"] and bound(st)
                    and st["review_statement_sha256"] == good_review["statement_sha256"]
                    and st["owner_principal"] == a.owner_principal
                    and ssh_verify(a.owner_pubkey, a.owner_principal, NS_OWNER, p["statement"], p["signature"]))
            check(f"owner event {e['event_id']} (decision={st.get('decision')}) signed by YOUR owner key", good)
    print("RESULT " + ("VERIFIED against your keys" if ok else "NOT VERIFIED"))
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("statement")
    s.add_argument("--packet", required=True)
    s.add_argument("--findings", required=True, help="JSON list of {acceptance_criterion_id,pass,reason,evidence_ref}")
    s.add_argument("--reviewer-principal", required=True)
    s.add_argument("--session-id", required=True)
    s.add_argument("--out", required=True)
    o = sub.add_parser("owner-statement")
    o.add_argument("--bundle", required=True)
    o.add_argument("--owner-principal", required=True)
    o.add_argument("--decision", choices=("authorize", "reject"), required=True)
    o.add_argument("--out", required=True)
    v = sub.add_parser("verify")
    v.add_argument("--bundle", required=True)
    v.add_argument("--reviewer-pubkey", required=True)
    v.add_argument("--reviewer-principal", required=True)
    v.add_argument("--owner-pubkey")
    v.add_argument("--owner-principal")
    a = ap.parse_args()
    if a.cmd == "statement":
        return cmd_statement(a)
    if a.cmd == "owner-statement":
        return cmd_owner_statement(a)
    if a.owner_pubkey and not a.owner_principal:
        ap.error("--owner-principal required with --owner-pubkey")
    return cmd_verify(a)


if __name__ == "__main__":
    sys.exit(main() or 0)
