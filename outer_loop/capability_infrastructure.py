"""Deterministic capability registry, isolated execution, and FIES lineage."""
from __future__ import annotations

import hashlib
import json
import os
import re
import stat
import subprocess
import tempfile
import urllib.request
from pathlib import Path
from typing import Any

from .intelligence.store import FIESStore

REGISTRY = Path(__file__).resolve().parent / "registries" / "capabilities.v1.json"
PREFIX = Path(os.environ.get("OUTER_LOOP_CAPABILITY_PREFIX", "/opt/aipc/factory-capabilities/v1"))
WORKER = Path(__file__).resolve().parents[1] / "deploy" / "capabilities" / "capability_worker.py"
RULES = Path(__file__).resolve().parent / "capability_rules" / "security.yml"
CA_BUNDLE = Path("/etc/ssl/certs/ca-certificates.crt")
_ID = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,95}$")
OPS = {
    "markitdown": {"convert"}, "security-suite": {"scan"},
    "duckdb-pandera": {"profile_csv"}, "local-bm25": {"retrieve"},
    "ffmpeg": {"inspect"}, "openscad": {"render"},
}


class CapabilityError(ValueError):
    pass


def load_registry(path: Path = REGISTRY) -> dict[str, Any]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if data.get("schema_version") != 1 or data.get("policy") != "claude_principal_deterministic_device_execution":
        raise CapabilityError("invalid registry")
    entries = data.get("capabilities")
    if not isinstance(entries, list) or not entries:
        raise CapabilityError("empty registry")
    seen: set[str] = set()
    for entry in entries:
        cid = entry.get("id", "")
        if not isinstance(cid, str) or not _ID.fullmatch(cid) or cid in seen:
            raise CapabilityError("invalid capability")
        if entry.get("invocation_host") != "claude_desktop":
            raise CapabilityError(f"{cid}: Claude Desktop must remain invocation host")
        seen.add(cid)
        for key in ("domains", "provider", "version", "source", "license", "permissions",
                    "interface", "readiness", "artifacts", "evidence", "resources",
                    "activation", "declared_status"):
            if key not in entry:
                raise CapabilityError(f"{cid}: missing {key}")
    return data


def list_capabilities(domain: str | None = None) -> list[dict[str, Any]]:
    entries = load_registry()["capabilities"]
    return [x for x in entries if not domain or domain in x["domains"] or "all" in x["domains"]]


def _entry(capability_id: str) -> dict[str, Any]:
    for entry in list_capabilities():
        if entry["id"] == capability_id:
            return entry
    raise CapabilityError("unknown capability")


def probe(capability_id: str) -> dict[str, Any]:
    entry = _entry(capability_id)
    spec = entry["readiness"]
    result = {"capability_id": capability_id, "installed": False, "operational": False,
              "verified": False, "available_to_principal": False,
              "enabled_for_playbook": False,
              "experimental": entry["declared_status"] == "experimental"}
    try:
        if spec["kind"] == "builtin":
            result.update(installed=True, operational=True, detail="builtin")
        elif spec["kind"] == "external_mcp":
            verified = os.environ.get("OUTER_LOOP_PLAYWRIGHT_MCP_VERIFIED") == "1"
            result.update(installed=True, operational=verified,
                          detail="external tools/list verified" if verified else "external tools/list evidence required")
        elif spec["kind"] == "cli":
            command = entry["interface"]["command"]
            proc = subprocess.run([command, *spec.get("args", [])], capture_output=True, text=True,
                                  timeout=30, env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"})
            result.update(installed=Path(command).is_file(), operational=proc.returncode == 0,
                          detail=(proc.stdout or proc.stderr)[:300])
        elif spec["kind"] == "python_import":
            proc = subprocess.run([str(PREFIX / "venv/bin/python"), "-c",
                                   ";".join("import " + m for m in spec["modules"])],
                                  capture_output=True, text=True, timeout=30,
                                  env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"})
            result.update(installed=True, operational=proc.returncode == 0, detail=proc.stderr[:300])
        elif spec["kind"] == "http":
            with urllib.request.urlopen(spec["url"], timeout=5) as response:
                result.update(installed=True, operational=response.status < 500,
                              detail=f"HTTP {response.status}")
    except Exception as exc:
        result["detail"] = f"{type(exc).__name__}: {exc}"
    result["verified"] = bool(result["operational"] and entry["license_verified"])
    result["available_to_principal"] = result["operational"]
    enabled = {x.strip() for x in os.environ.get("OUTER_LOOP_ENABLED_CAPABILITIES", "").split(",") if x.strip()}
    result["enabled_for_playbook"] = capability_id in enabled
    return result


def _safe(base_dir: Path, project_id: str, relative_path: str) -> Path:
    if not _ID.fullmatch(project_id):
        raise CapabilityError("invalid project")
    root = (Path(base_dir) / "workspace" / project_id).resolve(strict=True)
    relative = Path(relative_path)
    if relative.is_absolute() or ".." in relative.parts:
        raise CapabilityError("path outside project workspace")
    try:
        candidate = (root / relative).resolve(strict=True)
    except OSError as exc:
        raise CapabilityError("project path unavailable") from exc
    if not candidate.is_relative_to(root):
        raise CapabilityError("path outside project workspace")
    return candidate


def _atomic_write(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            tmp = Path(stream.name)
            stream.write(content)
        os.replace(tmp, path)
        tmp = None
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def register_artifact(base_dir: Path, project_id: str, content: bytes, *, kind: str,
                      source_refs: list[str], producer: str,
                      metadata: dict[str, Any] | None = None) -> dict[str, Any]:
    if not _ID.fullmatch(project_id) or not isinstance(content, bytes) or len(content) > 50 * 1024 * 1024:
        raise CapabilityError("invalid artifact")
    digest = hashlib.sha256(content).hexdigest()
    root = Path(base_dir) / ".rails" / "capabilities"
    blob = root / "blobs" / digest[:2] / digest
    record_path = root / "artifacts" / (digest + ".json")
    if not blob.exists():
        _atomic_write(blob, content)
    record = {"schema_version": 1, "artifact_sha256": digest, "kind": kind,
              "size_bytes": len(content), "blob_ref": "sha256:" + digest,
              "source_refs": list(source_refs), "producer": producer,
              "metadata": metadata or {}}
    _atomic_write(record_path, (json.dumps(record, sort_keys=True) + "\n").encode())
    event = FIESStore(base_dir).record_event("capability.artifact_registered", record,
                                             project_id=project_id, artifact_id=digest)
    return {**record, "fies_event_id": event["event_id"]}


def lineage(base_dir: Path, artifact_sha256: str) -> dict[str, Any]:
    if not re.fullmatch(r"[0-9a-f]{64}", artifact_sha256):
        raise CapabilityError("invalid artifact hash")
    path = Path(base_dir) / ".rails" / "capabilities" / "artifacts" / (artifact_sha256 + ".json")
    if not path.is_file():
        raise CapabilityError("artifact not found")
    record = json.loads(path.read_text())
    blob = Path(base_dir) / ".rails" / "capabilities" / "blobs" / artifact_sha256[:2] / artifact_sha256
    if not blob.is_file() or hashlib.sha256(blob.read_bytes()).hexdigest() != artifact_sha256:
        raise CapabilityError("artifact evidence integrity failed")
    events = [e for e in FIESStore(base_dir).list_events(event_type="capability.artifact_registered", limit=10000)
              if e["artifact_id"] == artifact_sha256]
    return {"artifact": record, "fies_events": events}


def _tree_hash(source: Path) -> str:
    if source.is_file():
        return hashlib.sha256(source.read_bytes()).hexdigest()
    digest = hashlib.sha256()
    for path in sorted(source.rglob("*")):
        relative = path.relative_to(source)
        if path.is_symlink():
            digest.update(b"L\0" + str(relative).encode() + b"\0" + os.readlink(path).encode() + b"\0")
        elif path.is_file():
            digest.update(b"F\0" + str(relative).encode() + b"\0")
            with path.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(chunk)
    return digest.hexdigest()


def _parents(path: Path) -> list[str]:
    values: list[str] = []
    for parent in reversed(path.parents):
        if str(parent) != "/":
            values.extend(["--dir", str(parent)])
    return values


def _trusted_ca_bundle() -> Path | None:
    """Return the single public trust bundle only when its host metadata is safe."""
    try:
        metadata = CA_BUNDLE.lstat()
    except FileNotFoundError:
        return None
    if (CA_BUNDLE.is_symlink() or not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != 0 or
            metadata.st_mode & (stat.S_IWGRP | stat.S_IWOTH)):
        raise CapabilityError("unsafe host CA bundle")
    return CA_BUNDLE


def _bwrap_command(source: Path, worker_args: list[str]) -> list[str]:
    bwrap = Path("/usr/bin/bwrap")
    python_link = PREFIX / "venv/bin/python"
    if not bwrap.is_file() or not python_link.exists() or not WORKER.is_file() or not RULES.is_file():
        raise CapabilityError("capability sandbox unavailable")
    python_target = Path(os.readlink(python_link)) if python_link.is_symlink() else python_link
    if not python_target.is_absolute():
        python_target = (python_link.parent / python_target).resolve()
    python_root = python_target.parents[1]
    mounts = [PREFIX.resolve(), WORKER.resolve(), RULES.resolve(), python_root]
    ca_bundle = _trusted_ca_bundle()
    if ca_bundle is not None:
        # Semgrep initializes its TLS library even for local rules. Mount only
        # the public trust bundle; --unshare-net below continues to deny I/O.
        mounts.append(ca_bundle)
    command = [str(bwrap), "--die-with-parent", "--new-session", "--unshare-user",
               "--unshare-pid", "--unshare-net", "--unshare-ipc", "--unshare-uts",
               "--unshare-cgroup", "--tmpfs", "/", "--ro-bind", "/usr", "/usr"]
    for system_path in ("/bin", "/lib", "/lib64"):
        path = Path(system_path)
        if path.exists():
            if path.is_symlink():
                resolved = path.resolve(strict=True)
                if not resolved.is_relative_to(Path("/usr")):
                    raise CapabilityError("unsafe system symlink")
                command.extend(["--symlink", str(resolved), system_path])
            else:
                command.extend(["--ro-bind", system_path, system_path])
    command.extend(["--dir", "/tmp", "--dev", "/dev", "--proc", "/proc"])
    seen: set[str] = set()
    source_mount = source.resolve() if source.is_dir() else source.resolve().parent
    for mount in [*mounts, source_mount]:
        key = str(mount)
        if key in seen:
            continue
        seen.add(key)
        command.extend(_parents(mount))
        command.extend(["--ro-bind", key, key])
    command.extend(["--chdir", str(source if source.is_dir() else source.parent),
                    "--clearenv", "--setenv", "PATH", f"{PREFIX}/bin:/usr/bin:/bin",
                    "--setenv", "HOME", "/tmp", "--setenv", "LANG", "C.UTF-8",
                    "--setenv", "FACTORY_CAPABILITY_PREFIX", str(PREFIX),
                    "--setenv", "FACTORY_RULES", str(RULES),
                    "--", str(python_link), str(WORKER), *worker_args])
    return command


def _limited_command(sandbox_command: list[str], memory_mb: int, timeout: int) -> list[str]:
    return ["/usr/bin/systemd-run", "--user", "--quiet", "--wait", "--collect", "--pipe",
            "-p", f"MemoryMax={memory_mb}M", "-p", "MemorySwapMax=0",
            "-p", "CPUQuota=100%", "-p", "TasksMax=64",
            "-p", "NoNewPrivileges=yes", "-p", f"RuntimeMaxSec={timeout}s",
            "--", *sandbox_command]


def _run_isolated(source: Path, worker_args: list[str], *, memory_mb: int, timeout: int) -> subprocess.CompletedProcess[bytes]:
    command = _limited_command(_bwrap_command(source, worker_args), memory_mb, timeout)
    try:
        uid = os.getuid()
        runtime_dir = Path(f"/run/user/{uid}")
        bus = runtime_dir / "bus"
        if not bus.exists():
            raise CapabilityError("user service manager unavailable")
        return subprocess.run(command, capture_output=True, timeout=timeout + 15,
                              env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8",
                                   "XDG_RUNTIME_DIR": str(runtime_dir),
                                   "DBUS_SESSION_BUS_ADDRESS": f"unix:path={bus}"})
    except subprocess.TimeoutExpired as exc:
        raise CapabilityError("capability execution timed out") from exc


def execute(base_dir: Path, project_id: str, capability_id: str, operation: str,
            relative_path: str, options: dict[str, Any] | None = None) -> dict[str, Any]:
    if operation not in OPS.get(capability_id, set()):
        raise CapabilityError("operation is not allowlisted")
    if options is not None and not isinstance(options, dict):
        raise CapabilityError("options must be an object")
    source = _safe(base_dir, project_id, relative_path)
    entry_id = "semgrep-ce" if capability_id == "security-suite" else capability_id
    resources = _entry(entry_id)["resources"]
    timeout = min(int(resources["timeout_seconds"]), 300)
    memory_mb = min(max(int(resources["memory_mb"]), 64), 1024)
    payload = json.dumps(options or {}, separators=(",", ":"))
    proc = _run_isolated(source, [capability_id, operation, str(source), payload],
                         memory_mb=memory_mb, timeout=timeout)
    if proc.returncode != 0:
        raise CapabilityError("capability execution failed: " + proc.stderr.decode(errors="replace")[:800])
    source_hash = _tree_hash(source)
    return register_artifact(base_dir, project_id, proc.stdout,
                             kind=(capability_id + "-" + operation).replace("/", "-"),
                             source_refs=["sha256:" + source_hash], producer=capability_id,
                             metadata={"operation": operation, "source": relative_path,
                                       "sandbox": "bubblewrap", "network": "denied",
                                       "memory_mb": memory_mb, "cpu_quota": "100%",
                                       "tasks_max": 64, "timeout_seconds": timeout})
