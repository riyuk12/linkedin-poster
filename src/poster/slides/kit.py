"""What every world shares: the page, text that always fits, shapes, colour checks. Pillow only.

Coordinates are slide pixels, 1080 x 1350, x to the right and y down. A world is a file worlds/<name>.py with

    FITS, AVOID   one sentence each, ending in a full stop: the stories it suits, and those it does not
    OBJECTS       {name: "the words it stands for"}, for example {"padlock": "security private access permission"}
    NEUTRAL       names of objects that are right for any subject; used when no object fits the words
    FOOT_INK      colour of the footer; the page draws it below FOOT, so keep that strip plain
    ground(page)  paints the background
    DRAW          {kind: [draw(page), ...]} for every kind; 2 or more for question and answer

A draw function reads page.title, .note, .measure, .items, .sources and draws. It never invents words or numbers.
Meaningful shapes are drawn with mark="what it is", so that audit() can measure them; data also calls page.scale()
or page.count(). Then `poster.slides.audit(...)` tells what is wrong with the result.
"""

import json
import math
import random
import re
import unicodedata
import zlib
from collections import namedtuple
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image, ImageChops, ImageColor, ImageDraw, ImageFilter, ImageFont

W, H = 1080, 1350
S = 3  # everything is drawn three times larger and scaled down, for clean edges
M = 72  # side margin for text
TOP = 84  # where text starts
FOOT = 1264  # the strip below belongs to the footer
INNER = W - 2 * M

# The type sizes all worlds use. On a phone the slide is about 390 wide, so 40 here is 14 there.
SIZES = (160, 144, 130, 118, 106, 96, 87, 79, 72, 65, 59, 54, 49, 44, 40, 36)
SMALLEST = 36
MOST_SOURCES = 6  # named on the last slide
FOOT_SIZE = 28
LARGE = 65  # from here on, text needs a contrast of 3 instead of 4.5

FONTS = Path(__file__).resolve().parent.parent / "fonts"
# A world may add its own: kit.FACES["name"] = (file, axes), then run scripts/sample_cards/kerning.py.
FACES = {
    "slab": ("Besley.ttf", {"wght": 800}),
    "slab-soft": ("Besley.ttf", {"wght": 600}),
    "narrow": ("BarlowSemiCondensed-SemiBold.ttf", {}),
    "narrow-bold": ("BarlowSemiCondensed-Bold.ttf", {}),
    "serif": ("Newsreader.ttf", {"wght": 480, "opsz": 72}),
    "serif-text": ("Newsreader.ttf", {"wght": 480, "opsz": 24}),
    "sans": ("InstrumentSans.ttf", {"wdth": 100, "wght": 500}),
    "sans-bold": ("InstrumentSans.ttf", {"wdth": 100, "wght": 650}),
}
_SPARE = ("sans-bold", "narrow-bold")  # tried in turn for a character that a face does not have
_AXES = {"Weight": "wght", "Width": "wdth", "Optical Size": "opsz"}


# --- Numbers and words ---

_NUMBER = re.compile(r"(?P<sign>[~≈<>+$€£₹¥]*)\s*(?P<n>\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?|\.\d+)(?P<power>[⁺⁻]?[⁰¹²³⁴⁵⁶⁷⁸⁹]+)?"
                     r"\s*(?P<unit>\D*)", re.A)
_UP = str.maketrans("⁺⁻⁰¹²³⁴⁵⁶⁷⁸⁹", "+-0123456789")
_TIMES = {"k": 1e3, "thousand": 1e3, "m": 1e6, "million": 1e6, "mn": 1e6, "b": 1e9, "bn": 1e9, "billion": 1e9, "t": 1e12, "trillion": 1e12}


def quantity(text):
    """(number, unit) of a shown value such as "274.8 sec", "26K" or "$1.50"; None when it is not one number."""
    match = _NUMBER.fullmatch(text.strip())
    if not match:
        return None
    number, unit = float(match["n"].replace(",", "")), match["unit"].strip()
    if match["power"]:
        number **= max(-30, min(30, int(match["power"].translate(_UP))))
    first = re.match(r"[A-Za-z]+", unit)
    # "5 m" may be metres or minutes, but "5M" is five million
    if first and first[0].lower() in _TIMES and first[0] not in ("m", "b", "t"):
        number *= _TIMES[first[0].lower()]
        unit = unit[first.end():].strip()
    unit = unit.lower().rstrip(".")
    if len(unit) > 3 and unit.endswith("s"):
        unit = unit[:-1]
    return number, "".join(c for c in match["sign"] if c in "$€£₹¥") + unit


def share(text):
    """(part, whole) of "13 of 40", "13 out of 40", "13/40" or "71.5%"; None for anything else."""
    text = text.strip()
    if match := re.fullmatch(r"(\d+(?:\.\d+)?)\s*(?:%|percent)", text):
        part, whole = float(match[1]), 100
    elif match := re.fullmatch(r"(\d+)\s*(?:of|out of|in|/)\s*(\d+)", text):
        part, whole = float(match[1]), int(match[2])
    else:
        return None
    return (part, whole) if part <= whole else None


def number(*seed):
    """A steady whole number for any values. Python's own hash() changes on every start."""
    return zlib.crc32("\x1f".join(map(str, seed)).encode())


def named(text, objects):
    """Names of the objects whose words appear in the text, in the order they appear."""
    words = re.findall(r"[a-z0-9]+", text.lower())
    found = {}
    for name, stands_for in objects.items():
        keys = stands_for.split()
        for i, word in enumerate(words):
            # a longer key also matches its other forms: "secur" finds "security" and "secure"
            if any(word == key or (len(key) > 3 and word.startswith(key)) for key in keys):
                found[name] = i
                break
    return sorted(found, key=found.get)


def site(url):
    """The host name in plain letters: a name with foreign letters that look like another site shows as xn--..."""
    try:
        return re.sub(r"^www\.", "", (urlsplit(url or "").hostname or "").encode("idna").decode())
    except ValueError:
        return ""


# --- Colour ---

def rgb(colour):
    return ImageColor.getrgb(colour)[:3] if isinstance(colour, str) else tuple(colour)[:3]


def _linear(colour):
    return [c / 12.92 if c <= .04045 else ((c + .055) / 1.055) ** 2.4 for c in (v / 255 for v in rgb(colour))]


def contrast(a, b):
    """WCAG contrast, 1 to 21."""
    light = sorted((sum(w * c for w, c in zip((.2126, .7152, .0722), _linear(x))) for x in (a, b)), reverse=True)
    return (light[0] + .05) / (light[1] + .05)


def mix(a, b, t):
    return "#%02X%02X%02X" % tuple(round(x + (y - x) * t) for x, y in zip(rgb(a), rgb(b)))


# Full colour-blindness, Machado, Oliveira and Fernandes 2009, for linear RGB
BLIND = {
    "protan": ((.152286, 1.052583, -.204868), (.114503, .786281, .099216), (-.003882, -.048116, 1.051998)),
    "deutan": ((.367322, .860646, -.227968), (.280085, .672501, .047413), (-.011820, .042940, .968881)),
    "tritan": ((1.255528, -.076749, -.178779), (-.078411, .930809, .147602), (.004733, .691367, .303900)),
}


def as_seen(colour, kind):
    """The colour as someone with this kind of colour-blindness sees it."""
    line = _linear(colour)
    out = [min(1, max(0, sum(m * c for m, c in zip(row, line)))) for row in BLIND[kind]]
    return tuple(round(255 * (c * 12.92 if c <= .0031308 else 1.055 * c ** (1 / 2.4) - .055)) for c in out)


def _lab(colour):
    r, g, b = _linear(colour)
    xyz = ((.4124 * r + .3576 * g + .1805 * b) / .9505, .2126 * r + .7152 * g + .0722 * b,
           (.0193 * r + .1192 * g + .9505 * b) / 1.089)
    x, y, z = (v ** (1 / 3) if v > .008856 else 7.787 * v + 16 / 116 for v in xyz)
    return 116 * y - 16, 500 * (x - y), 200 * (y - z)


def difference(a, b):
    """How different two colours look to everyone, colour-blind or not. Below about 20 they are easily confused."""
    pairs = [(a, b)] + [(as_seen(a, kind), as_seen(b, kind)) for kind in BLIND]
    return min(math.dist(_lab(x), _lab(y)) for x, y in pairs)


# --- Type ---

@lru_cache(maxsize=256)
def _font(face, px):
    # The basic layout engine gives the same result on every machine; the other needs a system library.
    file, axes = FACES[face]
    font = ImageFont.truetype(FONTS / file, px, layout_engine=ImageFont.Layout.BASIC)
    if axes:
        font.set_variation_by_axes([axes[_AXES[a["name"].decode()]] for a in font.get_variation_axes()])
    return font


@lru_cache(maxsize=1)
def _kerning():
    # Pillow's basic layout ignores modern kerning, so the pairs come from a file (scripts/sample_cards/kerning.py)
    return json.loads((FONTS / "kerning.json").read_text())


@lru_cache(maxsize=8192)
def _has(face, char):
    font = _font(face, 40)
    missing, mask = font.getmask("\uffff"), font.getmask(char)
    return char == " " or not (mask.size == missing.size and bytes(mask) == bytes(missing))


# Small raised and lowered signs. The fonts have only some of them, so all are drawn from the normal sign, to match:
# (what, size, how far up)
_SMALL = {"⁺": ("+", .6, .34), "⁻": ("−", .6, .34), **{c: (str(i), .6, .34) for i, c in enumerate("⁰¹²³⁴⁵⁶⁷⁸⁹")},
          **{c: (str(i), .6, -.12) for i, c in enumerate("₀₁₂₃₄₅₆₇₈₉")}}


@lru_cache(maxsize=8192)
def _face_for(face, char):
    char = _SMALL.get(char, char)[0]
    return next((f for f in (face, *_SPARE) if _has(f, char)), None)


def _glyph(face, char, size):
    """(character to draw, its font, how far up in slide pixels)."""
    base, part, up = _SMALL.get(char, (char, 1, 0))
    return base, _font(_face_for(face, char) or face, round(size * part * S)), up * size


def lost(text):
    """Characters that clean() would drop although they mean something. Emoji may go without a word."""
    text = unicodedata.normalize("NFC", " ".join(str(text or "").split()))
    harmless = ("So", "Sk", "Cc")
    return "".join(dict.fromkeys(c for c in text if c not in "\u200d\ufe0e\ufe0f" and unicodedata.category(c) not in harmless
                                 and (unicodedata.category(c)[0] == "C" or not _face_for("sans", c))))


def clean(text):
    """One line of text with typographic quotes, without characters that no font here can draw. See lost()."""
    text = unicodedata.normalize("NFC", " ".join(str(text or "").split()))
    text = re.sub(r"(?<=[\w.,!?%)])'|'(?=\d\ds)", "’", text)
    text = re.sub(r'"([^"]*)"', r"“\1”", text)
    text = "".join(c for c in text if unicodedata.category(c)[0] != "C" and _face_for("sans", c))
    return " ".join(text.split())


@lru_cache(maxsize=4096)
def _advances(text, face, size, track):
    pairs = _kerning().get(face, {})
    x, xs = 0.0, []
    for i, char in enumerate(text):
        if i:
            x += (pairs.get(text[i - 1] + char, 0) + track) * size / 1000
        xs.append(x)
        base, font, _ = _glyph(face, char, size)
        x += font.getlength(base) / S
    return xs, x


def width(text, face, size, track=0):
    return _advances(text, face, size, track)[1]


def write(draw, x, y, words, face, size, fill, track=0):
    """Draw one line on any ImageDraw; x and y (the baseline) are in its own pixels, S times larger than the slide."""
    for dx, char in zip(_advances(words, face, size, track)[0], words):
        if char != " ":
            base, font, up = _glyph(face, char, size)
            draw.text((x + dx * S, y - up * S), base, font=font, fill=fill, anchor="ls")


@lru_cache(maxsize=256)
def cap(face, size):
    """Height of a capital letter."""
    return -_font(face, round(size * S)).getbbox("H", anchor="ls")[1] / S


def _wrap(text, face, size, room, track):
    lines, line = [], ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if width(trial, face, size, track) <= room:
            line = trial
            continue
        if line:
            lines.append(line)
        while width(word, face, size, track) > room and len(word) > 1:  # one word wider than the box
            cut = next((n for n in range(len(word) - 1, 1, -1) if width(word[:n], face, size, track) <= room), 1)
            lines.append(word[:cut])
            word = word[cut:]
        line = word
    return lines + [line] if line else lines


def _balance(text, face, size, room, track):
    """The same number of lines, but of similar length, so that no single word is left on the last one."""
    lines = _wrap(text, face, size, room, track)
    parts = re.split(r"(?<=[.!?:]) (?=\S)", text)
    if len(parts) > 1 and sum(len(_wrap(p, face, size, room, track)) for p in parts) <= len(lines):
        return [line for p in parts for line in _balance(p, face, size, room, track)]  # a new sentence on a new line
    low, high = room / 2, room
    while len(lines) > 1 and high - low > 6:
        middle = (low + high) / 2
        trial = _wrap(text, face, size, middle, track)
        whole = all(len(w) == len(v) for w, v in zip(" ".join(trial).split(), text.split()))
        if len(trial) <= len(lines) and whole:
            high = middle
        else:
            low = middle
    return _wrap(text, face, size, high, track)


class Block:
    """Text laid out to fit a box: .lines .size .width .height .cut (True when it ends in an ellipsis).

    may_cut: an ellipsis is fine here, as for the long title of a source, so audit() does not report it.
    """

    def __init__(self, text, face, room, height, largest, smallest=SMALLEST, lead=1.2, track=0, balance=True, lines=99,
                 may_cut=False):
        self.face, self.track, self.cut = face, track, False
        text = clean(text)
        sizes = [s for s in SIZES if smallest <= s <= largest] or [smallest]
        tried = 0
        for size in sizes:
            self.size, self.lead = size, size * lead
            self.lines = _wrap(text, face, size, room, track)
            whole = all(width(word, face, size, track) <= room for word in text.split())
            if whole and len(self.lines) <= lines and self._height() <= height:
                if not balance or tried or not self._lonely(text, room):
                    break
                tried = size  # one step smaller may bring that word back; if not, that size is fine too
        fits = max(1, min(lines, 1 + int((height - size * 1.0) // self.lead)))
        if len(self.lines) > fits:
            last = self.lines[fits - 1]
            while last and width(last + "…", face, size, track) > room:
                last = last[:-1]
            self.lines = self.lines[:fits - 1] + [last.rstrip(" ,;:.") + "…"]
            self.cut = not may_cut
        elif balance:
            self.lines = _balance(text, face, size, room, track)
        self.height = self._height()
        self.width = max((width(line, face, size, track) for line in self.lines), default=0)

    def _lonely(self, text, room):
        """One short word alone on a line, below the first, in a text of three or more lines."""
        lines = _balance(text, self.face, self.size, room, self.track)
        return len(lines) > 2 and any(" " not in line and len(line) < 9 for line in lines[1:])

    def _height(self):
        return self.size + (len(self.lines) - 1) * self.lead if self.lines else 0


# --- Curves: lists of points ---

def bezier(p0, p1, p2, p3, n=60):
    out = []
    for i in range(n + 1):
        t = i / n
        a, b, c, d = (1 - t) ** 3, 3 * t * (1 - t) ** 2, 3 * t * t * (1 - t), t ** 3
        out.append((a * p0[0] + b * p1[0] + c * p2[0] + d * p3[0], a * p0[1] + b * p1[1] + c * p2[1] + d * p3[1]))
    return out


def arc(x, y, r, start, end, n=0):
    """Degrees, clockwise on the page, 0 = right."""
    n = n or max(8, int(abs(end - start) / 4))
    turn = [math.radians(start + (end - start) * i / n) for i in range(n + 1)]
    return [(x + r * math.cos(a), y + r * math.sin(a)) for a in turn]


def length(points):
    return sum(math.dist(a, b) for a, b in zip(points, points[1:]))


def bounds(points):
    xs, ys = zip(*points)
    return min(xs), min(ys), max(xs), max(ys)


# --- Masks. A blur with a threshold does what Pillow's rank filters do, many times faster. ---

def grow(mask, by):
    return mask.filter(ImageFilter.BoxBlur(by)).point(lambda v: 255 * (v > 0))


def shrink(mask, by):
    return mask.filter(ImageFilter.BoxBlur(by)).point(lambda v: 255 * (v == 255))


# --- The page ---

class Props:
    """The objects of one story. Every slide keeps the one that fits its own words best, each is used once where possible,
    and an object that means something else never stands in: then a neutral one is better."""

    def __init__(self, world, slides, story, wanted, seed):
        self.objects, self.neutral = world.OBJECTS, list(world.NEUTRAL)
        random.Random(number(seed, "objects")).shuffle(self.neutral)
        self.asked = [name for name in wanted if name in self.objects]
        self.story = named(story, self.objects)
        self.used, self.kept, self.steps = [], {}, {}
        for n, slide in enumerate(slides):  # the steps have the most exact words, so they choose first
            if slide["kind"] == "steps":
                texts = [f"{i.get('label')} {i.get('detail')}" for i in slide.get("items") or []]
                self.steps[n] = [self._step(text) for text in texts]
        for n, slide in enumerate(slides):
            words = " ".join([slide["title"], *(str(i.get("label")) for i in slide.get("items") or [])])
            taken = self.used + list(self.kept.values())
            if n not in self.steps and (name := next((o for o in named(words, self.objects) if o not in taken), None)):
                self.kept[n] = name

    def _step(self, text):
        here = named(text, self.objects)
        name = next((n for n in here + self.neutral if n not in self.used), None) or (here or self.neutral)[0]
        self.used.append(name)
        return name

    def take(self, slide, count, text):
        own = [self.kept[slide]] if slide in self.kept else []
        others = [name for n, name in self.kept.items() if n > slide]
        order = list(dict.fromkeys(own + named(text, self.objects) + self.asked + self.story + self.neutral))
        fresh = [n for n in order if n not in self.used and n not in others]
        # Used ones return only when nothing new is left; the one that was not seen for longest comes first
        again = sorted((n for n in order if n not in fresh), key=lambda n: (n in others, self.used.index(n) if n in self.used else 0, n))
        out = (fresh + again)[:count]
        self.used += [n for n in out if n not in self.used]
        return out


Item = namedtuple("Item", "label value detail number")  # number: parsed from value, None if there is none
_Text = namedtuple("_Text", "words box size fill ground even at pixels mask cut")
_Mark = namedtuple("_Mark", "what contrast")


class Page:
    """One slide while it is drawn.

    kind, title, measure, note, items, n (from 0), count   what to draw
    sources         names of the sites, for the takeaway; source_line() gives them as one text
    part, whole     numbers of a `part` slide; part may have a fraction
    rng             random.Random that is the same for the same seed and slide; seed: a number for the whole story
    left, right     a number 0 to 1 for each edge, the same on both slides that share it, for shapes that run on to the
                    next slide; None at the start and the end of the story
    before, after   the kinds of the slides next to this one, "" at the ends
    """

    def __init__(self, slide, n, kinds, sources, props, seed, audit):
        self.kind, self.n, self.count, self.props = slide["kind"], n, len(kinds), props
        self.before, self.after = ("", *kinds)[n], (*kinds, "")[n + 1]
        self.title, self.measure, self.note = (clean(slide.get(f)) for f in ("title", "measure", "note"))
        self.items = []
        for item in slide.get("items") or []:
            label, value, detail = (clean(item.get(f)) for f in ("label", "value", "detail"))
            if label or value or detail:
                self.items.append(Item(label, value, detail, (quantity(value) or (None,))[0]))
        self.part, self.whole = (share(self.items[0].value) if self.kind == "part" else None) or (0, 0)
        self.sites = list(dict.fromkeys(filter(None, (site(s.get("url")) for s in sources))))
        # Only the sites: the owner of a page decides its title, so a title must never reach the picture
        self.sources = self.sites[:MOST_SOURCES]
        self.rng = random.Random(number(seed, n))
        edge = [random.Random(number(seed, "edge", i)).random() for i in (n, n + 1)]
        self.left, self.right = edge[0] if self.before else None, edge[1] if self.after else None
        self.seed = number(seed)
        self.im = Image.new("RGB", (W * S, H * S))
        self.d = ImageDraw.Draw(self.im)
        self.audit = audit
        self._texts, self._marks, self._scales, self._counts, self._said = [], [], [], [], []

    # Choosing

    def pick(self, count, text=""):
        """Names of up to `count` different objects: named in `text`, asked for, named in the story, then neutral ones."""
        return self.props.take(self.n, count, text)

    def step_objects(self):
        """One object for each item of a steps slide."""
        return self.props.steps[self.n]

    def source_line(self):
        return ("Source: " if len(self.sources) == 1 else "Sources: ") + ", ".join(self.sources) if self.sources else ""

    # Shapes. Give mark="what it is" to a shape that carries meaning; edge = the colour of its outline, if it has one.

    def rect(self, x0, y0, x1, y1, fill, r=0, mark="", edge=None):
        self._mark(mark, fill, edge, (x0, y0, x1, y1))
        box = (round(x0 * S), round(y0 * S), max(round(x0 * S), round(x1 * S) - 1), max(round(y0 * S), round(y1 * S) - 1))
        if r:
            self.d.rounded_rectangle(box, min(r * S, (box[2] - box[0]) / 2, (box[3] - box[1]) / 2), fill=fill)
        else:
            self.d.rectangle(box, fill=fill)

    def circle(self, x, y, r, fill, mark="", edge=None):
        self._mark(mark, fill, edge, (x - r, y - r, x + r, y + r))
        self.d.ellipse([(x - r) * S, (y - r) * S, (x + r) * S, (y + r) * S], fill=fill)

    def poly(self, points, fill, mark="", edge=None):
        self._mark(mark, fill, edge, bounds(points))
        self.d.polygon([(x * S, y * S) for x, y in points], fill=fill)

    def stroke(self, points, thick, fill, caps=True, mark="", edge=None):
        """A thick smooth line through many close points. Joined strips: Pillow's own line has bumps in its curves."""
        self._mark(mark, fill, edge, bounds(points), points)
        p = [(x * S, y * S) for i, (x, y) in enumerate(points) if not i or math.dist((x, y), points[i - 1]) > .01]
        r = thick * S / 2
        turns = [math.atan2(b[1] - a[1], b[0] - a[0]) for a, b in zip(p, p[1:])]
        round_at = [p[0], p[-1]] if caps else []

        def side(point, angle):
            nx, ny = -math.sin(angle) * r, math.cos(angle) * r
            return (point[0] + nx, point[1] + ny), (point[0] - nx, point[1] - ny)

        for i, angle in enumerate(turns):
            ends = []
            for point, other in ((p[i], i - 1), (p[i + 1], i + 1)):
                bent = math.remainder(turns[other] - angle, math.tau) if 0 <= other < len(turns) else 0
                if abs(bent) > .35:  # a corner: both strips end square, and a disc fills the gap
                    round_at.append(point)
                    bent = 0
                ends.append(side(point, angle + bent / 2))
            (a, b), (c, d) = ends
            self.d.polygon([a, c, d, b], fill=fill)
        for x, y in round_at:
            self.d.ellipse([x - r, y - r, x + r, y + r], fill=fill)

    def paste(self, picture, x, y, mark=""):
        """An RGBA picture, already S times larger, centred on x, y."""
        at = (round(x * S - picture.width / 2), round(y * S - picture.height / 2))
        alpha = picture.getchannel("A")
        if mark and self.audit:
            self._mark_picture(mark, picture, alpha, at)
        self.im.paste(picture.convert("RGB"), at, alpha)

    def shade(self, mask, x, y, colour):
        """A soft shadow: one colour through a mask that is S times larger, centred on x, y."""
        at = (round(x * S - mask.width / 2), round(y * S - mask.height / 2))
        self.im.paste(colour, (*at, at[0] + mask.width, at[1] + mask.height), mask)

    # Text

    def fit(self, text, face, room, height, largest, smallest=SMALLEST, **more):
        """Text laid out in a box, in the largest size that fits. See Block. Draw it with put()."""
        return Block(text, face, room, height, largest, smallest, **more)

    def put(self, block, x, top, fill, align="l", shadow=None):
        """Draw a block; x is its left, middle ("m") or right ("r"). Returns the y below it."""
        base = top + block.size * .5 + cap(block.face, block.size) / 2  # capitals sit in the middle of the line
        for i, line in enumerate(block.lines):
            y = base + i * block.lead
            self.text(x, y, line, block.face, block.size, fill, align, block.track, block.cut and i == len(block.lines) - 1, shadow)
        return top + block.height

    def text(self, x, y, words, face, size, fill, align="l", track=0, cut=False, shadow=None):
        """One line on baseline y. Returns its width. Use fit() and put() for text of unknown length."""
        if self.audit and words.strip():
            x0, wide = x, width(words, face, size, track)
            x0 -= {"l": 0, "m": wide / 2, "r": wide}[align]
            box = (x0, y - cap(face, size), x0 + wide, y)
            at = (round(x0 * S) - 9, round((y - size) * S) - 9)
            mask = Image.new("L", (round(wide * S) + 24, round(size * 1.4 * S) + 18), 0)
            write(ImageDraw.Draw(mask), x0 * S - at[0], y * S - at[1], words, face, size, 255, track)
            around = grow(mask, 4)
            under = self.im.crop((*at, at[0] + mask.width, at[1] + mask.height))
            ground, even = _main_colour(under, around)
        if shadow:
            self._write(x + size * .045, y + size * .055, words, face, size, shadow, align, track)
        done = self._write(x, y, words, face, size, fill, align, track)
        if self.audit and words.strip():
            pixels = self.im.crop((*at, at[0] + mask.width, at[1] + mask.height))
            self._texts.append(_Text(words, box, size, fill, ground, even, at, pixels, mask, cut))
        return done

    def _write(self, x, y, words, face, size, fill, align, track):
        wide = width(words, face, size, track)
        write(self.d, (x - {"l": 0, "m": wide / 2, "r": wide}[align]) * S, y * S, words, face, size, fill, track)
        return wide

    def footer(self, ink):
        """The strip that all worlds share: where the facts come from, and the slide number."""
        y = H - 40
        self.text(W - M, y, f"{self.n + 1}/{self.count}", "sans-bold", FOOT_SIZE, ink, "r")
        if self.kind in ("amounts", "part", "before_after") and self.sites:
            words = f"Source: {self.sites[0]}" if len(self.sites) == 1 else "Sources on the last slide"
            self.put(self.fit(words, "sans", INNER - 120, 40, FOOT_SIZE, FOOT_SIZE, lines=1), M, y - FOOT_SIZE * .86, ink)

    def image(self):
        return self.im.resize((W, H), Image.LANCZOS)

    # What audit() measures

    def scale(self, item, extent):
        """Tell the audit how large (length, thickness or area) an item's value was really drawn."""
        self._scales.append((item.value, item.number, extent))

    def count_drawn(self, part, whole, part_colour, rest_colour, other=""):
        """Tell the audit how many units of a `part` slide were drawn. other: a cue besides colour, such as "outline"."""
        self._counts.append((part, whole))
        if not other and difference(part_colour, rest_colour) < 20:
            self._said.append("the part and the rest look the same to some colour-blind readers")

    def said(self, words, box, size, fill, ground):
        """Tell the audit about text inside a pasted picture, such as a turned label."""
        self._texts.append(_Text(words, box, size, fill, rgb(ground), 1, None, None, None, False))

    def _mark(self, what, fill, edge, box, path=()):
        if not (what and self.audit):
            return
        inside = [(min(W - 1, max(0, x)), min(H - 1, max(0, y))) for x, y in path if 0 <= x < W and 0 <= y < H]
        if inside:
            colours = [self.im.getpixel((int(x * S), int(y * S))) for x, y in inside]
            ground = max(set(colours), key=colours.count)
        else:
            x0, y0, x1, y1 = (max(0, box[0]), max(0, box[1]), min(W, box[2]), min(H, box[3]))
            if x1 <= x0 or y1 <= y0:
                return
            ground, _ = _main_colour(self.im.crop((int(x0 * S), int(y0 * S), math.ceil(x1 * S), math.ceil(y1 * S))))
        self._marks.append(_Mark(what, max(contrast(c, ground) for c in (fill, edge) if c)))

    def _mark_picture(self, what, picture, alpha, at):
        """A picture is clear when at least half of its rim stands out from what is behind it."""
        solid = alpha.point(lambda a: 255 * (a > 200))
        rim = Image.composite(Image.new("L", solid.size, 0), solid, shrink(solid, 3))
        ground, _ = _main_colour(self.im.crop((*at, at[0] + picture.width, at[1] + picture.height)), solid)
        colours = _colours(picture.convert("RGB"), rim)
        total = sum(n for n, _ in colours) or 1
        ranked, seen = sorted(((contrast(c, ground), n) for n, c in colours), reverse=True), 0
        for value, n in ranked:
            seen += n
            if seen >= total / 2:
                self._marks.append(_Mark(what, value))
                return

    def problems(self, cut_ok=False):
        out = list(self._said)
        for t in self._texts:
            name = repr(t.words[:28])
            if t.box[0] < 40 or t.box[2] > W - 40 or t.box[1] < 40 or t.box[3] > H - 24:
                out.append(f"{name} is too close to the edge: {[round(v) for v in t.box]}")
            need = 3 if t.size >= LARGE else 4.5
            if (value := contrast(t.fill, t.ground)) < need:
                out.append(f"{name} has contrast {value:.1f}, needs {need}")
            if t.even < .98:
                out.append(f"{name} runs over a drawing")
            if t.size < SMALLEST and t.size != FOOT_SIZE:
                out.append(f"{name} is too small: {t.size}")
            if t.cut and not cut_ok:
                out.append(f"{name} was cut")
            if t.mask:
                now = self.im.crop((*t.at, t.at[0] + t.mask.width, t.at[1] + t.mask.height))
                if _changed(t.pixels, now, t.mask) > .01:
                    out.append(f"{name} is covered by something drawn later")
        for i, a in enumerate(self._texts):
            for b in self._texts[i + 1:]:
                if min(a.box[2], b.box[2]) - max(a.box[0], b.box[0]) > 2 and min(a.box[3], b.box[3]) - max(a.box[1], b.box[1]) > 2:
                    out.append(f"{a.words[:28]!r} and {b.words[:28]!r} overlap")
        out += [f"{m.what} has contrast {m.contrast:.1f}, needs 3" for m in dict.fromkeys(self._marks) if m.contrast < 2.95]
        if not self._marks:
            out.append("no marked drawing")
        shown = _letters("".join(t.words for t in self._texts))
        for field in (self.title, self.measure, self.note, *(part for i in self.items for part in i[:3])):
            if not cut_ok and _letters(field) not in shown:
                out.append(f"{field[:28]!r} is not shown")
        if self.kind in ("amounts", "before_after"):
            if len(self._scales) != len(self.items):
                out.append(f"{len(self._scales)} of {len(self.items)} values were drawn")
            rates = [extent / n for _, n, extent in self._scales if n]
            if rates and max(rates) > min(rates) * 1.02 + .5 / max(n for _, n, _ in self._scales):
                out.append(f"not to scale: {[(v, round(e)) for v, _, e in self._scales]}")
        if self.kind == "part" and self._counts != [(self.part, self.whole)]:
            out.append(f"drew {self._counts}, not {self.part} of {self.whole}")
        return out


def _letters(text):
    return "".join(text.split()).upper()


_NO_COLOUR = (1, 254, 3)  # stands for "outside the mask"; no world uses it


def _colours(image, mask=None):
    """[(how many pixels, colour)], counted under the mask."""
    if mask:
        image = Image.composite(image, Image.new("RGB", image.size, _NO_COLOUR), mask.point(lambda v: 255 * (v > 127)))
    return [(n, colour) for n, colour in image.getcolors(image.width * image.height) if colour != _NO_COLOUR]


def _main_colour(image, mask=None):
    """The most common colour and its share."""
    colours = _colours(image, mask)
    if not colours:
        return (0, 0, 0), 1
    n, colour = max(colours)
    near = sum(m for m, c in colours if max(abs(a - b) for a, b in zip(c, colour)) < 12)
    return colour, near / sum(m for m, _ in colours)


def _changed(before, after, mask):
    """The share of the pixels under the mask that are not the same any more."""
    inside = mask.point(lambda v: 255 * (v > 250))
    parts = ImageChops.difference(before, after).split()
    other = ImageChops.lighter(ImageChops.lighter(*parts[:2]), parts[2]).point(lambda v: 255 * (v > 0))
    return ImageChops.multiply(other, inside).histogram()[255] / max(1, inside.histogram()[255])
