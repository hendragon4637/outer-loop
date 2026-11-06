import hashlib
import json
import os
import subprocess
import time
from pathlib import Path

import pytest
from outer_loop import capability_infrastructure as c


def project(tmp_path):
    root = tmp_path / "workspace" / "demo"
    root.mkdir(parents=True)
    (root / "input.txt").write_text("hello")
    return root


def live():
    return Path("/usr/bin/bwrap").is_file() and Path(f"/run/user/{os.getuid()}/bus").exists() and (c.PREFIX / "venv/bin/python").exists()


def test_registry():
    data = c.load_registry()
    assert len(data["capabilities"]) >= 10
    assert all(x["invocation_host"] == "claude_desktop" for x in data["capabilities"])


def test_escape_and_symlink_escape(tmp_path):
    root = project(tmp_path)
    (tmp_path / "secret").write_text("x")
    with pytest.raises(c.CapabilityError, match="outside"):
        c._safe(tmp_path, "demo", "../secret")
    (root / "escape").symlink_to(tmp_path / "secret")
    with pytest.raises(c.CapabilityError, match="outside"):
        c._safe(tmp_path, "demo", "escape")


def test_malformed_inputs_fail_closed(tmp_path):
    project(tmp_path)
    with pytest.raises(c.CapabilityError, match="allowlisted"):
        c.execute(tmp_path, "demo", "semgrep-ce", "install", ".")
    with pytest.raises(c.CapabilityError, match="object"):
        c.execute(tmp_path, "demo", "local-bm25", "retrieve", ".", "bad")


def test_lineage_and_tamper_detection(tmp_path):
    project(tmp_path)
    artifact = c.register_artifact(tmp_path, "demo", b"x", kind="report", source_refs=["git:a"], producer="test")
    digest = hashlib.sha256(b"x").hexdigest()
    assert artifact["artifact_sha256"] == digest
    assert c.lineage(tmp_path, digest)["fies_events"]
    blob = tmp_path / ".rails/capabilities/blobs" / digest[:2] / digest
    blob.write_bytes(b"tampered")
    with pytest.raises(c.CapabilityError, match="integrity"):
        c.lineage(tmp_path, digest)


def test_atomic_write_removes_temporary_on_failure(tmp_path, monkeypatch):
    target = tmp_path / "artifact"
    monkeypatch.setattr(c.os, "replace", lambda *_: (_ for _ in ()).throw(OSError("synthetic")))
    with pytest.raises(OSError, match="synthetic"):
        c._atomic_write(target, b"payload")
    assert list(tmp_path.iterdir()) == []


def test_deployed_command_has_real_limits_and_mount_boundary(tmp_path):
    source = project(tmp_path) / "input.txt"
    sandbox = c._bwrap_command(source, ["local-bm25", "retrieve", str(source), "{}"])
    text = " ".join(c._limited_command(sandbox, 96, 7))
    for required in ("MemoryMax=96M", "MemorySwapMax=0", "CPUQuota=100%", "TasksMax=64",
                     "RuntimeMaxSec=7s", "--unshare-net", "--unshare-pid", "--clearenv", "--ro-bind"):
        assert required in text
    assert str(source.resolve()) in sandbox

    ca_bundle = Path("/etc/ssl/certs/ca-certificates.crt")
    if ca_bundle.is_file():
        index = sandbox.index(str(ca_bundle))
        assert sandbox[index - 1:index + 2] == [
            "--ro-bind", str(ca_bundle), str(ca_bundle)
        ]
        etc_mounts = [sandbox[i + 1] for i, item in enumerate(sandbox[:-2])
                      if item == "--ro-bind" and sandbox[i + 1].startswith("/etc")]
        assert etc_mounts == [str(ca_bundle)]
    assert "--unshare-net" in sandbox


def test_ca_bundle_symlink_and_writable_file_fail_closed(tmp_path, monkeypatch):
    target = tmp_path / "bundle"
    target.write_text("public certificates")
    link = tmp_path / "bundle-link"
    link.symlink_to(target)
    monkeypatch.setattr(c, "CA_BUNDLE", link)
    with pytest.raises(c.CapabilityError, match="unsafe host CA bundle"):
        c._trusted_ca_bundle()

    target.chmod(0o666)
    monkeypatch.setattr(c, "CA_BUNDLE", target)
    with pytest.raises(c.CapabilityError, match="unsafe host CA bundle"):
        c._trusted_ca_bundle()


@pytest.mark.skipif(not live(), reason="live Bubblewrap/user systemd unavailable")
def test_live_mount_network_credential_and_write_containment(tmp_path, monkeypatch):
    source = project(tmp_path) / "input.txt"
    sentinel = tmp_path / "host-secret"
    sentinel.write_text("do-not-read")
    worker = tmp_path / "containment_worker.py"
    worker.write_text("""import json, os, socket, sys
from pathlib import Path
source=Path(sys.argv[3]); sentinel=source.parents[3]/'host-secret'
ca=Path('/etc/ssl/certs/ca-certificates.crt')
result={'source':source.read_text(),'sentinel':sentinel.exists(),'credential':'TEST_SECRET' in os.environ,'ca':ca.is_file()}
try: (source.parent/'write-attempt').write_text('x'); result['write']=True
except OSError: result['write']=False
try: ca.write_text('x'); result['ca_write']=True
except OSError: result['ca_write']=False
try: socket.create_connection(('1.1.1.1',53),timeout=.5); result['network']=True
except OSError: result['network']=False
print(json.dumps(result))
""")
    monkeypatch.setattr(c, "WORKER", worker)
    monkeypatch.setenv("TEST_SECRET", "must-not-cross")
    proc = c._run_isolated(source, ["test", "test", str(source), "{}"], memory_mb=96, timeout=10)
    assert proc.returncode == 0, proc.stderr.decode()
    assert json.loads(proc.stdout) == {"source":"hello","sentinel":False,"credential":False,
                                      "ca":True,"write":False,"ca_write":False,"network":False}
    assert not (source.parent / "write-attempt").exists()


@pytest.mark.skipif(not live(), reason="live Bubblewrap/user systemd unavailable")
def test_live_memory_limit_is_enforced(tmp_path, monkeypatch):
    source = project(tmp_path) / "input.txt"
    worker = tmp_path / "memory_worker.py"
    worker.write_text("x = bytearray(256 * 1024 * 1024); print(len(x))\n")
    monkeypatch.setattr(c, "WORKER", worker)
    proc = c._run_isolated(source, ["x", "x", str(source), "{}"], memory_mb=96, timeout=15)
    assert proc.returncode != 0
    assert proc.stdout.strip() != b"268435456"


@pytest.mark.skipif(not live(), reason="live Bubblewrap/user systemd unavailable")
def test_live_execution_timeout_is_enforced(tmp_path, monkeypatch):
    source = project(tmp_path) / "input.txt"
    worker = tmp_path / "sleep_worker.py"
    worker.write_text("import time; time.sleep(20)\n")
    monkeypatch.setattr(c, "WORKER", worker)
    started = time.monotonic()
    proc = c._run_isolated(source, ["x", "x", str(source), "{}"], memory_mb=96, timeout=2)
    assert proc.returncode != 0
    assert time.monotonic() - started < 12


def test_openscad_temporary_file_cleanup_on_failure(tmp_path):
    source = tmp_path / "bad.scad"
    source.write_text("this is not valid openscad;")
    env = {"PATH":"/usr/bin:/bin","LANG":"C.UTF-8","TMPDIR":str(tmp_path),
           "FACTORY_CAPABILITY_PREFIX":str(c.PREFIX),"FACTORY_RULES":str(c.RULES)}
    proc = subprocess.run([str(c.PREFIX / "venv/bin/python"), str(c.WORKER), "openscad", "render", str(source), "{}"],
                          capture_output=True, env=env, timeout=60)
    assert proc.returncode != 0
    assert not list(tmp_path.glob("tmp*.stl"))
