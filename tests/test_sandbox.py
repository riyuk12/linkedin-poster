"""The launcher against a fake E2B that checks every call against the real SDK's signatures."""

import inspect
import json
from types import SimpleNamespace

import e2b
import pytest

from poster import sandbox

TOKEN, KEY, PASS = "sk-ant-oat01-real-token", "e2b_real_key", "one-time-pass-" + "x" * 32
PLACEHOLDER = "${e2b.secrets.v2.random}"
TASK = {"run_id": "20261226100000-abcdef", "result_url": "https://x/api/agent/result", "skill": "write-post",
        "model": "sonnet", "minutes": 30, "max_turns": 60, "max_searches": 5, "schema": {"type": "object"}}


def like(real, fake):
    """A fake that refuses arguments the real function does not have."""
    def call(*args, **kwargs):
        inspect.signature(real).bind(*args, **kwargs)
        return fake(*args, **kwargs)
    return call


class FakeE2B:
    SecretNotFoundException = e2b.SecretNotFoundException

    def __init__(self):
        self.stored, self.calls, self.killed = None, [], []
        self.look = "/usr/local/bin/claude\n2.1.360 (Claude Code)\nPython 3.11.2\n/usr/local/bin:/usr/bin\n"
        secret = e2b.Secret
        self.Secret = SimpleNamespace(get_info=like(secret.get_info, self.get_info), create=like(secret.create, self.create),
                                      update=like(secret.update, self.update))
        self.Sandbox = SimpleNamespace(create=like(e2b.Sandbox.create, self.start), kill=self.kill)

    def get_info(self, name, api_key):
        assert api_key == KEY
        if not self.stored:
            raise e2b.SecretNotFoundException("no")
        return SimpleNamespace(metadata=self.stored["mark"], placeholder=self.stored.get("placeholder", PLACEHOLDER),
                               randomized_placeholder=self.stored.get("random", True))

    def create(self, name, value, metadata, *, randomized_placeholder, api_key):
        self.calls.append("create")
        self.stored = {"value": value, "mark": metadata, "random": randomized_placeholder}

    def update(self, name, value, metadata, api_key):
        self.calls.append("update")
        self.stored |= {"value": value, "mark": metadata}

    def start(self, template, **options):
        self.template, self.options, self.runs, self.files = template, options, [], {}
        return SimpleNamespace(
            sandbox_id="sbx1", commands=SimpleNamespace(run=self.run), files=SimpleNamespace(write_files=self.write),
            get_info=lambda: SimpleNamespace(cpu_count=2, memory_mb=1024))

    def run(self, cmd, **options):
        self.runs.append((cmd, options))
        return SimpleNamespace(stdout=self.look, disconnect=lambda: self.calls.append("disconnect"))

    def write(self, files, user):
        self.files |= {f["path"]: f["data"] for f in files}
        self.file_user = user

    def kill(self, sandbox_id, api_key):
        self.killed.append(sandbox_id)
        return True


@pytest.fixture
def cloud(monkeypatch):
    fake = FakeE2B()
    monkeypatch.setattr(sandbox, "_sdk", lambda: fake)
    monkeypatch.setenv("SECRET_E2B_API_KEY", KEY)
    monkeypatch.setenv("SECRET_CLAUDE_CODE_OAUTH_TOKEN", TOKEN)
    return fake


def launched(cloud, **files):
    box, placeholder = sandbox.create(TASK["run_id"], 30)
    sandbox.launch(box, placeholder, TASK, {"input.json": "{}", **files}, PASS)
    return cloud


def test_the_real_token_never_goes_into_the_sandbox(cloud):
    launched(cloud)
    inside = json.dumps([cloud.files, [run for run in cloud.runs], cloud.options])
    assert TOKEN not in inside and KEY not in json.dumps([cloud.files, cloud.runs])
    assert cloud.stored["value"] == TOKEN and TOKEN not in str(cloud.stored["mark"])
    rules = cloud.options["network"]["rules"]
    assert rules == {"api.anthropic.com": [{"transform": {"headers": {"Authorization": f"Bearer {PLACEHOLDER}"}}}]}
    assert json.loads(cloud.files["/poster/job.json"])["token_placeholder"] == PLACEHOLDER


def test_the_pass_is_only_in_the_environment_of_the_root_runner(cloud):
    launched(cloud)
    command, options = cloud.runs[-1]
    assert options == {"background": True, "user": "root", "cwd": "/", "envs": {"POSTER_PASS": PASS}, "timeout": 0}
    assert not any(PASS in cmd for cmd, _ in cloud.runs)  # any user can read a command line
    assert PASS not in json.dumps(cloud.files) and PASS not in str(cloud.options)
    assert [cmd for cmd, o in cloud.runs if "envs" in o] == [command]
    assert cloud.calls[-1] == "disconnect"  # the worker does not wait


def test_sandbox_limits(cloud):
    launched(cloud)
    assert (cloud.template, cloud.options["timeout"], cloud.options["lifecycle"]) == ("claude", 35 * 60, {"on_timeout": "kill"})
    assert cloud.options["network"]["allow_public_traffic"] is False


def test_what_is_uploaded(cloud):
    launched(cloud, **{"voice.md": "V", "notes.md": "N"})
    assert set(cloud.files) >= {"/poster/runner.py", "/poster/job.json", "/job/.claude/skills/write-post/SKILL.md",
                                "/job/input.json", "/job/voice.md", "/job/notes.md"}
    assert cloud.file_user == "root"
    job = json.loads(cloud.files["/poster/job.json"])
    assert job["claude"] == "/usr/local/bin/claude" and job["path"] == "/usr/local/bin:/usr/bin"
    assert (job["user"], job["folder"], job["home"]) == ("user", "/job", "/job-home")
    assert "Read(//job/**)" in job["settings"]["permissions"]["allow"]


def test_every_file_of_the_skill_is_uploaded(cloud, monkeypatch, tmp_path):
    (tmp_path / "skills/write-post/more").mkdir(parents=True)
    for name in ("SKILL.md", "patterns.md", "more/a.md"):
        (tmp_path / "skills/write-post" / name).write_text(name)
    for name in ("runner.py", "settings.json"):
        (tmp_path / name).write_text((sandbox.AGENT / name).read_text())
    monkeypatch.setattr(sandbox, "AGENT", tmp_path)
    launched(cloud)
    for name in ("SKILL.md", "patterns.md", "more/a.md"):
        assert cloud.files["/job/.claude/skills/write-post/" + name] == name


def test_the_owners_version_of_a_file_is_the_only_one(cloud):
    launched(cloud, **{"patterns.md": "MY PATTERNS", "instructions.md": "MINE", "voice.md": "V", "rules.md": "R"})
    assert cloud.files["/job/patterns.md"] == "MY PATTERNS" and cloud.files["/job/instructions.md"] == "MINE"
    inside = [path for path in cloud.files if path.startswith("/job/.claude/skills/write-post/")]
    assert inside == ["/job/.claude/skills/write-post/SKILL.md"]  # no second patterns.md that says something else


def test_the_project_secret_is_made_once_and_follows_the_token(cloud, monkeypatch):
    sandbox.create("a", 5)
    sandbox.create("b", 5)
    assert cloud.calls == ["create"]
    monkeypatch.setenv("SECRET_CLAUDE_CODE_OAUTH_TOKEN", "new-token")
    sandbox.create("c", 5)
    sandbox.create("d", 5)
    assert cloud.calls == ["create", "update"] and cloud.stored["value"] == "new-token"


@pytest.mark.parametrize("wrong", [{"random": False}, {"placeholder": None}])
def test_an_unusable_secret_stops_the_run(cloud, wrong):
    sandbox.create("a", 5)
    cloud.stored |= wrong
    del cloud.template
    with pytest.raises(sandbox.SandboxError, match="Delete it"):
        sandbox.create("b", 5)
    assert not hasattr(cloud, "template")  # no sandbox, and above all no fallback with the real token


@pytest.mark.parametrize("look", ["", "/usr/bin/claude\n2.1\n", "alias claude\nx\ny\nz\n"])
def test_a_template_without_our_tools_is_refused(cloud, look):
    cloud.look = look
    with pytest.raises(sandbox.SandboxError, match="template"):
        launched(cloud)


def test_kill_never_raises(cloud, capsys):
    assert sandbox.kill("sbx1") is True and cloud.killed == ["sbx1"]

    def broken(*args, **kwargs):
        raise RuntimeError(KEY)

    cloud.Sandbox.kill = broken
    assert sandbox.kill("sbx1") is False
    assert KEY not in capsys.readouterr().out


def test_every_skill_is_there_and_only_the_owner_can_start_it():
    for name in ("find-topics", "write-post", "check-setup"):
        text = (sandbox.AGENT / "skills" / name / "SKILL.md").read_text()
        assert text.startswith(f"---\nname: {name}\ndescription: ") and "\ndisable-model-invocation: true\n---\n" in text


def test_the_sdk_calls_we_make_exist():
    run = inspect.signature(e2b.sandbox_sync.commands.command.Commands.run)
    run.bind(None, "cmd", background=True, user="root", cwd="/", envs={}, timeout=0)
    write = inspect.signature(e2b.sandbox_sync.filesystem.filesystem.Filesystem.write_files)
    write.bind(None, [{"path": "/a", "data": "b"}], user="root")
    assert hasattr(e2b.sandbox_sync.commands.command_handle.CommandHandle, "disconnect")


@pytest.mark.parametrize("error,words", [
    (e2b.SecretException("403: Secrets are not available for this team"), "SecretException, HTTP 403"),
    (e2b.AuthenticationException("401: bad key e2b_real_key"), "AuthenticationException, HTTP 401"),
    (e2b.SandboxException("x", status_code=503), "SandboxException, HTTP 503"),
    (RuntimeError("anything e2b_real_key"), "RuntimeError"),
    (sandbox.SandboxError("Our own words."), "Our own words."),
])
def test_errors_are_described_without_their_text(error, words):
    assert sandbox.describe(error) == words
