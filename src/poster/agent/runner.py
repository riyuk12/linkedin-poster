"""Runs Claude Code once inside the sandbox and sends its answer to our API. Standard library only.

It runs as root and gets the one-time pass in its own environment. Claude runs as an ordinary user that can
never become root, so the kernel keeps the pass away from it, whatever a web page talks it into.
Usage: POSTER_PASS=... python3 runner.py job.json (poster/sandbox.py writes the job).
The real Claude token is not in the sandbox at all: E2B adds it to requests on their way out.
"""

import ctypes
import http.client
import json
import os
import pwd
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

TOOLS = "WebSearch,WebFetch,Read,Write,Edit"
MAX_BODY = 290_000  # the API takes 300 KB
MAX_NOTES = 100_000
MAX_QUERIES = 30
MAX_PAGES = 60
MAX_RESEARCH = 38_000  # bytes of the searches and pages together
MAX_LINE = 20_000_000
RETRY_PAUSES = (0, 2, 5, 15, 30, 60)
PROGRESS_SECONDS = 20  # the API takes one every 15
WRITING_AFTER = 45  # seconds without a search or a page
_LIMIT = re.compile(r"hit your .{0,40}limit|usage limit|out of .{0,20}usage|usage credits", re.I)
_SIGN_IN = ("authentication_failed", "oauth_org_not_allowed", "account_on_hold", "billing_error")


# --- running Claude --------------------------------------------------------------------------


def command(job):
    return [
        job["claude"], "-p", "/" + job["skill"], "--model", job["model"], "--max-turns", str(job["max_turns"]),
        "--tools", TOOLS, "--permission-mode", "dontAsk", "--settings", json.dumps(job["settings"]),
        "--setting-sources", "project", "--strict-mcp-config", "--no-session-persistence",
        "--output-format", "stream-json", "--verbose", "--json-schema", json.dumps(job["schema"]),
    ]


def environment(job):
    """Built from nothing, so nothing of ours can leak in. ANTHROPIC_API_KEY must never be here: Claude Code
    would prefer it to the subscription, and every run would be billed."""
    return {
        "PATH": job["path"],
        "HOME": job["home"],
        "LANG": "C.UTF-8",
        "CLAUDE_CONFIG_DIR": job["home"] + "/.claude",
        "CLAUDE_CODE_OAUTH_TOKEN": job["token_placeholder"],
        "NODE_EXTRA_CA_CERTS": "/etc/ssl/certs/ca-certificates.crt",  # has the CA of E2B's proxy
        "CLAUDE_CODE_MAX_WEB_SEARCHES_PER_SESSION": str(job["max_searches"]),
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        "CLAUDE_CODE_DISABLE_1M_CONTEXT": "1",  # on some plans the long context costs extra
        "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1",
        "CLAUDE_CODE_DISABLE_BACKGROUND_TASKS": "1",
        "CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1",
        "DISABLE_AUTOUPDATER": "1",
        "ENABLE_CLAUDEAI_MCP_SERVERS": "false",
    }


def _no_new_privileges():
    if ctypes.CDLL(None).prctl(38, 1, 0, 0, 0):  # PR_SET_NO_NEW_PRIVS: sudo and setuid files stop working
        raise OSError("could not drop privileges")


def as_agent(job):
    """How to start Claude: as the ordinary user job["user"], in no other group, with no way to gain rights."""
    account = pwd.getpwnam(job["user"])
    return {"user": account.pw_uid, "group": account.pw_gid, "extra_groups": [], "preexec_fn": _no_new_privileges}


def prepare(job, own_folder):
    """Close our own folder. Claude may write in its job folder and its empty home; the skill in it stays ours."""
    os.chmod(own_folder, 0o700)
    os.makedirs(job["home"], exist_ok=True)
    account, notes = pwd.getpwnam(job["user"]), os.path.join(job["folder"], "notes.md")
    for path in (job["folder"], job["home"], *([notes] if os.path.exists(notes) else [])):
        os.chown(path, account.pw_uid, account.pw_gid)


def read_events(stream, seen):
    """Keep the few events that matter from Claude Code's stream of JSON lines."""
    for raw in iter(lambda: stream.readline(MAX_LINE), b""):
        try:
            event = json.loads(raw)
        except (ValueError, RecursionError):
            continue
        if not isinstance(event, dict):
            continue
        kind = event.get("type")
        if kind == "result":
            seen["result"] = event
        elif kind in ("assistant", "user"):
            if kind == "assistant" and event.get("error"):
                seen["error"] = event["error"]
            if _follow(event, seen.setdefault("calls", {})):
                seen["web_at"] = time.monotonic()
        elif kind == "system" and event.get("subtype") == "init":
            seen["init"] = event
        elif kind == "rate_limit_event":
            info = event.get("rate_limit_info")
            if isinstance(info, dict) and info.get("status") == "rejected":
                seen["limited"], seen["resets_at"] = True, info.get("resetsAt")


def _part(value, *names):
    return {name: value[name] for name in names if name in value} if isinstance(value, dict) else {}


def _follow(event, calls):
    """Note each web search and opened page, and what came back. This is what Claude did, not what it says it did.
    Returns whether there was any."""
    message, known = event.get("message"), len(calls)
    blocks = message.get("content") if isinstance(message, dict) else None
    for block in blocks if isinstance(blocks, list) else ():
        if not isinstance(block, dict):
            continue
        if block.get("type") == "tool_use" and block.get("name") in ("WebSearch", "WebFetch"):
            if len(calls) < 500 and isinstance(block.get("input"), dict):
                calls[str(block.get("id"))] = {
                    **_part(block["input"], "query", "url"), "tool": block["name"], "failed": False}
        elif block.get("type") == "tool_result" and str(block.get("tool_use_id")) in calls:
            result = event.get("tool_use_result")
            calls[str(block["tool_use_id"])] |= {"failed": bool(block.get("is_error")), "done": True,
                                                 "result": _part(result, "code", "results")}
            known = -1
    return len(calls) != known


def research(seen):
    """{queries, pages} for the owner: the searches that were made, and the pages that Claude tried to open."""
    queries, pages, titles = [], {}, {}
    for call in (seen.get("calls") or {}).values():
        result = call.get("result") or {}
        if call["tool"] == "WebSearch":
            if isinstance(call.get("query"), str) and not call["failed"] and call["query"] not in queries:
                queries.append(call["query"][:300])
            for found in result.get("results") or [] if isinstance(result.get("results"), list) else ():
                links = found.get("content") if isinstance(found, dict) else None
                for link in links if isinstance(links, list) else ():
                    if isinstance(link, dict):
                        titles[str(link.get("url"))] = str(link.get("title") or "")[:150]
        elif isinstance(call.get("url"), str) and len(call["url"]) <= 500:
            # A redirect to another site, or an error page, is an answer without the page.
            read = bool(call.get("done")) and not call["failed"] and result.get("code", 200) == 200
            pages[call["url"]] = pages.get(call["url"], False) or read
    found = {"queries": queries[:MAX_QUERIES],
             "pages": [{"url": url, "title": titles.get(url, ""), "read": read}
                       for url, read in list(pages.items())[:MAX_PAGES]]}
    while len(json.dumps(found, ensure_ascii=False).encode("utf-8", "replace")) > MAX_RESEARCH:
        found["pages"] = found["pages"][:len(found["pages"]) // 2]
        found["queries"] = found["queries"][:max(5, len(found["queries"]) // 2)]
    return found


def progress(job, seen, started):
    """What Claude does now, in a code and two counts. No words: they would be Claude's, or from a web page."""
    found = research(seen)
    waiting = any(not call.get("done") for call in list((seen.get("calls") or {}).values()))
    quiet = time.monotonic() - seen.get("web_at", started)
    code = "claude_writing" if quiet > WRITING_AFTER and not waiting else "claude_reading"
    return {"run_id": job["run_id"], "code": code,
            "pages": sum(page["read"] for page in found["pages"]), "searches": len(found["queries"])}


def _tell(job, password, report):
    """Pass one report on: "told", "later" if it has to be tried again, or "never" if there is no point in it."""
    if job.get("progress_file"):
        new = job["progress_file"] + ".new"
        with open(new, "w", encoding="utf-8") as file:
            json.dump(report, file)
        os.replace(new, job["progress_file"])
        return "told"
    request = urllib.request.Request(job["progress_url"], data=json.dumps(report).encode(), method="POST", headers={
        "Authorization": "Bearer " + password, "Content-Type": "application/json"})
    try:
        with urllib.request.build_opener(_NoRedirects).open(request, timeout=10):
            return "told"
    except urllib.error.HTTPError as error:
        error.close()
        return "later" if error.code == 429 or error.code >= 500 else "never"


def keep_telling(job, password, seen, stop):
    """Report now and then what Claude does, until `stop`. It is only a line on the page: nothing may depend on it."""
    started, last = time.monotonic(), None
    while not stop.wait(PROGRESS_SECONDS):
        try:
            report = progress(job, seen, started)
            if report != last:
                answer = _tell(job, password, report)
                if answer == "never":
                    return
                last = report if answer == "told" else last
        except Exception:
            pass


def _signal_all(process, number):
    try:
        os.killpg(process.pid, number)
    except (ProcessLookupError, PermissionError):
        pass


def run_claude(job, seen):
    """Run Claude to its end or its time limit, and fill `seen` on the way. Returns (exit code or None, last error
    line)."""
    with tempfile.TemporaryFile() as errors:
        process = subprocess.Popen(
            command(job), cwd=job["folder"], env=environment(job), stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=errors, start_new_session=True, **as_agent(job),
        )
        reader = threading.Thread(target=read_events, args=(process.stdout, seen), daemon=True)
        reader.start()
        try:
            code = process.wait(job["minutes"] * 60)
        except subprocess.TimeoutExpired:
            code = None
            _signal_all(process, signal.SIGTERM)
            try:
                process.wait(10)
            except subprocess.TimeoutExpired:
                pass
        _signal_all(process, signal.SIGKILL)  # also anything Claude left behind
        process.wait()
        reader.join(10)
        errors.seek(0, os.SEEK_END)
        errors.seek(max(0, errors.tell() - 2000))
        lines = errors.read().decode("utf-8", "replace").strip().splitlines()
    return code, lines[-1][:200] if lines else ""


# --- what to report --------------------------------------------------------------------------


def _utc(seconds):
    try:
        return datetime.fromtimestamp(int(seconds), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    except (TypeError, ValueError, OverflowError, OSError):
        return ""


def judge(job, seen, code, detail):
    """What happened, as {outcome, result | resets_at | error}. Text from Claude is never used as an error."""
    result = seen.get("result") or {}
    subtype, status, answer = result.get("subtype"), result.get("api_error_status"), result.get("structured_output")
    failed = bool(result.get("is_error"))
    if subtype == "success" and not failed and isinstance(answer, dict):
        return {"outcome": "ok", "result": answer}

    def error(message):
        return {"outcome": "error", "error": message}

    if subtype == "error_max_turns":
        return error("Claude used all its steps without finishing.")
    if subtype == "error_max_structured_output_retries" or (subtype == "success" and not failed):
        return error("Claude's answer did not have the expected form.")
    # With is_error the text comes from Claude Code itself, not from the model.
    said = str(result.get("result") or "") if failed else ""
    if seen.get("limited") or seen.get("error") == "rate_limit" or status == 429 or _LIMIT.search(said):
        return {"outcome": "limit", "resets_at": _utc(seen.get("resets_at"))}
    if status in (401, 403) or seen.get("error") in _SIGN_IN:
        return error("Claude did not accept the sign-in token. Make a new one with: claude setup-token")
    if code is None:
        return error(f"Claude did not finish within {job['minutes']} minutes.")
    if isinstance(status, int) and status >= 500:
        return error(f"Claude's servers had a problem (HTTP {status}). Try again.")
    return error(f"Claude Code stopped without an answer (exit code {code}). {detail}".strip())


def read_notes(job):
    """Claude's notes so far. The folder is Claude's, so a link to one of our files must not be followed."""
    try:
        path = os.path.join(job["folder"], "notes.md")
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as file:
            return file.read(MAX_NOTES).decode("utf-8", "ignore")
    except OSError:
        return ""


def pack(run_id, report):
    """The request body, small enough for the API. Notes are cut first."""
    data = {"run_id": run_id, **report}
    while True:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8", "replace")
        if len(body) <= MAX_BODY:
            return body
        if data.get("notes"):
            data["notes"] = data["notes"][:len(data["notes"]) // 2]
        elif data.pop("research", None):
            continue
        else:
            data = {"run_id": run_id, "outcome": "error", "error": "Claude's answer was too long."}


class _NoRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):  # the pass must not follow a redirect to another host
        return None


def deliver(url, password, body):
    """POST the body. A refusal is final; a dropped connection or a server error is tried again."""
    opener = urllib.request.build_opener(_NoRedirects)
    for pause in RETRY_PAUSES:
        time.sleep(pause)
        request = urllib.request.Request(url, data=body, method="POST", headers={
            "Authorization": "Bearer " + password, "Content-Type": "application/json",
        })
        try:
            with opener.open(request, timeout=30):
                return "delivered"
        except urllib.error.HTTPError as error:
            error.close()
            if error.code < 500 and error.code != 429:
                return f"refused (HTTP {error.code})"
        except (OSError, http.client.HTTPException):
            pass
    return "not delivered"


def main(path):
    password = os.environ.pop("POSTER_PASS", "")
    with open(path, encoding="utf-8") as file:
        job = json.load(file)
    seen, stop = {}, threading.Event()
    if job.get("progress_file") or job.get("progress_url"):
        threading.Thread(target=keep_telling, args=(job, password, seen, stop), daemon=True).start()
    try:
        prepare(job, os.path.dirname(os.path.abspath(path)))
        code, detail = run_claude(job, seen)
        report = judge(job, seen, code, detail)
    except Exception as error:
        report = {"outcome": "error", "error": f"The sandbox runner failed ({type(error).__name__})."}
    stop.set()
    report["notes"] = read_notes(job)  # a later run continues from these, if this one was not enough
    try:
        report["research"] = research(seen)
    except Exception:  # it only informs the owner, so it must never cost an answer
        report["research"] = {"queries": [], "pages": []}
    if job.get("result_file"):  # scripts/check_agent.py has no API to answer to
        result, init = seen.get("result") or {}, seen.get("init") or {}
        report["seen"] = {"tools": init.get("tools"), "skills": init.get("skills"),
                          "commands": init.get("slash_commands"), "denied": result.get("permission_denials"),
                          "turns": result.get("num_turns")}
        with open(job["result_file"], "w", encoding="utf-8") as file:
            json.dump(report, file)
        return
    print(report["outcome"], deliver(job["result_url"], password, pack(job["run_id"], report)))


if __name__ == "__main__":
    main(sys.argv[1])
