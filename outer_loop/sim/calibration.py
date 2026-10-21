"""
Turn simulated worlds into golden cases in ``_calibration-company-ops``.

For each world (seed) there is one clean variant and one variant per fault family.
All variants of a world share a ``group``, so the splitter never puts two variants of
the same artifact set on both sides of a train/test boundary. A whole fault family can
be held out of train+select (``heldout``): its variants get their own group and are
forced into ``test``, to check that a lesson generalises to a fault it never saw. (They
still share world content with that world's other variants; that is the price of
holding a family out instead of a world.)

The labels have provenance ``synthetic`` and rater ``synthetic-oracle``. They feed the
learning loop (dream, benefit gate) and nothing else: the authority ladder and Gate 1
count only blind human labels.
"""
from __future__ import annotations

from pathlib import Path
from typing import Iterable, Optional

from .. import git_ops, golden_labels, policy_lifecycle as lc
from . import agency

DOMAIN = "company-ops"
PROJECT_ID = f"{lc.CALIB_PREFIX}{DOMAIN}"
RATER = "synthetic-oracle"


def ensure_project(base_dir: Path, project_id: str = PROJECT_ID, domain: str = DOMAIN) -> bool:
    """Create the calibration project and tag its domain. Returns True when newly created."""
    base_dir = Path(base_dir)
    created = False
    if not (base_dir / "workspace" / project_id).exists():
        git_ops.init_project(base_dir, project_id, assign_port=False)
        created = True
    if lc.project_domain(base_dir, project_id) != domain:
        lc.set_project_domain(base_dir, project_id, domain)
    return created


def seed_calibration(
    base_dir: Path, *, worlds: int = 4, first_seed: int = 1, heldout: Iterable[str] = (), project_id: str = PROJECT_ID,
) -> dict:
    """Create ``worlds`` x 7 golden cases (idempotent: existing case ids are skipped)."""
    base_dir = Path(base_dir)
    held = set(heldout)
    bad = held - set(agency.FAMILIES)
    if bad:
        raise ValueError(f"unknown fault families {sorted(bad)}; choose from {agency.FAMILIES}")
    if worlds < 1:
        raise ValueError("worlds must be >= 1")
    created_project = ensure_project(base_dir, project_id)
    existing = set(golden_labels.load_cases(base_dir, project_id, "audit"))
    made: list[str] = []
    skipped = 0
    for seed in range(first_seed, first_seed + worlds):
        world = agency.make_world(seed)
        for variant in agency.VARIANTS:
            cid = f"w{seed}-{variant}"
            if cid in existing:
                skipped += 1
                continue
            want = agency.truth(variant)
            criteria = [{
                "id": c["id"], "statement": c["statement"], "dimension": c["dimension"], "pass": want[c["id"]],
                "reason": ("planted fault: " + variant.replace("_", " ")) if not want[c["id"]] else "no fault planted for this criterion",
            } for c in agency.CRITERIA]
            golden_labels.create_case(
                base_dir, project_id, cid, criteria=criteria, provenance="synthetic", rater=RATER, artifact_files=agency.render(world, variant),
                group=(f"heldout-{variant}-{seed}" if variant in held else f"world-{seed}"), split="test" if variant in held else None, domain=DOMAIN, assign=False,
            )
            made.append(cid)
    assigned = golden_labels.assign_splits(base_dir, project_id, scope="audit", ratios=golden_labels.seed_ratios())
    return {"project_id": project_id, "project_created": created_project, "cases_created": len(made), "cases_skipped": skipped, "splits": assigned["counts"], "heldout": sorted(held)}
