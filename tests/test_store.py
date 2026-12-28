import re
import time

import pytest

from poster import store

pytestmark = pytest.mark.usefixtures("aws")


def test_new_id_format():
    assert re.fullmatch(r"\d{14}-[0-9a-f]{6}", store.new_id())


def test_topic_round_trip_has_plain_values():
    saved = store.put_topic({"title": "A", "score": 81, "sources": [{"title": "s", "url": "u"}], "status": "suggested"})
    got = store.get_topic(saved["id"])
    assert got == saved
    assert type(got["score"]) is int and type(got["version"]) is int
    assert got["version"] == 1 and got["ttl"] > time.time()
    assert got["created_at"].endswith("Z") and got["updated_at"].endswith("Z")
    assert "pk" not in got and "sk" not in got


def test_missing_items_are_none():
    assert store.get_topic("x") is None
    assert store.get_draft("x") is None


def test_lists_are_newest_first_separate_and_limited():
    for n in range(5):
        store.put_topic({"id": f"2026010100000{n}-aaaaaa", "status": "suggested"})
    store.put_draft({"id": "20260101000009-bbbbbb", "status": "ready"})
    assert [t["id"][13] for t in store.list_topics()] == list("43210")
    assert [t["id"][13] for t in store.list_topics(limit=2)] == list("43")
    drafts = store.list_drafts()
    assert len(drafts) == 1 and "ttl" not in drafts[0]


def test_transition_moves_once():
    id = store.put_topic({"status": "suggested", "error": "old"})["id"]
    moved = store.transition("topic", id, ["suggested", "failed"], "picked", note="n", error="")
    assert (moved["status"], moved["version"], moved["note"], moved["error"]) == ("picked", 2, "n", "")
    assert moved == store.get_topic(id)
    assert store.transition("topic", id, ["suggested", "failed"], "picked") is None


def test_transition_checks_version_and_same_status_claims_work_once():
    id = store.put_draft({"status": "drafting"})["id"]
    assert store.transition("draft", id, "drafting", "drafting", expect_version=9) is None
    assert store.transition("draft", id, "drafting", "drafting", expect_version=1)["version"] == 2
    assert store.transition("draft", id, "drafting", "drafting", expect_version=1) is None


def test_transition_does_not_create_missing_items():
    assert store.transition("draft", "20260101000000-aaaaaa", ["ready"], "approved") is None
    assert store.list_drafts() == []


def test_files():
    first = store.save_file("d1", "1.png", b"png-1", "image/png")
    second = store.save_file("d1", "1.png", b"png-2", "image/png")
    saved = store._s3().get_object(Bucket="test-bucket", Key=first)
    assert first != second and saved["Body"].read() == b"png-1" and saved["ContentType"] == "image/png"
    assert "immutable" in saved["CacheControl"]
    url = store.file_url(first)
    assert url.startswith("https://test-bucket.s3.us-east-1.amazonaws.com/images/d1/")
    assert "X-Amz-Signature=" in url and "X-Amz-Expires=3600" in url
    assert "response-content-disposition" not in url
    download = store.file_url(first, download_as="post.pdf")
    assert "response-content-disposition=attachment%3B%20filename%3D%22post.pdf%22" in download


def test_login_failure_counter():
    assert store.login_failures("w") == 0
    assert [store.count_login_failure("w", 60) for _ in range(3)] == [1, 2, 3]
    assert store.login_failures("w") == 3


def drafts(*statuses):
    """Saves drafts, oldest first, with ids that sort in that order."""
    for n, status in enumerate(statuses):
        store.put_draft({"id": f"20260101{n:06d}-aaaaaa", "status": "ready", "text": str(n)})
        if status != "ready":
            store.transition("draft", f"20260101{n:06d}-aaaaaa", "ready", status)


def test_undecided_drafts_stay_listed_however_old():
    drafts("waiting", "ready", "rejected", *["posted"] * 45, "failed")
    listed = store.list_drafts()
    assert [d["status"] for d in listed] == ["failed", *["posted"] * 40, "ready", "waiting"]
    assert [d["id"] for d in listed] == sorted((d["id"] for d in listed), reverse=True)
    assert set(listed[-1]) == {"id", "status", "text", "version", "created_at", "updated_at"}


def test_undecided_drafts_do_not_push_out_each_other_or_history():
    drafts("posted", "waiting", *["failed"] * 45)
    assert len(store.list_drafts()) == 47
    assert len(store.list_drafts(limit=1)) == 47


def test_decided_drafts_leave_the_undecided_list():
    drafts("ready", "posted", "posted")
    assert len(store.list_drafts(limit=1)) == 2
    store.transition("draft", "20260101000000-aaaaaa", "ready", "rejected")
    assert [d["status"] for d in store.list_drafts(limit=1)] == ["posted"]


def test_a_decision_stands_when_its_marker_cannot_be_closed(monkeypatch):
    drafts("ready", "posted")
    monkeypatch.setitem(store._OPEN_PK, "draft", None)  # makes the marker write fail
    assert store.transition("draft", "20260101000000-aaaaaa", "ready", "posted")["status"] == "posted"
    monkeypatch.undo()
    assert len(store.list_drafts(limit=1)) == 1


def topic(second, status="picked", **fields):
    return store.put_topic({"id": f"202601010000{second:02d}-aaaaaa", "status": status, **fields})


def test_open_topics_stay_listed_however_old():
    topic(1, "suggested")
    store.transition("topic", "20260101000001-aaaaaa", "suggested", "picked")
    topic(2, "failed")
    topic(3, "suggested")
    topic(4, "picked")
    store.transition("topic", "20260101000004-aaaaaa", "picked", "drafted")
    topic(5, "suggested")
    assert [t["status"] for t in store.list_topics(limit=1)] == ["suggested", "failed", "picked"]


def test_line_is_ordered_by_approval_across_topics_and_redrafts():
    topic(1, approved_at="2026-01-02T00:00:03Z")
    topic(2, approved_at="2026-01-02T00:00:01Z")
    topic(3, "drafting", approved_at="2026-01-01T00:00:00Z")
    store.put_draft({"id": "20260101000009-dddddd", "status": "waiting", "requested_at": "2026-01-02T00:00:02Z",
                     "approved_at": "2020-01-01T00:00:00Z"})
    store.put_draft({"status": "ready"})
    assert [(i["kind"], i["id"][12:14]) for i in store.waiting()] == [("topic", "02"), ("draft", "09"), ("topic", "01")]
    first = store.next_waiting()
    assert (first["kind"], first["id"], first["version"]) == ("topic", "20260101000002-aaaaaa", 1)


def test_nothing_starts_before_retry_after_and_the_place_is_kept():
    first = topic(1, approved_at="2026-01-01T00:00:01Z")
    topic(2, approved_at="2026-01-01T00:00:02Z")
    store.transition("topic", first["id"], "picked", "drafting")
    store.transition("topic", first["id"], "drafting", "picked", wait_reason="claude", retry_after="2026-01-01T14:30:00Z")
    assert store.next_waiting("2026-01-01T14:29:59Z") is None
    assert store.next_waiting("2026-01-01T14:30:00Z")["id"] == first["id"]


def test_empty_line():
    assert store.waiting() == [] and store.next_waiting() is None and store.expired() == []


def test_expired_items():
    topic(1, "drafting", expires_at="2026-01-01T00:20:00Z")
    topic(2, "picked", expires_at="2026-01-01T00:20:00Z")
    topic(3, "drafting")
    store.put_draft({"id": "20260101000009-dddddd", "status": "drafting", "expires_at": "2026-01-01T00:30:00Z"})
    assert store.expired("2026-01-01T00:20:00Z") == []
    assert [i["kind"] for i in store.expired("2026-01-01T00:25:00Z")] == ["topic"]
    assert [i["kind"] for i in store.expired()] == ["topic", "draft"]


def test_lock_is_held_by_one_run_at_a_time():
    later, past = "2999-01-01T00:00:00Z", "2020-01-01T00:00:00Z"
    assert store.get_lock() is None
    assert store.take_lock("a", later)
    assert not store.take_lock("b", later) and not store.take_lock("a", later)
    assert store.get_lock() == {"run_id": "a", "expires_at": later}
    assert not store.release_lock("b")
    assert store.release_lock("a") and not store.release_lock("a")
    assert store.get_lock() is None
    assert store.take_lock("b", past)
    assert store.get_lock() is None and store.take_lock("c", later)
    assert not store.release_lock("b") and store.get_lock()["run_id"] == "c"


def test_runs():
    run = store.put_run({"kind": "draft", "item_id": "t", "status": "running", "result": ""})
    assert store.get_run(run["id"]) == run and run["ttl"] > time.time() + 13 * 86400
    store.put_run({"id": "20200101000000-aaaaaa", "status": "running"})
    assert [r["id"] for r in store.open_runs()] == [run["id"], "20200101000000-aaaaaa"]
    assert store.count_runs_today() == 1
    assert store.transition("run", run["id"], "running", "returned", result="{}")["result"] == "{}"
    assert store.transition("run", run["id"], "running", "returned", result="late") is None
    assert len(store.open_runs()) == 2
    store.transition("run", run["id"], "returned", "done")
    assert len(store.open_runs()) == 1 and store.count_runs_today() == 1


def test_settings_start_with_defaults_and_refuse_old_versions():
    assert store.get_settings() == {"always": store.DEFAULT_ALWAYS, "skip": store.DEFAULT_SKIP, "writer": "claude", "version": 0}
    assert store.DEFAULT_ALWAYS == ["new claude model", "chatgpt update", "gemini update", "new ai tools"]
    assert store.put_settings(["Robots"], [], 0) == {"always": ["Robots"], "skip": [], "writer": "claude", "version": 1}
    assert store.put_settings(["x"], [], 0) is None
    assert store.put_settings([], ["Hype"], 1)["version"] == 2
    assert store.put_settings(["x"], [], 1) is None
    assert store.get_settings() == {"always": [], "skip": ["Hype"], "writer": "claude", "version": 2}  # emptied on purpose


@pytest.mark.parametrize("more,kept", [
    (["AI agents", "New models", "Developer tools", "Practical business uses"], []),
    (["ai agents", "Robots", "New AI tools", "Chips"], ["Robots", "Chips"]),
    ([str(n) for n in range(9)], ["0", "1", "2", "3"]),
])  # fmt: skip
def test_settings_from_before_my_topics_keep_the_owners_own_entries(more, kept):
    old = {**store._SETTINGS, "more": more, "skip": ["Hype"], "version": 3, "updated_at": "2026-12-26T00:00:00Z"}
    store._table().put_item(Item=old)
    assert store.get_settings() == {"always": store.DEFAULT_ALWAYS + kept, "skip": ["Hype"], "writer": "claude", "version": 3}
    assert store.put_settings(["Robots"], ["Hype"], 3)["version"] == 4
    assert store.get_settings()["always"] == ["Robots"]


def test_the_writing_prompt_keeps_its_versions():
    parts = {"instructions": "", "patterns": "", "voice": ""}
    assert store.get_prompt() == {**parts, "version": 0, "saved_at": "", "versions": []}
    assert store.get_prompt(0) is None and store.get_prompt(1) is None
    first = store.put_prompt({**parts, "voice": "one"}, 0)
    assert (first["version"], first["versions"][0]["changed"]) == (1, ["voice"])
    assert store.put_prompt({**parts, "voice": "late"}, 0) is None
    assert store.get_prompt(1)["voice"] == "one" and "versions" not in store.get_prompt(1)
    for n in range(2, 24):
        saved = store.put_prompt({**parts, "voice": f"text {n}"}, n - 1)
    assert store.get_prompt() == saved and [v["version"] for v in saved["versions"]] == list(range(23, 3, -1))
    assert store.get_prompt(4)["voice"] == "text 4" and store.get_prompt(3) is None and store.get_prompt(23)["voice"] == "text 23"
    old = store._table().get_item(Key=store._prompt_key(3))
    assert old["Item"]["ttl"] <= time.time()


def test_two_saves_at_once_keep_the_first(monkeypatch):
    parts = {"instructions": "", "patterns": "", "voice": ""}
    store.put_prompt({**parts, "voice": "one"}, 0)
    seen = store.get_prompt()
    assert store.put_prompt({**parts, "voice": "two"}, 1)["version"] == 2
    monkeypatch.setattr(store, "get_prompt", lambda: seen)  # the second one read it before the first one saved
    assert store.put_prompt({**parts, "voice": "other"}, 1) is None
    monkeypatch.undo()
    assert [store.get_prompt(n)["voice"] for n in (1, 2)] == ["one", "two"]


def test_who_writes(monkeypatch):
    monkeypatch.delenv("AGENT_MODE", raising=False)
    assert (store.writer_of(), store.writer_of({"writer": "free"}), store.writer_of({"writer": ""})) == ("claude", "free", "claude")
    store.put_settings([], [], 0, "free")
    assert (store.writer_of(), store.writer_of({"writer": "claude"}), store.writer_of({})) == ("free", "claude", "free")
    monkeypatch.setenv("AGENT_MODE", "free")
    assert store.writer_of({"writer": "claude"}) == "free" and not store.claude_possible()


def test_a_limit_of_claude_does_not_hold_the_free_models(monkeypatch):
    monkeypatch.delenv("AGENT_MODE", raising=False)
    topic(1, approved_at="2026-01-01T00:00:01Z", retry_after="2999-01-01T00:00:00Z")
    topic(2, approved_at="2026-01-01T00:00:02Z")
    topic(3, approved_at="2026-01-01T00:00:03Z", writer="free")
    first = store.next_waiting()
    assert (first["id"], first["writer"]) == ("20260101000003-aaaaaa", "free") and store.next_waiting(writer="claude") is None
    assert store.next_waiting("3000-01-01T00:00:00Z")["writer"] == "claude"
    store.put_settings([], [], 0, "free")
    assert store.next_waiting()["id"] == "20260101000001-aaaaaa"


def test_progress_steps():
    id = store.put_topic({"status": "drafting"})["id"]
    assert store.get_progress(id) == []
    store.new_progress(id)
    store.add_step(id, "claude_starting", model="Sonnet", secret="x")
    for pages in (1, 5):
        store.add_step(id, "claude_reading", pages=pages, searches=2)
    steps = store.get_progress(id)
    assert [(s["code"], s["detail"]) for s in steps] == [
        ("queued", {}), ("claude_starting", {"model": "Sonnet"}), ("claude_reading", {"pages": 5, "searches": 2})]  # fmt: skip
    assert store.get_topic(id)["version"] == 1
    store.add_step(id, "model_busy", model="<b>web text</b>", next="Gemini Flash-Lite")
    assert store.get_progress(id)[-1]["detail"] == {"next": "Gemini Flash-Lite"}
    assert store.copy_progress(id, "other") and store.get_progress("other") == store.get_progress(id)
    for _ in range(40):
        store.add_step(id, "checking", facts=3)
    assert len(store.get_progress(id)) == 30
    store.new_progress(id)
    assert [s["code"] for s in store.get_progress(id)] == ["queued"]


def test_progress_never_stops_the_work(monkeypatch):
    assert store.add_step("x", "no such code") is False and store.copy_progress("nothing", "x") is False
    monkeypatch.setattr(store, "_table", lambda: None)
    assert store.add_step("x", "ready") is False and store.new_progress("x") is False


def test_steps_written_at_the_same_time_are_all_kept(monkeypatch):
    store.new_progress("x")
    real, slow = store._progress, []

    def progress(id):
        found = real(id)
        if not slow:
            slow.append(1)
            store.add_step(id, "claude_done")  # somebody else gets in between
        return found

    monkeypatch.setattr(store, "_progress", progress)
    assert store.add_step("x", "ready")
    assert [s["code"] for s in store.get_progress("x")] == ["queued", "claude_done", "ready"]


def test_searches():
    assert store.latest_search() is None and store.update_search(store.new_id(), error="x") is None
    assert store.latest_search() is None  # an update never makes a new row
    store.put_search({"id": "20260101000000-ffffff", "by": "free", "finished_at": "2026-01-01T00:01:00Z"})
    search = store.put_search({"by": "claude", "interests": {"always": ["Robots"], "skip": []}, "sources": [], "candidates": []})
    assert search["finished_at"] == "" and search["error"] == "" and search["started_at"].endswith("Z")
    assert search["ttl"] > time.time() + 13 * 86400
    assert store.latest_search() == search
    done = store.update_search(
        search["id"], finished_at="2026-01-02T00:00:00Z", queries=["new models"], error="",
        sources=[{"name": "A", "url": "https://a.example", "found": 3, "kept": 0, "error": "refused (403)"}],
    )  # fmt: skip
    assert store.latest_search() == done
    assert (done["by"], done["interests"]["always"], done["sources"][0]["found"]) == ("claude", ["Robots"], 3)


def test_a_search_keeps_at_most_60_stories_and_every_picked_one():
    stories = [{"title": str(n), "picked": n >= 70} for n in range(75)]
    first = store.put_search({"candidates": stories})["candidates"]
    assert store.update_search(store.latest_search()["id"], candidates=stories)["candidates"] == first
    assert len(first) == 60 and [s["title"] for s in first[:6]] == ["70", "71", "72", "73", "74", "0"]


# --- skills ---


def skill(name="plain-words", text="Use short words.", job="both", **more):
    return {"name": name, "title": name.title(), "description": "", "when": "", "for": job, "files": {"SKILL.md": text}, **more}


def test_a_skill_from_the_first_save_to_its_deletion():
    assert store.list_skills() == store.skills_for("draft") == [] and store.get_skill("plain-words") is None
    first = store.put_skill(skill(source_url="https://github.com/a/b"), 0)
    assert (first["version"], first["on"], first["files"]) == (1, False, {"SKILL.md": "Use short words."})
    assert store.put_skill(skill(), 0) is None and store.put_skill(skill(), 7) is None and store.switch_skill("plain-words", True, 7) is None
    assert store.switch_skill("plain-words", True, 1)["on"]
    second = store.put_skill(skill(text="é"), 1)
    assert second["on"] and [v["version"] for v in second["versions"]] == [2, 1]
    assert store.get_skill("plain-words", 1)["files"] == first["files"] and store.get_skill("plain-words", 3) is None
    [listed] = store.list_skills()
    assert listed["sizes"] == {"SKILL.md": 2} and "files" not in listed
    assert store.skills_for("draft") == store.skills_for("topics") == [{**skill(text="é"), "version": 2}]
    assert not store.delete_skill("plain-words", 1) and store.delete_skill("plain-words", 2) and not store.delete_skill("plain-words", 2)
    assert store.list_skills() == store.skills_for("draft") == [] and store.get_skill("plain-words") is None
    rows = store._table().query(KeyConditionExpression="pk = :pk", ExpressionAttributeValues={":pk": "SKILL"})["Items"]
    texts = [row for row in rows if row["sk"] != "index"]
    assert len(texts) == 2 and all(row["files"] == {} and row["ttl"] <= time.time() for row in texts)
    again = store.put_skill(skill(), 0)
    assert again["version"] == 3 and not again["on"]  # a draft that names version 1 never means this one


def test_skills_are_given_only_for_their_job():
    for name, job in (("b", "draft"), ("a", "both"), ("c", "topics")):
        store.put_skill(skill(name, job=job), 0)
        store.switch_skill(name, True, 1)
    store.put_skill(skill("off"), 0)
    assert [s["name"] for s in store.skills_for("draft")] == ["a", "b"] and [s["name"] for s in store.skills_for("topics")] == ["a", "c"]


def test_the_limits_of_skills():
    for n in range(12):
        store.put_skill(skill(f"s{n}", text="x" * 24_000), 0)
    with pytest.raises(store.SkillLimit, match="at most 12"):
        store.put_skill(skill("one-more"), 0)
    for n in range(4):
        store.switch_skill(f"s{n}", True, 1)
    with pytest.raises(store.SkillLimit, match="100 KB"):
        store.switch_skill("s4", True, 1)
    with pytest.raises(store.SkillLimit, match="100 KB"):
        store.put_skill(skill("s0", text="x" * 30_000), 1)
    assert store.get_skill("s0")["version"] == 1
    for n in range(5, 7):
        store.put_skill(skill(f"s{n}"), 1)
    store.switch_skill("s5", True, 2)
    with pytest.raises(store.SkillLimit, match="At most 5"):
        store.switch_skill("s6", True, 2)
    assert len(store.skills_for("draft")) == 5


def test_only_the_newest_versions_of_a_skill_are_kept():
    for n in range(12):
        saved = store.put_skill(skill(text=f"text {n + 1}"), n)
    assert [v["version"] for v in saved["versions"]] == list(range(12, 2, -1))
    assert store.get_skill("plain-words", 2) is None and store.get_skill("plain-words", 3)["files"] == {"SKILL.md": "text 3"}


def test_two_changes_of_skills_at_once(monkeypatch):
    store.put_skill(skill("a"), 0)
    real, between = store._conditional_update, [lambda: store.put_skill(skill("b"), 0)]

    def slow(**update):
        if between:
            between.pop()()  # somebody else is faster
        return real(**update)

    monkeypatch.setattr(store, "_conditional_update", slow)
    assert store.put_skill(skill("a", text="new"), 1)["version"] == 2  # another skill does not matter
    assert [s["name"] for s in store.list_skills()] == ["a", "b"]
    between.append(lambda: store.put_skill(skill("a", text="theirs"), 2))
    assert store.put_skill(skill("a", text="mine"), 2) is None
    assert store.get_skill("a")["files"] == {"SKILL.md": "theirs"}
