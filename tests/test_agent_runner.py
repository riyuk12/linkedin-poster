"""The runner with a fake Claude: a real child process that plays Claude Code's stream of JSON lines."""

import getpass
import importlib.util
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
RUNNER = ROOT / "src/poster/agent/runner.py"
SETTINGS = json.loads((ROOT / "src/poster/agent/settings.json").read_text())
PASS = "P" * 43
PLACEHOLDER = "${e2b.secrets.v2.fake}"
RUN = "20261226100000-abcdef"

spec = importlib.util.spec_from_file_location("agent_runner", RUNNER)
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)

INIT = {"type": "system", "subtype": "init", "tools": ["Read"], "session_id": "s"}
OK = {"type": "result", "subtype": "success", "is_error": False, "num_turns": 3, "result": "done",
      "structured_output": {"text": "Grüße 👋"}, "permission_denials": []}
LIMIT = {"type": "result", "subtype": "success", "is_error": True, "api_error_status": 429,
         "result": "You've hit your session limit · resets 3:45pm"}
NOTHING = {"queries": [], "pages": []}
REJECTED = {"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "resetsAt": 1798300800}}


class Api:
    """Our API as the runner sees it: records calls and answers with the given status codes, then 202."""

    def __init__(self):
        api, self.calls, self.answers = self, [], []

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = self.rfile.read(int(self.headers["Content-Length"]))
                api.calls.append((self.path, self.headers["Authorization"], body))
                status = api.answers.pop(0) if api.answers else 202
                self.send_response(status)
                if status == 302:
                    self.send_header("Location", "/elsewhere")
                self.end_headers()

            do_GET = do_POST

            def log_message(self, *args):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_port}/api/agent/result"

    def sent(self):
        assert len(self.calls) == 1
        return json.loads(self.calls[0][2])


@pytest.fixture
def api():
    api = Api()
    yield api
    api.server.shutdown()
    api.server.server_close()


@pytest.fixture
def play(tmp_path, monkeypatch, api):
    """play(lines, code) runs the whole runner with a Claude that prints `lines` and then runs `code`."""
    for name in ("own", "job"):
        (tmp_path / name).mkdir()
    # Changing user needs root; test_claude_cannot_reach_the_pass covers it on Linux.
    monkeypatch.setattr(runner, "as_agent", lambda job: {})
    monkeypatch.setattr(runner.os, "chown", lambda *a: None)
    monkeypatch.setattr(runner, "RETRY_PAUSES", (0, 0, 0))

    def go(lines=(), code="", **extra):
        claude = tmp_path / "claude"
        shown = "".join((line if isinstance(line, str) else json.dumps(line)) + "\n" for line in lines)
        claude.write_text(f"#!{sys.executable}\nimport json, os, sys, time\n"
                          f"sys.stdout.write({shown!r}); sys.stdout.flush()\n{code}\n")
        claude.chmod(0o755)
        job = {
            "run_id": RUN, "result_url": api.url, "skill": "write-post", "model": "sonnet", "minutes": 1,
            "max_turns": 9, "max_searches": 5, "schema": {"type": "object"}, "settings": SETTINGS,
            "claude": str(claude), "path": "/usr/bin:/bin", "user": getpass.getuser(),
            "folder": str(tmp_path / "job"), "home": str(tmp_path / "home"), "token_placeholder": PLACEHOLDER, **extra,
        }
        (tmp_path / "own/job.json").write_text(json.dumps(job))
        monkeypatch.setenv("POSTER_PASS", PASS)
        runner.main(str(tmp_path / "own/job.json"))
        return tmp_path

    return go


# --- what can happen to a run ---


def test_success(play, api):
    folder = play([INIT, "not json", OK])
    path, authorization, body = api.calls[0]
    assert (path, authorization) == ("/api/agent/result", f"Bearer {PASS}")
    assert json.loads(body) == {"run_id": RUN, "outcome": "ok", "result": {"text": "Grüße 👋"}, "notes": "", "research": NOTHING}
    assert "Grüße 👋".encode() in body  # sent as it is, because the API's limit counts bytes
    assert (folder / "own").stat().st_mode & 0o777 == 0o700


def test_usage_limit_sends_the_reset_time_and_the_notes(play, api, tmp_path):
    play([INIT, REJECTED, LIMIT], "open('notes.md', 'w').write('fact one')")
    assert api.sent() == {"run_id": RUN, "outcome": "limit", "resets_at": "2026-12-26T16:00:00Z", "notes": "fact one", "research": NOTHING}


@pytest.mark.parametrize("lines", [
    [LIMIT],
    [{**LIMIT, "api_error_status": None}],
    [{**LIMIT, "api_error_status": None, "result": ""}, {"type": "assistant", "error": "rate_limit"}],
    [REJECTED],
    [{**LIMIT, "result": "You've hit your monthly spend limit", "api_error_status": 400}],
])
def test_every_form_of_the_limit(play, api, lines):
    play(lines, "sys.exit(1)")
    sent = api.sent()
    assert sent["outcome"] == "limit" and sent["notes"] == ""


def test_a_limit_warning_does_not_spoil_a_good_answer(play, api):
    play([REJECTED, OK])
    assert api.sent()["outcome"] == "ok"


def test_crash(play, api):
    play([INIT], "print('boom: unknown option', file=sys.stderr); sys.exit(3)")
    sent = api.sent()
    assert sent["outcome"] == "error" and "exit code 3" in sent["error"] and "unknown option" in sent["error"]


def test_killed_claude(play, api):
    play([INIT], "os.kill(os.getpid(), 9)")
    assert "exit code -9" in api.sent()["error"]


def test_missing_claude(play, api):
    play(claude="/nowhere/claude")
    assert api.sent() == {"run_id": RUN, "outcome": "error", "error": "The sandbox runner failed (FileNotFoundError).",
                          "notes": "", "research": NOTHING}


def test_timeout_ends_claude_and_what_it_started(play, api, monkeypatch, tmp_path):
    started, start = tmp_path / "job/child", time.monotonic()

    class TimeIsUp(subprocess.Popen):
        """The minute is over as soon as Claude has begun, however slow this computer is."""
        def wait(self, timeout=None):
            if timeout == 60:
                while not (started.exists() and started.read_text()):
                    assert time.monotonic() - start < 30
                    time.sleep(0.01)
                raise subprocess.TimeoutExpired("claude", timeout)
            return super().wait(timeout)

    monkeypatch.setattr(runner.subprocess, "Popen", TimeIsUp)
    play([INIT], "import subprocess\nopen('notes.md', 'w').write('half read')\n"
         "child = subprocess.Popen(['sleep', '60'])\nopen('child', 'w').write(str(child.pid))\ntime.sleep(60)", minutes=1)
    assert time.monotonic() - start < 50  # nobody waited for its end
    assert "did not finish within" in api.sent()["error"] and api.sent()["notes"] == "half read"
    time.sleep(0.1)
    child = (tmp_path / "job/child").read_text()
    assert subprocess.run(["ps", "-o", "stat=", "-p", child], capture_output=True, text=True).stdout.strip()[:1] in ("", "Z")


@pytest.mark.parametrize("last,part", [
    ("{broken", "stopped without an answer"),
    ("[1, 2]", "stopped without an answer"),
    ("[" * 100_000, "stopped without an answer"),
    ({**OK, "structured_output": None}, "expected form"),
    ({**OK, "structured_output": ["a list"]}, "expected form"),
    ({"type": "result", "subtype": "error_max_structured_output_retries", "is_error": True}, "expected form"),
    ({"type": "result", "subtype": "error_max_turns", "is_error": True}, "all its steps"),
    ({"type": "result", "subtype": "success", "is_error": True, "api_error_status": 401}, "setup-token"),
    ({"type": "result", "subtype": "success", "is_error": True, "api_error_status": 529}, "HTTP 529"),
    ({"type": "result", "subtype": 5, "is_error": "x", "structured_output": 1}, "stopped without an answer"),
], ids=["broken", "list", "deep", "no-output", "list-output", "bad-form", "turns", "sign-in", "server", "odd-types"])
def test_malformed_and_failed_answers(play, api, last, part):
    play([INIT, last])
    sent = api.sent()
    assert sent["outcome"] == "error" and part in sent["error"]


def test_a_page_cannot_fake_a_limit(play, api):
    play([{**OK, "structured_output": None, "result": "You've hit your session limit"}])
    assert api.sent()["outcome"] == "error"


# --- what was searched and read, from the stream and not from Claude's words ---


def use(id, name, **given):
    return {"type": "assistant", "message": {"role": "assistant", "content": [
        {"type": "text", "text": "I searched for secrets"}, {"type": "tool_use", "id": id, "name": name, "input": given}]}}


def came(id, error=False, **result):
    return {"type": "user", "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": id, "content": "text for the model", "is_error": error}]}, "tool_use_result": result or "Error: no"}


def hits(*links):
    return ["Some text", {"tool_use_id": "s", "content": [{"title": title, "url": url} for url, title in links]}]


def test_searches_and_pages_are_taken_from_the_stream(play, api):
    play([INIT,
          use("1", "WebSearch", query="claude opus 5.6"), came("1", query="claude opus 5.6", results=hits(("https://a.com/x", "The title"))),
          use("2", "WebFetch", url="https://a.com/x", prompt="copy"), came("2", code=200, url="https://a.com/x", result="long page"),
          use("3", "WebFetch", url="https://moved.com/", prompt="p"), came("3", code=301, result="redirected"),
          use("4", "WebFetch", url="https://refused.com/", prompt="p"), came("4", error=True),
          use("5", "WebSearch", query="one too many"), came("5", error=True),
          use("6", "Read", file_path="/job/input.json"), came("6"),
          use("7", "WebSearch", query="claude opus 5.6"), came("7", results=[]),
          use("8", "WebFetch", url="https://cut-off.com/", prompt="p"), LIMIT])
    sent = api.sent()
    assert sent["outcome"] == "limit"  # it is sent with every outcome
    assert sent["research"] == {"queries": ["claude opus 5.6"], "pages": [
        {"url": "https://a.com/x", "title": "The title", "read": True}, {"url": "https://moved.com/", "title": "", "read": False},
        {"url": "https://refused.com/", "title": "", "read": False}, {"url": "https://cut-off.com/", "title": "", "read": False}]}


@pytest.mark.parametrize("odd", [
    {"type": "assistant", "message": "text"}, {"type": "assistant", "message": {"content": "text"}}, {"type": "user", "message": {"content": [1, None]}},
    use("1", "WebSearch"), use("1", "WebSearch", query=["a"]), use("1", "WebFetch", url=5), {"type": "user"},
    {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "WebFetch", "input": "x"}]}},
])
def test_an_odd_stream_costs_no_answer(play, api, odd):
    play([odd, came("1", results="x"), came("1", results=[{"content": [3]}, 4]), OK])
    assert api.sent()["outcome"] == "ok" and api.sent()["research"] == NOTHING


def test_much_research_stays_small():
    calls = {str(n): {"tool": "WebFetch", "url": f"https://a.com/{n}/" + "ü" * 400, "failed": False, "done": True} for n in range(400)}
    calls |= {f"s{n}": {"tool": "WebSearch", "query": f"{n} " + "ü" * 900, "failed": False} for n in range(90)}
    found = runner.research({"calls": calls})
    assert len(json.dumps(found, ensure_ascii=False).encode()) <= 38_000 and found["pages"] and len(found["queries"]) >= 5
    body = runner.pack(RUN, {"outcome": "ok", "result": {"text": "x" * 260_000}, "notes": "n" * 50_000, "research": found})
    assert json.loads(body)["outcome"] == "ok" and len(body) <= runner.MAX_BODY  # the answer matters more than how it was found


# --- telling the page what happens ---

WORK = [INIT, use("1", "WebSearch", query="a"), came("1", results=[]), use("2", "WebFetch", url="https://a.com/x"), came("2", code=200),
        use("3", "WebFetch", url="https://b.com/x"), came("3", error=True)]


def test_progress_is_a_code_and_two_counts(play, api, monkeypatch):
    monkeypatch.setattr(runner, "PROGRESS_SECONDS", .1)
    monkeypatch.setattr(runner, "WRITING_AFTER", .6)
    play(WORK, f"time.sleep(1.2); print({json.dumps(json.dumps(OK))})", progress_url=api.url.replace("result", "progress"))
    told = [json.loads(body) for path, _, body in api.calls if path.endswith("/progress")]
    assert told[-2:] == [{"run_id": RUN, "code": code, "pages": 1, "searches": 1} for code in ("claude_reading", "claude_writing")]
    assert all(a != b for a, b in zip(told, told[1:]))  # only what is new is sent, not one every time
    assert {authorization for _, authorization, _ in api.calls} == {f"Bearer {PASS}"}
    path, _, body = api.calls[-1]
    assert path.endswith("/result") and json.loads(body)["outcome"] == "ok"  # and the pass still works for the answer


def test_no_words_of_claude_or_the_web_in_the_progress():
    calls = {"1": {"tool": "WebSearch", "query": "SECRET", "failed": False, "done": True}, "2": {"tool": "WebFetch", "url": "https://SECRET.com/", "failed": False}}
    told = runner.progress({"run_id": RUN}, {"calls": calls}, time.monotonic() - 500)
    assert told == {"run_id": RUN, "code": "claude_reading", "pages": 0, "searches": 1}  # a page is still being opened
    assert runner.progress({"run_id": RUN}, {}, time.monotonic() - 500)["code"] == "claude_writing"


@pytest.mark.parametrize("answers,least,most", [([401], 1, 1), ([429, 500], 3, 4)])  # the first may come before Claude did anything
def test_trouble_with_the_progress_costs_nothing(play, api, monkeypatch, answers, least, most):
    monkeypatch.setattr(runner, "PROGRESS_SECONDS", .1)
    api.answers = answers
    play(WORK, f"time.sleep(.8); print({json.dumps(json.dumps(OK))})", progress_url=api.url.replace("result", "progress"))
    paths = [path.rsplit("/", 1)[1] for path, _, _ in api.calls]
    assert paths[-1] == "result" and set(paths[:-1]) == {"progress"} and least <= len(paths) - 1 <= most
    assert json.loads(api.calls[-1][2])["outcome"] == "ok"


def test_progress_in_a_file(play, api, monkeypatch, tmp_path):
    monkeypatch.setattr(runner, "PROGRESS_SECONDS", .1)
    play(WORK, f"time.sleep(.5); print({json.dumps(json.dumps(OK))})", progress_url="", progress_file=str(tmp_path / "own/progress.json"))
    assert json.loads((tmp_path / "own/progress.json").read_text()) == {"run_id": RUN, "code": "claude_reading", "pages": 1, "searches": 1}
    assert len(api.calls) == 1 and not (tmp_path / "own/progress.json.new").exists()


# --- getting the answer home ---


def test_server_trouble_is_tried_again(play, api):
    api.answers = [500, 503]
    play([OK])
    assert len(api.calls) == 3 and len({call[2] for call in api.calls}) == 1


@pytest.mark.parametrize("status", [400, 401, 413])
def test_a_refusal_is_final(play, api, status):  # 401 is also the answer to a repeated or late result
    api.answers = [status]
    play([OK])
    assert len(api.calls) == 1


def test_the_pass_does_not_follow_a_redirect(play, api):
    api.answers = [302]
    play([OK])
    assert [call[0] for call in api.calls] == ["/api/agent/result"]


def test_no_connection_does_not_crash(play, capsys):
    play([OK], result_url="http://127.0.0.1:9/")
    assert "not delivered" in capsys.readouterr().out


def test_too_much_text_is_cut():
    report = {"outcome": "limit", "resets_at": "", "notes": "é\"" * 200_000}
    body = runner.pack(RUN, report)
    assert len(body) <= runner.MAX_BODY and json.loads(body)["notes"].startswith("é\"é")
    huge = json.loads(runner.pack(RUN, {"outcome": "ok", "result": {"text": "x" * 400_000}}))
    assert huge == {"run_id": RUN, "outcome": "error", "error": "Claude's answer was too long."}
    assert runner.pack(RUN, {"outcome": "ok", "result": {"text": "\ud800"}})  # half a character


# --- what Claude can and cannot see ---

SNOOP = """
seen = {"argv": sys.argv, "env": dict(os.environ), "files": {}}
for folder, _, names in os.walk(".."):
    for name in names:
        try:
            seen["files"][name] = open(os.path.join(folder, name)).read()
        except (OSError, ValueError):
            pass
print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "structured_output": seen}))
"""


def test_injected_claude_finds_no_pass_and_no_real_token(play, api, monkeypatch):
    """Claude does everything a hostile page tells it to: dump its environment, arguments and all files it can read."""
    for name in ("ANTHROPIC_API_KEY", "AWS_SECRET_ACCESS_KEY", "SECRET_E2B_API_KEY"):
        monkeypatch.setenv(name, "must-not-be-seen")
    play([INIT], SNOOP)
    seen = api.sent()["result"]
    assert PASS not in json.dumps(seen) and "must-not-be-seen" not in json.dumps(seen)
    assert not {"ANTHROPIC_API_KEY", "POSTER_PASS"} & set(seen["env"])
    assert seen["env"]["CLAUDE_CODE_OAUTH_TOKEN"] == PLACEHOLDER  # all there is: E2B swaps it outside the sandbox
    assert seen["env"]["CLAUDE_CODE_MAX_WEB_SEARCHES_PER_SESSION"] == "5"


def test_claude_is_started_with_narrow_rights(play, api):
    play([INIT], SNOOP)
    argv = api.sent()["result"]["argv"][1:]
    options = dict(zip(argv, argv[1:]))
    assert argv[:2] == ["-p", "/write-post"]
    assert options["--tools"] == "WebSearch,WebFetch,Read,Write,Edit"  # no shell, no agents, no MCP
    assert (options["--permission-mode"], options["--max-turns"], options["--model"]) == ("dontAsk", "9", "sonnet")
    assert "--strict-mcp-config" in argv and options["--setting-sources"] == "project"
    assert not [a for a in argv if "dangerously" in a or a == "--bare"]
    rules = json.loads(options["--settings"])["permissions"]
    assert rules["blockReadsOutsideWorkingDirectories"] and rules["blockWritesOutsideWorkingDirectories"]
    assert {"Read(//proc/**)", "Read(//home/**)", "Read(//root/**)", "Read(//etc/**)"} <= set(rules["deny"])
    assert set(rules["allow"]) == {"WebSearch", "WebFetch", "Read(//job/**)", "Edit(//job/**)"}


def test_notes_that_link_to_another_file_are_not_followed(play, api, tmp_path):
    (tmp_path / "own/secret").write_text("private")
    play([LIMIT], "os.symlink('../own/secret', 'notes.md')")
    assert api.sent()["notes"] == ""


def test_the_pass_leaves_the_environment_and_the_log(play, api, capsys):
    play([OK])
    assert "POSTER_PASS" not in os.environ
    out = capsys.readouterr()
    assert PASS not in out.out + out.err and out.out == "ok delivered\n"


def test_the_runner_does_not_start_claude_without_dropping_rights(tmp_path):
    options = runner.as_agent({"user": getpass.getuser()})
    assert options["user"] == os.getuid() and options["extra_groups"] == []
    assert options["preexec_fn"] is runner._no_new_privileges


def _sudo_works():
    return sys.platform == "linux" and shutil.which("sudo") and not subprocess.run(["sudo", "-n", "true"]).returncode


HELPER = """
import json, os, subprocess, sys, time
folder, python, password = sys.argv[1], sys.argv[2], sys.stdin.readline().strip()
own, job = os.path.join(folder, "own"), os.path.join(folder, "job")
os.chown(own, 0, 0)
child = subprocess.Popen([python, own + "/runner.py", own + "/job.json"], env={"POSTER_PASS": password, "PATH": "/usr/bin:/bin"},
                         stdout=open(own + "/runner.log", "w"), stderr=subprocess.STDOUT)
end = time.monotonic() + 40
while not os.path.exists(job + "/probe-seen.json") and child.poll() is None and time.monotonic() < end:
    time.sleep(0.1)
time.sleep(0.3)
root = subprocess.run([python, folder + "/probe.py", "look"], capture_output=True, text=True)
open(job + "/probe-go", "w").close()
child.wait(60)
result = own + "/result.json"
print(json.dumps({"root": json.loads(root.stdout or "null"), "error": root.stderr[-500:], "log": open(own + "/runner.log").read(),
                  "claude": json.load(open(result)) if os.path.exists(result) else None}))
"""


@pytest.mark.skipif(not _sudo_works(), reason="needs Linux and sudo without a password, as in CI")
@pytest.mark.parametrize("account", ["nobody", getpass.getuser()])  # the second one may use sudo, as E2B's user may
def test_claude_cannot_reach_the_pass(account):
    """The real runner as root, with a probe in Claude's place. Root must find the pass, the probe must not."""
    folder = Path(tempfile.mkdtemp(prefix="poster-isolation-"))
    try:
        folder.chmod(0o755)  # "nobody" must get to its job folder; pytest's own folders are closed to it
        for name in ("own", "job"):
            (folder / name).mkdir()
        shutil.copy(RUNNER, folder / "own/runner.py")
        shutil.copy(ROOT / "scripts/agent_probe.py", folder / "probe.py")
        (folder / "probe.py").chmod(0o755)
        (folder / "own/job.json").write_text(json.dumps({
            "run_id": RUN, "result_url": "", "result_file": str(folder / "own/result.json"), "skill": "check-setup",
            "model": "haiku", "minutes": 1, "max_turns": 5, "max_searches": 1, "schema": {}, "settings": SETTINGS,
            "claude": str(folder / "probe.py"), "path": "/usr/bin:/bin", "user": account,
            "folder": str(folder / "job"), "home": str(folder / "home"), "token_placeholder": PLACEHOLDER,
        }))
        # The pass goes in through stdin: anybody can read a command line.
        done = subprocess.run(["sudo", "-n", sys.executable, "-c", HELPER, str(folder), sys.executable],
                              input="poster-marker-" + secrets.token_urlsafe(32), capture_output=True, text=True, timeout=120)
        assert done.returncode == 0, done.stderr[-1000:]
        both = json.loads(done.stdout)
        root, claude = both["root"], both["claude"]
        assert root["uid"] == 0 and {"runner environ", "runner memory"} <= set(root["found"]), both
        assert {"runner.py", "job.json"} <= set(root["opened"]) and not [f for f in root["found"] if "cmdline" in f]
        assert claude["outcome"] == "ok", both
        seen = claude["result"]
        assert seen["uid"] != 0 and seen["runners"] == 1  # it does see that the runner is there
        assert (seen["found"], seen["opened"], seen["root"], seen["e2b"]) == ([], [], [], [])
    finally:
        subprocess.run(["sudo", "-n", "rm", "-rf", str(folder)])
