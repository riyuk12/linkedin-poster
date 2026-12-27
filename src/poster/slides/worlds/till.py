"""Till: a discount shop. One paper tape runs through the whole story as the edge of the shelf. The things of the story
are groceries with a picture on the label, numbers are receipts of exactly the right length, and X of Y is a stamp card."""

import math
import random
from functools import lru_cache

from ..kit import FACES, H, INNER, M, TOP, W, S, arc, bezier, mix, width
from ._craft import SIGNS, Layer, cast, limb, move, round_box, shadow, sign, spin, turned

FITS = "stories about cost: prices, tokens, budgets, limits, plans, buying or building, what something is really worth."
AVOID = "safety, health, law and people losing something, because a sale sign would be cynical there."
FOOT_INK = "#17120E"

FACES.setdefault("price", ("Archivo.ttf", {"wdth": 62, "wght": 900}))
FACES.setdefault("price-label", ("Archivo.ttf", {"wdth": 82, "wght": 800}))
FACES.setdefault("price-text", ("Archivo.ttf", {"wdth": 100, "wght": 600}))

YELLOW, INK, PAPER, PRINT, SHADE = "#FFD21F", "#17120E", "#FFFDF4", "#4B443A", "#A87600"
RED, BLUE, GREEN, PLUM = "#CE0E29", "#1D3F9E", "#0C6B45", "#6A1B4D"
WINE, SILVER, SILVER_D, WOOD, WOOD_D, PALE = "#960A1F", "#E6E1D3", "#A9A28F", "#E9AE66", "#A8651F", "#E9DDB8"
COLOURS = (RED, BLUE, GREEN, PLUM)
DARKER = {RED: WINE, BLUE: "#142C73", GREEN: "#084A30", PLUM: "#4A1236", INK: "#000000"}
BASE = 1168  # the shelf that runs through the story
TAPE = 64  # height of the paper tape on its edge


def ground(page):
    page.rect(0, 0, W, H, YELLOW)


# --- Shelf and paper ---

def base(page, x0=0, x1=W):
    """The shelf. Its edge is one long receipt, printed on from slide to slide, and a tin stands on each edge between two."""
    end = x1 if x1 >= W else x1 - 10
    shadow(page, [(x0, BASE), (x1, BASE), (x1, BASE + TAPE + 10), (x0, BASE + TAPE + 10)], SHADE, 0, 12, 5, .7)
    tape = [(x0, BASE + 10), (end, BASE + 10)]
    if x1 < W:  # torn off at the end of the story
        tape += [(end - (9 if i % 2 else 0), BASE + 10 + TAPE * i / 6) for i in range(1, 6)]
    page.poly([*tape, (end, BASE + 10 + TAPE), (x0, BASE + 10 + TAPE)], PAPER)
    rnd, at = random.Random(page.seed), 24
    while at < page.n * W + end - 40:  # the same print for the whole story, so it fits together at the edges
        bars = rnd.random() < .16
        run = [(rnd.choice((3, 5, 8)), rnd.choice((4, 6, 9))) for _ in range(22)] if bars else [(8, 11)] * rnd.randrange(8, 26)
        for thick, gap in run:
            x = at - page.n * W
            if x > x0 - 10 and x + thick < end - 14:
                low = .84 if bars else rnd.choice((.36, .5, .44, .58))
                page.rect(x, BASE + 10 + TAPE * .16, x + thick, BASE + 10 + TAPE * low, PRINT)
                if not bars:
                    page.rect(x, BASE + 10 + TAPE * .7, x + thick, BASE + 10 + TAPE * .84, PRINT)
            elif not bars:
                rnd.random()
            at += thick + gap
        at += 34
    page.rect(x0, BASE, x1, BASE + 12, INK, mark="shelf")
    for edge, x in ((page.left, 0), (page.right, W)):
        if edge is not None and x0 <= x <= x1:
            pick = random.Random(int(edge * 1e9))
            stand(page, pick.choice(("clock", "gear", "coins", "eye", "chip", "bulb", "key", "bell")), x, BASE, 92, pick.choice(COLOURS), kind="tin")


def _torn(x0, x1, y, step=13, deep=8):
    """A torn edge from x1 back to x0."""
    n = max(2, round((x1 - x0) / step))
    return [(x1 + (x0 - x1) * i / n, y - (deep if i % 2 else 0)) for i in range(n + 1)]


def burst(x, y, r, points=24, dent=.88, turn=0):
    """The star of a sale sticker."""
    return [(x + r * (1 if i % 2 else dent) * math.cos(math.radians(turn + i * 180 / points)),
             y + r * (1 if i % 2 else dent) * math.sin(math.radians(turn + i * 180 / points))) for i in range(2 * points)]


# --- Things: groceries. They stand on y = 0, up is negative, about 200 tall. ---

def _smooth(points, n=10):
    out, k = [], len(points)
    for i in range(k):
        four = points[i - 1], points[i], points[(i + 1) % k], points[(i + 2) % k]
        out += [tuple(.5 * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - d) * t * t + (3 * b - a - 3 * c + d) * t ** 3)
                      for a, b, c, d in zip(*four)) for t in (j / n for j in range(n))]
    return out


def _apple(c, d):
    body = _smooth([(0, -142), (42, -158), (84, -128), (86, -72), (52, -8), (18, -4), (0, -8), (-18, -4), (-52, -8), (-86, -72), (-84, -128), (-42, -158)])
    side = _smooth([(46, -150), (84, -128), (86, -72), (52, -8), (22, -5), (58, -60)])
    return [("#5B3A1C", limb([(0, -140), (6, -170), (18, -192)], 10, 8)), (GREEN, _smooth([(12, -168), (44, -200), (80, -188), (50, -164)])), (RED, body), (WINE, side),
            ("#F07A86", limb(arc(-34, -92, 34, 186, 250, 10), 11, 6))]


def _pear(c, d):
    body = _smooth([(0, -176), (30, -160), (38, -116), (70, -66), (56, -12), (0, -2), (-56, -12), (-70, -66), (-38, -116), (-30, -160)])
    side = _smooth([(24, -160), (38, -116), (70, -66), (56, -12), (14, -4), (40, -60)])
    return [("#5B3A1C", limb([(0, -172), (4, -188), (14, -204)], 9, 7)), ("#3B7A1E", body), ("#275614", side), ("#9CC76A", limb(arc(-26, -66, 26, 170, 246, 10), 10, 5))]


def _aubergine(c, d):
    body = _smooth([(-6, -158), (26, -150), (44, -100), (62, -50), (44, -8), (0, 0), (-44, -8), (-60, -50), (-40, -104)])
    side = _smooth([(20, -150), (44, -100), (62, -50), (44, -8), (10, -2), (34, -56)])
    return [(PLUM, body), (DARKER[PLUM], side), ("#B878A0", limb(arc(-16, -56, 28, 168, 236, 10), 10, 5)),
            (GREEN, [(-34, -128), (-28, -160), (-8, -168), (-6, -200), (10, -200), (10, -166), (32, -154), (36, -124), (16, -140), (2, -118), (-14, -140)])]


def _bread(c, d):
    crust, dark, pale = "#9A5218", "#6E3710", "#D99A55"
    body = _smooth([(-100, -30), (-92, -92), (-50, -118), (0, -122), (50, -118), (92, -92), (100, -30), (84, -2), (0, 0), (-84, -2)])
    cuts = [(pale, limb([(x - 14, -84), (x + 14, -112)], 13, 9)) for x in (-52, -12, 28, 66)]
    return [(crust, body), (dark, _smooth([(-98, -30), (0, -26), (98, -30), (84, -2), (0, 0), (-84, -2)])), *cuts]


def _milk(c, d):
    return [(SILVER, [(-54, 0), (-54, -128), (54, -128), (54, 0)]), (BLUE, [(-54, -128), (-34, -180), (34, -180), (54, -128)]), (DARKER[BLUE], [(20, -128), (34, -180), (54, -128)]),
            (BLUE, round_box(-40, -200, 40, -178, 3)), (BLUE, [(-54, 0), (-54, -74), *bezier((-54, -74), (-20, -100), (10, -44), (54, -78), 20), (54, 0)]),
            (BLUE, [(-54, -128), (-44, -128), (-44, 0), (-54, 0)]), (DARKER[BLUE], [(30, -128), (54, -128), (54, 0), (30, 0)]), (PAPER, arc(-8, -34, 17, 0, 360, 30))]


def _coffee(c, d):
    bag, dark = "#4A2C17", "#2C180B"
    bean = [(p[0] * .7, p[1]) for p in arc(0, 0, 25, 0, 360, 30)]
    return [(bag, [(-60, 0), (-66, -150), (-54, -176), (54, -176), (66, -150), (60, 0)]), (dark, [(28, -176), (54, -176), (66, -150), (60, 0), (32, 0)]),
            (dark, round_box(-56, -196, 56, -172, 4)), (WOOD, round_box(-66, -160, 66, -148, 3)), (PAPER, arc(-2, -76, 42, 0, 360, 40)),
            (bag, move(spin(bean, 28), -2, -76)), (PAPER, limb(spin([(-2, -98), (3, -84), (-7, -68), (-2, -54)], 28, -2, -76), 5, 5))]


def _basket(c, d):
    handle = arc(0, -104, 78, 180, 360, 40) + arc(0, -104, 66, 360, 180, 40)
    slots = [(PAPER, round_box(x - 6, y - 26, x + 6, y, 4)) for y in (-52, -14) for x in (-62, -37, -12, 13, 38)]
    return [(INK, handle), (RED, [(-96, -104), (96, -104), (76, 0), (-76, 0)]), (WINE, [(52, -104), (96, -104), (76, 0), (48, 0)]), *slots, (WINE, round_box(-104, -116, 104, -94, 8))]


def _bag(c, d):
    grips = arc(0, -146, 34, 180, 360, 30) + arc(0, -146, 25, 360, 180, 30)
    return [(INK, grips), (GREEN, [(-70, -148), (70, -148), (74, 0), (-74, 0)]), (DARKER[GREEN], [(34, -148), (70, -148), (74, 0), (38, 0)]), (PAPER, burst(-16, -70, 36, 14, .82))]


def _tag(c, d):
    shape = [(-62, 0), (-62, -120), (-32, -164), (32, -164), (62, -120), (62, 0)]
    return [(INK, limb([(0, -142), (10, -176), (40, -200)], 6, 6)), (RED, shape), (WINE, [(34, -161), (62, -120), (62, 0), (34, 0)]), (YELLOW, arc(0, -134, 12, 0, 360, 24)),
            (PAPER, round_box(-42, -92, 24, -78, 3)), (PAPER, round_box(-42, -66, 12, -52, 3)), (PAPER, round_box(-42, -30, 20, -20, 3))]


def _stamp(c, d):
    grip = [(-22, -58), (-12, -98), (-34, -146), (-26, -184), (26, -184), (34, -146), (12, -98), (22, -58)]
    return [(WOOD_D, _smooth(grip, 8)), ("#7A4512", _smooth([(4, -58), (4, -98), (16, -146), (12, -182), (26, -184), (34, -146), (12, -98), (22, -58)], 8)),
            (INK, round_box(-86, -64, 86, -26, 7)), (RED, round_box(-78, -26, 78, 0, 3))]


def _scissors(c, d):
    blade = [(-6, -112), (10, -108), (24, -204), (10, -196)]
    out = [(INK, [(-x, y) for x, y in blade]), (PRINT, blade)]
    for s in (-1, 1):
        out += [(RED if s < 0 else WINE, limb([(3 * s, -112), (-15 * s, -84)], 14, 14)), (RED if s < 0 else WINE, arc(24 * s, -44, 44, 0, 360, 40) + arc(24 * s, -44, 27, 360, 0, 40))]
    return [*out, (YELLOW, arc(0, -118, 6, 0, 360, 20))]


OWN = {
    "apple": (_apple, ""), "pear": (_pear, ""), "aubergine": (_aubergine, ""), "bread": (_bread, ""), "milk": (_milk, ""), "coffee": (_coffee, ""),
    "basket": (_basket, "basket collect choos choice pick"), "bag": (_bag, "buy shop carry"), "tag": (_tag, "label categor classif discount offer deal"),
    "stamp": (_stamp, "approv confirm sign accept"), "scissors": (_scissors, "cut trim shorten reduce remove less shrink"),
}
OBJECTS = {**{name: words for name, (_, words) in OWN.items()}, **SIGNS}
NEUTRAL = ("apple", "pear", "aubergine", "bread", "milk", "coffee")
KINDS = ("tin", "carton", "pouch", "jar")


@lru_cache(maxsize=10)
def _thing(name, colour, size, angle, kind):
    """A grocery as a picture; its middle is the middle of the thing."""
    if name in OWN:
        k, parts = size / 204, OWN[name][0](colour, DARKER.get(colour, colour))
        half = max(abs(x) for _, points in parts for x, _ in points) * k + 2
        sheet = Layer(2 * half, size + 4)
        for tone, points in parts:
            sheet.poly(move(points, half, size + 2, k), tone)
        return turned(sheet.im, angle)
    dark, h = DARKER[colour], size
    w = h * {"tin": .74, "carton": .72, "pouch": .8, "jar": .74}[kind]
    side = h * .12 if kind == "carton" else 0
    sheet = Layer(w + 2 * side + 4, h + 4)
    x0, x1, y0, y1 = side + 2, side + 2 + w, 2, h + 2
    if kind == "tin":
        oval = h * .055
        for y, tone in ((y1, dark), (y1 - h * .045, colour), (y0 + h * .13, SILVER_D)):
            sheet.poly([(x0 + w / 2 + a * w / 2, y - oval + b * oval) for a, b in arc(0, 0, 1, 0, 180, 30)] + [(x0, y0 + oval), (x1, y0 + oval)], tone)
        sheet.poly([(x0 + w * .74, y0 + h * .17), (x1, y0 + h * .13), (x1, y1 - h * .11), (x0 + w * .74, y1 - h * .062)], dark)
        sheet.poly([(x0 + w / 2 + a * w / 2, y0 + oval + b * oval) for a, b in arc(0, 0, 1, 0, 360, 60)], SILVER_D)
        sheet.poly([(x0 + w / 2 + a * w * .43, y0 + oval + b * oval * .7) for a, b in arc(0, 0, 1, 0, 360, 60)], SILVER)
        middle, r = (x0 + w / 2, y0 + h * .54), min(w * .4, h * .3)
    elif kind == "carton":
        rise = h * .08
        sheet.poly([(x0, y0 + rise), (x0 + side, y0), (x1 + side, y0), (x1, y0 + rise)], mix(colour, "#FFFFFF", .35))
        sheet.poly([(x1, y0 + rise), (x1 + side, y0), (x1 + side, y1 - rise), (x1, y1)], dark)
        sheet.rect(x0, y0 + rise, x1, y1, colour)
        sheet.rect(x0, y1 - h * .12, x1, y1 - h * .05, YELLOW)
        middle, r = (x0 + w / 2, y0 + h * .47), min(w * .4, h * .3)
    elif kind == "pouch":
        belly = [(x0 + w * .07, y0 + h * .1), (x1 - w * .07, y0 + h * .1), *bezier((x1 - w * .07, y0 + h * .1), (x1, y0 + h * .4), (x1, y1 - h * .2), (x1 - w * .03, y1), 14),
                 *bezier((x0 + w * .03, y1), (x0, y1 - h * .2), (x0, y0 + h * .4), (x0 + w * .07, y0 + h * .1), 14)]
        sheet.poly(belly, colour)
        sheet.poly([(x0 + w * .78, y0 + h * .1), *[p for p in belly if p[0] > x0 + w * .85], (x0 + w * .82, y1)], dark)
        sheet.rect(x0 + w * .04, y0, x1 - w * .04, y0 + h * .13, dark, 3)
        for i in range(9):
            x = x0 + w * (.1 + .1 * i)
            sheet.rect(x - 1, y0 + h * .02, x + 1, y0 + h * .11, colour)
        middle, r = (x0 + w / 2, y0 + h * .56), min(w * .38, h * .3)
    else:  # jar
        sheet.poly(round_box(x0, y0 + h * .14, x1, y1, h * .12), colour)
        sheet.poly(round_box(x0 + w * .76, y0 + h * .2, x1, y1 - h * .04, h * .1), dark)
        sheet.rect(x0 + w * .07, y0 + h * .13, x1 - w * .07, y0 + h * .2, dark)
        sheet.rect(x0 + w * .03, y0, x1 - w * .03, y0 + h * .15, INK, 5)
        sheet.rect(x0 + w * .03, y0 + h * .03, x1 - w * .03, y0 + h * .055, PRINT)
        middle, r = (x0 + w / 2, y0 + h * .59), min(w * .4, h * .3)
        sheet.rect(x0 + w * .1, middle[1] - r * .95, x1 - w * .1, middle[1] + r * .95, PAPER, 5)
    if kind != "jar":
        sheet.circle(*middle, r, PAPER)
    sign(sheet, name, *middle, r * 1.24, INK)
    return turned(sheet.im, angle)


@lru_cache(maxsize=256)
def _breadth(name, kind):
    """How wide a grocery is, as a part of its height; measured on a small one."""
    return _thing.__wrapped__(name, RED, 100, 0, kind).width / S / 100


def kind_of(page, name):
    return KINDS[(page.seed + sum(map(ord, name))) % len(KINDS)]


def stand(page, name, x, floor, size, colour, angle=0, kind="", mark=True):
    """A grocery on the shelf, its middle at x."""
    picture = _thing(name, colour, round(size), angle, kind or kind_of(page, name))
    a = math.radians(abs(angle))
    y = floor + 2 - (size * math.cos(a) + size * .74 * math.sin(a)) / 2
    cast(page, picture, x, y, SHADE, size * .05, size * .035, max(3, size * .03), .6, floor)
    whole = picture.width / 2 / S <= x <= W - picture.width / 2 / S  # else the edge of the slide cuts it
    page.paste(picture, x, y, "product" if whole and mark else "")


def fitting(page, name, size, room):
    """The size at which a grocery is not wider than the room."""
    return min(size, room / _breadth(name, kind_of(page, name)))


def row(page, names, x0, x1, floor, size, start=0):
    """Groceries side by side, not all of the same height."""
    room = (x1 - x0) / len(names)
    for i, name in enumerate(names):
        high = fitting(page, name, size, room * .92) * (1, .88, .95, .84)[(i + start) % 4]
        stand(page, name, x0 + room * (i + .5), floor, high, COLOURS[(i + start) % 4])


# --- Words ---

def heading(page, tall=330, largest=130):
    return page.put(page.fit(page.title, "price", INNER, tall, largest, 44, lead=1.02, track=4), M - 4, TOP - 10, INK)


def under(page, text, y, tall=130, largest=49, gap=26):
    return page.put(page.fit(text, "price-text", INNER, tall, largest, lead=1.22), M, y + gap, INK) if text else y


def bar(page, text, floor, tall=130, largest=49):
    """The note on a black price bar that stands on the shelf: (its upper edge, what draws it)."""
    if not text:
        return floor, lambda: None
    block = page.fit(text, "price-text", INNER - 76, tall, largest, lead=1.18)
    top = floor - block.height - 42

    def draw():
        page.rect(M - 16, top, W - M + 16, floor, INK, 8, mark="price bar")
        page.rect(M - 6, top + 6, W - M + 6, top + 10, PRINT, 2)
        page.put(block, M + 24, top + 22, PAPER)
    return top, draw


# --- Question ---

def _ribbon(page, path, back):
    """A strip of paper: its side view `path`, pulled back along `back`, printed on one side."""
    away, strips = 0, []
    for a, b in zip(path, path[1:]):
        step = math.dist(a, b)
        turn = (b[0] - a[0]) * back[1] - (b[1] - a[1]) * back[0]
        light = abs((b[1] - a[1]) * -.45 + (b[0] - a[0]) * .89) / step
        n = int((away + step) // 24)
        lines = n != int(away // 24) and n % 9 != 8 and turn < 0 and abs(turn) / step / math.hypot(*back) > .2
        strips.append(((a[0] + b[0]) * back[0] + (a[1] + b[1]) * back[1], a, b, turn < 0, light, (.36, .5, .28, .44)[n % 4] if lines else 0))
        away += step
    for _, a, b, front, light, long in sorted(strips, key=lambda s: s[0]):  # from the back to the front
        tone = mix("#CFC6AE", PAPER, min(1, .25 + light * .85)) if front else mix("#A99F85", "#DED5BD", light)
        b = (b[0] + (b[0] - a[0]) * .25, b[1] + (b[1] - a[1]) * .25)
        page.poly([a, b, (b[0] + back[0], b[1] + back[1]), (a[0] + back[0], a[1] + back[1])], tone)
        for p, q in ((.12, .12 + long), (.74, .88)) if long else ():
            page.stroke([(a[0] + back[0] * p, a[1] + back[1] * p), (a[0] + back[0] * q, a[1] + back[1] * q)], 7, PRINT, False)


def _even(path, step=6):
    """The same line with points at equal distances."""
    out, rest = [path[0]], 0
    for a, b in zip(path, path[1:]):
        far = math.dist(a, b)
        while rest + far >= step:
            t = (step - rest) / far
            a = (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
            out.append(a)
            far, rest = math.dist(a, b), 0
        rest += far
    return out


def question_till(page):
    """The till has started printing and does not stop."""
    y = under(page, page.note, heading(page, 560, 160), gap=30)
    free = BASE - y - 30
    if free < 330:
        return _shelf(page, y)
    base(page)
    k = min(1.45, free / 520)
    back = (168 * k, -84 * k)

    def at(x, up):
        return x, BASE - up * k
    x0, x1, top = 60, 60 + 284 * min(1.2, k + .1), BASE - 228 * k
    slot = (x0 + x1) / 2
    along = (930 - back[0] - slot) / 802  # so that the end stays on the slide
    path = bezier((slot, top), (slot, top - 86 * k), (slot - 8, top - 180 * k), (slot + 86 * along, top - 186 * k), 40)
    for bend in (((120, -8), (96, 230), (120, 330)), ((16, 74), (100, 70), (126, 0)), ((44, -120), (14, -240), (104, -246)),
                 ((102, -6), (40, 196), (90, 266)), ((40, 54), (92, 40), (110, -22)), ((18, -52), (40, -70), (76, -44))):
        p = path[-1]
        path += bezier(p, *[(p[0] + u * along, p[1] + v * k) for u, v in bend], 40)[1:]
    # The end lies down on the shelf
    p = path[-1]
    path += bezier(p, (p[0] + 40, p[1] + 26 * k), (p[0] + 40, BASE - 6), (p[0] + 90, BASE - 5), 24)[1:]
    path = [(min(x, W + 40), min(z, BASE - 4)) for x, z in path]
    shadow(page, [(x0, BASE - 6), (path[-1][0] + back[0], BASE - 6), (path[-1][0] + back[0], BASE - 60 * k), (x1, BASE - 60 * k)], SHADE, 0, 0, 9, .35, True)
    page.poly([(x1, top), (x1 + back[0], top + back[1]), (x1 + back[0], BASE + back[1]), (x1, BASE)], WINE)
    page.poly([(x0, top), (x0 + back[0], top + back[1]), (x1 + back[0], top + back[1]), (x1, top)], "#EC3A50")

    def lid(u, v):
        return x0 + (x1 - x0) * u + back[0] * v, top + back[1] * v
    page.poly([lid(.4, .03), lid(.4, .97), lid(.58, .97), lid(.58, .03)], INK)
    _ribbon(page, _even(path), back)
    page.rect(x0, top, x1, BASE, RED, mark="till")
    page.rect(x0, top, x1, top + 8 * k, "#F4596C")
    page.rect(x0 + 24 * k, top + 34 * k, x1 - 24 * k, top + 104 * k, INK, 7)
    for i in range(6):
        x = x1 - 24 * k - (30 + i * 34) * k
        if x > x0 + 34 * k:
            page.rect(x, top + 52 * k, x + 20 * k, top + 86 * k, YELLOW if i < 4 else PRINT, 3)
    for r in range(2):
        for c in range(5):
            wide = (x1 - x0 - 56 * k) / 5
            page.rect(x0 + 28 * k + c * wide, top + (128 + r * 42) * k, x0 + 18 * k + (c + 1) * wide, top + (160 + r * 42) * k, YELLOW if (r, c) == (1, 4) else PAPER, 6)


def _shelf(page, y, floor=BASE):
    """What fits under a long text: things on the shelf."""
    base(page)
    size = min(300, floor - y - 44)
    count = 3 if size > 250 else 4 if size > 170 else 5
    row(page, page.pick(count, page.title + " " + page.note), 70, W - 70, floor, size, page.rng.randrange(4))


def question_shelves(page):
    """Two or three shelves of the things the question is about, and one place is sold out."""
    y = under(page, page.note, heading(page, 560, 160), gap=30)
    free = BASE - y - 26
    rows = 2 if free > 430 else 1
    if rows == 1:
        return _shelf(page, y)
    base(page)
    each = free / rows
    size = min(210, each - 58)
    count = 5 if size > 170 else 6
    names, gone = page.pick(3, page.title), page.rng.randrange(count)
    start = page.rng.randrange(4)
    for r in range(rows):
        floor = BASE - r * each
        if r:
            shadow(page, [(0, floor), (W, floor), (W, floor + 22), (0, floor + 22)], SHADE, 0, 10, 4)
            page.rect(0, floor, W, floor + 22, PAPER)
            page.rect(0, floor, W, floor + 9, INK, mark="shelf")
            for i in range(count):
                page.rect(W * (i + .5) / count - 34, floor + 4, W * (i + .5) / count + 34, floor + 36, RED, 4)
                page.rect(W * (i + .5) / count - 22, floor + 14, W * (i + .5) / count + 10, floor + 25, PAPER, 2)
        for i in range(count):
            x = W * (i + .5) / count
            if (r, i) == (1, gone):
                continue  # sold out
            if r == 0 and not 60 < x < W - 60:
                continue
            j = (i // 2 + r) % len(names)
            stand(page, names[j], x, floor, fitting(page, names[j], size, W / count * .92), COLOURS[(j + start) % 4])


# --- Answer ---

def answer_sticker(page):
    """The answer is the sale sticker, in front of shelves that are full of the same thing."""
    name = page.pick(1, page.title + " " + page.note)[0]
    base(page)
    size = fitting(page, name, 216, W / 6 * .94)
    colour, floors = page.rng.choice((BLUE, GREEN, PLUM)), [BASE - 280 * i for i in range(5)]
    for r, floor in list(enumerate(floors))[::-1]:
        if r:
            shadow(page, [(0, floor), (W, floor), (W, floor + 20), (0, floor + 20)], SHADE, 0, 10, 4)
            page.rect(0, floor, W, floor + 20, PAPER)
            page.rect(0, floor, W, floor + 9, INK)
        count = 6
        for i in range(count + r % 2):
            x = W * (i + (.5 if r % 2 == 0 else 0)) / count
            if r == 0 and not 60 < x < W - 60:
                continue
            stand(page, name, x, floor, size, colour, mark=floor > size)
    r = 452
    x, y = W / 2, 596
    star = burst(x, y, r + 26, 26, .9)
    shadow(page, star, "#3A2600", 14, 22, 9, .6)
    page.poly(star, PAPER)
    page.poly(burst(x, y, r, 26, .9), RED, mark="sticker", edge=PAPER)
    note = page.fit(page.note, "price-text", 620, 180, 49, lead=1.18) if page.note else None
    title = page.fit(page.title, "price", 650, 440 if note else 500, 160, 49, lead=1.0)
    tall = title.height + (note.height + 34 if note else 0)
    top = page.put(title, x, y - tall / 2, PAPER, "m")
    if note:
        page.put(note, x, top + 34, PAPER, "m")


def answer_receipt(page):
    """The answer is printed on a receipt that hangs into the picture."""
    note = page.fit(page.note, "price-text", 700, 170, 49, lead=1.2) if page.note else None
    title = page.fit(page.title, "price", 720, 520, 160, 54, lead=1.02)
    x0, x1 = 130, W - 130
    tall = 96 + title.height + (76 + note.height if note else 0) + 170
    low = min(BASE - 210, max(430, tall + 20))
    base(page)
    sheet = [(x0, -10), (x1, -10), (x1, low), *_torn(x0, x1, low, 16, 12)]
    shadow(page, sheet, SHADE, 14, 20, 8, .7)
    page.poly(sheet, PAPER)
    page.rect(x0 + 50, 44, x1 - 50, 50, PRINT, mark="printed line")
    y = page.put(title, W / 2, 86, INK, "m")
    if note:
        for i in range(24):
            x = x0 + 50 + (x1 - x0 - 100) * i / 24
            page.rect(x, y + 32, x + 18, y + 37, PRINT)
        y = page.put(note, W / 2, y + 64, RED, "m")
    room = low - y - 60
    if room > 70:  # a barcode
        rnd, x = random.Random(page.seed), W / 2 - 200
        while x < W / 2 + 200:
            thick = rnd.choice((4, 6, 10))
            page.rect(x, y + 36, x + thick, y + 36 + min(96, room), INK)
            x += thick + rnd.choice((5, 7, 10))
    size = min(300, BASE - low - 34)
    count = 3 if size > 230 else 5
    row(page, page.pick(count, page.title + " " + page.note), 70, W - 70, BASE, size, page.rng.randrange(4))


# --- Data ---

def _unit(most, long, pitch=13):
    """A round number of units for one printed line, so that the lines are at least this far apart."""
    raw = most * pitch / long
    power = 10 ** math.floor(math.log10(raw))
    return next(power * k for k in (1, 2, 5, 10) if power * k >= raw * .999)


def _print(page, x0, x1, y0, y1, step, down=True):
    """Printed lines at an exact distance: down a hanging receipt, or along a lying one."""
    n = 0
    while (n + 1) * step <= (y1 - y0 if down else x1 - x0) + .01:
        at, thick = n * step + step * .5, min(8, step * .5)
        long = (.52, .64, .42, .58, .36)[n * 3 % 5]
        for a, b in ((.1, .1 + long), (.8, .92)) if down else ((.16, .16 + long * .8), (.7, .86)):
            if down:
                page.rect(x0 + (x1 - x0) * a, y0 + at - thick / 2, x0 + (x1 - x0) * b, y0 + at + thick / 2, PRINT, mark="printed line" if n < 1 else "")
            else:
                page.rect(x0 + at - thick / 2, y0 + (y1 - y0) * a, x0 + at + thick / 2, y0 + (y1 - y0) * b, PRINT, mark="printed line" if n < 1 else "")
        n += 1


def _hanging(page, y, floor, largest):
    """Receipts that hang from a rail, each as long as its value. False when the words are too long for that."""
    count, gap = len(page.items), 24
    room = (INNER + 16 - gap * (count - 1)) / count
    sizes = {}
    for what, face, tries in (("value", "price", [s for s in (118, 106, 96, 87, 79, 72, 65, 59, 54) if s <= largest]), ("label", "price-text", (49, 44, 40, 36)),
                              ("detail", "price-text", (36,))):
        words = [getattr(i, what) for i in page.items if getattr(i, what)]
        parts = words if what == "value" else [w for text in words for w in text.split()]
        size = next((s for s in tries if all(width(w, face, s) <= room - (0 if what == "value" else 14) for w in parts)), None)
        if size is None:
            return False
        sizes[what] = size
    texts = [(page.fit(i.label, "price-text", room - 14, 170, sizes["label"], sizes["label"], lead=1.14, lines=3),
              page.fit(i.detail, "price-text", room - 14, 170, 36, 36, lead=1.14, lines=3) if i.detail else None) for i in page.items]
    if any(t and t.cut for pair in texts for t in pair):
        return False
    high = max(label.height + (detail.height + 8 if detail else 0) for label, detail in texts)
    top = y + 34
    rail = top + high + 36
    longest = floor - rail - sizes["value"] - 50
    if longest < 230 or high > 210:
        return False
    longest = min(longest, 660)
    most = max(i.number for i in page.items)
    rate = longest / most
    step = _unit(most, longest) * rate
    names = page.pick(count, " ".join([page.title, *(i.label for i in page.items), page.note]))
    for i, item in enumerate(page.items):
        x = M - 8 + room / 2 + i * (room + gap)
        half, long = min(room - 8, 330) / 2, item.number * rate
        end = rail + long
        if long > 1:
            sheet = [(x - half, rail - 20), (x + half, rail - 20), (x + half, end), *_torn(x - half, x + half, end, 13, min(8, long * .4))]
            shadow(page, sheet, SHADE, 9, 13, 5, .65)
            page.poly(sheet, PAPER)
            _print(page, x - half, x + half, rail + 4, end - 6, step)
        page.scale(item, long)
        value = page.fit(item.value, "price", room, 150, sizes["value"], sizes["value"], lines=1)
        at = page.put(value, x, end + 16, INK, "m")
        spare = floor - at - 40
        if spare > 150:  # the shelf is not empty below a short receipt
            stand(page, names[i], x, floor, fitting(page, names[i], min(300, spare), room * .9), COLOURS[i % 4])
    shape = round_box(M - 26, top, W - M + 26, rail, 10)
    shadow(page, shape, SHADE, 8, 12, 5, .7)
    page.poly(shape, INK, mark="rail")
    page.rect(M - 14, top + 5, W - M + 14, top + 9, PRINT, 2)
    page.rect(M - 26, rail - 10, W - M + 26, rail - 4, PRINT)
    for i, (label, detail) in enumerate(texts):
        x = M - 8 + room / 2 + i * (room + gap)
        at = top + 16 + (high - label.height - (detail.height + 8 if detail else 0)) / 2
        at = page.put(label, x, at, PAPER, "m")
        if detail:
            page.put(detail, x, at + 8, PALE, "m")
    return True


def _lying(page, y, bottom):
    """Receipts that lie below each other: room for long words."""
    rows, top = len(page.items), y + 28
    each = min(260, (bottom - top) / rows)
    top += (bottom - top - each * rows) / 2
    most = max(i.number for i in page.items)
    size = next(s for limit, s in ((230, 65), (180, 59), (150, 49), (132, 44), (0, 40)) if each > limit)

    def spare(item, size):
        return INNER - width(item.value, "price", size * 1.1) - width(item.label, "price-label", size) - 50
    second = 0
    if any(i.detail and width(i.detail, "price-text", 36) > spare(i, size) for i in page.items):
        size, second = min(size, 59 if each > 180 else 49 if each > 150 else 40), 42 if each > 150 else 37
    thick = max(24, min(84, each - size - second - 34))
    rate = INNER / most
    step = _unit(most, INNER) * rate
    for i, item in enumerate(page.items):
        at = top + i * each
        words = at if item.detail or not second else at + second * .6
        value = page.fit(item.value, "price", 460, size * 1.3, size * 1.2, 36, lines=1)
        page.put(value, W - M, words - (value.size - size) / 2, INK, "r")
        label = page.fit(item.label, "price-label", INNER - value.width - 30, size * 1.1, size, 36, lines=1)
        page.put(label, M, words, INK)
        if item.detail and second:
            page.put(page.fit(item.detail, "price-text", INNER, 44, 40 if each > 150 else 36, 36, lines=1), M, at + size + 1, INK)
        elif item.detail:
            text = page.fit(item.detail, "price-text", spare(item, size) + 16, size, 44, 36, lines=1)
            page.put(text, M + label.width + 18, at + (size - text.size) * .6, INK)
        up, long = at + size + second + 12, item.number * rate
        if long > 1:
            end = M + long
            side = [(end - (min(8, long * .4) if n % 2 else 0), up + thick * n / 6) for n in range(7)]
            sheet = [(M, up), *side, (M, up + thick)]
            shadow(page, sheet, SHADE, 4, 7, 2.5, .6)
            page.poly(sheet, PAPER)
            _print(page, M + 4, end - 6, up, up + thick, step, False)
        page.rect(M - 8, up - 5, M + 2, up + thick + 5, INK, 3, mark="start")
        page.scale(item, long)


def amounts_receipts(page):
    """Every value is a receipt, as long as the value is large."""
    many = len(page.items) > 4
    y = heading(page, 170 if many else 230, 118)
    y = under(page, page.measure, y, 100, 40 if many else 44, 18)
    base(page)
    floor, note = bar(page, page.note, BASE, 130, 40 if many else 44)
    if not _hanging(page, y, floor, 96):
        _lying(page, y, floor - 22)
    note()


def before_after_receipts(page):
    """Two receipts from the same rail."""
    y = heading(page, 330, 130)
    y = under(page, page.measure, y, 100, 49, 20)
    base(page)
    floor, note = bar(page, page.note, BASE, 130, 49)
    if not _hanging(page, y, floor, 118):
        _lying(page, y, floor - 22)
    note()


def part_card(page):
    """A stamp card: a place for every unit, and a stamp on each one of the part."""
    y = heading(page, 230, 118)
    share, rest = page.items[0], page.items[1].label if len(page.items) > 1 else ""
    value = page.fit(share.value, "price", 460, 130, 130, 59, lines=1)
    label = page.fit(share.label, "price-text", INNER - value.width - 26, max(value.size, 118), 65, lead=1.06)
    below = label.cut
    if below:
        label = page.fit(share.label, "price-text", INNER, 60, 54, lines=1)
    high = max(value.size, 0 if below else label.height)
    y += 22
    page.put(value, M - 3, y + (high - value.size) / 2, RED)
    if below:
        y = page.put(label, M, y + high + 6, INK) + 14
    else:
        page.put(label, M + value.width + 26, y + (high - label.height) * .55, INK)
        y += high + 14
    if rest:
        page.circle(M + 22, y + 26, 22, INK, mark="empty place")
        page.circle(M + 22, y + 26, 18, PAPER)
        text = page.fit(rest, "price-text", INNER - 60, 54, 44, 36, lines=1)
        y = page.put(text, M + 60, y + (52 - text.size) / 2, INK) + 10
    base(page)
    floor, note = bar(page, page.note, BASE, 130, 44)
    room, tall = INNER - 24, floor - y - 40 - 44

    def size(c):
        return min(236, room / c, tall / math.ceil(page.whole / c))
    best = max(range(1, min(page.whole, 25) + 1), key=size)
    full = [c for c in range(1, min(page.whole, 25) + 1) if page.whole % c == 0 and size(c) > .72 * size(best)]
    cols = max(full, key=size) if full else best
    d, rows = size(cols), math.ceil(page.whole / cols)
    x0, top = W / 2 - cols * d / 2, floor - 22 - rows * d - (0 if page.note else 6)
    card = round_box(x0 - 24, top - 22, x0 + cols * d + 24, floor - (0 if page.note else 6), 18)
    shadow(page, card, SHADE, 12, 16, 7, .7)
    page.poly(card, PAPER)
    done, r = int(page.part), d * .43
    for i in range(page.whole):
        x, at = x0 + d * (i % cols + .5), top + d * (i // cols + .5)
        if i >= done:
            page.circle(x, at, r, "#857B66", mark="empty place")
            page.circle(x, at, r - max(1.8, r * .07), PAPER)
        if i < page.part:
            points = burst(x, at, r * 1.04, 16 if d > 60 else 12, .84, i * 7)
            if i < done:
                page.poly(points, RED, mark="stamp")
                if d > 34:  # a plain ring: whether the count is good or bad is not for the drawing to say
                    page.circle(x, at, r * .56, PAPER)
                    page.circle(x, at, r * .46, RED)
            else:  # the last, partly counted one
                edge = x - r * 1.04 + 2.08 * r * (page.part - done)
                page.poly([(min(px, edge), py) for px, py in points], RED)
    page.count_drawn(page.part, page.whole, RED, PAPER, "outline")
    note()


# --- Words with pictures ---

def _coupon(wide, tall, colour, angle, panel):
    """A coupon with bites along both short sides, a coloured panel and a line to cut along."""
    sheet, r, n = Layer(wide + 8, tall + 8), 12, max(4, round(tall / 40))
    outline = []
    for x, y0, y1 in ((4, tall + 4, 4), (wide + 4, 4, tall + 4)):
        down = 1 if y1 > y0 else -1
        for i in range(n):
            middle = y0 + (y1 - y0) * (i + .5) / n
            outline += [(x, y0 + (y1 - y0) * i / n), (x, middle - r * down)]
            outline += arc(x, middle, r, -90, -270, 10) if down > 0 else arc(x, middle, r, 90, -90, 10)
        outline.append((x, y1))
    sheet.poly(outline, PAPER)
    sheet.rect(34, 26, 34 + panel, tall - 18, colour)
    y = 14
    while y < tall - 6:
        sheet.rect(34 + panel + 20, y, 34 + panel + 24, y + 13, PRINT)
        y += 24
    return turned(sheet.im, angle)


def steps_coupons(page):
    """A coupon for every step."""
    count = len(page.items)
    y = heading(page, 300 if count < 3 else 215, 130)
    top, wide, panel = y + 30, W - 2 * M + 24, 262
    each = min(360, (BASE - 26 - top) / count)
    top += (BASE - 26 - top - each * count) / 2
    base(page)
    tall, colours = each - 24, page.rng.sample((RED, INK, BLUE, GREEN), 3)
    for i, (item, name) in enumerate(zip(page.items, page.step_objects())):
        middle = top + each * (i + .5)
        picture = _coupon(wide, round(tall), colours[i], (-.7, .6, -.5)[i], panel)
        cast(page, picture, W / 2, middle, SHADE, 9, 13, 5, .65)
        page.paste(picture, W / 2, middle)
        left = W / 2 - wide / 2
        x, size = left + 30 + panel / 2, min(panel, tall - 50)
        page.rect(x - 1, middle - 1, x + 1, middle + 1, colours[i], mark="")
        if name in OWN:
            page.circle(x, middle + 4, size * .46, PAPER, mark="panel")
            picture = _thing(name, RED, round(size * .66), 0, "tin")
            page.paste(picture, x, middle + 4, "product")
        else:
            sign(page, name, x, middle + 4, size * .7, PAPER)
        x = left + 30 + panel + 46
        room = W - M - x - 4
        for largest in (96 if each > 280 else 79, 65, 54):  # a long detail makes the label smaller
            name_ = page.fit(item.label, "price", room, 100, largest, 44, lines=1)
            text = page.fit(item.detail, "price-text", room, tall - name_.size - 34, 49, lead=1.17)
            if not text.cut:
                break
        at = middle - (name_.height + 8 + text.height) / 2
        page.put(text, x, page.put(name_, x, at, INK) + 8, INK)


def statement_offer(page):
    """The thing the sentence is about, on a sale star."""
    y = under(page, page.note, heading(page, 620, 144), 230, 54, 34)
    free = BASE - y - 30
    if free < 260:
        return _shelf(page, y)
    base(page)
    names = page.pick(4, page.title + " " + page.note)
    size, side = min(430, free * .8), page.rng.choice((-1, 1))
    x = W / 2 + side * 190
    middle = BASE - size * .52
    r = min(330, size * .72, (middle - y - 26) / 1.07)
    page.poly([(px, min(py, BASE)) for px, py in burst(x, middle, r * 1.07, 26, .9)], WINE, mark="star")
    page.poly([(px, min(py, BASE)) for px, py in burst(x, middle, r, 26, .9)], RED)
    page.poly([(px, min(py, BASE)) for px, py in burst(x, middle, r * .8, 26, 1)], PAPER, mark="disc")
    stand(page, names[0], x, BASE, size, BLUE)
    small = min(210, size * .55)
    for i, name in enumerate(names[1:]):
        at = x - side * (r + 40 + small * (.45 + .92 * i))
        if 80 < at < W - 80:
            stand(page, name, at, BASE, fitting(page, name, small, small * .86), COLOURS[(i + 2) % 4])


def takeaway_bag(page):
    """The shopping is done: the tape is torn off and the bag is full."""
    y = heading(page, 440, 144)
    if page.note:
        y = page.put(page.fit(page.note, "price-text", INNER, 230, 65, 40, lead=1.2), M, y + 28, INK)
    if page.sources:
        y = page.put(page.fit(page.source_line(), "price-text", INNER, 90, 40, may_cut=True), M, y + 30, INK)
    base(page, x1=986)
    free = BASE - y - 30
    if free < 150:
        return
    tall = min(330, (free - 10) / 1.5)
    x, half = 740, tall * .52
    names = page.pick(5, page.title + " " + page.note)
    bag = [(x - half, BASE - tall), (x + half, BASE - tall), (x + half * 1.05, BASE), (x - half * 1.05, BASE)]
    shadow(page, bag, SHADE, 12, 8, 6, .6)
    page.poly(bag, RED, mark="bag")
    for i, name in enumerate(names[:3]):  # they look out of the bag
        size = fitting(page, name, tall * (.6, .64, .58)[i], half * .82)
        stand(page, name, x + (i - 1) * half * .5, BASE - tall * (.74, .84, .72)[i], size, COLOURS[(i + 1) % 4], (-7, 2, 7)[i], mark=False)
    page.poly(bag, RED)
    page.poly([(x + half * .5, BASE - tall), (x + half, BASE - tall), (x + half * 1.05, BASE), (x + half * .55, BASE)], WINE)
    page.rect(x - half, BASE - tall, x + half, BASE - tall + 12, "#EC3A50")
    star = tall * .27
    page.poly(burst(x - half * .24, BASE - tall * .46, star, 18, .84), YELLOW)
    page.circle(x - half * .24, BASE - tall * .46, star * .54, INK)
    page.circle(x - half * .24, BASE - tall * .46, star * .44, YELLOW)
    room = x - half * 1.05 - 60
    size = min(240, free * .6, room / 1.75)
    if size > 90:
        for i, name in enumerate(names[3:5]):
            stand(page, name, 80 + size * .4 + i * size * .92, BASE, fitting(page, name, size, size * .88) * (1, .86)[i], COLOURS[(i + 3) % 4])


DRAW = {
    "question": [question_till, question_shelves],
    "answer": [answer_sticker, answer_receipt],
    "amounts": [amounts_receipts],
    "part": [part_card],
    "before_after": [before_after_receipts],
    "steps": [steps_coupons],
    "statement": [statement_offer],
    "takeaway": [takeaway_bag],
}
