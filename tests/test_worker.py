"""The worker with the real store on an in-memory table. Only E2B, the web, the models and the drawing are fakes."""

import json
import re
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from poster import sandbox as real_sandbox
from poster import store, worker
from poster.llm import PosterError
from poster.writer import Repairable

FACTS = [{"fact": "f", "url": "https://a.com", "title": "A", "quote": "q", "supported": True}]
SHOWN = [{"fact": "f", "url": "https://a.com", "title": "A", "quote": "q"}]  # as the next writer gets it
POST = {"pattern": "hidden-cost", "hook": "New", "title": "Name", "text": "New text", "slides": [{"kind": "takeaway"}], "alt": "Alt", "world": "cables", "objects": ["plug"], "model": "m", "warning": "",
        "claims": [{"claim": "c", "url": "https://a.com", "quote": "q", "supported": None}], "sources": [{"title": "A", "url": "https://a.com"}]}
CHECKED = {"claims": [{"claim": "c", "url": "https://a.com", "quote": "q", "supported": True}], "facts": FACTS,
           "unproven": [{"text": "Not proved.", "where": "post"}]}
UNPROVEN = [{"text": "Not proved.", "where": "post"}]
FOUND = {"title": "Found", "summary": "", "why": "", "angle": "", "relevance": "AI agents", "sources": [{"title": "F", "url": "https://f.com/1"}], "score": 7,
         "kind": "release", "query": "", "source": "The Verge"}
LISTED = [{"title": "Found it", "url": "https://f.com/1", "source": "The Verge", "kind": "release", "picked": False},
          {"title": "Not taken", "url": "https://n.com/1", "source": "OpenAI", "kind": "news", "picked": False}]
ROWS = [{"name": "The Verge", "url": "https://v.com", "found": 10, "kept": 2, "error": ""}]
SEEN = {"queries": ["opus 5.6"], "pages": [{"url": "https://a.com/x", "title": "A", "read": True}]}


def at(minutes):
    return (datetime.now(timezone.utc) + timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")


class FakeSandbox:
    EXTRA_MINUTES = 5
    describe = staticmethod(real_sandbox.describe)

    def __init__(self):
        self.launched, self.killed, self.fail = [], [], {}

    def create(self, run_id, minutes):
        if "create" in self.fail:
            raise self.fail["create"]
        return SimpleNamespace(sandbox_id="sbx-" + run_id), "placeholder"

    def launch(self, box, placeholder, task, files, password):
        if "launch" in self.fail:
            raise self.fail["launch"]
        assert store.get_run(task["run_id"])["sandbox_id"] == box.sandbox_id  # known before anything runs in it
        self.launched.append(SimpleNamespace(task=task, files=files, password=password, input=json.loads(files["input.json"])))

    def kill(self, sandbox_id):
        self.killed.append(sandbox_id)
        return True


@pytest.fixture
def box(aws, monkeypatch):
    fake = FakeSandbox()
    monkeypatch.setattr(worker, "sandbox", fake)
    monkeypatch.setattr(worker.slides, "render", lambda slides, sources, world, objects, seed: [b"one", b"two"])
    monkeypatch.setattr(worker.slides, "pdf", lambda pngs, title: b"pdf of " + title.encode())
    monkeypatch.setattr(worker.writer, "accept", lambda answer, note, model, recent: ({**POST, "model": model}, FACTS))
    monkeypatch.setattr(worker.writer, "write", lambda *a: dict(POST))
    monkeypatch.setattr(worker.writer, "verify", lambda *a: dict(CHECKED))
    monkeypatch.setattr(worker.research, "research", lambda topic, models, seen, instructions: seen.update(SEEN) or FACTS)
    monkeypatch.setattr(worker.sources, "accept", lambda answer, known, settings, candidates: [dict(FOUND)])

    def agent_input(known, settings, seen):
        seen.update(sources=ROWS, candidates=LISTED, queries=[])
        return {"my_topics": settings["always"], "skip": settings["skip"], "candidates": [], "used": [t["title"] for t in known]}

    def shortlist(known, models, settings, query, seen):
        fake.settings = settings
        seen.update(sources=ROWS, candidates=LISTED, queries=[query] if query else settings["always"], ranked_by="free:model")
        return [{**FOUND, "title": "Free", "query": query}]

    monkeypatch.setattr(worker.sources, "agent_input", agent_input)
    monkeypatch.setattr(worker.sources, "shortlist", shortlist)
    monkeypatch.setenv("API_URL", "https://api.example/")
    return fake


def topic(n=1, **extra):
    return store.put_topic({"id": f"202601010000{n:02d}-aaaaaa", "title": f"Topic {n}", "status": "picked", "note": "",
                            "sources": [{"title": "S", "url": "https://s.com"}], "approved_at": f"2026-01-01T00:00:{n:02d}Z",
                            "wait_reason": "", "retry_after": "", **extra})


def draft(**extra):
    return store.put_draft({"id": "20260101000050-dddddd", "topic_id": "gone", "topic_title": "Old topic", "text": "Old",
                            "status": "waiting", "image_keys": ["old.png"], "slides": [{"kind": "steps"}], "world": "cables", "sources": [{"title": "S", "url": "https://s.com"}], "claims": ["c"], "facts": FACTS,
                            "requested_at": "2026-01-01T00:00:00Z", "instructions": "shorter", **extra})


def call(action, **event):
    return worker.handler({"action": action, **event})["result"]


def answer(outcome="ok", run=None, **extra):
    """What the API does with a result: store it on the run. The caller then sends `finish`."""
    run = run or next(r for r in store.open_runs() if r["status"] == "running")
    fields = {"result": json.dumps({"x": 1}) if outcome == "ok" else "", "notes": "", "resets_at": "", "error": "", "research": "", **extra}
    assert store.transition("run", run["id"], "running", "returned", outcome=outcome, pass_hash="", **fields)
    return run["id"]


def status(item):
    getter = store.get_topic if "title" in item else store.get_draft
    return getter(item["id"])["status"]


# --- starting ---


def test_dispatch_starts_the_oldest_approval(box):
    second, first = topic(2), topic(1)
    assert call("dispatch") == "started"
    now, run = store.get_topic(first["id"]), store.open_runs()[0]
    assert (now["status"], status(second)) == ("drafting", "picked")
    assert (run["kind"], run["item_id"], run["item_version"]) == ("draft", first["id"], now["version"])
    assert now["expires_at"] == run["expires_at"] and at(34) <= run["expires_at"] <= at(36)
    assert store.list_drafts() == []  # no half-made draft while it is being written
    sent = box.launched[0]
    assert (sent.task["skill"], sent.task["model"], sent.task["max_searches"]) == ("write-post", "sonnet", 5)
    assert sent.task["result_url"] == "https://api.example/api/agent/result"
    assert sent.input["topic"]["title"] == "Topic 1" and "voice.md" in sent.files and "rules.md" in sent.files


def test_the_pass_is_stored_only_as_a_hash(box, capsys):
    import hashlib

    topic()
    call("dispatch")
    password, run = box.launched[0].password, store.open_runs()[0]
    assert re.fullmatch(r"[A-Za-z0-9_-]{43}", password)
    assert run["pass_hash"] == hashlib.sha256(password.encode()).hexdigest()
    assert password not in json.dumps(run) and password not in capsys.readouterr().out
    assert password not in json.dumps([box.launched[0].task, box.launched[0].files])


def test_one_run_at_a_time_and_repeated_events_do_nothing(box):
    topic(1), topic(2)
    assert [call("dispatch") for _ in range(3)] == ["started", "busy", "busy"]
    assert len(box.launched) == 1


def test_nothing_in_line(box):
    assert call("dispatch") == "nothing to start" and store.get_lock() is None


def test_redraft_gets_the_old_text_the_wish_and_the_facts(box):
    row = draft()
    call("dispatch")
    given = box.launched[0].input
    assert (given["current_post"], given["instructions"], given["facts"]) == ("Old", "shorter", SHOWN)
    assert (given["current_slides"], given["current_world"]) == ([{"kind": "steps"}], "cables")
    assert given["topic"]["title"] == "Old topic"  # the topic itself has expired
    assert status(row) == "drafting" and store.open_runs()[0]["kind"] == "redraft"


@pytest.mark.parametrize("where", ["create", "launch"])
def test_a_sandbox_that_does_not_start_puts_the_item_back(box, where):
    row = topic()
    box.fail[where] = RuntimeError("secret words")
    assert call("dispatch") == "sandbox"
    now = store.get_topic(row["id"])
    assert (now["status"], now["wait_reason"], now["approved_at"]) == ("picked", "e2b", row["approved_at"])
    assert at(29) <= now["retry_after"] <= at(31)
    assert store.get_lock() is None and store.open_runs() == []
    assert box.killed == ([] if where == "create" else ["sbx-" + run_ids()[0]])
    assert "secret words" not in json.dumps([store.get_run(i) for i in run_ids()])
    assert call("dispatch") == "nothing to start"  # the whole line waits


def run_ids():
    return [i["sk"] for i in store._newest("RUN", 50)]


def test_daily_cap(box, monkeypatch):
    monkeypatch.setenv("MAX_RUNS_PER_DAY", "1")
    first, second = topic(1), topic(2)
    call("dispatch")
    call("finish", run_id=answer())
    now = store.get_topic(second["id"])
    assert (status(first), now["status"], now["wait_reason"]) == ("drafted", "picked", "daily_cap")
    assert now["retry_after"].endswith("T00:00:00Z") and now["retry_after"] > store.now_iso()
    assert len(box.launched) == 1 and store.get_lock() is None


def test_an_item_that_changes_during_the_start_is_left_alone(box, monkeypatch):
    first, second = topic(1), topic(2)
    real = store.count_runs_today

    def skipped_meanwhile():
        store.transition("topic", first["id"], "picked", "skipped")
        return real()

    monkeypatch.setattr(store, "count_runs_today", skipped_meanwhile)
    assert call("dispatch") == "started"
    assert (status(first), status(second)) == ("skipped", "drafting") and len(run_ids()) == 1


def test_minutes_are_capped(box, monkeypatch):
    monkeypatch.setenv("DRAFT_MINUTES", "500")
    topic()
    call("dispatch")
    assert box.launched[0].task["minutes"] == 55


# --- finishing ---


def test_finished_post_and_the_next_in_line(box):
    first, second = topic(1), topic(2)
    call("dispatch")
    run_id = answer()
    assert call("finish", run_id=run_id) == "done, next: started"
    row, run = store.get_draft(run_id), store.get_run(run_id)
    assert (row["status"], row["text"], row["topic_id"], row["topic_title"]) == ("ready", "New text", first["id"], "Topic 1")
    assert row["facts"] == FACTS and row["model"] == "claude:sonnet" and (row["alt"], row["world"]) == ("Alt", "cables")
    assert [key.rpartition("/")[2] for key in row["image_keys"]] == ["1.png", "2.png"]
    files = [store._s3().get_object(Bucket="test-bucket", Key=key) for key in [*row["image_keys"], row["pdf_key"]]]
    assert [f["Body"].read() for f in files] == [b"one", b"two", b"pdf of Name"]
    assert [f["ContentType"] for f in files] == ["image/png", "image/png", "application/pdf"]
    assert (status(first), status(second)) == ("drafted", "drafting")
    assert (run["status"], run["result"], run["notes"]) == ("done", "", "") and box.killed == ["sbx-" + run_id]


def test_claims_are_checked_after_the_next_start(box, monkeypatch):
    topic(1), topic(2)
    seen = []

    def verify(post, facts, note, models):
        assert post["unproven_checked"] is None and post["claims"][0]["supported"] is None
        seen.append((post["text"], facts, len(box.launched)))
        return dict(CHECKED)

    monkeypatch.setattr(worker.writer, "verify", verify)
    call("dispatch")
    run_id = answer()
    call("finish", run_id=run_id)
    row = store.get_draft(run_id)
    assert (row["status"], row["unproven"], row["unproven_checked"]) == ("ready", UNPROVEN, True)
    assert row["claims"][0]["supported"] is True and seen == [("New text", FACTS, 2)]


@pytest.mark.parametrize("error", [PosterError("No AI model gave a usable answer"), KeyError("x")])
def test_without_a_free_model_the_draft_is_ready_all_the_same(box, monkeypatch, error):
    def refuse(*args):
        raise error

    monkeypatch.setattr(worker.writer, "verify", refuse)
    row = topic()
    call("dispatch")
    run_id = answer()
    call("finish", run_id=run_id)
    made = store.get_draft(run_id)
    # False says that it could not be done. Until then the field is None: still running.
    assert (made["status"], made["unproven"], made["unproven_checked"], made["error"]) == ("ready", [], False, "")
    assert made["claims"][0]["supported"] is None and status(row) == "drafted"


def checked_while(monkeypatch, box, change):
    """Finish a run whose source check takes so long that `change(draft)` happens meanwhile. Returns the draft."""
    def verify(post, *args):
        change(post)
        return dict(CHECKED)

    monkeypatch.setattr(worker.writer, "verify", verify)
    topic()
    call("dispatch")
    run_id = answer()
    call("finish", run_id=run_id)
    return store.get_draft(run_id)


def save(draft, **fields):
    now = store.get_draft(draft["id"])
    return store.transition("draft", draft["id"], now["status"], fields.pop("status", now["status"]), **fields)


def test_an_edit_during_the_check_keeps_its_text_and_gets_the_result(box, monkeypatch):
    row = checked_while(monkeypatch, box, lambda draft: save(draft, text="Edited", hook="Mine", edited_digest="x"))
    assert (row["text"], row["hook"], row["edited_digest"], row["status"]) == ("Edited", "Mine", "x", "ready")
    assert row["unproven_checked"] is True and row["unproven"] == UNPROVEN and row["claims"] == CHECKED["claims"]


def test_an_edit_also_gets_the_news_that_the_check_could_not_run(box, monkeypatch):
    def change(draft):
        save(draft, text="Edited")
        raise PosterError("No AI model gave a usable answer")

    row = checked_while(monkeypatch, box, change)
    assert (row["text"], row["unproven_checked"], row["claims"][0]["supported"]) == ("Edited", False, None)


@pytest.mark.parametrize("fields", [
    {"status": "approved"}, {"status": "waiting"}, {"claims": []}, {"slides": [{"kind": "steps"}]}, {"unproven_checked": True},
], ids=["approved", "redraft", "other-claims", "other-slides", "already-checked"])
def test_the_result_is_not_written_to_a_draft_it_was_not_made_for(box, monkeypatch, fields):
    seen = []
    row = checked_while(monkeypatch, box, lambda draft: seen.append(save(draft, **fields)))
    assert row == seen[0]


def test_writing_the_result_is_tried_only_a_few_times(box, monkeypatch):
    real, tries = store.transition, []

    def busy_owner(kind, id, *args, **fields):
        if fields.get("unproven_checked"):
            tries.append(fields["expect_version"])
            save({"id": id}, text=f"Edit {len(tries)}")  # always a moment faster than we are
        return real(kind, id, *args, **fields)

    monkeypatch.setattr(store, "transition", busy_owner)
    row = checked_while(monkeypatch, box, lambda draft: None)
    assert 2 <= len(tries) <= 5 and tries == sorted(set(tries))  # each time for the version it has just read
    assert row["text"] == f"Edit {len(tries)}" and row["unproven_checked"] is None


def test_recent_openings_go_to_the_next_run(box):
    store.put_draft({"status": "posted", "hook": "Posted opening", "pattern": "before-after", "world": "toolbox"})
    store.put_draft({"status": "rejected", "hook": "Rejected opening", "pattern": "before-after"})
    draft(hook="My own opening")
    topic(1), topic(2)
    call("dispatch")
    # A redraft may keep its world, so the worlds of the others are left out.
    assert box.launched[0].input["recent"] == [{"pattern": "before-after", "hook": "Posted opening", "world": ""}]
    call("finish", run_id=answer())
    # Newest first by the day a post was made, so the redraft of an old one comes last.
    assert box.launched[1].input["recent"] == [
        {"pattern": "before-after", "hook": "Posted opening", "world": "toolbox"},
        {"pattern": "hidden-cost", "hook": "New", "world": "cables"}]


def test_duplicate_finish_does_nothing(box):
    topic(1), topic(2)
    call("dispatch")
    run_id = answer()
    call("finish", run_id=run_id)
    before = store.list_drafts()
    assert call("finish", run_id=run_id) == "nothing to finish"
    assert call("finish", run_id="20200101000000-aaaaaa") == "nothing to finish"
    assert store.list_drafts() == before and len(box.launched) == 2


def test_two_finishes_at_once(box, monkeypatch):
    topic()
    call("dispatch")
    run_id, inner = answer(), []

    def accept(*args):
        inner.append(call("finish", run_id=run_id))
        return POST, FACTS

    monkeypatch.setattr(worker.writer, "accept", accept)
    call("finish", run_id=run_id)
    assert inner == ["nothing to finish"] and len(store.list_drafts()) == 1


def test_finish_that_died_halfway_is_completed_by_tick(box, monkeypatch):
    row = topic()
    call("dispatch")
    run_id = answer()
    store.put_draft({"id": run_id, "topic_id": row["id"], "topic_title": "Topic 1", "status": "ready", "text": "Saved"})
    store.transition("run", run_id, "returned", "returned", finishing_until=at(5))
    call("tick")
    assert store.get_run(run_id)["status"] == "returned"  # another call may still be at it
    store.transition("run", run_id, "returned", "returned", finishing_until=at(-1))
    call("tick")
    assert store.get_run(run_id)["status"] == "done" and status(row) == "drafted"
    assert [d["text"] for d in store.list_drafts()] == ["Saved"]  # not written twice


def test_a_late_answer_never_overwrites_newer_work(box):
    row = topic()
    call("dispatch")
    run_id = answer()
    store.transition("topic", row["id"], "drafting", "failed")
    newer = store.transition("topic", row["id"], "failed", "picked", retry_after=at(10))
    call("finish", run_id=run_id)
    assert store.get_topic(row["id"]) == newer and store.list_drafts() == []
    assert store.get_run(run_id)["status"] == "failed" and store.get_lock() is None


def test_a_late_redraft_keeps_what_the_owner_has(box, monkeypatch):
    row = draft()
    call("dispatch")

    def meanwhile(*args):
        store.transition("draft", row["id"], "drafting", "ready", text="Newer")
        return POST, FACTS

    monkeypatch.setattr(worker.writer, "accept", meanwhile)
    call("finish", run_id=answer())
    assert store.get_draft(row["id"])["text"] == "Newer"


def test_redraft_happy_path(box):
    row = draft(notes="n")
    call("dispatch")
    call("finish", run_id=answer())
    now = store.get_draft(row["id"])
    assert (now["status"], now["text"], now["notes"], now["created_at"]) == ("ready", "New text", "", row["created_at"])


@pytest.mark.parametrize("error,message", [(PosterError("Readable reason"), "Readable reason"),
                                           (KeyError("private"), "KeyError")])
def test_bad_answers_fail_the_item_and_the_line_goes_on(box, monkeypatch, error, message):
    first, second, row = topic(1), topic(2), draft()

    def refuse(*args):
        raise error

    monkeypatch.setattr(worker.writer, "accept", refuse)
    call("dispatch")
    call("finish", run_id=answer())
    now = store.get_draft(row["id"])
    assert now["status"] == "failed" and message in now["error"] and "private" not in now["error"]
    assert (now["text"], now["image_keys"], now["claims"]) == ("Old", ["old.png"], ["c"])  # the old version stays
    call("finish", run_id=answer())
    assert (status(first), status(second)) == ("failed", "drafting")


def test_a_world_that_cannot_be_drawn_is_replaced_by_the_safe_one(box, monkeypatch):
    tried = []

    def render(slides, sources, world, objects, seed):
        tried.append((world, list(objects)))
        if world != worker.slides.SAFE_WORLD:
            raise ZeroDivisionError
        return [b"safe"]

    monkeypatch.setattr(worker.slides, "render", render)
    topic()
    call("dispatch")
    run_id = answer()
    call("finish", run_id=run_id)
    row = store.get_draft(run_id)
    assert (row["status"], row["world"], len(row["image_keys"])) == ("ready", "toolbox", 1)
    assert tried == [("cables", ["plug"]), ("toolbox", [])]


def test_slides_that_no_world_can_draw_keep_the_facts(box, monkeypatch):
    monkeypatch.setattr(worker.slides, "render", lambda *a, **k: 1 / 0)
    row = topic()
    call("dispatch")
    call("finish", run_id=answer(notes="what I read"))
    now = store.get_topic(row["id"])
    assert (now["status"], now["facts"], now["notes"]) == ("failed", FACTS, "what I read") and "drawn" in now["error"]


# --- a post with one weak part ---


def broken(monkeypatch, new_opening):
    def accept(*args):
        error = Repairable(opening=True)
        error.post, error.facts, error.judge = POST, [{**FACTS[0], "fact": "proved now"}], None
        raise error

    monkeypatch.setattr(worker.writer, "accept", accept)
    monkeypatch.setattr(worker.writer, "repair", new_opening)


def test_an_unproved_opening_is_written_again_after_the_next_start(box, monkeypatch):
    first, _ = topic(1), topic(2)
    seen = []

    def new_opening(error, about, note, models, recent, parts):
        now = store.get_topic(first["id"])
        seen.append((len(box.launched), now["status"], now["notes"], [f["fact"] for f in now["facts"]], about["title"]))
        return {**POST, "hook": "Better", "model": "claude, opening by free"}

    broken(monkeypatch, new_opening)
    call("dispatch")
    run_id = answer(notes="what I read")
    assert call("finish", run_id=run_id) == "done, next: started"
    assert seen == [(2, "drafting", "what I read", ["proved now"], "Topic 1")]  # all kept before the slow part
    row, now = store.get_draft(run_id), store.get_topic(first["id"])
    assert (row["status"], row["hook"], row["unproven"], row["unproven_checked"]) == ("ready", "Better", UNPROVEN, True)
    assert (now["status"], now["notes"], now["facts"]) == ("drafted", "", [])


def test_when_the_rewrite_fails_too_the_next_try_is_cheap(box, monkeypatch):
    def refuse(*args):
        raise PosterError("No model answered.")

    broken(monkeypatch, refuse)
    row = topic()
    call("dispatch")
    call("finish", run_id=answer(notes="what I read"))
    now = store.get_topic(row["id"])
    assert now["status"] == "failed" and "opening" in now["error"] and "No model answered." in now["error"]
    assert store.list_drafts() == [] and store.get_lock() is None
    store.transition("topic", row["id"], "failed", "picked", error="")
    call("dispatch")
    again = box.launched[1]
    assert again.files["notes.md"] == "what I read" and again.input["facts"][0]["fact"] == "proved now"


def test_a_failed_redraft_keeps_old_and_new_facts_and_the_old_post(box, monkeypatch):
    broken(monkeypatch, lambda *a: 1 / 0)
    row = draft()
    call("dispatch")
    call("finish", run_id=answer())
    now = store.get_draft(row["id"])
    assert (now["status"], now["text"], [f["fact"] for f in now["facts"]]) == ("failed", "Old", ["proved now", "f"])


def test_a_crash_during_the_rewrite_loses_nothing(box, monkeypatch):
    class Killed(BaseException):
        pass

    def die(*args):
        raise Killed

    broken(monkeypatch, die)
    row = topic()
    call("dispatch")
    with pytest.raises(Killed):
        call("finish", run_id=answer(notes="what I read"))
    now = store.get_topic(row["id"])
    assert (now["status"], now["notes"], now["facts"][0]["fact"]) == ("drafting", "what I read", "proved now")
    assert store.get_lock() is None and store.open_runs() == [] and at(14) <= now["expires_at"] <= at(16)
    call("tick")
    assert status(row) == "drafting"
    store._table().update_item(Key={"pk": "TOPIC", "sk": row["id"]}, UpdateExpression="SET expires_at = :t",
                               ExpressionAttributeValues={":t": at(-1)})
    call("tick")
    now = store.get_topic(row["id"])
    assert (now["status"], now["notes"]) == ("failed", "what I read")


def test_a_run_out_of_time_leaves_its_notes_for_the_next_try(box):
    row = topic()
    call("dispatch")
    call("finish", run_id=answer("error", error="Claude did not finish within 30 minutes.", notes="half read"))
    assert (status(row), store.get_topic(row["id"])["notes"]) == ("failed", "half read")
    store.transition("topic", row["id"], "failed", "picked")
    call("dispatch")
    assert box.launched[1].files["notes.md"] == "half read"
    call("finish", run_id=answer("error", error="Claude Code stopped without an answer."))  # and none this time
    assert store.get_topic(row["id"])["notes"] == "half read"


def test_errors_from_the_sandbox_are_shown_short(box):
    row = topic()
    call("dispatch")
    call("finish", run_id=answer("error", error="Claude used all its steps.\n" + "x" * 1000))
    now = store.get_topic(row["id"])
    assert now["status"] == "failed" and now["error"].startswith("Claude used all its steps. xx") and len(now["error"]) == 300


# --- the Claude limit ---


def test_limit_keeps_the_place_and_the_notes(box):
    first, second = topic(1), topic(2)
    call("dispatch")
    until = at(120)
    run_id = answer("limit", resets_at=until, notes="so far")
    assert call("finish", run_id=run_id) == "limit, next: nothing to start"
    now = store.get_topic(first["id"])
    assert (now["status"], now["wait_reason"], now["retry_after"], now["notes"]) == ("picked", "claude", until, "so far")
    assert now["error"] == "" and status(second) == "picked" and store.get_run(run_id)["notes"] == ""
    store.transition("topic", first["id"], "picked", "picked", retry_after=at(-1))
    assert call("tick") == "started"
    assert box.launched[1].files["notes.md"] == "so far" and box.launched[1].input["topic"]["title"] == "Topic 1"


@pytest.mark.parametrize("resets_at", ["", "2020-01-01T00:00:00Z", "2999-01-01T00:00:00Z", "zzz"])
def test_limit_without_a_sensible_time_waits_half_an_hour(box, resets_at):
    row = topic()
    call("dispatch")
    call("finish", run_id=answer("limit", resets_at=resets_at))
    assert at(29) <= store.get_topic(row["id"])["retry_after"] <= at(31)


# --- tick ---


def test_idle_tick_is_cheap(box, monkeypatch):
    table, reads = store._table(), []
    monkeypatch.setattr(store, "_table", lambda: SimpleNamespace(
        query=lambda **k: reads.append(k) or table.query(**k), get_item=lambda **k: reads.append(k) or table.get_item(**k)))
    call("tick")
    assert len(reads) <= 6


def test_run_without_an_answer_expires(box):
    first, second = topic(1), topic(2)
    call("dispatch")
    run = store.open_runs()[0]
    assert call("tick") == "busy"  # still in time
    store.transition("run", run["id"], "running", "running", expires_at=at(-1))
    store._table().update_item(Key=store._LOCK, UpdateExpression="SET expires_at = :t", ExpressionAttributeValues={":t": at(-1)})
    assert call("tick") == "started"
    assert "did not answer in time" in store.get_topic(first["id"])["error"] and status(first) == "failed"
    assert box.killed == [run["sandbox_id"]] and store.get_run(run["id"])["status"] == "failed" and status(second) == "drafting"


def test_item_whose_writer_died_before_the_run_was_saved(box):
    row = topic(status="drafting", expires_at=at(-1))
    fine = topic(2, status="drafting", expires_at=at(5))
    call("tick")
    assert (status(row), status(fine)) == ("failed", "drafting")


def test_tick_does_not_fail_an_item_that_is_being_finished(box):
    row = topic()
    call("dispatch")
    run_id = answer()
    store.transition("run", run_id, "returned", "returned", finishing_until=at(5))
    store._table().update_item(Key={"pk": "TOPIC", "sk": row["id"]}, UpdateExpression="SET expires_at = :t",
                               ExpressionAttributeValues={":t": at(-1)})
    call("tick")
    assert status(row) == "drafting"


def test_tick_finishes_an_answer_whose_event_was_lost(box):
    row = topic()
    call("dispatch")
    answer()
    call("tick")
    assert status(row) == "drafted" and len(store.list_drafts()) == 1


# --- finding topics ---


def titles():
    return sorted(t["title"] for t in store.list_topics() if t["status"] == "suggested")


def test_discover_with_claude(box):
    store.put_settings(["Robots"], ["Hype"], 0)
    assert call("discover") == "started"
    sent, open_record = box.launched[0], store.latest_search()
    assert (sent.task["skill"], sent.task["model"], sent.input["my_topics"]) == ("find-topics", "haiku", ["Robots"])
    assert (open_record["by"], open_record["finished_at"], open_record["interests"]) == ("claude", "", {"always": ["Robots"], "skip": ["Hype"]})
    assert open_record["sources"] == ROWS and open_record["candidates"] == LISTED  # known before Claude has done anything
    assert call("discover") == "skipped: a search is already running"
    call("finish", run_id=answer(research=json.dumps({"queries": ["robots this week"], "pages": []})))
    assert titles() == ["Found"] and store.list_topics()[0]["relevance"] == "AI agents"
    assert store.list_topics()[0]["kind"] == "release" and store.list_topics()[0]["query"] == ""
    assert call("discover") == "skipped: topics were already found a few minutes ago"
    record = store.latest_search()
    assert record["id"] == open_record["id"] and record["finished_at"] and record["error"] == ""
    assert (record["ranked_by"], record["queries"]) == ("claude:haiku", ["robots this week"])
    assert [c["picked"] for c in record["candidates"]] == [True, False]


# --- the record of a search ---


def searches():
    return [store._plain(row) for row in store._newest("SEARCH", 50)]


def test_the_record_is_there_while_the_free_search_runs(box, monkeypatch):
    monkeypatch.setenv("AGENT_MODE", "free")
    real, during = worker.sources.shortlist, []
    monkeypatch.setattr(worker.sources, "shortlist", lambda *a: during.append((store.latest_search(), call("discover"))) or real(*a))
    call("discover")
    record, repeated = during[0]
    assert (record["by"], record["finished_at"], record["query"], record["candidates"]) == ("free", "", "", [])
    assert len(record["sources"]) == 15 and all(r["found"] is None and r["name"] for r in record["sources"])  # and "No Tavily key"
    assert repeated == "skipped: a search is already running"  # a second click makes no second search
    record = store.latest_search()
    assert record["finished_at"] and record["ranked_by"] == "free:model" and record["queries"] == store.get_settings()["always"]
    assert len(searches()) == 1 and call("discover").startswith("skipped") and len(searches()) == 1  # a skipped one leaves no record


def test_a_failed_search_says_so_in_its_record(box, monkeypatch):
    monkeypatch.setenv("AGENT_MODE", "free")

    def fail(known, models, settings, query, seen):
        seen["sources"] = [{**ROWS[0], "found": 0, "kept": 0, "error": "HTTP 500"}]
        raise PosterError("None of the news sources could be reached.")

    monkeypatch.setattr(worker.sources, "shortlist", fail)
    with pytest.raises(PosterError):
        call("discover")
    record = store.latest_search()
    assert record["finished_at"] and record["error"] == "None of the news sources could be reached."
    assert record["sources"][0]["error"] == "HTTP 500" and record["queries"] == []


@pytest.mark.parametrize("outcome", ["limit", "error"])
def test_one_record_when_the_free_models_take_over(box, outcome):
    call("discover")
    call("finish", run_id=answer(outcome, resets_at=at(60), research=json.dumps({"queries": ["by claude"]})))
    record = store.latest_search()
    assert len(searches()) == 1 and record["by"] == "free" and record["ranked_by"] == "free:model" and record["error"] == ""
    assert record["queries"] == ["by claude", *store.get_settings()["always"]] and record["finished_at"]


def test_no_record_breaks_a_run_from_before_there_were_records(box):
    call("discover")
    run = store.open_runs()[0]
    store._table().update_item(Key={"pk": "RUN", "sk": run["id"]}, UpdateExpression="REMOVE search_id, research")
    call("finish", run_id=answer("error", run=run, research="not json"))
    assert titles() == ["Free"]
    assert [row["sk"] for row in store._newest("PROGRESS", 9) if row["sk"] not in (run["id"], store.latest_search()["id"])] == []


# --- a search for exact words ---


def test_an_exact_search(box, monkeypatch):
    monkeypatch.setenv("AGENT_MODE", "free")
    assert call("discover") == "searched with the free models"
    assert call("discover", query=" Claude  Opus 5.6 ") == "searched with the free models"  # another search does not block it
    assert call("discover", query="claude opus 5.6").startswith("skipped")
    assert call("discover", query="gemini update") == "searched with the free models"
    assert call("discover").startswith("skipped")
    assert sorted(t["query"] for t in store.list_topics()) == ["", "Claude Opus 5.6", "gemini update"]
    assert sorted(r["query"] for r in searches()) == ["", "Claude Opus 5.6", "gemini update"]


def test_my_topic_in_a_normal_search_does_not_block_a_search_for_it(box, monkeypatch):
    monkeypatch.setenv("AGENT_MODE", "free")
    monkeypatch.setattr(worker.sources, "shortlist", lambda *a: [{**FOUND, "query": "gemini update"}])
    call("discover")
    assert store.list_topics()[0]["query"] == "gemini update"
    assert call("discover", query="gemini update") == "searched with the free models"


def test_an_exact_search_never_uses_claude(box, monkeypatch):
    """In claude mode too: eight new topics would otherwise eat eight of the day's runs."""
    assert call("discover") == "started" and len(box.launched) == 1  # and it does not wait for a run either
    topic(retry_after=at(60), wait_reason="claude")
    lock = store.get_lock()
    for n in range(8):
        assert call("discover", query=f"topic {n}") == "searched with the free models"
    assert len(box.launched) == 1 and store.count_runs_today() == 1 and store.get_lock() == lock
    assert {r["by"] for r in searches() if r["query"]} == {"free"} and all(r["finished_at"] for r in searches() if r["query"])
    call("finish", run_id=answer())  # the normal search closes its own record, not the newest one
    assert all(r["finished_at"] for r in searches()) and [r["by"] for r in searches() if not r["query"]] == ["claude"]


def test_an_exact_search_that_finds_nothing_is_no_failure(box, monkeypatch):
    monkeypatch.setattr(worker.sources, "shortlist", lambda known, models, settings, query, seen: seen.update(candidates=LISTED[1:]) or [])
    call("discover", query="quantum knitting")
    record = store.latest_search()
    assert record["finished_at"] and record["error"] == "" and not any(c["picked"] for c in record["candidates"])
    assert store.list_topics() == []


def test_what_an_exact_search_may_bring_back(box):
    rows = [("a", "suggested", ""), ("b", "skipped", ""), ("c", "picked", ""), ("d", "drafted", ""), ("e", "suggested", "Opus")]
    for title, state, query in rows:
        store.put_topic({"title": title, "status": state, "query": query, "sources": []})
    store.put_draft({"topic_title": "f", "kind": "release", "status": "posted"})
    assert sorted(t["title"] for t in worker._known("opus")) == ["c", "d", "e", "f"]  # "e" is already listed under it
    assert sorted(t["title"] for t in worker._known()) == ["a", "b", "c", "d", "e", "f"]


# --- how a draft was researched ---


def test_the_draft_shows_what_claude_searched_and_read(box):
    row = topic(kind="release")
    call("dispatch")
    assert box.launched[0].input["topic"]["kind"] == "release"
    call("finish", run_id=answer(research=json.dumps({**SEEN, "pages": [*SEEN["pages"], {"url": "javascript:x", "read": True}]})))
    made = store.list_drafts()[0]
    assert made["research"] == {**SEEN, "facts": 1} and made["kind"] == "release" and status(row) == "drafted"
    assert store.get_topic(row["id"])["research"] == {}


def test_research_adds_up_over_several_tries(box):
    row = topic()
    call("dispatch")
    call("finish", run_id=answer("limit", resets_at=at(-1), notes="n", research=json.dumps({"queries": ["first"], "pages": []})))
    assert store.get_topic(row["id"])["research"] == {"queries": ["first"], "pages": [], "facts": 0}
    store.transition("topic", row["id"], "picked", "picked", retry_after="")
    call("dispatch")
    call("finish", run_id=answer(research=json.dumps(SEEN)))
    assert store.list_drafts()[0]["research"] == {**SEEN, "queries": ["first", "opus 5.6"], "facts": 1}


def test_the_draft_shows_the_research_of_the_free_models(box):
    row = topic(status="drafting")
    call("free", kind="topic", id=row["id"], version=row["version"])
    made = store.list_drafts()[0]
    assert made["research"] == {**SEEN, "facts": 1}
    failed = topic(2, status="drafting")
    box_error = PosterError("No model answered")

    def refuse(*args):
        raise box_error

    worker.writer.write, before = refuse, worker.writer.write
    try:
        call("free", kind="topic", id=failed["id"], version=failed["version"])
    finally:
        worker.writer.write = before
    assert store.get_topic(failed["id"])["research"]["queries"] == ["opus 5.6"]


def test_a_list_of_models_is_not_given_to_the_writer(box):
    topic(sources=[{"title": "L", "url": "https://openrouter.ai/a/b"}, {"title": "S", "url": "https://s.com"}])
    call("dispatch")
    assert [s["url"] for s in box.launched[0].input["links"]] == ["https://s.com"]


# --- finding topics when something is in the way ---


@pytest.mark.parametrize("outcome", ["limit", "error"])
def test_failed_discover_uses_the_free_search_after_the_next_start(box, monkeypatch, outcome):
    order = []
    monkeypatch.setattr(worker.sources, "shortlist", lambda *a: order.append(len(box.launched)) or [dict(FOUND)])
    call("discover")
    row = topic()
    call("finish", run_id=answer(outcome, resets_at=at(60)))
    if outcome == "limit":  # the limit is shared, so the line waits too
        assert store.get_topic(row["id"])["wait_reason"] == "claude" and order == [1]
    else:
        assert status(row) == "drafting" and order == [2]
    assert titles() == ["Found"]


def test_bad_discover_uses_the_free_search(box, monkeypatch):
    def refuse(*args):
        raise PosterError("nothing usable")

    monkeypatch.setattr(worker.sources, "accept", refuse)
    call("discover")
    call("finish", run_id=answer())
    assert titles() == ["Free"]


def test_expired_discover_uses_the_free_search(box):
    call("discover")
    store.transition("run", store.open_runs()[0]["id"], "running", "running", expires_at=at(-1))
    call("tick")
    assert titles() == ["Free"] and store.open_runs() == [] and len(box.killed) == 1


@pytest.mark.parametrize("why", ["sandbox", "cap", "held", "busy"])
def test_discover_falls_back_at_once_when_claude_cannot_start(box, monkeypatch, why):
    if why == "sandbox":
        box.fail["create"] = RuntimeError()
    if why == "cap":
        monkeypatch.setenv("MAX_RUNS_PER_DAY", "0")
    if why == "held":
        topic(retry_after=at(10), wait_reason="claude")
    if why == "busy":
        topic()
        call("dispatch")
    assert call("discover") == "searched with the free models"
    assert titles() == ["Free"] and len(box.launched) == (why == "busy")


def test_own_topic_does_not_block_discovery(box):
    store.put_topic({"title": "Mine", "status": "drafted", "own": True, "sources": []})
    assert call("discover") == "started"


# --- who writes: the owner's switch, or their choice for one item ---


def switch(writer):
    settings = store.get_settings()
    assert store.put_settings(settings["always"], settings["skip"], settings["version"], writer)


def codes(id):
    return [step["code"] for step in store.get_progress(id)]


def test_the_switch_counts_from_the_next_run_on(box):
    first, second = topic(1), topic(2)
    assert call("dispatch") == "started"
    switch("free")
    assert call("dispatch") == "written with the free models"  # while Claude still works on the first
    assert (status(first), status(second)) == ("drafting", "drafted")
    call("finish", run_id=answer())  # what began with Claude ends with Claude
    assert status(first) == "drafted" and len(box.killed) == 1
    assert sorted(d["model"] for d in store.list_drafts()) == ["claude:sonnet", "m"]
    switch("claude")
    topic(3)
    assert call("dispatch") == "started" and len(box.launched) == 2


def test_the_choice_for_one_item_wins_over_the_switch(box):
    ours, theirs = topic(1, writer="free"), topic(2)
    assert call("dispatch") == "started, written with the free models"
    assert (status(ours), status(theirs)) == ("drafted", "drafting")
    switch("free")
    call("finish", run_id=answer())
    topic(3, writer="claude")
    assert call("dispatch") == "started"


def test_an_item_that_waits_for_claudes_limit_can_move_to_the_free_models(box):
    waiting, other = topic(1, retry_after=at(60), wait_reason="claude"), topic(2)
    assert call("dispatch") == "nothing to start"  # the limit holds all of Claude's items
    store.transition("topic", other["id"], "picked", "picked", writer="free")
    assert call("dispatch") == "written with the free models" and (status(waiting), status(other)) == ("picked", "drafted")
    switch("free")
    call("tick")
    assert status(waiting) == "drafted" and box.launched == []


def test_without_claude_no_choice_can_start_it(box, monkeypatch):
    monkeypatch.setenv("AGENT_MODE", "free")
    row = topic(writer="claude")
    assert call("dispatch") == "written with the free models" and status(row) == "drafted" and box.launched == []


def test_the_search_follows_the_switch(box):
    switch("free")
    assert call("discover") == "searched with the free models" and box.launched == []


def test_no_free_draft_is_begun_without_time_for_it(box):
    switch("free")
    row = topic()
    late = SimpleNamespace(get_remaining_time_in_millis=lambda: 200_000)
    assert worker.handler({"action": "dispatch"}, late)["result"] == "nothing to start" and status(row) == "picked"


# --- what the page can say meanwhile ---


def test_the_steps_of_a_draft_by_claude(box):
    row = topic()
    call("dispatch")
    assert store.get_progress(row["id"])[-1]["detail"] == {"model": "Sonnet"} and codes(row["id"]) == ["claude_starting"]
    call("finish", run_id=answer())
    made = store.list_drafts()[0]
    assert codes(made["id"]) == ["claude_starting", "claude_done", "drawing", "ready"]  # the check itself is a fake here
    assert store.get_progress(made["id"])[2]["detail"] == {"slides": 1, "world": "cables"}
    assert codes(row["id"]) == ["claude_starting", "claude_done", "drawing"]


def test_the_steps_when_something_is_in_the_way(box, monkeypatch):
    row = topic()
    call("dispatch")
    call("finish", run_id=answer("limit", resets_at=at(60)))
    assert codes(row["id"]) == ["claude_starting", "claude_limit"] and store.get_progress(row["id"])[-1]["detail"] == {"until": store.get_topic(row["id"])["retry_after"]}
    store.transition("topic", row["id"], "picked", "picked", retry_after="")
    box.fail["create"] = RuntimeError()
    call("dispatch")
    assert codes(row["id"])[2:] == ["claude_starting", "claude_unavailable"]
    box.fail.clear()
    store.transition("topic", row["id"], "picked", "picked", retry_after="")
    call("dispatch")
    call("finish", run_id=answer("error"))
    assert codes(row["id"])[4:] == ["claude_starting", "claude_failed", "failed"]
    second = topic(2)
    monkeypatch.setenv("MAX_RUNS_PER_DAY", "0")
    call("dispatch")
    assert codes(second["id"]) == ["claude_daily_cap"]


def test_the_steps_of_a_run_that_never_answered(box):
    row = topic()
    call("dispatch")
    store.transition("run", store.open_runs()[0]["id"], "running", "running", expires_at=at(-1))
    call("tick")
    assert codes(row["id"]) == ["claude_starting", "claude_failed", "failed"]


def test_the_steps_of_a_search(box):
    call("discover")
    first = store.latest_search()["id"]
    assert codes(first) == ["claude_starting"]
    call("finish", run_id=answer("error"))
    assert codes(first) == ["claude_starting", "claude_failed", "free_instead", "search_done"]
    assert store.get_progress(first)[-1]["detail"] == {"topics": 1}


def test_a_check_that_fails_is_noted(box, monkeypatch):
    def refuse(*args):
        raise PosterError("No model answered")

    monkeypatch.setattr(worker.writer, "verify", refuse)
    switch("free")
    topic()
    call("dispatch")
    assert codes(store.list_drafts()[0]["id"]) == ["drawing", "check_failed", "ready"]


# --- the free models ---


def test_free_topic(box):
    row = topic(status="drafting")
    call("free", kind="topic", id=row["id"], version=row["version"])
    made = store.list_drafts()[0]
    assert (made["status"], made["topic_id"], made["text"], made["model"]) == ("ready", row["id"], "New text", "m")
    assert made["unproven"] == UNPROVEN and made["claims"][0]["supported"] is True  # these are verified like Claude's
    assert (made["pattern"], made["hook"], made["title"]) == ("hidden-cost", "New", "Name")
    assert status(row) == "drafted" and box.launched == []
    assert call("free", kind="topic", id=row["id"], version=row["version"]).startswith("skipped")
    assert len(store.list_drafts()) == 1


def test_free_redraft_reuses_the_facts(box, monkeypatch):
    seen = []
    monkeypatch.setattr(worker.research, "research", lambda *a: pytest.fail("must not search again"))
    monkeypatch.setattr(worker.writer, "write", lambda *a: seen.append(a) or dict(POST))
    facts = [*FACTS, {**FACTS[0], "fact": "g"}]
    row = draft(status="drafting", facts=facts)
    call("free", kind="draft", id=row["id"], version=row["version"])
    assert status(row) == "ready" and seen[0][1] == facts and seen[0][3]["text"] == "Old" and seen[0][4:6] == ("shorter", [])


def test_a_single_kept_fact_is_not_enough_to_skip_the_search(box, monkeypatch):
    more, seen = [*FACTS, {**FACTS[0], "fact": "g"}], []
    monkeypatch.setattr(worker.research, "research", lambda *a: more)
    monkeypatch.setattr(worker.writer, "write", lambda *a: seen.append(a[1]) or dict(POST))
    row = topic(status="drafting", facts=FACTS)
    call("free", kind="topic", id=row["id"], version=row["version"])
    assert seen == [more]


def test_free_failure_is_shown_and_keeps_the_old_version(box, monkeypatch):
    def refuse(*args):
        raise PosterError("No model answered")

    monkeypatch.setattr(worker.writer, "write", refuse)
    row, other = draft(status="drafting"), topic(status="drafting")
    call("free", kind="draft", id=row["id"], version=row["version"])
    call("free", kind="topic", id=other["id"], version=other["version"])
    now = store.get_draft(row["id"])
    assert (now["status"], now["error"], now["text"]) == ("failed", "No model answered", "Old")
    assert store.get_topic(other["id"])["error"] == "No model answered" and len(store.list_drafts()) == 1


def test_free_mode_never_touches_e2b(aws, box, monkeypatch):
    monkeypatch.setenv("AGENT_MODE", "free")
    for name in ("create", "launch", "kill"):
        monkeypatch.setattr(box, name, lambda *a: pytest.fail("E2B was used"))
    first, second = topic(1), topic(2, retry_after=at(60), wait_reason="claude")
    store.put_run({"kind": "draft", "item_id": "x", "item_version": 1, "status": "running", "sandbox_id": "s", "expires_at": at(-1)})
    assert call("dispatch") == "written with the free models"
    assert (status(first), status(second)) == ("drafted", "picked")
    call("tick")
    assert status(second) == "drafted" and store.open_runs() == [] and store.get_lock() is None
    assert call("discover") == "searched with the free models"


def test_unknown_events(box):
    for event in ({"action": "publish"}, {}, {"action": "free", "kind": "run", "id": "x", "version": 1}):
        with pytest.raises(ValueError):
            worker.handler(event)


def test_deadline_leaves_time_to_record_a_failure():
    import time

    context = SimpleNamespace(get_remaining_time_in_millis=lambda: 100_000)
    assert worker._deadline(context) - time.monotonic() == pytest.approx(55, abs=1)
