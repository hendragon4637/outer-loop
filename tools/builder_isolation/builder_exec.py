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
import base64
import hashlib
import json
import os
import resource
import secrets
import signal
import stat
import subprocess
import sys
import tempfile

ALLOWED_EXT = {".html", ".css", ".js", ".json", ".txt", ".svg", ".md"}  # same as quarantine_ingest
MAX_FILE = 512 * 1024
MAX_FILES = 64
MAX_TOTAL = 4 * 1024 * 1024
MAX_DEPTH = 4
MAX_OUT = 64 * 1024
MAX_TIMEOUT = 60
MAX_ARGV = 64
MAX_LINE = 1 << 20
MAX_LIST = 200
MAX_IMAGE = 2 * 1024 * 1024
IMAGE_TYPES = {  # extension -> (mime, magic prefix check)
    ".png": ("image/png", lambda b: b.startswith(b"\x89PNG\r\n\x1a\n")),
    ".jpg": ("image/jpeg", lambda b: b.startswith(b"\xff\xd8\xff")),
    ".jpeg": ("image/jpeg", lambda b: b.startswith(b"\xff\xd8\xff")),
    ".gif": ("image/gif", lambda b: b[:6] in (b"GIF87a", b"GIF89a")),
    ".webp": ("image/webp", lambda b: b[:4] == b"RIFF" and b[8:12] == b"WEBP"),
}
SUPPORTED_PROTOCOLS = ("2025-06-18", "2025-03-26", "2024-11-05")
EXEC_MAX_ENTRIES = 2000          # files + dirs + links + fifos in the workspace (exec can create them)
EXEC_MAX_BYTES = 64 * 1024 * 1024  # total workspace bytes after/before exec
EXEC_FSIZE = 16 * 1024 * 1024    # RLIMIT_FSIZE: largest single file any sandboxed process can write


class Refused(Exception):
    pass


def _text(s):
    """Reject lone surrogates (they cannot be encoded and would crash the server)."""
    try:
        s.encode("utf-8")
    except UnicodeEncodeError:
        raise Refused("invalid text (lone surrogate)")
    return s


def _safe_rel(rel, check_ext):
    if not isinstance(rel, str) or not rel or "\0" in rel or rel.startswith("/") or "\\" in rel:
        raise Refused("unsafe path")
    _text(rel)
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


def _regular_files(root, limit=None):
    out = []
    for dp, _dns, fns in os.walk(root, followlinks=False):
        for n in fns:
            p = os.path.join(dp, n)
            try:
                st = os.lstat(p)
            except OSError:
                continue
            if stat.S_ISREG(st.st_mode):
                out.append((os.path.relpath(p, root), st.st_size))
                if limit and len(out) >= limit:
                    return sorted(out)
    return sorted(out)


def _within_quota(root):
    """Bounded scan: False if the workspace holds too many entries or bytes (exec can bypass write limits)."""
    n = total = 0
    for dp, dns, fns in os.walk(root, followlinks=False):
        n += len(dns) + len(fns)
        if n > EXEC_MAX_ENTRIES:
            return False
        for f in fns:
            try:
                total += os.lstat(os.path.join(dp, f)).st_size
            except OSError:
                pass
        if total > EXEC_MAX_BYTES:
            return False
    return True


def tool_write(root, path, content):
    parts = _safe_rel(path, True)
    if not isinstance(content, str):
        raise Refused("content must be text")
    data = _text(content).encode("utf-8")
    if len(data) > MAX_FILE or b"\0" in data:
        raise Refused("file too large or binary")
    if not _within_quota(root):
        raise Refused("workspace over quota")
    files = _regular_files(root)
    total = sum(s for r, s in files if r != path)
    if (len(files) >= MAX_FILES and path not in [r for r, _ in files]) or total + len(data) > MAX_TOTAL:
        raise Refused("workspace limit reached")
    target = _walk_no_symlinks(root, parts, False)
    if os.path.lexists(target) and not stat.S_ISREG(os.lstat(target).st_mode):
        raise Refused("target is not a regular file")
    os.makedirs(os.path.dirname(target), exist_ok=True)
    _walk_no_symlinks(root, parts, False)  # re-check now that parents exist
    tmp = os.path.join(os.path.dirname(target), ".tmp-" + secrets.token_hex(8))  # hidden: never listed
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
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


def tool_view_image(root, path):
    """Return an image from the workspace as an MCP image content block (screenshot understanding)."""
    parts = _safe_rel(path, False)
    ext = os.path.splitext(parts[-1])[1].lower()
    if ext not in IMAGE_TYPES:
        raise Refused("not an image extension")
    target = _walk_no_symlinks(root, parts, True)
    fd = os.open(target, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as f:
        if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
            raise Refused("not a regular file")
        data = f.read(MAX_IMAGE + 1)
    mime, magic_ok = IMAGE_TYPES[ext]
    if len(data) > MAX_IMAGE:
        raise Refused("image too large")
    if not magic_ok(data):
        raise Refused("file content does not match image type")
    return {"__image__": True, "mime": mime, "data": base64.b64encode(data).decode("ascii"),
            "path": path, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def tool_list(root):
    res, skipped = [], 0
    raw = _regular_files(root, MAX_LIST + 1)
    capped = len(raw) >= MAX_LIST + 1  # more files exist than we will report
    for rel, size in raw:
        if any(p.startswith(".") for p in rel.split("/")):
            continue
        if len(res) >= MAX_LIST:
            return {"files": res, "truncated": True}
        p = os.path.join(root, rel)
        try:
            fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as f:
                st = os.fstat(f.fileno())
                if not stat.S_ISREG(st.st_mode):
                    continue
                if st.st_size > MAX_FILE:  # never report a hash of a partial file
                    res.append({"path": rel, "bytes": st.st_size, "oversize": True})
                    continue
                h = hashlib.sha256()
                data = f.read(MAX_FILE + 1)
                h.update(data)
                res.append({"path": rel, "bytes": len(data), "sha256": h.hexdigest()})
        except OSError:
            skipped += 1
    return {"files": res, "truncated": capped, "unreadable": skipped}


def _confined_cmd(root, argv, timeout):
    return [
        "systemd-run", "--user", "--scope", "-q", "-p", "MemoryMax=1500M", "-p", "MemorySwapMax=0",
        "-p", "CPUQuota=100%", "-p", "TasksMax=400",
        "timeout", "-k", "2", str(timeout),
        "bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv",
        "--ro-bind", "/usr", "/usr", "--symlink", "usr/bin", "/bin", "--symlink", "usr/lib", "/lib",
        "--symlink", "usr/lib64", "/lib64", "--proc", "/proc", "--dev", "/dev",
        "--size", str(64 * 1024 * 1024), "--tmpfs", "/tmp", "--dir", "/tmp/home", "--bind", root, "/work",
        "--setenv", "PATH", "/usr/bin:/bin", "--setenv", "HOME", "/tmp/home", "--chdir", "/work", "--",
    ] + argv


def _limit_child():
    resource.setrlimit(resource.RLIMIT_FSIZE, (EXEC_FSIZE, EXEC_FSIZE))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))


def tool_exec(root, argv, timeout=30):
    if (not isinstance(argv, list) or not argv or len(argv) > MAX_ARGV
            or any(not isinstance(a, str) or not a or "\0" in a or len(a) > 4096 for a in argv)):
        raise Refused("argv must be a non-empty list of strings")
    for a in argv:
        _text(a)
    if not isinstance(timeout, int) or isinstance(timeout, bool) or not 1 <= timeout <= MAX_TIMEOUT:
        raise Refused("timeout out of range")
    if not _within_quota(root):
        raise Refused("workspace over quota")
    # host-side process sees only what systemd-run --user needs; the sandbox itself clears env
    env = {"PATH": "/usr/bin:/bin"}
    for k in ("XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS"):
        if k in os.environ:
            env[k] = os.environ[k]
    # output goes to size-limited temp files (RLIMIT_FSIZE), never buffered in this process
    with tempfile.TemporaryFile() as fo, tempfile.TemporaryFile() as fe:
        p = subprocess.Popen(_confined_cmd(root, argv, timeout), env=env, stdin=subprocess.DEVNULL,
                             stdout=fo, stderr=fe, preexec_fn=_limit_child, start_new_session=True)
        try:
            code = p.wait(timeout=timeout + 10)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except OSError:
                pass
            p.wait()
            code = 124
        sizes = (os.fstat(fo.fileno()).st_size, os.fstat(fe.fileno()).st_size)
        fo.seek(0)
        fe.seek(0)
        out, err = fo.read(MAX_OUT), fe.read(MAX_OUT)
    return {"exit": code,
            "stdout": out.decode("utf-8", "replace"),
            "stderr": err.decode("utf-8", "replace"),
            "truncated": max(sizes) > MAX_OUT,
            "workspace_over_quota": not _within_quota(root)}


TOOLS = {
    "builder_write": ("Write a text file in the workspace (relative path, allow-listed extension).",
                      {"path": {"type": "string"}, "content": {"type": "string"}}, ["path", "content"]),
    "builder_read": ("Read a text file from the workspace.", {"path": {"type": "string"}}, ["path"]),
    "builder_list": ("List workspace files with sizes and sha256.", {}, []),
    "builder_view_image": ("View a PNG/JPEG/GIF/WEBP (max 2 MB) from the workspace as an image.",
                           {"path": {"type": "string"}}, ["path"]),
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
    if name == "builder_view_image":
        return tool_view_image(root, args.get("path"))
    if name == "builder_exec":
        return tool_exec(root, args.get("argv"), args.get("timeout", 30))
    raise Refused("unknown tool")


def _err(rid, code, msg):
    return {"jsonrpc": "2.0", "id": rid, "error": {"code": code, "message": msg}}


def handle(root, req):
    """Return a JSON-RPC response dict, or None for notifications. Never raises."""
    try:
        if not isinstance(req, dict) or req.get("jsonrpc") != "2.0" or not isinstance(req.get("method"), str):
            return _err(None, -32600, "invalid request")
        rid, method = req.get("id"), req["method"]
        if "id" not in req:
            return None
        if isinstance(rid, (dict, list, bool)):
            return _err(None, -32600, "invalid id")
        if method == "initialize":
            want = (req.get("params") or {}).get("protocolVersion") if isinstance(req.get("params"), dict) else None
            ver = want if want in SUPPORTED_PROTOCOLS else SUPPORTED_PROTOCOLS[0]
            res = {"protocolVersion": ver, "capabilities": {"tools": {}},
                   "serverInfo": {"name": "builder-exec-prototype", "version": "0.2"}}
        elif method == "ping":
            res = {}
        elif method == "tools/list":
            res = {"tools": [{"name": n, "description": d,
                              "inputSchema": {"type": "object", "properties": pr, "required": rq}}
                             for n, (d, pr, rq) in TOOLS.items()]}
        elif method == "tools/call":
            params = req.get("params")
            try:
                if not isinstance(params, dict):
                    raise Refused("params must be an object")
                args = params.get("arguments") or {}
                if not isinstance(args, dict):
                    raise Refused("arguments must be an object")
                out = call_tool(root, params.get("name"), args)
                if isinstance(out, dict) and out.get("__image__"):
                    meta = {k: out[k] for k in ("path", "bytes", "sha256")}
                    res = {"content": [{"type": "image", "data": out["data"], "mimeType": out["mime"]},
                                       {"type": "text", "text": json.dumps(meta)}], "isError": False}
                else:
                    res = {"content": [{"type": "text", "text": json.dumps(out)}], "isError": False}
            except Refused as e:
                res = {"content": [{"type": "text", "text": "refused: %s" % e}], "isError": True}
            except OSError as e:
                res = {"content": [{"type": "text", "text": "io error: %s" % type(e).__name__}], "isError": True}
        else:
            return _err(rid, -32601, "method not found")
        return {"jsonrpc": "2.0", "id": rid, "result": res}
    except Exception as e:  # last resort: a bad request must never kill the server
        return _err(None, -32603, "internal error: %s" % type(e).__name__)


def main(argv):
    if len(argv) != 2 or not os.path.isdir(argv[1]) or os.path.islink(argv[1]):
        sys.stderr.write("usage: builder_exec.py WORKSPACE_DIR (real directory)\n")
        return 2
    root = os.path.realpath(argv[1])
    stdin = sys.stdin.buffer
    while True:
        raw = stdin.readline(MAX_LINE + 1)
        if not raw:
            return 0
        if len(raw) > MAX_LINE and not raw.endswith(b"\n"):
            while True:  # drain the oversized line
                rest = stdin.readline(MAX_LINE)
                if not rest or rest.endswith(b"\n"):
                    break
            resp = _err(None, -32600, "line too long")
        else:
            line = raw.strip()
            if not line:
                continue
            try:
                resp = handle(root, json.loads(line.decode("utf-8", "replace")))
            except (ValueError, RecursionError):
                resp = _err(None, -32700, "parse error")
        if resp is not None:
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    sys.exit(main(sys.argv))
