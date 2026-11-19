"""RAIB source-derived extraction receipts and Plannotator-ready visual evidence.

No AI interpretation, downloaded code execution or implicit quality promotion.
Native previews remain derivatives with their original provenance and review state.
"""
from __future__ import annotations

import base64
import errno
import tempfile
import hashlib
import json
from pathlib import Path
import re
import subprocess
import shutil
import os
from typing import Any

from .raib_multi_retrieval_vnext import render_reference_pack, search_multi

THREAD_ID = re.compile(r"^[a-zA-Z0-9_.:-]{3,128}$")
MAX_ATTACHMENTS = 8
MAX_PREVIEW = 5 * 1024 * 1024


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _canonical(obj: dict[str, Any]) -> bytes:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":")).encode("utf-8")


def _metadata_for_member(bank, member: dict[str, Any], *, native: bool = False) -> dict[str, Any]:
    """Bounded extraction. Never parse a file as instructions or run supplied code."""
    rel = member["relative_path"]
    out: dict[str, Any] = {
        "path": rel, "sha256": member["sha256"], "size_bytes": member["size_bytes"],
        "license": member["license"], "mime_hint": member["mime_hint"],
        "extraction": "STRUCTURAL_ONLY",
    }
    suffix = Path(rel).suffix.casefold()
    blob = bank.blob_path(member["sha256"])
    if suffix in {".png", ".jpg", ".jpeg", ".webp", ".gif"} and member["size_bytes"] <= MAX_PREVIEW:
        try:
            from PIL import Image
            Image.MAX_IMAGE_PIXELS = 20_000_000
            with Image.open(blob) as picture:
                out["dimensions_px"] = [picture.width, picture.height]
                out["format"] = picture.format
                out["extraction"] = "IMAGE_HEADER"
        except (OSError, ImportError, ValueError) as exc:
            out["extraction_error"] = type(exc).__name__
    elif suffix == ".gltf" and member["size_bytes"] <= 1024 * 1024:
        try:
            data = json.loads(blob.read_text(encoding="utf-8"))
            out["gltf_counts"] = {
                key: len(data.get(key, [])) for key in ("scenes", "nodes", "meshes", "animations", "materials")
                if isinstance(data.get(key), list)}
            out["extraction"] = "GLTF_STRUCTURE"
        except (ValueError, UnicodeError, OSError) as exc:
            out["extraction_error"] = type(exc).__name__
    elif suffix in {".mp4", ".webm", ".mov"} and native:
        ffprobe = shutil.which("ffprobe")
        if ffprobe:
            try:
                process = subprocess.run([
                    ffprobe, "-v", "error", "-select_streams", "v:0",
                    "-show_entries", "stream=width,height,codec_name,duration",
                    "-of", "json", str(blob)], capture_output=True, text=True,
                    timeout=15, check=True)
                streams = json.loads(process.stdout).get("streams", [])
                if streams:
                    s = streams[0]
                    out["video_stream"] = {k: s[k] for k in
                                           ("width", "height", "codec_name", "duration") if k in s}
                    out["extraction"] = "FFPROBE_METADATA"
            except (subprocess.SubprocessError, ValueError, OSError) as exc:
                out["extraction_error"] = type(exc).__name__
    # FBX/OBJ/BLEND and executable-looking files are not interpreted here.
    return out


def extract_package(base_dir: str | Path, package_id: str, *,
                    max_members: int = 64, native_metadata: bool = False,
                    persist: bool = False) -> dict[str, Any]:
    if not 1 <= max_members <= 128:
        raise ValueError("invalid extraction member limit")
    from .raib_vnext import RAIBPackages
    base = Path(base_dir).resolve(strict=True)
    bank = RAIBPackages(base / "reference_bank")
    verification = bank.verify(package_id)
    package = bank.get(package_id)
    inspected = [_metadata_for_member(bank, m, native=native_metadata)
                 for m in package["members"][:max_members]]
    with bank.connect() as conn:
        derivatives = [dict(r) for r in conn.execute(
            "SELECT derivative_id, member_path, source_sha256, output_sha256, "
            "recipe_sha256, renderer, tool_version, kind, quality_status "
            "FROM derivative_vnext WHERE package_id=? ORDER BY created_at",
            (package_id,))]
    report = {
        "schema_version": "raib-source-extraction.v2", "package_id": package_id,
        "source_url": package["source_url"], "source_revision": package["source_revision"],
        "license": package["license"], "quality_status": package["quality_status"],
        "manifest_sha256": verification["manifest_hash"],
        "archive_sha256": package["original_archive_sha256"],
        "verified_members": verification["verified"], "inspected_members": inspected,
        "remaining_members": max(0, len(package["members"]) - len(inspected)),
        "registered_derivatives": derivatives,
        "quality_verdict": "NOT_EVALUATED",
        "independent_review": False,
        "limitations": [
            "Metadata/preview extraction does not prove visual quality",
            "No external source was executed; this is not semantic understanding",
            "Derived previews remain pending until separately reviewed",
        ],
    }
    payload = _canonical(report)
    report_hash = _digest(payload)
    if persist:
        root = base / "reference_bank" / "evidence-receipts-vnext"
        root.mkdir(mode=0o700, exist_ok=True)
        target = root / (report_hash + ".json")
        if target.exists():
            if target.is_symlink() or _digest(target.read_bytes()) != report_hash:
                raise ValueError("evidence receipt changed or unsafe")
        else:
            with target.open("xb") as file:
                os.chmod(target, 0o400)
                file.write(payload)
                file.flush()
                os.fsync(file.fileno())
        report["receipt_sha256"] = report_hash
        report["receipt_path"] = str(target)
    else:
        report["receipt_sha256"] = report_hash
        report["receipt_path"] = None
    return report


def _authentic_preview(candidate: dict) -> bool:
    evidence = candidate.get("evidence") or {}
    return bool(evidence.get("is_authentic_native_content"))


def _preview_file(base: Path, group_no: int, item: dict[str, Any],
                  folder: Path) -> dict[str, Any] | None:
    """Materialize a *verified* authentic preview, not an inferred illustration."""
    candidates = item["preview_candidates"]
    if not candidates:
        return None
    root = base / "reference_bank"
    for source in sorted(candidates, key=_authentic_preview, reverse=True):
        try:
            preview = _preview_candidate(root, group_no, item, folder, source)
            if preview is not None:
                return preview
        except (ValueError, KeyError, OSError):
            continue
    return None


def _preview_candidate(root: Path, group_no: int, item: dict[str, Any],
                       folder: Path, source: dict[str, Any]) -> dict[str, Any] | None:
    from .raib_vnext import RAIBPackages
    from .reference_bank import ReferenceBank

    rid = item["reference_id"]
    if item["record_type"] == "legacy_reference":
        preview = ReferenceBank(root).preview(rid, source["id"], actor="principal")
        mime = preview["mime_type"]
        if mime not in ("image/png", "image/jpeg", "image/webp"):
            return None
        data = base64.b64decode(preview["content_base64"], validate=True)
        suffix = {"image/png": ".png", "image/jpeg": ".jpg",
                  "image/webp": ".webp"}[mime]
    else:
        bank = RAIBPackages(root)
        if source.get("kind") not in ("native_preview", "authentic_preview", "preview"):
            # Native processing can use other names; only known image recipes here.
            if "preview" not in str(source.get("kind", "")).lower():
                return None
        data_path = bank.blob_path(source["sha256"], derivative=True)
        if data_path.is_symlink() or not data_path.is_file():
            return None
        data = data_path.read_bytes()
        suffix = ".png"
    if len(data) > MAX_PREVIEW or _digest(data) != source["sha256"]:
        raise ValueError("invalid authentic preview bytes")
    name = "category-" + str(group_no) + "-" + re.sub(r"[^A-Za-z0-9_-]", "-", rid)[:70] + suffix
    destination = folder / name
    if destination.exists():
        if destination.is_symlink() or _digest(destination.read_bytes()) != _digest(data):
            raise ValueError("preview collision")
    else:
        with destination.open("xb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        destination.chmod(0o400)
    return {"category_number": group_no, "reference_id": rid,
            "path": str(destination), "sha256": _digest(data),
            "review_status": item["review_status"], "mime_type": "image/" + suffix[1:],
            "source_sha256": item.get("sha256"),
            "representation_kind": source.get("kind"),
            "renderer_evidence": source.get("evidence")}


def prepare_thread_evidence(base_dir: str | Path, intents: list[dict[str, Any]],
                            *, per_intent_limit: int = 3,
                            approved_only: bool = False) -> dict[str, Any]:
    """Prepare a persistent, immutable per-category Markdown and preview pack."""
    base = Path(base_dir).resolve(strict=True)
    result = search_multi(base / "reference_bank", intents,
                          per_intent_limit=per_intent_limit,
                          approved_only=approved_only)
    body = render_reference_pack(result)
    parent = base / "reference_bank" / "thread-packs-vnext"
    parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".prepare-", dir=parent) as temp:
        return _build_thread_pack(base, result, body, parent, Path(temp) / "pack")


def _build_thread_pack(base: Path, result: dict, body: str, parent: Path,
                       folder: Path) -> dict:
    folder.mkdir(mode=0o700)
    assets: list[dict[str, Any]] = []
    # Round-robin: guarantee the first available visual for each category
    # before adding further previews in any one category.
    for ix, group in enumerate(result["groups"], start=1):
        candidates = sorted(group["references"], key=lambda item: any(
            _authentic_preview(p) for p in item["preview_candidates"]), reverse=True)
        for item in candidates:
            if len(assets) >= MAX_ATTACHMENTS:
                break
            if item["preview_candidates"]:
                try:
                    preview = _preview_file(base, ix, item, folder)
                    if preview:
                        assets.append(preview)
                        break
                except (ValueError, FileNotFoundError, KeyError, OSError):
                    # Missing/corrupt preview must not be described as displayed.
                    pass
    actual = {p["category_number"] for p in assets}
    for ix, group in enumerate(result["groups"], start=1):
        if ix not in actual:
            body += ("\n**Category " + str(ix) +
                     " preview gap:** no verified image attachment available; inspect source manually.\n")
    for asset in assets:
        evidence = asset.get("renderer_evidence") or {}
        body += (f'\nCategory {asset["category_number"]} attachment: {asset["reference_id"]}'
                 f' · {asset["representation_kind"]} · output SHA-256 `{asset["sha256"]}`.')
        if evidence.get("renderer_id"):
            body += (f' Renderer {evidence["renderer_id"]} {evidence.get("renderer_version", "")}'
                     f' · recipe SHA-256 `{evidence.get("recipe_sha256", "")}`.')
        if evidence.get("representation_kind") == "catalog_card" or "card" in str(asset["representation_kind"]):
            body += " Metadata card fallback; no native visual was selected."
        body += "\n"
    manifest = {"schema_version": "raib-thread-pack.v2", "search": result,
                "preview_files": assets, "sha256_body": _digest(body.encode()),
                "gui_verified": False, "review_status": "PENDING_OWNER_REVIEW"}
    identity = dict(manifest, preview_files=[
        dict(asset, path=Path(asset["path"]).name) for asset in assets
    ])
    uid = _digest(_canonical(identity))[:28]
    target = parent / uid
    for asset in assets:
        asset["path"] = str(target / Path(asset["path"]).name)
    content = _canonical(manifest)
    temporary_manifest = folder / "manifest.json"
    temporary_manifest.write_bytes(content)
    temporary_manifest.chmod(0o400)
    manifest_file = target / "manifest.json"
    try:
        folder.rename(target)
    except OSError as exc:
        if exc.errno not in {errno.EEXIST, errno.ENOTEMPTY}:
            raise
        if manifest_file.is_symlink() or manifest_file.read_bytes() != content:
            raise ValueError("evidence pack identity collision") from exc
        for asset in assets:
            path = Path(asset["path"])
            if path.is_symlink() or _digest(path.read_bytes()) != asset["sha256"]:
                raise ValueError("cached evidence preview integrity failure") from exc
    return {"pack_id": uid, "body": body, "manifest": str(manifest_file),
            "attachments": assets, "coverage": [
                {"category": g["category"], "count": g["count"],
                 "authentic_preview_attached": (i in actual)}
                for i, g in enumerate(result["groups"], 1)],
            "published": False, "gui_verified": False}


def publish_thread_evidence(base_dir: str | Path, thread_id: str,
                            intents: list[dict[str, Any]], *,
                            per_intent_limit: int = 3,
                            approved_only: bool = False,
                            cli: str = "/home/aipc/.local/bin/plannotator",
                            session: str = "outer-loop-raib-evidence") -> dict[str, Any]:
    """Publish bounded native attachments; read-back confirms delivery, not GUI."""
    if not THREAD_ID.fullmatch(thread_id):
        raise ValueError("invalid Plannotator thread identifier")
    pack = prepare_thread_evidence(base_dir, intents,
                                   per_intent_limit=per_intent_limit,
                                   approved_only=approved_only)
    from .executor_evidence import _plannotator
    folder = Path(pack["manifest"]).parent
    receipt_file = folder / ("publication-" + _digest(thread_id.encode())[:16] + ".json")
    if receipt_file.exists():
        prior = json.loads(receipt_file.read_text())
        if prior.get("status") == "MESSAGE_READ_BACK":
            return pack | {"publication": prior, "published": True}
    attachments = [pack["manifest"]] + [item["path"] for item in pack["attachments"]]
    key = "raib-evidence-" + _digest((thread_id + ":" + pack["pack_id"]).encode())
    payload = {"reply_to": thread_id, "body": pack["body"],
               "attachments": attachments, "idempotency_key": key}
    sent = _plannotator(cli, session, "send_message", payload)
    message_id = sent.get("message_id")
    if not message_id:
        raise RuntimeError("Plannotator did not return message ID")
    messages = (_plannotator(cli, session, "read_thread", {
        "thread_id": thread_id, "limit": 100, "format": "full"}).get("thread") or {})
    if not isinstance(messages, dict):
        raise RuntimeError("invalid Plannotator thread response")
    if not any(m.get("id") == message_id for m in messages.get("messages", [])):
        raise RuntimeError("Plannotator message not found during read-back")
    receipt = {"status": "MESSAGE_READ_BACK", "thread_id": thread_id,
               "message_id": message_id, "idempotency_key": key,
               "attachment_rendering": "NOT_YET_GUI_VERIFIED"}
    receipt_file.write_text(json.dumps(receipt, sort_keys=True))
    receipt_file.chmod(0o400)
    return pack | {"publication": receipt, "published": True, "gui_verified": False}
