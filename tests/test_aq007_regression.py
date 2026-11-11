"""AQ-007 closeout regressions (dev tooling only).

1. Unfilled '{A2c1}' placeholder in a playbook brief must be caught.
2. Anchored label regex such as '^Email$' must match '<label><input> Email</label>' (leading source whitespace).
   Browser test; skipped unless AQ007_NODE, AQ007_NODE_PATH (dir containing playwright-core) and a Chrome binary exist.
"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools" / "aq007"))
from brief_lint import find_unfilled_placeholders  # noqa: E402

FIX = Path(__file__).resolve().parent / "fixtures" / "aq007"


def test_unfilled_placeholder_detected():
    assert find_unfilled_placeholders("Playbook to follow:\n{A2c1}\nReturn: path") == ["{A2c1}"]


def test_css_js_json_braces_not_flagged():
    text = 'a{color:red} function f(){return 1} {"k": 1} {x: 1} {}'
    assert find_unfilled_placeholders(text) == []


def test_filled_brief_clean():
    assert find_unfilled_placeholders("Playbook to follow:\n1. Always label inputs.\n") == []


def _browser_env():
    node = os.environ.get("AQ007_NODE") or shutil.which("node")
    npath = os.environ.get("AQ007_NODE_PATH")
    chrome = os.environ.get("CHROME", "/usr/bin/google-chrome")
    if not (node and npath and Path(npath, "playwright-core").is_dir() and Path(chrome).exists()):
        pytest.skip("needs node, AQ007_NODE_PATH with playwright-core, and Chrome")
    return node, npath, chrome


def test_anchored_label_matches_leading_whitespace_label():
    node, npath, chrome = _browser_env()
    with tempfile.TemporaryDirectory() as d:
        d = Path(d)
        page = d / "FX_A0_r1.html"
        shutil.copy(FIX / "label_leading_space.html", page)
        (d / "manifest.json").write_text(json.dumps({"artifacts": [{"id": "FX_A0_r1", "path": str(page)}]}))
        (d / "map.json").write_text(json.dumps({"FX_A0_r1": "FX"}))
        env = dict(os.environ, NODE_PATH=npath, CHROME=chrome)
        subprocess.run(
            [node, str(ROOT / "tools/aq007/behavior7.js"), "--manifest", str(d / "manifest.json"),
             "--tasks", str(FIX / "label_tasks.json"), "--map", str(d / "map.json"), "--out", str(d / "out.json")],
            check=True, env=env, timeout=120, capture_output=True)
        checks = json.loads((d / "out.json").read_text())["FX_A0_r1"]["checks"]
        assert {k: v["ok"] for k, v in checks.items()} == {"initial": True, "enable": True}, checks
