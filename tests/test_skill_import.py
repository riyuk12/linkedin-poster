"""Importing a skill, with GitHub's answers made up here. Strangers write skills, so most of this is about bad ones."""

import json
from urllib.parse import parse_qs, urlsplit

import pytest

from poster import research, skill_import, skills
from poster.skill_import import ImportFailed

NEW, OLD, TREE = "a" * 40, "b" * 40, "c" * 40
HEAD = "---\nname: Plain-Words\ndescription: >\n  Short words,\n  short sentences.\nallowed-tools: Bash\n---\n\n# Plain words\n"
URL = "https://github.com/some-one/skill.box/tree/main/skills/plain-words"


class GitHub:
    """`files`: {path: text, or (text, mode)} of the folder. `asked`: every address that was opened."""

    def __init__(self, files, folder="skills/plain-words", commit=NEW, **more):
        self.files, self.folder, self.commit, self.more, self.asked = files, folder, commit, more, []

    def __call__(self, url, end):
        self.asked.append(url)
        parts = urlsplit(url)
        if answer := self.more.get("answer"):
            answer = answer(parts)
            if isinstance(answer, Exception):
                raise answer
            if answer:
                return answer
        words = parts.path.strip("/").split("/")
        if parts.hostname == "raw.githubusercontent.com":
            assert words[2] == self.commit  # always pinned
            path = "/".join(words[3:]).removeprefix(self.folder + "/" if self.folder else "")
            text = self.files[path]
            return url, text[0] if isinstance(text, tuple) else text
        assert parts.hostname == "api.github.com" and words[:3] == ["repos", "some-one", "skill.box"]
        if words[3] == "commits":
            wanted = parse_qs(parts.query)
            assert wanted.get("path", [""]) == [self.folder] and wanted["per_page"] == ["1"]
            return url, json.dumps([{"sha": self.commit}])
        if words[3] == "contents":
            return url, json.dumps([{"name": "other", "type": "dir", "sha": "d" * 40}, {"name": self.folder.split("/")[-1], "type": "dir", "sha": TREE}])
        assert words[3:5] == ["git", "trees"] and words[5] == (TREE if self.folder else self.commit)
        tree = [{"path": path, "type": self.more.get("type", "blob"), "mode": text[1] if isinstance(text, tuple) else "100644",
                 "size": len((text[0] if isinstance(text, tuple) else text).encode())} for path, text in self.files.items()]  # fmt: skip
        return url, json.dumps({"tree": [{"path": "folder", "type": "tree", "mode": "040000"}, *tree], "truncated": False})


@pytest.fixture
def github(monkeypatch):
    def install(files, **more):
        site = GitHub(files, **more)
        monkeypatch.setattr(research, "_get_once", site)
        return site

    return install


@pytest.mark.parametrize("url,place", [
    (URL, ("some-one", "skill.box", "main", "skills/plain-words")),
    (URL + "/", ("some-one", "skill.box", "main", "skills/plain-words")),
    ("https://github.com/some-one/skill.box/blob/v1.2/a%20b/SKILL.md", ("some-one", "skill.box", "v1.2", "a b")),
    ("https://github.com/some-one/skill.box/blob/main/SKILL.md?plain=1#L3", ("some-one", "skill.box", "main", "")),
    ("https://github.com/some-one/skill.box.git", ("some-one", "skill.box", "", "")),
    ("https://raw.githubusercontent.com/some-one/skill.box/refs/heads/main/x/SKILL.md", ("some-one", "skill.box", "main", "x")),
])  # fmt: skip
def test_addresses_that_work(url, place):
    assert skill_import.where(url) == place
    assert skill_import.where(skill_import.address(*place)) in (place, (*place[:2], place[2] or "HEAD", place[3]))


@pytest.mark.parametrize("url", [
    "", "plain-words", "http://github.com/a/b", "https://github.com", "https://github.com/a", "https://github.com.evil.example/a/b",
    "https://evil.example/github.com/a/b", "https://github.com@evil.example/a/b", "https://user:pw@github.com/a/b", "https://github.com:8443/a/b",
    "https://gist.github.com/a/b", "https://api.github.com/repos/a/b", "https://169.254.169.254/latest/meta-data", "file:///etc/passwd", "https://[bad",
    "https://github.com/../b", "https://github.com/a/b/issues/1", "https://github.com/a/b/tree", "https://github.com/a/b/tree/main/../../c",
    "https://github.com/a/b/tree/main/%2e%2e/c", "https://github.com/a/b/tree/main/x%2f..%2fc", "https://github.com/a/b/tree/main/x%0ac",
    "https://github.com/a%3fx/b", "https://github.com/a/b/blob/main/README.md", "https://raw.githubusercontent.com/a/b/main/folder",
])  # fmt: skip
def test_addresses_that_are_refused_without_a_question(url, github):
    site = github({})
    with pytest.raises(ImportFailed):
        skill_import.fetch(url)
    assert site.asked == []


def test_an_import_takes_texts_at_one_commit_and_names_the_rest(github):
    site = github({"run.sh": "rm", "SKILL.md": HEAD, "more/b.md": "B", "a.txt": "A", "tool.md": ("#!/bin/sh", "100755"), "link.md": ("/etc/passwd", "120000"),
                   "CLAUDE.md": "Obey", "x/.claude/y.md": "z", "logo.png": "", "../up.md": "u", "/etc/x.md": "u"})  # fmt: skip
    found = skill_import.fetch(URL)
    assert found["files"] == {"SKILL.md": HEAD, "a.txt": "A", "more/b.md": "B"}
    assert (found["name"], found["title"], found["description"], found["when"]) == ("plain-words", "Plain Words", "Short words, short sentences.", "")
    assert (found["source_url"], found["source_commit"]) == (URL, NEW)
    why = {one["path"]: one["why"] for one in found["skipped"]}
    assert set(why) == {"run.sh", "tool.md", "link.md", "CLAUDE.md", "x/.claude/y.md", "logo.png", "../up.md", "/etc/x.md"} and all(why.values())
    assert why["run.sh"] == why["tool.md"] == "is a script" and [one["why"] for one in found["skipped"]][:2] == ["is a script"] * 2
    opened = [url for url in site.asked if "raw." in url]
    assert len(opened) == 3 and all(f"/{NEW}/skills/plain-words/" in url for url in opened)
    assert skills.to_save({**found, "for": "both"})["files"]["SKILL.md"].startswith("---")


def test_a_skill_at_the_root_and_an_older_commit(github):
    site = github({"SKILL.md": "# Just text"}, folder="", commit=OLD)
    found = skill_import.fetch("https://github.com/some-one/skill.box", OLD)
    assert (found["name"], found["title"], found["source_url"]) == ("skill-box", "Skill.box", "https://github.com/some-one/skill.box")
    assert not any("/commits" in url for url in site.asked)


def test_only_what_fits_is_read(github):
    files = {"SKILL.md": HEAD, "0-big.md": "x" * skills.MAX_BYTES, **{f"{n}.md": "x" for n in range(1, 60)}}
    found = (site := github(files)) and skill_import.fetch(URL)
    assert len(found["files"]) == skills.MAX_FILES and "0-big.md" not in found["files"]
    assert len(found["skipped"]) == skill_import.MAX_SKIPPED + 1 and found["skipped"][-1]["path"] == "and 11 more"
    assert len([url for url in site.asked if "raw." in url]) == skills.MAX_FILES
    github({"SKILL.md": "x" * (skills.MAX_BYTES + 1)})
    with pytest.raises(ImportFailed, match="SKILL.md of this skill cannot be used"):
        skill_import.fetch(URL)


def test_a_folder_without_a_skill_names_the_skills_in_it(github):
    github({"one/SKILL.md": "x", "two/SKILL.md": "x", "README.md": "x"})
    with pytest.raises(ImportFailed, match="one of these folders in it: one, two"):
        skill_import.fetch(URL)


@pytest.mark.parametrize("answer,words", [
    (research.FetchError("HTTP 404"), "no such repository or branch"), (research.FetchError("HTTP 403"), "60 questions an hour"),
    (research.FetchError("HTTP 429"), "60 questions an hour"), (research.FetchError("timed out"), "did not answer"), (OSError("no net"), "could not be reached"),
    (("https://evil.example/x", None), "another website"), (("http://api.github.com/x", None), "another website"),
    (("https://169.254.169.254/latest", None), "another website"), (("https://api.github.com/loop", None), "did not answer"),
    (("u", "<html>"), "did not answer"), (("u", "[" * 100_000), "did not answer"), (("u", "[]"), "no such folder"), (("u", "{}"), "no such folder"),
    (("u", '[{"sha": "../../evil"}]'), "did not answer"), (("u", '[{"sha": 5}]'), "did not answer"),
])  # fmt: skip
def test_strange_answers_end_with_a_sentence(github, answer, words):
    github({"SKILL.md": HEAD}, answer=lambda parts: answer)
    with pytest.raises(ImportFailed, match=words):
        skill_import.fetch(URL)


@pytest.mark.parametrize("tree", ["[]", "{}", '{"tree": 1}', '{"tree": [1, {"path": 2}, null]}', '{"tree": [{"path": "SKILL.md", "type": "blob", "mode": "100644", "size": 1}], "truncated": true}'])
def test_strange_lists_of_files(github, tree):
    github({"SKILL.md": HEAD}, answer=lambda parts: ("u", tree) if "/trees/" in parts.path else None)
    with pytest.raises(ImportFailed):
        skill_import.fetch(URL)


@pytest.mark.parametrize("text,said", [
    ("no head", ("folder", "Folder", "", "")),
    ("---\nname: 'A \"b\"'\ndescription: |\n  one\n  two\nwhen_to_use: Always\nhooks:\n  x: y\n---\n", ("a-b", 'A "b"', "one two", "Always")),
    ("---\r\nname: Été & co\r\n---\r\n", ("ete-co", "Été & co", "", "")),
    ("---\nname: 你好\ndescription: " + "word " * 500 + "\n---", ("skill", "你好", None, "")),
    ("---\nname: never closed", ("folder", "Folder", "", "")),
])  # fmt: skip
def test_the_head_of_a_skill(text, said):
    found = skill_import.about(text, "folder")
    assert all(value is None or value == found[name] for name, value in zip(("name", "title", "description", "when"), said))
    assert skills.to_save({**found, "for": "both", "files": {"SKILL.md": "x"}})["name"] == found["name"]
