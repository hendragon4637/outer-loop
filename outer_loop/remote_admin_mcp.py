"""Restricted Ubuntu provisioning MCP server, intended to run over SSH stdio.

It exposes named, fixed operations only. It deliberately has no shell,
path, package-name, URL, or arbitrary command arguments.
"""
from __future__ import annotations
import subprocess
from mcp.server.fastmcp import FastMCP

mcp = FastMCP("outer-loop-ubuntu-provisioner", instructions=(
    "Restricted provisioning controls for the configured Ubuntu AI host. "
    "Mutating actions install operating-system packages and require explicit "
    "human approval in the Claude Desktop tool confirmation flow. No general shell is exposed."
))

_ACTIONS = {
    "preflight": "preflight",
    "install_base": "install-base",
    "install_research_stack": "install-research-stack",
    "install_outer_loop_runtime": "install-outer-loop-runtime",
    "install_data_science_stack": "install-data-science-stack",
    "verify": "verify",
}


def _run(action: str) -> str:
    try:
        result = subprocess.run(
            ["sudo", "-n", "/usr/local/sbin/outer-loop-admin", action],
            capture_output=True, text=True, timeout=1800, check=False,
            stdin=subprocess.DEVNULL,
            env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C.UTF-8"},
        )
    except subprocess.TimeoutExpired:
        return f"Action {action!r} timed out. Check the Ubuntu host directly."
    output = (result.stdout + "\n" + result.stderr).strip()
    if result.returncode:
        return f"FAILED (exit {result.returncode})\n{output}"
    return f"SUCCEEDED\n{output}"


@mcp.tool()
def host_preflight() -> str:
    """Read-only: inspect Ubuntu version, CPU, RAM, disk, network and package state."""
    return _run(_ACTIONS["preflight"])


@mcp.tool()
def install_base_prerequisites() -> str:
    """MUTATING: install baseline Ubuntu packages (SSH, Git, Python venv, build tools, tmux, firewall/fail2ban)."""
    return _run(_ACTIONS["install_base"])


@mcp.tool()
def install_research_compute_stack() -> str:
    """MUTATING: install the optional R/scientific-computing OS dependencies. Does not download datasets or install domain apps."""
    return _run(_ACTIONS["install_research_stack"])


@mcp.tool()
def install_outer_loop_runtime() -> str:
    """MUTATING: install the staged Outer Loop repository into an isolated venv and create its unprivileged data directories. Does not configure secrets or enable services."""
    return _run(_ACTIONS["install_outer_loop_runtime"])


@mcp.tool()
def install_data_science_stack() -> str:
    """MUTATING: install the optional Python data-science stack into the Outer Loop virtualenv (JupyterLab, NumPy, pandas, Polars, SciPy, DuckDB, DVC, MLflow). Requires the Outer Loop runtime first."""
    return _run(_ACTIONS["install_data_science_stack"])


@mcp.tool()
def verify_host_setup() -> str:
    """Read-only: verify required binaries, services, resource headroom and provisioning status."""
    return _run(_ACTIONS["verify"])


def main() -> None:
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
