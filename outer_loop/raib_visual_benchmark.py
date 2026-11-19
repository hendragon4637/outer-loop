"""Read-only RAIB native visual benchmark evidence validator.

This NEVER renders, publishes, starts GUI tools or approves a reference.
It validates pre-existing trusted sandbox renders against explicitly pinned
source, output, and optional reviewer-vetted golden PNG. Pixel comparison is
supporting evidence only, not semantic fidelity or independent human review.
All paths must live inside a caller-selected disposable staging directory.

Example: python -m outer_loop.raib_visual_benchmark --root /tmp/raib-visual-CASE
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any

MAX_BYTES = 5 * 1024 * 1024
MAX_PIXELS = 6_000_000


def _sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as handle:
        for part in iter(lambda: handle.read(1 << 20), b""):
            h.update(part)
    return h.hexdigest()


def _inside(root: Path, relative: str) -> Path:
    if not isinstance(relative, str) or not relative or Path(relative).is_absolute():
        raise ValueError("file must be a relative staging path")
    path = root / relative
    if path.is_symlink():
        raise ValueError("symlinked file is forbidden")
    if not path.resolve(strict=False).is_relative_to(root):
        raise ValueError("file outside staging root")
    if not path.is_file() or not 0 < path.stat().st_size <= MAX_BYTES:
        raise ValueError("missing, oversized or invalid visual evidence file")
    return path


def _png_dimensions(path: Path) -> tuple[int, int]:
    import struct
    with path.open("rb") as handle:
        prefix = handle.read(24)
    if not prefix.startswith(b"\x89PNG\r\n\x1a\n") or len(prefix) != 24:
        raise ValueError("not a PNG")
    width, height = struct.unpack(">II", prefix[16:24])
    if not (0 < width * height <= MAX_PIXELS):
        raise ValueError("PNG dimension policy exceeded")
    return width, height


def _mae_and_exact(a: Path, b: Path) -> dict[str, Any]:
    try:
        from PIL import Image, ImageChops
    except ImportError:
        return {"status": "NOT_TESTED_NO_PILLOW"}
    Image.MAX_IMAGE_PIXELS = MAX_PIXELS
    with Image.open(a) as first, Image.open(b) as second:
        if first.format != "PNG" or second.format != "PNG":
            raise ValueError("only vetted PNGs supported")
        if first.size != second.size:
            return {"status": "SIZE_MISMATCH", "left": list(first.size),
                    "right": list(second.size)}
        # RGBA conversion makes PNGs with identical visible colors comparable,
        # but this is not perceptual or semantic proof.
        x, y = first.convert("RGBA"), second.convert("RGBA")
        diff = ImageChops.difference(x, y)
        histogram = diff.histogram()  # 4 x 256 bins (RGBA)
        total_diff = sum((i % 256) * n for i, n in enumerate(histogram))
        denom = len(x.getbands()) * 255 * x.width * x.height
        different = sum(bool(px) for px in diff.getdata())
        return {"status": "PIXEL_COMPARISON",
                "normalized_mae": total_diff / denom,
                "exact_pixel_ratio": 1 - different / (x.width * x.height),
                "pixels": x.width * x.height}


def audit_case(root: Path, row: dict[str, Any]) -> dict[str, Any]:
    ident = str(row.get("case_id", ""))[:120]
    source = _inside(root, row["source_file"])
    output = _inside(root, row["rendered_png"])
    actual_source = _sha(source)
    actual_output = _sha(output)
    checks = {
        "source_sha256_match": actual_source == row["source_sha256"],
        "render_sha256_match": actual_output == row["render_sha256"],
        "renderer_provenance_complete": bool(
            row.get("renderer_id") and row.get("renderer_version") and
            isinstance(row.get("recipe_sha256"), str) and
            len(row["recipe_sha256"]) == 64),
    }
    dimensions = _png_dimensions(output)
    gold = row.get("golden_png")
    visual: dict[str, Any] = {"status": "NOT_TESTED_NO_VETTED_GOLD"}
    if gold is not None:
        golden = _inside(root, gold)
        checked = _sha(golden)
        checks["golden_sha256_match"] = checked == row.get("golden_sha256")
        _png_dimensions(golden)
        visual = _mae_and_exact(output, golden) if checks["golden_sha256_match"] else {
            "status": "BLOCKED_GOLD_HASH_MISMATCH"}
    capture = row.get("gui_capture")
    if capture is not None:
        screenshot = _inside(root, capture)
        checks["capture_sha256_match"] = _sha(screenshot) == row.get("gui_capture_sha256")
        # A screenshot file exists, but the renderer/GUI origin is not
        # authenticated by this offline validator.
    verdict = "PROVENANCE_CHECK_PASS_FIDELITY_UNVERIFIED" if all(checks.values()) else (
        "PROVENANCE_CHECK_FAIL")
    return {
        "case_id": ident, "source_sha256": actual_source,
        "render_sha256": actual_output, "render_dimensions": list(dimensions),
        "checks": checks, "pixel_comparison": visual, "status": verdict,
        "human_fidelity": "NOT_INDEPENDENTLY_VERIFIED",
        "gui_rendering": "NOT_AUTHENTICATED_BY_OFFLINE_VALIDATOR",
    }


def audit(root: Path, manifest: dict[str, Any]) -> dict[str, Any]:
    root = root.expanduser().resolve(strict=True)
    if not root.is_dir() or not str(root).startswith("/tmp/"):
        raise ValueError("visual benchmark must run in an existing /tmp staging directory")
    if manifest.get("schema_version") != "raib-visual-benchmark.v1":
        raise ValueError("unexpected visual audit schema")
    rows = manifest.get("cases")
    if not isinstance(rows, list) or not 1 <= len(rows) <= 30:
        raise ValueError("1..30 pre-existing, pinned visual cases required")
    identities = [str(c.get("case_id", "")) for c in rows]
    if len(identities) != len(set(identities)):
        raise ValueError("case IDs must be unique")
    results = [audit_case(root, case) for case in rows]
    return {
        "schema_version": "raib-visual-audit-report.v1",
        "verification_scope": "offline_provenance_and_optional_pixel_comparison",
        "status": "PROVENANCE_ONLY_PASS_FIDELITY_NOT_VERIFIED" if all(
            r["status"].startswith("PROVENANCE_CHECK_PASS") for r in results)
        else "PROVENANCE_FAILURE",
        "cases": results,
        "independent_human_review": "NOT_TESTED",
        "plannotator_gui": "NOT_TESTED",
        "interpretation": ("Pixel similarity is not source chart semantic fidelity. "
                           "Actual renderer sandbox/GUI and independent human judgment "
                           "require separate live evidence."),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--root", required=True, help="existing /tmp staging directory")
    parser.add_argument("--manifest", default="visual-cases.json",
                        help="relative path within staging root")
    args = parser.parse_args(argv)
    root = Path(args.root).resolve(strict=True)
    manifest_path = _inside(root, args.manifest)
    report = audit(root, json.loads(manifest_path.read_text(encoding="utf-8")))
    # Printing does not modify the snapshot under audit; caller captures
    # output into a NEW external report path if permanent records are needed.
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["status"] == "PROVENANCE_ONLY_PASS_FIDELITY_NOT_VERIFIED" else 1


if __name__ == "__main__":
    raise SystemExit(main())
