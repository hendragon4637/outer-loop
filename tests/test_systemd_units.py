from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_worker_unit_pins_strict_runtime_and_zero_swap_limits():
    unit = (ROOT / "deploy/systemd/outer-loop-worker.service").read_text()
    for setting in (
        "Environment=OUTER_LOOP_RUNTIME_GUARDS=strict",
        "NoNewPrivileges=true",
        "MemoryMax=1G",
        "MemorySwapMax=0",
        "CPUQuota=200%",
        "TasksMax=256",
    ):
        assert setting in unit
