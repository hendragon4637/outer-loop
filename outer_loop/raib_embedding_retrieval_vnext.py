"""Opt-in retrieval adapter. Never grants eligibility or modifies canonical data."""
from __future__ import annotations

import logging
import math
import os
from pathlib import Path

from .raib_embedding_vnext import Catalog, request

LOG = logging.getLogger(__name__)


def fuse(lexical, semantic, *, lexical_weight=2.0, text_weight=1.0,
         visual_weight=1.0, k=60):
    """Deterministic weighted RRF, one contribution per modality per reference."""
    scores = {}
    records = {}
    def key(item):
        return item["record_type"], item["reference_id"]
    for rank, item in enumerate(lexical, 1):
        ident = key(item)
        records[ident] = item
        scores[ident] = lexical_weight / (k + rank)
    for modality, weight in (("text", text_weight), ("image", visual_weight)):
        arm = [x for x in semantic if x[0] == modality]
        for rank, (_, item) in enumerate(arm, 1):
            ident = key(item)
            records.setdefault(ident, item)
            scores[ident] = scores.get(ident, 0) + weight / (k + rank)
    return [records[x] for x in sorted(scores, key=lambda x: (-scores[x], x))]


def augment(bank_root, label, queries, ranked, packages, bank, make_candidate, package_derivatives):
    """Return original ranked list on off/shadow/unavailable/error. Semantic additions
    require current approval, principal access, and a current source-vector binding.
    """
    mode = os.environ.get("OUTER_LOOP_RAIB_EMBEDDING_MODE", "off")
    if mode not in {"shadow", "hybrid"}:
        return ranked, False
    path = os.environ.get("OUTER_LOOP_RAIB_EMBEDDING_SOCKET", "")
    if not path or not Path(path).is_absolute():
        return ranked, False
    try:
        query = " ".join([label] + [str(x) for x in queries[:3]])[:480]
        hits = request(path, query)
        if not hits:
            return ranked, False
        catalog = Catalog(bank_root)
        eligible = {s.binding: s for s in catalog.sources()}
        additions = []
        seen = set()
        for h in hits:
            kind, rid, modality = h["record_type"], h["reference_id"], h["modality"]
            identity = (kind, rid, modality)
            source = eligible.get((*identity, h["key"]))
            if identity in seen or source is None:
                continue
            if modality == "image" and not catalog.image_is_current(source):
                continue
            seen.add(identity)
            if kind == "vnext_package":
                detail = packages.get(rid)
                if detail["quality_status"] != "APPROVED":
                    continue
                detail["derivatives"] = package_derivatives(packages, rid)
                item = make_candidate(detail, kind, detail)
            elif kind == "legacy_reference":
                detail = bank.get(rid, actor="principal")
                if detail["review_status"] != "APPROVED":
                    continue
                item = make_candidate(detail, kind, detail)
            else:
                continue
            item["matched_queries"] = []
            additions.append((modality, item))
        if mode == "shadow":
            LOG.info("RAIB embedding shadow: lexical=%d eligible_semantic=%d", len(ranked), len(additions))
            return ranked, False
        if not additions:
            return ranked, False
        weights = [float(os.environ.get(name, default)) for name, default in (
            ("OUTER_LOOP_RAIB_LEXICAL_WEIGHT", "2"),
            ("OUTER_LOOP_RAIB_TEXT_WEIGHT", "1"),
            ("OUTER_LOOP_RAIB_VISUAL_WEIGHT", "1"))]
        if any(not math.isfinite(x) or not 0 < x <= 10 for x in weights):
            raise ValueError("invalid fusion weights")
        return fuse(ranked, additions, lexical_weight=weights[0],
                    text_weight=weights[1], visual_weight=weights[2]), True
    except Exception as exc:
        LOG.warning("RAIB embedding unavailable; lexical fallback (%s)", type(exc).__name__)
        return ranked, False
