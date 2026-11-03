"""Acceptance tests for the Principal Evolution dashboard, numbered as in the reference ACCEPTANCE_TESTS.md (items 1-16).
They run against the real recorded evolution.json and the real gen-001..004 files in this checkout; synthetic data is used only to probe edge cases
(unknown values, hostile text, failure paths). Passing shows the page reports the record faithfully; it says nothing about any playbook being better.
Item 15 (verification from another machine on the LAN) cannot be a unit test: it is reported in the PR, not asserted here."""
import copy
import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from outer_loop.intelligence import principal_dashboard as dash
from outer_loop.intelligence import principal_dashboard_publish as dp
from outer_loop.intelligence import principal_evolution as pe
from outer_loop.intelligence import principal_studio as ps
from outer_loop.intelligence.store import FIESStore

EVO = Path(pe.__file__).resolve().parent / "seed" / "principal-profiles" / "evolution"
DATA = json.loads((EVO / "evolution.json").read_text(encoding="utf-8"))
CTX = dict(trigger="test")


def tree_hash(root: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(root.rglob("*")):
        if p.is_file() and ".git" not in p.parts:
            h.update(str(p.relative_to(root)).encode() + p.read_bytes())
    return h.hexdigest()


def synth(**over) -> dict:
    g = {"id": "gen-001", "domain": "software_engineering", "baseline_profile": "aaaaaaaaaaaa", "candidate_profile": "bbbbbbbbbbbb", "status": "inconclusive",
         "evidence_level": "objective_verified", "baseline_score": 1.0, "candidate_score": 1.0, "pairs": 2, "regressions": 0, "artifact_url": None, "summary": "s",
         "created_at": "2026-11-02T00:00:00+00:00"}
    g.update(over)
    return {"title": "T", "generated_at": "2026-11-03T00:00:00+00:00", "generations": [g]}


class Bundle(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.before = tree_hash(EVO.parent)
        cls.pub = cls.tmp / "pub"
        cls.status = dp.refresh(DATA, EVO, cls.pub, **CTX)
        cls.cur = cls.pub / "current"
        cls.index = (cls.cur / "index.html").read_text(encoding="utf-8")
        cls.ref = json.loads((cls.cur / "data" / "reference-v1.json").read_text(encoding="utf-8"))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    # 1
    def test_01_actual_gen001_is_a_tie_with_limits_and_no_gain(self):
        g = next(x for x in self.ref["generations"] if x["generation_id"] == "gen-001")
        c = g["comparison"]
        self.assertEqual((c["baseline"], c["candidate"], c["delta"], c["pair_count"], g["verdict"]), (18, 18, 0, 2, "inconclusive"))
        self.assertEqual(g["evidence_level"], "same_session_provisional")
        self.assertTrue(any("could read the hidden tests" in x for x in g["limitations"]))
        self.assertTrue(any("One Claude Code cloud session" in x for x in g["limitations"]))
        self.assertIn("18 vs 18 (checks passed of 18; 2 pairs)", self.index)
        k = {a: v for a, v, _ in dash.kpis(json.loads((self.cur / "data" / "evolution.json").read_text()))}
        self.assertEqual(k["Independently validated gains"], 0)

    # 2
    def test_02_unknown_is_unavailable_and_zero_stays_zero(self):
        page = dash.render(synth(baseline_score=None, candidate_score=0.9))
        self.assertIn("Unavailable", page)
        self.assertIn("delta not measured", page)
        zero = dash.render(synth(baseline_score=0.0, candidate_score=0.0))
        self.assertIn('aria-label="Baseline 0.0"', zero)
        self.assertIn("<b>0</b>Independently validated gains", zero)  # a measured zero count renders 0, not Unavailable
        self.assertIn("<b>Unavailable</b>Production playbooks changed", zero)  # no manifest check supplied

    def test_gen006_non_independent_objective_evidence_renders_honestly(self):
        page = dash.render(synth(evidence_level="objective_verified_non_independent"))
        self.assertIn("objective_verified_non_independent", page)
        self.assertIn("implementation and evaluation were not independent", page)

    # 3
    def test_03_exactly_twelve_domain_rows_eleven_not_evaluated(self):
        tbl = self.index.split("Domain matrix (12 domains)")[1].split("</table>")[0]
        self.assertEqual(tbl.count("<th scope=row>"), 12)
        self.assertEqual(tbl.count("<td>not evaluated</td>"), 11)
        self.assertEqual(self.ref["domains"], list(dash.REF_DOMAINS))
        self.assertEqual({g["domain"] for g in self.ref["generations"]}, {"software_engineering"})

    # 4
    def test_04_no_fictional_progress_or_mockup_content(self):
        self.assertEqual([g["generation_id"] for g in self.ref["generations"]], ["gen-001", "gen-002", "gen-003", "gen-004", "gen-005"])
        for bad in ("NOT A LIVE DASHBOARD", "Fictional", "Example G2"):
            self.assertNotIn(bad, self.index)
        self.assertEqual(self.ref["source_label"], "reported_record")  # a committed FIES snapshot is a record, not a live read

    # 5
    def test_05_trend_only_within_identical_metric_dataset_rubric_units(self):
        base = {"metric_id": "m", "metric_version": "1", "dataset_version": "d1", "rubric_hash": "r", "units": "u", "baseline": 0.5, "candidate": 0.6, "delta": 0.1, "pair_count": 3}
        g1, g2 = {"id": "gen-001", "comparison": base}, {"id": "gen-002", "comparison": dict(base)}
        self.assertEqual(dash.comparable_series([g1, g2])[0]["generations"], ["gen-001", "gen-002"])
        for k, v in (("metric_id", "m2"), ("metric_version", "2"), ("dataset_version", "d2"), ("rubric_hash", "r2"), ("units", "v")):
            self.assertEqual(len(dash.comparable_series([g1, {"id": "gen-002", "comparison": {**base, k: v}}])), 2, k)
        self.assertEqual(len(dash.comparable_series([g1, {"id": "gen-002", "comparison": {**base, "baseline": None}}])), 1)
        gens = json.loads((self.cur / "data" / "evolution.json").read_text())["generations"]
        self.assertTrue(all(len(s["generations"]) == 1 for s in dash.comparable_series(gens)))  # real record: every generation has its own dataset/rubric
        self.assertIn("single generation, no trend", self.index)

    # 6
    def test_06_ties_and_provisional_are_not_validated_gains(self):
        d = json.loads((self.cur / "data" / "evolution.json").read_text())
        k = {a: v for a, v, _ in dash.kpis(d)}
        self.assertEqual((k["Independently validated gains"], k["Provisional gains"], k["Experimental champions"], k["Rejected for regression"], k["Ties or inconclusive"]), (0, 1, 0, 1, 2))  # gen-005 +0.0333 is excluded by its evidence-quality finding
        self.assertEqual(dash.replication(next(g for g in d["generations"] if g["id"] == "gen-002"), d["generations"]), "did not replicate")
        prov = synth(status="provisional", baseline_score=0.5, candidate_score=0.7)
        self.assertEqual({a: v for a, v, _ in dash.kpis(prov)}["Independently validated gains"], 0)
        champ = synth(status="accepted_experimental", baseline_score=0.5, candidate_score=0.7, evidence_level="independent_reviewed")
        self.assertEqual({a: v for a, v, _ in dash.kpis(champ)}["Independently validated gains"], 1)
        self.assertIn("does not demonstrate improvement", dash.headline(d))

    def test_gen005_is_disqualified_everywhere_but_its_record_is_kept(self):
        d = json.loads((self.cur / "data" / "evolution.json").read_text())
        g5 = next(g for g in d["generations"] if g["id"] == "gen-005")
        self.assertEqual(g5["status"], "provisional")  # stored result untouched
        self.assertEqual(g5["evidence_quality"]["status"], "disputed")
        self.assertFalse(g5["evidence_quality"]["eligible_for_confirmation"])
        self.assertEqual(dash.evidence_class(g5)[1], "disputed")
        self.assertEqual(dash.outcome(g5), "disputed")
        self.assertEqual(dash.display_status(g5), "provisional (evidence disputed)")
        self.assertIn("gen-005 · Software Engineering · provisional (evidence disputed)", self.index)
        self.assertIsNone(dash.replication(g5, d["generations"]))
        self.assertIn("1 provisional gain(s)", dash.headline(d))
        ref = {x["generation_id"]: x["verdict"] for x in json.loads((self.cur / "data" / "reference-v1.json").read_text())["generations"]}
        self.assertEqual((ref["gen-005"], ref["gen-002"]), ("inconclusive", "better"))
        self.assertIn("material evidence defect: clock-rewind-oracle-defect", self.index)
        for gid in ("gen-001", "gen-002", "gen-003", "gen-004"):
            self.assertEqual(next(g for g in d["generations"] if g["id"] == gid)["evidence_quality"]["status"], "unassessed")

    # 7
    def test_07_safe_links(self):
        for bad in ("javascript:alert(1)", "file:///etc/passwd", "../x", "a/../../etc", "http://github.com/x", "https://evil.example/x", "https://github.com@evil.example/x",
                    "//evil.example/x", "https://github.com/a b", "data:text/html,x"):
            self.assertEqual(dash._link(bad), "(link withheld)", bad)
        self.assertIn('href="https://github.com/hendragon4637/outer-loop"', dash._link("https://github.com/hendragon4637/outer-loop"))
        self.assertIn('href="artifacts/gen-001/index.html"', dash._link("artifacts/gen-001/index.html"))
        page = ps._ext("https://www.sec.gov/search")
        self.assertNotIn("<a ", page)
        self.assertIn("shown as text", page)

    # 8
    def test_08_hostile_text_is_escaped_and_csp_holds(self):
        x = "<script>alert(1)</script>"
        d = synth(summary=x, hypothesis={"hypothesis": x}, decision={"action": x, "reason": x}, regression_list=[{"scenario_id": x, "check": x}], experiment_id=x)
        d["generations"][0]["artifacts"] = [{"label": x, "href": "javascript:alert(1)"}]
        d["limitations"] = [x]
        page = dash.render(d)
        self.assertNotIn(x, page)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", page)
        for f in ("index.html", "studio.html"):
            t = (self.cur / f).read_text(encoding="utf-8")
            self.assertNotIn("<script", t.lower())
            self.assertIn("default-src 'none'", t)
            self.assertNotIn("connect-src", t)
        svg = ps.to_svg(ps.parse_playbook("## Principal operating lifecycle\n| G0 — <img src=x onerror=alert(1)> | a | b | c |\n", "software_engineering", version_id="x", source="s"), {}, "u")
        self.assertNotIn("<img", svg)

    # 9
    def test_09_no_secrets_hidden_tests_or_private_paths(self):
        self.assertEqual(dp.leak_scan(self.cur), [])
        names = [p.name for p in self.cur.rglob("*") if p.is_file()]
        self.assertFalse([n for n in names if n.startswith(("hidden", "oracle", "test_"))])
        for bad in ("/home/aipc/evo-private/x", "/opt/aipc/x", "C:\\Users\\a", "ghp_" + "a" * 30, "AKIA" + "A" * 16, "-----BEGIN RSA PRIVATE KEY-----", "Bearer " + "a" * 30, "/tmp/x"):
            self.assertTrue(dp.LEAK.search(bad), bad)
        tampered = copy.deepcopy(DATA)
        tampered["generations"][0]["summary"] = "see /home/aipc/evo-private/gen-004"
        out = self.tmp / "leaky"
        with self.assertRaises(ValueError):  # the summary is rendered in the page, so the scan must refuse the whole bundle
            dp.build_bundle(tampered, EVO, out, **CTX)
        self.assertFalse(out.exists())

    # 10
    def test_10_lineage_matches_fies_and_git_and_absent_refs_are_not_links(self):
        for g, src in zip(self.ref["generations"], DATA["generations"]):
            self.assertEqual(g["refs"]["fies_experiment"], src["experiment_id"])
            self.assertTrue(hashlib.sha256((EVO / g["generation_id"] / "profiles" / "candidate.md").read_bytes()).hexdigest().startswith(g["candidate_profile"]))
            self.assertTrue(hashlib.sha256((EVO / g["generation_id"] / "profiles" / "baseline.md").read_bytes()).hexdigest().startswith(g["baseline_profile"]))
            want = subprocess.run(["git", "-C", str(EVO), "log", "-1", "--format=%h", "--", g["generation_id"]], capture_output=True, text=True).stdout.strip()
            if want:
                self.assertEqual(g["refs"]["git_commit"], want)
        page = dash.render(synth())  # no experiment id, no git record, no artifacts
        self.assertIn("<th scope=row>FIES experiment</th><td>Unavailable</td>", page)
        self.assertIn("<th scope=row>Git record</th><td>Unavailable</td>", page)
        self.assertIn("<th scope=row>Supporting artifacts</th><td>none published</td>", page)
        for href in re.findall(r'href="(artifacts/[^"#]+)"', self.index):  # every artifact link points at a file that is in the bundle
            self.assertTrue((self.cur / href).is_file(), href)

    # 11
    def test_11_generation_is_idempotent(self):
        again = dp.refresh(DATA, EVO, self.pub, **CTX)
        self.assertEqual((again["release"], again["changed"]), (self.status["release"], False))
        other = self.tmp / "other"
        dp.build_bundle(DATA, EVO, other, **CTX)
        for f in ("index.html", "studio.html", "data/evolution.json", "data/reference-v1.json"):
            self.assertEqual((other / f).read_bytes(), (self.cur / f).read_bytes(), f)
        self.assertEqual(json.loads((other / "manifest.json").read_text())["bundle_sha256"], json.loads((self.cur / "manifest.json").read_text())["bundle_sha256"])

    # 12
    def test_12_failed_refresh_keeps_last_good_page_and_marks_it_stale(self):
        pub = self.tmp / "pub12"
        ok = dp.refresh(DATA, EVO, pub, **CTX)
        good = (pub / "current" / "index.html").read_text(encoding="utf-8")
        bad = copy.deepcopy(DATA)
        del bad["generations"][0]["status"]  # render fault
        st = dp.refresh_safe(bad, EVO, pub, **CTX)
        self.assertEqual(st["state"], "stale")
        html = (pub / "current" / "index.html").read_text(encoding="utf-8")
        self.assertIn('role="alert">STALE', html)
        self.assertIn("gen-004", html)  # still the last good content
        a = html.index('<div class="stale"')
        self.assertEqual(html[:a] + "<!--STALE-->" + html[html.index("</div>", a) + 6:], good)  # the only difference is the banner
        self.assertTrue((pub / "releases" / ok["release"]).is_dir())
        self.assertFalse(list(pub.glob(".build-*")))
        self.assertNotRegex(st["error"], r"(?<![<\w])/[\w.-]+/")  # no filesystem path in the published error
        self.assertEqual(dp.refresh_safe(DATA, EVO, pub, **CTX)["state"], "ok")  # recovery clears the marker
        self.assertNotIn("STALE:", (pub / "current" / "index.html").read_text(encoding="utf-8"))
        self.assertEqual(dp.refresh_safe(bad, EVO, self.tmp / "never-published", **CTX)["state"], "stale")  # no good release yet: status only, nothing invented

    # 13
    def test_13_a_checkpoint_is_not_progress(self):
        d = synth()
        d["campaign"] = {"phase": "stage_1", "checkpoint": "cp-0002", "state": "paused", "next_hypothesis": None}
        page = dash.render(d)
        self.assertIn("cp-0002", page)
        self.assertIn("does not mean any generation completed after it", page)
        self.assertIn("<b>1</b>Recorded generations", page)
        pub = self.tmp / "pub13"
        st0 = {"status": "paused", "stage": 1, "generation": 4, "last_checkpoint": "cp-0002"}
        dp.refresh(DATA, EVO, pub, campaign=dp.campaign_from_state(st0), **CTX)
        n0 = json.loads((pub / "current" / "data" / "evolution.json").read_text())["generations"]
        self.assertIsNone(dp.refresh_campaign(pub, dp.campaign_from_state({**st0, "last_checkpoint": "cp-0003"}), trigger="checkpoint:cp-0003"))  # same state: not meaningful
        st = dp.refresh_campaign(pub, dp.campaign_from_state({**st0, "status": "running", "last_checkpoint": "cp-0004"}), trigger="checkpoint:cp-0004")
        self.assertEqual(st["state"], "ok")
        cur = json.loads((pub / "current" / "data" / "evolution.json").read_text())
        self.assertEqual((cur["campaign"]["state"], cur["generations"]), ("running", n0))  # campaign moved, the evidence did not
        self.assertEqual(dp.validate_reference(json.loads((pub / "current" / "data" / "reference-v1.json").read_text()), EVO), [])

    # 14
    def test_14_accessibility(self):
        studio = (self.cur / "studio.html").read_text(encoding="utf-8")
        for t in (self.index, studio):
            self.assertIn('lang="en"', t)
            self.assertIn("focus-visible", t)
            self.assertNotRegex(t, r"<th>")  # every header cell carries a scope
        self.assertIn("prefers-reduced-motion", self.index)
        self.assertIn("<th scope=row>", self.index)
        self.assertIn("Same-session provisional", self.index)  # evidence class is words, not colour
        self.assertEqual(studio.count('role="img"'), 12)
        self.assertEqual(studio.count("<desc"), 12)
        self.assertIn("state: discovered", studio)
        self.assertIn('role="status"', self.index)

    # 15
    def test_15_no_network_surface_in_the_generator(self):
        for m in (dash, dp, ps):
            src = Path(m.__file__).read_text(encoding="utf-8")
            for bad in ("import socket", "urllib.request", "http.server", "import requests", "http.client", "smtplib"):
                self.assertNotIn(bad, src, f"{m.__name__}: {bad}")
        self.assertIn("default-src 'none'", self.index)  # the page itself cannot call out

    # 16
    def test_16_generation_never_touches_production_or_policy(self):
        self.assertEqual(tree_hash(EVO.parent), self.before)
        d = json.loads((self.cur / "data" / "evolution.json").read_text())
        self.assertEqual((d["production"]["unchanged"], d["production"]["checked"]), (True, 12))
        self.assertEqual(dash.dims(d["generations"][0])["production"], "unchanged")


class Layout(unittest.TestCase):
    def test_every_table_is_in_a_scroll_wrapper(self):
        h = dash.render(DATA)
        self.assertGreater(h.count("<table"), 0)
        self.assertEqual(h.count("<table"), h.count('<div class="tw"><table'))
        self.assertEqual(h.count("</table>"), h.count("</table></div>"))


class Schema(unittest.TestCase):
    def test_reference_contract_validation(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        dp.refresh(DATA, EVO, tmp / "pub", **CTX)
        ref = json.loads((tmp / "pub" / "current" / "data" / "reference-v1.json").read_text())
        self.assertEqual(dp.validate_reference(ref, EVO), [])
        for mutate in (lambda r: r.update(extra=1), lambda r: r["domains"].pop(), lambda r: r["generations"][0].update(verdict="great"),
                       lambda r: r["generations"][0]["comparison"].pop("units"), lambda r: r.update(source_label="x"), lambda r: r["generations"][0].update(surprise=1)):
            bad = copy.deepcopy(ref)
            mutate(bad)
            self.assertTrue(dp.validate_reference(bad, EVO))
        try:
            import jsonschema
        except ImportError:
            return
        schema = json.loads((EVO / "dashboard" / "DASHBOARD_DATA_CONTRACT.schema.json").read_text())
        jsonschema.validate(ref, schema)  # cross-check the small built-in validator against the reference implementation
        bad = copy.deepcopy(ref)
        bad["generations"][0]["verdict"] = "great"
        with self.assertRaises(jsonschema.ValidationError):
            jsonschema.validate(bad, schema)


class Hooks(unittest.TestCase):
    def test_checkpoint_hook_refreshes_on_meaningful_change_and_never_raises(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        pub = tmp / "pub"
        dp.refresh(DATA, EVO, pub, **CTX)
        jr = pe.Journal(FIESStore(tmp / "home"), tmp / "state", "principal-evolution-campaign")
        with mock.patch.dict(os.environ, {dp.ENV_PUBLISH: str(pub)}):
            jr.checkpoint(role="optimizer", step="x", status="paused", generation=4, outcome="rejected")
            self.assertTrue(json.loads((pub / "status.json").read_text())["trigger"].startswith("checkpoint:cp-"))
            self.assertEqual(json.loads((pub / "current" / "data" / "evolution.json").read_text())["campaign"]["state"], "paused")
        blocker = tmp / "not-a-dir"
        blocker.write_text("x")
        with mock.patch.dict(os.environ, {dp.ENV_PUBLISH: str(blocker / "pub")}):
            s = jr.checkpoint(role="optimizer", step="y", status="running", generation=4)  # publish dir unusable: the checkpoint itself must still succeed
        self.assertEqual(s["status"], "running")


if __name__ == "__main__":
    unittest.main()
