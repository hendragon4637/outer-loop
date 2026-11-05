from pathlib import Path
from unittest.mock import patch
import subprocess
import pytest
from outer_loop.openscience_desktop import OpenScienceDesktopClient, OpenScienceDesktopError


@pytest.fixture(autouse=True)
def _observe_mode(monkeypatch):
    # Adapter mechanics tests; strict-mode refusal is covered in tests/test_runtime_guardrails.py.
    monkeypatch.setenv("OUTER_LOOP_RUNTIME_GUARDS", "observe")


def test_send_uses_argv_and_wait_json():
    client = OpenScienceDesktopClient(executable="/usr/bin/osd")
    with patch("outer_loop.openscience_desktop.subprocess.run") as run:
        run.return_value = subprocess.CompletedProcess([], 0, '{"ok":true}', "")
        result = client.send_and_wait("sess-1", "analyze data; do not shell-escape")
    assert result.stdout == '{"ok":true}'
    assert list(run.call_args.args[0]) == ["/usr/bin/osd", "session", "send", "sess-1", "analyze data; do not shell-escape", "--wait", "--json"]
    assert run.call_args.kwargs["shell"] is False


def test_rejects_empty_prompt():
    client = OpenScienceDesktopClient(executable="osd")
    with pytest.raises(ValueError):
        client.send_and_wait("s", " ")


def test_nonzero_exit_is_not_success():
    client = OpenScienceDesktopClient(executable="osd")
    with patch("outer_loop.openscience_desktop.subprocess.run") as run:
        run.return_value = subprocess.CompletedProcess([], 3, "", "approval required")
        with pytest.raises(OpenScienceDesktopError, match="approval required"):
            client.list_files()
