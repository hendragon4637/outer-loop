"""Playbook Studio tests: source-to-graph parity for all 12 playbooks, reference integrity, hashes, candidate isolation, diff accuracy, safety boundaries,
HTML escaping, dependency lifecycle, evidence fidelity and rollback. The Studio is a read-only representation; passing says the graphs match the Markdown,
not that any playbook works."""
import copy
import difflib
import hashlib
import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from outer_loop.intelligence import principal_dashboard as dash
from outer_loop.intelligence import principal_evolution as pe
from outer_loop.intelligence import principal_studio as ps

EVO = Path(pe.__file__).resolve().parent / "seed" / "principal-profiles" / "evolution"
PROD = EVO.parent / "v0.3"
DATA = json.loads((EVO / "evolution.json").read_text(encoding="utf-8"))
MODEL = ps.build_model(EVO, DATA)
TEXT = {ps.domain_of_file(p.name): p.read_text(encoding="utf-8") for p in sorted((PROD / "domains").glob("*.md"))}


def tree_hash(root: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(root.rglob("*")):
        if p.is_file():
            h.update(str(p.relative_to(root)).encode() + p.read_bytes())
    return h.hexdigest()


class Coverage(unittest.TestCase):
    def test_all_twelve_domains_map_one_to_one_to_a_source_file(self):
        self.assertEqual(tuple(sorted(TEXT)), tuple(sorted(ps.DOMAINS)))
        self.assertEqual(set(MODEL["graphs"]), set(ps.DOMAINS))
        self.assertEqual(ps.DOMAINS, dash.REF_DOMAINS)
        self.assertEqual(set(ps.LABELS), set(ps.DOMAINS))
        for d, g in MODEL["graphs"].items():
            self.assertTrue(g["version"]["source"].endswith(f"v0.3/domains/{[n.name for n in (PROD / 'domains').glob('*.md') if ps.domain_of_file(n.name) == d][0]}"), d)

    def test_each_graph_has_the_documented_structure_and_no_problems(self):
        for d, g in MODEL["graphs"].items():
            with self.subTest(domain=d):
                kinds = [n["kind"] for n in g["nodes"]]
                self.assertEqual(kinds.count("gate"), 7)
                self.assertEqual(kinds.count("rule"), 7)
                self.assertEqual([n["id"] for n in g["nodes"] if n["kind"] == "gate"], [f"G{i}" for i in range(7)])
                self.assertEqual([e["id"] for e in g["edges"] if e["kind"] == "sequence"], [f"G{i}>G{i + 1}" for i in range(6)])
                self.assertEqual([e["id"] for e in g["edges"] if e["kind"] == "retry"], ["G5>G4"])
                self.assertEqual(MODEL["problems"][d], [])

    def test_source_to_graph_parity_and_tamper_detection(self):
        for d, g in MODEL["graphs"].items():
            self.assertEqual(ps.parity(TEXT[d], g), [], d)
        d = "software_engineering"
        changed = TEXT[d].replace("Classify request, risks", "Classify requests, risks", 1)
        self.assertNotEqual(changed, TEXT[d])
        self.assertTrue(ps.parity(changed, MODEL["graphs"][d]))  # a source edit that the graph has not absorbed is reported
        dropped = "\n".join(l for l in TEXT[d].splitlines() if not l.startswith("| G3"))
        self.assertTrue(any("gate" in p for p in ps.parity(dropped, MODEL["graphs"][d])))

    def test_every_graph_node_traces_to_its_exact_source_lines(self):
        for d, g in MODEL["graphs"].items():
            lines = TEXT[d].splitlines()
            for n in g["nodes"]:
                a, b = n["source"]["lines"]
                self.assertEqual(ps.sha("\n".join(lines[a - 1:b])), n["source"]["line_sha256"])
                if n["kind"] == "gate":
                    self.assertIn(n["id"], lines[a - 1])
                if n["kind"] == "dependency":
                    self.assertIn(n["url"], lines[a - 1])


class Integrity(unittest.TestCase):
    def graph(self):
        return copy.deepcopy(MODEL["graphs"]["software_engineering"])

    def test_reference_integrity_rules(self):
        g = self.graph()
        g["nodes"].append(copy.deepcopy(g["nodes"][0]))
        self.assertIn("duplicate node id", ps.validate_graph(g))
        g = self.graph()
        g["edges"].append({"id": "G3>NOPE", "source": "G3", "target": "NOPE", "kind": "sequence", "condition": None})
        self.assertTrue(any("missing node" in p for p in ps.validate_graph(g)))
        g = self.graph()
        g["edges"] = [e for e in g["edges"] if e["id"] != "G2>G3"]
        probs = ps.validate_graph(g)
        self.assertTrue(any("entry" in p for p in probs) and any("unreachable" in p for p in probs))
        g = self.graph()
        g["edges"].append({"id": "G6>G0", "source": "G6", "target": "G0", "kind": "sequence", "condition": None})
        self.assertTrue(any("cycle" in p for p in ps.validate_graph(g)))  # an undeclared loop is an accident
        g = self.graph()
        g["edges"] = [dict(e, condition=None) if e["kind"] == "retry" else e for e in g["edges"]]
        self.assertTrue(any("retry" in p for p in ps.validate_graph(g)))  # a declared loop needs an explicit condition

    def test_hashes_are_reproducible_and_match_the_production_manifest(self):
        again = ps.build_model(EVO, DATA)
        for d in ps.DOMAINS:
            self.assertEqual(ps.definition(again["graphs"][d]), ps.definition(MODEL["graphs"][d]))
        manifest = json.loads((PROD / "MANIFEST.json").read_text())["files"]
        prod = [v for v in MODEL["versions"] if v["lifecycle"] == "production"]
        self.assertEqual(len(prod), 12)
        for v in prod:
            self.assertTrue(v["manifest_ok"], v["source"])
            self.assertEqual(manifest["domains/" + v["source"].rsplit("/", 1)[1]], v["sha256"])

    def test_a_tampered_production_playbook_is_flagged(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        shutil.copytree(PROD, tmp / "v0.3")
        shutil.copytree(EVO, tmp / "evolution")
        f = tmp / "v0.3" / "domains" / "02-ux-product-design.md"
        f.write_text(f.read_text() + "\nextra line\n", encoding="utf-8")
        m = ps.build_model(tmp / "evolution", DATA)
        self.assertEqual([v["domain"] for v in m["versions"] if v["lifecycle"] == "production" and not v["manifest_ok"]], ["ux_product_design"])


class Candidates(unittest.TestCase):
    def test_candidates_are_isolated_from_production(self):
        before = tree_hash(EVO.parent)
        m = ps.build_model(EVO, DATA)
        ps.render(m, generated_at="t")
        self.assertEqual(tree_hash(EVO.parent), before)  # building and rendering write nothing into the repo tree
        prod = {v["sha256"] for v in m["versions"] if v["lifecycle"] == "production"}
        cands = [v for v in m["versions"] if v["lifecycle"] == "candidate"]
        self.assertEqual({v["version_id"] for v in cands}, {"b6d4e6a85eee", "38343cf8ad0c", "0cd8d6665af4", "d3c19b8b02cf"})
        self.assertFalse(prod & {v["sha256"] for v in cands})
        self.assertTrue(all("evolution/gen-" in v["source"] for v in cands))
        self.assertTrue(all(not v["source"].startswith("/") and ":" not in v["source"] and ".." not in v["source"] for v in m["versions"]))  # repo-relative, never an absolute path

    def test_diff_accuracy_against_independent_difflib(self):
        for c in MODEL["compares"]:
            base = TEXT[c["domain"]]
            cand = (EVO / c["generations"][0] / "profiles" / "candidate.md").read_text(encoding="utf-8")
            lines = [l for l in difflib.ndiff(base.splitlines(), cand.splitlines()) if l[:2] in ("+ ", "- ")]
            self.assertEqual(c["text_diff"], {"lines_added": sum(l[0] == "+" for l in lines), "lines_removed": sum(l[0] == "-" for l in lines)})
            self.assertEqual((c["diff"]["nodes_added"], c["diff"]["nodes_removed"], c["diff"]["nodes_changed"], c["diff"]["edges_added"], c["diff"]["edges_removed"]), (["ADD"], [], [], [], []))
            self.assertEqual(c["diff"]["unchanged_nodes"], len(MODEL["graphs"][c["domain"]]["nodes"]))

    def test_diff_detects_changes_removals_and_edge_changes(self):
        a = copy.deepcopy(MODEL["graphs"]["software_engineering"])
        b = copy.deepcopy(a)
        b["nodes"][1]["system_method"] = "something else"
        b["nodes"] = [n for n in b["nodes"] if n["id"] != "R3"]
        b["edges"] = [e for e in b["edges"] if e["id"] != "G5>G4"]
        b["nodes"][0]["source"]["lines"] = [999, 999]  # a moved line is not a behaviour change
        d = ps.diff_graphs(a, b)
        self.assertEqual(d["nodes_changed"], [{"id": "G1", "fields": ["system_method"]}])
        self.assertEqual((d["nodes_removed"], d["edges_removed"], d["nodes_added"]), (["R3"], ["G5>G4"], []))

    def test_addendum_is_append_only_and_round_trips_losslessly(self):
        base = TEXT["software_engineering"]
        self.assertTrue(MODEL["compares"] and all(c["append_only"] and c["round_trip_lossless"] for c in MODEL["compares"]))
        for c in MODEL["compares"]:
            cbase = TEXT[c["domain"]]
            cand = (EVO / c["generations"][0] / "profiles" / "candidate.md").read_text(encoding="utf-8")
            self.assertEqual(ps.join_candidate(cbase, ps.split_candidate(cbase, cand)), cand)
        odd = base.rstrip("\n") + "\n\n\n" + ps.ADDENDUM + "\n- x\n"
        self.assertEqual(ps.join_candidate(base, ps.split_candidate(base, odd)), odd)  # blank-line runs survive
        with self.assertRaises(ValueError):
            ps.split_candidate(base, base.replace("Idea unclear", "Idea unclear!", 1) + "\n" + ps.ADDENDUM + "\n")  # protected text changed
        with self.assertRaises(ValueError):
            ps.split_candidate(base, base + "\n## Something else\n")  # not an addendum

    def test_editing_status_is_honest(self):
        self.assertEqual(MODEL["edit"]["ui_editing"], "not_delivered")
        self.assertIs(MODEL["edit"]["round_trip_lossless"], True)
        page = ps.render(MODEL, generated_at="t")
        self.assertIn("Candidate editing: <b>not delivered</b>", page)
        self.assertNotIn("<form", page)
        self.assertNotIn("<input", page)
        self.assertNotIn("<button", page)


class Safety(unittest.TestCase):
    def test_html_and_mermaid_escaping(self):
        evil = "<script>alert(1)</script>\" onmouseover=\"x"
        txt = (f"## Principal operating lifecycle\n| G0 — {evil} | {evil} | {evil} | {evil} |\n| G1 — Next | a | b | c |\n"
               f"## Exactly when to invoke the methods\n1. {evil} → {evil}\n## Existing projects and official references\n- {evil} — https://github.com/a/b\n")
        g = ps.parse_playbook(txt, "software_engineering", version_id="x", source="s")
        svg = ps.to_svg(g, {}, "u")
        self.assertNotIn("<script", svg)
        self.assertNotIn('" onmouseover', svg.replace("&quot; onmouseover", ""))
        mm = ps.to_mermaid(g)
        self.assertFalse(set('<>"{}`;') & set(mm.replace('["', "").replace('"]', "").replace("-->", "")))
        m = copy.deepcopy(MODEL)
        m["graphs"]["software_engineering"] = g
        page = ps.render(m, generated_at="t")
        self.assertNotIn("<script", page.lower())
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", page)

    def test_links_and_csp(self):
        page = ps.render(MODEL, generated_at="t")
        self.assertIn("default-src 'none'", page)
        self.assertNotIn("<script", page.lower())
        self.assertNotIn("javascript:", page)
        import re
        hrefs = re.findall(r'href="([^"]+)"', page)
        for h in hrefs:
            self.assertTrue(h.startswith(("#", "index.html")) or dash.safe_external(h), h)  # only fragments, the dashboard or an allowlisted https host
        self.assertIn("host not on the link allowlist, shown as text", page)

    def test_no_raw_worker_prompts_or_private_paths_in_the_studio(self):
        page = ps.render(MODEL, generated_at="t") + json.dumps([ps.definition(g) for g in MODEL["graphs"].values()])
        for bad in ("/home/", "/opt/", "/tmp/", "hidden_", "oracle", "ghp_"):
            self.assertNotIn(bad, page, bad)

    def test_large_graph_renders_fast_enough(self):
        self.assertLess(ps.perf_probe(60), 2.0)


class Dependencies(unittest.TestCase):
    def test_every_reference_starts_as_discovered_and_none_is_claimed_verified(self):
        import re
        pairs = {(n, u) for t in TEXT.values() for n, u in re.findall(r"^- (.+?) — (https://\S+)\s*$", t, re.M)}
        self.assertEqual(len(MODEL["deps"]), len(pairs))  # independent recount of the name/url pairs in the 12 files
        self.assertGreater(len(pairs), 50)
        self.assertEqual({d["state"] for d in MODEL["deps"]}, {"discovered"})
        self.assertEqual({d["kind"] for d in MODEL["deps"]}, {"unclassified"})
        self.assertTrue(all(d["smoke_test"] is None for d in MODEL["deps"]))
        page = ps.render(MODEL, generated_at="t")
        self.assertNotIn("<td class=\"st\">verified</td>", page)
        self.assertIn(f"discovered {len(pairs)}", page)

    def test_verified_requires_a_recorded_smoke_test(self):
        good = {"smoke_test": {"result": "pass", "checked_at": "2026-11-03T00:00:00Z", "evidence": "tool returned page content"}}
        self.assertTrue(ps.can_set_state(good, "verified")[0])
        for rec in ({}, {"smoke_test": {"result": "fail", "checked_at": "t", "evidence": "e"}}, {"smoke_test": {"result": "pass", "checked_at": "t"}}, {"smoke_test": {"result": "pass", "evidence": "e"}}):
            self.assertFalse(ps.can_set_state(rec, "verified")[0], rec)
        self.assertFalse(ps.can_set_state(good, "installed_unverified")[0])
        self.assertFalse(ps.can_set_state({}, "rejected")[0])
        self.assertTrue(ps.can_set_state({"reason": "licence"}, "rejected")[0])
        self.assertFalse(ps.can_set_state({}, "installed")[0])
        for s in ("discovered", "assessed", "planned"):
            self.assertTrue(ps.can_set_state({}, s)[0])

    def test_registry_loader_rejects_unearned_states_and_renders_earned_ones(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        dep = MODEL["deps"][0]["id"]
        path = tmp / "deps.json"
        path.write_text(json.dumps({"records": [{"id": dep, "state": "verified"}]}))
        with self.assertRaises(ValueError):
            ps.load_registry(path)
        path.write_text(json.dumps({"records": [{"id": dep, "state": "planned", "mystery": 1}]}))
        with self.assertRaises(ValueError):
            ps.load_registry(path)
        path.write_text(json.dumps({"records": [{"id": dep, "state": "verified", "kind": "mcp_service",
                                                   "smoke_test": {"result": "pass", "checked_at": "2026-11-03T00:00:00Z", "evidence": "listed tools and read a page"}}]}))
        m = ps.build_model(EVO, DATA, registry=path)
        got = next(d for d in m["deps"] if d["id"] == dep)
        self.assertEqual((got["state"], got["kind"]), ("verified", "mcp_service"))
        self.assertEqual(sum(1 for d in m["deps"] if d["state"] == "verified"), 1)
        self.assertIn("state: verified", ps.render(m, generated_at="t"))

    def test_a_new_discovered_dependency_stays_discovered_without_a_record(self):
        txt = TEXT["software_engineering"] + "\n"
        txt = txt.replace("- github/spec-kit — https://github.com/github/spec-kit", "- brand-new-tool — https://github.com/example/brand-new-tool\n- github/spec-kit — https://github.com/github/spec-kit", 1)
        g = ps.parse_playbook(txt, "software_engineering", version_id="x", source="s")
        deps = {d["name"]: d for d in ps.build_dependencies({"software_engineering": g}, {})}
        self.assertEqual(deps["brand-new-tool"]["state"], "discovered")


class Evidence(unittest.TestCase):
    def test_se_links_to_the_five_recorded_generations_and_eleven_domains_are_not_evaluated(self):
        page = ps.render(MODEL, generated_at="t")
        se = page.split('id="domain-software_engineering"')[1].split("</section>")[0]
        for gid, status in (("gen-001", "inconclusive"), ("gen-002", "provisional"), ("gen-003", "inconclusive"), ("gen-004", "rejected"), ("gen-005", "provisional")):
            self.assertIn(f'href="index.html#gen-{gid}">{gid} {status}</a>', se)
        for d in ps.DOMAINS[1:]:
            sec = page.split(f'id="domain-{d}"')[1].split("</section>")[0]
            self.assertIn("not evaluated", sec, d)
            self.assertNotIn("index.html#gen-", sec, d)

    def test_comparison_states_scores_are_not_pooled_and_matches_fies(self):
        page = ps.render(MODEL, generated_at="t")
        cmp_ = page.split("id=compare")[1]
        self.assertIn("not</b> pooled", cmp_)
        by = {o["generation"]: o for c in MODEL["compares"] for o in c["outcomes"]}
        for g in DATA["generations"]:
            self.assertEqual((by[g["id"]]["baseline_score"], by[g["id"]]["candidate_score"], by[g["id"]]["status"]), (g["baseline_score"], g["candidate_score"], g["status"]))
        self.assertEqual(MODEL["compares"][1]["generations"], ["gen-004"])
        self.assertEqual(by["gen-004"]["regressions"], 1)

    def test_gen005_is_flagged_not_promotion_eligible_in_the_studio_and_the_record_is_unchanged(self):
        page = ps.render(MODEL, generated_at="t")
        se = page.split('id="domain-software_engineering"')[1].split("</section>")[0]
        links = se.split('href="index.html#gen-gen-001">')[1].split("</p>")[0]
        self.assertEqual(links.count("not promotion eligible"), 1)  # only gen-005 is flagged
        self.assertTrue(links.index("gen-005 provisional</a>") < links.index("evidence disputed; not promotion eligible"))  # stored status still shown
        by = {o["generation"]: o for c in MODEL["compares"] for o in c["outcomes"]}
        self.assertEqual((by["gen-005"]["evidence_quality"], by["gen-002"]["evidence_quality"]), ("disputed", "unassessed"))
        cmp_ = page.split("id=compare")[1]
        self.assertIn("Evidence quality", cmp_)
        self.assertEqual(MODEL["evidence_quality"]["gen-005"], {"status": "disputed", "eligible": False})


class Bundle(unittest.TestCase):
    def test_definitions_are_written_for_agents_and_humans_to_share(self):
        tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp, True)
        written = ps.write_bundle(MODEL, tmp, generated_at="t")
        self.assertEqual(len([w for w in written if w.startswith("studio/graphs/")]), 12)
        for d in ps.DOMAINS:
            doc = json.loads((tmp / "studio" / "graphs" / f"{d}.json").read_text())
            self.assertEqual(doc["definition_sha256"], ps.sha(ps.canon(doc["graph"])))
            self.assertEqual(doc["graph"]["version"]["content_sha256"], ps.sha(TEXT[d]))


if __name__ == "__main__":
    unittest.main()
