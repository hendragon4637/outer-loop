"""Constrain MCP artifact ingestion to an explicit upload directory.

Callers must first place files in OUTER_LOOP_ARTIFACT_UPLOAD_DIR (default:
<BASE_DIR>/uploads). Symlinks resolving outside that directory are rejected.
"""
from __future__ import annotations
import os
from pathlib import Path


def resolve_upload_file(raw_path: str | None, *, base_dir: Path) -> Path | None:
    if not raw_path:
        return None
    root = Path(os.environ.get("OUTER_LOOP_ARTIFACT_UPLOAD_DIR", str(base_dir / "uploads"))).expanduser().resolve()
    candidate = Path(raw_path).expanduser()
    if not candidate.is_absolute():
        candidate = root / candidate
    resolved = candidate.resolve(strict=True)
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise ValueError(f"artifact path must be inside configured upload directory: {root}") from exc
    if not resolved.is_file():
        raise ValueError("artifact path must identify a regular file")
    return resolved
