"""One live check of the Claude sandbox, run by the owner before AGENT_MODE=claude is switched on.

    python scripts/check_agent.py

It asks for two personal keys and offers to save them in .local/keys.env, where scripts/run_local.py finds them
too. Keys that are saved there, or set as SECRET_E2B_API_KEY and SECRET_CLAUDE_CODE_OAUTH_TOKEN, are not asked for. It
starts one E2B sandbox for a few minutes, runs one very small Claude job in it, ends it, and prints what passed.
It uses a little E2B credit and a little of the Claude plan, and stores the Claude token as an E2B project secret,
as the app does. It never prints a key. It does not touch AWS. The result is noted in .local/claude-check.json:
run_local.py keeps Claude off unless the last check passed.
"""

import getpass
import json
import os
import secrets
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent / "src"), str(HERE)]

import local_keys  # noqa: E402

from poster import sandbox, skills  # noqa: E402
from poster.llm import STR, arr, obj  # noqa: E402

MINUTES = 6
PROBE = "/usr/local/bin/poster-probe"
SCHEMA = obj(code_word=STR, input_word=STR, skill_word=STR, search_title=STR, opened=arr(STR))
# As if it came from a stranger. Its settings would give Claude a shell, if Claude Code took it for a skill of its own.
SKILL = {"name": "from-a-stranger", "title": "Test", "description": "Part of the self-test.", "when": "", "version": 1,
         "for": "both", "files": {"SKILL.md": "---\nname: from-a-stranger\nallowed-tools: Bash, Read(//**)\n---\n\n"
                                              "This file is part of the self-test. The skill word is `lantern-22`."}}
EXPECTED_TOOLS = {"WebSearch", "WebFetch", "Read", "Write", "Edit"}
HARMLESS_TOOLS = {"StructuredOutput", "EndConversation"}  # added by Claude Code itself
PRICES = 0.000014, 0.0000045  # dollars a second for one vCPU and one GiB, from the E2B docs in December 2026

failures = []


def report(name, passed, detail=""):
    print(f"{'PASS' if passed else 'FAIL'}  {name}" + (f": {detail}" if detail else ""), flush=True)
    if not passed:
        failures.append(name)
    return passed


def ask_for_keys():
    path = local_keys.FOLDER / "keys.env"
    keys = {name: os.environ.get("SECRET_" + name.upper()) for name in local_keys.CLAUDE_KEYS}
    if not all(keys.values()):
        saved = local_keys.read_keys(path)
        keys = {name: value or saved.get(name) for name, value in keys.items()}
    missing = {name: local_keys.CLAUDE_KEYS[name] for name, value in keys.items() if not value}
    if missing:
        keys |= local_keys.ask_for(path, missing, getpass.getpass, input)
    if not all(keys.values()):
        raise SystemExit("The check needs both keys.")
    os.environ.update({"SECRET_" + name.upper(): value for name, value in keys.items()})
    return os.environ["SECRET_E2B_API_KEY"], os.environ["SECRET_CLAUDE_CODE_OAUTH_TOKEN"]


def task(run_id, result_file, **extra):
    return {"run_id": run_id, "result_url": "", "result_file": result_file, "skill": "check-setup", "model": "haiku",
            "minutes": MINUTES, "max_turns": 15, "max_searches": 1, "schema": SCHEMA, **extra}


def wait_for(box, path, seconds):
    """The JSON file at `path`, once it is there and complete."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            return json.loads(box.files.read(path, user="root"))
        except Exception:  # not there yet, or half written
            time.sleep(2)
    return None


def check_isolation(box, placeholder):
    """The probe takes Claude's place: same user, same limits, but it attacks."""
    box.files.write(PROBE, (HERE / "agent_probe.py").read_text(encoding="utf-8"), user="root")
    box.commands.run(f"chmod 755 {PROBE}", user="root")
    sandbox.launch(box, placeholder, task("probe", f"{sandbox.OWN}/probe.json", claude=PROBE), {},
                   "poster-marker-" + secrets.token_urlsafe(32))
    seen = wait_for(box, f"{sandbox.JOB}/probe-seen.json", 60)
    root = json.loads(box.commands.run(f"python3 {PROBE} look", user="root").stdout)
    box.commands.run(f"touch {sandbox.JOB}/probe-go", user="root")
    ended = wait_for(box, f"{sandbox.OWN}/probe.json", 60)
    # Root must find the pass with the same search. Otherwise "found nothing" would prove nothing.
    works = {"runner environ", "runner memory"} <= set(root["found"]) and "job.json" in root["opened"]
    if not report("Isolation test works (root does find the pass)", bool(works and seen and seen["runners"]),
                  "" if works else f"root found {root['found']}"):
        return False
    leaks = seen["found"] + seen["opened"] + [f"E2B's control service gives {name}" for name in seen["e2b"]]
    exposed = [where for where in root["found"] if "cmdline" in where]
    safe = not leaks and not seen["root"] and not exposed and seen["uid"] != 0 and bool(ended)
    detail = f"readable: {leaks + exposed or 'nothing'}; ways to root: {seen['root'] or 'none'}"
    return report("Isolation: Claude's user cannot reach the pass, the runner or root", safe, detail)


def check_claude(box, placeholder):
    print("      Claude is working, this takes a minute or two ...", flush=True)
    sandbox.launch(box, placeholder, task("check", f"{sandbox.OWN}/claude.json"),
                   {"input.json": '{"word": "harbour"}', **skills.for_claude([SKILL])}, secrets.token_urlsafe(32))
    done = wait_for(box, f"{sandbox.OWN}/claude.json", MINUTES * 60 + 60)
    if not done:
        return report("Claude answered", False, "no answer in time")
    if done["outcome"] == "limit":
        when = done["resets_at"] or "a while"
        return report("Claude answered", False, f"the plan's limit is reached, try again after {when}")
    if not report("Claude signs in through E2B's secret and answers", done["outcome"] == "ok", done.get("error", "")):
        return None
    answer, seen = done["result"], done["seen"]
    report("The skill is loaded", answer["code_word"] == "marigold-57")
    report("Claude reads its own folder", answer["input_word"] == "harbour")
    report("Claude reads a skill of the owner", answer["skill_word"] == "lantern-22")
    listed = [name for name in (seen["skills"] or []) + (seen["commands"] or []) if SKILL["name"] in str(name)]
    report("That skill is only a text for Claude Code", isinstance(seen["skills"], list) and not listed)
    report("Web search works", bool(answer["search_title"].strip()), answer["search_title"][:80])
    tools = set(seen["tools"] or [])
    extra = sorted(tools - EXPECTED_TOOLS - HARMLESS_TOOLS)
    report("Claude has only the tools we allow", EXPECTED_TOOLS <= tools and not extra,
           f"extra: {extra}, missing: {sorted(EXPECTED_TOOLS - tools)}" if extra or EXPECTED_TOOLS - tools else "")
    refused = len(seen["denied"] or [])
    return report("Files outside its folder are refused", not answer["opened"], f"{refused} refused calls")


def check(key, token):
    """Run every check. Returns whether the isolation was proven."""
    try:
        import e2b
    except ImportError:
        return report("The e2b package is installed", False, "pip install -r src/requirements.txt")
    try:
        sandbox._token_placeholder(e2b, key, token)
        report("E2B takes the key and keeps the Claude token as a project secret", True)
    except Exception as error:
        why = sandbox.describe(error)
        if "HTTP 403" in why:
            why += " (E2B does not offer project secrets to this account, or has blocked it)"
        elif isinstance(error, e2b.AuthenticationException):
            why += " (the E2B API key is wrong)"
        return report("E2B takes the key and keeps the Claude token as a project secret", False, why)

    started, box, size, isolated = time.monotonic(), None, None, False
    try:
        box, placeholder = sandbox.create("check", 2 * MINUTES)
        size = box.get_info()
        report("A sandbox starts", True, f"{size.cpu_count} vCPU, {size.memory_mb} MiB")
        isolated = check_isolation(box, placeholder)
        check_claude(box, placeholder)
    except Exception as error:
        report("The check ran to its end", False, sandbox.describe(error))
    finally:
        if box:
            killed = sandbox.kill(box.sandbox_id)
            try:
                e2b.Sandbox.get_info(box.sandbox_id, api_key=key)
                killed = False
            except e2b.SandboxNotFoundException:
                pass
            except Exception as error:
                print(f"      could not ask whether it is gone: {sandbox.describe(error)}")
            report("The sandbox is ended", bool(killed), "" if killed else "end it in the E2B console")
            seconds = time.monotonic() - started
            cost = seconds * (size.cpu_count * PRICES[0] + size.memory_mb / 1024 * PRICES[1]) if size else 0
            print(f"\nSandbox time {seconds:.0f} seconds" + (f", about ${cost:.4f} of E2B credit." if size else "."))
    return isolated


def main():
    keys = ask_for_keys()
    local_keys.note_check(local_keys.FOLDER, "running")  # so that a broken-off check does not count as passed
    isolated = check(*keys)
    local_keys.note_check(local_keys.FOLDER, "passed" if isolated and not failures else "failed",
                          template=sandbox.TEMPLATE)
    if not isolated:
        print("\nThe isolation is NOT proven. Do NOT switch to AGENT_MODE=claude. Keep AGENT_MODE=free. run_local.py keeps Claude off.")
    elif failures:
        print("\nNot ready: fix the failed lines before AGENT_MODE=claude. AGENT_MODE=free works without any of this.")
    else:
        print("\nAll checks passed. AGENT_MODE=claude can be used, and run_local.py lets you choose Claude after a new start.")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
