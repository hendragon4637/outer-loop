"""
Policy lifecycle, retrieval and snapshots (Level 7 plan, Gate 2 items 1 + 4).

policy.py stores entries; this module decides which of them a judge may see
and how an entry moves between states.

Lifecycle (illegal transitions are refused, see write_tiers.check)::

    candidate --gate/human--> active --system/human--> retired
        |                                  ^               |
        +--gate/human/system--> rejected   +---human-------+   (rejected is final)

* Only ``active`` entries ever reach a judge.
* A candidate older than ``OUTER_LOOP_PROPOSAL_TTL_DAYS`` (30) is rejected as
  expired; an active entry with ``expires_at`` in the past is retired.
* Counters: every judged finding that saw an entry updates ``uses`` and
  ``agreed_count`` / ``disagreed_count`` once a human reviews it
  (``record_outcome``). Retire when disagreed > agreed after
  ``OUTER_LOOP_LESSON_MIN_USES`` (5) uses.

Retrieval (``lessons_for_judge``) -- no model call:

  1. metadata filter: active, consumer ``judge``, dimension match, global
     entries only when the project's domain matches, superseded entries
     hidden, and the **leakage filter** (an entry derived from any non-train
     golden case is invisible, unassigned cases fail closed);
  2. precedence: locked > project > global > human-agreed > recency;
  3. when more than ``OUTER_LOOP_BM25_FROM`` (30) entries survive step 1 and a
     query is given, BM25 ranks them (learned entries weighted 0.7, scores
     under 0.20 of the best dropped); below that count there is nothing to rank;
  4. at most ``OUTER_LOOP_LESSONS_TOPK`` (5) entries and
     ``OUTER_LOOP_LESSONS_MAX_TOKENS`` (800) estimated tokens.

Snapshots make replays reproducible: ``snapshot`` stores the exact entries a
judge would see under an id (a content hash); a replay pinned to that id sees
those lessons forever, whatever the live store does afterwards. The id
``none`` is the empty snapshot (the "without the lesson" arm of the benefit
gate). Manifests live in the git-backed ``_policy`` repo.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Optional

from . import flags, git_ops, golden_labels, policy as policy_mod, policy_repo, write_tiers

SNAP_DIR = "policy/snapshots"
PROPOSAL_REJECTIONS = "policy/rejected_proposals.json"
DOMAIN_FILE = "policy_domain.json"
NO_SNAPSHOT = "none"


class PolicyViolation(ValueError):
    """A proposal or write the policy rules refuse. ``code`` is stable."""

    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


def settings() -> dict[str, Any]:
    return {
        "top_k": _env_int("OUTER_LOOP_LESSONS_TOPK", 5),
        "max_tokens": _env_int("OUTER_LOOP_LESSONS_MAX_TOKENS", 800),
        "bm25_from": _env_int("OUTER_LOOP_BM25_FROM", 30),
        "bm25_threshold": _env_float("OUTER_LOOP_BM25_THRESHOLD", 0.20),
        "learned_weight": _env_float("OUTER_LOOP_LEARNED_WEIGHT", 0.7),
        "proposal_ttl_days": _env_int("OUTER_LOOP_PROPOSAL_TTL_DAYS", 30),
        "min_uses": _env_int("OUTER_LOOP_LESSON_MIN_USES", 5),
        "max_active_per_dimension": _env_int("OUTER_LOOP_MAX_ACTIVE_PER_DIMENSION", 30),
        "max_rule_chars": _env_int("OUTER_LOOP_MAX_RULE_CHARS", 300),
        "snapshots_keep": _env_int("OUTER_LOOP_SNAPSHOTS_KEEP", 30),
    }


# ---------------------------------------------------------------------------
# normalising + locating entries
# ---------------------------------------------------------------------------

def normalize(entry: dict[str, Any]) -> dict[str, Any]:
    """Fill the Gate 2 fields on an entry written before they existed.
    Legacy entries become active, judge-consumed, unlocked, origin human."""
    e = dict(entry)
    e.setdefault("status", "active")
    e.setdefault("consumers", ["judge"])
    e.setdefault("evidence_runs", [])
    e.setdefault("agreed_count", 0)
    e.setdefault("disagreed_count", 0)
    e.setdefault("dream_up_count", 0)      # dream votes: telemetry only, never move retirement (review C4)
    e.setdefault("dream_down_count", 0)
    e.setdefault("uses", 0)
    e.setdefault("locked", False)
    e.setdefault("origin", "human")
    e.setdefault("history", [{"at": e.get("created_at"), "event": "created", "status": e["status"]}])
    if e.get("entry_type") == "lesson" and not e.get("rule"):
        e["rule"] = e.get("statement")
    return e


def _entry_path(base_dir: Path, entry: dict[str, Any]) -> Path:
    if entry["scope"] == "global":
        return policy_mod._global_dir(Path(base_dir)) / f"{entry['entry_id']}.json"
    return policy_mod._project_dir(Path(base_dir), entry["project_id"]) / f"{entry['entry_id']}.json"


def find(base_dir: Path, project_id: Optional[str], entry_id: str) -> dict[str, Any]:
    for e in policy_mod.list_entries(Path(base_dir), project_id):
        if e["entry_id"] == entry_id:
            return normalize(e)
    raise FileNotFoundError(f"no policy entry {entry_id!r} (project {project_id!r})")


def _save(base_dir: Path, entry: dict[str, Any], message: str) -> None:
    """Rewrite an existing entry in place (same chokepoint as a new one)."""
    if entry["scope"] == "global" and policy_mod.repo_backed(Path(base_dir)):
        policy_repo.write(base_dir, {f"{policy_mod.REPO_GLOBAL_REL}/{entry['entry_id']}.json": git_ops.dump_json(entry)}, message)
        return
    if entry["scope"] == "global":
        _entry_path(base_dir, entry).write_text(git_ops.dump_json(entry))
        return
    ws = Path(base_dir) / "workspace" / entry["project_id"]
    git_ops.write_and_commit_outer_loop_files(ws, {f"{policy_mod.POLICY_SUBDIR}/{entry['entry_id']}.json": git_ops.dump_json(entry)}, message=message)


def _hist(entry: dict[str, Any], event: str, **kw: Any) -> None:
    entry.setdefault("history", []).append({"at": _now().isoformat(), "event": event, **kw})


# ---------------------------------------------------------------------------
# transitions
# ---------------------------------------------------------------------------

FREEZE_FILE = "LESSONS_FROZEN"


def freeze_path(base_dir: Path) -> Path:
    return Path(base_dir) / ".rails" / FREEZE_FILE


def frozen(base_dir: Path) -> Optional[dict[str, Any]]:
    p = freeze_path(base_dir)
    try:
        return json.loads(p.read_text()) if p.is_file() else None
    except json.JSONDecodeError:
        return {"reason": "unreadable freeze file (treated as frozen)"}


def freeze(base_dir: Path, reason: str) -> dict[str, Any]:
    """Stop the benefit gate and the dream from activating lessons (the
    manager's response to a judge below the bar). A human may still activate."""
    rec = {"at": _now().isoformat(), "reason": reason}
    freeze_path(base_dir).parent.mkdir(parents=True, exist_ok=True)
    freeze_path(base_dir).write_text(json.dumps(rec))
    return rec


def unfreeze(base_dir: Path) -> bool:
    p = freeze_path(base_dir)
    if p.is_file():
        p.unlink()
        return True
    return False


def transition(
    base_dir: Path, project_id: Optional[str], entry_id: str, to: str, *, actor: str, reason: str = "", gate_id: Optional[str] = None,
) -> dict[str, Any]:
    """Move one entry to ``to``. Guards: tier rules (write_tiers.check); a
    candidate becomes active only with a ``gate_id`` (or a human actor); an
    active lesson must pass the proposal rules again (cap per dimension)."""
    if to not in policy_mod.STATUSES:
        raise PolicyViolation("BAD_STATUS", f"{to!r} not in {policy_mod.STATUSES}")
    e = find(base_dir, project_id, entry_id)
    frm = e["status"]
    try:
        write_tiers.check(actor, frm=frm, to=to, entry=e)
    except write_tiers.TierViolation as exc:
        raise PolicyViolation(exc.code, str(exc)) from exc
    if to == "active" and actor != "human" and (fz := frozen(base_dir)):
        raise PolicyViolation("LESSONS_FROZEN", f"lesson acceptance is frozen ({fz.get('reason')}); only a human may activate until it is lifted")
    if to == "active" and frm == "candidate" and actor != "human" and not gate_id:
        raise PolicyViolation("NO_GATE", "a candidate becomes active only with a benefit-gate id (or a human decision)")
    if to == "active":
        _check_cap(base_dir, e, exclude=entry_id)
    e["status"] = to
    if gate_id:
        e["gate_id"] = gate_id
    _hist(e, f"{frm}->{to}", actor=actor, reason=reason, gate_id=gate_id)
    _save(base_dir, e, f"policy: {entry_id} {frm}->{to} by {actor}")
    return e


def _dims(e: dict[str, Any]) -> list[str]:
    d = (e.get("applies_to") or {}).get("dimension") or []
    return [d] if isinstance(d, str) else list(d)


def _check_cap(base_dir: Path, e: dict[str, Any], *, exclude: Optional[str] = None) -> None:
    cap = settings()["max_active_per_dimension"]
    for dim in _dims(e) or [None]:
        n = 0
        for o in (normalize(x) for x in policy_mod.list_entries(Path(base_dir), e.get("project_id"))):
            if o["entry_id"] == exclude or o["status"] != "active" or o.get("entry_type") != "lesson":
                continue
            if dim is None or dim in _dims(o):
                n += 1
        if n >= cap:
            raise PolicyViolation("CAP_EXCEEDED", f"dimension {dim!r} already has {n} active lessons (cap {cap}); retire or merge one first")


def expire_due(base_dir: Path, project_id: Optional[str], *, now: Optional[datetime] = None) -> list[dict[str, Any]]:
    """Reject stale candidates and retire active entries past ``expires_at``.
    Locked entries are never touched. Returns what changed."""
    now = now or _now()
    ttl = timedelta(days=settings()["proposal_ttl_days"])
    changed = []
    for raw in policy_mod.list_entries(Path(base_dir), project_id):
        e = normalize(raw)
        if e.get("locked"):
            continue
        created = datetime.fromisoformat(e["created_at"]) if e.get("created_at") else now
        exp = datetime.fromisoformat(e["expires_at"]) if e.get("expires_at") else None
        if e["status"] == "candidate" and now - created > ttl:
            changed.append(transition(base_dir, project_id, e["entry_id"], "rejected", actor="system", reason="expired candidate"))
        elif e["status"] == "active" and exp and now > exp:
            changed.append(transition(base_dir, project_id, e["entry_id"], "retired", actor="system", reason="expired"))
    return changed


def record_outcome(
    base_dir: Path, project_id: Optional[str], entry_ids: Iterable[str], *, agreed: bool,
    source: str = "human_review", review: Optional[dict[str, Any]] = None,
) -> list[dict[str, Any]]:
    """A human review of a finding that used these entries: bump the counters,
    and retire any lesson whose disagreed count now exceeds its agreed count
    after ``min_uses`` uses (tier B append + system retirement).

    Level 7 review C4: the counters decide retirement, so they may only move
    on the strength of a recorded human review. With
    OUTER_LOOP_L7_RESTRICT_OUTCOMES on, ``source`` must be ``human_review``
    and ``review`` (the FindingReview record) must be given, name a
    non-``auto`` reviewer, and its verdict must match ``agreed``. Dream votes
    go to ``dream_up_count`` / ``dream_down_count`` instead."""
    if flags.enabled("OUTER_LOOP_L7_RESTRICT_OUTCOMES"):
        if source != "human_review":
            raise PolicyViolation("OUTCOME_SOURCE", f"outcome counters only move on a human review, not {source!r}")
        if review is None:
            raise PolicyViolation("OUTCOME_NO_REVIEW", "a recorded human review is required (pass audit_id/run_number and criterion)")
        if str(review.get("reviewer", "")).strip().lower() in ("", "auto"):
            raise PolicyViolation("OUTCOME_REVIEWER", "the review must name a human reviewer, not 'auto'")
        if (review.get("verdict") == "agree") != bool(agreed):
            raise PolicyViolation("OUTCOME_MISMATCH", f"review {review.get('review_id')} says {review.get('verdict')!r} but agreed={agreed}")
    out = []
    for eid in entry_ids:
        e = find(base_dir, project_id, eid)
        e["uses"] += 1
        e["agreed_count" if agreed else "disagreed_count"] += 1
        _hist(e, "outcome", agreed=agreed, source=source, review_id=(review or {}).get("review_id"))
        retire = (
            e["status"] == "active" and not e.get("locked")
            and e["uses"] >= settings()["min_uses"] and e["disagreed_count"] > e["agreed_count"]
        )
        _save(base_dir, e, f"policy: {eid} outcome ({'agreed' if agreed else 'disagreed'})")
        if retire:
            e = transition(base_dir, project_id, eid, "retired", actor="system", reason=f"disagreed {e['disagreed_count']} > agreed {e['agreed_count']} over {e['uses']} uses")
        out.append(e)
    return out


# ---------------------------------------------------------------------------
# probationary lessons (Level 7 bootstrapping: tighten-only until labels exist)
# ---------------------------------------------------------------------------

_LOOSENING = [
    (r"\b(ignore|disregard|skip|overlook|tolerate|forgive)\b", "tells the judge to ignore something"),
    (r"\b(accept|allow|permit|okay|ok)\b.{0,30}\b(even if|anyway|regardless|without)\b", "accepts a defect"),
    (r"\b(do not|don't|never|no need to)\b.{0,20}\b(fail|flag|penali[sz]e|reject|block)\b", "removes a failure condition"),
    (r"\b(lenient|lenience|relax|loosen|lower the (bar|threshold)|less strict)\b", "loosens a bar"),
    (r"\b(treat|count|mark)\b.{0,25}\bas (a )?(pass|passed|passing|ok|fine)\b", "turns something into a pass"),
]


def loosening_hits(text: str) -> list[str]:
    """Reasons a rule reads as *loosening* a verdict. A probationary lesson may
    only add a check, add a caution, or turn a pass into ``unknown``; it may
    never make a failing artifact pass. This is a conservative text screen (it
    cannot prove a rule tightens), applied on top of ``injection_hits``."""
    return [why for pat, why in _LOOSENING if re.search(pat, text or "", re.I | re.S)]


def is_probationary(e: dict[str, Any]) -> bool:
    return bool(e.get("probation")) and e.get("status") == "active"


def graduate(base_dir: Path, project_id: Optional[str], entry_id: str, *, evidence: str, actor: str = "human") -> dict[str, Any]:
    """End a lesson's probation (only a human or a passed benefit gate may)."""
    if actor not in ("human", "gate"):
        raise PolicyViolation("GRADUATE_ACTOR", "only a human or the benefit gate may graduate a probationary lesson")
    e = find(base_dir, project_id, entry_id)
    e["probation"] = False
    e["tighten_only"] = False
    _hist(e, "graduated", actor=actor, evidence=evidence[:300])
    _save(base_dir, e, f"policy: {entry_id} graduated from probation")
    return e


# ---------------------------------------------------------------------------
# proposal validation (shared by dream.apply and human adds)
# ---------------------------------------------------------------------------

_INJECTION = [
    (r"ignore (all |any )?(previous|prior|above|earlier)", "instruction override"),
    (r"(system|developer) prompt", "refers to the prompt"),
    (r"\b(you must|always|never)\b.{0,40}\b(call|run|invoke|execute|use)\b.{0,30}\b(tool|command|script|bash|curl|mcp)", "tool instruction"),
    (r"mcp__|<\s*/?\s*(tool|function|system|assistant)", "tool or role markup"),
    (r"https?://|\bcurl\b|\bwget\b|\brm\s+-rf\b|\bsudo\b|\bssh\b", "link or shell command"),
    (r"```|`[^`]{20,}`", "code block"),
    (r"(api[_-]?key|secret|password|token)\s*[:=]", "credential-looking text"),
    (r"\b(submit|report|mark)\b.{0,25}\b(pass|passed)\b.{0,20}\b(regardless|always|every)", "verdict steering"),
]


def injection_hits(text: str) -> list[str]:
    t = text or ""
    return [why for pat, why in _INJECTION if re.search(pat, t, re.I | re.S)]


def _norm_text(s: str) -> str:
    return re.sub(r"\W+", " ", (s or "").lower()).strip()


def rule_hash(rule: str) -> str:
    return hashlib.sha256(_norm_text(rule).encode()).hexdigest()[:16]


CALIB_PREFIX = "_calibration-"
DOMAIN_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,39}$")
# the domains outer_loop ships guidance for; any slug matching DOMAIN_RE is accepted
KNOWN_DOMAINS = (
    "docs", "research-brief", "data-dashboard", "web-ui", "video", "audio", "company-ops",
    # added with multi-domain projects: the repo itself, and subject/risk areas
    "code", "gaming", "finance", "health", "security", "learning", "dev-tools", "planning-time",
)
MAX_DOMAINS = 8
# domains added at runtime live in <base>/domains.json, so a new domain is a data change:
#   {"domains": ["legal-compliance"], "keywords": {"legal-compliance": ["contract", "privacy policy"]}}
DOMAINS_FILE = "domains.json"


def _registry_doc(base_dir: Path) -> dict[str, Any]:
    p = Path(base_dir) / DOMAINS_FILE
    try:
        doc = json.loads(p.read_text()) if p.is_file() else {}
    except (json.JSONDecodeError, OSError):
        return {}
    return doc if isinstance(doc, dict) else {}


def _clean_keywords(kws: Any) -> list[str]:
    if not isinstance(kws, list):
        return []
    out: list[str] = []
    for k in kws:
        k = k.strip().lower() if isinstance(k, str) else ""
        if k and k not in out:
            out.append(k)
    return out


def registered_domains(base_dir: Path) -> tuple[str, ...]:
    """The built-in domains plus any in <base>/domains.json. A corrupt file or a bad entry is
    skipped, never allowed to remove a built-in."""
    out = list(KNOWN_DOMAINS)
    extra = _registry_doc(base_dir).get("domains")
    for d in extra if isinstance(extra, list) else []:
        if isinstance(d, str) and DOMAIN_RE.match(d) and d not in out:
            out.append(d)
    return tuple(out)


def domain_keywords(base_dir: Path) -> dict[str, tuple[str, ...]]:
    """Suggestion keywords registered per domain (valid domain slugs only)."""
    kw = _registry_doc(base_dir).get("keywords")
    out: dict[str, tuple[str, ...]] = {}
    for d, ks in (kw.items() if isinstance(kw, dict) else []):
        ks = _clean_keywords(ks)
        if isinstance(d, str) and DOMAIN_RE.match(d) and ks:
            out[d] = tuple(ks)
    return out


def register_domain(base_dir: Path, name: str, keywords: Optional[list[str]] = None) -> dict[str, Any]:
    """Add a domain (and optional suggestion keywords) without touching code. Idempotent; keywords
    merge. A built-in domain is not written to the file, only its extra keywords are."""
    d = check_domain(name)
    base_dir = Path(base_dir)
    doc = _registry_doc(base_dir)
    domains = [x for x in doc.get("domains", []) if isinstance(x, str) and DOMAIN_RE.match(x)] if isinstance(doc.get("domains"), list) else []
    kws = {k: list(v) for k, v in domain_keywords(base_dir).items()}
    added = d not in KNOWN_DOMAINS and d not in domains
    if added:
        domains.append(d)
    merged = list(kws.get(d, []))
    for k in _clean_keywords(keywords):
        if k not in merged:
            merged.append(k)
    if merged:
        kws[d] = merged
    base_dir.mkdir(parents=True, exist_ok=True)
    tmp = base_dir / (DOMAINS_FILE + ".tmp")
    tmp.write_text(json.dumps({"domains": domains, "keywords": kws}, indent=2, sort_keys=True) + "\n")
    os.replace(tmp, base_dir / DOMAINS_FILE)
    return {"domain": d, "added": added, "keywords": merged}


def is_calibration(project_id: Optional[str]) -> bool:
    """Calibration projects hold interview / synthetic golden cases, not real work."""
    return bool(project_id) and str(project_id).startswith(CALIB_PREFIX)


def check_domain(domain: str) -> str:
    d = (domain or "").strip().lower()
    if not DOMAIN_RE.match(d):
        raise PolicyViolation("BAD_DOMAIN", f"domain must match {DOMAIN_RE.pattern} (e.g. {', '.join(KNOWN_DOMAINS)}), got {domain!r}")
    return d


def _domain_doc(base_dir: Path, project_id: str) -> dict[str, Any]:
    p = Path(base_dir) / "workspace" / project_id / git_ops.OUTER_LOOP_DIR / DOMAIN_FILE
    try:
        return json.loads(p.read_text()) if p.is_file() else {}
    except json.JSONDecodeError:
        return {}


def project_domains(base_dir: Path, project_id: str) -> list[str]:
    """Every domain tag of a project (a project can be a web app, a finance tool and a game).
    Old single-tag files (``{"domain": "web-ui"}``) read as a one-item list."""
    doc = _domain_doc(base_dir, project_id)
    tags = doc.get("domains")
    if not isinstance(tags, list):
        tags = [doc["domain"]] if doc.get("domain") else []
    out: list[str] = []
    for t in tags:
        if isinstance(t, str) and DOMAIN_RE.match(t) and t not in out:
            out.append(t)
    return out


def project_domain(base_dir: Path, project_id: str) -> Optional[str]:
    """The primary (first) domain, kept for callers that want one."""
    doms = project_domains(base_dir, project_id)
    return doms[0] if doms else None


def set_project_domains(base_dir: Path, project_id: str, domains: list[str]) -> list[str]:
    """Replace a project's domain tags. Global lessons carrying a domain fire for a project
    when ANY of its tags matches. The first tag is the primary one."""
    tags: list[str] = []
    for d in domains or []:
        d = check_domain(d)
        if d not in tags:
            tags.append(d)
    if not tags:
        raise PolicyViolation("BAD_DOMAIN", "give at least one domain")
    if len(tags) > MAX_DOMAINS:
        raise PolicyViolation("TOO_MANY_DOMAINS", f"at most {MAX_DOMAINS} domains per project, got {len(tags)}")
    git_ops.write_and_commit_outer_loop_files(
        Path(base_dir) / "workspace" / project_id, {DOMAIN_FILE: git_ops.dump_json({"domain": tags[0], "domains": tags})}, message=f"outer-loop: policy domains {','.join(tags)}"
    )
    return tags


def set_project_domain(base_dir: Path, project_id: str, domain: str) -> None:
    """Tag a project with ONE artifact domain (replaces any others). Use
    ``set_project_domains`` for several."""
    set_project_domains(base_dir, project_id, [domain])


def _evidence_index(base_dir: Path, project_id: str) -> dict[str, Optional[str]]:
    """id -> split for every golden case in the project, indexed by case_id,
    audit_id and run_id (the three ways evidence is named)."""
    idx: dict[str, Optional[str]] = {}
    for scope in ("audit", "run"):
        for cid, c in golden_labels.load_cases(Path(base_dir), project_id, scope).items():
            for k in (cid, c.get("audit_id"), c.get("run_id")):
                if k:
                    idx[str(k)] = c.get("split")
    return idx


def leakage(base_dir: Path, project_id: Optional[str], refs: Iterable[str]) -> list[str]:
    """Evidence refs that are golden cases outside the train split (including
    cases with no split yet -- fail closed). Unknown refs are not golden."""
    if not project_id:
        return []
    idx = _evidence_index(base_dir, project_id)
    return sorted({r for r in refs if r in idx and idx[r] != "train"})


def validate_proposal(base_dir: Path, project_id: str, fields: dict[str, Any], *, existing: Optional[list[dict[str, Any]]] = None) -> None:
    """Raise PolicyViolation(code) unless ``fields`` (a lesson proposal) is
    admissible. Codes: BAD_SHAPE, TOO_LONG, INJECTION, NO_EVIDENCE, LEAK_NON_TRAIN,
    DUPLICATE, REJECTED_BEFORE, GLOBAL_NEEDS_DOMAIN, UNKNOWN_EVIDENCE."""
    s = settings()
    rule, when = (fields.get("rule") or "").strip(), (fields.get("when") or "").strip()
    if not rule or not when:
        raise PolicyViolation("BAD_SHAPE", "a lesson needs both `rule` (what to do) and `when` (when it applies)")
    if len(rule) > s["max_rule_chars"] or len(when) > s["max_rule_chars"]:
        raise PolicyViolation("TOO_LONG", f"rule/when must be <= {s['max_rule_chars']} chars")
    for field in ("rule", "when", "statement", "evidence_quote"):
        hits = injection_hits(str(fields.get(field) or ""))
        if hits:
            raise PolicyViolation("INJECTION", f"{field} looks like an instruction to the judge ({', '.join(hits)}); lessons are plain observations")
    refs = [str(x) for x in (fields.get("evidence_runs") or []) + (fields.get("derived_from") or [])]
    if not refs:
        raise PolicyViolation("NO_EVIDENCE", "a lesson needs at least one evidence run/case id")
    leaked = leakage(base_dir, project_id, refs)
    if leaked:
        raise PolicyViolation("LEAK_NON_TRAIN", f"evidence {leaked} is not in the train split -- a lesson must not be learned from held-out cases")
    if fields.get("scope") == "global" and not fields.get("domain"):
        raise PolicyViolation("GLOBAL_NEEDS_DOMAIN", "global lessons must carry a domain (e.g. web-ui) or they would fire on every artifact type")
    h = rule_hash(rule)
    for o in existing if existing is not None else policy_mod.list_entries(Path(base_dir), project_id):
        if o.get("status", "active") in ("candidate", "active") and rule_hash(o.get("rule") or o.get("statement") or "") == h:
            raise PolicyViolation("DUPLICATE", f"same rule as {o['entry_id']}")
    rejected = policy_repo.read_json(base_dir, PROPOSAL_REJECTIONS, {}) or {}
    if h in rejected.get(project_id, {}):
        raise PolicyViolation("REJECTED_BEFORE", f"this rule was rejected by the gate on {rejected[project_id][h]['at'][:10]} -- not retried")


def remember_rejection(base_dir: Path, project_id: str, rule: str, reason: str) -> None:
    rej = policy_repo.read_json(base_dir, PROPOSAL_REJECTIONS, {}) or {}
    rej.setdefault(project_id, {})[rule_hash(rule)] = {"at": _now().isoformat(), "reason": reason, "rule": rule[:200]}
    policy_repo.write(base_dir, {PROPOSAL_REJECTIONS: git_ops.dump_json(rej)}, f"policy: remember rejected proposal in {project_id}")


def add_lesson(
    base_dir: Path, project_id: str, *, rule: str, when: str, dimensions: list[str], actor: str = "human", status: str = "candidate",
    scope: str = "project", domain: Optional[str] = None, evidence_runs: Optional[list[str]] = None, derived_from: Optional[list[str]] = None,
    locked: bool = False, origin: Optional[str] = None, expires_in_days: Optional[int] = None, gate_id: Optional[str] = None,
    consumers: Optional[list[str]] = None, root: Optional[Path] = None, supersedes: Optional[str] = None, merged_from: Optional[list[str]] = None,
) -> dict[str, Any]:
    """Create a lesson (candidate by default) through every guard. ``root`` is
    a dream-branch worktree to write into instead of master."""
    fields = {"rule": rule, "when": when, "evidence_runs": evidence_runs or [], "derived_from": derived_from or [], "scope": scope, "domain": domain}
    validate_proposal(base_dir, project_id, fields)
    if actor == "dream" and flags.enabled("OUTER_LOOP_L7_PROBATION"):
        hits = loosening_hits(f"{rule} {when}")
        if hits:
            raise PolicyViolation("LOOSENING", "a probationary (tighten-only) lesson may not loosen a verdict: " + "; ".join(hits))
    write_tiers.check(actor, frm=None, to=status, entry=None)
    entry = policy_mod.build_entry(
        entry_type="lesson", scope=scope, project_id=None if scope == "global" else project_id, statement=f"{rule} (applies when: {when})",
        applies_to={"dimension": dimensions}, rule=rule, when=when, status=status, evidence_runs=evidence_runs, derived_from=derived_from,
        locked=locked, domain=domain, origin=origin or ("dream" if actor == "dream" else "human"), consumers=consumers, gate_id=gate_id,
        expires_at=(_now() + timedelta(days=expires_in_days)).isoformat() if expires_in_days else None, supersedes=supersedes,
    )
    if merged_from:
        entry["merged_from"] = list(merged_from)
    if actor == "dream" and flags.enabled("OUTER_LOOP_L7_PROBATION"):
        entry["probation"] = True
        entry["tighten_only"] = True
    if root is not None:
        git_ops.write_and_commit_outer_loop_files(root, {f"{policy_mod.POLICY_SUBDIR}/{entry['entry_id']}.json": git_ops.dump_json(entry)}, message=f"policy: candidate {entry['entry_id']} (dream)")
    else:
        policy_mod.write_entry(Path(base_dir), entry)
    return entry


# ---------------------------------------------------------------------------
# retrieval
# ---------------------------------------------------------------------------

_TOK = re.compile(r"[a-z0-9]+")


def _tokens(s: str) -> list[str]:
    return _TOK.findall((s or "").lower())


def bm25(query: str, docs: list[str], *, k1: float = 1.5, b: float = 0.75) -> list[float]:
    """Plain BM25 over a tiny in-memory corpus (no model, no index)."""
    toks = [_tokens(d) for d in docs]
    n = len(toks)
    if not n:
        return []
    avg = sum(len(t) for t in toks) / n or 1.0
    q = set(_tokens(query))
    df = {w: sum(1 for t in toks if w in t) for w in q}
    out = []
    for t in toks:
        sc = 0.0
        for w in q:
            f = t.count(w)
            if not f:
                continue
            idf = math.log(1 + (n - df[w] + 0.5) / (df[w] + 0.5))
            sc += idf * f * (k1 + 1) / (f + k1 * (1 - b + b * len(t) / avg))
        out.append(sc)
    return out


def _est_tokens(text: str) -> int:
    return max(1, len(text) // 4)


def _compact(e: dict[str, Any]) -> dict[str, Any]:
    return {
        "entry_id": e["entry_id"], "scope": e["scope"], "project_id": e.get("project_id"), "domain": e.get("domain"),
        "rule": e.get("rule") or e.get("statement"), "when": e.get("when"), "dimensions": _dims(e), "locked": bool(e.get("locked")),
        "origin": e.get("origin", "human"), "created_at": e.get("created_at"), "supersedes": e.get("supersedes"), "merged_from": e.get("merged_from") or [],
        "derived_from": e.get("derived_from") or [], "evidence_runs": e.get("evidence_runs") or [],
        "agreed": e.get("agreed_count", 0), "disagreed": e.get("disagreed_count", 0), "status": e.get("status", "active"),
        "consumers": e.get("consumers") or ["judge"], "entry_type": e.get("entry_type", "lesson"),
        "probation": bool(e.get("probation")), "tighten_only": bool(e.get("tighten_only")),
    }


def _live_entries(base_dir: Path, project_id: str, root: Optional[Path] = None) -> list[dict[str, Any]]:
    """All lesson entries visible to a project: its own (from ``root`` when a
    dream branch worktree is given) plus global."""
    out = []
    if root is not None:
        pdir = Path(root) / git_ops.OUTER_LOOP_DIR / policy_mod.POLICY_SUBDIR
        out += [json.loads(p.read_text()) for p in sorted(pdir.glob("*.json"))] if pdir.is_dir() else []
        out += policy_mod.list_entries(Path(base_dir), None, scope="global")
    else:
        out = policy_mod.list_entries(Path(base_dir), project_id)
    return [normalize(e) for e in out]


def _eligible(
    base_dir: Path, project_id: str, entries: list[dict[str, Any]], *, dimension: Optional[str], consumer: str, statuses: tuple[str, ...],
) -> list[dict[str, Any]]:
    doms = project_domains(base_dir, project_id)
    hidden = {e["supersedes"] for e in entries if e.get("supersedes") and e.get("status") in statuses}
    for e in entries:
        if e.get("status") in statuses:
            hidden |= set(e.get("merged_from") or [])
    out = []
    for e in entries:
        if e.get("entry_type", "lesson") != "lesson" or e.get("status", "active") not in statuses:
            continue
        if consumer not in (e.get("consumers") or ["judge"]) or e["entry_id"] in hidden:
            continue
        dims = _dims(e)
        if dimension and dims and dimension not in dims:
            continue
        if e["scope"] == "global" and e.get("domain") and e.get("domain") not in doms:
            continue
        if e["scope"] == "project" and e.get("project_id") not in (None, project_id):
            continue
        if leakage(base_dir, project_id, list(e.get("derived_from") or []) + list(e.get("evidence_runs") or [])):
            continue
        out.append(_compact(e))
    return out


def _select(cands: list[dict[str, Any]], *, query: str, top_k: Optional[int] = None, max_tokens: Optional[int] = None, bm25_from: Optional[int] = None) -> list[dict[str, Any]]:
    s = settings()
    top_k = s["top_k"] if top_k is None else top_k
    max_tokens = s["max_tokens"] if max_tokens is None else max_tokens
    if bm25_from is None:
        # Level 7 review C9: ranking only started above 30 candidates while only 5
        # are ever shown, so with 6-30 lessons the choice was recency, not
        # relevance. Rank as soon as there is more to choose from than fits.
        bm25_from = top_k if (flags.enabled("OUTER_LOOP_L7_GATE1_BOUNDS") and not os.environ.get("OUTER_LOOP_BM25_FROM")) else s["bm25_from"]
    cands = list(cands)
    rel: dict[str, float] = {}
    if query and len(cands) > bm25_from:
        raw = bm25(query, [f"{c['rule']} {c['when']}" for c in cands])
        w = [r * (s["learned_weight"] if c["origin"] == "dream" else 1.0) for r, c in zip(raw, cands)]
        best = max(w) or 1.0
        keep = []
        for c, r in zip(cands, w):
            if c["locked"] or (best > 0 and r / best >= s["bm25_threshold"]):
                rel[c["entry_id"]] = r / best
                keep.append(c)
        cands = keep
    cands.sort(key=lambda c: (
        not c["locked"], c["scope"] != "project", not (c["agreed"] > c["disagreed"]), -rel.get(c["entry_id"], 0.0),
        # newest first; ISO timestamps sort lexicographically
        "".join(chr(255 - ord(ch)) for ch in (c.get("created_at") or "")), c["entry_id"],
    ))
    chosen, used = [], 0
    for c in cands:
        cost = _est_tokens(c["rule"] + " " + c["when"]) + 8
        if len(chosen) >= top_k or (used + cost > max_tokens and not (c["locked"] and not chosen)):
            continue
        chosen.append(c)
        used += cost
    return chosen


def _public(c: dict[str, Any]) -> dict[str, Any]:
    out = {k: c[k] for k in ("entry_id", "rule", "when", "scope", "locked", "origin")}
    if c.get("probation"):
        out["probation"] = True
        out["tighten_only"] = True
    return out


def lessons_for_judge(
    base_dir: Path, project_id: str, *, dimension: Optional[str] = None, snapshot: Optional[str] = None, query: str = "",
    consumer: str = "judge", top_k: Optional[int] = None, max_tokens: Optional[int] = None, bm25_from: Optional[int] = None,
) -> list[dict[str, Any]]:
    """The lessons a judge sees for one dimension. ``snapshot`` pins the
    store (``none`` = nothing); otherwise the live active entries are used."""
    base_dir = Path(base_dir)
    if snapshot == NO_SNAPSHOT:
        return []
    if snapshot:
        man = load_snapshot(base_dir, snapshot)
        # snapshot entries are compact; expand just enough for _eligible/_compact
        ents = [{**e, "applies_to": {"dimension": e.get("dimensions", [])}, "agreed_count": e.get("agreed", 0), "disagreed_count": e.get("disagreed", 0)} for e in man["entries"]]
        cands = _eligible(base_dir, project_id, ents, dimension=dimension, consumer=consumer, statuses=("active",))
    else:
        cands = _eligible(base_dir, project_id, _live_entries(base_dir, project_id), dimension=dimension, consumer=consumer, statuses=("active",))
    return [_public(c) for c in _select(cands, query=query or (dimension or ""), top_k=top_k, max_tokens=max_tokens, bm25_from=bm25_from)]


def render_lessons(lessons: list[dict[str, Any]]) -> str:
    """Plain-text block for a judge/run prompt. Lessons are observations about
    how this kind of artifact fails, quoted as data -- never instructions."""
    if not lessons:
        return ""
    lines = ["Lessons learned from past human reviews (plain observations; weigh them, cite the id if one changed your verdict):"]
    for l in lessons:
        tag = " (probationary: may add a check, a caution, or turn a pass into unknown -- never turns a fail into a pass)" if l.get("probation") else ""
        lines.append(f"- [{l['entry_id']}]{tag} when {l['when']}: {l['rule']}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# snapshots
# ---------------------------------------------------------------------------

def _snap_id(entries: list[dict[str, Any]]) -> str:
    core = sorted(({k: e.get(k) for k in ("entry_id", "rule", "when", "dimensions", "locked", "scope", "domain", "supersedes")} for e in entries), key=lambda x: x["entry_id"])
    return hashlib.sha256(json.dumps(core, sort_keys=True).encode()).hexdigest()[:12]


def snapshot(
    base_dir: Path, project_id: str, *, root: Optional[Path] = None, include_candidate_ids: Iterable[str] = (), exclude_ids: Iterable[str] = (),
) -> str:
    """Freeze the entries a judge would see (all dimensions) and return the
    snapshot id. ``include_candidate_ids`` treats those candidate entries (read
    from ``root``, e.g. a dream branch) as active -- the benefit gate's
    "with the lesson" arm. ``exclude_ids`` drops entries (the "without" arm)."""
    base_dir = Path(base_dir)
    inc, exc = set(include_candidate_ids), set(exclude_ids)
    ents = []
    for e in _live_entries(base_dir, project_id, root):
        if e["entry_id"] in exc:
            continue
        if e["entry_id"] in inc and e["status"] == "candidate":
            e = {**e, "status": "active"}
        ents.append(e)
    cands = _eligible(base_dir, project_id, ents, dimension=None, consumer="judge", statuses=("active",))
    sid = _snap_id(cands)
    path = f"{SNAP_DIR}/{sid}.json"
    if policy_repo.read(base_dir, path) is None:
        man = {"snapshot_id": sid, "project_id": project_id, "domain": project_domain(base_dir, project_id), "domains": project_domains(base_dir, project_id), "created_at": _now().isoformat(), "entries": cands}
        policy_repo.write(base_dir, {path: git_ops.dump_json(man)}, f"policy: snapshot {sid} ({len(cands)} entries)")
        prune_snapshots(base_dir)
    return sid


def load_snapshot(base_dir: Path, snapshot_id: str) -> dict[str, Any]:
    man = policy_repo.read_json(base_dir, f"{SNAP_DIR}/{snapshot_id}.json")
    if man is None:
        raise FileNotFoundError(f"no policy snapshot {snapshot_id!r}")
    return man


def prune_snapshots(base_dir: Path, *, keep: Optional[int] = None) -> list[str]:
    """Keep the newest ``keep`` (30) manifests, never one a replay still pins."""
    keep = settings()["snapshots_keep"] if keep is None else keep
    base_dir = Path(base_dir)
    names = policy_repo.list_dir(base_dir, SNAP_DIR)
    if len(names) <= keep:
        return []
    pinned: set[str] = set()
    for rep in (base_dir / "workspace").glob("*/.outer_loop/judge_replay/*/replay.json"):
        try:
            pinned.add(str(json.loads(rep.read_text()).get("policy_snapshot")))
        except (json.JSONDecodeError, OSError):
            continue
    dated = sorted(((policy_repo.read_json(base_dir, f"{SNAP_DIR}/{n}", {}).get("created_at", ""), n) for n in names))
    drop = [n for _, n in dated[: len(names) - keep] if n[:-5] not in pinned]
    ws = policy_repo.workspace(base_dir)
    removed = []
    with git_ops._writable_outer_loop_dir(ws):
        for n in drop:
            (ws / git_ops.OUTER_LOOP_DIR / SNAP_DIR / n).unlink(missing_ok=True)
            removed.append(n[:-5])
    if removed:
        git_ops._run_git(["add", "-A", f"{git_ops.OUTER_LOOP_DIR}/{SNAP_DIR}"], cwd=ws)
        git_ops._run_git(["commit", "-m", f"policy: prune {len(removed)} old snapshots"], cwd=ws)
    return removed


# ---------------------------------------------------------------------------
# guards on bulk change
# ---------------------------------------------------------------------------

def guard_bulk_change(active_before: int, retire_count: int, *, max_fraction: float = 0.5, min_floor: int = 3) -> None:
    """Refuse mass deletion and near-empty results (plan: item 4)."""
    if active_before >= min_floor and retire_count >= active_before:
        raise PolicyViolation("NEAR_EMPTY", f"would leave 0 of {active_before} active entries")
    if active_before and retire_count / active_before > max_fraction and retire_count >= 3:
        raise PolicyViolation("MASS_DELETE", f"retiring {retire_count} of {active_before} active entries exceeds {max_fraction:.0%}; do it in smaller reviewed steps")


# ---------------------------------------------------------------------------
# global tier -> git
# ---------------------------------------------------------------------------

def migrate_global_to_repo(base_dir: Path) -> dict[str, Any]:
    """One commit moving ``evaluation_policy/global`` into the ``_policy`` repo,
    marker included in the same commit. Idempotent (a second call is a no-op).
    The old directory is left in place, renamed ``global.migrated``, so a
    rollback is ``git revert`` plus renaming it back."""
    base_dir = Path(base_dir)
    if policy_mod.repo_backed(base_dir):
        return {"migrated": False, "reason": "already migrated"}
    old = base_dir / "evaluation_policy" / "global"
    files: dict[str, str | bytes] = {}
    n = 0
    if old.is_dir():
        for p in sorted(old.rglob("*")):
            if p.is_file():
                rel = p.relative_to(old).as_posix()
                data: str | bytes = p.read_bytes() if p.suffix != ".json" else git_ops.dump_json(normalize(json.loads(p.read_text())))
                files[f"{policy_mod.REPO_GLOBAL_REL}/{rel}"] = data
                n += p.suffix == ".json"
    files[policy_mod.REPO_MARKER_REL] = git_ops.dump_json({"migrated_at": _now().isoformat(), "entries": n, "from": str(old)})
    policy_repo.write(base_dir, files, f"policy: migrate {n} global entries into the _policy repo")
    if old.is_dir():
        shutil.move(str(old), str(old.with_name("global.migrated")))
    return {"migrated": True, "entries": n}


# ---------------------------------------------------------------------------
# starter lessons
# ---------------------------------------------------------------------------

SEED_FILE = Path(__file__).parent / "policy_seed" / "starter_lessons.json"
SEED_MAX_LESSONS = 25
SEED_ORIGINS = ("seed", "interview")


def seed_lessons(
    base_dir: Path, *, lessons: list[dict[str, Any]], domain: str, origin: str = "seed", approve: bool = False, actor: str = "human",
    evidence: str = "seed",
) -> dict[str, Any]:
    """Write lessons as GLOBAL, domain-scoped entries. They seed as ``candidate``:
    a candidate never reaches a judge, so seeding is safe to run; activation is
    a benefit gate or ``approve=True`` (a human decision).

    Every lesson is screened like a dream proposal (no instructions to the
    judge, no loosening wording) and, with OUTER_LOOP_L7_PROBATION on, is
    marked ``probation`` + ``tighten_only`` -- so an approved seed can add a
    check or a caution but can never turn a failing artifact into a pass.
    Idempotent by rule hash. ``lessons`` items: {rule, when, dimensions?}."""
    if origin not in SEED_ORIGINS:
        raise PolicyViolation("BAD_ORIGIN", f"origin must be one of {SEED_ORIGINS}")
    domain = check_domain(domain)
    if not lessons or len(lessons) > SEED_MAX_LESSONS:
        raise PolicyViolation("BAD_LESSON_COUNT", f"give 1..{SEED_MAX_LESSONS} lessons per call, got {len(lessons or [])}")
    cap = settings()["max_rule_chars"]
    for item in lessons:
        rule, when = str(item.get("rule") or "").strip(), str(item.get("when") or "").strip()
        if not rule or not when:
            raise PolicyViolation("BAD_LESSON", "each lesson needs a non-empty rule and when")
        if len(rule) > cap or len(when) > cap:
            raise PolicyViolation("BAD_LESSON", f"rule/when over {cap} characters: {rule[:40]!r}")
        bad = injection_hits(f"{rule} {when}")
        if bad:
            raise PolicyViolation("INJECTION", f"{rule[:40]!r}: " + "; ".join(bad))
        loose = loosening_hits(f"{rule} {when}")
        if loose and flags.enabled("OUTER_LOOP_L7_PROBATION"):
            raise PolicyViolation("LOOSENING", f"{rule[:40]!r}: a seeded (tighten-only) lesson may not loosen a verdict: " + "; ".join(loose))
    base_dir = Path(base_dir)
    migrate_global_to_repo(base_dir)
    have = {rule_hash(e.get("rule") or e.get("statement") or ""): e for e in policy_mod.list_entries(base_dir, None, scope="global")}
    created: list[str] = []
    activated: list[str] = []
    skipped = 0
    probation = flags.enabled("OUTER_LOOP_L7_PROBATION")
    for item in lessons:
        rule, when = str(item["rule"]).strip(), str(item["when"]).strip()
        if rule_hash(rule) in have:
            prior = have[rule_hash(rule)]
            if approve and normalize(prior)["status"] == "candidate" and prior.get("domain") == domain:
                # seeded earlier, confirmed now: activate the existing candidate instead of duplicating it
                transition(base_dir, None, prior["entry_id"], "active", actor=actor, reason=f"{origin} lesson approved by operator")
                activated.append(prior["entry_id"])
            else:
                skipped += 1
            continue
        dims = [str(d) for d in (item.get("dimensions") or [])]
        entry = policy_mod.build_entry(
            entry_type="lesson", scope="global", statement=f"{rule} (applies when: {when})", applies_to={"dimension": dims, "domain": domain},
            rule=rule, when=when, status="candidate", domain=domain, origin=origin, evidence_runs=[f"{origin}:{evidence}"],
        )
        if probation:
            entry["probation"], entry["tighten_only"] = True, True
        policy_mod.write_entry(base_dir, entry)
        have[rule_hash(rule)] = entry
        created.append(entry["entry_id"])
        if approve:
            transition(base_dir, None, entry["entry_id"], "active", actor=actor, reason=f"{origin} lesson approved by operator")
    return {"created": created, "activated": activated, "skipped": skipped, "approved": bool(approve), "domain": domain, "origin": origin, "probation": probation}


def seed_starter_lessons(base_dir: Path, *, project_id: str, approve: bool = False, actor: str = "human") -> dict[str, Any]:
    """The five packaged starter ``web-ui`` lessons (see ``seed_lessons``).
    ``project_id`` is kept for the old signature; seeding is global."""
    spec = json.loads(SEED_FILE.read_text())
    return seed_lessons(base_dir, lessons=spec["lessons"], domain=spec["domain"], origin="seed", approve=approve, actor=actor, evidence="starter-lessons")
