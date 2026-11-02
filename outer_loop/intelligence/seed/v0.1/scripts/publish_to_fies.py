#!/usr/bin/env python3
"""Publish the v0.1 seed cases into the local FIES immutable dataset store.

Run from the repository root:
  python outer_loop/intelligence/seed/v0.1/scripts/publish_to_fies.py --base-dir /path/to/factory-data
"""
from __future__ import annotations
import argparse, json, sys, importlib.util
from pathlib import Path

HERE = Path(__file__).resolve().parent
SEED_ROOT = HERE.parent
REPO_ROOT = next((p for p in HERE.parents if (p / 'outer_loop' / 'intelligence' / 'store.py').exists()), None)
if REPO_ROOT is None:
    raise SystemExit('Could not locate repository root containing outer_loop/intelligence/store.py')
store_path = REPO_ROOT / 'outer_loop' / 'intelligence' / 'store.py'
spec = importlib.util.spec_from_file_location('fies_seed_store', store_path)
if spec is None or spec.loader is None:
    raise SystemExit(f'Could not load FIES store module at {store_path}')
store_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(store_module)
FIESStore = store_module.FIESStore


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base-dir', required=True, help='FIES base directory; dataset is published under intelligence/datasets')
    parser.add_argument('--dataset-id', default='factory-seed-eval-cases')
    parser.add_argument('--version', default='0.1')
    args = parser.parse_args()
    data_path = SEED_ROOT / 'datasets' / 'seed_eval_cases.v0.1.jsonl'
    rows = [json.loads(line) for line in data_path.read_text(encoding='utf-8').splitlines() if line.strip()]
    manifest = {
        'seed_package': 'factory-seed-dataset-v0.1',
        'seed_status': 'candidate_needs_human_review',
        'gold_status': 'not_gold',
        'source_file': str(data_path.relative_to(SEED_ROOT)),
        'curation_policy': 'Human review required before any case is promoted to gold evaluation data.',
    }
    result = FIESStore(args.base_dir).publish_dataset(
        args.dataset_id, args.version,
        'Original authored factory evaluation seed cases; candidate labels, not expert-approved gold.',
        rows, manifest=manifest,
    )
    print(json.dumps(result, indent=2))
    return 0

if __name__ == '__main__':
    raise SystemExit(main())
