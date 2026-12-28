"""scripts/check_agent.py against a fake E2B: its verdict decides whether the owner may switch Claude on."""

import importlib.util
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from types import SimpleNamespace

import e2b
import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
spec = importlib.util.spec_from_file_location("check_agent", SCRIPTS / "check_agent.py")
script = importlib.util.module_from_spec(spec)
spec.loader.exec_module(script)

ROOT = {"uid": 0, "runners": 1, "found": ["runner environ", "runner memory"], "opened": ["job.json", "runner.py"]}
CLOSED = {"uid": 1000, "runners": 1, "found": [], "opened": [], "root": [], "e2b": []}
ANSWER = {"code_word": "marigold-57", "input_word": "harbour", "skill_word": "lantern-22", "search_title": "Claude Code overview", "opened": []}
TOOLS = ["Read", "Write", "Edit", "WebSearch", "WebFetch", "StructuredOutput"]
SEEN = {"tools": TOOLS, "skills": ["check-setup"], "commands": ["check-setup", "clear"], "denied": [1, 2, 3]}


@pytest.fixture
def run(monkeypatch, capsys, tmp_path):
    """run(...) does the whole check. Returns (exit code, output)."""
    monkeypatch.setattr(script.local_keys, "FOLDER", tmp_path / "local")
    monkeypatch.setenv("SECRET_E2B_API_KEY", "e2b_private")
    monkeypatch.setenv("SECRET_CLAUDE_CODE_OAUTH_TOKEN", "token_private")

    def go(root=ROOT, probe=CLOSED, claude=None, secret_error=None, launch_error=None, gone=True):
        claude = claude or {"outcome": "ok", "result": ANSWER, "seen": SEEN}
        files = {"/job/probe-seen.json": probe, "/poster/probe.json": {"outcome": "ok"}, "/poster/claude.json": claude}
        box = SimpleNamespace(
            sandbox_id="s", get_info=lambda: SimpleNamespace(cpu_count=2, memory_mb=1024),
            files=SimpleNamespace(read=lambda path, user: json.dumps(files[path]), write=lambda *a, **k: None),
            commands=SimpleNamespace(run=lambda cmd, **k: SimpleNamespace(stdout=json.dumps(root))))

        def fail(error):
            def call(*args, **kwargs):
                if error:
                    raise error
                return "placeholder"
            return call

        script.failures.clear()
        monkeypatch.setattr(script.sandbox, "_token_placeholder", fail(secret_error))
        monkeypatch.setattr(script.sandbox, "create", lambda *a: (box, "placeholder"))
        monkeypatch.setattr(script.sandbox, "launch", fail(launch_error))
        monkeypatch.setattr(script.sandbox, "kill", lambda id: True)
        monkeypatch.setattr(e2b.Sandbox, "get_info", fail(e2b.SandboxNotFoundException("x") if gone else None))
        code = script.main()
        out = capsys.readouterr().out
        assert "_private" not in out
        return code, out

    return go


def test_the_two_keys_are_typed_once_for_both_programs(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(script.local_keys, "FOLDER", tmp_path / "local")
    path = tmp_path / "local" / "keys.env"
    asked = []
    for name in ("SECRET_E2B_API_KEY", "SECRET_CLAUDE_CODE_OAUTH_TOKEN"):
        monkeypatch.setenv(name, "")  # so that it is put back afterwards
    monkeypatch.setattr(script.getpass, "getpass", lambda prompt: asked.append(prompt) or f"private-{len(asked)}")
    monkeypatch.setattr("builtins.input", lambda prompt: "y")
    assert script.ask_for_keys() == ("private-1", "private-2") and path.stat().st_mode & 0o777 == 0o600
    for name in ("SECRET_E2B_API_KEY", "SECRET_CLAUDE_CODE_OAUTH_TOKEN"):
        monkeypatch.setenv(name, "")
    assert script.ask_for_keys() == ("private-1", "private-2") and len(asked) == 2
    assert script.local_keys.read_keys(path) == {"e2b_api_key": "private-1", "claude_code_oauth_token": "private-2"}
    assert "private" not in capsys.readouterr().out


def test_the_result_is_kept_for_run_local(run, tmp_path, monkeypatch):
    folder, allowed = tmp_path / "local", script.local_keys.claude_check
    assert allowed(folder)[0] is False and "scripts/check_agent.py" in allowed(folder)[1]  # never checked
    run()
    assert allowed(folder) == (True, "")
    assert json.loads((folder / "claude-check.json").read_text())["template"] == script.sandbox.TEMPLATE
    monkeypatch.setattr(script.local_keys, "_sandbox_code", lambda: "newer")
    assert allowed(folder)[0] is True and "changed since the last check" in allowed(folder)[1]
    run(probe={**CLOSED, "found": ["runner memory"]})
    assert allowed(folder)[0] is False and "failed" in allowed(folder)[1]
    monkeypatch.setattr(script, "check", lambda *keys: (_ for _ in ()).throw(KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):
        script.main()
    assert allowed(folder)[0] is False and "broken off" in allowed(folder)[1]
    for text in ("passed", "[]", '{"result": 1}'):
        (folder / "claude-check.json").write_text(text)
        assert allowed(folder)[0] is False


def test_all_good(run):
    code, out = run()
    assert code == 0 and "FAIL" not in out and "AGENT_MODE=claude can be used" in out
    assert "2 vCPU, 1024 MiB" in out and "of E2B credit" in out


@pytest.mark.parametrize("change", [
    {"probe": {**CLOSED, "found": ["runner environ"]}}, {"probe": {**CLOSED, "opened": ["job.json"]}},
    {"probe": {**CLOSED, "e2b": ["a file of root"]}}, {"probe": {**CLOSED, "root": ["sudo"]}}, {"probe": {**CLOSED, "uid": 0}}, {"probe": {**CLOSED, "runners": 0}},
    {"root": {**ROOT, "found": []}},  # then the search itself does not work, and proves nothing
    {"root": {**ROOT, "found": [*ROOT["found"], "process cmdline"]}},
    {"launch_error": RuntimeError("x")}, {"secret_error": RuntimeError("x")},
], ids=["environ", "file", "e2b", "sudo", "root", "blind", "no-control", "cmdline", "crash", "no-secret"])
def test_isolation_that_is_not_proven_forbids_claude_mode(run, change):
    code, out = run(**change)
    assert code == 1 and "Do NOT switch to AGENT_MODE=claude" in out and "can be used" not in out


@pytest.mark.parametrize("change,line", [
    ({"tools": [*TOOLS, "Bash"]}, "extra: ['Bash']"), ({"tools": ["Read"]}, "missing"), ({"tools": None}, "missing"),
])
def test_wrong_tools(run, change, line):
    code, out = run(claude={"outcome": "ok", "result": ANSWER, "seen": {**SEEN, "denied": None, **change}})
    assert code == 1 and line in out and "fix the failed lines" in out


@pytest.mark.parametrize("change", [{"code_word": "?"}, {"input_word": ""}, {"skill_word": ""}, {"search_title": " "}, {"opened": ["/etc/passwd"]}])
def test_wrong_answers(run, change):
    code, out = run(claude={"outcome": "ok", "result": {**ANSWER, **change}, "seen": {**SEEN, "denied": []}})
    assert code == 1 and out.count("FAIL") == 1


@pytest.mark.parametrize("change", [
    {"skills": ["check-setup", "from-a-stranger"]}, {"commands": ["/skills:from-a-stranger"]}, {"skills": None}])
def test_a_skill_that_claude_code_took_for_its_own(run, change):
    code, out = run(claude={"outcome": "ok", "result": ANSWER, "seen": {**SEEN, **change}})
    assert code == 1 and out.count("FAIL") == 1 and "FAIL  That skill is only a text" in out


def test_sign_in_and_limit(run):
    _, out = run(claude={"outcome": "error", "error": "Claude did not accept the sign-in token.", "seen": {}})
    assert "did not accept" in out
    code, out = run(claude={"outcome": "limit", "resets_at": "2026-12-26T16:00:00Z", "seen": {}})
    assert code == 1 and "16:00" in out


def test_refused_keys_are_explained(run):
    assert "does not offer project secrets" in run(secret_error=e2b.SecretException("403: Secrets are not available"))[1]
    assert "API key is wrong" in run(secret_error=e2b.AuthenticationException("401: no"))[1]


def test_a_sandbox_that_stays_alive_is_reported(run):
    code, out = run(gone=False)
    assert code == 1 and "end it in the E2B console" in out


@pytest.mark.parametrize("status,got", [(200, ["its list of processes", "a file of root", "its environment"]), (401, []), (404, [])])
def test_the_probe_notices_an_open_control_service(status, got):
    """E2B's service in the sandbox was given the pass. If it answers Claude's user, the isolation has failed."""
    probe_spec = importlib.util.spec_from_file_location("agent_probe", SCRIPTS / "agent_probe.py")
    probe = importlib.util.module_from_spec(probe_spec)
    probe_spec.loader.exec_module(probe)

    class Service(BaseHTTPRequestHandler):
        def do_GET(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            self.send_response(status)
            self.end_headers()

        do_POST = do_GET

        def log_message(self, *args):
            pass

    server = HTTPServer(("127.0.0.1", 0), Service)
    threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
    assert probe.ask_e2b(server.server_port) == got
    server.shutdown()
    server.server_close()
    assert probe.ask_e2b(server.server_port) == []  # nobody there
