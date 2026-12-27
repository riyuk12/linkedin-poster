import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, "scripts")
import aws_secrets  # noqa: E402

from poster import auth  # noqa: E402

PHRASE = "a long and private phrase"


@pytest.fixture
def cloud(monkeypatch, tmp_path):
    state = SimpleNamespace(saved={}, commands=[], there=[], files=[])

    def run(command, **_):
        state.commands.append(command)
        if "put-parameter" in command:
            path = Path(command[command.index("--cli-input-json") + 1].removeprefix("file://"))
            assert path.stat().st_mode & 0o077 == 0
            given = json.loads(path.read_text())
            state.files.append(path)
            assert given["Type"] == "SecureString"
            state.saved[given["Name"]] = given["Value"]
        out = {"sts": {"Account": "123456789012"}, "ssm": {"Parameters": [{"Name": n} for n in state.there]}}
        return SimpleNamespace(returncode=0, stderr="", stdout="ap-south-1" if command[1] == "configure" else json.dumps(out[command[1]]))

    monkeypatch.setattr(subprocess, "run", run)
    state.keys = tmp_path / "keys.env"
    state.keys.write_text("GEMINI_API_KEY=old-gemini\nTAVILY_API_KEY=\nBUFFER_CHANNEL_ID=chan1\n")
    monkeypatch.setattr(sys, "argv", ["x", "--profile", "me", "--keys", str(state.keys)])
    return state


def start(answers, confirms=("y",)):
    answers, confirms = iter(answers), iter(confirms)
    aws_secrets.main(lambda _: next(answers), lambda _: next(confirms))


def test_new_keys_win_enter_uses_the_saved_one_and_nothing_secret_is_shown(cloud, capsys):
    start(["new-openrouter", "", "", "new-e2b", "new-claude", "", "short", PHRASE, "other phrase here", PHRASE, PHRASE])
    saved = {name.rsplit("/", 1)[1]: value for name, value in cloud.saved.items()}
    assert saved["openrouter_api_key"] == "new-openrouter" and saved["gemini_api_key"] == "old-gemini"
    assert "tavily_api_key" not in saved and "buffer_api_key" not in saved and saved["buffer_channel_id"] == "chan1"
    assert auth.verify_passphrase(PHRASE, saved["page_passphrase_hash"]) and len(saved["session_secret"]) == 64
    shown = capsys.readouterr().out + json.dumps(cloud.commands)
    assert not any(value in shown for value in [*saved.values(), PHRASE])
    assert not any(path.exists() for path in cloud.files)


def test_an_existing_passphrase_stays_unless_the_owner_changes_it(cloud):
    cloud.there = ["/linkedin-poster/page_passphrase_hash", "/linkedin-poster/session_secret"]
    start([""] * 6, ["y", "n"])
    assert not any(name.endswith(("hash", "secret")) for name in cloud.saved)


def test_nothing_is_saved_without_a_yes(cloud):
    with pytest.raises(SystemExit):
        start([], ["n"])
    assert not cloud.saved
