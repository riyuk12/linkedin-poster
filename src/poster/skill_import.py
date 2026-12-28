"""Fetches a skill from a public GitHub repository. Nothing here saves or switches on anything.

A stranger wrote what comes back. It is only ever text: skills.to_save checks it, the owner reads it on the page, and
only then can it be switched on.

https://docs.github.com/en/rest/commits/commits, /rest/repos/contents and /rest/git/trees (checked 2026-12-28).
Without a key GitHub answers 60 questions an hour for one address; an import asks up to three, the texts are free.
"""

import json
import re
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote, unquote, urlsplit

from . import research, skills

SECONDS = 30  # for everything
API, RAW = "api.github.com", "raw.githubusercontent.com"
SCRIPTS = (".py", ".sh", ".bash", ".zsh", ".js", ".mjs", ".cjs", ".ts", ".rb", ".pl", ".php", ".lua", ".ps1", ".bat", ".exe", ".go", ".rs", ".r")
MAX_SKIPPED = 40
_COMMIT = re.compile(r"[0-9a-f]{40}")
_WORD = r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,99}"
HELP = "Use the address of a folder with a SKILL.md, such as https://github.com/owner/repository/tree/main/skills/name."


class ImportFailed(Exception):
    """The text is a sentence for the page."""


def _get(url, end, missing="GitHub has nothing at this address, or it is private."):
    """The text at an address of GitHub. A redirect may not leave it."""
    try:
        for _ in range(3):
            parts = urlsplit(url)
            if parts.scheme != "https" or parts.hostname not in (API, RAW):
                raise ImportFailed("GitHub sent us to another website, so the import stopped.")
            url, text = research._get_once(url, end)
            if text is not None:
                return text
    except ImportFailed:
        raise
    except research.FetchError as error:
        if str(error) == "HTTP 404":
            raise ImportFailed(missing) from None
        if str(error) in ("HTTP 403", "HTTP 429"):
            raise ImportFailed("GitHub allows only 60 questions an hour without a login, and they are used up. Try again in an hour, or paste the text.") from None
    except Exception:  # no connection, a broken answer
        if time.monotonic() < end:
            raise ImportFailed("GitHub could not be reached. Try again.") from None
    raise ImportFailed("GitHub did not answer as expected. Try again later, or paste the text.")


def _ask(path, end, **more):
    try:
        return json.loads(_get(f"https://{API}/repos/{path}", end, **more))
    except (ValueError, RecursionError):
        raise ImportFailed("GitHub did not answer as expected. Try again later, or paste the text.") from None


def where(url):
    """(owner, repository, branch or commit or "", folder or "") of an address that the owner entered."""
    try:
        parts = urlsplit(url.strip())
        port = parts.port
    except ValueError:
        raise ImportFailed(HELP) from None
    words = [unquote(word) for word in parts.path.split("/") if word]
    if parts.scheme != "https" or port or parts.username or parts.password or parts.hostname not in ("github.com", RAW):
        raise ImportFailed("Skills can only be imported from https://github.com or https://raw.githubusercontent.com. " + HELP)
    if len(words) < 2 or not all(re.fullmatch(_WORD, word) for word in words[:2]):
        raise ImportFailed(HELP)
    owner, repository, rest = words[0], words[1].removesuffix(".git"), words[2:]
    if parts.hostname == "github.com" and rest:
        if rest[0] not in ("tree", "blob") or len(rest) < 2:
            raise ImportFailed(HELP)
        rest = rest[1:]
    if rest[:2] in (["refs", "heads"], ["refs", "tags"]):
        rest = rest[2:]
    if any(re.search(r"[\\/\x00-\x1f\x7f]", word) or word in (".", "..") for word in rest):
        raise ImportFailed(HELP)
    ref, folder = (rest[0], rest[1:]) if rest else ("", [])
    if folder and folder[-1].lower().endswith((".md", ".txt")):
        if folder.pop() != "SKILL.md":
            raise ImportFailed("This is a single file. " + HELP)
    elif parts.hostname == RAW:
        raise ImportFailed(HELP)
    return owner, repository, ref, "/".join(folder)


def address(owner, repository, ref, folder):
    """The same place, always written in the same way."""
    path = f"/tree/{quote(ref or 'HEAD')}/{quote(folder)}".rstrip("/") if ref or folder else ""
    return f"https://github.com/{owner}/{repository}{path}"


def fetch(url, commit=""):
    """{name, title, description, when, files, skipped: [{path, why}], source_url, source_commit} as it is on GitHub now,
    or at `commit`. Raises ImportFailed."""
    end = time.monotonic() + SECONDS
    owner, repository, ref, folder = where(url)
    ref = "" if ref == "HEAD" else ref
    home = f"{owner}/{repository}"
    if not commit:
        # The last commit that changed this folder, so a later one is a new version of this skill.
        asked = "&".join(f"{name}={quote(value, safe='')}" for name, value in (("sha", ref), ("path", folder)) if value)
        found = _ask(f"{home}/commits?per_page=1" + (f"&{asked}" if asked else ""), end,
                     missing="GitHub has no such repository or branch, or it is private. A branch with a slash in its name does not work here.")  # fmt: skip
        commit = found[0].get("sha") if isinstance(found, list) and found and isinstance(found[0], dict) else ""
        if not commit:
            raise ImportFailed("GitHub has no such folder in this repository.")
    if not isinstance(commit, str) or not _COMMIT.fullmatch(commit):
        raise ImportFailed("GitHub did not answer as expected. Try again later, or paste the text.")
    entries = _entries(home, folder, commit, end)
    take, skipped = _choose(entries)
    base = f"https://{RAW}/{home}/{commit}/" + (quote(folder) + "/" if folder else "")
    with ThreadPoolExecutor(5) as pool:
        texts = list(pool.map(lambda path: _get(base + quote(path), end), take))
    files = dict(zip(take, texts))
    return {
        **about(files["SKILL.md"], folder.rsplit("/", 1)[-1] or repository), "files": files, "skipped": skipped,
        "source_url": address(owner, repository, ref, folder), "source_commit": commit,
    }  # fmt: skip


def _entries(home, folder, commit, end):
    """Every file below the folder at this commit: [{path, mode, type, size}]."""
    tree = commit
    if folder:
        above, _, last = folder.rpartition("/")
        listed = _ask(f"{home}/contents/{quote(above)}?ref={commit}", end)
        tree = next((e.get("sha") for e in listed if isinstance(e, dict) and e.get("name") == last and e.get("type") == "dir"), None) if isinstance(listed, list) else None
        if not isinstance(tree, str) or not _COMMIT.fullmatch(tree):
            raise ImportFailed("GitHub has no such folder in this repository.")
    found = _ask(f"{home}/git/trees/{tree}?recursive=1", end)
    if not isinstance(found, dict) or not isinstance(found.get("tree"), list):
        raise ImportFailed("GitHub did not answer as expected. Try again later, or paste the text.")
    entries = [e for e in found["tree"] if isinstance(e, dict) and isinstance(e.get("path"), str) and e.get("type") != "tree"]
    if not any(e["path"] == "SKILL.md" for e in entries):
        inside = sorted(e["path"].removesuffix("/SKILL.md") for e in entries if e["path"].endswith("/SKILL.md"))
        names = ", ".join(_shown(path) for path in inside[:8])
        raise ImportFailed("This folder has no SKILL.md." + (f" Use the address of one of these folders in it: {names}." if names else " " + HELP))
    if found.get("truncated"):
        raise ImportFailed("This folder has too many files.")
    return entries


def _shown(path):
    """A file name from a stranger, short and without tricks."""
    return "".join(c if c.isprintable() and not unicodedata.category(c).startswith("M") else "?" for c in path)[:120]


def _choose(entries):
    """(paths to read, SKILL.md first; [{path, why}] of the others)."""
    take, skipped, room = [], [], skills.MAX_BYTES
    for entry in sorted(entries, key=lambda e: (e["path"] != "SKILL.md", e["path"].count("/"), e["path"])):
        path, size = entry["path"], entry.get("size")
        size = size if type(size) is int else room + 1
        if path.lower().endswith(SCRIPTS) or entry.get("mode") == "100755":
            why = "is a script"
        elif entry.get("type") != "blob" or entry.get("mode") != "100644" or not path.endswith((".md", ".txt")):
            why = "is not a text file (.md or .txt)"
        elif problem := skills.path_problem(path):
            why = problem
        elif path.lower() in [taken.lower() for taken in take]:
            why = "has the same name as another file, apart from capital letters"
        elif size > room:
            why = f"does not fit: a skill can have {skills.MAX_BYTES // 1000} KB"
        elif len(take) >= skills.MAX_FILES:
            why = f"does not fit: a skill can have {skills.MAX_FILES} files"
        else:
            take.append(path)
            room -= size
            continue
        if path == "SKILL.md":
            raise ImportFailed(f"The SKILL.md of this skill cannot be used, because it {why}.")
        skipped.append({"path": _shown(path), "why": why})
    skipped.sort(key=lambda one: one["why"] != "is a script")
    if len(skipped) > MAX_SKIPPED:
        skipped[MAX_SKIPPED:] = [{"path": f"and {len(skipped) - MAX_SKIPPED} more", "why": "could not be used either"}]
    return take, skipped


def about(text, folder):
    """{name, title, description, when} from the head of a SKILL.md. Its other settings have no effect here."""
    head = {}
    match = re.match(r"\ufeff?---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(\r?\n|$)", text, re.S)
    key = ""
    for line in match[1].splitlines()[:200] if match else []:
        if start := re.match(r"([A-Za-z_-]{1,40}):(?:[ \t]+(.*))?$", line):
            key = start[1].lower().replace("-", "_")
            head[key] = "" if re.fullmatch(r"[>|][+-]?\d?", (start[2] or "").strip()) else (start[2] or "").strip()
        elif key and line[:1] in (" ", "\t"):
            head[key] += " " + line.strip()
    head = {name: _one_line(re.sub(r"""^(["'])(.*)\1$""", r"\2", value.strip())) for name, value in head.items()}
    named = head.get("name") or folder
    title = _one_line(re.sub(r"[-_]+", " ", named))
    return {
        "name": short_name(named), "title": _cut(title[:1].upper() + title[1:], 80) or "Skill",
        "description": _cut(head.get("description", ""), 1000), "when": _cut(head.get("when_to_use") or head.get("when", ""), 500),
    }  # fmt: skip


def _one_line(text):
    return " ".join(text.split())


def _cut(text, most):
    return text if len(text) <= most else text[: most - 4].rsplit(" ", 1)[0] + " ..."


def short_name(text):
    """A name for the address of the skill: a-z, 0-9 and single hyphens."""
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", plain).strip("-")[:40].strip("-") or "skill"
