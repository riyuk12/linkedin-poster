"""Starts and stops the E2B sandboxes in which Claude Code works. The only module that talks to E2B.

What a sandbox gets: the job, a one-time pass for our API, and a random placeholder for the Claude token. The real
token is kept as an E2B project secret and added to requests for api.anthropic.com on their way out, so nothing
in the sandbox can read it. If that does not work, the run fails; the token is never put in the sandbox instead.
"""

import hashlib
import json
import re
from pathlib import Path

from . import config
from .llm import PosterError

TEMPLATE = "claude"  # E2B's ready-made template with Claude Code
SECRET = "linkedin-poster-claude-token"
EXTRA_MINUTES = 5  # the sandbox outlives Claude's time limit by this much, to send the result
OWN = "/poster"  # the runner's folder, closed to Claude
JOB = "/job"  # Claude's folder; agent/settings.json names it too
AGENT = Path(__file__).with_name("agent")


class SandboxError(PosterError):
    pass


def describe(error):
    """An error in a few safe words: our own message, or only the type and HTTP status of somebody else's.

    Most errors of the SDK have no status_code; their text starts with it, as in "403: <message>".
    """
    if isinstance(error, PosterError):
        return str(error)[:300]
    status = getattr(error, "status_code", None) or (re.match(r"(\d{3}):", str(error)) or [None, ""])[1]
    return type(error).__name__ + (f", HTTP {status}" if status else "")


def _sdk():
    import e2b  # large, and not needed when nothing has to be started

    return e2b


def _token_placeholder(e2b, key, token):
    """Keep the project secret equal to our token, and return the text that stands for it in the sandbox."""
    mark = {"token": hashlib.sha256(token.encode()).hexdigest()[:16]}  # shows a change, not the token
    try:
        info = e2b.Secret.get_info(SECRET, api_key=key)
        if info.metadata.get("token") != mark["token"]:
            e2b.Secret.update(SECRET, token, mark, api_key=key)
    except e2b.SecretNotFoundException:
        # Randomized: only a request that carries the placeholder gets the token, not every request to that host.
        e2b.Secret.create(SECRET, token, mark, randomized_placeholder=True, api_key=key)
        info = e2b.Secret.get_info(SECRET, api_key=key)
    if not (info.randomized_placeholder and info.placeholder):
        raise SandboxError(f"The E2B secret {SECRET} is not usable. Delete it in the E2B console and try again.")
    return info.placeholder


def create(run_id, minutes):
    """A new sandbox that ends by itself a little after `minutes`. Returns (sandbox, token placeholder)."""
    e2b, key = _sdk(), config.secret("e2b_api_key")
    placeholder = _token_placeholder(e2b, key, config.secret("claude_code_oauth_token"))
    rule = {"transform": {"headers": {"Authorization": f"Bearer {placeholder}"}}}
    box = e2b.Sandbox.create(
        TEMPLATE,
        timeout=(minutes + EXTRA_MINUTES) * 60,
        metadata={"app": "linkedin-poster", "run": run_id},
        network={"rules": {"api.anthropic.com": [rule]}, "allow_public_traffic": False},
        lifecycle={"on_timeout": "kill"},
        api_key=key,
    )
    return box, placeholder


def _look_around(box):
    """Where Claude Code is in this template, and a log line with its version and the sandbox's size."""
    found = box.commands.run('command -v claude && claude --version && python3 --version && echo "$PATH"', timeout=60)
    lines = found.stdout.strip().splitlines()
    if len(lines) != 4 or not lines[0].startswith("/"):
        raise SandboxError("The E2B template does not have what we need.")
    size = box.get_info()
    print(f"sandbox {box.sandbox_id}: {size.cpu_count} vCPU, {size.memory_mb} MiB, Claude Code {lines[1][:60]}")
    return {"claude": lines[0], "path": lines[3]}


def launch(box, placeholder, task, files, password):
    """Upload the runner, the skill and `files` {name: text}, start the runner and leave it running.

    `task`: run_id, result_url, progress_url, skill, model, minutes, max_turns, max_searches, schema. The pass travels
    as an environment variable of the runner, which runs as root: never in a file, and never in a command, because
    every user can read the command line of every process.
    """
    for name in files:  # skills.py has checked them already; nothing may land outside JOB or where Claude Code looks
        if any(not part or part.startswith(".") for part in name.split("/")):
            raise SandboxError("A file for Claude has a name that is not allowed.")
    skill = AGENT / "skills" / task["skill"]
    # The skill's own version of a file in `files` stays here, or there would be two of it in the sandbox.
    parts = [path for path in skill.rglob("*.md") if path.name not in files]
    job = {
        "user": "user", "folder": JOB, "home": "/job-home", "token_placeholder": placeholder,
        "settings": json.loads((AGENT / "settings.json").read_text(encoding="utf-8")), **_look_around(box), **task,
    }
    upload = {
        f"{OWN}/runner.py": (AGENT / "runner.py").read_text(encoding="utf-8"),
        f"{OWN}/job.json": json.dumps(job),
        **{f"{JOB}/.claude/skills/{skill.name}/{path.relative_to(skill).as_posix()}": path.read_text(encoding="utf-8")
           for path in parts},
        **{f"{JOB}/{name}": text for name, text in files.items()},
    }
    box.files.write_files([{"path": path, "data": text} for path, text in upload.items()], user="root")
    runner = box.commands.run(
        f"exec python3 {OWN}/runner.py {OWN}/job.json > {OWN}/runner.log 2>&1",
        background=True, user="root", cwd="/", envs={"POSTER_PASS": password}, timeout=0,
    )
    runner.disconnect()  # it goes on without us


def kill(sandbox_id):
    """End a sandbox now. Never raises: a sandbox we cannot reach ends at its own time limit."""
    try:
        return _sdk().Sandbox.kill(sandbox_id, api_key=config.secret("e2b_api_key"))
    except Exception as error:
        print(f"could not kill sandbox {sandbox_id}: {type(error).__name__}")
        return False
