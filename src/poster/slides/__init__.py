"""The slides of a post: what they may contain, whether they are right, and their pictures.

A story is a list of slides that say nothing about how they look. A world (worlds/<name>.py) draws them.
The model fills SLIDE_SCHEMA; guide() is the text that explains it, made from the same limits check() uses.

    problems = check(slides)                                    # [] when they can be drawn
    world = choose_world(answer["worlds"], recent)
    pngs = render(slides, sources, world, objects, seed=draft_id)
    document = pdf(pngs, title)
"""

import importlib
import io
import pkgutil
import re
import sys

from PIL import Image

from . import kit, worlds as _worlds

MIN_SLIDES, MAX_SLIDES = 5, 8
MAX_WHOLE = 100  # `part` draws every unit, so a larger whole must be given as a percentage
MAX_WORLDS = 3

# For each kind: what it is for, and its fields. Text fields: (least, most) characters. items: (fewest, most, fields).
KINDS = {
    "question": {
        "use": "Opens the story with a question the reader already knows.",
        "title": (1, 70), "note": (0, 90)},
    "answer": {
        "use": "The familiar answer, as people say it. note: the doubt that makes them swipe.",
        "title": (1, 60), "note": (0, 90)},
    "amounts": {
        "use": "2 to 5 values of the same kind, drawn to scale. measure: what the values are. note: a total or a limit.",
        "title": (1, 60), "measure": (1, 60), "note": (0, 90),
        "items": (2, 5, {"label": (1, 18), "value": (1, 12), "detail": (0, 24)})},
    "part": {
        "use": f'X of Y things, every one of them drawn. First item: value such as "13 of 40" (at most {MAX_WHOLE}) or '
               '"71.5%", and label = what is true of that part ("stay in view"). Optional second item: only a label, '
               'what is true of the rest.',
        "title": (1, 60), "note": (0, 90), "items": (1, 2, {"label": (1, 40), "value": (0, 12)})},
    "before_after": {
        "use": "The same thing measured twice, drawn to scale. items: before, then after. measure: what the values are.",
        "title": (1, 60), "measure": (0, 60), "note": (0, 90),
        "items": (2, 2, {"label": (1, 14), "value": (1, 12), "detail": (0, 28)})},
    "steps": {
        "use": "What to do. label: one or two words, starting with a verb. detail: how.",
        "title": (1, 60), "items": (2, 3, {"label": (1, 16), "detail": (1, 75)})},
    "statement": {
        "use": "One sentence that turns the story, such as the reason. note: the support for it.",
        "title": (1, 90), "note": (0, 120)},
    "takeaway": {
        "use": "The last slide: the line to remember. note: a real question to the reader. Sources are added by the program.",
        "title": (1, 60), "note": (0, 90)},
}
_STR = {"type": "string"}


def _object(**properties):
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


# One slide. Every field is always there; the ones a kind does not use stay "" or [].
SLIDE_SCHEMA = _object(
    kind={"type": "string", "enum": list(KINDS)},
    title=_STR, measure=_STR, note=_STR,
    items={"type": "array", "items": _object(label=_STR, value=_STR, detail=_STR)},
)


def _load():
    found = {}
    for module in sorted(pkgutil.iter_modules(_worlds.__path__), key=lambda m: m.name):
        if not module.name.startswith("_"):
            found[module.name] = importlib.import_module(f"{_worlds.__name__}.{module.name}")
    return found


_MODULES = _load()
# {name: {"fits": str, "avoid": str, "objects": {name: the words it stands for}}}
WORLDS = {name: {"fits": m.FITS, "avoid": m.AVOID, "objects": m.OBJECTS} for name, m in _MODULES.items()}
SAFE_WORLD = "toolbox"


def guide():
    """The rules for slides and worlds, for the prompt of whoever writes the story."""
    lines = [f"{MIN_SLIDES} to {MAX_SLIDES} slides. The last one is a takeaway, and there is only one. "
             "At least one is amounts, part, before_after or steps.",
             "Each slide must make sense without the post. One idea a slide, few words, and a reason to swipe.",
             'Fields a kind does not use stay "" or []. Limits are in characters; shorter is better. No emoji.', ""]
    for kind, rule in KINDS.items():
        lines.append(f"- {kind}: {rule['use']}")
        parts = [f"{f} {'' if rule[f][0] else 'optional, '}max {rule[f][1]}" for f in ("title", "measure", "note") if f in rule]
        if "items" in rule:
            few, many, fields = rule["items"]
            inner = ", ".join(f"{f} {'' if low else 'optional, '}max {high}" for f, (low, high) in fields.items())
            parts.append(f"{few if few == many else f'{few} to {many}'} items ({inner})")
        lines.append(f"  Fields: {'; '.join(parts)}.")
    lines += ["", 'value: one number with its unit, such as "274.8 sec", "26K", "$1.50" or "49%". Never a range or words. All '
              "values on a slide have the same unit. The drawing is made to scale from it.",
              "Write a number exactly as the source writes it.", "",
              f"worlds: 1 to {MAX_WORLDS} names of settings the slides can be drawn in, best fit first. Give at least 2 whenever 2 "
              "fit, so that posts in a row can look different. objects: up to 6 names from the list of the first one, for things "
              "the story is about; or []. The program also finds objects from your words, so name things that can be pictured."]
    for name, world in WORLDS.items():
        lines += [f"- {name}: fits {world['fits']} Avoid for {world['avoid']}", f"  objects: {', '.join(world['objects'])}"]
    return "\n".join(lines)


def _text(value):
    return " ".join(str(value or "").split())


def _items(slide):
    return [i for i in slide.get("items") or [] if any(_text(i.get(f)) for f in ("label", "value", "detail"))]


def check(slides):
    """Readable problems, for the model or the page. An empty list means that the slides can be drawn."""
    problems = []
    if not MIN_SLIDES <= len(slides) <= MAX_SLIDES:
        problems.append(f"There are {len(slides)} slides; use {MIN_SLIDES} to {MAX_SLIDES}.")
    kinds = [s.get("kind") for s in slides]
    if kinds.count("takeaway") != 1 or kinds[-1:] != ["takeaway"]:
        problems.append("The last slide, and only the last, must be a takeaway.")
    for n, slide in enumerate(slides, 1):
        rule = KINDS.get(slide.get("kind"))
        if not rule:
            problems.append(f"Slide {n}: unknown kind {_text(slide.get('kind'))[:20]!r}.")
            continue
        where = f"Slide {n} ({slide['kind']})"
        for field in ("title", "measure", "note"):
            problems += _length(where, field, slide.get(field), rule.get(field, (0, 0)))
        few, many, fields = rule.get("items", (0, 0, {}))
        items = _items(slide)
        if not few <= len(items) <= many:
            problems.append(f"{where}: {len(items)} items; use {few if few == many else f'{few} to {many}'}.")
        for i, item in enumerate(items, 1):
            for field in ("label", "value", "detail"):
                problems += _length(f"{where}, item {i}", field, item.get(field), fields.get(field, (0, 0)))
        if fields.get("value", (0, 0))[0]:
            problems += _check_values(where, items)
        if slide["kind"] == "part" and items:
            value = _text(items[0].get("value"))
            _, whole = kit.share(value) or (0, 0)
            if not 2 <= whole <= MAX_WHOLE:
                problems.append(f'{where}: the first value is {value!r}; write "13 of 40", with at most {MAX_WHOLE}, or "71.5%".')
    return problems


def _length(where, field, value, limits):
    size, (least, most) = len(_text(value)), limits
    if bad := kit.lost(value):
        names = ", ".join(c if c.isprintable() else f"U+{ord(c):04X}" for c in bad[:6])
        return [f"{where}: {field} has characters that cannot be drawn: {names}."]
    if size and not most:
        return [f"{where}: {field} is not used by this kind; leave it empty."]
    if size < least:
        return [f"{where}: {field} is missing."]
    return [f"{where}: {field} has {size} characters; the limit is {most}."] if size > most else []


def _check_values(where, items):
    parsed = [kit.quantity(_text(i.get("value"))) for i in items]
    bad = [_text(i.get("value")) for i, p in zip(items, parsed) if p is None]
    if bad:
        return [f"{where}: {v!r} is not one number with a unit." for v in bad if v]
    if len({unit for _, unit in parsed}) > 1:
        return [f"{where}: the values have different units ({', '.join(_text(i['value']) for i in items)})."]
    return [] if any(n for n, _ in parsed) else [f"{where}: every value is 0, so there is nothing to draw."]


def slide_lines(slide):
    """What the slide says, as lines that each make sense alone, to be checked against the sources."""
    kind, title, measure, note = (_text(slide.get(f)) for f in ("kind", "title", "measure", "note"))
    lines = [title]
    for n, item in enumerate(_items(slide)):
        label, value, detail = (_text(item.get(f)) for f in ("label", "value", "detail"))
        if kind == "part":
            lines.append(f"{value} {label}" if n == 0 else f"The rest: {label}")
        elif kind == "steps":
            lines.append(f"{label}: {detail}")
        else:
            lines.append(f"{label}: {value}" + (f" ({measure})" if measure else "") + (f", {detail}" if detail else ""))
    return [line for line in [*lines, note] if line]


def choose_world(wanted, recent=()):
    """The first wanted world that the last 2 posts did not use, else the one used longest ago, else the safe one.

    wanted: names, best first. recent: worlds of the last posts, newest first.
    """
    known, last = [name for name in wanted if name in WORLDS], list(recent)[:2]
    fresh = [name for name in known if name not in last]
    if fresh:
        return fresh[0]
    return max(known, key=last.index) if known else SAFE_WORLD


def _forget():
    """Empty every cache of the worlds. They hold large pictures that are only useful within one story, and a warm
    Lambda would keep them until it runs out of memory."""
    for name, module in list(sys.modules.items()):
        if name.startswith(_worlds.__name__ + "."):
            for thing in vars(module).values():
                if hasattr(thing, "cache_clear"):
                    thing.cache_clear()


def _pages(slides, sources, world, objects, seed, audit):
    module = _MODULES[world]
    props = kit.Props(module, slides, " ".join(line for s in slides for line in slide_lines(s)), objects, seed)
    turn = {}
    for n, slide in enumerate(slides):
        page = kit.Page(slide, n, [s["kind"] for s in slides], sources, props, seed, audit)
        choices = module.DRAW[slide["kind"]]
        # Another composition each time a kind returns, and another start for each post
        turn[slide["kind"]] = turn.get(slide["kind"], kit.number(seed, slide["kind"])) + 1
        module.ground(page)
        choices[turn[slide["kind"]] % len(choices)](page)
        page.footer(module.FOOT_INK)
        yield page


def render(slides, sources, world, objects=(), seed=""):
    """One PNG for each slide, 1080 x 1350. The same arguments always give the same pixels.

    slides: must pass check(). sources: [{"title", "url"}], most important first. The slides show only the names of the sites,
    never a title: the owner of a page decides what its title says.
    objects: names from the world's list; unknown ones are ignored.
    """
    out = []
    try:
        for page in _pages(slides, sources, world, objects, seed, False):
            data = io.BytesIO()
            page.image().save(data, "PNG", optimize=True)
            out.append(data.getvalue())
    finally:
        _forget()
    return out


def audit(slides, sources, world, objects=(), seed="", cut_ok=False):
    """Problems measured in the finished pictures: contrast, overlap, clipping, scale, colour-blindness. For the tests.

    cut_ok: allow text to end in an ellipsis, for content beyond the limits of check().
    """
    try:
        return [f"{world} {page.n + 1} {page.kind}: {problem}"
                for page in _pages(slides, sources, world, objects, seed, True) for problem in page.problems(cut_ok)]
    finally:
        _forget()


def pdf(pngs, title):
    """All slides as one PDF, for a LinkedIn document post."""
    pages = [Image.open(io.BytesIO(png)).convert("RGB") for png in pngs]
    out = io.BytesIO()
    pages[0].save(out, "PDF", save_all=True, append_images=pages[1:], resolution=150, title=re.sub(r"\s+", " ", title).strip(),
                  quality=92, subsampling=0)
    return out.getvalue()
