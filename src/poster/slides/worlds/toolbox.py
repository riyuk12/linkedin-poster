"""Toolbox: a workshop wall. Things hang on a pegboard; what is missing leaves its painted shape. Tape measures and
pencils are the bars, a wall of objects is the count."""

import math
import re
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFilter

from ..kit import FOOT, H, INNER, M, S, TOP, W, bounds, cap, contrast, mix, named, shrink, width, write
from . import _objects as o
from ._objects import CORAL, CUT, DARK, SHADES, SKY, STEEL, STEEL_2, YELLOW

FITS = "practical stories: building, choosing, fixing, costs, less against more, how-to."
AVOID = "abstract ideas about society, and sad or serious news, because it looks cheerful."
OBJECTS = {name: words for name, (_, words) in o.ALL.items()}
NEUTRAL = ("hammer", "screwdriver", "pliers", "level", "square", "chisel", "trowel", "mallet", "roller", "file", "spanner", "brush")

BOARD, HOLE, GHOST, LINE, SHADOW, MINT = "#125C47", "#0D4837", "#0E4A39", "#8CCBB0", "#0A3A2C", "#BFE8D3"
FOOT_INK = MINT
HANDLES = (YELLOW, CORAL, SKY)
STEP = 54  # between the holes of the board


def ground(page):
    page.closed = set()  # holes that text has closed
    page.rect(0, 0, W, H, BOARD)
    for y in range(27, FOOT - 20, STEP):
        for x in range(27, W, STEP):
            page.circle(x, y, 5, HOLE)


# --- Parts ---

@lru_cache(maxsize=128)
def _shape(name):
    return bounds([p for tone, points in o.ALL[name][0](YELLOW, SHADES[YELLOW]) if tone != CUT for p in points])


def _draw(name, colour, scale, angle, ghost):
    """The object as an RGBA picture no larger than needed, and its shadow as a mask. A ghost is only its painted shape,
    with an outline."""
    x0, y0, x1, y1 = _shape(name)
    cx, cy, turn = (x0 + x1) / 2, (y0 + y1) / 2, math.radians(angle)
    ca, sa = math.cos(turn) * scale * S, math.sin(turn) * scale * S
    parts = [(tone, [((x - cx) * ca - (y - cy) * sa, (x - cx) * sa + (y - cy) * ca) for x, y in points])
             for tone, points in o.ALL[name][0](colour, SHADES[colour])]
    solid = [p for tone, points in parts if tone != CUT for p in points]
    room = 6 * scale * S  # for the soft edge of the shadow
    half_w, half_h = (math.ceil(max(abs(p[i]) for p in solid) + room) for i in (0, 1))
    image = Image.new("RGB", (2 * half_w, 2 * half_h), GHOST if ghost else colour)
    alpha = Image.new("L", image.size, 0)
    draw, cover = ImageDraw.Draw(image), ImageDraw.Draw(alpha)
    for tone, points in parts:
        spots = [(x + half_w, y + half_h) for x, y in points]
        cover.polygon(spots, fill=0 if tone == CUT else 255)
        if tone != CUT and not ghost:
            draw.polygon(spots, fill=tone)
    if ghost:
        image.paste(LINE, (0, 0), alpha)
        image.paste(GHOST, (0, 0), shrink(alpha, max(3, min(7, round(4 * scale)))))
    image.putalpha(alpha)
    return image, None if ghost else alpha.filter(ImageFilter.GaussianBlur(1.6 * scale * S))


# Only straight objects come back, in rows and walls; the turned ones all differ
_picture = lru_cache(maxsize=48)(_draw)


def size_in(name, wide, tall):
    """The scale at which an object fits a box."""
    x0, y0, x1, y1 = _shape(name)
    return min(wide / (x1 - x0), tall / (y1 - y0))


def hang(page, name, x, y, scale, colour=YELLOW, angle=0, ghost=False, mark="object"):
    picture, shade = (_draw if angle else _picture)(name, colour, round(scale, 3), angle, ghost)
    if shade:
        page.shade(shade, x + 8 * scale, y + 9 * scale, SHADOW)
    page.paste(picture, x, y, mark="empty place" if ghost else mark)


def hang_row(page, names, x0, x1, y0, y1, ghosts=(), largest=2.6):
    """Objects side by side at one scale of height, spread over the width by their own widths."""
    gap = 34
    scale = [min(largest, size_in(n, 9e9, y1 - y0)) for n in names]
    # Wide things such as a camera must not become giants next to a hammer
    scale = [min(s, 1.45 * (y1 - y0) / (_shape(n)[2] - _shape(n)[0])) for n, s in zip(names, scale)]
    wide = [(_shape(n)[2] - _shape(n)[0]) * s for n, s in zip(names, scale)]
    shrink = min(1, (x1 - x0 - gap * (len(names) - 1)) / sum(wide))
    space = (x1 - x0 - sum(wide) * shrink) / max(1, len(names))
    x = x0 + space / 2
    for i, name in enumerate(names):
        w = wide[i] * shrink
        hang(page, name, x + w / 2, (y0 + y1) / 2, scale[i] * shrink, HANDLES[i % 3], ghost=i in ghosts)
        x += w + space


def clear(page, x0, y0, x1, y1):
    """Close the holes behind text, so that nothing runs through the letters. Each only once: other text may be there now."""
    for y in range(27, FOOT - 20, STEP):
        for x in range(27, W, STEP):
            if x0 - 14 < x < x1 + 14 and y0 - 14 < y < y1 + 14 and (x, y) not in page.closed:
                page.closed.add((x, y))
                page.rect(x - 7, y - 7, x + 7, y + 7, BOARD)


def say(page, block, x, top, fill=STEEL, align="l", shadow=SHADOW):
    """Text painted on the board."""
    left = x - {"l": 0, "m": block.width / 2, "r": block.width}[align]
    clear(page, left, top - block.size * .1, left + block.width, top + block.height + block.size * .22)
    return page.put(block, x, top, fill, align, shadow)


def heading(page, tall=330, largest=106):
    return say(page, page.fit(page.title, "slab", INNER, tall, largest, 44, lead=1.1, track=-8), M, TOP)


def card(page, x0, y0, x1, y1, fill=STEEL):
    """A paper card held by two screws."""
    page.rect(x0 + 9, y0 + 11, x1 + 9, y1 + 11, SHADOW, 8)
    page.rect(x0, y0, x1, y1, fill, 8, mark="card")
    for x in (x0 + 22, x1 - 22):
        page.circle(x, y0 + 22, 8, STEEL_2)
        page.stroke([(x - 4, y0 + 18), (x + 4, y0 + 26)], 2.5, DARK)


def note_card(page, text, bottom=FOOT - 18, face="narrow-bold", largest=54, tall=190):
    """The note on a card at the bottom. Returns the y above it; without a note, nothing is drawn."""
    if not text:
        return bottom
    block = page.fit(text, face, INNER - 104, tall, largest, lead=1.16)
    top = bottom - block.height - 58
    card(page, M, top, W - M, bottom)
    page.put(block, M + 52, top + 29, DARK)
    return top


def _tape(text, size, colour, angle):
    """Embossed label tape, slightly turned."""
    face, track = "narrow-bold", 60
    wide, tall, pad = width(text, face, size, track) + size * 1.1, size * 1.6, 26
    image = Image.new("RGBA", (round((wide + 2 * pad) * S), round((tall + 2 * pad) * S)), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle([pad * S, pad * S, (pad + wide) * S, (pad + tall) * S], 5 * S, fill=colour)
    draw.rectangle([(pad + 6) * S, (pad + 4) * S, (pad + wide - 6) * S, (pad + 7) * S], fill=mix(colour, "#FFFFFF", .3))
    write(draw, (pad + size * .55) * S, (pad + tall / 2 + cap(face, size) / 2) * S, text, face, size, _tape_ink(colour), track)
    return image.rotate(angle, Image.BICUBIC), wide, tall


def _tape_ink(colour):
    return DARK if contrast(DARK, colour) > contrast("#FFFFFF", colour) else "#FFFFFF"


def label(page, x, y, text, colour=DARK, size=49, room=INNER):
    """Label tape with its left end at x and its middle at y. Returns its width."""
    text = text.upper()
    while size > 36 and width(text, "narrow-bold", size, 60) + size * 1.1 > room:
        size -= 1
    while width(text, "narrow-bold", size, 60) + size * 1.1 > room:
        text = text[:-2].rstrip() + "…"
    angle = page.rng.choice((-1, -.7, .7, 1))
    image, wide, tall = _tape(text, size, colour, angle)
    clear(page, x, y - tall / 2, x + wide, y + tall / 2)
    page.shade(image.getchannel("A").filter(ImageFilter.GaussianBlur(2 * S)), x + wide / 2 + 5, y + 6, SHADOW)
    page.paste(image, x + wide / 2, y)
    page.said(text, (x + size * .5, y - size * .36, x + wide - size * .5, y + size * .36), size, _tape_ink(colour), colour)
    return wide


# --- Question ---

def question_wall(page):
    """A wall with gaps: some things hang there, others are only painted shapes."""
    y = heading(page, 640, 144)
    if page.note:
        y = say(page, page.fit(page.note, "narrow", INNER, 120, 54, lead=1.16), M, y + 34, MINT, shadow=None)
    top, bottom = y + 70, FOOT - 24
    names = page.pick(5 if bottom - top < 460 else 4, page.title)
    gaps = {i for i in range(len(names)) if i % 2} if page.rng.random() < .5 else {2, 3, 4}
    hang_row(page, names, M - 20, W - M + 20, top, bottom, gaps)


def question_box(page):
    """An open toolbox with the things of the story sticking out."""
    y = heading(page, 600, 144)
    if page.note:
        y = say(page, page.fit(page.note, "narrow", INNER, 120, 54, lead=1.16), M, y + 34, MINT, shadow=None)
    toolbox(page, page.pick(6, page.title), y + 50, FOOT - 22)


def toolbox(page, names, top, bottom):
    tall = min(300, (bottom - top) * .42)
    rim = bottom - tall
    x0, x1 = M + 30, W - M - 30
    page.rect(x0 + 10, rim + 12, x1 + 10, bottom + 8, SHADOW, 18)
    page.rect(x0 + 6, rim - 34, x1 - 6, bottom - 40, SHADES[CORAL], 12)  # the inside of the back
    page.rect(x0 + 24, rim - 20, x1 - 24, bottom - 60, DARK, 6)
    room = (x1 - x0 - 90) / len(names)
    for i, name in enumerate(names):
        rise = (rim - top) * (.78 + .22 * page.rng.random())
        scale = min(size_in(name, room * 1.22, rise * 1.35), 2.4)
        half = (_shape(name)[3] - _shape(name)[1]) * scale / 2
        # Most of it shows, the rest is in the box
        y = min(rim + tall * .7 - half, max(top + half, rim - half + 2 * half * .22))
        hang(page, name, x0 + 45 + room * (i + .5), y, scale, HANDLES[(i + 1) % 3], page.rng.uniform(-9, 9))
    page.rect(x0, rim, x1, bottom, CORAL, 16, mark="toolbox")
    page.rect(x0, rim, x1, rim + 26, SHADES[CORAL], 12)
    page.rect(x0, bottom - 34, x1, bottom, SHADES[CORAL], 16)
    for x in (x0 + 150, x1 - 150):
        page.rect(x - 34, rim + 8, x + 34, rim + 84, STEEL, 8)
        page.rect(x - 34, rim + 66, x + 34, rim + 84, STEEL_2, 8)
        page.rect(x - 12, rim + 30, x + 12, rim + 50, DARK, 5)
    middle, y = W / 2, rim + tall * .52
    page.rect(middle - 130, y - 18, middle + 130, y + 18, DARK, 18)
    page.rect(middle - 112, y - 8, middle + 112, y - 2, "#3B5750", 3)


# --- Answer ---

def answer_heap(page):
    """The answer on a sign, with far too many things around it."""
    x0, x1, room = 104, W - 104, W - 208 - 90
    title = page.fit(page.title, "slab", room, 440, 144, 49, lead=1.05, track=-8)
    note = page.fit(page.note, "narrow", room, 180, 54, lead=1.16) if page.note else None
    tall = title.height + 110 + (note.height + 44 if note else 0)
    y0 = max(230, (FOOT - tall) / 2 - 10)
    y1 = y0 + tall
    spots, row = [], 0
    for y in range(20, FOOT - 60, 146):
        row += 1
        for x in range(30 if row % 2 else 104, W + 40, 148):
            if not (x0 - 40 < x < x1 + 40 and y0 - 50 < y < y1 + 60):
                spots.append((x + page.rng.uniform(-20, 20), min(FOOT - 92, y + page.rng.uniform(-20, 20))))
    names = page.pick(12, page.title + " " + page.note)
    order = [names[i % len(names)] for i in range(len(spots))]
    page.rng.shuffle(order)
    for i, ((x, y), name) in enumerate(zip(spots, order)):
        hang(page, name, x, y, min(1.02, size_in(name, 170, 210)), HANDLES[i % 3], page.rng.uniform(-50, 50))
    # Keep the footer strip and its words free of the heap
    page.rect(0, FOOT - 6, W, H, BOARD)
    page.rect(0, FOOT - 12, W, FOOT - 6, SHADOW)
    card(page, x0, y0, x1, y1)
    y = page.put(title, W / 2, y0 + 55, DARK, "m")
    if note:
        page.put(note, W / 2, y + 44, DARK, "m")


def answer_shelf(page):
    """The same thing over and over, on shelves: what everybody reaches for."""
    y = heading(page, 420, 130)
    bottom = note_card(page, page.note)
    top = y + 60
    rows = 2 if bottom - top > 440 else 1
    each = (bottom - 44 - top) / rows
    name = page.pick(1, page.title + " " + page.note)[0]
    x0, y0, x1, y1 = _shape(name)
    scale = min(2.1, (each - 60) / (y1 - y0))
    wide = (x1 - x0) * scale
    count = max(3, min(9, int((W - 80) // (wide + 16))))
    if wide * count > W - 80:
        scale *= (W - 80) / (wide * count) * .94
    tall = (y1 - y0) * scale
    for r in range(rows):
        shelf = top + each * (r + 1) - 26
        page.rect(0, shelf + 10, W, shelf + 36, SHADOW)
        page.rect(0, shelf, W, shelf + 24, o.WOOD, mark="shelf")
        page.rect(0, shelf + 15, W, shelf + 24, o.WOOD_2)
        for i in range(count):
            hang(page, name, W * (i + .5) / count, shelf - tall / 2, scale, HANDLES[(i + r) % 3])


# --- Data ---

def _tick_step(most):
    """A round number that gives 12 to 30 ticks."""
    raw = most / 24
    power = 10 ** math.floor(math.log10(raw))
    return next(power * k for k in (1, 2, 5, 10) if power * k >= raw * .999)


def amounts_tapes(page):
    """Each value is a tape measure, pulled out to scale."""
    rows = len(page.items)
    y = heading(page, 230 if rows < 4 else 170, 96)
    y = say(page, page.fit(page.measure, "narrow", INNER, 100, 49, lead=1.14), M, y + 26, MINT, shadow=None)
    bottom = note_card(page, page.note, tall=120, largest=49 if rows < 4 else 44)
    top = y + 34
    each = min(270, (bottom - 20 - top) / rows)
    spare = bottom - 20 - top - each * rows
    if spare > 190:  # few values: the rest of the wall gets things from the story
        tall = min(300, spare - 50)
        names = page.pick(5 if tall < 230 else 4, " ".join([page.title, *(i.label for i in page.items), page.note]))
        hang_row(page, names, M - 10, W - M + 10, bottom - 26 - tall, bottom - 26)
    else:
        top += spare / 2
    most = max(i.number for i in page.items)
    size = next(s for limit, s in ((230, 72), (190, 65), (150, 54), (130, 49), (0, 44)) if each > limit)
    thick = min(90, each * .32)
    x0, room = M + 100, INNER - 100

    def spare_for(item, size):  # what the label and the value leave for the detail
        return room - width(item.value, "slab", size) - width(item.label, "narrow-bold", size) - 60

    # The detail goes next to the label when that works for all of them, else on a line of its own
    if any(i.detail and width(i.detail, "narrow", 36) > spare_for(i, size) for i in page.items):
        size = min(size, 54 if each > 190 else 44)
        second = 46
        thick = min(thick, each - size - second - 30)
    else:
        second = 0
    rate = (W - M - 12 - x0) / most
    step = _tick_step(most)
    for i, item in enumerate(page.items):
        y = top + i * each + (each - size - second - thick - 22) / 2
        value = page.fit(item.value, "slab", 380, size * 1.1, size, 36, lines=1)
        say(page, value, W - M, y, STEEL, "r", None)
        name = page.fit(item.label, "narrow-bold", INNER - 100 - value.width - 30, size, size, 36, lines=1)
        say(page, name, x0 + 6, y, STEEL, shadow=None)
        if item.detail and second:
            say(page, page.fit(item.detail, "narrow", room, 44, 40, 36, lines=1), x0 + 6, y + size + 5, MINT, shadow=None)
        elif item.detail:
            detail = page.fit(item.detail, "narrow", spare_for(item, size) + 20, size, 44, 36, lines=1)
            say(page, detail, x0 + 6 + name.width + 20, y + (size - detail.size) * .62, MINT, shadow=None)
        y += second
        blade, end = y + size + 12, x0 + max(item.number * rate, 3)
        page.rect(x0, blade + 8, end + 8, blade + thick + 8, SHADOW)
        page.rect(x0, blade, end, blade + thick, YELLOW, mark="tape measure")
        page.scale(item, item.number * rate)
        for k in range(1, int(item.number / step * 1.0001) + 1):
            x = x0 + k * step * rate
            if x < end - 1:
                page.rect(x - 2.5, blade, x, blade + thick * (.62 if k % 5 == 0 else .34), DARK)
        page.rect(end, blade - 6, end + 9, blade + thick + 12, STEEL)
        case, middle = min(108, each * .66), blade + thick / 2 + min(108, each * .66) / 2 - 4
        page.rect(M - 6 + 8, middle - case + 9, M - 6 + 108 + 8, middle + 9 + 8, SHADOW, 24)
        page.rect(M - 6, middle - case, M - 6 + 108, middle + 8, CORAL, 24, mark="case")
        page.circle(M + 48, middle + 4 - case / 2, case * .33, DARK)
        page.circle(M + 48, middle + 4 - case / 2, case * .23, STEEL)


def _part_objects(page):
    """One kind of thing if the slide names it, all kinds of tools if it speaks of tools."""
    words = " ".join([page.title, *(i.label for i in page.items), page.note])
    if re.search(r"\btools?\b", words, re.I):
        names = sorted(o.TOOLS)
        page.rng.shuffle(names)
        return names
    return named(words, OBJECTS)[:1] or page.pick(1, words)


def part_wall(page):
    """Every unit has its place on the wall. The part hangs there; the rest is only the painted shape."""
    y = heading(page, 230, 96)
    bottom = note_card(page, page.note, tall=120, largest=49)
    share = page.items[0]
    # The legend: what hangs, and what does not
    rest = page.items[1].label if len(page.items) > 1 else ""
    value = page.fit(share.value, "slab", 420, 96, 96, 54, lines=1, track=-8)
    legend = bottom - 40 - (value.size + (62 if rest else 0))
    names = _part_objects(page)
    top, low = y + 40, legend - 26

    def room(c):  # how large one unit can be with this many columns
        return min((INNER + 60) / c, (low - top) / math.ceil(page.whole / c) * .82)

    cols = max(range(2, 21), key=room)
    full_rows = [c for c in range(2, 21) if page.whole % c == 0 and room(c) > .7 * room(cols)]
    if full_rows:  # easier to count, and tidier
        cols = max(full_rows, key=room)
    rows = math.ceil(page.whole / cols)
    wide, tall = (INNER + 60) / cols, min((low - top) / rows, (INNER + 60) / cols * 1.5)
    x0, start = M - 30, top + ((low - top) - tall * rows) / 2
    full = int(page.part)
    for i in range(page.whole):
        name = names[i % len(names)]
        x, y = x0 + wide * (i % cols + .5), start + tall * (i // cols + .5)
        scale = min(size_in(name, wide * .84, tall * .88), 2)
        hang(page, name, x, y, scale, ghost=i >= full)
        if i < full:
            hang(page, name, x, y, scale, HANDLES[(i // cols + i) % 3] if len(names) > 1 else YELLOW, mark="unit")
        elif i < page.part:  # the last, partly counted unit
            picture, _ = _picture(name, YELLOW, round(scale, 3), 0, False)
            keep = Image.new("L", picture.size, 0)
            keep.paste(picture.getchannel("A").crop((0, 0, round(picture.width * (page.part - full)), picture.height)), (0, 0))
            half = picture.copy()
            half.putalpha(keep)
            page.paste(half, x, y)
    page.count_drawn(page.part, page.whole, YELLOW, GHOST, "outline")
    say(page, value, M, legend, YELLOW)
    name = page.fit(share.label, "narrow-bold", INNER - value.width - 28, value.size, 65, 40, lead=1.05)
    say(page, name, M + value.width + 28, legend + (value.size - name.height) * .62, STEEL, shadow=None)
    if rest:
        y = legend + value.size + 34
        hang(page, names[0], M + 28, y, size_in(names[0], 54, 58), ghost=True)
        say(page, page.fit(rest, "narrow", INNER - 100, 54, 49, 36, lines=1), M + 76, y - 26, MINT, shadow=None)


def _pencil(page, x, y, long, thick, colour):
    """A pencil that is exactly `long` from its end to its tip."""
    shade, tip = SHADES[colour], min(thick * 1.25, long * .45)
    body = x + long - tip
    clear(page, x, y, x + long, y + thick)
    metal = min(66, (long - tip) * .55)
    page.rect(x + 9, y + 11, body + 9, y + thick + 11, SHADOW, 8)
    page.poly([(body + 9, y + 11), (x + long + 9, y + thick / 2 + 11), (body + 9, y + thick + 11)], SHADOW)
    page.rect(x, y, max(body, x + 2), y + thick, colour, mark="pencil")
    page.rect(x + metal, y + thick * .66, body, y + thick, shade)
    page.rect(x + metal, y + thick * .3, body, y + thick * .34, shade)
    page.rect(x, y, x + metal * .5, y + thick, "#F2A093", 8)
    page.rect(x + metal * .42, y, x + metal, y + thick, STEEL_2)
    for k in (.56, .78):
        page.rect(x + metal * k, y, x + metal * k + metal * .06, y + thick, DARK)
    page.poly([(body, y), (x + long, y + thick / 2), (body, y + thick)], "#F3D3A2")
    page.poly([(body + tip * .68, y + thick * .34), (x + long, y + thick / 2), (body + tip * .68, y + thick * .66)], DARK)


def before_after_pencils(page):
    """Two pencils, to scale."""
    y = heading(page, 330, 106)
    if page.measure:
        y = say(page, page.fit(page.measure, "narrow", INNER, 100, 49, lead=1.14), M, y + 26, MINT, shadow=None)
    bottom = note_card(page, page.note, tall=130)
    top = y + 40
    each = min(330, (bottom - 20 - top) / 2)
    start = top + max(0, (bottom - 20 - top - 2 * each) / 2)
    most = max(i.number for i in page.items)
    detail_row = any(i.detail for i in page.items)
    for i, item in enumerate(page.items):
        y = start + i * each
        size = 79 if each > 260 else 65
        value = page.fit(item.value, "slab", 560, size, size, 44, lines=1)
        say(page, value, M, y, STEEL)
        name = page.fit(item.label, "narrow-bold", INNER - value.width - 24, 54, 54, 36, lines=1)
        say(page, name, M + value.width + 24, y + (value.size - name.size) * .68, MINT, shadow=None)
        thick = min(84, each - size - 34 - (66 if detail_row else 0))
        _pencil(page, M, y + size + 18, max(INNER * item.number / most, 4), thick, HANDLES[i])
        page.scale(item, INNER * item.number / most)
        if item.detail:
            say(page, page.fit(item.detail, "narrow-bold", INNER, 54, 49, 36, lines=1), W - M, y + size + 18 + thick + 14, STEEL, "r", None)


# --- Words ---

def steps_rows(page):
    """Each step has its own object and a label."""
    y = heading(page, 300, 96)
    top, count = y + 46, len(page.items)
    each = min(360, (FOOT - 20 - top) / count)
    start = top + (FOOT - 20 - top - each * count) / 2
    names = page.step_objects()
    x = M + 300
    for i, (item, name) in enumerate(zip(page.items, names)):
        y = start + i * each
        hang(page, name, M + 118, y + each / 2 - 6, min(1.7, size_in(name, 236, each - 50)), HANDLES[i % 3])
        text = page.fit(item.detail, "narrow", W - M - x, each - 118, 54, lead=1.15)
        block = 80 + 16 + text.height
        y += (each - 14 - block) / 2
        say(page, text, x, y + 96, STEEL, shadow=None)
        label(page, x, y + 40, item.label, (DARK, CORAL, YELLOW)[i % 3], 49, W - M - x)


def statement_poster(page):
    """One sentence on a poster, with the thing it is about hanging over its corner."""
    title = page.fit(page.title, "slab", INNER - 120, 560, 106, 44, lead=1.12, track=-6)
    note = page.fit(page.note, "narrow", INNER, 220, 54, lead=1.18) if page.note else None
    foot = FOOT - 40 - (note.height + 40 if note else 0)
    y1 = foot
    y0 = y1 - title.height - 150
    names = page.pick(3, page.title + " " + page.note)
    tall = y0 - TOP
    if tall > 330:  # enough wall above the poster for a row
        hang_row(page, names, M, W - M, TOP + 10, y0 - 44, {1, 2} if page.rng.random() < .4 else ())
    card(page, M, y0, W - M, y1)
    page.put(title, M + 60, y0 + 75, DARK)
    if tall <= 330:
        name = names[0]
        hang(page, name, W - M - 110, (TOP + y0) / 2, min(1.6, size_in(name, 260, max(90, tall - 30))), CORAL)
    if note:
        say(page, note, M, foot + 36, STEEL, shadow=None)


def takeaway_card(page):
    """The line, a tidy wall, and a card with the question and the sources."""
    y = heading(page, 420, 118)
    sites = page.fit(page.source_line(), "narrow", INNER - 104, 100, 40, may_cut=True) if page.sources else None
    ask = page.fit(page.note, "slab-soft", INNER - 104, 260, 65, 40, lead=1.18) if page.note else None
    tall = 56 + (ask.height if ask else 0) + (30 if ask and sites else 0) + (sites.height if sites else 0) + 52
    top = FOOT - 20 - tall
    if ask or sites:
        card(page, M, top, W - M, FOOT - 20)
        at = top + 56
        if ask:
            at = page.put(ask, M + 52, at, DARK) + 30
        if sites:
            page.put(sites, M + 52, at, DARK)
    else:
        top = FOOT
    if top - y > 130:
        names = page.pick(7 if top - y < 380 else 5, page.title)
        hang_row(page, names, M - 10, W - M + 10, y + 50, top - 44, {i for i in range(len(names)) if i % 3})


DRAW = {
    "question": [question_box, question_wall],
    "answer": [answer_heap, answer_shelf],
    "amounts": [amounts_tapes],
    "part": [part_wall],
    "before_after": [before_after_pencils],
    "steps": [steps_rows],
    "statement": [statement_poster],
    "takeaway": [takeaway_card],
}
