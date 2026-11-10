#!/usr/bin/env python3
"""LE-B-001 quarantine ingestion: copy an UNTRUSTED Builder artifact into a clean directory.

Accepts only regular files (no symlinks, hardlinks, devices, fifos), allow-listed extensions,
size/count limits, safe relative names, valid UTF-8 text. Writes manifest.json with sha256.
Never executes or parses the artifact beyond reading bytes. Exit 0 ok, 2 rejected.
"""
import hashlib, json, os, stat, sys

ALLOWED = {".html", ".css", ".js", ".json", ".txt", ".svg", ".md"}
MAX_FILES, MAX_FILE, MAX_TOTAL, MAX_DEPTH = 32, 512 * 1024, 2 * 1024 * 1024, 4


class Reject(Exception):
    pass


def _safe_rel(rel):
    parts = rel.split(os.sep)
    if len(parts) > MAX_DEPTH or any(p in ("", ".", "..") or p.startswith(".") for p in parts):
        raise Reject(f"unsafe path: {rel!r}")
    if any(ord(c) < 32 or c in '\\:*?"<>|' for c in rel):
        raise Reject(f"unsafe characters in path: {rel!r}")
    if os.path.splitext(parts[-1])[1].lower() not in ALLOWED:
        raise Reject(f"extension not allowed: {rel!r}")


def ingest(src, dst):
    src = os.path.abspath(src)
    if os.path.islink(src) or not os.path.isdir(src):
        raise Reject("source must be a real directory")
    if os.path.exists(dst) and os.listdir(dst):
        raise Reject("destination must be empty")
    os.makedirs(dst, exist_ok=True)
    files, total = [], 0
    for root, dirs, names in os.walk(src, followlinks=False):
        for d in list(dirs):
            if os.path.islink(os.path.join(root, d)):
                raise Reject(f"symlinked directory: {d!r}")
        for n in names:
            p = os.path.join(root, n)
            rel = os.path.relpath(p, src)
            _safe_rel(rel)
            st = os.lstat(p)
            if not stat.S_ISREG(st.st_mode):
                raise Reject(f"not a regular file (symlink/device/fifo): {rel!r}")
            if st.st_nlink != 1:
                raise Reject(f"hardlinked file: {rel!r}")
            if st.st_size > MAX_FILE:
                raise Reject(f"file too large: {rel!r}")
            total += st.st_size
            files.append((rel, p))
    if not files or len(files) > MAX_FILES or total > MAX_TOTAL:
        raise Reject("file count or total size out of bounds")
    manifest = []
    for rel, p in sorted(files):
        fd = os.open(p, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as f:
            if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                raise Reject(f"changed while reading: {rel!r}")
            data = f.read(MAX_FILE + 1)
        if len(data) > MAX_FILE or b"\0" in data:
            raise Reject(f"binary or oversized: {rel!r}")
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            raise Reject(f"not utf-8: {rel!r}")
        out = os.path.join(dst, rel)
        os.makedirs(os.path.dirname(out), exist_ok=True)
        with open(out, "wb") as o:
            o.write(data)
        os.chmod(out, 0o444)
        manifest.append({"path": rel, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()})
    with open(os.path.join(os.path.dirname(os.path.abspath(dst)), os.path.basename(dst) + ".manifest.json"), "w") as m:
        json.dump({"files": manifest}, m, indent=1)
    return manifest


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("usage: quarantine_ingest.py SRC_DIR EMPTY_DST_DIR")
    try:
        mf = ingest(sys.argv[1], sys.argv[2])
    except Reject as e:
        print("REJECTED:", e)
        sys.exit(2)
    print(f"OK {len(mf)} files")
