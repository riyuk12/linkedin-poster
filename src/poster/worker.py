"""Worker Lambda: gives topics and posts to Claude in a sandbox, checks what comes back, keeps the line moving.

One agent run at a time, guarded by a lock. The worker starts a run and exits; the run's answer arrives through the
API, which calls `finish`. Every step is a conditional update tied to a version, so a repeated event does nothing
and a late answer never overwrites newer work. The free models do the same jobs when Claude cannot.
"""

import hashlib
import json
import secrets
import time
import traceback
from datetime import datetime, timedelta, timezone

from . import config, progress, prompt, research, sandbox, skills, slides, sources, store, writer
from .llm import Models, PosterError, readable

RUN_SECONDS = 840
SAFETY_SECONDS = 45  # kept back to render, save and record a failure before Lambda stops us
REPEAT_MINUTES = 10
RETRY_MINUTES = 30  # when nobody says when to try again
FREE_MINUTES = 15
FREE_SECONDS = 300  # a post of the free models is not begun with less than this left
FINISH_MINUTES = 16  # longer than Lambda lets us run
VERIFY_TRIES = 4  # to write the result of the claim check next to an owner who keeps saving
MAX_MINUTES = 55  # E2B's free plan ends a sandbox after an hour
MAX_TURNS = 60
RESEARCH_SEARCHES = 14  # one for each of My topics, and a few for the rest
CLAUDE_FOUND = "Claude's own search"  # the source of a story that was in no feed
IN_LINE = {"topic": "picked", "draft": "waiting"}
ITEM_KIND = {"draft": "topic", "redraft": "draft"}  # what a run of this kind works on


# --- small helpers ---------------------------------------------------------------------------


def _deadline(context):
    left = RUN_SECONDS
    if context is not None:
        left = min(left, context.get_remaining_time_in_millis() / 1000 - SAFETY_SECONDS)
    return time.monotonic() + left


def _readable(error):
    if isinstance(error, PosterError):
        return str(error)[:500]
    traceback.print_exception(error)
    return f"Something unexpected went wrong ({type(error).__name__}). Details are in the worker log."


def _text(when):
    return when.strftime("%Y-%m-%dT%H:%M:%SZ")


def _in_minutes(minutes):
    return _text(datetime.now(timezone.utc) + timedelta(minutes=minutes))


def _tomorrow():
    now = datetime.now(timezone.utc)
    return _text((now + timedelta(days=1)).replace(hour=0, minute=0, second=0))


def _number(name, default):
    return int(config.env(name, default))


# --- moving items ----------------------------------------------------------------------------


def _claim(kind, item, expires_at):
    """Take an item out of the line to work on it. None if it changed in the meantime."""
    return store.transition(kind, item["id"], IN_LINE[kind], "drafting", expect_version=item["version"],
                            expires_at=expires_at, error="", wait_reason="", retry_after="")


def _put_back(kind, item, reason, until, **fields):
    """Back in the line, at its old place."""
    store.transition(kind, item["id"], "drafting", IN_LINE[kind], expect_version=item["version"],
                     wait_reason=reason, retry_after=until, **fields)


def _hold(item, reason, until):
    """Nothing starts before `until`: a time on one item in line holds the whole line."""
    store.transition(item["kind"], item["id"], IN_LINE[item["kind"]], IN_LINE[item["kind"]],
                     expect_version=item["version"], wait_reason=reason, retry_after=until)


def _fail(kind, item, message, **fields):
    # A draft keeps its old text, slides, sources and claims.
    if store.transition(kind, item["id"], "drafting", "failed", expect_version=item["version"], error=message,
                        **fields):
        store.add_step(item["id"], "failed")


def _working_on(kind, id, version):
    """The item, if it is still in the state in which this work was started."""
    item = store.get_topic(id) if kind == "topic" else store.get_draft(id)
    return item if item and item["status"] == "drafting" and item["version"] == version else None


def _draw(draft_id, post):
    """Draw the slides and store them as single images and as the PDF that LinkedIn shows page by page."""
    for world in dict.fromkeys((post["world"], slides.SAFE_WORLD)):
        try:
            progress.step("drawing", slides=len(post["slides"]), world=world)
            objects = post["objects"] if world == post["world"] else ()
            images = slides.render(post["slides"], post["sources"], world, objects, seed=draft_id)
            break
        except Exception as error:  # one broken world must not cost a whole Claude run
            print(f"world {world} could not be drawn: {_readable(error)}")
    else:
        raise PosterError("The slides could not be drawn. Details are in the worker log.")
    return {
        "world": world,
        "image_keys": [store.save_file(draft_id, f"{n}.png", image, "image/png") for n, image in enumerate(images, 1)],
        "pdf_key": store.save_file(draft_id, "slides.pdf", slides.pdf(images, post["title"]), "application/pdf"),
    }


def _researched(item, seen, facts=None):
    """How an item was researched, over all tries: {queries, pages, facts}, the last one being how many were proved."""
    before = item.get("research") or {}
    return {**research.merge_seen(before, seen), "facts": before.get("facts", 0) if facts is None else len(facts)}


def _save(kind, item, draft_id, post, facts, made_with, seen=None):
    """Store a finished post. A redraft goes into its own draft, a topic gets a new one with `draft_id`.
    `made_with`: {prompt_version, skills} it was written with. `seen`: what was searched and read for it.
    _verify() has to follow: until then no claim is known to be true."""
    fields = {
        **{name: post[name] for name in ("pattern", "hook", "text", "title", "slides", "alt", "objects", "claims",
                                         "sources", "model")},
        **_draw(draft_id, post),
        "error": post["warning"], "wait_reason": "", "retry_after": "", "notes": "",
        "unproven": writer.flagged(post), "unproven_checked": None,  # not yet; False: no free model could do it
        "facts": facts,  # lets a redraft reuse the checked facts instead of searching again
        "research": _researched(item, seen, facts), **made_with,
    }
    if kind == "draft":
        if not store.transition("draft", draft_id, "drafting", "ready", expect_version=item["version"], **fields):
            print("not saved: the draft was changed in the meantime")
        return
    if not _working_on(kind, item["id"], item["version"]):
        print("not saved: the topic was changed in the meantime")
        return
    if not store.get_draft(draft_id):  # already there if an earlier try stopped right after this
        store.put_draft({
            "id": draft_id, "topic_id": item["id"], "topic_title": item["title"], "kind": item.get("kind") or "",
            "status": "ready", **fields,
        })
        store.copy_progress(item["id"], draft_id)  # the source check that follows is noted on the draft
    store.transition("topic", item["id"], "drafting", "drafted", expect_version=item["version"], error="", notes="",
                     facts=[], research={})


def _topic_of(kind, item):
    """The topic behind an item. Topics expire after a while, drafts do not."""
    topic = item if kind == "topic" else store.get_topic(item["topic_id"]) or {
        "title": item["topic_title"], "sources": item.get("sources") or []}
    note, angle = (" ".join((topic.get(name) or "").split()).casefold() for name in ("note", "angle"))
    # A suggestion that was taken over unchanged comes from the web. It proves nothing, unlike the owner's own words.
    return {**topic, "note": ""} if note == angle else topic


def _recent(kind, item):
    """Pattern, opening and world of the last other posts, newest first, so that new ones do not all look alike.
    A redraft keeps its world unless its writer wants another, so for it the worlds of others do not count."""
    posts = [d for d in store.list_drafts() if d.get("hook") and d["status"] != "rejected" and d["id"] != item["id"]]
    return [{"pattern": d.get("pattern") or "", "hook": d["hook"], "world": kind == "topic" and d.get("world") or ""}
            for d in posts[:writer.RECENT_POSTS]]


def _instructions(kind, item):
    return (item.get("instructions") or "") if kind == "draft" else ""


def _note(kind, item):
    """The owner's own words about an item. A post may repeat what they say."""
    return "\n".join(filter(None, [_topic_of(kind, item).get("note"), prompt.own_words(_instructions(kind, item))]))


def _proved(item):
    """The facts of an item that their quotes really prove. Others must not go into another post."""
    return [fact for fact in item.get("facts") or [] if fact.get("supported")]


def _prompt():
    """(version, the owner's parts of the prompt), read for every post. Version 0: never changed."""
    saved = store.get_prompt()
    return saved["version"], prompt.in_use(saved)


def _skills(job):
    """The skills that are switched on for a job, "draft" or "topics", read for every run."""
    return skills.chosen(store.skills_for(job), job)


def _note_skills(given):
    if count := sum(skills.MAIN not in skill["left_out"] for skill in given):
        progress.step("skills", skills=count)


def _for_free(job):
    """(the skills for a job as one text for the free models, what to remember of them)."""
    chosen = _skills(job)
    text, left_out = skills.as_text(chosen)
    given = skills.given(chosen, left_out)
    _note_skills(given)
    return text, given


def _made_with(run):
    return {"prompt_version": run.get("prompt_version") or 0, "skills": run.get("skills") or []}


def _draft_id(run):
    return run["id"] if run["kind"] == "draft" else run["item_id"]


# --- what a run gets -------------------------------------------------------------------------


def _task(kind, item, search):
    """(settings of the run, files for Claude's folder, {prompt_version, skills}). `kind` is the run's: discover, draft
    or redraft."""
    today, version = _text(datetime.now(timezone.utc))[:10], 0
    chosen = _skills("topics" if kind == "discover" else "draft")
    given_skills = skills.given(chosen)
    if kind == "discover":
        seen, searches = {}, RESEARCH_SEARCHES
        task = {"skill": "find-topics", "model": config.env("CLAUDE_MODEL_RESEARCH", "haiku"),
                "schema": sources.AGENT_SCHEMA}
        given, files = sources.agent_input(_known(), store.get_settings(), seen), {}
        store.update_search(search["id"], **seen, skills=given_skills)
    else:
        searches = _number("MAX_SEARCHES", 5)
        task = {"skill": "write-post", "model": config.env("CLAUDE_MODEL_DRAFT", "sonnet"),
                "schema": writer.AGENT_SCHEMA}
        topic = _topic_of(ITEM_KIND[kind], item)
        if kind == "draft":  # in line, `kind` says what sort of item it is; here it is the kind of story
            topic = {**topic, "kind": (store.get_topic(item["id"]) or {}).get("kind")}
        given = {
            "topic": {name: topic.get(name) or "" for name in ("title", "kind", "summary", "angle")},
            "links": [s for s in topic.get("sources") or [] if not research.is_listing(s.get("url") or "")],
            "author_note": topic.get("note") or "",
            "facts": [{name: fact[name] for name in ("fact", "quote", "url", "title")} for fact in _proved(item)],
            "recent": _recent(ITEM_KIND[kind], item),
        }
        if kind == "redraft":
            given |= {"instructions": _instructions("draft", item), "current_post": item.get("text") or "",
                      "current_slides": item.get("slides") or [], "current_world": item.get("world") or ""}
        version, parts = _prompt()
        files = {**{f"{name}.md": text for name, text in parts.items()}, "rules.md": writer.rules()}
        if item.get("notes"):
            files["notes.md"] = item["notes"]  # from a run that hit the Claude limit
    files["input.json"] = json.dumps({"today": today, "max_searches": searches, **given}, ensure_ascii=False, indent=1)
    made_with = {"prompt_version": version, "skills": given_skills}
    return {**task, "max_searches": searches, "max_turns": MAX_TURNS}, {**skills.for_claude(chosen), **files}, made_with


# --- starting --------------------------------------------------------------------------------


def _start(kind, item=None, search=None):
    """Give one job to Claude in a new sandbox: an item, or a search for topics by its record.

    Returns "started", or why not: "busy" (another run), "changed" (the item), "cap" or "sandbox".
    """
    minutes = min(MAX_MINUTES, _number("RESEARCH_MINUTES", 20) if kind == "discover" else _number("DRAFT_MINUTES", 30))
    run_id, expires_at = store.new_id(), _in_minutes(minutes + sandbox.EXTRA_MINUTES)
    if not store.take_lock(run_id, expires_at):
        return "busy"
    started = False
    try:
        if store.count_runs_today() >= _number("MAX_RUNS_PER_DAY", 15):
            if item:
                _hold(item, "daily_cap", _tomorrow())
            progress.step("claude_daily_cap", until=_tomorrow())
            return "cap"
        task, files, made_with = _task(kind, item, search)
        progress.step("claude_starting", model=readable(task["model"]))
        _note_skills(made_with["skills"])
        if item:
            item = _claim(ITEM_KIND[kind], item, expires_at)
            if not item:
                return "changed"
        password = secrets.token_urlsafe(32)
        store.put_run({
            "id": run_id, "kind": kind, "status": "running", "item_id": item["id"] if item else "",
            "item_version": item["version"] if item else 0, "model": task["model"], "sandbox_id": "",
            "pass_hash": hashlib.sha256(password.encode()).hexdigest(), "started_at": store.now_iso(),
            "expires_at": expires_at, "outcome": "", "result": "", "notes": "", "research": "", "error": "",
            "search_id": search["id"] if search else "", **made_with,
        })
        api = config.env("API_URL", "").rstrip("/") + "/api/agent"
        task |= {"run_id": run_id, "minutes": minutes, "result_url": api + "/result", "progress_url": api + "/progress"}
        box = None
        try:
            box, placeholder = sandbox.create(run_id, minutes)
            # Saved before the launch, so that a sandbox can always be found again and ended.
            store.transition("run", run_id, "running", "running", sandbox_id=box.sandbox_id)
            sandbox.launch(box, placeholder, task, files, password)
            started = True
            return "started"
        except Exception as error:
            why = sandbox.describe(error)
            print(f"run {run_id}: the sandbox could not be started: {why}")
            if box:
                sandbox.kill(box.sandbox_id)
            store.transition("run", run_id, "running", "failed", pass_hash="", error=f"No sandbox: {why}")
            until = _in_minutes(RETRY_MINUTES)
            if item:
                _put_back(ITEM_KIND[kind], item, "e2b", until)
            progress.step("claude_unavailable", until=until)
            return "sandbox"
    finally:
        if not started:
            store.release_lock(run_id)


NOTHING = "nothing to start"


def dispatch(models):
    """Start what is next in line: one item for Claude, if it is free, and one for the free models. Who writes an item
    is the owner's setting or their choice for this item, read each time."""
    if not store.waiting():
        return NOTHING
    results = [_start_next(), _free_next(models)]
    return ", ".join(result for result in results if result != NOTHING) or NOTHING


def _start_next():
    """Give the first of Claude's items to Claude."""
    for _ in range(5):  # an item can change while we look at it; then the next one is due
        item = store.next_waiting(writer="claude")
        if not item:
            return NOTHING
        with progress.of(item["id"]):
            result = _start("draft" if item["kind"] == "topic" else "redraft", item)
        if result != "changed":
            return result
    return "changed"


# --- finishing -------------------------------------------------------------------------------


def _until(run):
    """When Claude's limit ends, if the run gave a time that makes sense."""
    given = run.get("resets_at") or ""
    return given if store.now_iso() < given < _in_minutes(8 * 24 * 60) else _in_minutes(RETRY_MINUTES)


def _seen(run):
    """The searches and pages that the runner saw Claude use, as {queries, pages}. {} from an older sandbox."""
    try:
        return json.loads(run.get("research") or "{}")
    except ValueError:
        return {}


def _line_of_claude():
    usual = store.get_settings()["writer"]
    return [item for item in store.waiting() if store.writer_of(item, usual) == "claude"]


def _settle(run):
    """Apply what a run sent back, which is untrusted. Returns the run's final status and error, or raises
    _Repair when the post is good but for one part."""
    outcome, reason = run["outcome"], " ".join((run.get("error") or "Claude did not finish.").split())[:300]
    if run["kind"] == "discover":
        record = {}
        if run.get("search_id"):  # what Claude searched counts, also if nothing came of it
            queries = research.merge_seen(_seen(run))["queries"]
            record = store.update_search(run["search_id"], queries=queries) or {}
        if outcome == "ok":
            candidates = record.get("candidates") or []
            found = sources.accept(json.loads(run["result"]), _known(), store.get_settings(), candidates)
            _add_topics(found)
            progress.step("search_done", topics=len(found))
            if record:
                store.update_search(record["id"], ranked_by="claude:" + run["model"], error="",
                                    candidates=sources.marked(candidates, found, CLAUDE_FOUND),
                                    finished_at=store.now_iso())
            return "done", ""
        if outcome == "limit":
            first = next(iter(_line_of_claude()), None)
            if first:  # the limit is shared, so the next draft would only find out the hard way
                _hold(first, "claude", _until(run))
            progress.step("claude_limit", until=_until(run))
            return "limit", ""
        progress.step("claude_failed")
        return "failed", reason

    kind = ITEM_KIND[run["kind"]]
    item = _working_on(kind, run["item_id"], run["item_version"])
    if not item:
        return "failed", "The answer came too late: the item was changed in the meantime."
    notes, seen = run.get("notes") or item.get("notes") or "", _seen(run)
    kept = {"notes": notes, "research": _researched(item, seen)}  # for the next try
    if outcome == "limit":
        _put_back(kind, item, "claude", _until(run), **kept)
        progress.step("claude_limit", until=_until(run))
        return "limit", ""
    if outcome != "ok":  # out of time or steps, for example: the next try continues from the notes
        progress.step("claude_failed")
        _fail(kind, item, reason, **kept)
        return "failed", reason
    facts = []
    try:
        post, facts = writer.accept(json.loads(run["result"]), _note(kind, item), "claude:" + run["model"],
                                    _recent(kind, item))
        _save(kind, item, _draft_id(run), post, facts, _made_with(run), seen)
        return "done", ""
    except writer.Repairable as broken:
        # Kept on the item before anything slow, so that even a crash leaves the next try a head start.
        item = store.transition(kind, item["id"], "drafting", "drafting", expect_version=item["version"],
                                facts=_all_facts(broken.facts, item), expires_at=_in_minutes(FREE_MINUTES), **kept)
        if not item:
            return "failed", "The answer came too late: the item was changed in the meantime."
        raise _Repair(kind, item, _draft_id(run), broken, _made_with(run)) from None
    except Exception as error:
        message = _readable(error)
        _fail(kind, item, message, facts=_all_facts(facts, item), **kept)
        return "failed", message


def _give_up(run):
    """The worker died while it handled this answer. Once is enough: every new try would hold up the whole line."""
    error = "Claude's answer could not be processed. Try again."
    if run["kind"] != "discover":
        kind = ITEM_KIND[run["kind"]]
        item = _working_on(kind, run["item_id"], run["item_version"])
        if item and kind == "topic" and store.get_draft(run["id"]):  # it died right after the draft was saved
            store.transition(kind, item["id"], "drafting", "drafted", expect_version=item["version"], error="")
            return "done", ""
        if item:
            _fail(kind, item, error, notes=run.get("notes") or item.get("notes") or "")
    return "failed", error


def _all_facts(new, item):
    """Newly proved facts first, then those the item already had."""
    known = {fact["fact"] for fact in new}
    return (new + [fact for fact in item.get("facts") or [] if fact["fact"] not in known])[:research.MAX_CLAIMS]


class _Repair(Exception):
    """Work for the free models after the run is closed: (kind, item, draft id, what writer.accept raised, the prompt
    version and skills that Claude wrote with)."""


def _end_sandbox(run):
    # Whoever writes the next post: a run that began with Claude also ends with it.
    if run["sandbox_id"] and store.claude_possible():
        sandbox.kill(run["sandbox_id"])


def _finish(run_id):
    """Close a run that sent its answer. Returns the closed run, or None if there was nothing to do."""
    run = store.get_run(run_id)
    if not run or run["status"] != "returned" or (run.get("finishing_until") or "") > store.now_iso():
        print(f"skipped: run {run_id} is not waiting to be finished")
        return None
    tried = run.get("tries") or 0
    run = store.transition("run", run_id, "returned", "returned", expect_version=run["version"], tries=tried + 1,
                           finishing_until=_in_minutes(FINISH_MINUTES))
    if not run:
        return None
    _end_sandbox(run)
    repair = None
    try:
        with progress.of(run["item_id"] or run.get("search_id") or run_id):
            if run["outcome"] == "ok":
                progress.step("claude_done")
            status, error = _give_up(run) if tried else _settle(run)
    except _Repair as work:
        status, error, repair = "done", str(work.args[3]), work.args
    except Exception as problem:
        status, error = "failed", _readable(problem)
    print(f"run {run_id}: {run['kind']} {status} {error}")
    closed = store.transition("run", run_id, "returned", status, error=error, result="", notes="", research="")
    store.release_lock(run_id)
    return closed and {**closed, "repair": repair}


def _after(run, models):
    """What the free models still have to do for a closed run. It takes minutes, so the next run starts first."""
    if run["kind"] == "discover":
        if run["status"] != "done":
            if run.get("search_id"):
                store.add_step(run["search_id"], "free_instead")
            _search_free(models, run.get("search_id"))
    elif run["status"] == "done":
        if run.get("repair"):
            _repair(*run["repair"], models)
        _verify(_draft_id(run), models)


def _repair(kind, item, draft_id, broken, made_with, models):
    """One try to save a whole Claude run that only lacks a proved opening or good slides."""
    part = "opening of the post" if broken.opening else "slides"
    try:
        with progress.of(item["id"]):
            post = writer.repair(broken, _topic_of(kind, item), _note(kind, item), models, _recent(kind, item),
                                 {**_prompt()[1], "skills": skills.as_text(_skills("draft"))[0]})
            _save(kind, item, draft_id, post, _all_facts(broken.facts, item), made_with)
        print(f"repaired: {part}")
    except Exception as error:
        _fail(kind, item, f"The {part} could not be proved with the sources, and one repair did not work: "
                          f"{_readable(error)} The proved facts are kept, so trying again is quick.",
              facts=_all_facts(broken.facts, item))


def _verify(draft_id, models):
    """Mark which claims their quotes really prove, and list the sentences without proof for the owner. The post
    itself stays as it is, and a draft never fails here."""
    draft = store.get_draft(draft_id)
    if not draft or draft["status"] != "ready" or draft.get("unproven_checked") is not None:
        return
    with progress.of(draft_id):
        try:
            found = {**writer.verify(draft, draft["facts"], _note("draft", draft), models), "unproven_checked": True}
            print(f"{len(found['unproven'])} sentences without proof")
        except Exception as error:
            found = {"unproven_checked": False}  # every claim stays marked as unchecked
            print(f"the claims were not checked: {_readable(error)}")
            progress.step("check_failed")
        progress.step("ready")
    # The owner may save an edit while the check runs. The result is about the claims and slides, which an edit does
    # not change, so it goes to the new version. It never brings the old text back.
    now = draft
    for _ in range(VERIFY_TRIES):
        if store.transition("draft", draft_id, "ready", "ready", expect_version=now["version"], **found):
            return
        now = store.get_draft(draft_id)
        same = now and all(now.get(name) == draft.get(name) for name in ("claims", "slides"))
        if not same or now["status"] != "ready" or now.get("unproven_checked") is not None:
            break
    print("the check came too late: the draft was changed")


def finish(run_id, models):
    run = _finish(run_id)
    if not run:
        return "nothing to finish"
    next_one = _start_next()
    _after(run, models)
    return f"{run['status']}, next: {next_one}"


def tick(models):
    """Every half hour: close what got stuck, then start what waits. Reads almost nothing when idle."""
    ended, in_hand = [], set()
    for run in store.open_runs():
        if run["status"] == "returned":  # its `finish` never ran, or stopped halfway
            closed = _finish(run["id"])
        elif run["expires_at"] <= store.now_iso():
            closed = _expire(run)
        else:
            continue
        if closed:
            ended.append(closed)
        else:  # another call is finishing it right now
            in_hand.add(run["item_id"])
    for item in store.expired():
        if item["id"] not in in_hand:
            _fail(item["kind"], item, "Writing did not finish in time. Try again.")
    if not ended and not store.waiting():
        return NOTHING
    results = [_start_next()]
    for run in ended:
        _after(run, models)
    results.append(_free_next(models))
    return ", ".join(result for result in results if result != NOTHING) or NOTHING


def _expire(run):
    """Close a run that never answered."""
    closed = store.transition("run", run["id"], "running", "failed", expect_version=run["version"], pass_hash="",
                              error="No answer in time.")
    if not closed:
        return None  # its answer came in just now
    print(f"run {run['id']}: no answer in time")
    _end_sandbox(run)
    store.add_step(run["item_id"] or run.get("search_id") or run["id"], "claude_failed")
    if run["kind"] != "discover":
        kind = ITEM_KIND[run["kind"]]
        item = _working_on(kind, run["item_id"], run["item_version"])
        if item:
            _fail(kind, item, "Claude did not answer in time. Try again.")
    store.release_lock(run["id"])
    return closed


# --- topics ----------------------------------------------------------------------------------


def _known(query=""):
    """What a search must not bring again: everything suggested or written. A search for exact words may bring back a
    story that was only suggested or skipped, unless it is already listed under the same words."""
    topics = store.list_topics(limit=200)
    if query:
        topics = [t for t in topics if t["status"] not in ("suggested", "skipped")
                  or t["status"] == "suggested" and _same_words(t.get("query"), query)]
    # Topics expire, drafts do not, so drafts also remember what has been written about.
    return topics + [{"title": d.get("topic_title"), "kind": d.get("kind")} for d in store.list_drafts()]


def _same_words(a, b):
    return (a or "").casefold() == (b or "").casefold()


def _add_topics(found, query=""):
    # `query` of a topic is the one of My topics that it belongs to; `searched` is what its search was for.
    for topic in found:
        store.put_topic({**topic, "status": "suggested", "note": "", "error": "", "wait_reason": "", "retry_after": "",
                         "searched": query})
    print(f"saved {len(found)} topics")


def _search_free(models, search_id, query=""):
    """Search with the free models, and close the record of the search whatever happens."""
    record = search_id and store.update_search(search_id, by="free") or {}
    seen, error = {}, ""
    try:
        with progress.of(search_id):
            settings = store.get_settings()
            settings["skills"], seen["skills"] = _for_free("topics")
            found = sources.shortlist(_known(query), models, settings, query, seen)
            _add_topics(found, query)
            progress.step("search_done", topics=len(found))
    except Exception as problem:
        error = _readable(problem)
        if search_id:
            store.add_step(search_id, "failed")
        raise
    finally:
        if seen.get("ranked_by") == "popularity":  # no model chose, so no skill was used
            seen["skills"] = []
        if record:
            seen["queries"] = list(dict.fromkeys([*(record.get("queries") or []), *seen.get("queries", [])]))
            store.update_search(search_id, **seen, error=error, finished_at=store.now_iso())


def discover(models, query=""):
    """Look for topics: a normal search, or one for the owner's exact words. A repeat of the same does nothing.

    The free models always do a search for exact words, next to whatever else runs: it takes seconds, and somebody who
    adds eight topics must not use up half of the day's Claude runs."""
    query = " ".join(query.split())
    since = datetime.now(timezone.utc) - timedelta(minutes=REPEAT_MINUTES)
    if any(not t.get("own") and t["id"] > since.strftime("%Y%m%d%H%M%S") and _same_words(t.get("searched"), query)
           for t in store.list_topics()):
        return "skipped: topics were already found a few minutes ago"
    last = store.latest_search() or {"finished_at": "never"}
    if not last["finished_at"] and last["started_at"] > _text(since) and _same_words(last.get("query"), query) \
            or not query and any(run["kind"] == "discover" for run in store.open_runs()):
        return "skipped: a search is already running"
    settings = store.get_settings()
    claude = not query and store.writer_of(usual=settings["writer"]) == "claude" and not any(
        (item.get("retry_after") or "") > store.now_iso() for item in _line_of_claude())
    search = store.put_search({
        "query": query, "by": "claude" if claude else "free", "ranked_by": "", "queries": [], "candidates": [],
        "interests": {name: settings[name] for name in ("always", "skip")}, "skills": [],
        "sources": sources.listed(query, settings["always"], search=not claude),
    })
    if claude:
        with progress.of(search["id"]):
            if _start("discover", search=search) == "started":
                return "started"
            progress.step("free_instead")
    _search_free(models, search["id"], query)
    return "searched with the free models"


# --- the free models -------------------------------------------------------------------------


def _write_free(kind, item, models):
    """The whole job inside this Lambda. The item is already `drafting` and ours."""
    with progress.of(item["id"]):
        draft_id, message = _compose(kind, item, models)
    if draft_id:
        _verify(draft_id, models)
    return message


def _compose(kind, item, models):
    """(id of the finished draft or None, what happened)."""
    seen = {}
    try:
        version, parts = _prompt()
        parts["skills"], given = _for_free("draft")
        topic = _topic_of(kind, item)
        facts = _proved(item)
        if len(facts) < research.MIN_FACTS:
            facts = research.research(topic, models, seen, parts["instructions"])
        previous = item if kind == "draft" and item.get("text") else None
        post = writer.write(topic, facts, models, previous, _instructions(kind, item), _recent(kind, item), parts)
        draft_id = store.new_id() if kind == "topic" else item["id"]
        _save(kind, item, draft_id, post, facts, {"prompt_version": version, "skills": given}, seen)
    except Exception as error:
        message = _readable(error)
        _fail(kind, item, message, research=_researched(item, seen))
        return None, message
    return draft_id, "written with the free models"


def _free_next(models):
    """Write the first item in line that is for the free models. Claude's limit does not hold them."""
    for _ in range(5):
        item = store.next_waiting(writer="free")
        if not item or models.time_left() < FREE_SECONDS:  # another call or the next tick takes it
            return NOTHING
        claimed = _claim(item["kind"], item, _in_minutes(FREE_MINUTES))
        if claimed:
            return _write_free(item["kind"], claimed, models)
    return "changed"


def free(kind, id, version, models):
    """The owner chose the free models. The API already moved the item to `drafting`."""
    if kind not in IN_LINE:
        raise ValueError(f"unknown kind: {kind!r}")
    item = store.transition(kind, id, "drafting", "drafting", expect_version=version)
    if not item:
        return "skipped: this was already handled"
    return _write_free(kind, item, models)


# --- entry -----------------------------------------------------------------------------------


def handler(event, context=None):
    models, action = Models(_deadline(context)), event.get("action")
    if action == "discover":
        result = discover(models, event.get("query") or "")
    elif action == "dispatch":
        result = dispatch(models)
    elif action == "tick":
        result = tick(models)
    elif action == "finish":
        result = finish(event["run_id"], models)
    elif action == "free":
        result = free(event["kind"], event["id"], event["version"], models)
    else:
        raise ValueError(f"unknown action: {action!r}")
    print(f"{action}: {result}")
    return {"result": result}
