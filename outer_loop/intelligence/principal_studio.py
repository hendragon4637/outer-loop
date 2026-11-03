"""Principal Playbook Studio: read-only decision graphs of the 12 Principal playbooks, version comparison and dependency lifecycle.

Source of truth stays the Markdown playbooks in Git (production v0.3 and the append-only experimental candidates under evolution/gen-*)
plus FIES records. This module DERIVES a structured, hashed graph from that text and never writes back to it. It is a representation,
not an orchestrator: it executes nothing, starts no service and has no write API. Every node carries the source file, line range and
line hash it was parsed from, so graph-to-source parity is checkable. Anything the Markdown does not state structurally (for example which
rule uses which tool) is not drawn.
"""
from __future__ import annotations

import difflib
import hashlib
import json
import re
import textwrap
import time
from pathlib import Path

from . import principal_dashboard as dash

SCHEMA = "studio-graph-v1"
DOMAINS = ("software_engineering", "ux_product_design", "data_science_ml", "scientific_research", "business_strategy", "marketing_content",
           "finance_modeling", "education_training", "engineering_technical_design", "legal_policy_research",
           "operations_process_improvement", "multimedia_production")
LABELS = {"software_engineering": "Software Engineering", "ux_product_design": "UX & Product Design", "data_science_ml": "Data Science & ML",
          "scientific_research": "Scientific Research", "business_strategy": "Business Strategy", "marketing_content": "Marketing & Content",
          "finance_modeling": "Finance & Modeling", "education_training": "Education & Training",
          "engineering_technical_design": "Engineering & Technical Design", "legal_policy_research": "Legal & Policy Research",
          "operations_process_improvement": "Operations & Process Improvement", "multimedia_production": "Multimedia Production"}
DEP_STATES = ("discovered", "assessed", "planned", "installed_unverified", "verified", "unavailable", "rejected", "deprecated")
DEP_KINDS = ("skill", "methodology", "desktop_app", "cli", "api", "mcp_service", "factory_interface", "library", "unclassified")
ADDENDUM = "## Experimental addendum"
TEXT_CAP = 6000
SEC = {"owner": "Workflow owner", "refs": "Existing projects", "rules": "Exactly when to invoke", "placement": "Placement, dependencies",
       "quality": "Domain quality gates", "life": "Principal operating lifecycle", "startup": "Principal startup checklist",
       "fallback": "Failure / fallback plan"}
GATE = re.compile(r"^\|\s*(G\d+)\s*(?:—|-)\s*([^|]+?)\s*\|\s*([^|]*?)\s*\|\s*([^|]*?)\s*\|\s*([^|]*?)\s*\|\s*$")
RULE = re.compile(r"^(\d+)\.\s+(.+)$")
REF = re.compile(r"^-\s+(.+?)\s+—\s+(https?://\S+)\s*$")
RETRY = re.compile(r"quality gate failed.*inner loop", re.I)


def sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def canon(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def domain_of_file(name: str) -> str | None:
    m = re.match(r"^\d{2}-(.+)\.md$", name)
    d = m.group(1).replace("-", "_") if m else None
    return d if d in DOMAINS else None


# ---------------------------------------------------------------- parsing
def _sections(lines: list[str]) -> dict[str, tuple[int, int]]:
    heads = [(i, l[3:].strip()) for i, l in enumerate(lines) if l.startswith("## ")]
    return {h: (i + 1, heads[k + 1][0] if k + 1 < len(heads) else len(lines)) for k, (i, h) in enumerate(heads)}


def _find(secs: dict, prefix: str):
    return next((rng for h, rng in secs.items() if h.startswith(prefix)), None)


def _src(file: str, lines: list[str], a: int, b: int) -> dict:
    """1-based inclusive line range, hash of exactly those lines."""
    return {"file": file, "lines": [a + 1, b], "line_sha256": sha("\n".join(lines[a:b]))}


def parse_playbook(text: str, domain: str, *, version_id: str, source: str) -> dict:
    if domain not in DOMAINS:
        raise ValueError(f"unknown domain {domain}")
    lines = text.splitlines()
    secs = _sections(lines)
    nodes, edges = [], []
    life = _find(secs, SEC["life"])
    if life:
        for i in range(*life):
            m = GATE.match(lines[i])
            if m:
                g, title, act, system, evid = m.groups()
                nodes.append({"id": g, "kind": "gate", "lane": "flow", "title": title, "principal_action": act, "system_method": system,
                              "handoff_evidence": evid, "source": _src(source, lines, i, i + 1)})
    for k in range(len(nodes) - 1):
        edges.append({"id": f"{nodes[k]['id']}>{nodes[k + 1]['id']}", "source": nodes[k]["id"], "target": nodes[k + 1]["id"], "kind": "sequence",
                      "condition": None, "basis": {"file": source, "line": nodes[k + 1]["source"]["lines"][0], "note": "table order"}})
    fb = _find(secs, SEC["fallback"])
    gate_ids = [n["id"] for n in nodes]
    if fb and len(gate_ids) >= 6:
        for i in range(*fb):
            if RETRY.search(lines[i]):  # the playbook states: failed quality gate returns defects to the Inner Loop; this adapter maps that to Execute (G4)
                edges.append({"id": "G5>G4", "source": "G5", "target": "G4", "kind": "retry", "condition": "quality gate failed",
                              "basis": {"file": source, "line": i + 1, "note": "failure/fallback text; Inner Loop mapped to G4 Execute by this adapter"}})
    rl = _find(secs, SEC["rules"])
    if rl:
        for i in range(*rl):
            m = RULE.match(lines[i])
            if m:
                cond, _, act = m.group(2).partition(" → ")
                nodes.append({"id": f"R{m.group(1)}", "kind": "rule", "lane": "annotation", "title": f"Rule {m.group(1)}", "condition": cond.strip(),
                              "action": act.strip() or None, "source": _src(source, lines, i, i + 1)})
    rf = _find(secs, SEC["refs"])
    if rf:
        for i in range(*rf):
            m = REF.match(lines[i])
            if m:
                nodes.append({"id": "dep-" + slug(m.group(1)) + "--" + slug(re.sub(r"^https?://", "", m.group(2))), "kind": "dependency", "lane": "annotation", "title": m.group(1),
                              "name": m.group(1), "url": m.group(2), "source": _src(source, lines, i, i + 1)})
    ad = _find(secs, ADDENDUM[3:])
    if ad:
        body = [l for l in lines[ad[0]:ad[1]]]
        txt = "\n".join(body).strip("\n")
        bullets = [l.strip() for l in body if re.match(r"^\s*(?:[-*]|\d+\.)\s+\S", l)]
        nodes.append({"id": "ADD", "kind": "addendum", "lane": "annotation", "title": "Experimental addendum", "bullets": bullets, "line_count": len(body),
                      "text": txt[:TEXT_CAP], "text_truncated": len(txt) > TEXT_CAP, "text_sha256": sha(txt), "source": _src(source, lines, ad[0] - 1, ad[1])})
    plain = lambda r: [re.sub(r"^(?:[-*]|\d+\.)\s+", "", l.strip()) for l in lines[r[0]:r[1]] if l.strip()] if r else []  # noqa: E731
    paras = {m: l.strip() for l in (lines[life[0]:life[1]] if life else []) for m in ("Runtime boundary", "Authority boundaries") if l.startswith(f"**{m}:**")}
    details = {"decision_rule": plain(_find(secs, SEC["owner"])), "placement": plain(_find(secs, SEC["placement"])),
               "quality_gates": plain(_find(secs, SEC["quality"])), "startup_checklist": plain(_find(secs, SEC["startup"])),
               "fallback": plain(fb), "runtime_boundary": paras.get("Runtime boundary"), "authority_boundaries": paras.get("Authority boundaries"),
               "status_line": next((l for l in lines[:4] if l.startswith("**Status:**")), None)}
    return {"schema": SCHEMA, "domain": domain, "version": {"id": version_id, "content_sha256": sha(text), "source": source}, "nodes": nodes,
            "edges": edges, "details": details}


def validate_graph(g: dict) -> list[str]:
    """Structural checks from the Studio spec: unique ids, edge endpoints, single entry, reachability, no accidental cycles."""
    bad, ids = [], [n["id"] for n in g["nodes"]]
    if len(ids) != len(set(ids)):
        bad.append("duplicate node id")
    eids = [e["id"] for e in g["edges"]]
    if len(eids) != len(set(eids)):
        bad.append("duplicate edge id")
    for e in g["edges"]:
        if e["source"] not in ids or e["target"] not in ids:
            bad.append(f"edge {e['id']} references a missing node")
    flow = [n["id"] for n in g["nodes"] if n["lane"] == "flow"]
    seq = [e for e in g["edges"] if e["kind"] == "sequence"]
    entries = [i for i in flow if not any(e["target"] == i for e in seq)]
    if len(entries) != 1:
        bad.append(f"expected exactly one entry node, found {entries}")
    if entries:
        seen, todo = set(), [entries[0]]
        while todo:
            x = todo.pop()
            if x not in seen:
                seen.add(x)
                todo += [e["target"] for e in g["edges"] if e["source"] == x]
        if set(flow) - seen:
            bad.append(f"unreachable flow nodes {sorted(set(flow) - seen)}")
    order = {i: k for k, i in enumerate(flow)}
    for e in g["edges"]:
        if e["kind"] == "sequence" and order.get(e["target"], -1) <= order.get(e["source"], 0):
            bad.append(f"accidental cycle via {e['id']}")
        if e["kind"] == "retry" and not (e.get("condition") and order.get(e["target"], 9) < order.get(e["source"], 0)):
            bad.append(f"retry edge {e['id']} needs a condition and an earlier target")
    for n in g["nodes"]:
        if n["kind"] == "dependency" and not n["url"].startswith("https://"):
            bad.append(f"dependency {n['id']} is not https")
    return bad


def parity(text: str, g: dict) -> list[str]:
    """Independent recount of the Markdown against the graph, and every node's source lines against the text."""
    lines, bad = text.splitlines(), []
    want = {"gate": sum(1 for l in lines if GATE.match(l)), "rule": 0, "dependency": sum(1 for l in lines if REF.match(l))}
    secs = _sections(lines)
    r = _find(secs, SEC["rules"])
    want["rule"] = sum(1 for l in lines[r[0]:r[1]] if RULE.match(l)) if r else 0
    for k, w in want.items():
        got = sum(1 for n in g["nodes"] if n["kind"] == k)
        if got != w:
            bad.append(f"{k}: graph has {got}, source has {w}")
    for n in g["nodes"]:
        a, b = n["source"]["lines"]
        if sha("\n".join(lines[a - 1:b])) != n["source"]["line_sha256"]:
            bad.append(f"{n['id']}: source lines changed")
    if g["version"]["content_sha256"] != sha(text):
        bad.append("content hash differs")
    return bad


def definition(g: dict) -> dict:
    """Canonical, reproducible structured definition (what an agent or a human reads from Git; layout is not part of it)."""
    return {"definition_sha256": sha(canon(g)), "graph": g}


# ---------------------------------------------------------------- append-only candidate round trip
def _criteria_domain(gd: Path) -> str | None:
    """Domain of a generation the exported evolution data does not know yet (not recorded), from its frozen criteria."""
    try:
        d = json.loads((gd / "frozen" / "criteria.json").read_text(encoding="utf-8")).get("domain")
    except (OSError, ValueError):
        return None
    return d if isinstance(d, str) else None


def split_candidate(parent: str, candidate: str) -> dict:
    """The only editable surface in the registry is one appended addendum. Returns what a structured editor would own."""
    prefix = parent.rstrip("\n") + "\n"
    if not candidate.startswith(prefix):
        raise ValueError("not append-only: the parent text is not preserved byte for byte")
    rest = candidate[len(prefix):]
    add = rest.lstrip("\n")
    if not add.startswith(ADDENDUM):
        raise ValueError(f"appended block must start with '{ADDENDUM}'")
    return {"separator": rest[:len(rest) - len(add)], "addendum": add}


def join_candidate(parent: str, part: dict) -> str:
    return parent.rstrip("\n") + "\n" + part["separator"] + part["addendum"]


# ---------------------------------------------------------------- diff
def diff_graphs(a: dict, b: dict) -> dict:
    na, nb = {n["id"]: n for n in a["nodes"]}, {n["id"]: n for n in b["nodes"]}
    strip = lambda n: {k: v for k, v in n.items() if k != "source"}  # noqa: E731  (a moved line is not a behaviour change)
    changed = [{"id": i, "fields": sorted(k for k in set(strip(na[i])) | set(strip(nb[i])) if strip(na[i]).get(k) != strip(nb[i]).get(k))}
               for i in na if i in nb and strip(na[i]) != strip(nb[i])]
    ea, eb = {e["id"]: e for e in a["edges"]}, {e["id"]: e for e in b["edges"]}
    return {"from": a["version"]["content_sha256"][:12], "to": b["version"]["content_sha256"][:12],
            "nodes_added": sorted(set(nb) - set(na)), "nodes_removed": sorted(set(na) - set(nb)), "nodes_changed": changed,
            "edges_added": sorted(set(eb) - set(ea)), "edges_removed": sorted(set(ea) - set(eb)),
            "edges_changed": sorted(i for i in ea if i in eb and ea[i] != eb[i]),
            "unchanged_nodes": sum(1 for i in na if i in nb and strip(na[i]) == strip(nb[i]))}


def text_diff_stat(a: str, b: str) -> dict:
    d = list(difflib.unified_diff(a.splitlines(), b.splitlines(), lineterm="", n=0))
    return {"lines_added": sum(1 for x in d if x.startswith("+") and not x.startswith("+++")),
            "lines_removed": sum(1 for x in d if x.startswith("-") and not x.startswith("---"))}


# ---------------------------------------------------------------- dependency lifecycle
SMOKE_RESULTS = ("pass", "fail")
REG_KEYS = {"id", "state", "kind", "reason", "smoke_test", "operator_permission", "fallback", "rollback", "notes"}


def can_set_state(record: dict, new_state: str) -> tuple[bool, str]:
    """`verified` needs a recorded passing smoke test with evidence. Suggestions may reach assessed/planned; nothing else is inferred."""
    if new_state not in DEP_STATES:
        return False, "unknown state"
    st = record.get("smoke_test") or {}
    if new_state == "verified" and not (st.get("result") == "pass" and st.get("checked_at") and st.get("evidence")):
        return False, "verified needs a passing smoke test with time and evidence"
    if new_state == "installed_unverified" and st.get("result") == "pass":
        return False, "a recorded passing smoke test means verified, not installed_unverified"
    if new_state in ("unavailable", "rejected", "deprecated") and not record.get("reason"):
        return False, f"{new_state} needs a recorded reason"
    return True, ""


def load_registry(path: Path | None) -> dict[str, dict]:
    if not path or not Path(path).exists():
        return {}
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    out = {}
    for r in raw.get("records", []):
        extra = set(r) - REG_KEYS
        if extra or "id" not in r:
            raise ValueError(f"dependency record {r.get('id')}: unexpected keys {sorted(extra)}")
        if r.get("kind", "unclassified") not in DEP_KINDS:
            raise ValueError(f"dependency {r['id']}: unknown kind")
        ok, why = can_set_state(r, r.get("state", "discovered"))
        if not ok:
            raise ValueError(f"dependency {r['id']}: {why}")
        out[r["id"]] = r
    return out


def build_dependencies(graphs: dict[str, dict], registry: dict[str, dict]) -> list[dict]:
    deps: dict[str, dict] = {}
    for d, g in graphs.items():
        for n in g["nodes"]:
            if n["kind"] == "dependency":
                x = deps.setdefault(n["id"], {"id": n["id"], "name": n["name"], "url": n["url"], "domains": []})
                if d not in x["domains"]:
                    x["domains"].append(d)
    for i, x in deps.items():
        r = registry.get(i, {})
        x.update(state=r.get("state", "discovered"), kind=r.get("kind", "unclassified"), smoke_test=r.get("smoke_test"), reason=r.get("reason"),
                 operator_permission=r.get("operator_permission"), fallback=r.get("fallback"), rollback=r.get("rollback"))
    return sorted(deps.values(), key=lambda x: x["id"])


# ---------------------------------------------------------------- versions and model
def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def _quality_note(m: dict, gid: str) -> str:
    q = (m.get("evidence_quality") or {}).get(gid)
    return f" <i>(evidence {dash._e(q['status'])}; not promotion eligible)</i>" if q and not q["eligible"] else ""


def build_model(evo_dir: str | Path, evolution: dict | None = None, registry: str | Path | None = None, *, source_prefix: str = "") -> dict:
    evo = Path(evo_dir)
    prod = evo.parent / "v0.3"
    manifest = json.loads(_read(prod / "MANIFEST.json"))
    graphs, texts, versions, probs = {}, {}, [], {}
    for f in sorted((prod / "domains").glob("*.md")):
        d = domain_of_file(f.name)
        if not d:
            continue
        t = _read(f)
        rel = f"{source_prefix}v0.3/domains/{f.name}"
        graphs[d], texts[d] = parse_playbook(t, d, version_id="v0.3", source=rel), t
        probs[d] = validate_graph(graphs[d]) + parity(t, graphs[d])
        want = manifest["files"].get(f"domains/{f.name}")
        versions.append({"domain": d, "version_id": "v0.3", "lifecycle": "production", "sha256": sha(t), "source": rel, "manifest_ok": want == sha(t)})
    evolution = evolution or {}
    gens = {g["id"]: g for g in evolution.get("generations", [])}
    from . import principal_evidence_quality as eq  # overlay status per generation, read from the committed findings; never from scores
    quality = {gid: eq.effective(evo, gid) for gid in gens}
    lineage = {r["profile_sha256"]: r for r in evolution.get("lineage", [])}
    exp: dict[str, dict] = {}
    for gd in sorted(evo.glob("gen-*")):
        for role in ("baseline", "candidate"):
            p = gd / "profiles" / f"{role}.md"
            if not p.exists():
                continue
            t = _read(p)
            h = sha(t)
            g = gens.get(gd.name, {})
            v = exp.setdefault(h, {"domain": dash.ref_domain(g.get("domain") or _criteria_domain(gd) or "software_engineering"), "version_id": h[:12], "lifecycle": role, "sha256": h,
                                   "source": f"{source_prefix}evolution/{gd.name}/profiles/{role}.md", "generations": [], "text": t,
                                   "registry_state": (lineage.get(h) or {}).get("state"), "created_at": (lineage.get(h) or {}).get("created_at") or g.get("created_at")})
            if gd.name not in v["generations"]:
                v["generations"].append(gd.name)
    prod_sha = {v["domain"]: v["sha256"] for v in versions}
    for h, v in exp.items():
        if h == prod_sha.get(v["domain"]):
            v["lifecycle"] = "production_copy"
    compares = []
    for h, v in exp.items():
        if v["lifecycle"] == "candidate":
            d, base = v["domain"], texts[v["domain"]]
            cg = parse_playbook(v["text"], d, version_id=h[:12], source=v["source"])
            try:
                part = split_candidate(base, v["text"])
                rt = join_candidate(base, part) == v["text"]
            except ValueError:
                rt = False
            probs[f"{d}@{h[:12]}"] = validate_graph(cg) + parity(v["text"], cg)
            vv = [gens[x] for x in v["generations"] if x in gens]
            compares.append({"domain": d, "candidate": h[:12], "candidate_sha256": h, "parent": prod_sha[d][:12], "diff": diff_graphs(graphs[d], cg),
                             "text_diff": text_diff_stat(base, v["text"]), "append_only": rt, "round_trip_lossless": rt, "graph": cg,
                             "generations": list(v["generations"]),
                             "outcomes": [{"generation": x["id"], "status": x["status"], "evidence_level": x["evidence_level"], "pairs": x.get("pairs"),
                                           "baseline_score": x.get("baseline_score"), "candidate_score": x.get("candidate_score"),
                                           "regressions": x.get("regressions"), "hypothesis": (x.get("hypothesis") or {}).get("hypothesis"),
                                           "evidence_quality": quality[x["id"]]["status"]} for x in vv]})
    for v in exp.values():
        v.pop("text", None)
        versions.append(v)
    reg = load_registry(Path(registry) if registry else evo / "studio" / "dependencies.json")
    return {"evidence_quality": {k: {"status": v["status"], "eligible": v["eligible_for_confirmation"]} for k, v in quality.items()},
            "graphs": graphs, "versions": versions, "compares": compares, "deps": build_dependencies(graphs, reg), "problems": probs,
            "edit": {"ui_editing": "not_delivered", "supported_surface": "one appended addendum per generation (Playbooks.register), authored in Git/CLI",
                     "round_trip_lossless": all(c["round_trip_lossless"] for c in compares) if compares else None,
                     "reason": "static page: no authenticated write API, no draft/PR controls; everything outside the addendum is protected and read-only"},
            "evolution": evolution}


# ---------------------------------------------------------------- Mermaid and SVG
def to_mermaid(g: dict) -> str:
    lab = lambda s: re.sub(r"[^A-Za-z0-9 .,/+-]", "", s or "")[:48]  # noqa: E731  (no markup characters reach the diagram source)
    out = ["flowchart LR"]
    out += [f'  {n["id"]}["{n["id"]} {lab(n["title"])}"]' for n in g["nodes"] if n["lane"] == "flow"]
    out += [f'  {e["source"]} -->{"|" + lab(e["condition"]) + "|" if e["condition"] else ""} {e["target"]}' for e in g["edges"]]
    rules = [n for n in g["nodes"] if n["kind"] == "rule"]
    if rules:
        out += ["  subgraph rules"] + [f'    {n["id"]}["{n["id"]} {lab(n["condition"])}"]' for n in rules] + ["  end"]
    return "\n".join(out)


def _wrap(s: str, w: int, n: int) -> list[str]:
    ls = textwrap.wrap(s, w) or [""]
    if len(ls) > n:
        ls = ls[:n]
        ls[-1] = ls[-1][:w - 1] + "…"
    return ls


STATE_DASH = {"verified": "", "installed_unverified": "2 3", "discovered": "6 3", "assessed": "4 2", "planned": "8 3 2 3",
              "unavailable": "1 4", "rejected": "1 2", "deprecated": "10 4"}


def to_svg(g: dict, deps: dict[str, dict], uid: str) -> str:
    """Static SVG, no script. Every label is escaped; every node links to its row in the text alternative; state is printed, never colour only."""
    e = dash._e
    flow = [n for n in g["nodes"] if n["lane"] == "flow"]
    GW, GH, GAP, M = 150, 62, 28, 14
    width = max(M * 2 + len(flow) * (GW + GAP) - GAP, 640)
    y0 = 26
    out, pos = [], {}
    for k, n in enumerate(flow):
        x = M + k * (GW + GAP)
        pos[n["id"]] = (x, y0)
        t = _wrap(n["title"], 21, 2)
        out.append(f'<a href="#n-{uid}-{e(n["id"])}"><g class="nd gate"><title>{e(n["id"])} {e(n["title"])}</title><rect x="{x}" y="{y0}" width="{GW}" height="{GH}" rx="6"/>'
                   f'<text x="{x + 8}" y="{y0 + 17}" class="b">{e(n["id"])}</text>' +
                   "".join(f'<text x="{x + 8}" y="{y0 + 33 + 14 * j}">{e(s)}</text>' for j, s in enumerate(t)) + "</g></a>")
    for ed in g["edges"]:
        if ed["source"] not in pos or ed["target"] not in pos:
            continue
        (sx, sy), (tx, ty) = pos[ed["source"]], pos[ed["target"]]
        if ed["kind"] == "sequence":
            out.append(f'<path d="M{sx + GW} {sy + GH // 2} L{tx} {ty + GH // 2}" class="ed" marker-end="url(#a-{uid})"/>')
        else:
            cx1, cx2, by = sx + GW // 2, tx + GW // 2, sy + GH
            out.append(f'<path d="M{cx1} {by} C{cx1} {by + 34} {cx2} {by + 34} {cx2} {by}" class="ed retry" marker-end="url(#a-{uid})"/>'
                       f'<text x="{(cx1 + cx2) // 2 - 50}" y="{by + 36}" class="s">retry: {e(ed["condition"])}</text>')
    y = y0 + GH + 58
    rules = [n for n in g["nodes"] if n["kind"] == "rule"]
    if rules:
        out.append(f'<text x="{M}" y="{y - 6}" class="b">Routing rules (condition, then action)</text>')
        for n in rules:
            s = n["condition"] + (" → " + n["action"] if n["action"] else "")
            out.append(f'<a href="#n-{uid}-{e(n["id"])}"><g class="nd rule"><title>{e(n["id"])}: {e(s)}</title><rect x="{M}" y="{y}" width="{width - 2 * M}" height="22" rx="4"/>'
                       f'<text x="{M + 8}" y="{y + 15}">{e(n["id"])}  {e(_wrap(s, 150, 1)[0])}</text></g></a>')
            y += 26
        y += 14
    dn = [n for n in g["nodes"] if n["kind"] == "dependency"]
    if dn:
        out.append(f'<text x="{M}" y="{y - 4}" class="b">Referenced projects and tools (lifecycle state is printed on each box)</text>')
        cols, bw = 3, (width - 2 * M - 2 * 12) // 3
        for k, n in enumerate(dn):
            x, yy = M + (k % cols) * (bw + 12), y + (k // cols) * 48
            st = (deps.get(n["id"]) or {}).get("state", "discovered")
            out.append(f'<a href="#n-{uid}-{e(n["id"])}"><g class="nd dep st-{e(st)}"><title>{e(n["title"])} ({e(st)})</title>'
                       f'<rect x="{x}" y="{yy}" width="{bw}" height="40" rx="5" stroke-dasharray="{STATE_DASH.get(st, "")}"/>'
                       f'<text x="{x + 8}" y="{yy + 16}">{e(_wrap(n["title"], max(16, bw // 7), 1)[0])}</text><text x="{x + 8}" y="{yy + 32}" class="s">state: {e(st)}</text></g></a>')
        y += ((len(dn) + cols - 1) // cols) * 48 + 6
    ad = next((n for n in g["nodes"] if n["kind"] == "addendum"), None)
    if ad:
        out.append(f'<a href="#n-{uid}-ADD"><g class="nd add"><title>Experimental addendum, {len(ad["bullets"])} item(s)</title><rect x="{M}" y="{y}" width="{width - 2 * M}" height="30" rx="5"/>'
                   f'<text x="{M + 8}" y="{y + 19}">Experimental addendum appended to the parent: {len(ad["bullets"])} listed item(s), {ad["line_count"]} lines, sha256 {e(ad["text_sha256"][:12])}</text></g></a>')
        y += 38
    h = y + 10
    n_flow = ", ".join(f'{n["id"]} {n["title"]}' for n in flow)
    desc = (f"Decision flow {n_flow}, in sequence" + ("; one retry edge from G5 back to G4 when a quality gate fails" if any(x["kind"] == "retry" for x in g["edges"]) else "") +
            f"; {len(rules)} routing rules; {len(dn)} referenced projects. The same content follows as tables.")
    return (f'<svg role="img" aria-labelledby="t-{uid} d-{uid}" viewBox="0 0 {width} {h}" width="100%" preserveAspectRatio="xMinYMin meet" xmlns="http://www.w3.org/2000/svg">'
            f'<title id="t-{uid}">{e(LABELS.get(g["domain"], g["domain"]))} playbook {e(g["version"]["id"])}: decision graph</title><desc id="d-{uid}">{e(desc)}</desc>'
            f'<defs><marker id="a-{uid}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto"><path d="M0 0L10 5L0 10z" class="ar"/></marker></defs>'
            + "".join(out) + "</svg>")


# ---------------------------------------------------------------- HTML
STUDIO_CSS = (".gr svg{max-width:100%;height:auto;border:1px solid var(--bd);border-radius:6px;background:var(--card)}"
              ".nd rect{fill:var(--card);stroke:var(--fg);stroke-width:1.4}.nd.gate rect{stroke-width:2}.nd.dep.st-verified rect{stroke-width:3}.nd.add rect{stroke-dasharray:6 3}"
              ".nd text,.gr text{fill:var(--fg);font:12px system-ui,sans-serif}.gr text.b{font-weight:700}.gr text.s{font-size:11px;fill:var(--mut)}"
              ".ed{fill:none;stroke:var(--fg);stroke-width:1.6}.ed.retry{stroke-dasharray:5 3}.ar{fill:var(--fg)}"
              "nav.dn{display:flex;flex-wrap:wrap;gap:6px 14px;margin:10px 0 18px}pre.mm{overflow:auto;border:1px solid var(--bd);padding:8px;background:var(--card);font-size:12px}"
              ".st{font-weight:700}")


def _table(head, rows, cap=None) -> str:
    h = "".join(f'<th scope="col">{dash._e(x)}</th>' for x in head)
    body = "".join("<tr>" + "".join(c if str(c).startswith("<td") else f"<td>{dash._e(c)}</td>" for c in r) + "</tr>" for r in rows)
    return (f"<table>{'<caption>' + dash._e(cap) + '</caption>' if cap else ''}<thead><tr>{h}</tr></thead><tbody>"
            + (body or f'<tr><td colspan="{len(head)}">none</td></tr>') + "</tbody></table>")


def _td(v, cls="") -> str:
    return f'<td{" class=" + cls if cls else ""}>{dash._e(v)}</td>'


def _ext(url: str) -> str:
    u = dash.safe_external(url)
    return f'<a href="{dash._e(u)}" rel="noopener noreferrer">{dash._e(url)}</a>' if u else f"<code>{dash._e(url)}</code> (host not on the link allowlist, shown as text)"


def _domain_section(m: dict, d: str) -> str:
    e, g = dash._e, m["graphs"][d]
    uid = d
    deps = {x["id"]: x for x in m["deps"]}
    ev = m["evolution"]
    cov = next((c for c in ev.get("coverage", []) if dash.ref_domain(c.get("domain")) == d), None)
    gens = [x for x in ev.get("generations", []) if dash.ref_domain(x["domain"]) == d]
    vers = [v for v in m["versions"] if dash.ref_domain(v["domain"]) == d]
    vrows = []
    for v in sorted(vers, key=lambda v: (v["lifecycle"] != "production", str(v.get("created_at")))):
        extra = ("manifest hash " + ("matches" if v["manifest_ok"] else "DIFFERS")) if "manifest_ok" in v else ", ".join(v.get("generations", []))
        vrows.append([_td(v["version_id"]), _td(v["lifecycle"]), f"<td><code>{e(v['sha256'][:12])}</code></td>", _td(v.get("registry_state") or "-"),
                      _td(v.get("created_at") or "-"), _td(extra), f"<td><code>{e(v['source'])}</code></td>"])
    ev_html = ("<p><b>FIES evidence:</b> " + (f"{len(gens)} generation(s), best evidence {e(cov.get('best_evidence'))}. " if cov else "Unavailable. ") +
               (" ".join(f'<a href="index.html#gen-{e(x["id"])}">{e(x["id"])} {e(x["status"])}</a>' + _quality_note(m, x["id"]) for x in gens) if gens else
                "No FIES record exists for this domain: <b>not evaluated</b>. Nothing here implies this playbook is better or worse than any alternative.") + "</p>")
    gates = [n for n in g["nodes"] if n["kind"] == "gate"]
    rules = [n for n in g["nodes"] if n["kind"] == "rule"]
    dn = [n for n in g["nodes"] if n["kind"] == "dependency"]
    rows = lambda ns, cols: [[f'<td id="n-{uid}-{e(n["id"])}">{e(n["id"])}</td>'] + [_td(n.get(c)) for c in cols] + [_td(f"{n['source']['file']}:{n['source']['lines'][0]}")] for n in ns]  # noqa: E731
    drows = []
    for n in dn:
        x = deps.get(n["id"], {})
        drows.append([f'<td id="n-{uid}-{e(n["id"])}">{e(n["title"])}</td>', f'<td class="st">{e(x.get("state", "discovered"))}</td>', _td(x.get("kind", "unclassified")),
                      "<td>" + _ext(n["url"]) + "</td>", _td(("smoke test " + x["smoke_test"]["result"] + " at " + x["smoke_test"]["checked_at"]) if x.get("smoke_test") else "no smoke test recorded")])
    dd = g["details"]
    det = "".join(f"<h4>{e(t)}</h4>" + (f"<p>{e(v)}</p>" if isinstance(v, str) else "<ul>" + "".join(f"<li>{e(i)}</li>" for i in v) + "</ul>")
                  for t, v in (("Workflow owner and decision rule", dd["decision_rule"]), ("Domain quality gates", dd["quality_gates"]),
                               ("Runtime boundary", dd["runtime_boundary"] or []), ("Authority boundaries (governance)", dd["authority_boundaries"] or []),
                               ("Placement and dependencies", dd["placement"]), ("Startup checklist", dd["startup_checklist"]), ("Failure and fallback", dd["fallback"])) if v)
    probs = m["problems"].get(d, [])
    return (f'<section id="domain-{e(d)}" class="gr"><h2>{e(LABELS[d])}</h2><p class="mut">{e(dd.get("status_line") or "")}</p>'
            f'{"" if not probs else "<p class=warn>Graph check problems: " + e("; ".join(probs)) + "</p>"}'
            f"{ev_html}<h3>Versions (chronological)</h3>"
            + _table(["Version", "Lifecycle", "sha256 (12)", "Registry state", "Created", "Detail", "Source"], vrows)
            + f"<h3>Decision graph of production v0.3</h3>{to_svg(g, deps, uid)}"
            f"<details><summary>Text alternative: gates</summary>{_table(['Id', 'Title', 'Principal action', 'System / method', 'Hand-off evidence', 'Source'], rows(gates, ['title', 'principal_action', 'system_method', 'handoff_evidence']))}</details>"
            f"<details><summary>Text alternative: routing rules ({len(rules)})</summary>{_table(['Id', 'Condition', 'Action', 'Source'], rows(rules, ['condition', 'action']))}</details>"
            f"<details><summary>Referenced projects and dependency lifecycle ({len(dn)})</summary>{_table(['Name', 'Lifecycle state', 'Kind', 'Official reference', 'Smoke test'], drows)}</details>"
            f"<details><summary>Governance, boundaries and fallback text</summary>{det}</details>"
            f'<details><summary>Mermaid source (same graph, for tools)</summary><pre class="mm">{e(to_mermaid(g))}</pre></details>'
            f'<p class="mut">Definition: <code>studio/graphs/{e(d)}.json</code> (definition sha256 <code>{e(definition(g)["definition_sha256"][:12])}</code>).</p></section>')


def _compare_section(m: dict) -> str:
    e = dash._e
    if not m["compares"]:
        return "<section id=compare><h2>Version comparison</h2><p>No experimental candidate is registered.</p></section>"
    out = ["<section id=compare><h2>Version comparison: production v0.3 vs experimental candidates</h2>"
           "<p>Each candidate is the parent text plus one appended addendum. Scores are shown per generation and are <b>not</b> pooled: the metric, dataset and frozen rubric differ between generations, so cross-generation deltas are not comparable.</p>"]
    for c in m["compares"]:
        d, add = c["diff"], next((n for n in c["graph"]["nodes"] if n["kind"] == "addendum"), None)
        out.append(f'<h3 id="cmp-{e(c["candidate"])}">{e(LABELS.get(c["domain"], c["domain"]))}: <code>{e(c["parent"])}</code> to <code>{e(c["candidate"])}</code></h3>')
        out.append(_table(["Measure", "Value"], [["Parent (production v0.3) sha256", c["parent"]], ["Candidate sha256", c["candidate_sha256"]],
                                                 ["Append-only (parent preserved byte for byte)", "yes" if c["append_only"] else "NO"],
                                                 ["Round trip split/join reproduces candidate", "yes" if c["round_trip_lossless"] else "NO"],
                                                 ["Text diff", f"+{c['text_diff']['lines_added']} / -{c['text_diff']['lines_removed']} lines"],
                                                 ["Graph: nodes added", ", ".join(d["nodes_added"]) or "none"], ["Graph: nodes removed", ", ".join(d["nodes_removed"]) or "none"],
                                                 ["Graph: nodes changed", ", ".join(x["id"] for x in d["nodes_changed"]) or "none"],
                                                 ["Graph: unchanged nodes", d["unchanged_nodes"]], ["Graph: edges added or removed", len(d["edges_added"]) + len(d["edges_removed"])]]))
        if add:
            out.append("<details><summary>Addendum content (bounded, escaped)</summary><ul>" + "".join(f"<li>{e(b)}</li>" for b in add["bullets"]) + "</ul>"
                       f"{'<p>(text truncated at the display cap)</p>' if add['text_truncated'] else ''}</details>")
        rows = [[f'<td><a href="index.html#gen-{e(o["generation"])}">{e(o["generation"])}</a></td>', _td(o["status"]), _td(o["evidence_level"]), _td(o["pairs"]),
                 _td(o["baseline_score"] if o["baseline_score"] is not None else "Unavailable"), _td(o["candidate_score"] if o["candidate_score"] is not None else "Unavailable"),
                 _td(o["regressions"] if o["regressions"] is not None else "Unavailable"), _td(o.get("hypothesis") or "Unavailable"),
                 _td(o.get("evidence_quality", "unassessed"))] for o in c["outcomes"]]
        out.append(_table(["Generation", "Outcome", "Evidence label", "Pairs", "Baseline", "Candidate", "Regressions", "Hypothesis", "Evidence quality"], rows, "Observed outcomes from FIES (per generation, not comparable across rows)"))
    return "".join(out) + "</section>"


def _deps_section(m: dict) -> str:
    e = dash._e
    cnt = {s: sum(1 for x in m["deps"] if x["state"] == s) for s in DEP_STATES}
    rows = [[_td(x["name"]), f'<td class="st">{e(x["state"])}</td>', _td(x["kind"]), _td(", ".join(LABELS[d] for d in x["domains"])),
             "<td>" + _ext(x["url"]) + "</td>", _td(("pass at " + x["smoke_test"]["checked_at"]) if x.get("smoke_test") and x["smoke_test"].get("result") == "pass" else "none recorded")] for x in m["deps"]]
    return ("<section id=dependencies><h2>Dependency lifecycle</h2><p>States: " + ", ".join(f"{e(s)} {cnt[s]}" for s in DEP_STATES) +
            ". A reference named in a playbook is <b>discovered</b>, nothing more: the playbooks are research proposals and say nothing was installed or executed. "
            "<b>verified</b> requires a recorded passing smoke test with time and evidence; the registry loader rejects it otherwise. Kind stays <i>unclassified</i> until a record sets it.</p>"
            + _table(["Name", "State", "Kind", "Used by", "Official reference", "Smoke test"], rows) + "</section>")


def render(m: dict, *, generated_at: str, dashboard_href: str = "index.html") -> str:
    e = dash._e
    nav = "".join(f'<a href="#domain-{d}">{e(LABELS[d])}</a>' for d in DOMAINS)
    ed = m["edit"]
    return dash.wrap_tables(f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'; base-uri \'none\'; form-action \'none\'">'
            f"<title>Principal Playbook Studio</title><style>{dash.CSS}{STUDIO_CSS}</style></head><body><!--STALE-->"
            f'<header><h1>Principal Playbook Studio</h1><p>Read-only decision graphs of the 12 Principal playbooks. Generated {e(generated_at)}. '
            f'<a href="{e(dashboard_href)}">Back to the evolution dashboard</a></p></header>'
            f'<div class="warn"><b>Read first.</b> Graphs are derived from the Markdown playbooks in Git; every node lists its source line. '
            f"A graph says how a playbook is written, not that it works: effectiveness evidence lives only in the FIES-backed dashboard. "
            f"Candidate editing: <b>{e(ed['ui_editing'].replace('_', ' '))}</b>. {e(ed['reason'])}. Supported edit surface: {e(ed['supported_surface'])}. "
            f"Split/join round trip reproduces every registered candidate: {e({True: 'yes', False: 'NO', None: 'no candidate to test'}[ed['round_trip_lossless']])}. "
            f"Production profiles are never modified by this page or its generator.</div>"
            f'<nav class="dn" aria-label="Domains">{nav}<a href="#compare">Version comparison</a><a href="#dependencies">Dependencies</a></nav>'
            + "".join(_domain_section(m, d) for d in DOMAINS) + _compare_section(m) + _deps_section(m)
            + "</body></html>\n")


def write_bundle(m: dict, out: Path, *, generated_at: str) -> list[str]:
    """Writes studio.html and studio/graphs/<domain>.json under `out`; returns written relative paths."""
    (out / "studio" / "graphs").mkdir(parents=True, exist_ok=True)
    written = ["studio.html"]
    (out / "studio.html").write_text(render(m, generated_at=generated_at), encoding="utf-8")
    for d, g in m["graphs"].items():
        p = f"studio/graphs/{d}.json"
        (out / p).write_text(json.dumps(definition(g), indent=2, sort_keys=True) + "\n", encoding="utf-8")
        written.append(p)
    (out / "studio" / "dependencies.json").write_text(json.dumps({"schema": "studio-deps-v1", "records": m["deps"]}, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    written.append("studio/dependencies.json")
    return written


def perf_probe(n_nodes: int = 60) -> float:
    """Seconds to render a synthetic graph of n gates (spec: 50+ nodes must not hang)."""
    nodes = [{"id": f"G{i}", "kind": "gate", "lane": "flow", "title": f"Gate {i}", "source": {}} for i in range(n_nodes)]
    g = {"domain": "software_engineering", "version": {"id": "x"}, "nodes": nodes,
         "edges": [{"id": f"G{i}>G{i + 1}", "source": f"G{i}", "target": f"G{i + 1}", "kind": "sequence", "condition": None} for i in range(n_nodes - 1)]}
    t = time.perf_counter()
    to_svg(g, {}, "perf")
    return time.perf_counter() - t
