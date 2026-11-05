"""Contract-only tests; no external services, Docker or production data required."""
import copy

import pytest

from outer_loop.artifact_publication import (
    ContractError, validate_artifact, validate_deployment_handoff,
)


def artifact():
    digest = "a" * 64
    return {
        "schema_version": 1, "artifact_id": "sample-app-v1", "title": "Sample app",
        "kind": "application", "sha256": digest,
        "source": {"uri": "git+https://github.com/example/repo",
                   "git_commit": "b" * 40, "sha256": digest},
        "reuse_status": "approved", "license": "MIT",
        "fies_refs": ["run-123"], "derived_from": [],
        "approval_ref": "approval-123",
    }


def handoff():
    return {
        "schema_version": 1, "action": "deploy",
        "artifact_id": "sample-app-v1", "artifact_sha256": "a" * 64,
        "deployment_approval_ref": "deploy-approval-123", "target": "sandbox-apps",
        "executor": "external-operator", "rollback_ref": "previous-release-123",
    }


def test_artifact_and_handoff_valid():
    assert validate_artifact(artifact())["artifact_id"] == "sample-app-v1"
    assert validate_deployment_handoff(handoff(), artifact())["target"] == "sandbox-apps"


@pytest.mark.parametrize("path,value", [
    (("source", "uri"), "file:///etc/passwd"),
    (("source", "uri"), "https://user:password@example.com/file"),
    (("source", "uri"), "https://example.com/file?token=secret"),
    (("source", "uri"), "s3://bucket/../secret"),
    (("source", "git_commit"), "branch-main"),
    (("source", "sha256"), "0" * 64),
    (("reuse_status",), "trusted"),
    (("sha256",), "NOT-A-DIGEST"),
    (("artifact_id",), "../../outside"),
])
def test_invalid_artifact_rejected(path, value):
    data = artifact()
    target = data
    for key in path[:-1]:
        target = target[key]
    target[path[-1]] = value
    with pytest.raises(ContractError):
        validate_artifact(data)


@pytest.mark.parametrize("change", [
    {"action": "shell"},
    {"artifact_id": "other"},
    {"artifact_sha256": "c" * 64},
    {"deployment_approval_ref": None},
    {"target": "../host"},
    {"executor": "arbitrary-shell"},
    {"rollback_ref": ""},
])
def test_invalid_handoff_rejected(change):
    data = handoff()
    data.update(change)
    with pytest.raises(ContractError):
        validate_deployment_handoff(data, artifact())


def test_cannot_deploy_non_application_or_unapproved():
    for changes in ({"kind": "report"}, {"reuse_status": "reviewed"},
                    {"approval_ref": None}, {"fies_refs": []}):
        data = artifact()
        data.update(changes)
        with pytest.raises(ContractError):
            validate_deployment_handoff(handoff(), data)


def test_does_not_mutate_inputs():
    a, h = artifact(), handoff()
    originals = copy.deepcopy((a, h))
    validate_deployment_handoff(h, a)
    assert (a, h) == originals


def test_extra_untrusted_fields_are_dropped():
    a, h = artifact(), handoff()
    a["shell_command"] = "rm -rf /"
    h["shell_command"] = "rm -rf /"
    assert "shell_command" not in validate_artifact(a)
    assert "shell_command" not in validate_deployment_handoff(h, a)
