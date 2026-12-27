"""The local program from the page to a finished draft, without a real key, model or sandbox."""

import socket
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import local_app  # noqa: E402
import run_local  # noqa: E402
import sample_stories as samples  # noqa: E402

from poster import api, auth, config, llm, sandbox, slides, store, worker  # noqa: E402

KEYS = {"openrouter_api_key": "or-secret", "gemini_api_key": "ge-secret", "tavily_api_key": "ta-secret"}


@pytest.fixture(autouse=True)
def nothing_stays_changed(monkeypatch):
    """The local programs replace functions for good; put them back after each test."""
    for module, names in ((store, ("_table", "_s3", "file_url", "save_file", "read_file")), (config, ("_ssm", "secret")), (sandbox, ("launch",)),
                          (api, ("_lambda_client", "_invoke_worker")), (auth, ("COOKIE", "KNOWN_COOKIE", "_N"))):
        for name in names:
            monkeypatch.setattr(module, name, getattr(module, name))
    monkeypatch.setattr(slides, "render", slides.render)
    monkeypatch.setattr(auth, "_N", 16)
    monkeypatch.setenv("AGENT_MODE", "free")

    def offline(*args):
        raise llm.HttpError("offline", 400)

    monkeypatch.setattr(llm, "post_json", offline)
    monkeypatch.setattr(run_local, "LOOK_SECONDS", 0.05)
    yield
    for thread in threading.enumerate():  # the last ones must not go on with the real functions
        if "(bring)" in thread.name or "(work)" in thread.name:
            thread.join(10)
            assert not thread.is_alive()


class Page:
    """The page of a running local program, signed in."""

    def __init__(self, folder, claude=False):
        folder.mkdir(exist_ok=True)
        self.files, passphrase = run_local.prepare(folder, {**KEYS, "e2b_api_key": "e", "claude_code_oauth_token": "c"}, claude)
        self.server = local_app.open_server(0, self.files.read)
        threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True).start()
        self.address, self.cookie = f"http://127.0.0.1:{self.server.server_port}", ""
        self.cookie = self.ask("POST", "/api/login", {"passphrase": passphrase})[2]["Set-Cookie"].split(";")[0]

    def ask(self, method, path, body=None, **headers):
        request = urllib.request.Request(self.address + path, method=method, data=json.dumps(body).encode() if body is not None else None,
                                         headers={"X-Requested-With": "poster", "Cookie": self.cookie, **headers})
        try:
            with urllib.request.urlopen(request, timeout=10) as answer:
                raw = answer.read()
                return answer.status, json.loads(raw) if "json" in answer.headers["Content-Type"] else raw, answer.headers
        except urllib.error.HTTPError as error:
            return error.code, error.read(), error.headers

    def until(self, what, seconds=30):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if found := what():
                return found
            time.sleep(0.05)
        raise AssertionError("it did not happen in time")

    def drafts(self, **wanted):
        found = self.ask("GET", "/api/drafts")[1]["drafts"]
        return [d for d in found if all(d.get(name) == value for name, value in wanted.items())]


@pytest.fixture
def free_models(monkeypatch):
    """The free pipeline without the internet: it writes one of the sample stories."""
    story = {**samples.SMALL_MODELS, "claims": []}

    def research(topic, models, seen, instructions=""):
        seen.update(queries=["small models"], pages=[{"url": "https://a.example", "title": "A", "read": True}])
        return [{"fact": "f", "supported": True}]

    monkeypatch.setattr(worker.research, "research", research)
    monkeypatch.setattr(worker.writer, "write", lambda *a: {**story, "objects": [], "model": "fake", "warning": ""})
    monkeypatch.setattr(worker.writer, "flagged", lambda post: [])
    monkeypatch.setattr(worker.writer, "verify", lambda *a: {"unproven": [], "claims": []})
    return story


def test_from_a_topic_to_an_approved_post(tmp_path, free_models):
    page = Page(tmp_path)
    assert page.ask("POST", "/api/topics", {"title": "My own topic"})[0] == 202
    draft = page.until(lambda: page.drafts(status="ready", unproven_checked=True))[0]
    assert draft["text"] == free_models["text"] and draft["slide_count"] == 6
    assert draft["research"]["queries"] == ["small models"] and draft["research"]["pages"][0]["title"] == "A"
    files = page.ask("GET", f"/api/drafts/{draft['id']}/files")[1]
    assert page.ask("GET", files["image_urls"][0])[1].startswith(b"\x89PNG")
    status, pdf, headers = page.ask("GET", files["pdf_url"])
    assert pdf.startswith(b"%PDF") and headers["Content-Disposition"].startswith('attachment; filename="linkedin-')
    approved = page.ask("POST", f"/api/drafts/{draft['id']}/approve", {"version": draft["version"]})[1]["draft"]
    assert page.ask("GET", "/api/linkedin")[1]["connected"] is False
    refused = page.ask("POST", f"/api/drafts/{draft['id']}/publish", {"version": approved["version"], "channel": "c"})[1]["draft"]
    assert refused["status"] == "approved" and "not connected" in refused["post_error"]
    assert store.read_file(draft["pdf_key"]) == pdf

    again = Page(tmp_path)  # after a restart: same data, same files, still signed in
    assert again.drafts(status="approved")[0]["text"] == draft["text"]
    assert again.ask("GET", files["image_urls"][0])[0] == 200
    assert page.ask("GET", "/api/topics", Cookie=page.cookie)[0] == 200


def test_a_new_topic_of_mine_is_saved_searched_and_recorded(tmp_path, monkeypatch):
    def shortlist(known, models, settings, query, seen):
        assert "Claude Opus 5.6" in settings["always"]
        seen.update(ranked_by="fake", queries=[query], sources=[{"name": "Web", "url": "", "found": 2, "kept": 1, "error": ""}],
                    candidates=[{"title": "It is out", "url": "https://a.example", "source": "Web", "kind": "release", "picked": True}])
        return [{"title": "It is out", "summary": "s", "why": "w", "angle": "", "score": 80, "kind": "release", "query": query,
                 "relevance": "", "source": "Web", "sources": [{"title": "A", "url": "https://a.example"}]}]  # fmt: skip

    monkeypatch.setattr(worker.sources, "shortlist", shortlist)
    page = Page(tmp_path)
    settings = page.ask("GET", "/api/settings")[1]
    lists = {"always": [*settings["always"], "Claude Opus 5.6"], "version": settings["version"]}
    assert page.ask("PUT", "/api/settings", lists)[0] == 200
    assert page.ask("POST", "/api/discover", {"query": "Claude Opus 5.6"})[0] == 202

    def finished():
        search = page.ask("GET", "/api/searches/latest")[1]["search"]
        return search and search["finished_at"] and search

    search = page.until(finished)
    assert (search["query"], search["error"], search["candidates"][0]["picked"], search["by"]) == ("Claude Opus 5.6", "", True, "free")
    topic = page.ask("GET", "/api/topics")[1]["topics"][0]
    assert (topic["title"], topic["query"], topic["kind"]) == ("It is out", "Claude Opus 5.6", "release")
    again = Page(tmp_path)
    assert again.ask("GET", "/api/settings")[1]["always"] == lists["always"] and finished()["id"] == search["id"]


def test_only_this_computer_and_only_its_own_files(tmp_path):
    page = Page(tmp_path)
    assert page.server.server_address[0] == "127.0.0.1"
    assert page.ask("GET", "/", Host="evil.example")[0] == 403
    (tmp_path / "keys.env").write_text("GEMINI_API_KEY=x")
    for path in ("../keys.env", "images/../../keys.env", "%2e%2e/keys.env", "images/a/0123456789abcdef/../../../keys.env"):
        assert page.files.read(path) is None and page.ask("GET", "/dev-file/" + path)[0] == 404
    assert page.ask("GET", "/api/topics", Cookie="")[0] == 401


def test_aws_is_never_used(tmp_path):
    Page(tmp_path)
    for call in (store._s3, config._ssm, api._lambda_client):
        with pytest.raises(RuntimeError, match="AWS is not used"):
            call()


# --- keys ---


def test_keys_are_asked_for_hidden_and_saved_only_after_a_yes(tmp_path, capsys, monkeypatch):
    path = tmp_path / "keys.env"
    monkeypatch.setenv("GEMINI_API_KEY", "from-the-shell")
    monkeypatch.setenv("SECRET_GEMINI_API_KEY", "from-the-shell")
    given = {"OpenRouter": "or-secret", "Gemini": "", "Tavily": "ta-secret", "Buffer": ""}
    asked = []

    def ask(prompt):
        asked.append(prompt)
        return given[prompt.split()[0]]

    def refuse(prompt):
        raise AssertionError("asked again")

    keys = run_local.get_keys(path, False, ask, lambda prompt: "")
    assert keys == {"openrouter_api_key": "or-secret", "tavily_api_key": "ta-secret"} and not path.exists()
    assert run_local.get_keys(path, False, ask, lambda prompt: "y") == keys
    assert path.stat().st_mode & 0o777 == 0o600
    path.chmod(0o644)
    assert run_local.get_keys(path, False, refuse, refuse) == keys  # a skipped key is not asked for again
    assert path.stat().st_mode & 0o777 == 0o600
    path.unlink()
    given["Gemini"] = "ge-secret"
    assert run_local.get_keys(path, False, ask, lambda prompt: "y")["gemini_api_key"] == "ge-secret" and len(asked) == 12
    assert path.stat().st_mode & 0o777 == 0o600
    assert run_local.get_keys(path, False, refuse, refuse) == KEYS
    printed = capsys.readouterr()
    assert "PERSONAL" in printed.out and "secret" not in printed.out + printed.err


@pytest.mark.parametrize("given,claude,words", [({}, False, "At least one"), ({"Gemini": "g"}, True, "needs the E2B key"),
                                                ({"Gemini": "two words"}, False, "does not look like a key")])
def test_unusable_keys(tmp_path, given, claude, words):
    with pytest.raises(SystemExit, match=words):
        run_local.get_keys(tmp_path / "keys.env", claude, lambda prompt: given.get(prompt.split()[0], ""), lambda prompt: "n")


def test_the_buffer_key_is_added_without_asking_for_the_others(tmp_path):
    path = tmp_path / "keys.env"
    run_local.write_keys(path, KEYS)
    asked, questions = [], []

    def ask(prompt):
        asked.append(prompt.split()[0])
        return "bu-secret"

    keys = run_local.get_keys(path, False, ask, lambda q: questions.append(q) or "y")
    assert asked == ["Buffer"] and keys == {**KEYS, "buffer_api_key": "bu-secret"} and len(questions) == 1
    assert run_local.read_keys(path) == {**KEYS, "buffer_api_key": "bu-secret"}


def test_going_without_buffer_is_remembered_and_nothing_else_changes(tmp_path):
    path = tmp_path / "keys.env"
    run_local.write_keys(path, KEYS)
    no_questions = {}.__getitem__
    assert run_local.get_keys(path, False, lambda prompt: "", lambda q: "") == KEYS
    assert run_local.get_keys(path, False, no_questions, no_questions) == KEYS


def test_each_key_is_saved_as_soon_as_it_is_entered(tmp_path):
    path = tmp_path / "local" / "keys.env"

    def stop_at_tavily(prompt):
        if prompt.startswith("Tavily"):
            raise KeyboardInterrupt
        return prompt.split()[0].lower() + "-secret"

    with pytest.raises(KeyboardInterrupt):
        run_local.get_keys(path, False, stop_at_tavily, lambda q: "")
    assert not path.exists()
    with pytest.raises(KeyboardInterrupt):
        run_local.get_keys(path, False, stop_at_tavily, lambda q: "y")
    assert path.stat().st_mode & 0o777 == 0o600 and (path.parent / ".gitignore").read_text() == "*\n"
    asked = []
    keys = run_local.get_keys(path, False, lambda prompt: asked.append(prompt.split()[0]) or "", lambda q: "y")
    assert asked == ["Tavily", "Buffer"] and keys == {"openrouter_api_key": "openrouter-secret", "gemini_api_key": "gemini-secret"}


def test_claudes_keys_are_asked_for_again_when_they_were_skipped(tmp_path):
    path = tmp_path / "keys.env"
    run_local.write_keys(path, KEYS)
    with pytest.raises(SystemExit, match="needs the E2B key"):
        run_local.get_keys(path, True, lambda prompt: "", lambda q: "y")
    keys = run_local.get_keys(path, True, lambda prompt: "k-" + prompt.split()[0], lambda q: "y")
    assert keys["e2b_api_key"] == "k-E2B" and keys["claude_code_oauth_token"] == "k-Token"


CHANNELS = [{"id": "x", "name": "Bird", "linkedin": False, "problem": "no"}, {"id": "co", "name": "My company", "linkedin": True, "problem": "It is a company page"},
            {"id": "me", "name": "My name", "linkedin": True, "problem": ""}]  # fmt: skip


def test_the_linkedin_profile_is_chosen_by_name(tmp_path, monkeypatch, capsys):
    path = tmp_path / "keys.env"
    run_local.write_keys(path, {**KEYS, "buffer_api_key": "bu-secret"})
    monkeypatch.setattr(run_local.buffer, "account", lambda: {"name": "Me", "channels": CHANNELS})
    given = iter(["9", "x", "1", "2"])
    assert run_local.choose_channel(path, lambda q: next(given)) == "me" and next(given, None) is None
    keys = run_local.get_keys(path, False, {}.__getitem__, {}.__getitem__)
    assert keys["buffer_channel_id"] == "me" and keys["openrouter_api_key"] == KEYS["openrouter_api_key"]
    printed = capsys.readouterr().out
    assert "2. My name" in printed and "Bird" not in printed and "not a company page" in printed and "secret" not in printed
    assert run_local.choose_channel(path, lambda q: "") == ""


@pytest.mark.parametrize("account,words", [(run_local.buffer.Refused("The key has expired."), "expired"), ({"name": "", "channels": CHANNELS[:1]}, "no LinkedIn channel")])
def test_without_a_usable_channel_the_program_goes_on(tmp_path, monkeypatch, capsys, account, words):
    def answer():
        if isinstance(account, Exception):
            raise account
        return account

    monkeypatch.setattr(run_local.buffer, "account", answer)
    assert run_local.choose_channel(tmp_path / "keys.env", {}.__getitem__) == ""
    assert words in capsys.readouterr().out


def test_a_missing_key_only_skips_that_model(tmp_path, monkeypatch):
    monkeypatch.setenv("SECRET_OPENROUTER_API_KEY", "from-the-shell")
    run_local.use_secrets({"gemini_api_key": "g"})
    monkeypatch.setitem(llm._PROVIDERS, "gemini", lambda *a: '{"a": "b"}')
    answer, name = llm.Models(time.monotonic() + 60).ask("DRAFT_MODELS", "s", "u", {"type": "object", "properties": {"a": {"type": "string"}},
                                                                                "required": ["a"], "additionalProperties": False})
    assert answer == {"a": "b"} and name.startswith("gemini:")


# --- Claude ---


@pytest.fixture
def machine(tmp_path, monkeypatch):
    """The fake E2B of test_end_to_end.py, with the two things that only the local program needs: a result file, and reading it."""
    from test_end_to_end import PAGE, Machine

    folder = tmp_path / "e2b"
    folder.mkdir()
    machine = Machine(folder)
    machine.jobs, machine.envs, machine.reads = [], [], 0
    create = machine.create

    def with_files(*args, **options):
        box = create(*args, **options)
        root, start = folder / box.sandbox_id, box.commands.run

        def run(cmd, envs=None, **options):
            job = root / "poster/job.json"
            if envs:
                machine.jobs.append(json.loads(job.read_text()))
                machine.envs.append(envs)
                job.write_text(json.dumps(machine.jobs[-1] | {"result_file": str(root / "poster/result.json")}))
            return start(cmd, envs=envs, **options)

        def read(path, user):
            assert user == "root"
            machine.reads += 1
            text = (root / path.lstrip("/")).read_text()
            return text[:20] if machine.reads % 3 else text  # sometimes only half of it is there

        box.commands.run, box.files.read = run, read
        return box

    machine.Sandbox.create = with_files
    monkeypatch.setattr(sandbox, "_sdk", lambda: machine)
    monkeypatch.setattr(worker.research, "load_pages", lambda pages: [{**p, "title": "Source", "text": PAGE} for p in pages])
    return machine


def test_claudes_answer_is_fetched_and_takes_the_real_way_in(tmp_path, machine, capsys):
    from test_end_to_end import FACT, LIMIT, OK

    page = Page(tmp_path / "data", claude=True)
    passes, accepted = [], api._agent_result

    def result(event, authorization):
        passes.append(authorization)
        return accepted(event, authorization)

    api._agent_result = result
    try:
        run_local.fetch_answers(page.address + "/api/agent/result")
        machine.script = [([OK], "import time; time.sleep(0.3)"), ([LIMIT], "open('notes.md', 'w').write('half done')")]
        for title in ("First", "Second"):
            assert page.ask("POST", "/api/topics", {"title": title})[0] == 202
        draft = page.until(lambda: page.drafts(status="ready"))[0]
        assert draft["hook"] == FACT and draft["slide_count"] == 5
        waiting = page.until(lambda: [t for t in store.waiting() if t.get("wait_reason") == "claude"])[0]
        page.until(lambda: not store.open_runs() and not store.get_lock())
    finally:
        api._agent_result = accepted
    assert waiting["title"] == "Second" and waiting["notes"] == "half done"
    assert len(set(passes)) == 2 == len(passes) and sorted(machine.killed) == ["sbx0", "sbx1"]
    # Neither the pass nor an address of this Mac ever goes into the sandbox.
    inside = json.dumps([machine.jobs, machine.envs])
    assert not any(password.split()[1] in inside for password in passes) and "127.0.0.1" not in inside
    printed = capsys.readouterr()
    assert not any(password.split()[1] in printed.out + printed.err for password in passes)


def test_closing_the_program_ends_the_sandbox(tmp_path, machine):
    page = Page(tmp_path / "data", claude=True)
    run_local.fetch_answers(page.address + "/api/agent/result")
    machine.script = [([], "import time; time.sleep(30)")]
    page.ask("POST", "/api/topics", {"title": "Slow"})
    run = page.until(lambda: [r for r in store.open_runs() if r["sandbox_id"] and machine.running])[0]
    run_local.clean_up()
    assert machine.killed == ["sbx0"] and store.get_run(run["id"])["status"] == "failed"
    assert store.waiting()[0]["title"] == "Slow" and store.get_lock() is None
    for process in machine.running.values():
        process.kill()


# --- restart ---


def test_work_that_was_cut_off_goes_back_into_the_line(tmp_path, monkeypatch):
    run_local.prepare(tmp_path, KEYS, True)
    killed = []
    monkeypatch.setattr(sandbox, "kill", killed.append)
    topic = store.put_topic({"title": "A", "status": "drafting", "approved_at": "2026-01-01T00:00:00Z"})
    draft = store.put_draft({"topic_title": "B", "status": "drafting", "requested_at": "2026-01-02T00:00:00Z"})
    done = store.put_topic({"title": "C", "status": "drafting"})
    run = store.put_run({"status": "running", "item_id": topic["id"], "sandbox_id": "s1", "pass_hash": "x"})
    back = store.put_run({"status": "returned", "item_id": done["id"], "sandbox_id": "s2", "tries": 1, "finishing_until": "2999-01-01T00:00:00Z"})
    store.take_lock(run["id"], "2999-01-01T00:00:00Z")
    run_local.clean_up()
    assert [item["id"] for item in store.waiting()] == [topic["id"], draft["id"]]
    assert (store.get_run(run["id"])["status"], store.get_run(run["id"])["pass_hash"], killed) == ("failed", "", ["s1"])
    assert store.get_lock() is None and store.get_topic(done["id"])["status"] == "drafting"
    assert (store.get_run(back["id"])["tries"], store.get_run(back["id"])["finishing_until"]) == (0, "")


def test_a_search_that_was_cut_off_is_closed_unless_its_answer_is_here(tmp_path, monkeypatch):
    run_local.prepare(tmp_path, KEYS, True)
    run_local.clean_up()  # nothing was ever searched
    search = store.put_search({"by": "claude"})
    back = store.put_run({"kind": "discover", "status": "returned", "item_id": "", "sandbox_id": "s"})
    run_local.clean_up()
    assert store.latest_search()["finished_at"] == ""
    store.transition("run", back["id"], "returned", "done")
    run_local.clean_up()
    closed = store.latest_search()
    assert closed["id"] == search["id"] and closed["finished_at"] and "closed" in closed["error"]
    run_local.clean_up()
    assert store.latest_search() == closed


def test_the_folder_is_invisible_to_git(tmp_path):
    run_local.open_folder(tmp_path / "new")
    assert (tmp_path / "new" / ".gitignore").read_text() == "*\n" and (tmp_path / "new").stat().st_mode & 0o777 == 0o700
    source = Path(run_local.__file__).read_text()
    assert "webbrowser" not in source and "open_folder(FOLDER)" in source and os.path.basename(run_local.FOLDER) == ".local"


def test_saved_claude_keys_count_without_the_option(tmp_path):
    path = tmp_path / "keys.env"
    run_local.write_keys(path, {**KEYS, "buffer_api_key": "", "e2b_api_key": "e", "claude_code_oauth_token": "c"})
    keys = run_local.get_keys(path, False, {}.__getitem__, {}.__getitem__)
    assert keys["e2b_api_key"] == "e" and keys["claude_code_oauth_token"] == "c"


def test_progress_is_read_from_a_file_in_the_sandbox(tmp_path):
    run_local.prepare(tmp_path, KEYS, True)
    run, report = {"id": "r", "item_id": "t"}, {"code": "claude_reading", "pages": 3, "searches": 1}

    class Files:
        @staticmethod
        def read(path, user):
            assert (path, user) == (run_local.PROGRESS, "root")
            return json.dumps(report)

    box = type("Box", (), {"files": Files})
    run_local.look_at_progress(box, run)
    run_local.look_at_progress(box, run)  # too soon, which is no problem
    assert [s["detail"] for s in store.get_progress("t")] == [{"pages": 3, "searches": 1}]
    report["text"] = "from the web"
    run_local.look_at_progress(box, {"id": "r", "item_id": "u"})
    assert store.get_progress("u") == []


def test_no_test_can_change_the_owners_data():
    folder = Path(run_local.__file__).resolve().parent.parent / ".local"
    for change in (lambda: (folder / "x").write_text("x"), lambda: (folder / "x").mkdir(), lambda: run_local.open_folder(folder),
                   lambda: run_local.write_keys(folder / "keys.env", {}), lambda: (folder / "x").unlink()):
        with pytest.raises(AssertionError, match="tried to change"):
            change()


def test_no_test_can_reach_another_computer():
    for address in ("dynamodb.us-east-1.amazonaws.com", "api.buffer.com"):
        with pytest.raises(AssertionError, match="tried to reach"):
            socket.create_connection((address, 443), timeout=1)
    with pytest.raises(AssertionError, match="tried to reach"):
        socket.socket().connect(("192.0.2.1", 443))
