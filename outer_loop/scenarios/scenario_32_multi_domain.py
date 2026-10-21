"""
Scenario 32 (multi-domain projects): a project can carry several domain tags.

  [1] the new domains exist and old single-tag files still read correctly.
  [2] a project tagged web-ui + finance + code receives lessons of each of those domains
      and none of an unrelated one; set_project_domain replaces; duplicates are folded; a bad
      tag, an empty list and too many tags are refused.
  [3] domains_apply takes strings or lists, validates everything before writing, and a
      retry skips projects that already carry the tags (a timed-out apply is cheap to repeat).
  [4] suggestions: `suggested` behaves as before; `suggested_all` adds subject domains and
      always `code`; nothing is written.
  [5] the same through the real MCP layer in a subprocess.

Run:  python -m outer_loop.scenarios.scenario_32_multi_domain
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from .. import domain_suggest, git_ops, policy_lifecycle as lc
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
    except (ValueError, FileNotFoundError) as exc:
        _check(code in str(exc), f"expected {code!r} in {exc}")
        return
    raise AssertionError(f"expected {code}")


def _lesson(n: str) -> dict:
    return {"rule": f"A figure that disagrees with its own source is wrong even when it looks plausible ({n}).", "when": f"a criterion about {n}", "dimensions": ["accuracy"]}


CLIENT = r'''
import asyncio, json
from outer_loop import mcp_server as m
def call(n, a=None):
    try:
        return json.loads(asyncio.run(m.mcp.call_tool(n, a or {}))[0].text)
    except Exception as e:
        return {"ERROR": str(e)[:300]}
out = {}
out["set_multi"] = call("policy_set_domain", {"project_id": "app-one", "domains": ["web-ui", "finance", "code"]})
out["get"] = call("policy_get_domain", {"project_id": "app-one"})
out["set_single"] = call("policy_set_domain", {"project_id": "app-one", "domain": "gaming"})
out["set_none"] = call("policy_set_domain", {"project_id": "app-one"})
out["apply"] = call("domains_apply", {"mapping": {"app-one": ["web-ui", "health"], "app-two": "security"}})
out["apply_again"] = call("domains_apply", {"mapping": {"app-one": ["web-ui", "health"], "app-two": "security"}})
out["get_one"] = call("policy_get_domain", {"project_id": "app-one"})
print(json.dumps(out))
'''


def main() -> int:
    base = Path(tempfile.mkdtemp(prefix="ol-s32-"))
    try:
        print("[1] new domains exist; an old single-tag file still reads ...")
        for d in ("code", "gaming", "finance", "health", "security", "learning", "dev-tools", "planning-time"):
            _check(d in lc.KNOWN_DOMAINS, f"{d} is a known domain")
        _seed_project(base, "legacy", _north_star(["c0"]))
        git_ops.write_and_commit_outer_loop_files(base / "workspace" / "legacy", {lc.DOMAIN_FILE: git_ops.dump_json({"domain": "web-ui"})}, message="old single tag")
        _check(lc.project_domains(base, "legacy") == ["web-ui"] and lc.project_domain(base, "legacy") == "web-ui", "an old file reads as a one-item list")
        print("    ok")

        print("[2] a project receives lessons of any of its tags ...")
        for d in ("web-ui", "finance", "code", "health"):
            r = lc.seed_lessons(base, lessons=[_lesson(d)], domain=d, origin="interview", approve=True, evidence="test")
            _check(len(r["activated"]) == 1 or len(r["created"]) == 1, f"{d}: {r}")
        _seed_project(base, "app", _north_star(["c0"]))
        tags = lc.set_project_domains(base, "app", ["web-ui", "finance", "code", "finance"])
        _check(tags == ["web-ui", "finance", "code"] and lc.project_domain(base, "app") == "web-ui", f"deduped, first is primary: {tags}")
        seen = lambda pid: {x["rule"] for x in lc.lessons_for_judge(base, pid, dimension="accuracy", query="a figure that disagrees with its source")}  # noqa: E731
        got = seen("app")
        for d in ("web-ui", "finance", "code"):
            _check(_lesson(d)["rule"] in got, f"a project tagged {d} receives the {d} lesson")
        _check(_lesson("health")["rule"] not in got, "and not the health one")
        _check(_lesson("web-ui")["rule"] in seen("legacy") and _lesson("finance")["rule"] not in seen("legacy"), "the single-tag project is unchanged")
        lc.set_project_domain(base, "app", "health")
        _check(lc.project_domains(base, "app") == ["health"] and _lesson("web-ui")["rule"] not in seen("app"), "set_project_domain replaces all tags")
        _raises("BAD_DOMAIN", lc.set_project_domains, base, "app", ["web-ui", "Not Valid!"])
        _raises("BAD_DOMAIN", lc.set_project_domains, base, "app", [])
        _raises("TOO_MANY_DOMAINS", lc.set_project_domains, base, "app", [f"d{i}x" for i in range(lc.MAX_DOMAINS + 1)])
        _check(lc.project_domains(base, "app") == ["health"], "a refused change writes nothing")
        lc.set_project_domains(base, "app", ["web-ui", "code"])
        sid = lc.snapshot(base, "app")
        man = json.loads(lc.policy_repo.read(base, f"{lc.SNAP_DIR}/{sid}.json"))
        _check(man["domains"] == ["web-ui", "code"] and man["domain"] == "web-ui", f"snapshot records the tags: {man.get('domains')}")
        print("    ok")

        print("[3] domains_apply: strings or lists, validate first, retry is cheap ...")
        for pid in ("p1", "p2", "p3"):
            _seed_project(base, pid, _north_star(["c0"]))
        _raises("BAD_DOMAIN", domain_suggest.apply, base, {"p1": ["web-ui", "code"], "p2": "NOPE!"})
        _check(lc.project_domains(base, "p1") == [], "a bad entry stops the whole apply before any write")
        _raises("no such project", domain_suggest.apply, base, {"ghost": "docs"})
        r1 = domain_suggest.apply(base, {"p1": ["web-ui", "code"], "p2": "gaming"})
        _check(r1 == {"tagged": 2, "unchanged": 0} and lc.project_domains(base, "p1") == ["web-ui", "code"] and lc.project_domains(base, "p2") == ["gaming"], f"{r1}")
        r2 = domain_suggest.apply(base, {"p1": ["web-ui", "code"], "p2": "gaming", "p3": ["finance"]})
        _check(r2 == {"tagged": 1, "unchanged": 2}, f"a retry skips finished projects: {r2}")
        print("    ok")

        print("[4] suggestions: unchanged primary, richer proposal, no writes ...")
        _seed_project(base, "budget-debt-payoff-planner", _north_star(["c0"]))
        _seed_project(base, "password-vault-app", _north_star(["c0"]))
        _seed_project(base, "regex-tester-workbench", _north_star(["c0"]))
        sug = domain_suggest.suggest(base, ["budget-debt-payoff-planner", "password-vault-app", "regex-tester-workbench"])
        _check("finance" in sug["budget-debt-payoff-planner"]["suggested_all"] and "planning-time" in sug["budget-debt-payoff-planner"]["suggested_all"], f"{sug['budget-debt-payoff-planner']}")
        _check("security" in sug["password-vault-app"]["suggested_all"], f"{sug['password-vault-app']}")
        _check("dev-tools" in sug["regex-tester-workbench"]["suggested_all"], f"{sug['regex-tester-workbench']}")
        _check(all(v["suggested_all"][-1] == "code" for v in sug.values()), "every project is proposed with code")
        _check(all(len(v["suggested_all"]) <= lc.MAX_DOMAINS for v in sug.values()), "never more than the limit")
        _check(lc.project_domains(base, "password-vault-app") == [], "suggest never writes")
        print("    ok")

        print("[5] through the MCP layer ...")
        mb = Path(tempfile.mkdtemp(prefix="ol-s32m-"))
        try:
            for pid in ("app-one", "app-two"):
                _seed_project(mb, pid, _north_star(["c0"]))
            env = {**os.environ, "OUTER_LOOP_MCP_BASE_DIR": str(mb), "OUTER_LOOP_MCP_TRANSPORT": "stdio"}
            env.pop("OUTER_LOOP_MCP_TOKEN", None)
            res = subprocess.run([sys.executable, "-c", CLIENT], env=env, capture_output=True, text=True, timeout=300)
            _check(res.stdout.strip(), f"no output: {res.stderr[-800:]}")
            o = json.loads(res.stdout.strip().splitlines()[-1])
            _check(o["set_multi"]["domains"] == ["web-ui", "finance", "code"] and o["get"]["domains"] == ["web-ui", "finance", "code"], f"{o['set_multi']} {o['get']}")
            _check(o["set_single"]["domains"] == ["gaming"], f"{o['set_single']}")
            _check("ERROR" in o["set_none"] and "BAD_DOMAIN" in o["set_none"]["ERROR"], f"{o['set_none']}")
            _check(o["apply"] == {"tagged": 2, "unchanged": 0} and o["apply_again"] == {"tagged": 0, "unchanged": 2}, f"{o['apply']} {o['apply_again']}")
            _check(o["get_one"]["domains"] == ["web-ui", "health"], f"{o['get_one']}")
        finally:
            shutil.rmtree(mb, ignore_errors=True)
        print("    ok")

        print("\nPASS: multi-domain projects -- any matching tag receives a lesson, old tags still read, apply validates first and is retry-safe")
        return 0
    except AssertionError as exc:
        print(f"    FAIL: {exc}")
        return 1
    finally:
        shutil.rmtree(base, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
