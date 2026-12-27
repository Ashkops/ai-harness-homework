"""The Claude agent with the real SDK, against a local stand-in for the API."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from harness.agent import LONGEST_TEXT, MODEL, AgentFailed, ClaudeAgent, SimulatedAgent, task
from harness.models import Finding, Proposal
from harness.pypi import PipProject
from harness.shell import CouldNotRun

pytest.importorskip("anthropic")

FORM = {"reason": "has the fix", "library": "lib", "version": "1.1", "edits": []}


def answer(text, stop_reason="end_turn") -> dict:
    return {
        "id": "msg_1", "type": "message", "role": "assistant", "model": MODEL, "stop_reason": stop_reason,
        "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1},
        "content": [{"type": "thinking", "thinking": "", "signature": "s"}, {"type": "text", "text": text}],
    }


@pytest.fixture
def api(monkeypatch):
    class Api(BaseHTTPRequestHandler):
        answers, requests = [], []

        def do_GET(self):
            self.send({"type": "model", "id": MODEL, "display_name": MODEL, "created_at": "2026-01-01T00:00:00Z"})

        def do_POST(self):
            self.requests.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send(self.answers.pop(0))

        def send(self, body):
            data = json.dumps(body).encode()
            self.send_response(200 if body["type"] != "error" else 400)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *arguments):
            pass

    with HTTPServer(("127.0.0.1", 0), Api) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        monkeypatch.setenv("ANTHROPIC_BASE_URL", f"http://127.0.0.1:{server.server_port}")
        monkeypatch.setenv("ANTHROPIC_API_KEY", "not-a-real-key")
        yield Api
        server.shutdown()


def test_a_retry_adds_the_reason_and_changes_nothing_else(api):
    api.answers[:] = [answer(json.dumps(FORM)), answer(json.dumps(FORM | {"version": "1.2"}))]
    propose = ClaudeAgent().start(None, "the task")
    assert propose(None) == Proposal("lib", "1.1", "has the fix")
    assert propose("it breaks a test").version == "1.2"

    first, second = api.requests
    assert first["messages"] == [{"role": "user", "content": "the task"}]
    assert second["messages"][0] == first["messages"][0]
    assert second["messages"][1] == {"role": "assistant", "content": answer(json.dumps(FORM))["content"]}
    assert "it breaks a test" in second["messages"][2]["content"]
    assert {k: v for k, v in first.items() if k != "messages"} == {k: v for k, v in second.items() if k != "messages"}


@pytest.mark.parametrize(
    "bad",
    [
        answer(json.dumps(FORM), "refusal"),
        answer(json.dumps(FORM), "max_tokens"),
        answer(json.dumps(FORM), "schema_enforcement_failed"),
        answer("Sure! Here's the fix."),
        answer('{"library": "lib"}'),
        {"type": "error", "error": {"type": "invalid_request_error", "message": "no"}},
    ],
)
def test_an_unusable_answer_is_never_a_proposal(api, bad):
    api.answers[:] = [bad]
    with pytest.raises(AgentFailed):
        ClaudeAgent().start(None, "the task")(None)


def test_stops_at_once_without_credentials(monkeypatch, tmp_path):
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_PROFILE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    with pytest.raises(SystemExit, match="Can't use Claude"):
        ClaudeAgent()


def test_claude_never_sees_passwords(api):
    api.answers[:] = [answer(json.dumps(FORM)), answer(json.dumps(FORM))]
    propose = ClaudeAgent().start(None, "--index-url https://me:pa55word@example.com/simple\nlib==1.0")
    propose(None)
    propose("can't reach https://t0ken@example.com/simple")
    sent = json.dumps(api.requests)
    assert "pa55word" not in sent and "t0ken" not in sent
    assert "--index-url https://***@example.com/simple\\nlib==1.0" in sent


def test_the_task_has_a_limited_size(tmp_path, monkeypatch):
    (tmp_path / "requirements.lock").write_text("lib==1.0\n")
    (tmp_path / "big.py").write_text("x" * LONGEST_TEXT)
    monkeypatch.setattr(PipProject, "newer_versions", lambda *arguments: ["1.1"])
    monkeypatch.setattr(PipProject, "files_using", lambda self, libraries: [tmp_path / "big.py"])
    finding = Finding("F-1", "CVE-1", "high", "worker", "lib", "1.0")
    text = task(finding, PipProject(tmp_path / "requirements.lock"), "1.0", CouldNotRun("no advisory"))
    assert "lib==1.0" in text and '<file path="big.py">' in text
    assert len(text) < 2000


def test_simulated_agent_has_no_answer_for_an_unknown_finding():
    finding = Finding("F-unknown", "CVE-1", "high", "worker", "lib", "1.0")
    assert SimulatedAgent().start(finding, "the task")(None).version is None
