"""Validation tests for placement contracts: no external services or LLM required."""
import copy
import json
import unittest

from outer_loop.intelligence.dependency_placement import (
    DEFAULT_MANIFEST, preflight, validate_manifest,
)


class DependencyPlacementTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.manifest = json.loads(DEFAULT_MANIFEST.read_text(encoding="utf-8"))

    def test_seed_manifest_valid(self):
        self.assertEqual(validate_manifest(self.manifest), [])

    def test_reject_ubuntu_llm_skill(self):
        data = copy.deepcopy(self.manifest)
        data["capabilities"][0]["kind"] = "skill"
        self.assertTrue(any("Ubuntu" in e for e in validate_manifest(data)))

    def test_reject_duplicate_capability_and_missing_domain_ref(self):
        data = copy.deepcopy(self.manifest)
        data["capabilities"].append(copy.deepcopy(data["capabilities"][0]))
        data["domains"]["software_engineering"].append("nonexistent")
        errors = validate_manifest(data)
        self.assertTrue(any("duplicate capability" in e for e in errors))
        self.assertTrue(any("undeclared" in e for e in errors))

    def test_fail_closed_without_observation(self):
        r = preflight(self.manifest, "software_engineering", ["factory-mcp"], {})
        self.assertFalse(r["ready"])

    def test_wrong_execution_host_is_rejected(self):
        c = self.manifest["capabilities"][0]
        obs = {"observations": [dict(
            capability_id=c["id"], installation_host=c["installation_host"],
            execution_host="human_device", invocation_host=c["invocation_host"],
            readiness_probe=c["readiness_probe"], status="pass",
            evidence="real-test-001", verified_by="trusted-probe")]}
        r = preflight(self.manifest, "software_engineering", ["factory-mcp"], obs)
        self.assertFalse(r["ready"])
        self.assertTrue(any("execution_host" in e for e in r["errors"]))

    def test_valid_observation_record_accepted_as_attestation_only(self):
        c = self.manifest["capabilities"][0]
        obs = {"observations": [dict(
            capability_id=c["id"], installation_host=c["installation_host"],
            execution_host=c["execution_host"], invocation_host=c["invocation_host"],
            readiness_probe=c["readiness_probe"], status="pass",
            evidence="signed-log-reference-outside-this-fixture",
            verified_by="trusted-probe")]}
        r = preflight(self.manifest, "software_engineering", ["factory-mcp"], obs)
        self.assertTrue(r["ready"])
        self.assertIn("not their authenticity", r["warning"])

    def test_cannot_use_other_domain_dependency(self):
        r = preflight(self.manifest, "legal_policy_research", ["media-rendering"], {})
        self.assertFalse(r["ready"])

    def test_no_spec_kit_and_software_workflow_selection(self):
        ids = {c["id"]: c for c in self.manifest["capabilities"]}
        self.assertNotIn("spec-kit", ids)
        for domain, refs in self.manifest["domains"].items():
            self.assertNotIn("spec-kit", refs, domain)
        se = self.manifest["domains"]["software_engineering"]
        for cid in ("matt-pocock-skills", "bmad", "ecc"):
            self.assertIn(cid, se)
        self.assertTrue(ids["matt-pocock-skills"]["role"].startswith("primary-workflow"))
        self.assertTrue(ids["bmad"]["role"].startswith("primary-workflow"))
        self.assertIn("not-an-orchestrator", ids["ecc"]["role"])
        self.assertEqual(ids["figma"]["fallback"], "approved-html-prototype")
        self.assertEqual(ids["figma"]["role"], "optional-design-input")

    def test_optional_capabilities_are_not_required_by_preflight(self):
        obs = {"observations": [dict(
            capability_id="factory-mcp", installation_host="ubuntu_ai_device",
            execution_host="ubuntu_ai_device", invocation_host="claude_desktop",
            readiness_probe="authenticated-read-only-factory-status", status="pass",
            evidence="probe-log", verified_by="trusted-probe")]}
        r = preflight(self.manifest, "software_engineering", ["factory-mcp"], obs)
        self.assertTrue(r["ready"], r["errors"])
        r = preflight(self.manifest, "software_engineering", ["spec-kit"], obs)
        self.assertFalse(r["ready"])


if __name__ == "__main__":
    unittest.main()
