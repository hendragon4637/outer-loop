from outer_loop.raib_multi_retrieval_vnext import _distinct_ranked


def test_family_collapse_backfills_and_requires_pinned_bytes():
    def row(identity, digest, kind="legacy_reference"):
        return {"reference_id": identity, "sha256": digest, "record_type": kind}
    a = row("iris-csv", "a")
    b = row("iris-zip", "b", "vnext_package")
    alias = row("alias", "a")
    independent = row("different", "c")
    families = {("legacy_reference", "iris-csv", "a"): "iris",
                ("vnext_package", "iris-zip", "b"): "iris"}
    assert _distinct_ranked([a,b,alias,independent], 2, families) == [a,independent]
    modified = row("iris-zip", "changed", "vnext_package")
    assert _distinct_ranked([a,modified,independent], 2, families) == [a,modified]
