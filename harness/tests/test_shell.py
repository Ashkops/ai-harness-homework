import os
import time

import pytest

from harness.shell import CouldNotRun, run


def test_builds_do_not_see_credentials(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "secret-value")
    code, output = run(["env"], tmp_path)
    assert code == 0
    assert "secret-value" not in output


def test_a_timeout_stops_everything_the_command_started(tmp_path):
    with pytest.raises(CouldNotRun, match="took longer"):
        run(["sh", "-c", "sleep 60 & echo $! > pid; wait"], tmp_path, timeout=1)
    time.sleep(0.2)
    state = f"/proc/{(tmp_path / 'pid').read_text().strip()}/stat"
    assert not os.path.exists(state) or open(state).read().split()[2] == "Z"


def test_a_missing_tool_is_not_the_proposals_fault(tmp_path):
    with pytest.raises(CouldNotRun, match="no-such-tool isn't installed"):
        run(["no-such-tool"], tmp_path)
