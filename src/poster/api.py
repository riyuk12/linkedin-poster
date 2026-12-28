"""Function URL handler: serves the page and the JSON API, and takes in the results of agent runs.

Only publish_draft() can post anything, and only when the owner confirms it on the page: no agent,
schedule, tick or retry calls it."""

import base64
import gzip
import hashlib
import hmac
import json
import logging
import re
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

from . import auth, buffer, config, prompt, skill_import, skills, store

log = logging.getLogger(__name__)
logging.getLogger().setLevel(logging.INFO)

PAGE = Path(__file__).parent / "web" / "index.html"
MAX_POST_CHARS = 3000
MAX_BODY_BYTES = 64 * 1024
MAX_RESULT_BYTES = 300 * 1024
MAX_NOTES_BYTES = 100 * 1024
MAX_RESEARCH_BYTES = 40 * 1024
MAX_SKIP = 30
MAX_QUERY = 200
MAX_PROMPT_BYTES = 300 * 1024  # also of a skill
HISTORY = 10  # decided drafts in the list; each costs about 2 read units at every refresh
PROGRESS_SECONDS = 15  # between two reports from one sandbox
CHECK_MINUTES = 15  # after this long without a result, the fact check is taken as lost
UNCLEAR_MINUTES = 2  # a post that Buffer has not confirmed by then may or may not exist
CONFIRM_MINUTES = 10  # LinkedIn usually answers Buffer within seconds; after this the owner may decide
PREPARE_SECONDS = 35  # slides that take longer are not posted: the function stops after 60 seconds
CHECK_SECONDS, MAX_CHECKS = 60, 15  # questions about one post: a free Buffer account has about 30 requests a day
FREE_RUN_MINUTES = 15  # the worker's own time limit
SEARCH_MINUTES = 45  # no search takes this long; one without an end was cut off


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


# --- requests and responses ---


def _security_headers(csp="default-src 'none'; frame-ancestors 'none'"):
    return {
        "Content-Security-Policy": csp,
        "Strict-Transport-Security": "max-age=31536000",
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "Referrer-Policy": "no-referrer",
        "Cross-Origin-Opener-Policy": "same-origin",
        "X-Robots-Tag": "noindex, nofollow",
        "Cache-Control": "no-store",
    }


def _reply(status, data, cookies=None):
    response = {
        "statusCode": status,
        "headers": {"Content-Type": "application/json; charset=utf-8", **_security_headers()},
        "body": json.dumps(data, ensure_ascii=False),
    }
    if cookies:
        response["cookies"] = cookies
    return response


@lru_cache(maxsize=1)
def _page():
    """The page, gzipped and base64-encoded, and its content security policy."""
    html = PAGE.read_text(encoding="utf-8")

    def hashes(tag):
        blocks = re.findall(rf"<{tag}>(.*?)</{tag}>", html, re.S)
        digests = [base64.b64encode(hashlib.sha256(b.encode()).digest()).decode() for b in blocks]
        return " ".join(f"'sha256-{d}'" for d in digests) or "'none'"

    images = "'self'"
    bucket = config.env("BUCKET_NAME")
    region = config.env("AWS_REGION") or config.env("AWS_DEFAULT_REGION")
    if bucket and region:
        images += f" https://{bucket}.s3.{region}.amazonaws.com"
    csp = (
        f"default-src 'none'; script-src {hashes('script')}; style-src {hashes('style')}; "
        f"img-src {images}; connect-src 'self'; base-uri 'none'; form-action 'none'; "
        "frame-ancestors 'none'; require-trusted-types-for 'script'"
    )
    return base64.b64encode(gzip.compress(html.encode(), mtime=0)).decode(), csp


def _body(event, limit=MAX_BODY_BYTES):
    raw = event.get("body") or ""
    try:
        if len(raw) <= 2 * limit and event.get("isBase64Encoded"):
            raw = base64.b64decode(raw).decode()
        if len(raw) > limit or len(raw.encode()) > limit:
            raise ApiError(413, "That is too long.")
        data = json.loads(raw) if raw else {}
    except (ValueError, RecursionError):
        raise ApiError(400, "The request was not valid JSON.")
    if not isinstance(data, dict):
        raise ApiError(400, "The request was not a JSON object.")
    return data


def _text(body, name, label, limit, required=False):
    value = body.get(name)
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise ApiError(400, f"{label} must be text.")
    value = value.replace("\r\n", "\n").strip()
    if required and not value:
        raise ApiError(400, f"{label} is empty.")
    if len(value) > limit:
        raise ApiError(400, f"{label} is longer than {limit} characters.")
    return value


def _version(body, required=True):
    version = body.get("version")
    if version is None and not required:
        return None
    if type(version) is not int:
        raise ApiError(400, "The version is missing.")
    return version


# --- helpers ---


def _in_minutes(minutes):
    return (datetime.now(timezone.utc) + timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _stuck(item):
    """The run that was writing this item is past its time limit."""
    return item["status"] == "drafting" and "" < (item.get("expires_at") or "") < store.now_iso()


def _being_checked(draft):
    """The worker still checks the facts. An approval now would leave them unchecked for good."""
    return draft.get("unproven_checked") is None and draft["updated_at"] > _in_minutes(-CHECK_MINUTES)


def _found(item, what):
    if not item:
        raise ApiError(404, f"This {what} no longer exists.")
    return item


def _changed(what):
    return ApiError(409, f"This {what} changed in the meantime. Reload it and look again.")


def _post_length(text):
    """LinkedIn counts UTF-16 units, as JavaScript does."""
    return len(text.encode("utf-16-le")) // 2


def _digest(text):
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def _without_notes(item):
    """The worker's own data is large, and the page does not need it."""
    return {name: value for name, value in item.items() if name not in ("facts", "notes", "slides")}


def _show_draft(draft):
    """Adds `cover_url` (the first slide), `slide_count`, `alt`, `stuck`, and `edited`: whether the
    text is the user's own edit. Links are long, so the others come from get_files."""
    shown = _without_notes(draft)
    edited = shown.pop("edited_digest", None)
    shown["edited"] = bool(edited) and edited == _digest(draft.get("text") or "")
    shown["stuck"] = _stuck(draft)
    shown["posting"] = _posting(draft)
    shown["alt"] = str(draft.get("alt") or draft.get("topic_title") or "")
    keys = draft.get("image_keys") or []
    shown["slide_count"] = len(keys)
    shown["cover_url"] = store.file_url(keys[0]) if keys else None
    return shown


def _posting(draft):
    """Where a post is on its way to LinkedIn: "sending" (to Buffer), "waiting" (Buffer has it, LinkedIn
    has not confirmed), "late" (the same for too long), "unclear" (nobody knows if it exists), or ""."""
    if draft["status"] == "unknown":
        return "unclear"
    if draft["status"] != "publishing":
        return ""
    if draft.get("buffer_post_id"):
        return "late" if draft["sent_to_buffer_at"] < _in_minutes(-CONFIRM_MINUTES) else "waiting"
    return "unclear" if draft["updated_at"] < _in_minutes(-UNCLEAR_MINUTES) else "sending"


def _document_title(draft):
    return " ".join(str(draft.get("title") or draft.get("topic_title") or "Slides").split())


def _file_name(draft):
    words = re.sub(r"[^a-z0-9]+", "-", str(draft.get("title") or draft.get("topic_title") or "").lower())
    return f"linkedin-{words.strip('-')[:50].strip('-') or 'post'}"


def _show_topic(topic):
    return {**_without_notes(topic), "stuck": _stuck(topic)}


def _in_work(kind, item, usual):
    """Adds what the page shows under everything in work: `uses` (who writes it) and `step` (what happens now)."""
    checking = kind == "draft" and item["status"] == "ready" and item.get("unproven_checked") is None
    if not checking and item["status"] not in ("picked", "waiting", "drafting"):
        return item
    steps = store.get_progress(item["id"])
    return {**item, "uses": store.writer_of(item, usual), "step": steps[-1] if steps else None}


def _writer(body):
    """The choice for this one draft; "" follows the switch."""
    writer = body.get("writer") or ""
    if writer not in ("", "claude", "free"):
        raise ApiError(400, "The writer must be claude or free.")
    if writer == "claude" and not store.claude_possible():
        raise ApiError(400, "Claude is not set up yet.")
    return writer


def _hold(line, usual):
    """Why Claude may not start anything yet, or None. One item's limit holds all of Claude's items."""
    last = max((item for item in line if store.writer_of(item, usual) == "claude"), key=lambda item: item.get("retry_after") or "", default={})
    if (last.get("retry_after") or "") <= store.now_iso():
        return None
    return {"reason": last.get("wait_reason", ""), "until": last["retry_after"]}


@lru_cache(maxsize=1)
def _lambda_client():
    import boto3

    return boto3.client("lambda")


def _invoke_worker(event):
    _lambda_client().invoke(
        FunctionName=config.env("WORKER_FUNCTION_NAME"),
        InvocationType="Event",
        Payload=json.dumps(event).encode(),
    )


def _join_line(item):
    """Tell the worker that something is waiting; returns the item with its `place`; 1 is next."""
    try:
        _invoke_worker({"action": "dispatch"})
    except Exception:  # the item is safely in line, and the worker's half-hourly tick starts it
        log.exception("could not start the worker")
    ids = [waiting["id"] for waiting in store.waiting()]
    return {**item, "place": ids.index(item["id"]) + 1} if item["id"] in ids else item


def _start_free(kind, before):
    """Write with the free models now, outside the line. The worker claims this exact version."""
    expires_at = _in_minutes(FREE_RUN_MINUTES)
    item = store.transition(
        kind, before["id"], before["status"], "drafting", expect_version=before["version"],
        error="", wait_reason="", retry_after="", expires_at=expires_at, writer="free",
    )  # fmt: skip
    if not item:
        raise _changed(kind)
    store.add_step(item["id"], "free_instead")
    try:
        _invoke_worker({"action": "free", "kind": kind, "id": item["id"], "version": item["version"]})
    except Exception:
        log.exception("could not start the worker")
        store.transition(
            kind, item["id"], "drafting", before["status"], expect_version=item["version"],
            **{name: before.get(name, "") for name in ("error", "wait_reason", "retry_after", "writer")},
        )  # fmt: skip
        raise ApiError(502, "The writer could not be started. Try again.")
    return item


# --- topics ---


def get_topics(_id, _body):
    usual = store.get_settings()["writer"]
    return 200, {"topics": [_in_work("topic", _show_topic(t), usual) for t in store.list_topics()], "now": store.now_iso()}


def add_topic(_id, body):
    title = _text(body, "title", "The topic", 300, required=True)
    url = _text(body, "url", "The link", 2000)
    note, writer = _text(body, "note", "The angle", 2000), _writer(body)
    if url and not re.match(r"https?://[^\s/]+\S*$", url, re.I):
        raise ApiError(400, "The link must start with http:// or https://.")
    topic = store.put_topic(
        {
            "title": title, "summary": "", "why": "", "angle": "", "score": 0, "own": True,
            "sources": [{"title": url, "url": url}] if url else [],
            "status": "picked", "note": note, "error": "",
            "approved_at": store.now_iso(), "wait_reason": "", "retry_after": "", "writer": writer,
        }
    )  # fmt: skip
    store.new_progress(topic["id"])
    return 202, {"topic": _join_line(_show_topic(topic))}


def pick_topic(id, body):
    note = _text(body, "note", "The angle", 2000)
    topic = _found(store.get_topic(id), "topic")
    allowed = ["suggested", "failed", *(["drafting"] if _stuck(topic) else [])]
    fields = {
        "error": "", "wait_reason": "", "retry_after": "", "writer": _writer(body),
        "approved_at": topic.get("approved_at") or store.now_iso(),  # a retry keeps its place
    }  # fmt: skip
    if note or "note" in body:
        fields["note"] = note
    picked = store.transition("topic", id, allowed, "picked", expect_version=topic["version"], **fields)
    if not picked:
        raise ApiError(409, "This topic was already picked or skipped.")
    store.new_progress(id)
    return 202, {"topic": _join_line(_show_topic(picked))}


def free_topic(id, _body):
    topic = _found(store.get_topic(id), "topic")
    if topic["status"] not in ("picked", "failed"):
        raise _changed("topic")
    return 202, {"topic": _show_topic(_start_free("topic", topic))}


def skip_topic(id, _body):
    _found(store.get_topic(id), "topic")
    topic = store.transition("topic", id, ["suggested", "picked", "failed"], "skipped")
    if not topic:
        raise ApiError(409, "This topic was already picked or skipped.")
    return 200, {"topic": _show_topic(topic)}


def discover(_id, body):
    """A search for new topics; with `query`, for exactly these words."""
    query = " ".join(_text(body, "query", "The search", MAX_QUERY).split())
    try:
        _invoke_worker({"action": "discover", **({"query": query} if query else {})})
    except Exception:
        log.exception("could not start the worker")
        raise ApiError(502, "The search could not be started. Try again.")
    return 202, {"started": True}


def latest_search(_id, _body):
    """What the newest search read and found, or null. `stuck`: it has no end and never will."""
    search = store.latest_search()
    if search:
        search["steps"] = store.get_progress(search["id"])
        search["stuck"] = not search.get("finished_at") and search["started_at"] < _in_minutes(-SEARCH_MINUTES)
    return 200, {"search": search, "now": store.now_iso()}


# --- drafts ---


def get_drafts(_id, _body):
    """Also `line`: the ids of the waiting topics and drafts, first in line first."""
    drafts = store.list_drafts(HISTORY)
    line, usual = store.waiting(drafts), store.get_settings()["writer"]
    return 200, {
        "drafts": [_in_work("draft", _show_draft(d), usual) for d in drafts],
        "line": [item["id"] for item in line],
        "hold": _hold(line, usual),
        "now": store.now_iso(),
    }


def get_files(id, _body):
    """Links to every slide and the PDF of this version. They work for an hour."""
    draft = _found(store.get_draft(id), "draft")
    keys, name = draft.get("image_keys") or [], _file_name(draft)
    return 200, {
        "version": draft["version"],
        "image_urls": [store.file_url(key) for key in keys],
        "download_urls": [store.file_url(key, f"{name}-{n}.png") for n, key in enumerate(keys, 1)],
        "pdf_url": store.file_url(draft["pdf_key"], f"{name}.pdf") if draft.get("pdf_key") else None,
    }


def _move(id, version, from_statuses, to_status, **fields):
    """One step of a draft, only if it is still exactly the version the user saw."""
    _found(store.get_draft(id), "draft")
    draft = store.transition("draft", id, from_statuses, to_status, expect_version=version, **fields)
    if not draft:
        raise _changed("draft")
    return 200, {"draft": _show_draft(draft)}


def save_draft(id, body):
    version = _version(body)
    text = _text(body, "text", "The post", 20000, required=True)
    if _post_length(text) > MAX_POST_CHARS:
        raise ApiError(400, f"The post is longer than {MAX_POST_CHARS} characters.")
    draft = _found(store.get_draft(id), "draft")
    hook = _text(body, "hook", "The opening", 20000)
    # The opening is always the start of the text; "" if the page can no longer tell where it ends.
    fields = {"text": text, "hook": hook if text.startswith(hook) else ""}
    if text != draft.get("text"):
        fields["edited_digest"] = _digest(text)
    return _move(id, version, "ready", "ready", **fields)


def _complete(draft):
    return bool((draft.get("text") or "").strip() and draft.get("image_keys") and draft.get("pdf_key"))


def approve_draft(id, body):
    """`version` pins the exact text and slides the user saw. Only approved posts can be copied out."""
    version = _version(body)
    draft = _found(store.get_draft(id), "draft")
    if draft["status"] != "ready" or draft["version"] != version:
        raise _changed("draft")
    if not (draft.get("text") or "").strip():
        raise ApiError(400, "The post is empty.")
    if _post_length(draft["text"]) > MAX_POST_CHARS:
        raise ApiError(400, f"The post is longer than {MAX_POST_CHARS} characters.")
    if not _complete(draft):
        raise ApiError(400, "The slides of this draft are missing. Ask for a redraft first.")
    if _being_checked(draft):
        raise ApiError(409, "The facts are still being checked. Try again in a few minutes.")
    return _move(id, version, "ready", "approved", approved_at=store.now_iso(), post_error="")


def posted_draft(id, body):
    return _move(id, _version(body), "approved", "posted", posted_at=store.now_iso(), post_error="")


def reopen_draft(id, body):
    return _move(id, _version(body), "approved", "ready", post_error="")


# --- posting to LinkedIn through Buffer ---


def get_linkedin(_id, _body):
    """The LinkedIn profile that posts go to. `problem` says why nothing can be posted, or is ""."""
    try:
        found = buffer.channel()
    except buffer.NotConnected:
        return 200, {"connected": False, "channel": "", "name": "", "link": "", "problem": ""}
    except buffer.Refused as error:
        return 200, {"connected": True, "channel": "", "name": "", "link": "", "problem": str(error)}
    return 200, {"connected": True, "channel": found["id"], **{name: found[name] for name in ("name", "link", "problem")}}


def publish_draft(id, body):
    """Post one approved draft now. `version` pins the text and slides, `channel` the profile that the
    owner saw. The first of two clicks takes the draft out of `approved`, so the second finds nothing to send."""
    version, seen, start = _version(body), body.get("channel"), time.monotonic()
    draft = _found(store.get_draft(id), "draft")
    if draft["status"] != "approved" or draft["version"] != version:
        raise _changed("draft")
    if not _complete(draft):
        raise ApiError(400, "The text or the slides of this draft are missing.")
    claimed = store.transition(
        "draft", id, "approved", "publishing", expect_version=version,
        post_error="", buffer_post_id="", sent_to_buffer_at="", checked_at="", checks=0,
    )  # fmt: skip
    if not claimed:
        raise _changed("draft")

    def back(reason):
        """Nothing was posted, for sure."""
        moved = store.transition(
            "draft", id, "publishing", "approved", expect_version=claimed["version"], post_error=reason
        )
        return 200, {"draft": _show_draft(moved or store.get_draft(id))}

    try:
        channel = buffer.channel()
        if channel["problem"]:
            return back(channel["problem"])
        if channel["id"] != seen:
            return back("The connected LinkedIn profile is not the one you saw. Look at it again.")
        pdf = store.read_file(claimed["pdf_key"])
        asset = buffer.upload(pdf, _file_name(claimed) + ".pdf", channel["organization"])
    except buffer.NotConnected:
        return back("LinkedIn is not connected yet.")
    except buffer.Refused as error:
        return back(f"{error} Nothing was posted.")
    except Exception:
        log.exception("could not prepare the post")
        return back("The slides could not be read. Nothing was posted.")
    if time.monotonic() - start > PREPARE_SECONDS:
        return back("Sending the slides took too long. Nothing was posted. Try again.")

    # The last step before the post exists. It fails if anybody decided about the draft meanwhile.
    claimed = store.transition("draft", id, "publishing", "publishing", expect_version=claimed["version"])
    if not claimed:
        raise _changed("draft")
    try:
        post = buffer.publish(channel["id"], claimed["text"], asset, _document_title(claimed))
    except (buffer.Refused, buffer.NotConnected) as error:
        return back(f"{error} Nothing was posted.")
    except Exception as error:
        if not isinstance(error, buffer.Unclear):
            log.exception("posting ended without an answer")
        unclear = store.transition("draft", id, "publishing", "unknown", expect_version=claimed["version"])
        return 200, {"draft": _show_draft(unclear or store.get_draft(id))}
    now = store.now_iso()
    sent = store.transition(
        "draft", id, "publishing", "publishing", expect_version=claimed["version"],
        buffer_post_id=post["id"], sent_to_buffer_at=now, checked_at=now,
    )  # fmt: skip
    return 200, {"draft": _show_draft(_settle(sent, post) if sent else store.get_draft(id))}


def _settle(draft, post):
    """Move a draft to what Buffer says about its post."""
    if post["state"] == "sent":
        at = _utc(post["sent_at"]) or store.now_iso()
        moved = store.transition(
            "draft", draft["id"], "publishing", "posted", expect_version=draft["version"], posted_at=at, post_url=post["link"]
        )
    elif post["state"] == "error":
        reason = f"LinkedIn did not take the post: {post['error'] or 'Buffer gives no reason.'}"
        moved = store.transition(
            "draft", draft["id"], "publishing", "approved", expect_version=draft["version"], post_error=reason, buffer_post_id=""
        )
    else:
        return draft
    return moved or store.get_draft(draft["id"])


def check_draft(id, _body):
    """Ask Buffer whether LinkedIn has the post. Only reads, and only so often, whatever the page asks for."""
    draft = _found(store.get_draft(id), "draft")
    due = draft.get("checks", 0) < MAX_CHECKS and draft.get("checked_at", "") <= _in_minutes(-CHECK_SECONDS / 60)
    if _posting(draft) in ("waiting", "late") and due:
        asked = store.transition(
            "draft", id, "publishing", "publishing", expect_version=draft["version"],
            checked_at=store.now_iso(), checks=draft.get("checks", 0) + 1,
        )  # fmt: skip
        if asked:  # else another tab asks right now
            try:
                draft = _settle(asked, buffer.look(asked["buffer_post_id"]))
            except (buffer.NotConnected, buffer.Refused):
                draft = asked
    return 200, {"draft": _show_draft(draft)}


def resolve_draft(id, body):
    """The owner looked on LinkedIn, because nobody else can tell whether the post is there."""
    version, posted = _version(body), body.get("posted")
    if type(posted) is not bool:
        raise ApiError(400, "Say whether it was posted.")
    draft = _found(store.get_draft(id), "draft")
    if _posting(draft) not in ("unclear", "late"):
        raise _changed("draft")
    if posted:
        return _move(id, version, draft["status"], "posted", posted_at=store.now_iso())
    return _move(id, version, draft["status"], "approved", post_error="", buffer_post_id="")


def reject_draft(id, body):
    return _move(id, _version(body, required=False), ["ready", "failed"], "rejected")


def redraft(id, body):
    instructions = _text(body, "instructions", "The instruction", 2000)
    version = _version(body, required=False)
    draft = _found(store.get_draft(id), "draft")
    allowed = ["ready", "failed", *(["drafting"] if _stuck(draft) else [])]
    _, moved = _move(
        id, draft["version"] if version is None else version, allowed, "waiting",
        requested_at=store.now_iso(), instructions=instructions, error="", wait_reason="", retry_after="",
        writer=_writer(body),
    )  # fmt: skip
    store.new_progress(id)
    return 202, {"draft": _join_line(moved["draft"])}


def free_draft(id, body):
    version = _version(body)
    draft = _found(store.get_draft(id), "draft")
    if draft["status"] not in ("waiting", "failed") or draft["version"] != version:
        raise _changed("draft")
    return 202, {"draft": _show_draft(_start_free("draft", draft))}


def restore_draft(id, body):
    """Keep the previous version instead of a failed or waiting redraft. It still needs approval."""
    version = _version(body)
    draft = _found(store.get_draft(id), "draft")
    if draft["status"] in ("failed", "waiting") and draft["version"] == version and not _complete(draft):
        raise ApiError(400, "There is no complete previous version to keep.")
    return _move(
        id, version, ["failed", "waiting"], "ready", error="", wait_reason="", retry_after=""
    )


# --- the owner's topics ---


def _entries(body, name, most, longest):
    given = body[name]
    if not isinstance(given, list) or not all(isinstance(entry, str) for entry in given):
        raise ApiError(400, "The topics must be lists of text.")
    kept = {}
    for entry in (" ".join(entry.split()) for entry in given):
        if len(entry) > longest:
            raise ApiError(400, f"That is longer than {longest} characters.")
        if entry:
            kept.setdefault(entry.casefold(), entry)
    if len(kept) > most:
        raise ApiError(400, f"This list can have at most {most} entries. Remove one first.")
    return list(kept.values())


def _show_settings(settings):
    """`writer` is who writes the next draft, `claude` whether Claude can be chosen."""
    return {**settings, "writer": store.writer_of(usual=settings["writer"]), "claude": store.claude_possible()}


def get_settings(_id, _body):
    return 200, _show_settings(store.get_settings())


def _follow_the_switch(writer):
    """Everything in line without a choice of its own changes the writer at once. The free models
    need not wait for Claude's limit. What is being written now ends as it began."""
    for item in store.waiting() if writer == "free" else []:
        if item.get("retry_after") and store.writer_of(item, writer) == "free":
            store.transition(
                item["kind"], item["id"], item["status"], item["status"], expect_version=item["version"],
                wait_reason="", retry_after="",
            )  # fmt: skip
    try:
        _invoke_worker({"action": "dispatch"})
    except Exception:  # the worker's half-hourly tick starts it
        log.exception("could not start the worker")


def put_settings(_id, body):
    """`always` (My topics), `skip`, `writer`, or several; what is not sent stays as it is."""
    version, now = _version(body), store.get_settings()
    always = _entries(body, "always", store.MAX_ALWAYS, MAX_QUERY) if "always" in body else now["always"]
    skip = _entries(body, "skip", MAX_SKIP, 100) if "skip" in body else now["skip"]
    writer = _writer(body) or now["writer"]
    saved = store.put_settings(always, skip, version, writer)
    if not saved:
        raise ApiError(409, "Your topics were changed somewhere else in the meantime.")
    if writer != now["writer"]:
        _follow_the_switch(writer)
    return 200, _show_settings(saved)


def get_progress(id, _body):
    return 200, {"steps": store.get_progress(id)}


# --- the writing prompt ---


def _show_prompt(saved):
    return {
        "parts": prompt.in_use(saved),
        "own": [part for part in prompt.PARTS if saved.get(part)],  # the others are the defaults
        "version": saved["version"], "saved_at": saved["saved_at"],
    }  # fmt: skip


def _whole_prompt(saved):
    return {
        **_show_prompt(saved), "versions": saved["versions"], "defaults": prompt.defaults(),
        "locked": prompt.locked(), "try_it": prompt.TRY_IT, "most": prompt.MAX_PART,
    }  # fmt: skip


def get_prompt(_id, _body):
    return 200, _whole_prompt(store.get_prompt())


def get_prompt_version(version, _body):
    return 200, _show_prompt(_found(store.get_prompt(int(version)), "version of the prompt"))


def put_prompt(_id, body):
    """Saves the parts that are sent as a new version; the others stay."""
    version, saved = _version(body), store.get_prompt()
    try:
        kept = prompt.to_save({**prompt.in_use(saved), **{part: body[part] for part in prompt.PARTS if part in body}})
    except ValueError as error:
        raise ApiError(400, str(error))
    # A part that is not sent stays word for word as it is stored.
    parts = {part: kept[part] if part in body else saved[part] for part in prompt.PARTS}
    if saved["version"] == version and all(parts[part] == saved[part] for part in parts):
        return 200, _whole_prompt(saved)  # nothing new
    new = store.put_prompt(parts, version)
    if not new:
        raise ApiError(409, "The writing prompt was changed somewhere else in the meantime.")
    return 200, _whole_prompt(new)


# --- skills ---


def _show_entry(entry):
    return {name: value for name, value in entry.items() if name != "versions"}


def _show_skill(skill):
    """One skill with everything the owner has to see before switching it on."""
    if not skill:
        raise ApiError(404, "This skill no longer exists.")
    pinned = ""
    if skill.get("source_commit"):
        owner, repository, _, folder = skill_import.where(skill["source_url"])
        pinned = skill_import.address(owner, repository, skill["source_commit"], folder)
    return {"skipped": [], "hidden": 0, "edited": False, "source_url": "", "source_commit": "", "imported_at": "", **skill, "pinned_url": pinned}


def _checked(skill):
    try:
        return skills.to_save(skill)
    except ValueError as error:
        raise ApiError(400, str(error))


def _hidden(before, after):
    """How many characters that no reader would see were taken out."""
    gone = Counter("".join(text for text in before.values())) - Counter("".join(after.values()))
    return sum(count for char, count in gone.items() if not char.isspace() and char != "\ufeff")


def _save_skill(skill, version):
    try:
        saved = store.put_skill(skill, version)
    except store.SkillLimit as error:
        raise ApiError(400, str(error))
    if not saved:
        raise ApiError(409, "This skill was changed somewhere else in the meantime." if version else "There is already a skill with this name.")
    return _show_skill(saved)


def _imported(url, commit=""):
    try:
        found = skill_import.fetch(url, commit)
    except skill_import.ImportFailed as error:
        raise ApiError(400, str(error))
    clean = _checked({**found, "for": "both"})
    extra = {name: found[name] for name in ("skipped", "source_url", "source_commit")}
    return {**clean, **extra, "hidden": _hidden(found["files"], clean["files"])}


def get_skills(_id, _body):
    """`left_out` says which files are too much for the free models, for each job."""
    left_out = {job: skills.for_free(store.skills_for(job))[1] for job in ("draft", "topics")}
    limits = {"skills": skills.MAX_SKILLS, "on": skills.MAX_ON, "on_bytes": skills.MAX_ON_BYTES, "files": skills.MAX_FILES,
              "bytes": skills.MAX_BYTES, "free_bytes": skills.FREE_BYTES}  # fmt: skip
    return 200, {"skills": [_show_entry(entry) for entry in store.list_skills()], "limits": limits, "left_out": left_out, "try_it": prompt.TRY_IT}


def get_skill(name, _body):
    return 200, {"skill": _show_skill(store.get_skill(name))}


def get_skill_version(name, _body, version):
    return 200, {"skill": _show_skill(store.get_skill(name, int(version)))}


def put_skill(name, body):
    """Save the owner's text, as a new skill (version 0, switched off) or as the next version."""
    version = _version(body)
    clean = _checked({**{field: body.get(field) for field in ("title", "description", "when", "for", "files")}, "name": name})
    old = store.get_skill(name) if version else None
    if version and not old:
        raise ApiError(404, "This skill no longer exists.")
    if old and old["version"] == version and all(old.get(field) == clean[field] for field in clean):
        return 200, {"skill": _show_skill(old)}  # nothing new
    kept = {field: old[field] for field in ("source_url", "source_commit", "imported_at", "skipped") if old and old.get(field)}
    if kept:  # it is no longer what is on GitHub
        kept["edited"] = old.get("edited", False) or old["files"] != clean["files"]
    return 200, {"skill": _save_skill({**clean, **kept, "hidden": _hidden(body["files"], clean["files"])}, version)}


def import_skill(_id, body):
    """Fetch a skill from GitHub. It is always off until the owner has read it."""
    found = _imported(_text(body, "url", "The address", 500, required=True))
    there = store.list_skills()
    same = next((entry for entry in there if entry["source_url"] == found["source_url"]), None)
    if same:
        raise ApiError(400, f"This skill is already here as “{same['title']}”. Open it and check for a new version.")
    names, base, number = {entry["name"] for entry in there}, found["name"], 2
    while found["name"] in names:
        found["name"], number = f"{base[:36].rstrip('-')}-{number}", number + 1
    return 201, {"skill": _save_skill({**found, "imported_at": store.now_iso()}, 0)}


def _source(name):
    skill = store.get_skill(name)
    if not skill:
        raise ApiError(404, "This skill no longer exists.")
    if not skill.get("source_url"):
        raise ApiError(400, "This skill does not come from GitHub.")
    return skill


def check_skill(name, _body):
    """What GitHub has now, so that the page can show the difference. Nothing is saved."""
    skill = _source(name)
    found = _imported(skill["source_url"])
    newer = found["source_commit"] != skill["source_commit"] and (
        found["files"] != skill["files"] or found["skipped"] != skill.get("skipped", [])
    )
    return 200, {"newer": newer, "commit": found["source_commit"], "files": found["files"], "skipped": found["skipped"], "hidden": found["hidden"]}


def update_skill(name, body):
    """Take exactly the commit whose texts the owner has just seen. Own words about the skill stay."""
    version, commit, skill = _version(body), body.get("commit"), _source(name)
    if not isinstance(commit, str) or not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ApiError(400, "The commit is missing.")
    if skill["version"] != version:
        raise ApiError(409, "This skill was changed somewhere else in the meantime.")
    found = _imported(skill["source_url"], commit)
    said = skill_import.about(skill["files"]["SKILL.md"], name)
    words = {field: found[field] if skill[field] == said[field] else skill[field] for field in ("title", "description", "when")}
    return 200, {"skill": _save_skill({**found, **words, "name": name, "for": skill["for"], "imported_at": store.now_iso()}, version)}


def switch_skill(name, body):
    """`version` pins the texts that the owner saw."""
    version, on = _version(body), body.get("on")
    if type(on) is not bool:
        raise ApiError(400, "Say whether it is switched on.")
    try:
        skill = store.switch_skill(name, on, version)
    except store.SkillLimit as error:
        raise ApiError(400, str(error))
    if not skill:
        raise ApiError(409, "This skill was changed somewhere else in the meantime. Look at it again.")
    return 200, {"skill": _show_skill(skill)}


def delete_skill(name, body):
    if not store.delete_skill(name, _version(body)):
        raise ApiError(409, "This skill was changed somewhere else in the meantime. Look at it again.")
    return 200, {"ok": True}


# --- results of agent runs ---


def _utc(value):
    """A time from the sandbox in our own format, or "" if it is not one."""
    try:
        moment = datetime.fromisoformat(value)
        return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ") if moment.tzinfo else ""
    except (TypeError, ValueError, OverflowError):
        return ""


def _json_text(value):
    """An object as JSON text, because the table takes neither fractions nor deep nesting; else ""."""
    text = json.dumps(value, ensure_ascii=False) if isinstance(value, dict) else ""
    text.encode()  # refuses broken characters
    return text


def _run_of(event, authorization, most):
    """(body, run) of a call from the sandbox, if its pass belongs to a run that is still going."""
    refused = ApiError(401, "This pass is not valid.")
    match = re.fullmatch(r"Bearer ([A-Za-z0-9_-]{32,128})", authorization)
    if not match:
        raise refused  # before reading the body or the table
    body = _body(event, most)
    run_id = body.get("run_id")
    if not isinstance(run_id, str) or not re.fullmatch(_ID, run_id):
        raise refused
    run = store.get_run(run_id) or {}
    given = hashlib.sha256(match.group(1).encode()).hexdigest()
    right = hmac.compare_digest(given, run.get("pass_hash") or "")
    if not right or run["status"] != "running" or run["expires_at"] <= store.now_iso():
        raise refused
    return body, run


def take_progress(run, body):
    """One line about what Claude does now: a code and two counts, nothing else. Also used by run_local.py."""
    counts = {name: body[name] for name in ("pages", "searches") if name in body}
    if set(body) - {"run_id", "code", "pages", "searches"} or body.get("code") not in store.RUNNER_CODES:
        raise ApiError(400, "This is no progress report.")
    if not all(type(count) is int and 0 <= count <= 1000 for count in counts.values()):
        raise ApiError(400, "The counts must be small whole numbers.")
    if not store.report_step(run.get("item_id") or run.get("search_id") or run["id"], body["code"], PROGRESS_SECONDS, **counts):
        raise ApiError(429, "Too soon.")


def _agent_progress(event, authorization):
    """The pass stays valid: only the result uses it up."""
    body, run = _run_of(event, authorization, 1024)
    take_progress(run, body)
    return _reply(200, {"ok": True})


def _agent_result(event, authorization):
    """Store what a run sent back. Its pass works once, for that run only, until the run expires.

    The content is untrusted: it is stored as it came, and the worker checks it.
    """
    body, run = _run_of(event, authorization, MAX_RESULT_BYTES)
    outcome, result, notes = body.get("outcome"), body.get("result"), body.get("notes")
    if outcome not in ("ok", "limit", "error"):
        raise ApiError(400, "The outcome must be ok, limit or error.")
    if outcome == "ok" and not isinstance(result, dict):
        raise ApiError(400, "The result is missing.")
    try:
        result = _json_text(result)
    except (ValueError, RecursionError):
        raise ApiError(400, "The result cannot be stored.")
    try:  # what was searched and read; nice to have, so it never costs the result
        research = _json_text(body.get("research"))
    except (ValueError, RecursionError):
        research = ""
    if len(research.encode()) > MAX_RESEARCH_BYTES:
        research = ""
    clean = {
        name: value.encode(errors="ignore")[:limit].decode(errors="ignore") if isinstance(value, str) else ""
        for name, value, limit in (("notes", notes, MAX_NOTES_BYTES), ("error", body.get("error"), 2000))
    }
    stored = store.transition(
        "run", run["id"], "running", "returned",
        outcome=outcome, result=result, research=research, resets_at=_utc(body.get("resets_at")), pass_hash="", **clean,
    )  # fmt: skip
    if not stored:  # used or closed a moment ago
        raise ApiError(401, "This pass is not valid.")
    try:
        _invoke_worker({"action": "finish", "run_id": run["id"]})
    except Exception:  # the result is safe, and the worker's half-hourly tick picks it up
        log.exception("could not start the worker")
    return _reply(202, {"ok": True})


# --- routing ---

_ID = r"(\d{14}-[0-9a-f]{6})"
_SKILL = r"([a-z0-9][a-z0-9-]{0,39})"
_ROUTES = [
    (method, re.compile(pattern), action)
    for method, pattern, action in [
        ("GET", r"/api/topics", get_topics),
        ("POST", r"/api/topics", add_topic),
        ("POST", rf"/api/topics/{_ID}/pick", pick_topic),
        ("POST", rf"/api/topics/{_ID}/skip", skip_topic),
        ("POST", rf"/api/topics/{_ID}/free", free_topic),
        ("POST", r"/api/discover", discover),
        ("GET", r"/api/searches/latest", latest_search),
        ("GET", r"/api/drafts", get_drafts),
        ("GET", rf"/api/drafts/{_ID}/files", get_files),
        ("PUT", rf"/api/drafts/{_ID}", save_draft),
        ("POST", rf"/api/drafts/{_ID}/approve", approve_draft),
        ("POST", rf"/api/drafts/{_ID}/reject", reject_draft),
        ("POST", rf"/api/drafts/{_ID}/redraft", redraft),
        ("POST", rf"/api/drafts/{_ID}/restore", restore_draft),
        ("POST", rf"/api/drafts/{_ID}/free", free_draft),
        ("POST", rf"/api/drafts/{_ID}/posted", posted_draft),
        ("GET", r"/api/linkedin", get_linkedin),
        ("POST", rf"/api/drafts/{_ID}/publish", publish_draft),
        ("POST", rf"/api/drafts/{_ID}/check", check_draft),
        ("POST", rf"/api/drafts/{_ID}/resolve", resolve_draft),
        ("POST", rf"/api/drafts/{_ID}/reopen", reopen_draft),
        ("GET", r"/api/settings", get_settings),
        ("PUT", r"/api/settings", put_settings),
        ("GET", rf"/api/progress/{_ID}", get_progress),
        ("GET", r"/api/prompt", get_prompt),
        ("PUT", r"/api/prompt", put_prompt),
        ("GET", r"/api/prompt/versions/([1-9]\d{0,8})", get_prompt_version),
        ("GET", r"/api/skills", get_skills),
        ("POST", r"/api/skills/import", import_skill),
        ("GET", rf"/api/skills/{_SKILL}", get_skill),
        ("PUT", rf"/api/skills/{_SKILL}", put_skill),
        ("GET", rf"/api/skills/{_SKILL}/versions/([1-9]\d{{0,8}})", get_skill_version),
        ("POST", rf"/api/skills/{_SKILL}/switch", switch_skill),
        ("POST", rf"/api/skills/{_SKILL}/check", check_skill),
        ("POST", rf"/api/skills/{_SKILL}/update", update_skill),
        ("POST", rf"/api/skills/{_SKILL}/delete", delete_skill),
    ]
]


def _cookies(event):
    header = next((v for k, v in (event.get("headers") or {}).items() if k.lower() == "cookie"), "")
    return event.get("cookies") or header.split(";")


def _login(event):
    passphrase = _body(event).get("passphrase")
    if not isinstance(passphrase, str) or not passphrase:
        raise ApiError(400, "Enter your passphrase.")
    ip = event["requestContext"]["http"].get("sourceIp") or "unknown"
    try:
        correct = auth.login(passphrase, ip, _cookies(event))
    except auth.TooManyAttempts:
        raise ApiError(429, "Too many attempts. Wait 15 minutes and try again.")
    if not correct:
        raise ApiError(401, "That passphrase is not right.")
    return _reply(200, {"ok": True}, [auth.session_cookie(), auth.known_cookie()])


def _route(event):
    method = event["requestContext"]["http"]["method"].upper()
    path = event.get("rawPath") or "/"
    headers = {k.lower(): v for k, v in (event.get("headers") or {}).items()}

    if path == "/":
        if method not in ("GET", "HEAD"):
            raise ApiError(405, "Not allowed.")
        page, csp = _page()
        # Always compressed, whatever the client asks for: every browser reads gzip, and a flood
        # of requests to this public address then costs a third of the traffic.
        return {
            "statusCode": 200,
            "headers": {
                "Content-Type": "text/html; charset=utf-8",
                "Content-Encoding": "gzip",
                **_security_headers(csp),
            },
            "body": page if method == "GET" else "",
            "isBase64Encoded": method == "GET",
        }
    if not path.startswith("/api/"):
        raise ApiError(404, "Not found.")

    if method == "POST" and path in ("/api/agent/result", "/api/agent/progress"):  # the only calls that are not from the page
        take = _agent_result if path.endswith("result") else _agent_progress
        return take(event, headers.get("authorization") or "")
    if method != "GET" and headers.get("x-requested-with") != "poster":
        raise ApiError(403, "This request did not come from the page.")
    if (method, path) == ("POST", "/api/login"):
        return _login(event)
    if (method, path) == ("POST", "/api/logout"):
        return _reply(200, {"ok": True}, [auth.clear_cookie()])
    if not auth.valid_session(_cookies(event)):
        raise ApiError(401, "Your session has ended. Sign in again.")

    known_path = False
    for route_method, pattern, action in _ROUTES:
        match = pattern.fullmatch(path)
        if not match:
            continue
        known_path = True
        if route_method == method:
            id, *more = match.groups() or (None,)
            long = path.startswith(("/api/prompt", "/api/skills/"))
            status, data = action(id, _body(event, MAX_PROMPT_BYTES if long else MAX_BODY_BYTES) if method != "GET" else {}, *more)
            return _reply(status, data)
    raise ApiError(405, "Not allowed.") if known_path else ApiError(404, "Not found.")


def handler(event, context):
    try:
        return _route(event)
    except ApiError as error:
        return _reply(error.status, {"error": str(error)})
    except Exception:
        log.exception("request failed")
        return _reply(500, {"error": "Something went wrong on the server. Try again."})
