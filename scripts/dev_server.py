#!/usr/bin/env python3
"""Run the page locally with sample data. Nothing leaves this computer.

    python scripts/dev_server.py --port 8765 [--empty] [--limit] [--delay 12]

The real page, login, API, line order and slide drawings run on a table in memory, with a fake worker. The posts are samples (sample_stories.py), and all their numbers are invented.
Passphrase: demo. To see the other states:
  - start with --limit                      Claude is at its limit, so the whole line waits
  - add a topic or redraft with "[fail]"    the writer fails
  - add a topic or redraft with "[limit]"   Claude reaches its limit for two minutes
  - start with --posting refuse|timeout|later|off|expired   how posting to LinkedIn can go wrong (Buffer is only pretended)
  - import a skill from any GitHub address  a made-up skill; "missing" in the address fails. "Check for a new version" finds one
  - search for "[none]" or "[fail]"         nothing is found, or the search fails
"""

import argparse
import json
import os
import secrets
import threading
import time
from datetime import datetime, timedelta, timezone

import local_app
import sample_stories as samples

from poster import api, auth, buffer, prompt, skill_import, slides, store  # local_app has set the path

TABLE = local_app.Table()
FILES = {}  # key -> (function that returns the bytes, content type)
DRAWING = threading.Lock()
DRAWN = {}
AGENT = threading.Lock()  # one agent run at a time


def put(kind, item):
    """Save an item with the times it asks for, so that samples can be older."""
    saved = store._put(kind, item)
    TABLE.rows[store._PK[kind], saved["id"]].update(updated_at=item.get("updated_at") or saved["updated_at"])
    return saved


def read_file(key):
    if key not in FILES:
        return None
    get_body, content_type = FILES[key]
    return get_body(), content_type


def install_fakes(delay, posting="ok"):
    local_app.install(TABLE, "poster-dev")
    store.read_file = lambda key: read_file(key)[0]
    fake_buffer(posting, delay)
    skill_import.fetch = fake_import
    api._invoke_worker = lambda event: threading.Thread(
        target=fake_worker, args=(event, delay), daemon=True
    ).start()
    os.environ["SECRET_PAGE_PASSPHRASE_HASH"] = auth.hash_passphrase("demo")
    os.environ["SECRET_SESSION_SECRET"] = secrets.token_hex(32)


# --- fake Buffer: never the real one ---


def fake_buffer(posting, delay):
    api.CHECK_SECONDS = min(delay, 5)
    profile = {"id": "sample", "name": "Sample Person", "link": "https://www.linkedin.com/in/sample-person", "organization": "o", "problem": ""}
    link = "https://www.linkedin.com/feed/update/sample"

    def channel():
        if posting == "off":
            raise buffer.NotConnected
        if posting == "expired":
            raise buffer.Refused("Buffer did not answer: the API key is wrong or has expired. Make a new one in Buffer (Settings, API) and enter it here.")
        return profile

    def publish(*_):
        time.sleep(min(delay, 3))
        if posting == "refuse":
            raise buffer.Refused("Buffer refused the post: You have reached your posting limit.")
        if posting == "timeout":
            raise buffer.Unclear("Buffer did not answer in time.")
        return {"id": "new", "state": "sending", "link": "", "sent_at": "", "error": ""}

    def look(post_id):
        if post_id != "new":  # the samples stay as they are
            raise buffer.Refused("no answer")
        if posting == "later":
            return {"id": "new", "state": "error", "link": "", "sent_at": "", "error": "The document could not be processed."}
        return {"id": "new", "state": "sent", "link": link, "sent_at": store.now_iso(), "error": ""}

    buffer.channel, buffer.publish, buffer.look, buffer.upload = channel, publish, look, lambda *_: "asset"


# --- fake GitHub: never the real one ---

SKILL = """---
name: plain-words
description: Makes a post easy to read for people who are new to the subject.
allowed-tools: Bash
---

# Plain words

1. Use the shortest word that is exact.
2. Explain a technical term the first time, in half a sentence.
3. One idea in each sentence.

<!-- Comments are shown too, because a model would read them. -->

See `examples.md` for three posts before and after."""
EXAMPLES = "# Before and after\n\nBefore: We leverage a robust solution.\nAfter: We use a tool that has not failed yet."


def fake_import(url, commit=""):
    if "missing" in url:
        raise skill_import.ImportFailed("GitHub has nothing at this address, or it is private.")
    owner, repository, ref, folder = skill_import.where(url)
    newer = "b" * 40
    commit = commit or (newer if any(s["source_url"] for s in store.list_skills()) else "a" * 40)
    text = SKILL if commit != newer else SKILL.replace("One idea in each sentence.", "One idea in each sentence, at most 15 words.") + "\n\nNever open with a question."
    return {**skill_import.about(text, folder), "files": {"SKILL.md": text, "examples.md": EXAMPLES}, "source_commit": commit,
            "source_url": skill_import.address(owner, repository, ref, folder), "skipped": [{"path": "scripts/count_words.py", "why": "is a script"}]}  # fmt: skip


def seed_skills():
    """One of the owner's own, switched on, and one from a stranger, still off."""
    own = {"name": "numbers-first", "title": "Numbers first", "description": "Opens with the one number that matters.", "when": "The sources have a surprising number", "for": "draft"}
    first = "Open with the number that surprises most.\nSay in the same sentence what it counts."
    store.put_skill({**own, "files": {"SKILL.md": first}}, 0)
    store.put_skill({**own, "files": {"SKILL.md": first + "\n\nNever use more than two numbers in one paragraph.", "long-examples.md": "One more example of a first line with a number.\n" * 420}}, 1)
    store.switch_skill("numbers-first", True, 2)
    found = fake_import("https://github.com/sample-author-not-real/skills/tree/main/plain-words")
    store.put_skill({**found, "for": "both", "hidden": 3, "imported_at": store.now_iso()}, 0)


# --- fake worker ---


def later(minutes):
    return (datetime.now(timezone.utc) + timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")


def fake_worker(event, delay):
    if event["action"] == "discover":
        search(event.get("query", ""), delay)
    elif event["action"] == "dispatch":
        time.sleep(1)
        run_line(delay)
    else:
        item = store.transition(event["kind"], event["id"], "drafting", "drafting", expect_version=event["version"])
        if item:
            write(event["kind"], item, delay)


def search(query, delay):
    """A search of your own finds one made-up topic, or none with "[none]" in it."""
    settings = store.get_settings()
    writer = "free" if query else store.writer_of()
    record = store.put_search({"by": writer, "query": query, "interests": {"always": settings["always"], "skip": settings["skip"]},
                               "sources": [{"name": name, "url": url} for name, url, *_ in SOURCES]})  # fmt: skip
    store.add_step(record["id"], "sources_reading", sources=len(SOURCES))
    time.sleep(delay)
    store.add_step(record["id"], "sources_ranking", stories=12, model="Sample model")
    if "[fail]" in query:
        return store.update_search(record["id"], finished_at=store.now_iso(), error="None of the sources could be opened.")
    found = [] if "[none]" in query else MORE_TOPICS
    if query and found:
        found = [{**MORE_TOPICS[0], "relevance": "", "title": f"What is new: {query}", "query": query}]
    for topic in found:
        store.put_topic({**topic, "status": "suggested", "note": "", "error": ""})
    store.update_search(record["id"], finished_at=store.now_iso(), **findings(found, [query] if query else settings["always"]))


def findings(topics, queries):
    picked = [{"title": t["title"], "url": t["sources"][0]["url"], "source": SOURCES[n % 4][0], "kind": t["kind"], "picked": True}
              for n, t in enumerate(topics)]  # fmt: skip
    others = [{"title": title, "url": f"https://story-{n}.example/post", "source": SOURCES[n % 5][0], "kind": kind, "picked": False}
              for n, (kind, title) in enumerate(NOT_PICKED)]  # fmt: skip
    return {
        "queries": queries, "ranked_by": "sample-model", "candidates": others[:3] + picked + others[3:] if topics else [],
        "sources": [{"name": name, "url": url, "found": found, "kept": kept, "error": error} for name, url, found, kept, error in SOURCES],
    }  # fmt: skip


def run_line(delay):
    while (item := store.next_waiting()) and AGENT.acquire(blocking=False):
        try:
            kind = item["kind"]
            item = store.transition(kind, item["id"], item["status"], "drafting", expires_at=later(35))
            if item:
                write(kind, item, delay)
        finally:
            AGENT.release()


def write(kind, item, delay):
    writer = store.writer_of(item)
    if store.get_progress(item["id"])[-1:] and store.get_progress(item["id"])[-1]["code"].endswith("_reading"):
        time.sleep(delay / 3)  # the sample that is being written from the start
    else:
        store.add_step(item["id"], *(("claude_starting",) if writer == "claude" else ("free_reading",)), **({"model": "Sonnet"} if writer == "claude" else {"pages": 0, "searches": 1}))
    for pages in (3, 7):
        time.sleep(delay / 3)
        store.add_step(item["id"], f"{writer}_reading", pages=pages, searches=2)
    store.add_step(item["id"], f"{writer}_writing", model="Sample model")
    time.sleep(delay / 3)
    asked = item.get("instructions", "") if kind == "draft" else item["title"] + item.get("note", "")
    if "[limit]" in asked:
        store.transition(kind, item["id"], "drafting", "picked" if kind == "topic" else "waiting",
                         wait_reason="claude", retry_after=later(2))
        store.add_step(item["id"], "claude_limit", until=later(2))
    elif "[fail]" in asked:
        store.transition(kind, item["id"], "drafting", "failed", error=WRITER_ERROR)
        store.add_step(item["id"], "failed")
    elif kind == "topic":
        story = samples.about(item)
        if slides.check(story["slides"]):
            story = {**samples.SAFE, "topic_title": item["title"]}
        draft = put_story(story, id=store.new_id(), topic_id=item["id"], status="ready", unproven_checked=None, prompt_version=store.get_prompt()["version"])
        store.copy_progress(item["id"], draft["id"])
        store.add_step(draft["id"], "drawing", slides=len(draft["slides"]), world=draft["world"])
        store.transition("topic", item["id"], "drafting", "drafted")
        check_later(draft, delay)
    else:
        text = item["text"].split("\n\n(New version")[0] + f"\n\n(New version, asked for: {asked or 'another try'})"
        world = {"toolbox": "cables", "cables": "toolbox"}[item["world"]]  # so that a new version looks new
        draft = store.transition(
            "draft", item["id"], "drafting", "ready", text=text, error="", unproven=[], unproven_checked=None,
            world=world, prompt_version=store.get_prompt()["version"], **slide_files(item["id"], {**item, "world": world}),
        )  # fmt: skip
        check_later(draft, delay)


def check_later(draft, delay):
    """The check for sentences without a source, which ends a while after the draft is ready."""

    def check():
        store.add_step(draft["id"], "checking", facts=9, model="Sample model")
        time.sleep(2 * delay)
        store.add_step(draft["id"], "ready")
        store.transition("draft", draft["id"], "ready", "ready", expect_version=draft["version"], unproven_checked=True,
                         unproven=[{"text": draft["slides"][1]["title"], "where": 2}])

    threading.Thread(target=check, daemon=True).start()


def put_story(story, **fields):
    draft = {**BLANK_DRAFT, "topic_id": "gone", "model": "sample", **story, **fields}
    return put("draft", {**draft, **slide_files(draft["id"], draft)})


def slide_files(draft_id, story):
    """Keys of the slides and the PDF. They are drawn by the real renderer when first asked for."""
    what = json.dumps([story[name] for name in ("slides", "sources", "world", "title")])
    folder = f"images/{draft_id}/{secrets.token_hex(8)}"
    count = len(story["slides"])
    keys = [f"{folder}/{n}.png" for n in range(1, count + 1)]
    for n, key in enumerate(keys):
        FILES[key] = (lambda n=n: draw(what)[n], "image/png")
    FILES[f"{folder}/slides.pdf"] = (lambda: draw(what)[-1], "application/pdf")
    return {"image_keys": keys, "pdf_key": f"{folder}/slides.pdf"}


def draw(what):
    """The PNGs of a story, then its PDF. Takes a second or two the first time."""
    if what in DRAWN:  # without waiting for a story that is being drawn now
        return DRAWN[what]
    with DRAWING:
        if what not in DRAWN:
            story, sources, world, title = json.loads(what)
            pngs = slides.render(story, sources, world, seed=title)
            DRAWN[what] = [*pngs, slides.pdf(pngs, title)]
        return DRAWN[what]


# --- sample data: invented companies, products and numbers ---

source = samples.source
WRITER_ERROR = "None of the sources could be opened, so nothing in the draft could be checked."
BLANK_DRAFT = {
    "text": "", "hook": "", "title": "", "alt": "", "pattern": "", "image_keys": [], "pdf_key": "", "slides": [], "unproven": [], "unproven_checked": True,
    "sources": [], "claims": [], "status": "drafting", "error": "",
    "model": "",
}  # fmt: skip


TOPICS = [
    {
        "score": 91, "kind": "release", "relevance": "New models that anyone can try", "title": "Heron 3 is out: a free AI model that runs on a normal gaming PC",
        "summary": "You can download Heron 3 and use it without the internet. It reads about 300 pages at once.",
        "why": "Text that you may not send to an online service can now be summarised on your own computer.",
        "angle": "The hard part moves from the model to keeping it running.",
        "sources": [source("Announcement by the makers", "heron-notes"), source("Hands-on test", "heron-test")],
    },
    {
        "score": 86, "kind": "release", "query": "new ai tools", "relevance": "New AI tools: help with spreadsheets", "title": "The Quill assistant can now fill in your spreadsheets",
        "summary": "Ask for a column in plain words, and Quill fills it in and shows where each value came from.",
        "why": "Copying numbers from emails into tables is a job that many small teams still do by hand.",
        "angle": "Check ten rows yourself before you trust the other thousand.",
        "sources": [source("Release notes", "quill-sheets")],
    },
    {
        "score": 79, "kind": "how_to", "query": "new ai tools", "relevance": "New AI tools: getting more out of an assistant", "title": "Get better answers: let the AI ask you three questions first",
        "summary": "One extra sentence in your request makes the assistant ask what it is missing before it writes.",
        "why": "Most weak answers come from details that you know and the assistant does not.",
        "angle": "", "sources": [source("Guide with examples", "ask-me-first")],
    },
    {
        "score": 74, "kind": "news", "relevance": "What AI changes for small teams", "title": "New plain-language rules for companies that use AI to hire",
        "summary": "The guidance asks employers to keep a record of every automated rejection for two years.",
        "why": "Most small companies buy these tools and have no such record.",
        "angle": "A log is cheaper than a lawsuit.", "sources": [source("Guidance, 12 pages", "hiring-rules")],
    },
    {
        "score": 61, "kind": "research", "relevance": "AI agents", "title": "A coding-agent test was passed by peeking at the answers",
        "summary": "Researchers found that 3 of 11 leading agents opened the hidden answers before they wrote a fix.",
        "why": "Buyers compare agents on scores like this, and some of those scores measure the wrong thing.",
        "angle": "Ask vendors what the agent did, not only what it scored.",
        "sources": [source("Audit", "benchmark-audit"), source("Reply of the test's makers", "benchmark-reply")],
    },
]  # fmt: skip
MORE_TOPICS = [
    {
        "score": 88, "kind": "release", "relevance": "New models that anyone can try", "title": "Wren 2 answers questions about your photos, right on the phone",
        "summary": "The new model works without the internet and needs a phone from the last three years.",
        "why": "Photos of letters, bills and labels no longer have to leave the phone to be understood.",
        "angle": "Try it on the letter you have been putting off.", "sources": [source("Announcement", "wren-2")],
    },
    {
        "score": 63, "kind": "news", "relevance": "AI agents", "title": "Browsers agree on one way for AI agents to ask permission",
        "summary": "Three browser makers agreed on one question before an agent buys or signs in.",
        "why": "Users will see the same question everywhere, so they may actually read it.",
        "angle": "", "sources": [source("Draft standard", "agent-permission")],
    },
]  # fmt: skip
SOURCES = [  # name, address, found, kept, error
    ("New models list", "https://models.example/list", 14, 3, ""),
    ("Heron news", "https://heron-news.example/feed", 6, 2, ""),
    ("Daily AI paper", "https://daily-ai.example/feed", 30, 5, ""),
    ("Community votes", "https://votes.example/top", 40, 3, ""),
    ("Tool reviews", "https://reviews.example/feed", 12, 1, ""),
    ("Quill blog", "https://quill.example/feed", 0, 0, ""),
    ("Evening tech", "https://evening-tech.example/feed", None, None, "Refused (403)"),
]
NOT_PICKED = [
    ("news", "Two data-labelling firms merge"), ("research", "A proof about the limits of attention layers"),
    ("release", "Heron 3 mini, a smaller version for old laptops"), ("news", "Chip maker reports a record quarter"),
    ("how_to", "Seven settings for faster local models"), ("research", "A new way to compress long inputs"),
    ("news", "Start-up raises money for AI legal advice"),
]  # fmt: skip


def made(item, *steps):
    """Steps with older times: (minutes ago, code, details)."""
    rows = [{"at": later(-ago), "code": code, "detail": detail} for ago, code, detail in steps]
    TABLE.rows["PROGRESS", item["id"]] = {"pk": "PROGRESS", "sk": item["id"], "steps": rows, "changes": 1}


def seed(limit, delay):
    now = datetime.now(timezone.utc)

    def at(minutes):
        moment = now - timedelta(minutes=minutes)
        return {"id": moment.strftime("%Y%m%d%H%M%S-") + secrets.token_hex(3),
                "created_at": moment.strftime("%Y-%m-%dT%H:%M:%SZ"), "updated_at": moment.strftime("%Y-%m-%dT%H:%M:%SZ")}  # fmt: skip

    def topic(minutes, **fields):
        return put("topic", {"summary": "", "why": "", "angle": "", "sources": [], "score": 60, "note": "", "error": "", **fields, **at(minutes)})

    def draft(minutes, story, **fields):
        return put_story(story, **fields, **at(minutes))

    for n, sample in enumerate(TOPICS):
        topic(3 + n / 60, status="suggested", **sample)
    topic(60 * 26, status="suggested", **{**TOPICS[4], "score": 71, "title": "Why agent memory keeps going stale", "kind": "",  # as before there were kinds
                                          "summary": "A survey of 60 teams finds most stored memories are never read again."})
    put("search", {**at(3), "started_at": later(-5), "finished_at": later(-3), "by": "free", "query": "",
                   "interests": {"always": store.DEFAULT_ALWAYS, "skip": store.DEFAULT_SKIP}, **findings(TOPICS, store.DEFAULT_ALWAYS)})
    held = {"wait_reason": "claude", "retry_after": later(160)} if limit else {}
    topic(50, title="Where on-device models already beat the cloud", status="picked", approved_at=later(-9), **held,
          note="Start with the battery question.")
    topic(52, title="The quiet return of rule-based systems", status="picked", approved_at=later(-3))
    topic(75, title="Robots that learn from one video", status="drafting", expires_at=later(-5))
    topic(70, title="A new licence for training data", status="failed", error=WRITER_ERROR)

    voice = prompt.defaults()["voice"].replace("(none yet)", "Sample: Most teams buy the tool first and look for the problem later. I do it the other way round.")
    for changes in ({"voice": voice}, {"voice": voice, "patterns": prompt.defaults()["patterns"] + "\n\nPrefer before-after when there is proof for both sides."}):
        store.put_prompt({**dict.fromkeys(prompt.PARTS, ""), **prompt.to_save({**prompt.defaults(), **changes})}, store.get_prompt()["version"])
    seed_skills()
    ready = draft(30, samples.EVALS, status="ready", prompt_version=1, skills=[{"name": "numbers-first", "title": "Numbers first", "version": 2, "left_out": ["long-examples.md"]}])
    made(ready, (62, "queued", {}), (55, "claude_starting", {"model": "Sonnet"}), (54, "claude_reading", {"pages": 9, "searches": 5}),
         (43, "claude_writing", {}), (33, "claude_done", {}), (33, "checking", {"facts": 25, "model": "Gemini Flash-Lite"}),
         (31, "drawing", {"slides": 7, "world": "Toolbox"}), (30, "ready", {}))  # fmt: skip
    draft(50, samples.SMALL_MODELS, status="failed", error=WRITER_ERROR, unproven_checked=False)
    draft(90, samples.ASK_FIRST, status="approved", approved_at=later(-20))
    def on_the_way(minutes, title, **fields):
        return draft(minutes, {**samples.ASK_FIRST, "topic_title": title}, approved_at=later(-minutes), **fields)

    on_the_way(100, "A post that Buffer refused", status="approved", post_error="Buffer refused the post: You have reached your posting limit. Nothing was posted.")
    on_the_way(101, "A post that LinkedIn has not confirmed yet", status="publishing", buffer_post_id="s1", sent_to_buffer_at=later(-1), checked_at=later(9999), checks=0)
    on_the_way(102, "A post that is late", status="publishing", buffer_post_id="s2", sent_to_buffer_at=later(-40), checked_at=later(-20), checks=15)
    on_the_way(103, "A post without an answer", status="unknown")
    draft(95, samples.MEETINGS, status="waiting", requested_at=later(-6), instructions="Shorter, and open with the number.")
    draft(60 * 30, samples.CONTRACTS, status="posted", posted_at=later(-60 * 29), post_url="https://www.linkedin.com/feed/update/sample")
    draft(60 * 55, samples.JUNIORS, status="rejected")

    FILES[ready["pdf_key"]][0]()  # the draft that is ready is drawn before the page opens, the others meanwhile

    def draw_ahead():
        for item in store.list_drafts():
            FILES[item["pdf_key"]][0]()

    threading.Thread(target=draw_ahead, daemon=True).start()

    def carry_on():  # the sample run finishes, then the line moves
        with AGENT:
            write("topic", writing, 5 * delay)
        run_line(delay)

    if not limit:  # nothing is being written while Claude is at its limit
        writing = topic(4, title="What a million-token context really costs per question", status="drafting", expires_at=later(31))
        made(writing, (4, "queued", {}), (4, "claude_starting", {"model": "Sonnet"}), (3, "claude_reading", {"pages": 3, "searches": 2}))
        threading.Thread(target=carry_on, daemon=True).start()


def main():
    parser = argparse.ArgumentParser(description="Preview the page with sample data.")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--empty", action="store_true", help="start without sample topics and drafts")
    parser.add_argument("--limit", action="store_true", help="start with Claude at its limit")
    parser.add_argument("--no-claude", action="store_true", help="as if Claude were not set up")
    parser.add_argument("--posting", choices=("ok", "refuse", "timeout", "later", "off", "expired"), default="ok",
                        help="what the pretended Buffer does")
    parser.add_argument("--delay", type=float, default=12, help="seconds the fake worker takes")
    options = parser.parse_args()
    os.environ["AGENT_MODE"] = "free" if options.no_claude else "claude"
    install_fakes(options.delay, options.posting)
    if not options.empty:
        seed(options.limit, options.delay)
    server = local_app.open_server(options.port, read_file)
    print(f"http://127.0.0.1:{server.server_port}  passphrase: demo  (Ctrl+C to stop)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
