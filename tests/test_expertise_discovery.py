"""Discovery metadata must never silently turn into executable dependencies."""
import copy
import json

import pytest

from outer_loop.expertise_discovery import CATALOG, assess_import, discover, load_catalog


def test_catalog_has_existing_twelve_domains():
    data = load_catalog()
    domains = {domain for source in data["sources"] for domain in source["domains"]}
    assert len(data["sources"]) >= 12
    assert {
        "software-engineering", "ui-ux-product-design", "data-science",
        "scientific-research", "business-strategy", "marketing-content",
        "finance-modelling", "education-training", "engineering-technical-design",
        "legal-policy-research", "operations-process-improvement",
        "multimedia-production",
    } <= domains


def test_no_candidate_claims_verified_or_installed():
    for source in load_catalog()["sources"]:
        assert source["status"] == "discovered"
        assert not assess_import(source)["ready"]
        assert source["revision"] is None
        assert source["invocation_command"] is None


def test_discovery_is_reference_only():
    choices = discover("software-engineering")
    assert choices and all(not choice["import_ready"] for choice in choices)
    assert all("url" in choice and "id" in choice for choice in choices)
    assert discover("unknown-domain") == []


def test_fail_closed_until_explicit_per_skill_checks():
    source = copy.deepcopy(next(s for s in load_catalog()["sources"] if s["id"] == "bmad"))
    assert not assess_import(source)["ready"]
    source.update(status="verified", license_verified=True, content_reviewed=True,
                  host_smoke_verified=True, revision="a" * 40,
                  skill_path="skills/bmad/SKILL.md", invocation_command="/bmad")
    assert assess_import(source)["ready"]
    for key, value in [
        ("revision", "main"), ("skill_path", "../../SKILL.md"),
        ("invocation_command", ""), ("license_verified", False),
        ("content_reviewed", False), ("host_smoke_verified", False),
        ("status", "discovered"),
    ]:
        altered = dict(source, **{key: value})
        assert not assess_import(altered)["ready"]


def test_spec_or_directory_never_becomes_executable():
    candidate = next(s for s in load_catalog()["sources"] if s["kind"] == "discovery_index").copy()
    candidate.update(status="verified", license_verified=True, content_reviewed=True,
                     host_smoke_verified=True, revision="a"*40,
                     skill_path="skills/example/SKILL.md", invocation_command="/example")
    assert "index_or_spec_not_an_installable_skill" in assess_import(candidate)["reasons"]


@pytest.mark.parametrize("mutate", [
    lambda d: d.update(policy="auto_install"),
    lambda d: d["sources"].append(d["sources"][0]),
    lambda d: d["sources"][0].update(url="http://example.com/skill"),
    lambda d: d["sources"][0].update(license_verified="yes"),
])
def test_invalid_catalog_denied(tmp_path, mutate):
    data = load_catalog()
    mutate(data)
    filename = tmp_path / "catalog.json"
    filename.write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError):
        load_catalog(filename)


def test_catalog_is_packaged_as_repo_data():
    assert CATALOG.is_file()
