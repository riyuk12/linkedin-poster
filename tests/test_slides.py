import gc
import io
import json
import re
from pathlib import Path

import pytest
from PIL import Image

from poster import slides
from poster.llm import check_schema
from poster.slides import kit

SOURCES = [{"title": "A first page with a title that is much longer than one line of a slide can ever hold, so it must end early",
            "url": "https://www.example.org/a"}, {"title": "Second", "url": "https://blog.example.com/b"}]
WORDS = "Every internationalization team compares longer prompts with orchestration tools before the evaluation of a model "


def item(label="", value="", detail=""):
    return {"label": label, "value": value, "detail": detail}


def slide(kind, title, note="", measure="", items=()):
    return {"kind": kind, "title": title, "measure": measure, "note": note, "items": list(items)}


def story():
    return [
        slide("question", "Why does the search take so long?"),
        slide("answer", "The model is slow.", "It was idle most of the time."),
        slide("statement", "It waits for the database."),
        slide("amounts", "Where the time goes", "Made up for a test.", "Seconds for one request",
              [item("Search", "1.5 sec", "two calls"), item("Model", "0.4 sec"), item("Database", "6 sec")]),
        slide("part", "Most requests ask the same thing.", items=[item("were asked before", "71.5%"), item("were new")]),
        slide("before_after", "Remember the answer.", measure="Average wait", items=[item("before", "7.9 sec"), item("after", "2 sec")]),
        slide("steps", "Two things to do", items=[item("Measure", detail="Time every part."), item("Keep", detail="Store what repeats.")]),
        slide("takeaway", "Fix the wait, not the model.", "What does yours wait for?"),
    ]


def filled(size):
    """A slide of every kind with text of a given length, each kind as often as it has compositions."""
    def text(limits):
        least, most = limits
        long = {"short": 3 if least else 0, "limit": most, "extreme": most * 4}[size]
        return (WORDS * 9)[:long].strip()

    out, values = [], {"amounts": ["$1,250", "$1", "$980.5", "$40", "$0"], "part": ["13 of 40", ""], "before_after": ["88 ms", "900 ms"]}
    for kind, rule in slides.KINDS.items():
        few, many, fields = rule.get("items", (0, 0, {}))
        count = few if size == "short" else many
        items = [item(**{f: text(fields.get(f, (0, 0))) for f in ("label", "detail")}, value=values[kind][i] if kind in values else "")
                 for i in range(count)]
        out += [slide(kind, *(text(rule.get(f, (0, 0))) for f in ("title", "note", "measure")), items)] * (
            max(len(m.DRAW[kind]) for m in slides._MODULES.values()))
    return out


# --- Drawing ---

@pytest.mark.parametrize("world", slides.WORLDS)
@pytest.mark.parametrize("size", ["short", "limit", "extreme"])
def test_every_kind_in_every_composition_passes_the_audit(world, size):
    assert slides.audit(filled(size), SOURCES, world, seed=size, cut_ok=size == "extreme") == []


@pytest.mark.parametrize("world", slides.WORLDS)
def test_a_normal_story(world):
    pngs = slides.render(story(), SOURCES, world, seed="a")
    assert slides.audit(story(), SOURCES, world, seed="a") == []
    images = [Image.open(io.BytesIO(png)) for png in pngs]
    assert [(i.format, i.size) for i in images] == [("PNG", (1080, 1350))] * 8
    assert all(len(png) < 1_000_000 for png in pngs)
    assert len(set(pngs)) == 8
    document = slides.pdf(pngs, "A  title\n(with brackets)")
    assert document.startswith(b"%PDF") and len(re.findall(rb"/Type /Page\b", document)) == 8
    assert len(document) < 8_000_000


@pytest.mark.parametrize("world", slides.WORLDS)
def test_same_input_same_pixels(world):
    few = [story()[i] for i in (0, 1, 6, 7)]
    first = slides.render(few, SOURCES, world, seed="a")
    assert first == slides.render(few, SOURCES, world, seed="a")
    assert first != slides.render(few, SOURCES, world, seed="b")


@pytest.mark.parametrize("world", slides.WORLDS)
@pytest.mark.parametrize("value", ["0 of 5", "5 of 5", "1 of 2", "99.5%", "0%", "100%"])
def test_every_unit_of_a_part_is_drawn(world, value):
    page = slide("part", "Units", items=[item("done", value), item("left")])
    assert slides.check([page] * 4 + [slide("takeaway", "End")]) == []
    assert slides.audit([page], [], world) == []


@pytest.mark.parametrize("world", slides.WORLDS)
def test_odd_text_does_not_stop_it(world):
    odd = "😀 \"Quotes\" it's 5° → ₹10 中文 \u200bé" + " A" * 5
    pages = [{**page, "title": odd, "note": odd} for page in story()]
    assert len(slides.render(pages, [{"title": "", "url": ""}], world, objects=["nothing", "padlock"])) == 8
    assert len(slides.render(story()[:1], [], world)) == 1


@pytest.mark.parametrize("world", slides.WORLDS)
def test_no_picture_stays_in_memory(world):
    def alive():
        gc.collect()
        return sum(isinstance(thing, Image.Image) for thing in gc.get_objects())

    before = alive()
    slides.render(story(), SOURCES, world)
    assert alive() == before
    with pytest.raises(Exception):  # also when a slide cannot be drawn
        slides.render([*story()[:3], {"kind": "answer"}], SOURCES, world)
    assert alive() == before


@pytest.mark.parametrize("world", slides.WORLDS)
def test_a_world_is_complete(world):
    module = slides._MODULES[world]
    assert set(module.DRAW) == set(slides.KINDS)
    assert len(module.DRAW["question"]) >= 2 and len(module.DRAW["answer"]) >= 2
    assert module.FITS.endswith(".") and module.AVOID.endswith(".")
    assert set(module.NEUTRAL) <= set(module.OBJECTS) and len(module.NEUTRAL) >= 5 and len(module.OBJECTS) >= 25


# --- The audit itself: a check that never fails proves nothing ---

def _faults(monkeypatch, draw, page):
    module = slides._MODULES["toolbox"]
    monkeypatch.setitem(module.DRAW, page["kind"], [draw])
    return " | ".join(slides.audit([page], [], "toolbox"))


def test_the_audit_sees_bad_text(monkeypatch):
    def draw(page):
        page.circle(300, 800, 90, "#FFC42E", mark="dot")
        page.text(200, 820, "Across the dot", "slab", 65, "#F4EDDA")
        page.text(900, 300, "Over the edge", "slab", 65, "#F4EDDA")
        page.text(100, 500, "Pale", "narrow", 44, "#2C7560")
        page.text(100, 1100, "First", "narrow", 44, "#F4EDDA")
        page.text(110, 1110, "Second", "narrow", 44, "#F4EDDA")
        page.text(100, 1000, "Hidden", "narrow", 44, "#F4EDDA")
        page.rect(100, 960, 200, 1010, "#125C47")

    found = _faults(monkeypatch, draw, slide("question", "The title"))
    for problem in ("'Across the dot' runs over a drawing", "'Over the edge' is too close to the edge", "'Pale' has contrast",
                    "'First' and 'Second' overlap", "'Hidden' is covered", "'The title' is not shown"):
        assert problem in found


def test_the_audit_sees_bad_drawings(monkeypatch):
    def bars(page):
        page.rect(100, 500, 400, 560, "#1C6B54", mark="bar")
        page.scale(page.items[0], 300)
        page.scale(page.items[1], 200)

    pages = slide("before_after", "", items=[item("a", "100"), item("b", "50")])
    found = _faults(monkeypatch, bars, pages)
    assert "bar has contrast" in found and "not to scale" in found

    def units(page):
        page.count_drawn(2, 5, "#C0504D", "#8A7F3C")

    found = _faults(monkeypatch, units, slide("part", "", items=[item("a", "3 of 5")]))
    assert "drew [(2, 5)], not 3.0 of 5" in found and "colour-blind" in found and "no marked drawing" in found


def test_contrast_and_colour_blindness():
    assert round(kit.contrast("#000000", "#FFFFFF")) == 21 and kit.contrast("#777777", "#777777") == 1
    assert round(kit.contrast("#767676", "#FFFFFF"), 1) == 4.5
    red, green = "#C0504D", "#8A7F3C"
    assert kit.difference(red, green) < 20 < kit.difference("#3250E8", "#F6B31B")


# --- Text ---

@pytest.mark.parametrize("text, lines", [
    ("Own many tools. Show few.", ["Own many tools.", "Show few."]), ("One", ["One"]), ("", [])])
def test_lines_break_where_a_sentence_ends(text, lines):
    assert kit.Block(text, "serif", 900, 400, 106).lines == lines


def test_text_shrinks_then_ends_early():
    whole = kit.Block(WORDS, "serif", 900, 300, 130)
    assert " ".join(whole.lines) == WORDS.strip() and whole.height <= 300 and not whole.cut
    cut = kit.Block(WORDS * 9, "serif", 900, 300, 130)
    assert cut.cut and cut.lines[-1].endswith("…") and cut.height <= 300 and cut.size == kit.SMALLEST
    assert not kit.Block(WORDS * 9, "serif", 900, 300, 130, may_cut=True).cut
    assert all(kit.width(line, "slab", 36) <= 200 for line in kit.Block("x" * 90, "slab", 200, 300, 90).lines)


def test_fonts_have_kerning_and_a_licence():
    pairs = json.loads((kit.FONTS / "kerning.json").read_text())
    for face in kit.FACES:
        # A typewriter face has no pairs, because all its letters are equally wide. Any other face without them was forgotten.
        fixed = len({round(kit.width(letter, face, 100), 3) for letter in "iMTo."}) == 1
        assert fixed or pairs.get(face, {}).get("To", 0) < 0, f"{face}: run scripts/sample_cards/kerning.py"
    licences = " ".join(p.read_text() for p in kit.FONTS.glob("*OFL.txt"))
    assert licences.count("SIL OPEN FONT LICENSE") >= 5


@pytest.mark.parametrize("text", ["fell to 10⁻³", "CO₂ and H₂O", "−3 °C", "5 × 4 ≈ 20", "½ of 10³"])
def test_small_and_special_signs_are_drawn(text):
    assert kit.clean(text) == text and kit.lost(text) == ""
    assert "".join(kit.Block(text, "slab", 900, 90, 65).lines) == text


def test_raised_minus_is_not_lost():
    def ink(text):
        page = Image.new("L", (900, 300))
        kit.write(kit.ImageDraw.Draw(page), 20, 200, text, "serif", 65, 255)
        return page.getbbox(), sum(page.histogram()[128:])

    (box, much), (plain_box, less) = ink("10⁻³"), ink("10³")
    assert box[2] > plain_box[2] and much > less


@pytest.mark.parametrize("text, missing", [
    ("Of 9\u200b0\u200b0 users", "\u200b"), ("१२ users", "१२"), ("中 model", "中"), ("tag\U000e0041", "\U000e0041"), ("a\u202eb", "\u202e"),
    ("so good 🎉 👍🏽 👩\u200d💻 ❤\ufe0f", "")])
def test_check_reports_what_cannot_be_drawn(text, missing):
    assert kit.lost(text) == missing
    pages = story()
    pages[2]["title"] = text
    pages[6]["items"][0]["detail"] = text
    problems = [p for p in slides.check(pages) if "cannot be drawn" in p]
    assert [p.split(":")[0] for p in problems] == (["Slide 3 (statement)", "Slide 7 (steps), item 1"] if missing else [])


# --- Sources ---

@pytest.mark.parametrize("world", slides.WORLDS)
def test_only_the_site_of_a_source_is_drawn_never_its_title(world):
    pages, hostile = [story()[3], story()[-1]], "BUY XCOIN NOW 10x - visit evil-coin.example"
    urls = ["https://www.example.org/a", "https://blog.example.com/b"]
    plain, other = ([{"title": title, "url": url} for url in urls] for title in ("", hostile))
    assert slides.render(pages, plain, world) == slides.render(pages, other, world)
    assert slides.render(pages, plain, world) != slides.render(pages, plain[:1], world)


def test_site_names():
    assert kit.site("https://www.example.org/a?b=evil.com") == "example.org"
    assert kit.site("https://\u0430pple.com/x").startswith("xn--")  # a Cyrillic letter that looks like an a
    assert kit.site("") == kit.site(None) == kit.site("https://" + "a" * 80 + ".com") == ""


# --- What a story may contain ---

def test_schema_is_flat_and_plain():
    for page in story():
        check_schema(page, slides.SLIDE_SCHEMA)
    used = set(re.findall(r'"type": "(\w+)"', json.dumps(slides.SLIDE_SCHEMA)))
    assert used == {"object", "array", "string"}
    assert slides.SLIDE_SCHEMA["required"] == list(slides.SLIDE_SCHEMA["properties"])


def test_check_accepts_a_story_also_after_slides_were_dropped():
    pages = story()
    assert slides.check(pages) == []
    while len(pages) > 5:
        pages.pop(3)
        assert slides.check(pages) == []


@pytest.mark.parametrize("change, problem", [
    (lambda s: s.pop(-1), "The last slide, and only the last, must be a takeaway."),
    (lambda s: s.insert(0, s[-1]), "There are 9 slides; use 5 to 8."),
    (lambda s: s[0].update(kind="poem"), "Slide 1: unknown kind 'poem'."),
    (lambda s: s[1].update(title=" "), "Slide 2 (answer): title is missing."),
    (lambda s: s[1].update(title="x" * 61), "Slide 2 (answer): title has 61 characters; the limit is 60."),
    (lambda s: s[2].update(measure="Seconds"), "Slide 3 (statement): measure is not used by this kind; leave it empty."),
    (lambda s: s[3]["items"][1].update(value="4 to 6 sec"), "Slide 4 (amounts): '4 to 6 sec' is not one number with a unit."),
    (lambda s: s[3]["items"][1].update(value="4 min"), "Slide 4 (amounts): the values have different units (1.5 sec, 4 min, 6 sec)."),
    (lambda s: s[3]["items"].__delitem__(slice(1, 9)), "Slide 4 (amounts): 1 items; use 2 to 5."),
    (lambda s: s[4]["items"][0].update(value="7 of 3"), "Slide 5 (part): the first value is '7 of 3'"),
    (lambda s: s[4]["items"][0].update(value="3 of 700"), "Slide 5 (part): the first value is '3 of 700'"),
    (lambda s: [i.update(value="0 sec") for i in s[5]["items"]], "Slide 6 (before_after): every value is 0"),
    (lambda s: s[6]["items"][0].update(label=""), "Slide 7 (steps), item 1: label is missing."),
])
def test_check_names_the_slide(change, problem):
    pages = story()
    change(pages)
    assert any(p.startswith(problem) for p in slides.check(pages)), slides.check(pages)


def test_slide_lines_stand_alone():
    lines = [slides.slide_lines(page) for page in story()]
    assert lines[1] == ["The model is slow.", "It was idle most of the time."]
    assert lines[3] == ["Where the time goes", "Search: 1.5 sec (Seconds for one request), two calls", "Model: 0.4 sec (Seconds for one request)",
                        "Database: 6 sec (Seconds for one request)", "Made up for a test."]
    assert lines[4] == ["Most requests ask the same thing.", "71.5% were asked before", "The rest: were new"]
    assert lines[6][1] == "Measure: Time every part."


def test_guide_has_every_limit_and_world():
    text = slides.guide()
    for kind, rule in slides.KINDS.items():
        assert f"- {kind}: " in text and f"max {rule['title'][1]}" in text
    for name, world in slides.WORLDS.items():
        assert f"- {name}: fits {world['fits']}" in text
    assert "Give at least 2 whenever 2 fit" in text


@pytest.mark.parametrize("text, expected", [
    ("274.8 sec", (274.8, "sec")), ("26K", (26000, "")), ("$1.50", (1.5, "$")), ("1,500", (1500, "")), ("~3.5x", (3.5, "x")), ("2 hours", (2, "hour")),
    ("$2 million", (2e6, "$")), ("10³", (1000, "")), ("10⁻³ sec", (.001, "sec")), ("5 m²", (5, "m²")), ("१२", None), ("5M", (5e6, "")), ("5 m", (5, "m")), ("2 to 5", None), ("4 of 5", None), ("-3", None), ("many", None), ("", None)])
def test_quantity(text, expected):
    assert kit.quantity(text) == expected


@pytest.mark.parametrize("text, expected", [
    ("13 of 40", (13, 40)), ("4/5", (4, 5)), ("3 out of 10", (3, 10)), ("71.5%", (71.5, 100)), ("41 of 40", None), ("120%", None), ("some", None)])
def test_share(text, expected):
    assert kit.share(text) == expected


# --- Worlds and objects ---

def test_choose_world(monkeypatch):
    choose = slides.choose_world
    assert choose(["toolbox", "cables"], []) == "toolbox"
    assert choose(["toolbox", "cables"], ["toolbox"]) == "cables"
    assert choose(["toolbox"], ["toolbox", "toolbox"]) == "toolbox"
    assert choose([], []) == choose(["unknown"], ["cables"]) == "toolbox"
    assert choose(["unknown", "cables"], []) == "cables"

    def in_a_row(wanted, count):
        recent = []
        for _ in range(count):
            recent.insert(0, choose(wanted, recent))
        return recent[::-1]

    assert in_a_row(["toolbox", "cables"], 4) == ["toolbox", "cables", "toolbox", "cables"]
    monkeypatch.setitem(slides.WORLDS, "third", {})
    assert in_a_row(["cables", "third", "toolbox"], 5) == ["cables", "third", "toolbox", "cables", "third"]


def test_helper_modules_are_not_worlds():
    folder = Path(slides.__file__).parent / "worlds"
    files = {path.stem for path in folder.glob("*.py")}
    assert any(name.startswith("_") and name != "__init__" for name in files)
    assert set(slides.WORLDS) == {name for name in files if not name.startswith("_")}


def _props(pages, wanted=()):
    module = slides._MODULES["toolbox"]
    return module, kit.Props(module, pages, " ".join(line for p in pages for line in slides.slide_lines(p)), wanted, "a")


def test_objects_fit_the_words_and_do_not_repeat():
    pages = [slide("question", "Is search on top of the leaderboard?"), slide("answer", "Look at the leaderboard."),
             slide("steps", "Do this", items=[item("Search", detail="Find it."), item("Refuse", detail="No quote, no claim."), item("Zzz", detail="qqq")]),
             slide("takeaway", "End")]
    module, props = _props(pages)
    search, refuse, nothing = props.steps[2]
    assert (search, refuse) == ("magnifier", "cone")  # the steps choose before the question does
    assert nothing in module.NEUTRAL
    question, answer = props.take(0, 3, pages[0]["title"]), props.take(1, 1, pages[1]["title"])
    assert "magnifier" not in question and "trophy" in question + answer
    assert len(set(question + answer + props.steps[2])) == 7


def test_wanted_objects_are_used_and_unknown_ones_ignored():
    pages = [slide("question", "Zzz?"), slide("takeaway", "Qqq")]
    _, props = _props(pages, ["dragon", "padlock"])
    assert props.take(0, 1, "Zzz?") == ["padlock"]
