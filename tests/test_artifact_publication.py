"""Contract-only tests; no external services, Docker or production data required."""
import copy
import pytest

from outer_loop.artifact_publication import (
    AuthoritySnapshot, ContractError, reconcile_deployment_handoff,
    validate_artifact, validate_deployment_handoff,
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
        "schema_version": 1, "action": "deploy", "artifact_id": "sample-app-v1",
        "artifact_sha256": "a" * 64,
        "deployment_approval_ref": "deploy-approval-123",
        "target": "sandbox-apps", "executor": "external-operator",
        "rollback_ref": "previous-release-123",
    }


def authorities(**changes):
    values = dict(
        canonical_digests=frozenset({"a" * 64}),
        fies_refs=frozenset({"run-123"}),
        artifact_approval_refs=frozenset({"approval-123"}),
        deployment_approval_refs=frozenset({"deploy-approval-123"}),
        artifact_approval_actor="artifact-reviewer",
        deployment_approval_actor="human-deployer",
    )
    values.update(changes)
    return AuthoritySnapshot(**values)


def test_schema_is_explicitly_unverified_and_reconciliation_verifies():
    assert validate_artifact(artifact())["authority_status"] == "unverified"
    assert validate_deployment_handoff(handoff(), artifact())["authorization_status"] == "unverified"
    result = reconcile_deployment_handoff(handoff(), artifact(), authorities())
    assert result["authorization_status"] == "verified"


@pytest.mark.parametrize("path,value", [
    (("schema_version",), True),
    (("source", "uri"), "file:///etc/passwd"),
    (("source", "uri"), "https://user:password@example.com/file"),
    (("source", "uri"), "https://example.com/file?token=secret"),
    (("source", "uri"), "s3://bucket/../secret"),
    (("source", "uri"), "s3://bucket/%2e%2e/secret"),
    (("source", "uri"), "s3://bucket/a%2fb"),
    (("source", "uri"), "https://example.com/space here"),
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
    {"schema_version": True}, {"action": "shell"}, {"artifact_id": "other"},
    {"artifact_sha256": "c" * 64}, {"deployment_approval_ref": None},
    {"target": "../host"}, {"executor": "arbitrary-shell"},
    {"rollback_ref": ""}, {"rollback_ref": "https://example.com/undo"},
])
def test_invalid_handoff_rejected(change):
    data = handoff()
    data.update(change)
    with pytest.raises(ContractError):
        validate_deployment_handoff(data, artifact())


def test_claim_strings_cannot_authorize_without_canonical_matches():
    variants = [
        authorities(canonical_digests=frozenset()),
        authorities(fies_refs=frozenset()),
        authorities(artifact_approval_refs=frozenset()),
        authorities(deployment_approval_refs=frozenset()),
        authorities(deployment_approval_actor="artifact-reviewer"),
    ]
    for snapshot in variants:
        with pytest.raises(ContractError):
            reconcile_deployment_handoff(handoff(), artifact(), snapshot)
    with pytest.raises(ContractError, match="snapshot"):
        reconcile_deployment_handoff(handoff(), artifact(), None)


def test_cannot_deploy_non_application_or_unapproved():
    for changes in ({"kind": "report"}, {"reuse_status": "reviewed"},
                    {"approval_ref": None}, {"fies_refs": []}):
        data = artifact()
        data.update(changes)
        with pytest.raises(ContractError):
            validate_deployment_handoff(handoff(), data)


def test_does_not_mutate_inputs_and_drops_nested_untrusted_fields():
    a, h = artifact(), handoff()
    a["source"]["shell_command"] = "rm -rf /"
    a["shell_command"] = "rm -rf /"
    h["shell_command"] = "rm -rf /"
    originals = copy.deepcopy((a, h))
    clean = validate_deployment_handoff(h, a)
    assert (a, h) == originals
    assert "shell_command" not in validate_artifact(a)["source"]
    assert "shell_command" not in clean
