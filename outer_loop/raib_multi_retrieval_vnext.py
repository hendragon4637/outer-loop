"""Multi-intent, rights-aware RAIB retrieval across original and vNext indexes.

Unlike a single conjunction-only FTS query this searches every independent
intent using bounded single-term and expanded lexical queries. No embeddings,
synthetic previews or automatic approval. Results are candidates, not policy.
"""
from __future__ import annotations

import os
import re
from typing import Any

ALIASES = {
    "ui": ("interface", "layout", "typography", "design", "responsive"),
    "ux": ("usability", "interaction", "navigation", "experience"),
    "dashboard": ("analytics", "report", "kpi", "chart", "visualization"),
    "analytics": ("dashboard", "report", "chart", "metric", "data"),
    "visual": ("render", "art", "illustration", "design"),
    "animation": ("motion", "rig", "character", "movement"),
}
STOPWORDS = {"and", "the", "with", "for", "a", "of", "to", "or", "in"}


def expand_queries(label: str, queries: list[str] | None = None) -> list[str]:
    """Return bounded OR-style search probes; each probe remains a safe literal."""
    seeds = list(queries) if queries else [label]
    output: list[str] = []
    for phrase in seeds:
        phrase = str(phrase).strip()
        if phrase and phrase.casefold() not in [s.casefold() for s in output]:
            output.append(phrase[:120])
    tokens: list[str] = []
    for phrase in seeds:
        tokens.extend(re.findall(r"[A-Za-z0-9_-]+", phrase.casefold()))
    keywords = [token for token in tokens if token not in STOPWORDS and len(token) >= 2]
    # Reserve probe budget for literal terms before expanding synonyms.
    for query in keywords + [alias for token in keywords for alias in ALIASES.get(token, ())]:
        if query.casefold() not in [s.casefold() for s in output]:
            output.append(query)
        if len(output) >= 12:
            break
    return output[:12]


def _candidate(record: dict[str, Any], kind: str, detail: dict[str, Any]) -> dict[str, Any]:
    identity = record.get("package_id") or record.get("reference_id")
    quality = str(record.get("quality_status") or record.get("review_status") or "UNKNOWN")
    if kind == "vnext_package":
        derivatives = detail.get("derivatives", [])
        visuals = [{"id": d.get("derivative_id"), "kind": d.get("kind"),
                    "sha256": d.get("output_sha256"), "quality_status": d.get("quality_status")}
                   for d in derivatives]
        origin = detail.get("source_url", "")
        revision = detail.get("source_revision", "")
        source_hash = detail.get("original_archive_sha256", "")
    else:
        visuals = [{"id": r.get("representation_id"), "kind": r.get("kind"),
                    "sha256": r.get("sha256"), "mime_type": r.get("mime_type"),
                    "evidence": r.get("evidence")}
                   for r in detail.get("representations", [])]
        origin = detail.get("source_url", "")
        revision = detail.get("source_revision", "")
        source_hash = record.get("sha256", "")
    return {
        "reference_id": identity, "record_type": kind,
        "title": record.get("title", ""), "license": record.get("license", ""),
        "review_status": quality, "approved": quality == "APPROVED",
        "source": origin, "source_revision": revision, "sha256": source_hash,
        "manifest_hash": record.get("manifest_hash", ""),
        "preview_candidates": visuals,
        "has_authentic_preview": bool(visuals),
    }


def _package_derivatives(bank, package_id: str) -> list[dict[str, Any]]:
    with bank.connect() as con:
        return [dict(x) for x in con.execute(
            "SELECT derivative_id,kind,output_sha256,quality_status "
            "FROM derivative_vnext WHERE package_id=? ORDER BY created_at DESC LIMIT 8",
            (package_id,))]


def _distinct_ranked(ranked, limit, families):
    """Collapse the already eligible ranked pool, then fill available slots."""
    seen_hashes = set()
    seen_families = set()
    selected = []
    for item in ranked:
        digest = item["sha256"]
        family = families.get((item["record_type"], item["reference_id"], digest))
        if digest and digest in seen_hashes or family and family in seen_families:
            continue
        if digest:
            seen_hashes.add(digest)
        if family:
            seen_families.add(family)
        selected.append(item)
        if len(selected) == limit:
            break
    return selected


def search_multi(bank_root, intents: list[dict[str, Any]], *,
                 per_intent_limit: int = 6, approved_only: bool = False,
                 families: dict[tuple[str, str, str], str] | None = None) -> dict[str, Any]:
    """Read the existing catalog through its own rights-checked public helpers.

    An absent coverage category is returned explicitly, never silently dropped.
    Inputs are lexical intent probes, not SQL/FTS expressions passed through.
    """
    if not 1 <= len(intents) <= 6:
        raise ValueError("1-6 explicit intent categories required")
    if not 1 <= per_intent_limit <= 20:
        raise ValueError("invalid per-intent limit")
    from .raib_vnext import RAIBPackages
    from .reference_bank import AccessDenied, ReferenceBank
    packages = RAIBPackages(bank_root)
    bank = ReferenceBank(bank_root)
    groups = []
    semantic_used = False
    with bank._batch_retrieval_audit():
        for intent in intents:
            label = str(intent.get("category", "")).strip()
            if not label or len(label) > 120:
                raise ValueError("intent category required (max 120 characters)")
            if not isinstance(intent.get("queries", []), list):
                raise ValueError("intent queries must be a list")
            probes = expand_queries(label, intent.get("queries", []))
            pool: dict[str, dict[str, Any]] = {}
            for query in probes:
                # Separate probe searches avoid an accidental FTS5 AND across concepts.
                for raw in packages.search(query, limit=20, approved_only=approved_only):
                    key = "vnext_package:" + raw["package_id"]
                    if key not in pool:
                        detail = packages.get(raw["package_id"])
                        detail["derivatives"] = _package_derivatives(packages, raw["package_id"])
                        pool[key] = _candidate(raw, "vnext_package", detail) | {"matched_queries": []}
                    pool[key]["matched_queries"].append(query)
                for raw in packages.search_legacy(query, limit=20, approved_only=approved_only):
                    key = "legacy_reference:" + raw["reference_id"]
                    if key not in pool:
                        try:
                            detail = bank.get(raw["reference_id"], actor="principal")
                        except (AccessDenied, KeyError):
                            continue
                        if approved_only and detail.get("review_status") != "APPROVED":
                            continue
                        pool[key] = _candidate(raw, "legacy_reference", detail) | {"matched_queries": []}
                    pool[key]["matched_queries"].append(query)
                # Also search the existing LIKE-based index. It can contain records
                # that are not yet reindexed in the vNext FTS mirror.
                for raw in bank.search(query, actor="principal", max_results=20):
                    if approved_only and raw.get("review_status") != "APPROVED":
                        continue
                    key = "legacy_reference:" + raw["reference_id"]
                    if key not in pool:
                        try:
                            detail = bank.get(raw["reference_id"], actor="principal")
                        except (AccessDenied, KeyError):
                            continue
                        if approved_only and detail.get("review_status") != "APPROVED":
                            continue
                        pool[key] = _candidate(raw, "legacy_reference", detail) | {"matched_queries": []}
                    pool[key]["matched_queries"].append(query)
            ranked = sorted(
                pool.values(),
                key=lambda r: (
                    -len(set(r["matched_queries"])),
                    -int(r["approved"]),
                    -int(r["has_authentic_preview"]),
                    str(r["reference_id"]),
                ),
            )
            # Default off; optional worker never changes the canonical catalog.
            if os.environ.get("OUTER_LOOP_RAIB_EMBEDDING_MODE") in {"shadow", "hybrid"}:
                from .raib_embedding_retrieval_vnext import augment
                ranked, used = augment(bank_root, label, intent.get("queries", []),
                                       ranked, packages, bank, _candidate, _package_derivatives)
                semantic_used = semantic_used or used
            ranked = _distinct_ranked(ranked, per_intent_limit, families or {})
            groups.append({
                "category": label, "queries_attempted": probes,
                "coverage": "FOUND" if ranked else "GAP",
                "count": len(ranked),
                "references": ranked,
                "preview_coverage": sum(bool(r["preview_candidates"]) for r in ranked),
            })
    return {"schema_version": "raib-multi-intent.v2",
            "approved_only": approved_only, "groups": groups,
            "missing_categories": [g["category"] for g in groups if g["coverage"] == "GAP"],
            "interpretation": (("Search coverage uses lexical and optional local semantic evidence. "
                                if semantic_used else "Search coverage is lexical, not semantic. ")
                               + ("Provisional hybrid relevance is not independently validated. "
                                  if semantic_used and os.environ.get("OUTER_LOOP_RAIB_HYBRID_GAP_POLICY") == "conservative" else "")
                               + "PENDING candidates are not approved exemplars. "
                               "Preview metadata is not proof of GUI rendering.")}


def render_reference_pack(search: dict[str, Any]) -> str:
    """Human-readable review text; explicitly preserves all intent categories."""
    lines = ["# RAIB reference evidence — multi-category retrieval", "",
             "This is source/catalog evidence, not independent quality approval.",
             "Previews are authentic only when their recorded bytes are verified.", ""]
    for group in search["groups"]:
        lines.extend(["## " + group["category"], "",
                      "Coverage: **" + group["coverage"] + "**; "
                      + str(group["count"]) + " candidate(s); "
                      + str(group["preview_coverage"]) + " with preview metadata.", ""])
        for item in group["references"]:
            label = str(item["title"]).replace("\n", " ")[:160]
            lines.extend([
                "- **" + label + "** — " + str(item["reference_id"]),
                "  - Status: " + item["review_status"] +
                "; Source type: " + item["record_type"] +
                "; Rights/license: " + (item["license"] or "not reported"),
                "  - Source: " + (item["source"] or "not reported") +
                "; Revision: " + (item["source_revision"] or "not reported"),
                "  - Evidence: " + str(len(item["preview_candidates"])) +
                " preview record(s); source SHA-256: " + (item["sha256"] or "not reported"),
            ])
            if item["review_status"] != "APPROVED":
                lines.append("  - **Unapproved: discussion/reference inspection only.**")
        if not group["references"]:
            lines.append("No matching references found. Additional acquisition or ingestion may be required.")
        lines.append("")
    lines.extend(["## Coverage gaps", "",
                  ", ".join(search["missing_categories"]) if search["missing_categories"] else ("None detected by this retrieval probe." if "optional local semantic" in search.get("interpretation", "") else "None detected by this lexical probe."),
                  "", "Never infer that an absent reference is approved or that a preview was viewed in the GUI."])
    return "\n".join(lines) + "\n"
