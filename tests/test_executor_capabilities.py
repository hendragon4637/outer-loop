"""Capability catalog, sandbox probe and opt-in toolchain mounts (no Claude model calls)."""
import json
import subprocess
from pathlib import Path

import pytest

from outer_loop import executor_capabilities as cap


def test_profiles_have_explicit_required_optional_tools():
    assert {"core", "web", "desktop", "data", "native", "creative", "ai_data",
            "quality", "artifacts", "containers"} <= set(cap.PROFILES)
    for entry in cap.PROFILES.values():
        assert entry["required"]
        assert isinstance(entry["optional"], tuple)


def test_profiles_reject_unknown_and_empty():
    assert cap.selected_profiles("web,web,core") == ("web", "core")
    assert cap.selected_profiles("") == tuple(cap.PROFILES)
    with pytest.raises(ValueError, match="unknown"):
        cap.selected_profiles("web,root-access")
    with pytest.raises(ValueError, match="at least one"):
        cap.selected_profiles([])


def test_summary_does_not_confuse_presence_with_functionality():
    names = ("web", "desktop")
    commands = {b: "/usr/bin/" + b for n in names for group in cap.PROFILES[n].values() for b in group}
    commands["Xvfb"] = None
    result = cap.summarize({"tools": commands}, names)
    assert result["web"]["presence"] == "PRESENT"
    assert result["desktop"]["presence"] == "MISSING_TOOLS"
    assert all(v["functional_test"] == "NOT_RUN" for v in result.values())


def test_probe_script_is_structured_and_excludes_host_secrets():
    script = cap.probe_script(("core", "web"))
    result = subprocess.run(["python3", "-c", script], capture_output=True, text=True, check=True)
    data = json.loads(result.stdout)
    assert "python3" in data["tools"]
    assert "mcpServers" not in result.stdout
    assert "sensitive_visible" in data


def test_toolchain_mounts_default_is_noop():
    assert cap.toolchain_mounts("") == ([], [])


def test_toolchain_mounts_readonly_and_ordered(tmp_path, monkeypatch):
    root = tmp_path / "executor-toolchains"
    (root / "web" / "bin").mkdir(parents=True)
    (root / "core").mkdir()
    monkeypatch.setattr(cap, "TOOLCHAIN_ROOT", root)
    mounts, paths = cap.toolchain_mounts("core,web", root=root)
    assert mounts == ["--ro-bind", str(root / "core"), str(root / "core"),
                      "--ro-bind", str(root / "web"), str(root / "web")]
    assert paths == [str(root / "web" / "bin")]
    assert "--bind" not in mounts


def test_toolchain_mounts_fail_closed_on_symlink_and_unknown(tmp_path, monkeypatch):
    root = tmp_path / "executor-toolchains"
    root.mkdir()
    (root / "web").symlink_to(tmp_path, target_is_directory=True)
    monkeypatch.setattr(cap, "TOOLCHAIN_ROOT", root)
    with pytest.raises(ValueError, match="not installed"):
        cap.toolchain_mounts("web", root=root)
    with pytest.raises(ValueError, match="unknown"):
        cap.toolchain_mounts("privileged", root=root)
    with pytest.raises(ValueError, match="trusted"):
        cap.toolchain_mounts("web", root=tmp_path)


def test_no_automatic_privileged_mounts_or_mcp():
    mounts, _ = cap.toolchain_mounts("")
    assert mounts == []
    assert not any("docker.sock" in str(x) or ".claude.json" in str(x)
                   for x in cap.PROFILES.values())
