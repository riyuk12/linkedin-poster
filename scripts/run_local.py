#!/usr/bin/env python3
"""The whole app on this Mac, with your own keys and no AWS. See docs/LOCAL.md.

    python scripts/run_local.py             real feeds and searches, the free models, and Claude if its two keys are saved
    python scripts/run_local.py --claude    the same, but asks for Claude's two keys if they are missing

Who writes, Claude in an E2B sandbox or the free models, is chosen on the page.
The page, API, worker, fact check and slides are the real ones. Drafts and files stay in .local/ in the project.
"""

import argparse
import fcntl
import getpass
import json
import os
import re
import secrets
import signal
import threading
import time
import traceback
import warnings

import local_app
from local_keys import CHANNEL, CLAUDE_KEYS, FOLDER, FREE_KEYS, POST_KEYS, ask_for, claude_check, open_folder, read_keys, write_keys

from poster import api, auth, buffer, config, sandbox, slides, store, worker  # local_app has set the path
from poster.agent import runner
from poster.llm import HttpError, Models

TICK_SECONDS = 5 * 60
LOOK_SECONDS = 5  # how often to look for Claude's answer
PROGRESS = f"{sandbox.OWN}/progress.json"


# --- keys ---


def get_keys(path, claude, ask=getpass.getpass, answer=input):
    """All keys, from the file or asked for without showing them."""
    saved = read_keys(path)
    claude = claude or all(saved.get(name) for name in CLAUDE_KEYS)
    wanted = FREE_KEYS | (CLAUDE_KEYS if claude else {}) | POST_KEYS
    # A skipped key is not asked for again, but Claude cannot do without its two.
    missing = {name: label for name, label in wanted.items() if not saved.get(name) and (name not in saved or name in CLAUDE_KEYS)}
    given = ask_for(path, missing, ask, answer) if missing else {}
    keys = {**saved, **given}
    if not (keys.get("openrouter_api_key") or keys.get("gemini_api_key")):
        raise SystemExit("At least one of the OpenRouter and Gemini keys is needed: the free models write and check.")
    if claude and not all(keys.get(name) for name in CLAUDE_KEYS):
        raise SystemExit("--claude needs the E2B key and the Claude token. Without them, start without --claude.")
    if path.exists():  # remember the skipped ones too
        write_keys(path, {**read_keys(path), **{name: "" for name in given if not given[name]}})
    without = [wanted[name] for name in wanted if not keys.get(name)]
    if without:
        print(f"Going without: {', '.join(without)}. To add one later, delete its line in {path}, if there is one, and start again.")
    if not keys.get("tavily_api_key"):
        print("Without a Tavily key nothing can be searched, so many topics cannot be researched.")
    return {name: keys[name] for name in (*wanted, CHANNEL) if keys.get(name)}


def choose_channel(path, answer=input):
    """The id of the owner's LinkedIn profile in Buffer, chosen by name; "" to go on without posting."""
    try:
        channels = [c for c in buffer.account()["channels"] if c["linkedin"]]
    except (buffer.Refused, buffer.NotConnected) as error:
        print(f"Posting to LinkedIn is off for now. {error}\nTo enter another Buffer key, delete the line BUFFER_API_KEY in {path} and start again.")
        return ""
    if not channels:
        print("Your Buffer account has no LinkedIn channel. Connect your profile in Buffer and start again; until then posting is off.")
        return ""
    print("LinkedIn channels in your Buffer account:")
    for number, channel in enumerate(channels, 1):
        print(f"  {number}. {channel['name']}" + (f"  ({channel['problem']})" if channel["problem"] else ""))
    while True:
        given = answer("Which one should posts go to? Enter its number, or press Enter to decide later: ").strip()
        if not given:
            return ""
        chosen = channels[int(given) - 1] if given.isdecimal() and 1 <= int(given) <= len(channels) else None
        if chosen and "company page" not in chosen["problem"]:
            break
        print("Choose your personal profile, not a company page." if chosen else "That number is not in the list.")
    saved = read_keys(path)
    if saved.get("buffer_api_key"):  # only next to a saved key
        write_keys(path, {**saved, CHANNEL: chosen["id"]})
    print(f"Posts go to {chosen['name']}, and only when you click “Post to LinkedIn now” on the page.")
    return chosen["id"]


def page_login(path):
    """A passphrase for the local page, made once. It protects the page from other programs on this Mac."""
    if not path.exists():
        passphrase = secrets.token_hex(4)
        login = {"passphrase": passphrase, "page_passphrase_hash": auth.hash_passphrase(passphrase), "session_secret": secrets.token_hex(32)}
        local_app.private_write(path, json.dumps(login))
    return json.loads(path.read_text(encoding="utf-8"))


def use_secrets(values):
    def secret(name):
        if not values.get(name):
            raise HttpError("no key", 401)  # as if it had been refused: the next model is tried
        return values[name]

    config.secret = secret


# --- files ---


class Files:
    def __init__(self, folder):
        self.folder = folder

    def save(self, draft_id, name, body, content_type):
        key = f"images/{draft_id}/{secrets.token_hex(8)}/{name}"
        path = self.folder / key
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(body)
        return key

    def read(self, key):
        path = self.folder / key
        if not re.fullmatch(r"images/[\w-]+/[0-9a-f]{16}/[\w-]+\.(png|pdf)", key) or not path.is_file():
            return None
        return path.read_bytes(), "application/pdf" if key.endswith("pdf") else "image/png"


# --- the worker, in threads instead of Lambda ---


def work(event):
    try:
        worker.handler(event)
    except Exception:
        traceback.print_exc()


def start_work(event):
    threading.Thread(target=work, args=(json.loads(json.dumps(event)),), daemon=True).start()


def one_drawing_at_a_time():
    """Lambda gives every call its own process; here they share the caches of the slide worlds."""
    render, lock = slides.render, threading.Lock()

    def locked(*args, **more):
        with lock:
            return render(*args, **more)

    slides.render = locked


def clean_up():
    """Nothing is being written when this program starts, whatever the saved data says. Put it back in line."""
    answered, searching = set(), False
    for run in store.open_runs():
        if run["status"] == "returned":  # the answer is here; the first tick handles it again from the start
            searching = searching or run.get("kind") == "discover"
            store.transition("run", run["id"], "returned", "returned", finishing_until="", tries=0)
            answered.add(run["item_id"])
        else:
            end_run(run, "The program was closed.")
    for kind, items in (("topic", store.list_topics()), ("draft", store.list_drafts())):
        for item in items:
            if item["status"] == "drafting" and item["id"] not in answered:
                store.transition(kind, item["id"], "drafting", worker.IN_LINE[kind], wait_reason="", retry_after="")
    search = store.latest_search()
    if search and not search["finished_at"] and not searching:
        store.update_search(search["id"], finished_at=store.now_iso(), error="The program was closed.")


def end_run(run, why):
    if run["sandbox_id"] and store.claude_possible():
        sandbox.kill(run["sandbox_id"])
    store.transition("run", run["id"], "running", "failed", pass_hash="", error=why)
    store.release_lock(run["id"])


def check_again():
    """A fact check that was cut off by closing the program."""
    for draft in store.list_drafts():
        if draft["status"] == "ready" and draft.get("unproven_checked") is None:
            worker._verify(draft["id"], Models(time.monotonic() + worker.RUN_SECONDS))


def keep_ticking(stop):
    while not stop.is_set():
        work({"action": "tick"})
        stop.wait(TICK_SECONDS)


# --- Claude: a sandbox cannot reach this Mac, so its answer is fetched from here ---


def fetch_answers(result_url):
    """Let the runner leave its answer and its progress in files. The answer goes on to our own API with the one-time pass."""
    launch = sandbox.launch

    def launch_and_wait(box, placeholder, task, files, password):
        place = f"{sandbox.OWN}/result.json"
        # The pass stays here. The runner only wants to have one.
        launch(box, placeholder, {**task, "result_url": "", "result_file": place, "progress_url": "", "progress_file": PROGRESS}, files, "stays-on-the-mac")
        threading.Thread(target=bring, args=(box, place, task, password, result_url), daemon=True).start()

    sandbox.launch = launch_and_wait


def look_at_progress(box, run):
    try:
        body = json.loads(box.files.read(PROGRESS, user="root"))
        api.take_progress(run, body)
    except Exception:  # none yet, too soon, or not a report: it is only a line on the page
        pass


def bring(box, place, task, password, result_url):
    end = time.monotonic() + (task["minutes"] + sandbox.EXTRA_MINUTES) * 60
    while time.monotonic() < end:
        time.sleep(LOOK_SECONDS)
        run = store.get_run(task["run_id"])
        if not run or run["status"] != "running":
            return
        try:
            report = json.loads(box.files.read(place, user="root"))
        except Exception:  # not there yet, or half written
            look_at_progress(box, run)
            continue
        report.pop("seen", None)  # only for scripts/check_agent.py
        print("Claude's answer:", report.get("outcome"), runner.deliver(result_url, password, runner.pack(task["run_id"], report)))
        return
    print("Claude did not answer in time.")


# --- start ---


def prepare(folder, keys, claude):
    """Everything but the web server, so that tests can use it."""
    os.environ["AGENT_MODE"] = "claude" if claude else "free"
    local_app.install(local_app.Table(folder / "data.json"), "poster-local")
    files = Files(folder / "files")
    store.save_file, store.read_file = files.save, lambda key: files.read(key)[0]
    login = page_login(folder / "page.json")
    use_secrets({**login, **keys})
    api._invoke_worker = start_work
    return files, login["passphrase"]


def main():
    parser = argparse.ArgumentParser(description="Run the whole app on this Mac.")
    parser.add_argument("--port", type=int, default=8800)
    parser.add_argument("--claude", action="store_true", help="ask for Claude's two keys if they are missing")
    options = parser.parse_args()
    warnings.simplefilter("error", getpass.GetPassWarning)  # rather stop than show a key on the screen

    open_folder(FOLDER)
    with open(FOLDER / "in-use", "w") as in_use:
        try:
            fcntl.flock(in_use, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise SystemExit("It is already running in another window.")
        try:
            keys = get_keys(FOLDER / "keys.env", options.claude)
        except KeyboardInterrupt:
            raise SystemExit("\nStopped.")
        except (getpass.GetPassWarning, EOFError):
            raise SystemExit("Start this in a normal Terminal window, so that the keys can be typed without being shown.")
        claude = all(keys.get(name) for name in CLAUDE_KEYS)
        if claude:
            claude, notice = claude_check(FOLDER)
            if notice:
                print(notice)
        files, passphrase = prepare(FOLDER, keys, claude)
        if keys.get("buffer_api_key") and not keys.get(CHANNEL):
            try:
                keys[CHANNEL] = choose_channel(FOLDER / "keys.env")
            except (KeyboardInterrupt, EOFError):
                raise SystemExit("\nStopped.")
            use_secrets({**page_login(FOLDER / "page.json"), **keys})
        one_drawing_at_a_time()
        server = local_app.open_server(options.port, files.read)
        address = f"http://127.0.0.1:{server.server_port}"
        if claude:
            fetch_answers(address + "/api/agent/result")
        clean_up()
        for ending in (signal.SIGTERM, signal.SIGHUP):  # closing the window ends the sandbox too, like Ctrl+C
            signal.signal(ending, signal.default_int_handler)
        stop = threading.Event()
        for job in (server.serve_forever, check_again, lambda: keep_ticking(stop)):
            threading.Thread(target=job, daemon=True).start()
        print(f"\n{address}   passphrase: {passphrase}\n"
              f"{'Claude or the free models: choose the writer on the page.' if claude else 'The free models write.'} Keep this window open; Ctrl+C stops everything.\n", flush=True)  # fmt: skip
        try:
            while True:
                time.sleep(3600)
        except KeyboardInterrupt:
            print("\nStopping ...")
        finally:
            stop.set()
            for run in store.open_runs():
                if run["status"] == "running":
                    end_run(run, "The program was closed.")


if __name__ == "__main__":
    main()
