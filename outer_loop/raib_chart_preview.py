"""Opt-in offline Vega/Vega-Lite PNG preprocessing for legacy RAIB references."""
import argparse
import fcntl
import hashlib
import json
import os
import re
import stat
import struct
import subprocess
import sys
import tempfile
from contextlib import ExitStack
from pathlib import Path


VERSION = "1.9.0"
MAX_INPUT = 1024 * 1024
MAX_OUTPUT = 4 * 1024 * 1024
SCHEMA = re.compile(r"https://vega\.github\.io/schema/(vega|vega-lite)/v\d+(?:\.\d+)*\.json")


def _spec(raw):
    if len(raw) > MAX_INPUT:
        raise ValueError("chart input exceeds 1 MiB")
    doc = json.loads(raw)
    match = SCHEMA.fullmatch(str(doc.get("$schema", ""))) if isinstance(doc, dict) else None
    if not match:
        raise ValueError("unsupported chart schema")
    stack = [doc]
    while stack:
        node = stack.pop()
        if isinstance(node, dict):
            if node.keys() & {"url", "href", "plugins", "expressionFunctions", "loader"}:
                raise ValueError("external chart dependencies are unsupported; embed trusted data")
            stack.extend(node.values())
        elif isinstance(node, list):
            stack.extend(node)
    return doc, match[1]


def _worker():
    import vl_convert as vlc

    if vlc.__version__ != VERSION:
        raise ValueError("unexpected chart renderer version")
    doc, kind = _spec(Path("/input.json").read_bytes())
    renderer = vlc.vega_to_png if kind == "vega" else vlc.vegalite_to_png
    Path("/output/chart.png").write_bytes(renderer(doc, scale=2, allowed_base_urls=[]))


def render(raw, dependencies, workspace):
    """Mount only runtime libraries, renderer, one input and disposable output."""
    _, kind = _spec(raw)
    interpreter = Path(sys.executable).resolve()
    runtime = interpreter.parent.parent
    source = Path(__file__).resolve()
    deps = Path(dependencies).resolve(strict=True)
    workspace = Path(workspace).resolve(strict=True)
    output_dir = workspace / "rendered"
    output_dir.mkdir(mode=0o700)
    input_path = workspace / "input.json"
    input_path.write_bytes(raw)
    command = ["/usr/bin/bwrap", "--unshare-all", "--die-with-parent",
               "--new-session", "--clearenv", "--dev", "/dev", "--tmpfs", "/tmp"]
    for directory in ("/usr", "/lib", "/lib64", "/etc/fonts"):
        if Path(directory).exists():
            command += ["--ro-bind", directory, directory]
    command += ["--ro-bind", str(runtime), "/python", "--ro-bind", str(deps), "/deps",
                "--ro-bind", str(source), "/renderer.py",
                "--ro-bind", str(input_path), "/input.json",
                "--bind", str(output_dir), "/output", "--chdir", "/tmp",
                "--setenv", "PYTHONPATH", "/deps", "--setenv", "HOME", "/tmp",
                "/python/bin/" + interpreter.name, "/renderer.py", "--worker"]
    subprocess.run(["/usr/bin/systemd-run", "--user", "--wait", "--collect", "--quiet",
                    "-p", "MemoryMax=768M", "-p", "MemorySwapMax=0", "-p", "CPUQuota=100%",
                    "-p", "TasksMax=64", "-p", "RuntimeMaxSec=30",
                    "-p", "LimitFSIZE=4194304", *command],
                   check=True, timeout=40, stdin=subprocess.DEVNULL)
    output = output_dir / "chart.png"
    if output.is_symlink() or not output.is_file() or output.stat().st_size > MAX_OUTPUT:
        raise ValueError("invalid chart output")
    with output.open("rb") as stream:
        header = stream.read(24)
    if len(header) != 24 or header[:16] != b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR":
        raise ValueError("renderer did not produce a PNG")
    width, height = struct.unpack(">II", header[16:])
    if not 0 < width <= 4096 or not 0 < height <= 4096:
        raise ValueError("chart output dimensions exceed policy")
    return output, kind, width, height


def preprocess(root, reference_id, dependencies):
    from .raib_vnext import _owner_write
    from .reference_bank import ReferenceBank

    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}", reference_id):
        raise ValueError("invalid reference ID")
    bank = ReferenceBank(root)
    ref = bank.get(reference_id, actor="principal")
    if not ref.get("rights", {}).get("create_previews"):
        raise ValueError("source rights do not permit previews")
    original = bank._object_path(ref["sha256"])
    with original.open("rb") as stream:
        raw = stream.read(MAX_INPUT + 1)
    if hashlib.sha256(raw).hexdigest() != ref["sha256"]:
        raise ValueError("source checksum mismatch or source too large")
    with tempfile.TemporaryDirectory() as temp:
        output, kind, width, height = render(raw, dependencies, temp)
        recipe = {"format": kind, "scale": 2, "policy": "inline-only-v1", "version": VERSION}
        evidence = {"representation_kind": "native_app_capture", "original_sha256": ref["sha256"],
                    "renderer_id": "vl-convert", "renderer_version": VERSION,
                    "recipe_sha256": hashlib.sha256(json.dumps(recipe, sort_keys=True).encode()).hexdigest(),
                    "content_origin": "source_content", "status": "validated",
                    "is_authentic_native_content": True,
                    "validation": {"content_observed": True, "recipe": recipe,
                                   "width": width, "height": height}}
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        lock = os.open(bank.root / ".collector-ingest.lock",
                       os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        with os.fdopen(lock, "rb") as guard, ExitStack() as cleanup:
            if not stat.S_ISREG(os.fstat(guard.fileno()).st_mode):
                raise ValueError("invalid collector lock")
            fcntl.flock(guard, fcntl.LOCK_EX)
            parent = os.open(bank.previews, flags)
            cleanup.callback(os.close, parent)
            try:
                os.stat(reference_id, dir_fd=parent, follow_symlinks=False)
            except FileNotFoundError:
                with _owner_write(parent):
                    os.mkdir(reference_id, 0o555, dir_fd=parent)
            shard = os.open(reference_id, flags, dir_fd=parent)
            cleanup.callback(os.close, shard)
            digest = hashlib.sha256(output.read_bytes()).hexdigest()
            destination = bank.previews / reference_id / f"native-chart-{digest[:16]}.png"
            if destination.is_symlink() or (destination.exists() and destination.read_bytes() != output.read_bytes()):
                raise ValueError("chart derivative collision")
            representation_id = "rep-" + digest[:24]
            with bank._connect() as db:
                prior = db.execute(
                    "SELECT reference_id, kind, sha256 FROM representation WHERE representation_id=?",
                    (representation_id,),
                ).fetchone()
            if prior:
                if tuple(prior) != (reference_id, "native-chart", digest):
                    raise ValueError("existing representation identity collision")
                recorded = bank.preview(reference_id, representation_id)
                if recorded["evidence"].get("recipe_sha256") != evidence["recipe_sha256"]:
                    raise ValueError("existing representation has a different recipe")
                return {key: recorded[key] for key in (
                    "representation_id", "sha256", "size_bytes", "mime_type", "evidence"
                )} | {"path": str(destination)}
            with _owner_write(shard):
                return bank.add_preview(reference_id, output, kind="native-chart",
                                        tool="vl-convert " + VERSION, evidence=evidence)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True)
    parser.add_argument("--dependencies", required=True)
    parser.add_argument("reference_id")
    args = parser.parse_args()
    print(json.dumps(preprocess(args.root, args.reference_id, args.dependencies), indent=2))


if __name__ == "__main__":
    if sys.argv[1:] == ["--worker"]:
        _worker()
    else:
        main()
