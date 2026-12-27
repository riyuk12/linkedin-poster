#!/usr/bin/env python3
"""Save the app's secrets in your AWS account (Parameter Store), typed or pasted without being shown.

    .venv/bin/python scripts/aws_secrets.py --profile <your personal AWS profile>

For each key: paste a new one, or press Enter to use the one that scripts/run_local.py saved on this Mac.
The page passphrase is asked twice and only its hash is saved. Nothing is printed, logged or put on a command line.
"""

import argparse
import getpass
import json
import re
import secrets
import subprocess
import sys
import tempfile
import warnings
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "src"))

from poster import auth  # noqa: E402

PREFIX = "/linkedin-poster/"
KEYS = {
    "openrouter_api_key": "OpenRouter key", "gemini_api_key": "Gemini key", "tavily_api_key": "Tavily key",
    "e2b_api_key": "E2B key", "claude_code_oauth_token": "Claude token", "buffer_api_key": "Buffer key",
}  # fmt: skip
MIN_PASSPHRASE = 16


def saved_keys(path):
    if not path.exists():
        return {}
    pairs = (line.partition("=") for line in path.read_text(encoding="utf-8").splitlines())
    return {name.lower(): value for name, _, value in pairs if value}


def aws(profile, *command):
    done = subprocess.run(["aws", *command, "--profile", profile, "--output", "json"], capture_output=True, text=True)
    if done.returncode:
        reason = re.search(r"\((\w+)\)", done.stderr)
        raise SystemExit(f"AWS refused {command[0]} {command[1]}: {reason[1] if reason else 'unknown reason'}")
    return json.loads(done.stdout or "{}")


def save(profile, name, value):
    # Through a file only this user can read, gone right after: every program can read a command line.
    with tempfile.NamedTemporaryFile("w", suffix=".json") as file:
        json.dump({"Name": PREFIX + name, "Value": value, "Type": "SecureString", "Tier": "Standard", "Overwrite": True}, file)
        file.flush()
        aws(profile, "ssm", "put-parameter", "--cli-input-json", f"file://{file.name}")
    print(f"  saved {name}", flush=True)


def ask_passphrase(ask):
    while True:
        first = ask(f"Page passphrase, at least {MIN_PASSPHRASE} characters: ")
        if len(first) < MIN_PASSPHRASE:
            print("  Too short. Whoever has it can post to your LinkedIn.")
        elif first != ask("The same passphrase again: "):
            print("  The two were different. Try again.")
        else:
            return first


def main(ask=getpass.getpass, confirm=input):
    parser = argparse.ArgumentParser(description="Save the app's secrets in AWS Parameter Store.")
    parser.add_argument("--profile", required=True)
    parser.add_argument("--keys", type=Path, default=HERE.parent / ".local" / "keys.env", help=argparse.SUPPRESS)
    options = parser.parse_args()
    warnings.simplefilter("error", getpass.GetPassWarning)  # rather stop than show a key on the screen

    account = aws(options.profile, "sts", "get-caller-identity")["Account"]
    region = subprocess.run(["aws", "configure", "get", "region", "--profile", options.profile],
                            capture_output=True, text=True).stdout.strip()
    if confirm(f"Save to AWS account {account} in {region}? [y/N] ").strip().lower() not in ("y", "yes"):
        raise SystemExit("Nothing was saved.")
    there = {p["Name"].removeprefix(PREFIX) for p in aws(
        options.profile, "ssm", "describe-parameters", "--parameter-filters",
        f"Key=Name,Option=BeginsWith,Values={PREFIX}").get("Parameters", [])}
    local = saved_keys(options.keys)
    print("Paste each key and press Enter. Nothing is shown. Enter alone uses the key saved on this Mac.")
    for name, label in KEYS.items():
        value = ask(f"{label}: ").strip() or local.get(name, "")
        if not value:
            print(f"  skipped {name}")
        elif not re.fullmatch(r"[!-~]+", value):
            raise SystemExit("That does not look like a key: it has spaces or special characters. Start again.")
        else:
            save(options.profile, name, value)
    if local.get("buffer_channel_id"):
        save(options.profile, "buffer_channel_id", local["buffer_channel_id"])
    if "page_passphrase_hash" not in there or confirm("Change the page passphrase? [y/N] ").strip().lower() in ("y", "yes"):
        save(options.profile, "page_passphrase_hash", auth.hash_passphrase(ask_passphrase(ask)))
        there.discard("session_secret")  # a new passphrase signs every browser out
    if "session_secret" not in there:
        save(options.profile, "session_secret", secrets.token_hex(32))
    print("Done. The app uses new values within 5 minutes.")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        raise SystemExit("\nStopped. What was already saved stays saved.")
    except (getpass.GetPassWarning, EOFError):
        raise SystemExit("Start this in a normal Terminal window, so that nothing you type is shown.")
