#!/usr/bin/env python3
"""AQ-005 prototype: restricted Builder execution interface (stdio MCP server).

NOT deployed, NOT registered anywhere. Intended to run on the AI device so that a Builder whose
ONLY tools are builder_write / builder_read / builder_list / builder_exec has no native
Read/Write/Bash path to the Principal container. Reuses the PR #71 confinement recipe
(bubblewrap: no network, cleared env, no home, only the workspace writable; systemd-run limits).

Usage: builder_exec.py WORKSPACE_DIR     (JSON-RPC 2.0, one JSON object per line on stdin/stdout)

Limits of this prototype (see README): it provides a boundary only if the Builder agent has no
other tool path; Claude's runtime must be configured accordingly (owner/platform action).
"""
import hashlib
import json
import os
import stat
import subprocess
import sys

ALLOWED_EXT = {".html", ".css", ".js", ".json", ".txt", ".svg", ".md"}  # same as quarantine_ingest
MAX_FILE = 512 * 1024
MAX_FILES = 64
MAX_TOTAL = 4 * 1024 * 1024
MAX_DEPTH = 4
MAX_OUT = 64 * 1024
MAX_TIMEOUT = 60
MAX_ARGV = 64


class Refused(Exception):
    pass


def _safe_rel(rel, check_ext):
    if not isinstance(rel, str) or not rel or "\0" in rel or rel.startswith("/") or "\\" in rel:
        raise Refused("unsafe path")
    parts = rel.split("/")
    if len(parts) > MAX_DEPTH or any(p in ("", ".", "..") or p.startswith(".") for p in parts):
        raise Refused("unsafe path")
    if any(ord(c) < 32 or c in ':*?"<>|' for c in rel):
        raise Refused("unsafe characters in path")
    if check_ext and os.path.splitext(parts[-1])[1].lower() not in ALLOWED_EXT:
        raise Refused("extension not allowed")
    return parts


def _walk_no_symlinks(root, parts, must_exist):
    """Return absolute path; refuse if any existing component is a symlink or a non-dir parent."""
    cur = root
    for i, p in enumerate(parts):
        cur = os.path.join(cur, p)
        try:
            st = os.lstat(cur)
        except FileNotFoundError:
            if must_exist:
                raise Refused("not found")
            continue
        if stat.S_ISLNK(st.st_mode):
            raise Refused("symlink refused")
        if i < len(parts) - 1 and not stat.S_ISDIR(st.st_mode):
            raise Refused("parent is not a directory")
    return cur


def _regular_files(root):
    out = []
    for dp, _dns, fns in os.walk(root, followlinks=False):
        for n in fns:
            p = os.path.join(dp, n)
            st = os.lstat(p)
            if stat.S_ISREG(st.st_mode):
                out.append((os.path.relpath(p, root), st.st_size))
    return sorted(out)


def tool_write(root, path, content):
    parts = _safe_rel(path, True)
    if not isinstance(content, str):
        raise Refused("content must be text")
    data = content.encode("utf-8")
    if len(data) > MAX_FILE or b"\0" in data:
        raise Refused("file too large or binary")
    files = _regular_files(root)
    total = sum(s for r, s in files if r != path)
    if (len(files) >= MAX_FILES and path not in [r for r, _ in files]) or total + len(data) > MAX_TOTAL:
        raise Refused("workspace limit reached")
    target = _walk_no_symlinks(root, parts, False)
    if os.path.lexists(target) and not stat.S_ISREG(os.lstat(target).st_mode):
        raise Refused("target is not a regular file")
    os.makedirs(os.path.dirname(target), exist_ok=True)
    _walk_no_symlinks(root, parts, False)  # re-check now that parents exist
    tmp = target + ".tmp-write"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    os.replace(tmp, target)
    return {"path": path, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def tool_read(root, path):
    parts = _safe_rel(path, False)
    target = _walk_no_symlinks(root, parts, True)
    fd = os.open(target, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            raise Refused("not a regular file")
        data = f.read(MAX_FILE + 1)
    if len(data) > MAX_FILE or b"\0" in data:
        raise Refused("binary or oversized")
    try:
        return {"path": path, "content": data.decode("utf-8")}
    except UnicodeDecodeError:
        raise Refused("not utf-8")


def tool_list(root):
    res = []
    for rel, _size in _regular_files(root):
        if any(p.startswith(".") for p in rel.split("/")):
            continue
        with open(os.path.join(root, rel), "rb") as f:
            data = f.read(MAX_FILE + 1)
        res.append({"path": rel, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()})
    return {"files": res}


def _confined_cmd(root, argv, timeout):
    return [
        "systemd-run", "--user", "--scope", "-q", "-p", "MemoryMax=1500M", "-p", "MemorySwapMax=0",
        "-p", "CPUQuota=100%", "-p", "TasksMax=400",
        "timeout", "-k", "2", str(timeout),
        "bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
        "--ro-bind", "/usr", "/usr", "--symlink", "usr/bin", "/bin", "--symlink", "usr/lib", "/lib",
        "--symlink", "usr/lib64", "/lib64", "--proc", "/proc", "--dev", "/dev",
        "--tmpfs", "/tmp", "--dir", "/tmp/home", "--bind", root, "/work",
        "--setenv", "PATH", "/usr/bin:/bin", "--setenv", "HOME", "/tmp/home", "--chdir", "/work", "--",
    ] + argv


def tool_exec(root, argv, timeout=30):
    if (not isinstance(argv, list) or not argv or len(argv) > MAX_ARGV
            or any(not isinstance(a, str) or not a or "\0" in a or len(a) > 4096 for a in argv)):
        raise Refused("argv must be a non-empty list of strings")
    if not isinstance(timeout, int) or isinstance(timeout, bool) or not 1 <= timeout <= MAX_TIMEOUT:
        raise Refused("timeout out of range")
    # host-side process sees only what systemd-run --user needs; the sandbox itself clears env
    env = {"PATH": "/usr/bin:/bin"}
    for k in ("XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS"):
        if k in os.environ:
            env[k] = os.environ[k]
    try:
        p = subprocess.run(_confined_cmd(root, argv, timeout), env=env, stdin=subprocess.DEVNULL,
                           capture_output=True, timeout=timeout + 10)
        code, out, err = p.returncode, p.stdout, p.stderr
    except subprocess.TimeoutExpired as e:
        code, out, err = 124, e.stdout or b"", e.stderr or b""
    return {"exit": code,
            "stdout": out[:MAX_OUT].decode("utf-8", "replace"),
            "stderr": err[:MAX_OUT].decode("utf-8", "replace"),
            "truncated": len(out) > MAX_OUT or len(err) > MAX_OUT}


TOOLS = {
    "builder_write": ("Write a text file in the workspace (relative path, allow-listed extension).",
                      {"path": {"type": "string"}, "content": {"type": "string"}}, ["path", "content"]),
    "builder_read": ("Read a text file from the workspace.", {"path": {"type": "string"}}, ["path"]),
    "builder_list": ("List workspace files with sizes and sha256.", {}, []),
    "builder_exec": ("Run a command in the confined sandbox (no network, no env, workspace at /work).",
                     {"argv": {"type": "array", "items": {"type": "string"}},
                      "timeout": {"type": "integer"}}, ["argv"]),
}


def call_tool(root, name, args):
    if name == "builder_write":
        return tool_write(root, args.get("path"), args.get("content"))
    if name == "builder_read":
        return tool_read(root, args.get("path"))
    if name == "builder_list":
        return tool_list(root)
    if name == "builder_exec":
        return tool_exec(root, args.get("argv"), args.get("timeout", 30))
    raise Refused("unknown tool")


def handle(root, req):
    """Return a JSON-RPC response dict, or None for notifications."""
    if not isinstance(req, dict) or req.get("jsonrpc") != "2.0" or "method" not in req:
        return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "invalid request"}}
    rid, method = req.get("id"), req["method"]
    if "id" not in req:
        return None
    if method == "initialize":
        res = {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}},
               "serverInfo": {"name": "builder-exec-prototype", "version": "0.1"}}
    elif method == "tools/list":
        res = {"tools": [{"name": n, "description": d,
                          "inputSchema": {"type": "object", "properties": pr, "required": rq}}
                         for n, (d, pr, rq) in TOOLS.items()]}
    elif method == "tools/call":
        params = req.get("params") or {}
        try:
            args = params.get("arguments") or {}
            if not isinstance(args, dict):
                raise Refused("arguments must be an object")
            out = call_tool(root, params.get("name"), args)
            res = {"content": [{"type": "text", "text": json.dumps(out)}], "isError": False}
        except Refused as e:
            res = {"content": [{"type": "text", "text": "refused: %s" % e}], "isError": True}
        except OSError as e:
            res = {"content": [{"type": "text", "text": "io error: %s" % type(e).__name__}], "isError": True}
    else:
        return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": "method not found"}}
    return {"jsonrpc": "2.0", "id": rid, "result": res}


def main(argv):
    if len(argv) != 2 or not os.path.isdir(argv[1]) or os.path.islink(argv[1]):
        sys.stderr.write("usage: builder_exec.py WORKSPACE_DIR (real directory)\n")
        return 2
    root = os.path.realpath(argv[1])
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            resp = handle(root, json.loads(line))
        except json.JSONDecodeError:
            resp = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "parse error"}}
        if resp is not None:
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
