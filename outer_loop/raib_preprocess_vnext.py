"""Reproducible RAIB preview operators, all derivatives initially PENDING.

Image decoding is pure Python/Pillow; video and 3D use optional native
processes with explicit timeouts. Operate on a materialized package, never
run downloaded scripts or modify canonical CAS bytes.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from .raib_vnext import RAIBPackages

_IMAGE = {".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff"}
_VIDEO = {".mp4", ".webm", ".mov"}
_MODEL = {".glb", ".gltf", ".fbx", ".obj"}
MAX_OPERATORS = 24


def render_one(bank: RAIBPackages, package_id: str, member_path: str,
               *, enable_native: bool = False) -> dict:
    package = bank.get(package_id)
    member = next((m for m in package["members"] if m["relative_path"] == member_path), None)
    if not member:
        raise ValueError("package member absent")
    ext = Path(member_path).suffix.lower()
    if ext not in _IMAGE | _VIDEO | _MODEL:
        return {"status": "SKIPPED_UNSUPPORTED", "member": member_path}
    task_id = "prep-" + package_id[:28]
    files = bank.materialize(package_id, task_id, actor="worker")
    path = bank.materialized / task_id / package_id / member_path
    with tempfile.TemporaryDirectory(prefix="raib-preview-") as tmp:
        out = Path(tmp) / "preview.png"
        if ext in _IMAGE:
            try:
                from PIL import Image, ImageOps
            except ImportError as exc:
                raise RuntimeError("Pillow is required for raster previews") from exc
            Image.MAX_IMAGE_PIXELS = 20_000_000
            with Image.open(path) as raw:
                raw.load()
                picture = ImageOps.exif_transpose(raw)
                picture.thumbnail((1024, 1024))
                picture.convert("RGBA").save(out, "PNG")
            renderer, version = "pillow-native", Image.__version__
        elif ext in _VIDEO:
            if not enable_native:
                return {"status": "NATIVE_DISABLED", "member": member_path}
            tool = shutil.which("ffmpeg")
            if not tool:
                raise RuntimeError("ffmpeg not installed")
            subprocess.run([tool, "-nostdin", "-hide_banner", "-loglevel", "error",
                            "-i", str(path), "-frames:v", "1", "-y", str(out)],
                           check=True, capture_output=True, timeout=45)
            renderer, version = "ffmpeg-poster", "installed-cli"
        else:
            if not enable_native:
                return {"status": "NATIVE_DISABLED", "member": member_path}
            blender = shutil.which("blender")
            if not blender:
                raise RuntimeError("Blender not installed")
            script = (Path(__file__).resolve().parent.parent /
                      "tools" / "raib_blender_preview_vnext.py")
            subprocess.run([blender, "--background", "--factory-startup", "--disable-autoexec",
                            "--python", str(script), "--", "--input", str(path),
                            "--output", str(out)],
                           check=True, capture_output=True, timeout=180,
                           env={"HOME": os.environ.get("HOME", "/home/aipc"),
                                "PATH": "/usr/local/bin:/usr/bin:/bin"})
            renderer, version = "blender-native", "installed-cli"
        if not out.is_file() or out.stat().st_size == 0:
            raise ValueError("native renderer produced no image")
        derived = bank.register_derivative(
            package_id, member_path, out,
            {"schema": "raib-preview-vnext.v1", "source": member["sha256"],
             "width_limit": 1024, "renderer": renderer},
            renderer=renderer, tool_version=version, kind="authentic_source_preview")
        return {"status": "PREVIEW_REGISTERED_PENDING_REVIEW",
                "member": member_path, **derived}


def preprocess_package(bank: RAIBPackages, package_id: str, *,
                       enable_native: bool = False, limit: int = MAX_OPERATORS) -> list[dict]:
    if not 1 <= limit <= MAX_OPERATORS:
        raise ValueError("operator limit outside policy")
    package = bank.get(package_id)
    outputs = []
    for item in package["members"]:
        if Path(item["relative_path"]).suffix.lower() not in _IMAGE | _VIDEO | _MODEL:
            continue
        if len(outputs) >= limit:
            break
        try:
            outputs.append(render_one(bank, package_id, item["relative_path"],
                                      enable_native=enable_native))
        except Exception as exc:
            outputs.append({"member": item["relative_path"], "status": "FAILED",
                            "reason": type(exc).__name__})
    return outputs


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--root", default="/opt/aipc/meta-outer-loop-system/outer-loop-home/reference_bank")
    ap.add_argument("--package-id", required=True)
    ap.add_argument("--enable-native", action="store_true")
    ap.add_argument("--limit", type=int, default=12)
    args = ap.parse_args(argv)
    bank = RAIBPackages(args.root)
    print(json.dumps(preprocess_package(bank, args.package_id,
                                       enable_native=args.enable_native, limit=args.limit), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
