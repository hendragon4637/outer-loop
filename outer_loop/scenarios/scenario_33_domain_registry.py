"""
Scenario 33 (domain registry): a new domain is a data change, not a code change.

  [1] `<base>/domains.json` adds domains and suggestion keywords on top of the built-ins;
      adding is idempotent, keeps the built-ins, and survives a reread.
  [2] it fails safe: a corrupt file, junk entries or a bad name never remove a built-in
      domain or break tagging.
  [3] a registered domain is usable end to end with no code change: a project can be tagged
      with it, a lesson of that domain reaches that project (and not others), suggestions use
      its keywords, and the calibration-project default list includes it.
  [4] the same through the real MCP layer in a subprocess (domains_add / domains_list).

Run:  python -m outer_loop.scenarios.scenario_33_domain_registry
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from .. import domain_suggest, policy_lifecycle as lc
from .scenario_20_cloud_findings_audit import _north_star, _seed_project


def _check(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def _raises(code: str, fn, *a, **kw):
    try:
        fn(*a, **kw)
    except lc.PolicyViolation as exc:
        _check(exc.code == code, f"expected {code}, got {exc.code}: {exc}")
        return
    raise AssertionError(f"expected {code}")


CLIENT = r'''
import asyncio, json
from outer_loop import mcp_server as m
def call(n, a=None):
    try:
        return json.loads(asyncio.run(m.mcp.call_tool(n, a or {}))[0].text)
    except Exception as e:
        return {"ERROR": str(e)[:300]}
out = {}
out["before"] = call("domains_list")
out["add"] = call("domains_add", {"domain": "legal-compliance", "keywords": ["contract", "privacy policy"]})
out["add_again"] = call("domains_add", {"domain": "legal-compliance"})
out["add_bad"] = call("domains_add", {"domain": "Bad Name!"})
out["after"] = call("domains_list")
out["tag"] = call("domains_apply", {"mapping": {"app-one": ["web-ui", "legal-compliance"]}})
out["get"] = call("policy_get_domain", {"project_id": "app-one"})
out["suggest"] = call("domains_suggest", {"project_ids": ["contract-review-tool"]})
print(json.dumps(out))
'''


def main() -> int:
    base = Path(tempfile.mkdtemp(prefix="ol-s33-"))
    try:
        print("[1] domains.json adds domains and keywords; idempotent; built-ins kept ...")
        _check(lc.registered_domains(base) == tuple(lc.KNOWN_DOMAINS), "with no file, the registry is the built-ins")
        r = lc.register_domain(base, "product-mgmt", keywords=["roadmap", "backlog grooming"])
        _check(r == {"domain": "product-mgmt", "added": True, "keywords": ["roadmap", "backlog grooming"]}, f"{r}")
        r2 = lc.register_domain(base, "product-mgmt", keywords=["roadmap", "user story"])
        _check(r2["added"] is False and r2["keywords"] == ["roadmap", "backlog grooming", "user story"], f"idempotent, keywords merge: {r2}")
        reg = lc.registered_domains(base)
        _check(set(lc.KNOWN_DOMAINS) <= set(reg) and "product-mgmt" in reg and len(reg) == len(set(reg)), f"{reg}")
        _check((base / lc.DOMAINS_FILE).is_file(), "stored as <base>/domains.json")
        r3 = lc.register_domain(base, "code")
        _check(r3["added"] is False and json.loads((base / lc.DOMAINS_FILE).read_text()).get("domains", []).count("code") == 0, "a built-in is not written to the file")
        print("    ok")

        print("[2] fails safe ...")
        _raises("BAD_DOMAIN", lc.register_domain, base, "Not Valid!")
        _raises("BAD_DOMAIN", lc.register_domain, base, "")
        (base / lc.DOMAINS_FILE).write_text("{ not json")
        _check(lc.registered_domains(base) == tuple(lc.KNOWN_DOMAINS), "a corrupt file leaves the built-ins")
        (base / lc.DOMAINS_FILE).write_text(json.dumps({"domains": ["ok-one", "BAD NAME", 7, None, "ok-one"], "keywords": {"ok-one": ["alpha", 3, ""], "BAD": ["x"], "docs": "oops"}}))
        reg = lc.registered_domains(base)
        _check("ok-one" in reg and reg.count("ok-one") == 1 and "BAD NAME" not in reg and set(lc.KNOWN_DOMAINS) <= set(reg), f"junk entries skipped: {reg}")
        _check(lc.domain_keywords(base).get("ok-one") == ("alpha",) and "BAD" not in lc.domain_keywords(base), f"{lc.domain_keywords(base)}")
        r4 = lc.register_domain(base, "sales", keywords=["quote"])
        _check(r4["added"] is True and "sales" in lc.registered_domains(base) and "ok-one" in lc.registered_domains(base), f"registering after junk keeps valid entries: {r4}")
        print("    ok")

        print("[3] a registered domain works end to end with no code change ...")
        lc.register_domain(base, "legal-compliance", keywords=["contract", "privacy policy"])
        _seed_project(base, "app", _north_star(["c0"]))
        _seed_project(base, "other", _north_star(["c0"]))
        lc.set_project_domains(base, "app", ["web-ui", "legal-compliance"])
        _check(lc.project_domains(base, "app") == ["web-ui", "legal-compliance"], "tag accepted")
        rule = "A clause that promises more than the contract text allows is wrong even when it reads smoothly."
        res = lc.seed_lessons(base, lessons=[{"rule": rule, "when": "a criterion about a contract clause", "dimensions": ["accuracy"]}],
                              domain="legal-compliance", origin="interview", approve=True, evidence="test")
        _check(len(res["activated"]) == 1 or len(res["created"]) == 1, f"{res}")
        got = lambda pid: {x["rule"] for x in lc.lessons_for_judge(base, pid, dimension="accuracy", query="a contract clause that promises more")}  # noqa: E731
        _check(rule in got("app") and rule not in got("other"), "only the tagged project receives the new domain's lesson")
        _seed_project(base, "contract-review-tool", _north_star(["c0"]))
        sug = domain_suggest.suggest(base, ["contract-review-tool"])
        _check("legal-compliance" in sug["contract-review-tool"]["suggested_all"], f"suggestion uses registry keywords: {sug['contract-review-tool']}")
        _check("legal-compliance" in lc.registered_domains(base), "included in the calibration default list")
        print("    ok")

        print("[4] through the MCP layer ...")
        mb = Path(tempfile.mkdtemp(prefix="ol-s33m-"))
        try:
            _seed_project(mb, "app-one", _north_star(["c0"]))
            _seed_project(mb, "contract-review-tool", _north_star(["c0"]))
            env = {**os.environ, "OUTER_LOOP_MCP_BASE_DIR": str(mb), "OUTER_LOOP_MCP_TRANSPORT": "stdio"}
            env.pop("OUTER_LOOP_MCP_TOKEN", None)
            res = subprocess.run([sys.executable, "-c", CLIENT], env=env, capture_output=True, text=True, timeout=300)
            _check(res.stdout.strip(), f"no output: {res.stderr[-800:]}")
            o = json.loads(res.stdout.strip().splitlines()[-1])
            _check("legal-compliance" not in o["before"]["domains"] and "code" in o["before"]["domains"], f"{o['before']}")
            _check(o["add"]["added"] is True and o["add_again"]["added"] is False, f"{o['add']} {o['add_again']}")
            _check("ERROR" in o["add_bad"] and "BAD_DOMAIN" in o["add_bad"]["ERROR"], f"{o['add_bad']}")
            _check("legal-compliance" in o["after"]["domains"], f"{o['after']}")
            _check(o["tag"] == {"tagged": 1, "unchanged": 0} and o["get"]["domains"] == ["web-ui", "legal-compliance"], f"{o['tag']} {o['get']}")
            _check("legal-compliance" in o["get"]["known_domains"], "policy_get_domain lists the registered domain")
            _check("legal-compliance" in o["suggest"]["contract-review-tool"]["suggested_all"], f"{o['suggest']}")
        finally:
            shutil.rmtree(mb, ignore_errors=True)
        print("    ok")

        print("\nPASS: domain registry -- a new domain is a data change (domains_add / domains.json), no code edit")
        return 0
    except AssertionError as exc:
        print(f"    FAIL: {exc}")
        return 1
    finally:
        shutil.rmtree(base, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
