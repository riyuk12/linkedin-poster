"""Library: walnut, brass and typed cards. One shelf runs through the whole story and a book stands on every edge between
two slides. Numbers are books as thick as the value, or card drawers pulled out to scale; X of Y is a wall of drawers."""

import math
import random
from functools import lru_cache

from ..kit import FACES, H, INNER, M, TOP, W, S, arc, bezier, contrast, mix, width
from ._craft import SIGNS, Layer, cast, limb, move, round_box, shadow, sign, turned

FITS = "stories about memory, context, documents, search, knowledge, training data, rules and what is worth keeping."
AVOID = "launches, races and anything that must feel fast and new, because it feels old on purpose."
FOOT_INK = "#E9D6AE"

FACES.setdefault("book", ("YoungSerif.ttf", {}))
FACES.setdefault("typed", ("CourierPrime-Bold.ttf", {}))

WALNUT, GRAIN, NIGHT, SHADE = "#55291A", "#4B2215", "#241009", "#160803"
OAK, OAK_L, OAK_D, OAK_GRAIN = "#8E5532", "#B87A4A", "#5A3019", "#7D4828"
CREAM, PAPER, INK, STEEL = "#F8ECD0", "#F8ECD0", "#1E0F08", "#B9C4C4"
BRASS, BRASS_L, BRASS_D = "#DDAE4A", "#F7DC92", "#8F6420"
TEAL, RED, MUSTARD, BLUE = "#3C9688", "#DC6046", "#E0A63C", "#7391CE"
CLOTH = (TEAL, RED, MUSTARD, BLUE)
STAMP = "#B8321F"
BASE = 1168  # the shelf that runs through the story
BOARD = 38


def _wood(page, x0, y0, x1, y1, light, dark, seed, gap=(9, 24)):
    """Wood with fine wavy grain. The two tones must be close where text goes."""
    page.rect(x0, y0, x1, y1, light)
    rnd = random.Random(seed)
    a, b, y = rnd.uniform(0, 6), rnd.uniform(0, 6), y0 + rnd.uniform(4, 14)
    while y < y1 - 6:
        far, thick = min(rnd.uniform(1, 4), (y1 - y0) / 9), rnd.choice((1.2, 1.6, 2.2, 4))
        line = [(x, min(y1 - 1, max(y0 + 1, y + far * math.sin(x / 230 + a + y / 90) + far * .5 * math.sin(x / 83 + b + y / 60))))
                for x in [*range(int(x0), int(x1), 16), x1]]
        page.poly(line + [(x, min(y1, v + thick)) for x, v in line[::-1]], dark)
        y += rnd.uniform(*gap)


def ground(page):
    _wood(page, 0, 0, W, H, WALNUT, GRAIN, page.seed + page.n)


# --- Books ---

def _ink(colour):
    return INK if contrast(INK, colour) > contrast(CREAM, colour) else CREAM


def lying(page, x0, x1, y0, y1, colour, mark="book"):
    """A book that lies down, its spine to the reader. Its height is exact."""
    tall = y1 - y0
    shadow(page, [(x0, y0), (x1, y0), (x1, y1), (x0, y1)], SHADE, 12, 5, 5, .6)
    page.rect(x0, y0, x1, y1, colour, min(9, tall / 3), mark=mark)
    if tall < 12:
        return
    page.rect(x0 + 5, y1 - (9 if tall > 90 else 4), x1 - 5, y1 - 1, mix(colour, INK, .3), 3)
    page.rect(x0 + 5, y0 + 1, x1 - 5, y0 + (6 if tall > 90 else 3), mix(colour, "#FFFFFF", .32), 3)
    for x, thick in ((x0 + 22, 6), (x0 + 33, 3), (x1 - 28, 6), (x1 - 36, 3)):
        page.rect(x, y0 + 1, x + thick, y1 - 1, INK)


def spine(page, x0, x1, floor, tall, colour, name="", mark="book", lean=0):
    """A book that stands on the shelf, its spine to the reader."""
    wide, top = x1 - x0, floor - tall
    if lean:
        sheet = Layer(wide + 4, tall + 4)
        _spine(sheet, 2, 2, wide, tall, colour, name)
        picture = turned(sheet.im, lean)
        a = math.radians(abs(lean))
        x, y = (x0 + x1) / 2, floor + 1 - (tall * math.cos(a) + wide * math.sin(a)) / 2
        cast(page, picture, x, y, SHADE, 10, 4, 5, .6, floor)
        page.paste(picture, x, y, mark if 0 <= x0 and x1 <= W else "")
        return
    page.rect(x1, top + 14, x1 + 9, floor, SHADE)
    page._mark(mark if 0 <= x0 and x1 <= W else "", colour, None, (x0, top, x1, floor))
    _spine(page, x0, top, wide, tall, colour, name)


def _spine(sheet, x, y, wide, tall, colour, name):
    sheet.rect(x, y, x + wide, y + tall, colour, min(10, wide / 4))
    sheet.rect(x, y + tall - 12, x + wide, y + tall, colour)
    sheet.rect(x + wide * .78, y + 8, x + wide, y + tall, mix(colour, INK, .3), 3)
    for at, thick in ((.1, 5), (.13, 3), (.84, 3), (.87, 5)):
        sheet.rect(x, y + tall * at, x + wide, y + tall * at + thick, INK)
    if name and wide > 54:
        sign(sheet, name, x + wide * .47, y + tall * .62, wide * .62, INK)
        sheet.rect(x + wide * .2, y + tall * .22, x + wide * .74, y + tall * .22 + 7, INK, 3)
        sheet.rect(x + wide * .2, y + tall * .28, x + wide * .6, y + tall * .28 + 7, INK, 3)


def books(page, x0, x1, floor, tall, names=(), gap=None):
    """A row of standing books. gap: (from, to) stays empty, and the book before it leans into it."""
    rnd, x, i, names = page.rng, x0, page.rng.randrange(4), list(names)
    last = None
    while x < x1 - 34:
        if gap and gap[0] <= x < gap[1]:
            x = gap[1]
            continue
        wide = rnd.choice((44, 56, 66, 84, 96))
        limit = gap[0] if gap and x < gap[0] else x1
        if x + wide > limit - 26:
            wide = limit - x
        high = tall * rnd.uniform(.72, 1)
        colour = CLOTH[i % 4]
        if colour == last:
            i += 1
            colour = CLOTH[i % 4]
        if gap and limit == gap[0] and x + wide >= gap[0] - 1 and wide < 100:
            spine(page, x + 14, x + 14 + wide, floor, high * .92, colour, names.pop(0) if names and wide > 70 else "", lean=9)
        else:
            spine(page, x, x + wide - 2, floor, high, colour, names.pop(0) if names and wide > 62 else "")
        last, x, i = colour, x + wide, i + rnd.choice((1, 1, 2, 3))


# --- The shelf ---

def board(page, x0, x1, floor, thick=BOARD):
    shadow(page, [(x0, floor), (x1, floor), (x1, floor + thick), (x0, floor + thick)], SHADE, 0, 13, 6, .6)
    page.rect(x0, floor, x1, floor + thick, OAK_L, mark="shelf")
    _wood(page, x0, floor + 5, x1, floor + thick, OAK, OAK_GRAIN, page.seed + int(floor), (7, 13))
    page.rect(x0, floor + thick - 5, x1, floor + thick, OAK_D)


def base(page, x1=W):
    """The shelf that runs through the story, with a book on each edge between two slides."""
    board(page, 0, x1, BASE)
    for edge, x in ((page.left, 0), (page.right, W)):
        if edge is not None and x <= x1:
            rnd = random.Random(int(edge * 1e9))
            spine(page, x - 32, x + 32, BASE, rnd.uniform(150, 215), rnd.choice(CLOTH))


# --- Things: books with a picture on the cover, and what else lives on a desk ---

def _lamp(c):
    shade = bezier((-88, -122), (-80, -186), (-40, -196), (0, -196), 14) + bezier((0, -196), (40, -196), (80, -186), (88, -122), 14)
    return [(BRASS_D, round_box(-7, -130, 7, -14, 3)), (BRASS, round_box(-7, -130, 1, -14, 3)), (BRASS, bezier((-56, 0), (-54, -26), (54, -26), (56, 0), 20)), (BRASS_D, round_box(-58, -8, 58, 0, 4)),
            ("#FFF3C4", round_box(-60, -130, 60, -112, 8)), ("#4FA06A", shade), ("#357A4C", [(40, -193), *[p for p in shade if p[0] > 40], (46, -122)]), (BRASS, round_box(-92, -128, 92, -116, 5)),
            (BRASS, arc(0, -194, 10, 0, 360, 20)), (BRASS_D, limb([(52, -114), (52, -78)], 3, 3)), (BRASS, arc(52, -74, 6, 0, 360, 16))]


def _inkwell(c):
    feather = bezier((-6, -76), (10, -140), (46, -196), (84, -204), 20) + bezier((84, -204), (90, -150), (44, -104), (2, -74), 20)
    return [(CREAM, feather), (mix(CREAM, INK, .25), limb(bezier((-10, -60), (8, -120), (40, -168), (78, -200), 20), 6, 3)),
            (c, round_box(-52, -70, 44, 0, 16)), (mix(c, INK, .3), round_box(16, -66, 44, -4, 12)), (INK, round_box(-26, -88, 18, -66, 5)), (CREAM, round_box(-40, -48, 8, -18, 4)), (INK, round_box(-32, -38, 0, -32, 2))]


def _hourglass(c):
    left = bezier((-46, -178), (-46, -120), (-8, -112), (-7, -100), 16) + bezier((-7, -100), (-8, -88), (-46, -80), (-46, -22), 16)
    glass = left + [(-x, y) for x, y in left[::-1]]
    sand = [(-34, -140), (34, -140), *bezier((34, -140), (28, -120), (6, -112), (0, -100), 10), *bezier((0, -100), (-6, -112), (-28, -120), (-34, -140), 10)]
    return [(BRASS, round_box(-62, -186, -50, -14, 3)), (BRASS, round_box(50, -186, 62, -14, 3)), ("#DCE7E4", glass), (MUSTARD, sand), (MUSTARD, [(-40, -22), (-24, -46), (0, -58), (24, -46), (40, -22)]),
            (MUSTARD, round_box(-2, -104, 2, -40, 1)), (BRASS, round_box(-68, -200, 68, -176, 6)), (BRASS, round_box(-68, -24, 68, 0, 6))]


def _pile(c):
    out, y = [], 0
    for wide, tall, colour, dx in ((92, 58, c, 0), (80, 46, *[(k, 8) for k in CLOTH if k != c][0]), (86, 52, *[(k, -5) for k in CLOTH if k != c][1]), (66, 34, *[(k, 4) for k in CLOTH if k != c][2])):
        out += [(colour, round_box(dx - wide, y - tall, dx + wide, y, 6)), (mix(colour, INK, .3), round_box(dx - wide, y - 8, dx + wide, y, 4)),
                (INK, round_box(dx - wide + 14, y - tall, dx - wide + 20, y, 0)), (INK, round_box(dx + wide - 20, y - tall, dx + wide - 14, y, 0))]
        y -= tall
    return out


def _typewriter(c):
    keys = [(CREAM, arc(x, y, 8, 0, 360, 16)) for y, xs in ((-46, range(-60, 61, 20)), (-24, range(-70, 71, 20))) for x in xs]
    return [(CREAM, [(-54, -204), (54, -204), (54, -110), (-54, -110)]), (INK, round_box(-40, -190, 30, -184, 2)), (INK, round_box(-40, -174, 38, -168, 2)), (INK, round_box(-40, -158, 10, -152, 2)),
            (BRASS_D, round_box(-104, -138, 104, -116, 9)), (c, [(-84, -124), (84, -124), (104, -8), (-104, -8)]), (mix(c, INK, .3), [(60, -124), (84, -124), (104, -8), (74, -8)]),
            (INK, round_box(-62, -112, 62, -76, 8)), (BRASS, round_box(-108, -12, 108, 0, 5)), *keys]


def _candle(c):
    return [("#FFD36A", bezier((0, -204), (22, -180), (16, -158), (0, -154), 12) + bezier((0, -154), (-16, -158), (-22, -180), (0, -204), 12)), (INK, round_box(-1.5, -160, 1.5, -146, 1)),
            (CREAM, round_box(-20, -148, 20, -44, 4)), (mix(CREAM, INK, .2), round_box(8, -146, 20, -44, 3)), (BRASS, round_box(-32, -50, 32, -36, 5)), (BRASS_D, round_box(-9, -38, 9, -12, 2)),
            (BRASS, bezier((-64, 0), (-56, -22), (56, -22), (64, 0), 16)), (BRASS_D, round_box(-66, -6, 66, 0, 3)), (BRASS, arc(66, -30, 18, -130, 150, 24) + arc(66, -30, 11, 150, -130, 24))]


OWN = {"lamp": (_lamp, "light shine clear"), "inkwell": (_inkwell, "sign poem novel"), "hourglass": (_hourglass, "patien slow deadline"), "pile": (_pile, "pile heap many collect"),
       "typewriter": (_typewriter, "type letter novel journalis"), "candle": (_candle, "night dark")}
OBJECTS = {**{name: words for name, (_, words) in OWN.items()}, **SIGNS}
NEUTRAL = tuple(OWN)


@lru_cache(maxsize=10)
def _thing(name, colour, size):
    """A book that faces the reader, or something from the desk."""
    if name in OWN:
        k, parts = size / 204, OWN[name][0](colour)
        half = max(abs(x) for _, points in parts for x, _ in points) * k + 2
        sheet = Layer(2 * half, size + 4)
        for tone, points in parts:
            sheet.poly(move(points, half, size + 2, k), tone)
        return sheet.im
    w = size * .74
    sheet = Layer(w + 14, size + 4)
    x0, x1, y0, y1 = 2, 2 + w, 2, size + 2
    sheet.rect(x0 + 2, y1 - size * .035, x1 + 9, y1, colour, 3)  # the back cover
    sheet.rect(x0 + 5, y0 + 5, x1 + 5, y1 - size * .012, PAPER, 2)  # the pages
    sheet.rect(x0, y0, x1, y1 - size * .035, colour, size * .03)
    sheet.rect(x0, y0, x0 + w * .13, y1 - size * .035, mix(colour, INK, .1), size * .03)
    sheet.rect(x0 + w * .125, y0, x0 + w * .145, y1 - size * .035, INK)
    a, b, c, d, t = x0 + w * .24, y0 + size * .08, x1 - w * .1, y1 - size * .115, max(2, size * .012)
    for box in ((a, b, c, b + t), (a, d - t, c, d), (a, b, a + t, d), (c - t, b, c, d)):
        sheet.rect(*box, INK)
    sign(sheet, name, (a + c) / 2, (b + d) / 2, w * .5, INK)
    return sheet.im


@lru_cache(maxsize=128)
def _breadth(name):
    return _thing.__wrapped__(name, TEAL, 100).width / S / 100


def stand(page, name, x, floor, size, colour, mark=True):
    picture = _thing(name, colour, round(size))
    y = floor + 2 - size / 2
    cast(page, picture, x, y, SHADE, size * .06, size * .03, max(3, size * .035), .6, floor)
    whole = picture.width / 2 / S <= x <= W - picture.width / 2 / S
    page.paste(picture, x, y, "thing" if whole and mark else "")


def row(page, names, x0, x1, floor, size, start=0):
    room = (x1 - x0) / len(names)
    for i, name in enumerate(names):
        high = min(size, room * .9 / _breadth(name)) * (1, .88, .95, .84)[(i + start) % 4]
        stand(page, name, x0 + room * (i + .5), floor, high, CLOTH[(i + start) % 4])


# --- Drawers and cards ---

def pull(page, x, y, k):
    """A brass cup handle."""
    page.poly(move([(-46, -14), (46, -14), *arc(0, -14, 46, 0, 180, 24)], x, y, k), BRASS)
    page.poly(move([(-34, -10), (34, -10), *arc(0, -10, 34, 0, 180, 24)], x, y, k), BRASS_D)
    page.poly(move(round_box(-54, -26, 54, -10, 5), x, y, k), BRASS_L)


def front(page, x0, y0, x1, y1, name="", seed=0, plain=False):
    """The front of a drawer: a brass label holder and a handle."""
    page.rect(x0, y0, x1, y1, NIGHT)
    a, b, c, d = x0 + 5, y0 + 5, x1 - 5, y1 - 5
    _wood(page, a, b, c, d, OAK, OAK_GRAIN, page.seed + seed)
    page.poly([(a, b), (c, b), (c - 6, b + 6), (a + 6, b + 6), (a + 6, d - 6), (a, d)], OAK_L)
    page.poly([(c, d), (a, d), (a + 6, d - 6), (c - 6, d - 6), (c - 6, b + 6), (c, b)], OAK_D)
    tall, wide, x = y1 - y0, x1 - x0, (x0 + x1) / 2
    if x0 < 0:
        x = max(x, 0 + min(x1 * .5, 110))
    if x1 > W:
        x = min(x, W - min((W - x0) * .5, 110))
    high = min(tall * .36, 118)
    half = min(wide * .34, high * (.9 if name else 1.25), 160)
    y = y0 + tall * .36
    page.rect(x - half - 8, y - high / 2 - 8, x + half + 8, y + high / 2 + 8, BRASS, 6, mark="label holder", edge=PAPER)
    page.rect(x - half - 8, y + high / 2, x + half + 8, y + high / 2 + 8, BRASS_D, 5)
    page.rect(x - half, y - high / 2, x + half, y + high / 2, PAPER, 2)
    if name in SIGNS:
        sign(page, name, x, y, high * .78, INK)
    elif not plain:
        for i, long in enumerate((.7, .5)):
            page.rect(x - half * long, y - high * .16 + i * high * .28, x + half * long, y - high * .16 + i * high * .28 + max(5, high * .1), INK, 2)
    pull(page, x, y0 + tall * .76, min(1.15, tall / 215))


def index_card(wide, tall, name="", tint=PAPER, lines=3):
    """An index card as a picture, with a pictogram at its upper left."""
    sheet = Layer(wide, tall)
    sheet.rect(0, 0, wide, tall, tint, 5)
    top = 26
    if name in SIGNS:
        sign(sheet, name, 26 + 34, 14 + 34, 66, INK)
        for i, long in enumerate((.46, .32)):
            sheet.rect(114, 26 + i * 26, 114 + (wide - 140) * long, 36 + i * 26, INK, 3)
        top = 94
    sheet.rect(0, top, wide, top + 4, STAMP)
    for i in range(lines):
        y = top + 34 + i * 30
        if y < tall - 6:
            sheet.rect(0, y, wide, y + 2, STEEL)
    return sheet.im


# --- Words ---

def heading(page, tall=330, largest=106):
    return page.put(page.fit(page.title, "book", INNER, tall, largest, 44, lead=1.12, track=-8), M, TOP - 6, CREAM)


def under(page, text, y, tall=136, largest=44, gap=28):
    return page.put(page.fit(text, "typed", INNER, tall, largest, lead=1.18), M, y + gap, FOOT_INK) if text else y


def slip(page, text, floor, tall=136, largest=44):
    """The note, typed on a card in a brass holder on the shelf: (its upper edge, what draws it)."""
    if not text:
        return floor, lambda: None
    block = page.fit(text, "typed", INNER - 64, tall, largest, lead=1.16)
    top = floor - block.height - 56

    def draw():
        page.rect(M - 14, top, W - M + 14, floor, BRASS, 8, mark="holder")
        page.rect(M - 14, floor - 9, W - M + 14, floor, BRASS_D, 5)
        page.rect(M - 4, top + 10, W - M + 4, floor - 12, PAPER, 3)
        page.put(block, M + 24, top + 26, INK)
    return top, draw


# --- Question ---

def question_drawer(page):
    """One drawer of the catalogue is far too full."""
    y = under(page, page.note, heading(page, 560, 140), gap=32)
    top = y + 44
    free = BASE - top
    if free < 400:
        return _shelf(page, y)
    names = [n for n in page.pick(6, page.title) if n in SIGNS]
    rows = 3 if free > 600 else 2
    each, left, right = (free - 18) / rows, 236, W - 236
    page.rect(0, top, W, BASE, NIGHT)
    _wood(page, 0, top, W, top + 18, OAK_L, OAK, page.seed, (6, 9))
    upper = top + 18
    if rows == 3:
        for i in range(3):
            front(page, W * i / 3, upper, W * (i + 1) / 3, upper + each, names[3 + i] if len(names) > 3 + i else "", i)
        upper += each
    for r in range(2):
        front(page, -40, upper + r * each, left, upper + (r + 1) * each, "", r + 4)
        front(page, right, upper + r * each, W + 40, upper + (r + 1) * each, "", r + 7)
    page.rect(left, upper, right, BASE, SHADE)
    rim, rnd = BASE - min(260, 2 * each * .46), page.rng
    # Cards from the back to the front, each a little lower, so that every pictogram can be seen
    room = rim - upper
    many = max(2, min(5, int((room - 50) / 78)))

    def put(picture, x, top, tilt, mark=""):
        turn = turned(picture, tilt)
        y = top + picture.height / 2 / S
        cast(page, turn, x, y, "#3A1D0E", 0, 3, 3.5, .5)
        page.paste(turn, x, y, mark)
    for i in range(2):
        put(index_card(430 + 40 * i, 230), W / 2 + (18, -14)[i], upper + 34 + 22 * i, (1.2, -.8)[i], "" if i else "card")
    for i in range(many):
        side = 1 if i % 2 else -1
        name = names[(i + 1) % len(names)] if names else ""
        put(index_card(340, 230, name), W / 2 + side * rnd.uniform(74, 100), upper + 14 + i * (room - 70) / many, side * rnd.uniform(3, 7))
    for i, tint in enumerate(("#E9A48E", "#A5CDBF", PAPER)):
        put(index_card(500 + 14 * i, 150, "", tint, 0), W / 2 + (6, -5, 0)[i], rim - 34 + 11 * i, (.6, -.5, 0)[i])
    shadow(page, [(left - 28, rim), (right + 28, rim), (right + 28, BASE), (left - 28, BASE)], SHADE, 0, 0, 12, .8)
    front(page, left - 28, rim, right + 28, BASE + 6, names[0] if names else "", 11)
    base(page)


def _shelf(page, y, floor=BASE):
    """What fits under a long text: things on the shelf."""
    base(page)
    size = min(300, floor - y - 44)
    count = 3 if size > 250 else 4 if size > 170 else 5
    row(page, page.pick(count, page.title + " " + page.note), 64, W - 64, floor, size, page.rng.randrange(4))


def question_gap(page):
    """Shelves full of books, and one place is empty."""
    y = under(page, page.note, heading(page, 560, 140), gap=32)
    free = BASE - y - 40
    if free < 230:
        return _shelf(page, y)
    rows = 2 if free > 480 else 1
    names = [n for n in page.pick(6, page.title) if n in SIGNS]
    each = free / rows
    base(page)
    for r in range(rows):
        floor = BASE - r * each
        if r:
            board(page, 0, W, floor, 26)
        hole = page.rng.uniform(420, 640)
        books(page, 44 if r == 0 and page.left is not None else -20, W - 44 if r == 0 and page.right is not None else W + 20, floor, min(330, each - 46),
              names[r::rows], (hole, hole + 170) if r == rows - 1 else None)


# --- Answer ---

def answer_card(page):
    """The answer is typed on the card that sticks out of an open drawer."""
    names = [n for n in page.pick(3, page.title + " " + page.note) if n in SIGNS]
    page.rect(0, 0, W, BASE, NIGHT)
    for r in range(4):
        for c in range(3):
            front(page, W * c / 3, -30 + r * 300, W * (c + 1) / 3, 270 + r * 300, "", r * 3 + c)
    title_room = INNER - 130
    note = page.fit(page.note, "typed", title_room, 176, 44, lead=1.2) if page.note else None
    title = page.fit(page.title, "book", title_room, 470 if note else 560, 140, 49, lead=1.1, track=-8)
    rim = BASE - 262
    tall = 150 + title.height + (note.height + 60 if note else 0) + 60
    top = max(72, rim - max(tall, 470))
    page.rect(100, top - 26, W - 100, BASE, SHADE, 10)
    for tilt, dy, tint in ((-3.4, 34, "#E9A48E"), (2.6, 20, "#A5CDBF")):
        picture = turned(index_card(840, rim - top + 40, "", tint, 0), tilt)
        cast(page, picture, W / 2, (top + rim) / 2 + dy, SHADE, 4, 8, 6, .6)
        page.paste(picture, W / 2, (top + rim) / 2 + dy)
    x0, x1 = 104, W - 104
    shadow(page, [(x0, top), (x1, top), (x1, rim + 30), (x0, rim + 30)], SHADE, 6, 8, 8, .7)
    page.rect(x0, top, x1, rim + 30, PAPER, 7, mark="card", edge=SHADE)
    page.rect(x0, top + 66, x1, top + 71, STAMP)
    space = rim - top - 71 - title.height - (note.height + 44 if note else 0)
    y = page.put(title, x0 + 36, top + 71 + space * .42, INK)
    if note:
        page.put(note, x0 + 36, y + 44, STAMP)
    shadow(page, [(40, rim), (W - 40, rim), (W - 40, BASE), (40, BASE)], SHADE, 0, 0, 14, .8)
    front(page, 40, rim, W - 40, BASE + 6, names[0] if names else "", 20)
    base(page)


def answer_piles(page):
    """The same book again and again, in piles that only get higher."""
    y = under(page, page.note, heading(page, 470, 140), gap=32)
    free = BASE - y - 40
    if free < 330:
        return _shelf(page, y)
    base(page)
    rnd = page.rng
    name = next((n for n in page.pick(4, page.title + " " + page.note) if n in SIGNS), "")
    colour = rnd.choice(CLOTH)
    for i, part in enumerate((.42, .7, 1)):
        x, at, top = (226, 540, 852)[i], BASE, BASE - min(free, 760) * part
        while at - top > 30:
            thick = min(rnd.choice((48, 58, 70)), at - top)
            if at - top - thick < 34:
                thick = at - top
            dx, half = rnd.uniform(-15, 15), rnd.uniform(122, 142)
            lying(page, x + dx - half, x + dx + half, at - thick, at, colour, "book" if at == BASE else "")
            if name:
                sign(page, name, x + dx, at - thick / 2, thick * .72, INK)
            at -= thick


# --- Data ---

def _stack(page, y, floor):
    """All values as one stack of books, each as thick as its value. False when one of them would be too thin for its words."""
    top = y + 34
    space = floor - top - 26 - 34
    total = sum(i.number for i in page.items)
    rate = min(space, 640) / total
    if space < 300 or min(i.number for i in page.items) * rate < 52 or len(page.items) > 4:
        return False
    wide, lines = 800, []
    for i, item in enumerate(page.items):
        thick, room = item.number * rate, wide - 120
        done = None
        for size in (72, 65, 59, 54, 49, 44, 40, 36):
            if size > thick * .87 - 9:  # room for the letters that go below the line
                continue
            used = width(item.value, "book", size) + width(item.label, "book", size) + 40
            if used > room:
                continue
            if not item.detail:
                done = (size, 0)
            elif thick > size + 36 + 40 and width(item.detail, "typed", 36) + width(item.value, "book", size) + 24 <= room:
                done = (size, 2)
            elif used + 24 + width(item.detail, "typed", 36) <= room:
                done = (size, 1)
            if done:
                break
        if not done:
            return False
        lines.append(done)
    # The case
    x0, x1 = 50, W - 50
    page.rect(x0, top, x1, floor, NIGHT)
    page.rect(x0 + 22, top + 24, x1 - 22, top + 44, SHADE)
    for a, b in ((x0, x0 + 24), (x1 - 24, x1)):
        page.rect(a, top, b, floor, OAK)
        page.rect(a, top, a + 4, floor, OAK_L)
        page.rect(b - 4, top, b, floor, OAK_D)
    _wood(page, x0 - 10, top, x1 + 10, top + 26, OAK, OAK_GRAIN, page.seed + 3, (6, 10))
    page.rect(x0 - 10, top, x1 + 10, top + 5, OAK_L)
    at = floor
    for i in range(len(page.items) - 1, -1, -1):  # from the ground up, so that the first value is on top, as it is read
        item, (size, way) = page.items[i], lines[i]
        thick, dx, colour = item.number * rate, (0, 16, -12, 20)[i % 4], CLOTH[(i + page.seed) % 4]
        a, b = W / 2 - wide / 2 + dx, W / 2 + wide / 2 + dx
        lying(page, a, b, at - thick, at, colour)
        page.scale(item, thick)
        middle, ink = at - thick / 2, _ink(colour)
        label, value = page.fit(item.label, "book", wide, size, size, size, lines=1), page.fit(item.value, "book", wide, size, size, size, lines=1)
        shift = 24 if way == 2 else 0
        page.put(label, a + 56, middle - size / 2 - shift, ink)
        page.put(value, b - 56, middle - size / 2 - shift, ink, "r")
        if way:
            detail = page.fit(item.detail, "typed", wide, 36, 36, 36, lines=1)
            page.put(detail, a + 56 if way == 2 else a + 56 + label.width + 24, middle + size / 2 - shift + 2 if way == 2 else middle - 14, ink)
        at -= thick
    return True


def _piles(page, y, floor, largest):
    """Every value as a pile of books of exactly that height, with its words above. False when the words are too long."""
    count, gap = len(page.items), 30
    room = (INNER + 16 - gap * (count - 1)) / count
    texts = []
    for item in page.items:
        value = page.fit(item.value, "book", room, 150, largest, 49, lines=1, track=-8)
        label = page.fit(item.label, "book", room, 120, 54, 40, lead=1.1, lines=2)
        detail = page.fit(item.detail, "typed", room, 90, 36, 36, lead=1.12, lines=2) if item.detail else None
        long = [w for w in item.detail.split() if width(w, "typed", 36) > room] + [w for w in item.label.split() if width(w, "book", 40) > room]
        if value.cut or label.cut or (detail and detail.cut) or long:
            return False
        texts.append((value, label, detail))
    high = max(v.height + 8 + n.height + (d.height + 8 if d else 0) for v, n, d in texts)
    top = y + 34 + high + 30
    if floor - top < 240:
        return False
    top = max(top, floor - 560)
    most = max(i.number for i in page.items)
    for i, (item, (value, label, detail)) in enumerate(zip(page.items, texts)):
        x, long = M - 8 + room / 2 + i * (room + gap), (floor - top) * item.number / most
        rnd, at, end = random.Random(page.seed + i), floor, floor - long
        half, k = min(room * .42, 190), i * 2 + page.seed
        while at - end > .5:
            thick = min(rnd.choice((44, 54, 66)), at - end)
            if at - end - thick < 22:
                thick = at - end
            dx = rnd.uniform(-9, 9)
            lying(page, x + dx - half, x + dx + half, at - thick, at, CLOTH[k % 4], "book" if at == floor else "")
            at, k = at - thick, k + 1
        page.scale(item, long)
        a = page.put(value, x, y + 34, BRASS_L, "m") + 8
        a = page.put(label, x, a, CREAM, "m") + 8
        if detail:
            page.put(detail, x, a, FOOT_INK, "m")
    return True


def _unit(most, long, pitch=11):
    raw = most * pitch / long
    power = 10 ** math.floor(math.log10(raw))
    return next(power * k for k in (1, 2, 5, 10) if power * k >= raw * .999)


def _drawers(page, y, bottom):
    """Card drawers seen from above, pulled out as far as the value: room for long words."""
    rows, top = len(page.items), y + 28
    each = min(260, (bottom - top) / rows)
    top += (bottom - top - each * rows) / 2
    most = max(i.number for i in page.items)
    size = next(s for limit, s in ((230, 65), (180, 59), (150, 49), (132, 44), (0, 40)) if each > limit)

    def spare(item, size):
        return INNER - width(item.value, "book", size) - width(item.label, "book", size) - 50
    second = 0
    if any(i.detail and width(i.detail, "typed", 36) > spare(i, size) for i in page.items):
        size, second = min(size, 59 if each > 180 else 49 if each > 150 else 38), 42 if each > 150 else 36
    thick = max(16, min(86, each - size - second - 34))
    rate = INNER / most
    step = _unit(most, INNER) * rate
    for i, item in enumerate(page.items):
        at = top + i * each
        words = at if item.detail or not second else at + second * .6
        value = page.fit(item.value, "book", 460, size * 1.1, size, 36, lines=1)
        page.put(value, W - M, words, BRASS_L, "r")
        label = page.fit(item.label, "book", INNER - value.width - 30, size * 1.1, size, 36, lines=1)
        page.put(label, M, words, CREAM)
        if item.detail and second:
            page.put(page.fit(item.detail, "typed", INNER, 40, 36, 36, lines=1), M, at + size + 3, FOOT_INK)
        elif item.detail:
            text = page.fit(item.detail, "typed", spare(item, size) + 16, size, 40, 36, lines=1)
            page.put(text, M + label.width + 20, at + (size - text.size) * .62, FOOT_INK)
        up, long = at + size + second + 10, item.number * rate
        end = M + long
        page.rect(M - 12, up - 5, M, up + thick + 5, BRASS, 2, mark="cabinet")
        if long > 2:
            shadow(page, [(M, up), (end, up), (end, up + thick), (M, up + thick)], SHADE, 4, 5, 2.5 if each < 140 else 4, .6)
            page.rect(M, up, end, up + thick, OAK_L, 3, mark="drawer")
            rim = min(10, long * .3)
            if long > 40:
                page.rect(M, up + thick * .12, end - rim, up + thick * .88, SHADE)
                n = 1
                while n * step < long - rim - 2:
                    x = M + n * step
                    tab = n % 10 == 0
                    page.rect(x - step * .62, up + thick * (.04 if tab else .16), x - 1, up + thick * .84, CLOTH[n // 10 % 4] if tab else PAPER if n % 2 else "#DCCBA2")
                    n += 1
        page.scale(item, long)


def amounts_books(page):
    """Every value is a book, as thick as the value is large."""
    many = len(page.items) > 4
    y = heading(page, 170 if many else 230, 96)
    y = under(page, page.measure, y, 100, 38 if many else 40, 22)
    base(page)
    floor, note = slip(page, page.note, BASE, 140 if many else 170, 36 if many else 40)
    if not _stack(page, y, floor):
        _drawers(page, y, floor - 20)
    note()


def before_after_piles(page):
    """Two piles of books."""
    y = heading(page, 330, 106)
    y = under(page, page.measure, y, 100, 44, 24)
    base(page)
    floor, note = slip(page, page.note, BASE, 170, 44)
    if not _piles(page, y, floor, 118):
        _drawers(page, y, floor - 20)
    note()


def part_drawers(page):
    """A cabinet with a place for every unit. The part has its drawer; the rest are empty places."""
    y = heading(page, 230, 96)
    share, rest = page.items[0], page.items[1].label if len(page.items) > 1 else ""
    value = page.fit(share.value, "book", 460, 118, 118, 54, lines=1, track=-8)
    label = page.fit(share.label, "book", INNER - value.width - 28, max(value.size, 112), 59, lead=1.08)
    below = label.cut
    if below:
        label = page.fit(share.label, "book", INNER, 60, 54, lines=1)
    high = max(value.size, 0 if below else label.height)
    y += 24
    page.put(value, M - 2, y + (high - value.size) / 2, BRASS_L)
    if below:
        y = page.put(label, M, y + high + 6, CREAM) + 14
    else:
        page.put(label, M + value.width + 28, y + (high - label.height) * .55, CREAM)
        y += high + 16
    if rest:
        page.rect(M, y + 5, M + 58, y + 47, "#C09468", 4, mark="empty place")
        page.rect(M + 4, y + 9, M + 54, y + 43, SHADE, 2)
        text = page.fit(rest, "book", INNER - 80, 52, 44, 36, lines=1)
        y = page.put(text, M + 78, y + (52 - text.size) / 2, FOOT_INK) + 12
    base(page)
    floor, note = slip(page, page.note, BASE, 170, 40)
    room, tall, ratio = INNER + 20, floor - y - 22 - 34, 1.42

    def size(c):  # the width of one place
        return min(400, room / c, tall / math.ceil(page.whole / c) * ratio)
    best = max(range(1, min(page.whole, 25) + 1), key=size)
    full = [c for c in range(1, min(page.whole, 25) + 1) if page.whole % c == 0 and size(c) > .72 * size(best)]
    cols = max(full, key=size) if full else best
    wide, rows = size(cols), math.ceil(page.whole / cols)
    high = wide / ratio
    x0, top = W / 2 - cols * wide / 2, floor - 14 - rows * high
    shadow(page, [(x0 - 18, top - 18), (W - x0 + 18, top - 18), (W - x0 + 18, floor), (x0 - 18, floor)], SHADE, 10, 0, 8, .6)
    page.rect(x0 - 18, top - 18, W - x0 + 18, floor, OAK_D, 6)
    page.rect(x0 - 18, top - 18, W - x0 + 18, top - 10, OAK_L, 4)
    page.rect(x0 - 6, top - 6, W - x0 + 6, floor - 8, NIGHT)
    done, gap = int(page.part), max(1.5, wide * .035)
    for i in range(page.whole):
        a, b = x0 + wide * (i % cols) + gap, top + high * (i // cols) + gap
        c, d = a + wide - 2 * gap, b + high - 2 * gap
        if i >= done:
            t = max(1.5, wide * .018)
            page.rect(a, b, c, d, "#C09468", 2, mark="empty place")
            page.rect(a + t, b + t, c - t, d - t, SHADE, 1)
        if i < page.part:
            if i >= done:
                c = a + (c - a) * (page.part - done)
            page.rect(a, b, c, d, "#D59A5F", 2, mark="drawer" if i < done else "")
            page.rect(a, d - (d - b) * .1, c, d, OAK, 1)
            if i < done:
                w, h = c - a, d - b
                page.rect(a + w * .2, b + h * .17, c - w * .2, b + h * .52, PAPER, 1)
                if w > 60:
                    page.rect(a + w * .28, b + h * .3, c - w * .34, b + h * .37, INK)
                page.poly([(a + w * .36, b + h * .64), (c - w * .36, b + h * .64), *arc((a + c) / 2, b + h * .64, w * .14, 0, 180, 12)], OAK_D if w < 50 else BRASS_D)
    page.count_drawn(page.part, page.whole, "#D59A5F", SHADE, "outline")
    note()


# --- Words with pictures ---

def steps_tabs(page):
    """Guide cards in a drawer, one for each step, their tabs next to each other."""
    count = len(page.items)
    y = heading(page, 300 if count < 3 else 220, 106)
    base(page)
    rim = BASE - 92
    top = y + 40
    each = min(400, (rim - top) / count)
    top = rim - each * count
    x0, x1 = 44, W - 44
    tints = page.rng.sample(("#F3C1AE", "#BFDDD0", "#F2DA96", "#C9D6EE", PAPER), count)
    tabs = [page.fit(item.label, "book", 560, 80, 59 if each > 230 else 54, 40, lines=1) for item in page.items]
    page.rect(x0 - 10, top + tabs[0].size + 10, x1 + 10, BASE, SHADE)
    for i, (item, name, label) in enumerate(zip(page.items, page.step_objects(), tabs)):
        at, wide, tab = top + i * each, label.width + 68, label.size + 26
        # The tabs move from left to right, as in a real drawer
        left = x0 + 18 + (x1 - x0 - 36 - wide) * (i / (count - 1) if count > 1 else 0)
        shape = [(x0, at + tab), (left, at + tab), (left + 12, at + 6), (left + 22, at), (left + wide - 22, at), (left + wide - 12, at + 6), (left + wide, at + tab), (x1, at + tab), (x1, rim + 40), (x0, rim + 40)]
        shadow(page, shape, SHADE, 0, -5, 5, .45)
        page.poly(shape, tints[i], mark="" if i else "guide card")
        page.put(label, left + 34, at + 14, INK)
        page.rect(x0, at + tab, x1, at + tab + 4, mix(tints[i], INK, .22))
        room = each - tab - 4
        size = min(150, room - 34)
        if name in SIGNS:
            sign(page, name, x0 + 112, at + tab + room / 2, size, INK)
        else:
            page.paste(_thing(name, RED, round(size)), x0 + 112, at + tab + room / 2, "")
        x = x0 + 218
        text = page.fit(item.detail, "typed", x1 - 32 - x, room - 22, 44, lead=1.16)
        page.put(text, x, at + tab + (room - text.height) / 2, INK)
    front_y = rim
    shadow(page, [(x0 - 26, front_y), (x1 + 26, front_y), (x1 + 26, BASE), (x0 - 26, BASE)], SHADE, 0, 0, 10, .7)
    _wood(page, x0 - 26, front_y, x1 + 26, BASE, OAK, OAK_GRAIN, page.seed + 9)
    page.rect(x0 - 26, front_y, x1 + 26, front_y + 8, OAK_L)
    page.rect(x0 - 26, BASE - 8, x1 + 26, BASE, OAK_D)
    pull(page, W / 2, front_y + 58, 1.0)


def statement_book(page):
    """The sentence, and an open book about it."""
    y = under(page, page.note, heading(page, 620, 118), 230, 44, 36)
    free = BASE - y - 30
    if free < 250:
        return _shelf(page, y)
    base(page)
    names = page.pick(3, page.title + " " + page.note)
    name = next((n for n in names if n in SIGNS), "")
    k = min(1.12, free / 400)
    x, floor = W / 2, BASE

    def at(points):
        return [(x + a * k, floor + b * k) for a, b in points]
    # Covers, a block of pages on each side, and the two open pages
    page.poly(at([(-392, -8), (-404, -300), (0, -262), (404, -300), (392, -8), (0, 0)]), RED, mark="cover")
    for i in range(3):
        d = 12 - 5 * i
        for s in (-1, 1):
            page.poly(at([(0, -14 - d * .3), *[(s * a, b + 10 - i * 5) for a, b in bezier((0, -40), (120, -66), (270, -58), (376 + d, -36), 20)],
                          *[(s * a, b - 2 - i * 2) for a, b in bezier((384 + d, -302), (270, -330), (120, -322), (0, -280), 20)]]), ("#CDB98A", "#E3D2A8", PAPER)[i])
    page.poly(at([(0, -280), *bezier((0, -280), (20, -300), (44, -306), (70, -309), 8), *bezier((70, -58), (44, -56), (20, -48), (0, -32), 8)]), "#E3D2A8")
    page.rect(x - 2, floor - 280 * k, x + 2, floor - 18 * k, "#B9A06A")
    if name:
        sign(page, name, x - 200 * k, floor - 186 * k, 170 * k, INK)
    for i in range(6):
        long = (240, 262, 214, 252, 262, 150)[i] * k
        a = floor - (262 - i * 34) * k
        page.poly([(x + 84 * k, a - 4 * k), (x + 84 * k + long, a - 10 * k), (x + 84 * k + long, a - 1 * k), (x + 84 * k, a + 5 * k)], mix(INK, PAPER, .42) if i else STAMP)
    page.poly(at([(0, -276), (16, -284), (20, -4), (10, 14), (0, -2)]), STAMP)  # a ribbon


def takeaway_lamp(page):
    """The lamp is on, and what matters lies ready."""
    y = heading(page, 440, 118)
    if page.note:
        y = page.put(page.fit(page.note, "typed", INNER, 230, 49, 38, lead=1.2), M, y + 34, FOOT_INK)
    if page.sources:
        y = page.put(page.fit(page.source_line(), "typed", INNER, 90, 36, may_cut=True), M, y + 32, BRASS_L)
    base(page, 1010)
    free = BASE - y - 34
    if free < 130:
        return
    size = min(430, free)
    x = 800
    # The light falls down from the shade; it stays below the text
    shade, k = BASE - size * .62, size / 204
    for i in range(20):
        half = (200 - i * 6.6) * k
        page.poly([(x - (76 - i) * k, shade), (x + (76 - i) * k, shade), (min(1010, x + half), BASE), (max(-10, x - half), BASE)], mix(WALNUT, "#F4C668", .02 + .0165 * i))
    names = page.pick(3, page.title)
    stand(page, "lamp", x, BASE, size, TEAL, mark=False)  # it stands in its own light
    room = x - 110 * k - 70
    if room > 120:
        high = min(260, free * .62)
        row(page, names[:2 if room > 330 else 1], 50, 50 + room, BASE, high, page.rng.randrange(4))


DRAW = {
    "question": [question_drawer, question_gap],
    "answer": [answer_card, answer_piles],
    "amounts": [amounts_books],
    "part": [part_drawers],
    "before_after": [before_after_piles],
    "steps": [steps_tabs],
    "statement": [statement_book],
    "takeaway": [takeaway_lamp],
}
