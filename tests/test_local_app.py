"""The stand-in table of the local programs keeps the rules of the real one: the store tests, run against it."""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import local_app  # noqa: E402
from test_store import *  # noqa: E402, F403

from poster import store  # noqa: E402

del test_files  # noqa: F821  it checks S3 itself


@pytest.fixture
def aws():  # takes the place of the fixture that test_store.py uses
    table = local_app.Table()
    with pytest.MonkeyPatch.context() as patch:  # its own, because one of those tests undoes the shared one
        patch.setattr(store, "_table", lambda: table)
        yield table


@pytest.mark.parametrize("row", [{"score": 1.5}, {"a": [{"b": 0.1}]}, {"when": object()}])
def test_what_dynamodb_refuses_is_refused(aws, row):
    with pytest.raises(TypeError):
        store.put_topic({"status": "suggested", **row})
    with pytest.raises(ValueError, match="too large"):
        store.put_topic({"status": "suggested", "text": "é" * 200_000})
    assert store.list_topics() == []
    assert store.put_topic({"status": "suggested", "text": "1.5 and: 2.5"})["text"] == "1.5 and: 2.5"


def test_data_survives_a_restart_and_is_private(tmp_path, monkeypatch):
    path = tmp_path / "data.json"
    first = local_app.Table(path)
    monkeypatch.setattr(store, "_table", lambda: first)
    draft = store.put_draft({"status": "ready", "text": "é"})
    store.put_run({"id": store.new_id(), "status": "failed", "ttl": 5})
    assert path.stat().st_mode & 0o777 == 0o600
    second = local_app.Table(path)
    monkeypatch.setattr(store, "_table", lambda: second)
    assert store.list_drafts() == [draft] and store.count_runs_today() == 0  # the run had expired
    assert [p.name for p in tmp_path.iterdir()] == ["data.json"] and json.loads(path.read_text())
