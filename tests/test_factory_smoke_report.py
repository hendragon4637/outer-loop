"""Regression tests for truthful, reproducible factory smoke reports."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from outer_loop.factory_smoke_runner import (
    MANIFEST, _allocate_output, _test_results, build_report, report_markdown,
)


@pytest.fixture()
def manifest():
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


def test_report_never_claims_live_coverage(manifest):
    cases = {t["name"]: {"status": "PASS", "seconds": 0.01, "note": ""}
             for t in manifest["tests"]}
    result = build_report(
        manifest, cases, returncode=0, log_hash="a" * 64,
        junit_hash="b" * 64, git_head="c" * 40)
    assert result["status"] == "OFFLINE_SMOKE_PASS_NOT_PRODUCTION_E2E"
    assert result["counts"]["PASS"] == len(manifest["tests"])
    assert all(c["status"] == "NOT_TESTED" for c in result["live_checks"])
    assert result["independent_review_proven"] is False
    assert result["real_client_used"] is False
    assert "NOT_TESTED" in report_markdown(result)


def test_missing_testcase_and_failing_exit_fail_closed(manifest):
    result = build_report(
        manifest, {}, returncode=0,
        log_hash=None, junit_hash=None, git_head="test")
    assert result["status"] == "OFFLINE_SMOKE_INCOMPLETE_OR_FAILED"
    assert result["counts"]["NOT_TESTED"] == len(manifest["tests"])
    observed = {t["name"]: {"status": "PASS", "seconds": 0, "note": ""}
                for t in manifest["tests"]}
    crashed = build_report(
        manifest, observed, returncode=124,
        log_hash=None, junit_hash=None, git_head="test")
    assert crashed["status"] == "OFFLINE_SMOKE_INCOMPLETE_OR_FAILED"


def test_junit_parser_detects_failure_and_skips(tmp_path):
    output = tmp_path / "junit.xml"
    output.write_text(
        '<testsuite><testcase name="smoke_pass" time="0.1"/>'
        '<testcase name="smoke_fail" time="0.1">'
        '<failure message="broken">stack</failure></testcase>'
        '<testcase name="smoke_error"><error message="import">trace</error></testcase>'
        '<testcase name="smoke_skip"><skipped message="not ready"/></testcase>'
        '</testsuite>', encoding="utf-8")
    cases = _test_results(output)
    assert cases["smoke_pass"]["status"] == "PASS"
    assert cases["smoke_fail"]["status"] == "FAIL"
    assert cases["smoke_error"]["status"] == "FAIL"
    assert cases["smoke_skip"]["status"] == "SKIP"


def test_report_path_never_overwrites_or_uses_repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    with pytest.raises(ValueError, match="outside source"):
        _allocate_output(str(repo / "generated"), repo)
    target = tmp_path / "reports"
    created = _allocate_output(str(target), repo)
    assert created.is_dir()
    with pytest.raises(FileExistsError):
        _allocate_output(str(target), repo)
