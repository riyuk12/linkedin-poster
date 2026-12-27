"""The prompt of whoever writes the posts: three parts that belong to the owner, and the fixed rest.

The page shows and saves the parts, the worker gives them to Claude and to the free models. No check of a post reads
them, so nothing that is written in them can weaken one.

The page's function has no Pillow, so this module must not import writer or slides. What they generate, the rules and
the form of the answer, is kept as files in agent/locked. After a change there: `writer.save_locked()`.
"""

from pathlib import Path

from .research import MAX_TEXT, visible

PARTS = ("instructions", "patterns", "voice")
MAX_PART = MAX_TEXT
_HERE = Path(__file__).parent
_SKILL = _HERE / "agent/skills/write-post"
_DEFAULTS = {
    "instructions": _SKILL / "instructions.md", "patterns": _SKILL / "patterns.md", "voice": _HERE / "voice.md"}
LOCKED = _HERE / "agent/locked"

# Sent as the wish of a redraft to try a new prompt. A redraft otherwise keeps all that it can of the old post.
TRY_IT = "Write this post again from the start with the current writing prompt. Keep the topic and the facts."


def own_words(instructions):
    """What the owner typed as the wish for a redraft. It counts as the owner's word in the claim check, so our own
    sentence must not: with it, any "I tested this" would look as if the owner had said something about it."""
    return "" if instructions == TRY_IT else instructions


def _read(path):
    return path.read_text(encoding="utf-8").strip()


def defaults():
    """{part: text} as they come with the program."""
    return {name: _read(path) for name, path in _DEFAULTS.items()}


def in_use(saved):
    """{part: text} for the next post: what the owner saved, and the default for each part that is ""."""
    return {name: (saved.get(name) or "").strip() or text for name, text in defaults().items()}


def to_save(parts):
    """The owner's parts as they are stored: "" for one that is the default, so that a better default still arrives.
    Raises ValueError with a sentence for the page."""
    kept, usual = {}, defaults()
    for name in PARTS:
        text = parts.get(name)
        if not isinstance(text, str):
            raise ValueError(f'The part "{name}" is missing.')
        text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
        if len(text) > MAX_PART:
            raise ValueError(f'The part "{name}" has {len(text):,} characters. At most {MAX_PART:,} fit.')
        text = visible(text).strip()  # pasted text can hide characters that only the model would see
        kept[name] = "" if text == usual[name] else text
    return kept


def locked():
    """[{name, title, why, text}]: what the owner can read but not change."""
    skill = _read(_SKILL / "SKILL.md").split("\n---\n", 1)[1].strip()  # without the settings for Claude Code
    return [
        {"name": "SKILL.md", "title": "How Claude works", "text": skill,
         "why": "It keeps web pages from giving Claude orders, and asks for the quotes that the fact check needs."},
        {"name": "rules.md", "title": "Facts, limits, slides and worlds", "text": _read(LOCKED / "rules.md"),
         "why": "The limits of LinkedIn, of the drawings and of the fact check. The program checks them too."},
        {"name": "answer.md", "title": "The form of the answer", "text": _read(LOCKED / "answer.md"),
         "why": "The program can only read an answer in this form."},
    ]
