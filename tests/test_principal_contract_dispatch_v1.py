from outer_loop import principal_contract_vnext as pc


def test_contract_points_principal_at_the_canonical_dispatch_and_keeps_trust_boundaries_distinct():
    rule = pc.principal_contract()["canonical_dispatch"]
    for needle in ("principal_approved_dispatch_v1", "--check", "--enqueue", "launch.py", "CANONICAL_PRINCIPAL_DISPATCH_V1.md", "native Claude methodology", "BMAD playbook only when justified",
                   "NO_METHODOLOGY_RECEIPT", "mcp-ssh.sh", "authenticated HTTP MCP", "human Owner signature", "independent external reviewer", "grants no review, merge or promotion"):
        assert needle in rule, needle
