#!/usr/bin/env python3
"""Verify the progressive 180-scenario pack and (optionally) register it as an immutable FIES dataset.

  register_pack.py                              # verify only: manifest hashes, counts, schema, partition table
  register_pack.py --publish --base-dir <home>  # also publish factory-principal-scenarios-180@1 + one event

PARTITIONS (proposal made at integration time, frozen by publishing this dataset): the pack's evaluation-policy gives
fractions (0.6/0.2/0.15/0.05) and says "use stable scenario ID hash and seed". The exact hash is not specified by the pack;
this script defines it: bucket = int(sha256(f"{id}:{seed}"))/2**256, cut at cumulative fractions. All 180 files are
visible to anyone with the repo, so 'holdout' here is a label, NOT a secret evaluation set.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PACK = HERE / "progressive-180-v1"
REPO = next(p for p in HERE.parents if (p / "outer_loop" / "intelligence" / "store.py").exists())
ORDER = ("development", "validation", "holdout", "adversarial")
REQUIRED = ("id", "stage", "domains", "difficulty", "title", "seed", "initial_request", "events", "required_outputs",
            "objective_checks", "independent_review", "kind", "synthetic", "evaluation_truth")


def sha(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def partition(sid: str, seed: int, fractions: dict) -> str:
    x = int(sha(f"{sid}:{seed}".encode()), 16) / 2 ** 256
    acc = 0.0
    for name in ORDER:
        acc += fractions[name]
        if x < acc:
            return name
    return ORDER[-1]  # float rounding at the top edge


def build(pack: Path = PACK):
    errors: list[str] = []
    manifest = json.loads((pack / "MANIFEST.json").read_text(encoding="utf-8"))
    fractions = json.loads((pack / "config" / "evaluation-policy.json").read_text(encoding="utf-8"))["partitions"]
    if abs(sum(fractions.values()) - 1) > 1e-9:
        errors.append("partition fractions do not sum to 1")
    files = manifest["scenario_files"]
    if len(files) != 180 or len({f["id"] for f in files}) != 180:
        errors.append(f"expected 180 unique scenarios, found {len(files)}")
    on_disk = {p.relative_to(pack).as_posix() for p in (pack / "scenarios").rglob("*.json")}
    if on_disk != {f["path"] for f in files}:
        errors.append("scenario files on disk differ from MANIFEST")
    records = []
    for f in files:
        raw = (pack / f["path"]).read_bytes()
        if sha(raw) != f["sha256"]:
            errors.append(f"{f['id']}: sha256 differs from MANIFEST")
            continue
        c = json.loads(raw)
        miss = [k for k in REQUIRED if k not in c]
        if miss:
            errors.append(f"{c.get('id')}: missing {miss}")
            continue
        if c["id"] != f["id"] or c["stage"] != f["stage"] or c["domains"] != f["domains"]:
            errors.append(f"{f['id']}: manifest metadata differs from file")
        if c["synthetic"] is not True or c["evaluation_truth"] != "not_gold":
            errors.append(f"{f['id']}: must be synthetic and not_gold")
        records.append({"case_id": c["id"],
                        "source": {"type": "authored_pack", "pack": manifest["pack_id"], "version": "v1"},
                        "inputs": {"title": c["title"], "stage": c["stage"], "domains": c["domains"], "kind": c["kind"],
                                   "difficulty": c["difficulty"], "seed": c["seed"], "file": f["path"], "sha256": f["sha256"],
                                   "partition": partition(c["id"], c["seed"], fractions),
                                   "objective_checks": c["objective_checks"], "status": c.get("status"),
                                   "public_rubric_not_secret": True}})
    return errors, records, manifest, fractions


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pack", default=str(PACK))
    ap.add_argument("--publish", action="store_true")
    ap.add_argument("--base-dir")
    args = ap.parse_args()
    errors, records, manifest, fractions = build(Path(args.pack))
    for e in errors:
        print("ERROR", e)
    counts: dict = {}
    for r in records:
        k = (r["inputs"]["stage"], r["inputs"]["partition"])
        counts[k] = counts.get(k, 0) + 1
    print(f"{len(records)} scenarios, {len(errors)} errors; stage/partition counts: "
          + ", ".join(f"S{s}:{p[:3]}={n}" for (s, p), n in sorted(counts.items())))
    if errors:
        return 1
    if args.publish:
        spec = importlib.util.spec_from_file_location("fies_store_p180", REPO / "outer_loop" / "intelligence" / "store.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        st = mod.FIESStore(args.base_dir)
        note = {"validation": "static only: hashes and schema; no scenario has been executed",
                "partition_rule": "int(sha256(id:seed))/2**256 cut at cumulative evaluation-policy fractions (integration-time proposal)",
                "fractions": fractions, "public_files_not_secure_holdout": True,
                "manifest_sha256": sha((Path(args.pack) / "MANIFEST.json").read_bytes())}
        d = st.publish_dataset("factory-principal-scenarios-180", "1",
                               "Progressive 180-scenario synthetic campaign for the Principal (authored, unvalidated, not gold).",
                               records, manifest=note)
        st.record_event("principal_scenarios.registered", {"dataset": "factory-principal-scenarios-180@1", "sha256": d["content_sha256"],
                        "scenarios": len(records), "executed": 0, "recorded_by": "claude-ai-proxy"},
                        project_id="factory-self-improvement", run_id="principal-180-2026-11-02")
        print("published factory-principal-scenarios-180@1 sha256=" + d["content_sha256"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
