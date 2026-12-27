"""The owner's keys on this Mac, for run_local.py and check_agent.py: asked for without showing them, and saved in
.local/keys.env only after a yes. Never taken from anywhere else."""

import getpass
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

import local_app

FOLDER = Path(__file__).resolve().parent.parent / ".local"
CHECK_COMMAND = ".venv/bin/python scripts/check_agent.py"
FREE_KEYS = {
    "openrouter_api_key": "OpenRouter API key", "gemini_api_key": "Gemini API key", "tavily_api_key": "Tavily API key",
}  # fmt: skip
POST_KEYS = {"buffer_api_key": "Buffer API key, to post to LinkedIn (optional)"}
CHANNEL = "buffer_channel_id"  # not a secret; chosen from a list
CLAUDE_KEYS = {"e2b_api_key": "E2B API key", "claude_code_oauth_token": "Token from `claude setup-token`"}


def open_folder(folder):
    folder.mkdir(mode=0o700, exist_ok=True)
    folder.chmod(0o700)
    (folder / ".gitignore").write_text("*\n")  # git never sees anything in here


def read_keys(path):
    """The saved keys. One NAME=value per line; an empty value means: go without it."""
    if not path.exists():
        return {}
    path.chmod(0o600)
    pairs = (line.partition("=") for line in path.read_text(encoding="utf-8").splitlines())
    return {name.lower(): value for name, _, value in pairs if name.lower() in {*FREE_KEYS, *CLAUDE_KEYS, *POST_KEYS, CHANNEL}}


def write_keys(path, keys):
    open_folder(path.parent)
    local_app.private_write(path, "".join(f"{name.upper()}={value}\n" for name, value in keys.items()))


def _sandbox_code():
    """A short hash of the files that keep Claude in its place."""
    source = Path(__file__).resolve().parent.parent / "src" / "poster"
    files = (source / "sandbox.py", source / "agent" / "runner.py", source / "agent" / "settings.json")
    return hashlib.sha256(b"\0".join(path.read_bytes() for path in files)).hexdigest()[:12]


def note_check(folder, result, **known):
    """What scripts/check_agent.py found: "running", "passed" or "failed", for which code, and what else is known."""
    open_folder(folder)
    at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    note = {"result": result, "at": at, "code": _sandbox_code(), **known}
    local_app.private_write(folder / "claude-check.json", json.dumps(note, indent=1) + "\n")


def claude_check(folder):
    """(may Claude be used, what to tell the owner). Only a check that passed turns Claude on."""
    try:
        note = json.loads((folder / "claude-check.json").read_text(encoding="utf-8"))
        result = note["result"]
    except (OSError, ValueError, KeyError, TypeError):
        note, result = {}, ""
    if result != "passed":
        why = {"running": "the last check was broken off", "failed": "the last check failed"}.get(result, "its sandbox was not checked yet")
        return False, f"Claude stays off: {why}. Run this first: {CHECK_COMMAND}"
    if note.get("code") != _sandbox_code():
        return True, f"The sandbox code changed since the last check. To check it again: {CHECK_COMMAND}"
    return True, ""


def ask_for(path, labels, ask=getpass.getpass, answer=input):
    """The keys named in `labels`, as they are entered; "" for a skipped one. After a yes each key is saved at once,
    so that stopping halfway loses nothing. A skipped key is not saved here."""
    print("Use keys from your PERSONAL accounts only, never from work.")
    save = answer(f"Save the keys you enter in {path}, readable only by you? [y/N] ").strip().lower() in ("y", "yes")
    print("Paste each key and press Enter. Nothing is shown. Press Enter alone to go without one.")
    given = {}
    for name, label in labels.items():
        value = ask(f"{label}: ").strip()
        if not re.fullmatch(r"[!-~]*", value):
            raise SystemExit("That does not look like a key: it has spaces or special characters. Start again.")
        given[name] = value
        if value and save:
            write_keys(path, {**read_keys(path), name: value})
    if save and any(given.values()):
        print("Saved. Delete that file to forget them.")
    return given
