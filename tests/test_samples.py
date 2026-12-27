"""The sample posts of the preview follow the same rules as real ones."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import sample_stories as samples  # noqa: E402

from poster import slides  # noqa: E402


@pytest.mark.parametrize("story", samples.ALL, ids=lambda story: story["title"])
def test_sample_story_is_valid_and_marked_as_invented(story):
    assert slides.check(story["slides"]) == []
    assert story["world"] in slides.WORLDS
    assert story["text"].startswith(story["hook"]) and samples.INVENTED in story["text"]
    assert len(story["hook"]) <= 140 and len(story["hook"].split("\n")) <= 3 and len(story["title"]) <= 58
    for sentence in story.get("unproven", []):
        text = story["text"] if sentence["where"] == "post" else "\n".join(slides.slide_lines(story["slides"][sentence["where"] - 1]))
        assert sentence["text"] in text
    assert all(".example/" in entry["url"] for entry in [*story.get("sources", []), *story.get("claims", [])])
