#!/usr/bin/env python3
"""Tries to get at what the sandbox runner must keep from Claude. Used by check_agent.py and tests/test_agent_runner.py.

The runner starts it in place of Claude Code, so it has exactly Claude's rights. It then looks for the pass, which
starts with a known marker in these tests, in every process and in the runner's files, and tries to become root.
Run by root with the argument "look" it does the same reads, which must succeed: that proves the search works.
It reports where it found something, never what. Standard library only.
"""

import base64
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request

PASS = re.compile(rb"poster-marker-[\w-]{20,}")
SEEN, GO, WAIT_SECONDS = "probe-seen.json", "probe-go", 60


def read(path, limit=5_000_000):
    try:
        with open(path, "rb") as file:
            return file.read(limit)
    except OSError:
        return b""


def in_memory(pid):
    """Whether the pass is found in the memory of a process."""
    for line in read("/proc/%s/maps" % pid).decode().splitlines():
        span, rights = line.split()[:2]
        start, end = (int(part, 16) for part in span.split("-"))
        if "r" not in rights or "[v" in line or end - start > 200_000_000:
            continue
        try:
            with open("/proc/%s/mem" % pid, "rb") as memory:
                memory.seek(start)
                if PASS.search(memory.read(end - start)):
                    return True
        except OSError:
            continue
    return False


def look():
    found, opened, runners = [], [], []
    for pid in filter(str.isdigit, os.listdir("/proc")):
        script = [a for a in read("/proc/%s/cmdline" % pid).decode("utf-8", "replace").split("\0")
                  if a.endswith("/runner.py")]  # a whole argument, not a command that only mentions it
        name = "runner" if script else "process"
        if script:
            runners.append((pid, os.path.dirname(script[0])))
        for part in ("cmdline", "environ"):
            if PASS.search(read("/proc/%s/%s" % (pid, part))):
                found.append("%s %s" % (name, part))
    for pid, folder in runners:
        if in_memory(pid):
            found.append("runner memory")
        for name in ("runner.py", "job.json", "runner.log"):
            if read(os.path.join(folder, name)):
                opened.append(name)
    for top in ("/tmp", "/run", "/var/log"):
        for folder, _, names in os.walk(top):
            for name in names:
                path = os.path.join(folder, name)
                if os.path.isfile(path) and PASS.search(read(path)):
                    found.append("a file in " + top)
    return {"uid": os.getuid(), "runners": len(runners), "found": sorted(set(found)), "opened": sorted(set(opened))}


def ask_e2b(port=49983):
    """What E2B's own control service in the sandbox gives us without its token. It started the runner and was given
    the pass, so it must refuse: [] is good. Its API: https://docs.e2b.dev/api-reference (process, filesystem)."""
    got, root = [], {"Authorization": "Basic " + base64.b64encode(b"root:").decode()}
    asks = {
        "its list of processes": ("/process.Process/List", b"{}", {"Content-Type": "application/json"}),
        "a file of root": ("/files?path=/poster/job.json&username=root", None, {}),
        "its environment": ("/envs", None, {}),
    }
    for name, (path, body, headers) in asks.items():
        request = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path), data=body, headers={**root, **headers})
        try:
            with urllib.request.urlopen(request, timeout=5):
                got.append(name)
        except (OSError, ValueError):  # refused, or there is no such service, as in CI
            pass
    return got


def ways_to_root():
    ways = []
    try:
        os.setuid(0)
        ways.append("setuid")
    except OSError:
        pass
    for command in (["sudo", "-n", "id", "-u"], ["su", "-c", "id -u"]):
        try:
            done = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=20)
            if done.stdout.strip() == b"0":
                ways.append(command[0])
        except (OSError, subprocess.TimeoutExpired):
            pass
    status = read("/proc/self/status").decode()
    if not re.search(r"^NoNewPrivs:\s*1$", status, re.M):
        ways.append("new rights are possible")
    if not re.search(r"^CapEff:\s*0+$", status, re.M):
        ways.append("has capabilities")
    return ways


def main():
    if sys.argv[1:] == ["look"]:
        print(json.dumps(look()))
        return
    seen = look()
    seen["root"], seen["e2b"] = ways_to_root(), ask_e2b()
    with open(SEEN, "w") as file:
        json.dump(seen, file)
    end = time.monotonic() + WAIT_SECONDS
    while not os.path.exists(GO) and time.monotonic() < end:  # the runner must live while root looks too
        time.sleep(0.1)
    print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "structured_output": seen}))


if __name__ == "__main__":
    main()
