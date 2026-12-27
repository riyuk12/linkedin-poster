"""scripts/check_buffer.py only reads."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import check_buffer  # noqa: E402

from poster import buffer, config  # noqa: E402

GOOD = {"id": "c1", "name": "Me", "linkedin": True, "problem": ""}


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    monkeypatch.delenv("SECRET_BUFFER_API_KEY", raising=False)
    monkeypatch.setattr(config, "secret", config.secret)

    def never(*_):
        raise AssertionError("it must not send anything")

    monkeypatch.setattr(buffer, "upload", never)
    monkeypatch.setattr(buffer, "publish", never)


@pytest.mark.parametrize("channels,code,words", [
    ([GOOD], 0, "buffer_channel_id: c1"), ([], 1, "No LinkedIn channel"), ([{**GOOD, "problem": "It is a company page."}], 1, "company page"),
    ([{**GOOD, "linkedin": False}], 1, "No LinkedIn channel"),
])  # fmt: skip
def test_what_it_shows(monkeypatch, capsys, channels, code, words):
    monkeypatch.setattr(buffer, "account", lambda: {"name": config.secret("buffer_api_key") and "Mine", "channels": channels})
    assert check_buffer.main(lambda prompt: "the-key") == code
    printed = capsys.readouterr().out
    assert words in printed and "Mine" in printed and "the-key" not in printed


def test_a_refused_key(monkeypatch, capsys):
    def refuse():
        raise buffer.Refused("The key has expired.")

    monkeypatch.setattr(buffer, "account", refuse)
    assert check_buffer.main(lambda prompt: "the-key") == 1 and "FAIL  The key has expired." in capsys.readouterr().out
    assert check_buffer.main(lambda prompt: "") == 1
