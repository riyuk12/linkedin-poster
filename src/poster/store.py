"""Topics, drafts, agent runs, settings and files. The only module that talks to DynamoDB and S3.

Items are plain dicts without floats. Every item has `version` (int, +1 on each change),
`created_at` and `updated_at`. All times are UTC text like "2026-12-24T09:30:00Z", so they can be
compared as text; "" means none.
"""

import logging
import re
import secrets
import time
from datetime import datetime, timezone
from decimal import Decimal
from functools import lru_cache
from itertools import islice

from . import config

log = logging.getLogger(__name__)

TTL_DAYS = {"topic": 60, "run": 14, "search": 14}  # drafts are kept
FILE_URL_SECONDS = 3600
MAX_CANDIDATES = 60
PROMPT_VERSIONS = 20  # saved versions of the writing prompt that are kept
MAX_ALWAYS = 8
DEFAULT_ALWAYS = ["new claude model", "chatgpt update", "gemini update", "new ai tools"]
OLD_DEFAULT_MORE = ("AI agents", "New models", "Developer tools", "Practical business uses")
DEFAULT_SKIP = ["Papers and research that need a technical background", "Funding news", "Hype"]

_PK = {"topic": "TOPIC", "draft": "DRAFT", "run": "RUN", "search": "SEARCH"}
# Open items need attention or work, so they must be found however old they are, without reading
# every row. Each has a tiny marker row (pk OPEN_..., sk = item id). The marker is written before
# the item and closed after it, so a crash in between can leave a spare marker but never hide an item.
_OPEN_PK = {"topic": "OPEN_TOPIC", "draft": "OPEN_DRAFT", "run": "OPEN_RUN"}
_OPEN = {
    "topic": ("picked", "drafting", "failed"),
    "draft": ("drafting", "ready", "waiting", "approved", "publishing", "unknown", "failed"),
    "run": ("running", "returned"),
    "search": (),  # has no status
}
_CLOSED = {
    "topic": ("drafted", "skipped"),
    "draft": ("posted", "rejected"),
    "run": ("done", "limit", "failed"),
}


@lru_cache(maxsize=1)
def _table():
    import boto3

    return boto3.resource("dynamodb").Table(config.env("TABLE_NAME"))


@lru_cache(maxsize=1)
def _s3():
    import boto3
    from botocore.config import Config

    region = config.env("AWS_REGION") or config.env("AWS_DEFAULT_REGION")
    # The regional endpoint matters: presigned URLs for a new bucket on the global one redirect.
    return boto3.client(
        "s3",
        region_name=region,
        endpoint_url=f"https://s3.{region}.amazonaws.com" if region else None,
        config=Config(
            signature_version="s3v4", s3={"addressing_style": "virtual"},
            connect_timeout=5, read_timeout=10, retries={"total_max_attempts": 2},  # posting has under 60 s
        ),  # fmt: skip
    )


def now_iso():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def new_id():
    """Sorts by time: YYYYMMDDHHMMSS-<6 hex>."""
    return datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S") + "-" + secrets.token_hex(3)


def _plain(value):
    if isinstance(value, Decimal):
        return int(value)
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items() if k not in ("pk", "sk")}
    if isinstance(value, list):
        return [_plain(v) for v in value]
    return value


def _put(kind, item):
    item = dict(item)
    item.setdefault("id", new_id())
    item.setdefault("version", 1)
    item.setdefault("created_at", now_iso())
    item["updated_at"] = now_iso()
    if kind in TTL_DAYS:
        item.setdefault("ttl", int(time.time()) + TTL_DAYS[kind] * 86400)
    if item.get("status") in _OPEN[kind]:
        _open_marker(kind, item["id"])
    _table().put_item(Item={**item, "pk": _PK[kind], "sk": item["id"]})
    return item


def _get(kind, id):
    found = _table().get_item(Key={"pk": _PK[kind], "sk": id}, ConsistentRead=True).get("Item")
    return _plain(found) if found else None


def _newest(pk, page_size, consistent=False):
    """Yield raw items, newest first, reading a page at a time."""
    start = {}
    while True:
        page = _table().query(
            KeyConditionExpression="pk = :pk",
            ExpressionAttributeValues={":pk": pk},
            ScanIndexForward=False,
            Limit=page_size,
            ConsistentRead=consistent,
            **start,
        )
        yield from page["Items"]
        if "LastEvaluatedKey" not in page:
            return
        start = {"ExclusiveStartKey": page["LastEvaluatedKey"]}


def _open_marker(kind, id):
    _table().put_item(Item={"pk": _OPEN_PK[kind], "sk": id})


def _close_marker(kind, id):
    try:
        _table().update_item(
            Key={"pk": _OPEN_PK[kind], "sk": id},
            UpdateExpression="SET closed = :yes, #t = :now",
            ExpressionAttributeNames={"#t": "ttl"},
            ExpressionAttributeValues={":yes": True, ":now": int(time.time())},
        )
    except Exception:  # the change itself is saved; a spare marker costs one small read
        log.exception("could not close the marker of %s %s", kind, id)


def _open_items(kind, skip=()):
    """Every open item of a kind, except the ids in `skip`. Sees changes made a moment ago."""
    for marker in _newest(_OPEN_PK[kind], 1000, consistent=True):
        if marker["sk"] in skip or marker.get("closed"):
            continue
        item = _get(kind, marker["sk"])
        if item and item["status"] in _OPEN[kind]:
            yield item


def put_topic(t):
    """Save a new topic. Fills id, version, created_at and ttl if missing; returns what was saved."""
    return _put("topic", t)


def get_topic(id):
    return _get("topic", id)


def list_topics(limit=60):
    """The newest `limit` topics, plus older ones that are waiting, being written or failed."""
    found = {t["sk"]: _plain(t) for t in islice(_newest(_PK["topic"], limit), limit)}
    found.update((t["id"], t) for t in _open_items("topic", skip=found))
    return [found[id] for id in sorted(found, reverse=True)]


def put_draft(d):
    """Save a new draft. Fills id, version and created_at if missing; returns what was saved."""
    return _put("draft", d)


def get_draft(id):
    return _get("draft", id)


def list_drafts(limit=40):
    """Every undecided draft, however old, plus the newest `limit` decided ones; newest first.

    One call reads roughly 1 read unit per 8 KB, and a draft with its facts and slides has about 16.
    """
    found, decided = {}, 0
    for item in _newest(_PK["draft"], limit + 5):  # room for undecided ones in the first page
        decided += item["status"] in _CLOSED["draft"]
        found[item["sk"]] = _plain(item)
        if decided >= limit:
            break
    found.update((d["id"], d) for d in _open_items("draft", skip=found))
    return [found[id] for id in sorted(found, reverse=True)]


def transition(kind, id, from_statuses, to_status, expect_version=None, **fields):
    """Atomically move an item to `to_status` and set `fields`.

    Returns the new item, or None if the item is missing, is not in one of `from_statuses`,
    or is not at `expect_version`. `from_statuses` is a string or a list of strings.
    `kind` is "topic", "draft" or "run".
    """
    if isinstance(from_statuses, str):
        from_statuses = [from_statuses]
    updates = {**fields, "status": to_status, "updated_at": now_iso()}
    names = {"#v": "version", "#st": "status"}
    values = {":one": 1}
    sets = ["#v = #v + :one"]
    for i, (key, value) in enumerate(updates.items()):
        names[f"#f{i}"] = key
        values[f":f{i}"] = value
        sets.append(f"#f{i} = :f{i}")
    for i, status in enumerate(from_statuses):
        values[f":s{i}"] = status
    condition = "#st IN (" + ", ".join(f":s{i}" for i in range(len(from_statuses))) + ")"
    if expect_version is not None:
        values[":ev"] = expect_version
        condition += " AND #v = :ev"
    if (kind, to_status) == ("topic", "picked"):  # suggested topics have no marker yet
        _open_marker(kind, id)
    table = _table()
    try:
        result = table.update_item(
            Key={"pk": _PK[kind], "sk": id},
            UpdateExpression="SET " + ", ".join(sets),
            ConditionExpression=condition,
            ExpressionAttributeNames=names,
            ExpressionAttributeValues=values,
            ReturnValues="ALL_NEW",
        )
    except table.meta.client.exceptions.ConditionalCheckFailedException:
        return None
    if to_status in _CLOSED[kind]:
        _close_marker(kind, id)
    return _plain(result["Attributes"])


# --- the line: picked topics and waiting redrafts, oldest approval first ---


def waiting(drafts=None):
    """Everything in line, first in line first. Each item also has `kind` ("topic" or "draft").

    `drafts` saves reading them again; it must hold every open draft, as list_drafts() does.
    """
    drafts = _open_items("draft") if drafts is None else drafts
    line = [(t.get("approved_at", ""), t["id"], "topic", t) for t in _open_items("topic") if t["status"] == "picked"]
    line += [(d.get("requested_at", ""), d["id"], "draft", d) for d in drafts if d["status"] == "waiting"]
    return [{**item, "kind": kind} for _, _, kind, item in sorted(line, key=lambda entry: entry[:2])]


def next_waiting(now=None, writer=None):
    """The item to start next, or None; with `writer` only among the items of "claude" or "free".

    Each item has `writer`, who will write it. A `retry_after` in the future on any item of Claude
    holds all items of Claude: its limit, E2B and the daily cap apply to all of them, but not to the
    free models.
    """
    now = now or now_iso()
    line = waiting()
    if not line:
        return None
    usual = get_settings()["writer"]
    line = [{**item, "writer": writer_of(item, usual)} for item in line]
    held = any(item["writer"] == "claude" and (item.get("retry_after") or "") > now for item in line)
    return next((item for item in line if writer in (None, item["writer"]) and not (held and item["writer"] == "claude")), None)


def expired(now=None):
    """Items still `drafting` after their `expires_at`. Each also has `kind`, as in waiting()."""
    now = now or now_iso()
    return [
        {**item, "kind": kind}
        for kind in ("topic", "draft")
        for item in _open_items(kind)
        if item["status"] == "drafting" and "" < (item.get("expires_at") or "") < now
    ]


# --- agent runs: one at a time, guarded by the lock ---


def put_run(r):
    """Save a new run. Fills id, version, created_at and ttl if missing; returns what was saved."""
    return _put("run", r)


def get_run(id):
    return _get("run", id)


def open_runs():
    """Runs that are `running` or `returned`, newest first. Reads almost nothing when idle."""
    return list(_open_items("run"))


def count_runs_today():
    """Runs created since midnight UTC, whatever became of them. Needs ids from new_id()."""
    count, start = 0, {}
    while True:
        page = _table().query(
            KeyConditionExpression="pk = :pk AND begins_with(sk, :day)",
            ExpressionAttributeValues={":pk": _PK["run"], ":day": now_iso()[:10].replace("-", "")},
            Select="COUNT",
            ConsistentRead=True,
            **start,
        )
        count += page["Count"]
        if "LastEvaluatedKey" not in page:
            return count
        start = {"ExclusiveStartKey": page["LastEvaluatedKey"]}


_LOCK = {"pk": "LOCK", "sk": "agent"}


def _conditional_update(**update):
    table = _table()
    try:
        return table.update_item(ReturnValues="ALL_NEW", **update)["Attributes"]
    except table.meta.client.exceptions.ConditionalCheckFailedException:
        return None


def take_lock(run_id, expires_at):
    """True if this run now holds the lock. A free or expired lock can be taken."""
    return None is not _conditional_update(
        Key=_LOCK,
        UpdateExpression="SET run_id = :run, expires_at = :until",
        ConditionExpression="attribute_not_exists(pk) OR expires_at < :now",  # "" when released
        ExpressionAttributeValues={":run": run_id, ":until": expires_at, ":now": now_iso()},
    )


def release_lock(run_id):
    """True if this run held the lock. Never releases the lock of another run."""
    return None is not _conditional_update(
        Key=_LOCK,
        UpdateExpression="SET run_id = :none, expires_at = :none",
        ConditionExpression="run_id = :run",
        ExpressionAttributeValues={":run": run_id, ":none": ""},
    )


def get_lock():
    """{"run_id", "expires_at"} of the current holder, or None if the lock is free or expired."""
    lock = _table().get_item(Key=_LOCK, ConsistentRead=True).get("Item")
    return _plain(lock) if lock and lock["expires_at"] >= now_iso() else None


# --- searches for topics: what was read, found and picked ---


def _fit(search):
    """At most MAX_CANDIDATES stories; the picked ones are kept."""
    found = search.get("candidates") or []
    if len(found) <= MAX_CANDIDATES:
        return search
    return {**search, "candidates": sorted(found, key=lambda story: not story.get("picked"))[:MAX_CANDIDATES]}


def put_search(s):
    """Save a new search. Fills id, started_at, finished_at ("" = still running) and ttl if missing;
    returns what was saved."""
    return _put("search", {"started_at": now_iso(), "finished_at": "", "error": "", **_fit(s)})


def update_search(id, **fields):
    """Set `fields` of a search, also when it failed. Returns the whole search, or None if it is gone."""
    updates = {**_fit(fields), "updated_at": now_iso()}
    changed = _conditional_update(
        Key={"pk": _PK["search"], "sk": id},
        UpdateExpression="SET " + ", ".join(f"#f{i} = :f{i}" for i in range(len(updates))),
        ConditionExpression="attribute_exists(pk)",
        ExpressionAttributeNames={f"#f{i}": name for i, name in enumerate(updates)},
        ExpressionAttributeValues={f":f{i}": value for i, value in enumerate(updates.values())},
    )
    return _plain(changed) if changed else None


def latest_search():
    """The newest search, running or finished, or None."""
    newest = next(_newest(_PK["search"], 1, consistent=True), None)
    return _plain(newest) if newest else None


# --- who writes ---


def claude_possible():
    """Whether Claude is set up at all. Who writes is the owner's choice on the page."""
    return config.env("AGENT_MODE", "claude") != "free"


def writer_of(item=None, usual=None):
    """"claude" or "free": the choice made for this one item, or else the owner's setting."""
    if not claude_possible():
        return "free"
    return (item or {}).get("writer") or usual or get_settings()["writer"]


# --- progress: what is happening to a topic, a draft or a search, in short codes ---

# code -> the details it can have. The page makes a sentence of each. Names come from our own code only.
CODES = {
    "queued": (),
    "skills": ("skills",),  # how many skills were given
    "claude_starting": ("model",),
    "claude_reading": ("pages", "searches"),  # reported by the runner
    "claude_writing": (),  # reported by the runner
    "claude_done": (),  # the answer is here
    "claude_limit": ("until",),
    "claude_unavailable": ("until",),  # E2B did not give a sandbox
    "claude_daily_cap": ("until",),
    "claude_failed": (),
    "free_instead": (),  # the free models take over from Claude
    "free_reading": ("pages", "searches"),
    "free_writing": ("model",),
    "free_improving": ("model",),
    "model_busy": ("model", "next"),  # `next` is "" when no other model is left
    "checking": ("facts", "model"),
    "check_failed": (),
    "drawing": ("slides", "world"),
    "sources_reading": ("sources",),
    "sources_ranking": ("stories", "model"),
    "search_done": ("topics",),
    "ready": (),
    "failed": (),
}
RUNNER_CODES = ("claude_reading", "claude_writing")
_COUNTING = ("claude_reading", "free_reading")  # repeated with new numbers, they stay one step
MAX_STEPS = 30
PROGRESS_DAYS = 14


def _progress(id):
    return _table().get_item(Key={"pk": "PROGRESS", "sk": id}, ConsistentRead=True).get("Item") or {}


def get_progress(id):
    """[{"at", "code", "detail"}], oldest first; [] if there is none."""
    return _plain(_progress(id).get("steps") or [])


def _clean_detail(code, detail):
    kept = {}
    for name in CODES[code]:
        value = (detail or {}).get(name)
        if type(value) is int and 0 <= value < 1_000_000:
            kept[name] = value
        elif isinstance(value, str) and re.fullmatch(r"[\w .:/()+-]{1,80}", value):
            kept[name] = value
    return kept


def _save_steps(id, change, **extra):
    """Read, change and write the steps, again if somebody else was faster. `change` may return None: leave it."""
    for _ in range(4):
        old = _progress(id)
        steps = change(old)
        if steps is None:
            return False
        saved = _conditional_update(
            Key={"pk": "PROGRESS", "sk": id},
            UpdateExpression="SET #s = :steps, #n = :new, #t = :ttl" + "".join(f", #{name} = :{name}" for name in extra),
            ConditionExpression="#n = :old" if old else "attribute_not_exists(pk)",
            ExpressionAttributeNames={"#s": "steps", "#n": "changes", "#t": "ttl", **{"#" + name: name for name in extra}},
            ExpressionAttributeValues={
                ":steps": steps[-MAX_STEPS:], ":new": old.get("changes", 0) + 1,
                ":ttl": int(time.time()) + PROGRESS_DAYS * 86400, **{f":{name}": value for name, value in extra.items()},
                **({":old": old["changes"]} if old else {}),
            },
        )  # fmt: skip
        if saved:
            return True
    return False


def add_step(id, code, **detail):
    """Note what happens now. Never raises: a missing line must not stop the work."""

    def change(old):
        steps = old.get("steps") or []
        step = {"at": now_iso(), "code": code, "detail": _clean_detail(code, detail)}
        if steps and steps[-1]["code"] == code and code in _COUNTING:
            return [*steps[:-1], {**step, "at": steps[-1]["at"]}]
        return [*steps, step]

    try:
        return _save_steps(id, change)
    except Exception:
        log.exception("could not note the progress of %s", id)
        return False


def new_progress(id, code="queued", **detail):
    """Forget the steps of an earlier version and start again."""
    try:
        return _save_steps(id, lambda old: [{"at": now_iso(), "code": code, "detail": _clean_detail(code, detail)}])
    except Exception:
        log.exception("could not note the progress of %s", id)
        return False


def copy_progress(from_id, to_id):
    """A topic became a draft: the draft keeps the steps."""
    try:
        steps = _progress(from_id).get("steps")
        return bool(steps) and _save_steps(to_id, lambda old: steps)
    except Exception:
        log.exception("could not copy the progress of %s", from_id)
        return False


def report_step(id, code, seconds, **detail):
    """A step from the sandbox, at most one every `seconds`. False if it came too soon."""
    now = int(time.time())

    def change(old):
        if now - int(old.get("reported", 0)) < seconds:
            return None
        steps = old.get("steps") or []
        step = {"at": now_iso(), "code": code, "detail": _clean_detail(code, detail)}
        same = steps and steps[-1]["code"] == code
        return [*steps[:-1], {**step, "at": steps[-1]["at"]}] if same else [*steps, step]

    return _save_steps(id, change, reported=now)


# --- the owner's topics ---

_SETTINGS = {"pk": "SETTINGS", "sk": "owner"}


def _my_topics(saved):
    """Settings from before "My topics" had a list `more` instead: its own entries follow the defaults."""
    if "always" in saved:
        return saved["always"]
    known = {entry.casefold() for entry in (*DEFAULT_ALWAYS, *OLD_DEFAULT_MORE)}
    return [*DEFAULT_ALWAYS, *(entry for entry in saved.get("more", []) if entry.casefold() not in known)][:MAX_ALWAYS]


def get_settings():
    """{"always": [...], "skip": [...], "writer": "claude" | "free", "version": n}. `always` is "My topics":
    every normal search looks for each of them, and ranking prefers them. `writer` is the owner's choice;
    writer_of() says who really writes. Version 0 means never saved: the defaults."""
    saved = _plain(_table().get_item(Key=_SETTINGS, ConsistentRead=True).get("Item") or {})
    return {
        "always": _my_topics(saved),
        "skip": saved.get("skip", list(DEFAULT_SKIP)),
        "writer": saved.get("writer") or "claude",
        "version": saved.get("version", 0),
    }


def put_settings(always, skip, version, writer="claude"):
    """Save everything. `version` is the one that was read; None if they changed since then."""
    saved = _conditional_update(
        Key=_SETTINGS,
        UpdateExpression="SET always = :always, #s = :skip, #w = :writer, #v = :new, updated_at = :now",
        ConditionExpression="#v = :old" if version else "attribute_not_exists(pk)",
        ExpressionAttributeNames={"#s": "skip", "#v": "version", "#w": "writer"},
        ExpressionAttributeValues={
            ":always": always, ":skip": skip, ":writer": writer, ":new": version + 1, ":now": now_iso(),
            **({":old": version} if version else {}),
        },
    )  # fmt: skip
    return {"always": always, "skip": skip, "writer": writer, "version": version + 1} if saved else None


# --- the writing prompt: see prompt.py ---


def _prompt_key(version=None):
    return {"pk": "SETTINGS", "sk": "prompt" if version is None else f"prompt#{version}"}


def get_prompt(version=None):
    """The saved writing prompt, "" for a part that is the default, with its `version` (0: never saved),
    `saved_at` and `versions`: [{version, saved_at, changed}] of the kept ones, newest first.

    With `version`: that older one, without `versions`; None if it is not kept any more.
    """
    newest = _table().get_item(Key=_prompt_key(), ConsistentRead=True).get("Item")
    newest = {**dict.fromkeys(("instructions", "patterns", "voice"), ""), "version": 0, "saved_at": "", "versions": [], **_plain(newest or {})}
    if version is None:
        return newest
    if version not in [kept["version"] for kept in newest["versions"]]:
        return None
    if version == newest["version"]:
        return {name: value for name, value in newest.items() if name != "versions"}
    saved = _table().get_item(Key=_prompt_key(version), ConsistentRead=True).get("Item")
    return _plain(saved) if saved else None


def put_prompt(parts, version):
    """Save all parts as a new version. `version` is the one that was read; None if it is no longer the newest."""
    old = get_prompt()
    if old["version"] != version:
        return None
    new = {**parts, "version": version + 1, "saved_at": now_iso()}
    changed = [name for name, text in parts.items() if text != old.get(name, "")]
    versions = [{"version": new["version"], "saved_at": new["saved_at"], "changed": changed}, *old["versions"]]
    if version:  # put the version that is replaced aside; two saves at once write the same copy
        _table().put_item(Item={**{k: v for k, v in old.items() if k != "versions"}, **_prompt_key(version)})
    names = [*new, "versions"]
    saved = _conditional_update(
        Key=_prompt_key(),
        UpdateExpression="SET " + ", ".join(f"#f{i} = :f{i}" for i in range(len(names))),
        ConditionExpression="#v = :old" if version else "attribute_not_exists(pk)",
        ExpressionAttributeNames={"#v": "version", **{f"#f{i}": name for i, name in enumerate(names)}}
        if version else {f"#f{i}": name for i, name in enumerate(names)},
        ExpressionAttributeValues={
            **{f":f{i}": value for i, value in enumerate([*new.values(), versions[:PROMPT_VERSIONS]])},
            **({":old": version} if version else {}),
        },
    )  # fmt: skip
    for gone in versions[PROMPT_VERSIONS:] if saved else []:
        _table().update_item(
            Key=_prompt_key(gone["version"]), UpdateExpression="SET #t = :now",
            ExpressionAttributeNames={"#t": "ttl"}, ExpressionAttributeValues={":now": int(time.time())},
        )  # fmt: skip
    return _plain(saved) if saved else None


# --- skills: see skills.py. One small row, the index, says what there is, so the limits hold in one write.
# The texts of every version have a row of their own, which is never overwritten. ---

_SKILLS = {"pk": "SKILL", "sk": "index"}
SKILL_VERSIONS = 10  # of each skill
_SMALL = ("title", "description", "when", "for", "source_url", "source_commit", "imported_at")


class SkillLimit(ValueError):
    """A limit on the number or size of skills; the text is for the page."""


def _change_skills(change):
    """Read the index, let `change(entries)` edit the list, and write it, again if somebody else was faster.
    `change` returns what to return, or None: somebody changed this skill, leave everything."""
    for _ in range(4):
        old = _plain(_table().get_item(Key=_SKILLS, ConsistentRead=True).get("Item") or {})
        entries = old.get("skills", [])
        answer = change(entries)
        if answer is None:
            return None
        _check_skills(entries)
        saved = _conditional_update(
            Key=_SKILLS,
            UpdateExpression="SET #s = :skills, #n = :new",
            ConditionExpression="#n = :old" if old else "attribute_not_exists(pk)",
            ExpressionAttributeNames={"#s": "skills", "#n": "changes"},
            ExpressionAttributeValues={
                ":skills": entries, ":new": old.get("changes", 0) + 1, **({":old": old["changes"]} if old else {}),
            },
        )  # fmt: skip
        if saved:
            return answer
    return None


def _check_skills(entries):
    from . import skills  # not at the top: skills imports research, which in the end imports this module

    there = [entry for entry in entries if not entry.get("gone")]
    on = [entry for entry in there if entry["on"]]
    if len(there) > skills.MAX_SKILLS:
        raise SkillLimit(f"There can be at most {skills.MAX_SKILLS} skills. Delete one first.")
    if len(on) > skills.MAX_ON:
        raise SkillLimit(f"At most {skills.MAX_ON} skills can be switched on. Switch one off first.")
    if sum(sum(entry["sizes"].values()) for entry in on) > skills.MAX_ON_BYTES:
        raise SkillLimit(f"All switched-on skills together can have at most {skills.MAX_ON_BYTES // 1000} KB. Switch one off first.")


def _entry(entries, name):
    return next((entry for entry in entries if entry["name"] == name), None)


def list_skills():
    """What there is, sorted by name, without the texts: `sizes` is {path: bytes}."""
    saved = _plain(_table().get_item(Key=_SKILLS, ConsistentRead=True).get("Item") or {})
    there = [entry for entry in saved.get("skills", []) if not entry.get("gone")]
    return sorted(there, key=lambda entry: entry["name"])


def _skill_text(key):
    return _plain(_table().get_item(Key={"pk": _SKILLS["pk"], "sk": key}, ConsistentRead=True).get("Item") or {})


def get_skill(name, version=None):
    """A skill with its `files`, `on` and `versions` [{version, saved_at}], newest first; None if there is none.
    With `version`: an older one."""
    entry = _entry(list_skills(), name)
    kept = entry and next((v for v in entry["versions"] if v["version"] == (version or entry["version"])), None)
    text = kept and _skill_text(kept["key"])
    if not text or text.get("deleted"):
        return None
    versions = [{"version": v["version"], "saved_at": v["saved_at"]} for v in entry["versions"]]
    return {**text, "on": entry["on"], "versions": versions}


def skills_for(job):
    """The switched-on skills for "draft" or "topics", sorted by name, each with its `files`.
    Call it once for a run, so that every step of it sees the same texts."""
    found = []
    for entry in list_skills():
        if entry["on"] and entry["for"] in (job, "both"):
            text = _skill_text(entry["versions"][0]["key"])
            if text.get("files"):  # else it was deleted a moment ago
                found.append({name: text[name] for name in ("name", "title", "description", "when", "for", "version", "files")})
    return found


def _forget(key, **fields):
    updates = {**fields, "ttl": int(time.time())}
    _table().update_item(
        Key={"pk": _SKILLS["pk"], "sk": key},
        UpdateExpression="SET " + ", ".join(f"#f{i} = :f{i}" for i in range(len(updates))),
        ExpressionAttributeNames={f"#f{i}": name for i, name in enumerate(updates)},
        ExpressionAttributeValues={f":f{i}": value for i, value in enumerate(updates.values())},
    )


def put_skill(skill, version):
    """Save a checked skill as a new version. `version` is the one that was read, 0 for a new skill, which is off.
    Returns it as get_skill does, or None if it was changed or made by somebody else. Raises SkillLimit."""
    name, now, written, gone = skill["name"], now_iso(), [], []

    def change(entries):
        old = _entry(entries, name)
        there = old if old and not old.get("gone") else None
        if (there["version"] if there else 0) != version:
            return None
        number = (old or {}).get("version", 0) + 1  # goes on after a deletion, so a number never means two texts
        key = f"text#{name}#{number}#{secrets.token_hex(4)}"
        new = {
            "name": name, "version": number, "on": bool(there and there["on"]), "saved_at": now,
            **{field: skill.get(field, "") for field in _SMALL},
            "sizes": {path: len(text.encode()) for path, text in skill["files"].items()},
            "versions": [{"version": number, "saved_at": now, "key": key}, *(there["versions"] if there else [])],
        }  # fmt: skip
        entries[:] = [entry for entry in entries if entry is not old] + [new]
        _check_skills(entries)  # before anything is written
        gone[:] = new["versions"][SKILL_VERSIONS:]
        del new["versions"][SKILL_VERSIONS:]
        written.append(key)
        _table().put_item(Item={**skill, "version": number, "saved_at": now, "pk": _SKILLS["pk"], "sk": key})
        return key

    saved = None
    try:
        saved = _change_skills(change)
    finally:
        for key in written if not saved else written[:-1]:
            _forget(key)
    for old in gone if saved else []:
        _forget(old["key"])
    return get_skill(name) if saved else None


def switch_skill(name, on, version):
    """Switch exactly the version that the owner saw. None if it is another one by now. Raises SkillLimit."""

    def change(entries):
        entry = _entry(entries, name)
        if not entry or entry.get("gone") or entry["version"] != version:
            return None
        entry["on"] = on
        return True

    return get_skill(name) if _change_skills(change) else None


def delete_skill(name, version):
    """True if it is gone. The table has no right to delete, so the texts are emptied and expire."""
    keys = []

    def change(entries):
        entry = _entry(entries, name)
        if not entry or entry.get("gone") or entry["version"] != version:
            return None
        keys[:] = [old["key"] for old in entry["versions"]]
        entries[:] = [e for e in entries if e is not entry] + [{"name": name, "gone": True, "version": version}]
        return True

    if not _change_skills(change):
        return False
    for key in keys:
        _forget(key, files={}, deleted=True)
    return True


# --- files: the slides of a post, as images and as one PDF ---


def save_file(draft_id, name, body, content_type):
    """Store a file under a new key, so an approved file can never be swapped by a later redraft."""
    key = f"images/{draft_id}/{secrets.token_hex(8)}/{name}"
    _s3().put_object(
        Bucket=config.env("BUCKET_NAME"), Key=key, Body=body, ContentType=content_type,
        CacheControl="private, max-age=86400, immutable",
    )  # fmt: skip
    return key


def read_file(key):
    return _s3().get_object(Bucket=config.env("BUCKET_NAME"), Key=key)["Body"].read()


def file_url(key, download_as=None):
    """A link to a file that works for one hour. With `download_as` (a plain ASCII file name)
    the browser saves the file instead of showing it."""
    params = {"Bucket": config.env("BUCKET_NAME"), "Key": key}
    if download_as:
        params["ResponseContentDisposition"] = f'attachment; filename="{download_as}"'
    return _s3().generate_presigned_url("get_object", Params=params, ExpiresIn=FILE_URL_SECONDS)


# Login throttling (used by auth.py). One counter per time window, removed by TTL.


def count_login_failure(window, ttl_seconds):
    """Add one failure to the window and return the new total."""
    result = _table().update_item(
        Key={"pk": "LOGIN", "sk": str(window)},
        UpdateExpression="ADD #n :one SET #t = :ttl",
        ExpressionAttributeNames={"#n": "failures", "#t": "ttl"},
        ExpressionAttributeValues={":one": 1, ":ttl": int(time.time()) + ttl_seconds},
        ReturnValues="ALL_NEW",
    )
    return int(result["Attributes"]["failures"])


def login_failures(window):
    item = _table().get_item(Key={"pk": "LOGIN", "sk": str(window)}, ConsistentRead=True).get("Item")
    return int(item["failures"]) if item else 0
