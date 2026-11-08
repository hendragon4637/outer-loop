"""One-shot external projection worker; intended for a bounded systemd timer."""
from __future__ import annotations
import argparse
import json
import os
from pathlib import Path
from .integrations.projections import run_once

def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-dir", default=os.getenv("OUTER_LOOP_BASE_DIR"))
    a = ap.parse_args()
    if not a.base_dir:
        ap.error("--base-dir or OUTER_LOOP_BASE_DIR is required")
    print(json.dumps(run_once(Path(a.base_dir)), sort_keys=True))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
