"""Cables: one cable runs through the whole story, from slide to slide, and bends itself into the things it is about.
Length and thickness carry the numbers, and every line of a bundle is one of the things counted."""

import math
import random
from functools import lru_cache

from ..kit import FOOT, H, INNER, M, TOP, W, arc, bezier, bounds, length, width
from . import _lines as lines

FITS = "stories of flow and connection: data, agents, context, search, speed, cause and effect, before and after."
AVOID = "stories that are only about one object or one person."
OBJECTS = {name: words for name, (_, words) in lines.ALL.items()}
NEUTRAL = ("loop", "loops", "knot", "wave", "spiral")

PAPER, INK, SOFT = "#F2F4F1", "#1B1B3A", "#55586F"
FOOT_INK = SOFT
# Every cable has a darker edge, so that the light colours also stand out from the paper
CORAL, COBALT, SUN, LEAF, PINK, SKY = "#F4553D", "#3250E8", "#F6B31B", "#17976A", "#F49AC1", "#66B9EE"
EDGE = {CORAL: "#C93A25", COBALT: "#2238B8", SUN: "#A96F00", LEAF: "#0E7350", PINK: "#C2447F", SKY: "#1E78B4"}
OFF, OFF_EDGE = "#D9DCE1", "#7C8096"
EDGE[OFF] = OFF_EDGE
WIRES = (CORAL, COBALT, SUN, LEAF, PINK, SKY)
THICK = 30  # of the main cable
LOW = 1150  # drawings and text stay above; the main cable runs below, where a slide does not use it


def ground(page):
    page.rect(0, 0, W, H, PAPER)


# --- Cables ---

def main_colour(page):
    """The cable that runs through the story has one colour, another one for another story."""
    return (CORAL, COBALT, LEAF)[random.Random(page.seed).randrange(3)]


def port(edge):
    """Height at which the main cable crosses from one slide to the next."""
    return 1184 + 26 * edge


def lay(page, runs, thick, colour, mark="cable", gap=0, caps=True):
    """Lay cables of one colour: first all edges, then all cores, so that pieces that touch become one."""
    rim = min(max(1.6, min(3.6, thick * .12)), thick * .3)
    if gap:
        for run in runs:
            page.stroke(run, thick + 2 * gap, PAPER, False)
    for run in runs:
        page.stroke(run, thick, EDGE[colour], caps, mark=mark, edge=EDGE[colour])
    for run in runs:
        page.stroke(run, thick - 2 * rim, colour, caps)


@lru_cache(maxsize=128)
def _shape(name):
    path, details = lines.ALL[name][0]()
    every = path + [p for _, points, _ in details for p in points]
    return path, details, bounds(every)


def bent(name, x, base, scale, back=False):
    """A shape standing on the ground line `base` with its left side at x: (points of the cable, details, right side)."""
    path, details, (x0, _, x1, _) = _shape(name)

    def put(points):
        return [(x + (a - x0) * scale, base + b * scale) for a, b in points]

    path = put(path)
    return path[::-1] if back else path, [(what, put(points), t * scale) for what, points, t in details], x + (x1 - x0) * scale


def scale_for(name, wide, tall):
    x0, y0, x1, _ = _shape(name)[2]
    return min(wide / (x1 - x0), tall / -y0)


def details(page, parts, thick, colour, ink=INK):
    lay(page, [p for what, p, _ in parts if what == "cable"], thick, colour, "")
    for what, points, t in parts:
        if what == "ink":
            page.stroke(points, max(5, t), ink)
        elif what == "dot":
            page.circle(*points[0], t, ink)


def run(page, names, x0, x1, tall, heights=(1, .7, .85, .6), thick=THICK, end=True):
    """The main cable crosses the slide and bends into these things on its way, between x0 and x1."""
    base = port(page.left if page.left is not None else .5)
    scales = [scale_for(n, 9e9, tall * heights[i % len(heights)]) for i, n in enumerate(names)]
    wide = [(_shape(n)[2][2] - _shape(n)[2][0]) * s for n, s in zip(names, scales)]
    fit = min(1, (x1 - x0 - 56 * (len(names) - 1)) / sum(wide)) if names else 1
    space = (x1 - x0 - sum(wide) * fit) / max(1, len(names))
    path, parts, x = [(-20, base)], [], x0 + space / 2
    for name, s in zip(names, scales):
        points, more, right = bent(name, x, base, s * fit)
        path += points
        parts += more
        x = right + space
    if not end:
        return path, parts
    if page.right is not None:
        out = port(page.right)
        path += bezier((max(path[-1][0], W - 190), base), (W - 90, base), (W - 100, out), (W, out), 24) + [(W + 20, out)]
    lay(page, [path], thick, main_colour(page), "main cable")
    details(page, parts, thick, main_colour(page))
    return path


def plug(page, x, y, angle, size, colour):
    """A plug whose cable arrives at x, y. angle: where the pins point."""
    a = math.radians(angle)

    def at(u, v):
        return x + (math.cos(a) * u - math.sin(a) * v) * size, y + (math.sin(a) * u + math.cos(a) * v) * size

    for v in (-.42, .42):
        page.stroke([at(1.2, v), at(2.5, v)], size * .27, INK)
    body = [(-.05, -.5), (.45, -1), (1.7, -1), (1.7, 1), (.45, 1), (-.05, .5)]
    page.poly([at(u, v) for u, v in body], EDGE[colour])
    page.poly([at(.1 + u * .86, v * .84) for u, v in body], colour)


def socket(page, x, y, r):
    page.circle(x, y, r, INK, mark="socket")
    page.circle(x, y, r * .8, PAPER)
    page.circle(x, y, r * .7, INK)
    for dx in (-.26, .26):
        page.circle(x + dx * r, y, r * .12, PAPER)


def spline(points, n=14):
    """An open curve through the points."""
    p, out = [points[0], *points, points[-1]], []
    for a, b, c, d in zip(p, p[1:], p[2:], p[3:]):
        for i in range(n):
            t = i / n
            out.append(tuple(.5 * (2 * q + (r - o) * t + (2 * o - 5 * q + 4 * r - s) * t * t + (3 * q - o - 3 * r + s) * t ** 3)
                             for o, q, r, s in zip(a, b, c, d)))
    return out + [points[-1]]


def crossing(edge):
    """Loose cables that hang over the edge between a question and the answer: [(height, colour, how far they reach)]."""
    rnd = random.Random(int(edge * 1e9))
    colours = rnd.sample(WIRES, 6)
    return [(800 + 58 * i + rnd.uniform(-12, 12), colours[i], rnd.uniform(70, 190)) for i in range(6)]


# --- Text ---

def heading(page, tall=330, largest=106):
    return page.put(page.fit(page.title, "serif", INNER, tall, largest, 44, lead=1.06, track=-12), M, TOP, INK)


def under(page, text, y, tall=130, largest=49, colour=SOFT):
    return page.put(page.fit(text, "sans", INNER, tall, largest, lead=1.24), M, y, colour) if text else y


def closing(page, text, bottom=LOW, tall=130):
    """The note, just above the main cable. Returns the y above it."""
    if not text:
        return bottom
    block = page.fit(text, "sans-bold", INNER, tall, 49, lead=1.22)
    page.put(block, M, bottom - block.height, INK)
    return bottom - block.height - 34


# --- Question ---

def question_things(page):
    """The cable bends into the things the question is about."""
    y = under(page, page.note, heading(page, 540, 144) + 34)
    free = W - 250 if page.after == "answer" else W - 50
    tall = LOW - y - 40
    names = page.pick(2 if tall > 330 else 3, page.title)
    run(page, names, 50, free, min(tall, 560), (1, .72))
    loose_ends(page)


def loose_ends(page):
    """Plugs that reach over from the next slide."""
    if page.after != "answer":
        return
    for y, colour, reach in crossing(page.right):
        x = W - reach
        dy = 26 * math.sin(y)
        lay(page, [bezier((W + 6, y), (W - reach * .4, y), (W - reach * .5, y + dy), (x, y + dy))], 15, colour, gap=4, caps=False)
        plug(page, x, y + dy, 180, 17, colour)


def question_mark(page):
    """The cable is the question mark, and the socket is its dot."""
    y = under(page, page.note, heading(page, 500, 144) + 34)
    colour, base = main_colour(page), port(page.left if page.left is not None else .5)
    dot, top = base - 8, y + 50
    r = min(172, (dot - top) * .27)
    cx, cy = 470, top + r + 16
    hook = arc(cx, cy, r, 188, 408)
    (ax, ay), (bx, by) = hook[0], hook[-1]
    down = dot - 62 - 130
    path = (bezier((-40, base - 40), (170, base - 40), (ax - r * .14, ay + r * 1.15), (ax, ay), 50) + hook[1:]
            + bezier((bx, by), (bx - r * .48, by + r * .43), (cx, cy + r * 1.1), (cx, down), 30)[1:])
    if page.right is not None:
        out = port(page.right)
        lay(page, [bezier((cx + 40, dot), (cx + 200, dot), (W - 300, out), (W + 20, out))], THICK, colour, "main cable")
    lay(page, [path], 44, colour, "question mark", caps=False)
    plug(page, cx, down - 4, 90, 42, colour)
    socket(page, cx, dot, 58)
    loose_ends(page)


# --- Answer ---

def answer_tangle(page):
    """Everything ends up in one box."""
    y = under(page, page.note, heading(page, 420, 130) + 30, 140, 54)
    colour, rnd = main_colour(page), page.rng
    top, bottom = y + 56, LOW - 10
    x, middle, side = W / 2 + 20, (top + bottom) / 2 + 20, min(120, (bottom - top) * .22)
    base = port(page.left if page.left is not None else .5)
    cables = []
    wide, high = 640, (bottom - top) * .82
    for i in range(16):  # loops that leave the box and come back
        a = 360 * i / 16 + rnd.uniform(-14, 14)
        b = a + rnd.choice((-1, 1)) * rnd.uniform(70, 170)
        far, near = rnd.uniform(.75, 1.1), rnd.uniform(.6, 1.05)

        def spot(angle, reach, lean=0):
            angle = math.radians(angle + lean)
            return min(W + 60, max(-60, x + math.cos(angle) * wide * reach)), middle + math.sin(angle) * high * reach

        ends = [(x + math.cos(math.radians(v)) * side * .9, middle + math.sin(math.radians(v)) * side * .9) for v in (a, b)]
        loop = bezier(ends[0], spot(a, far, -20), spot(b, near, 25), ends[1], 70)
        over = max(1, *(max((py - middle) / (bottom - middle), (middle - py) / (middle - top), abs(px - x) / (W / 2 - 50)) for px, py in loop))
        cables.append(([(x + (px - x) / over, middle + (py - middle) / over) for px, py in loop], WIRES[i % 6]))
    if page.before == "question":
        for height, tone, _ in crossing(page.left):
            goal = min(bottom, max(top, height))
            way = [(-6, height), (90, goal), (rnd.uniform(200, 340), rnd.uniform(top + 30, bottom - 20)), (x - side * .8, middle + rnd.uniform(-60, 60))]
            cables.append((spline(way), tone))
    rnd.shuffle(cables)
    for points, tone in cables:
        lay(page, [points], 15, tone, gap=4, caps=False)
    into = bezier((-20, base), (190, base), (x - 150, bottom), (x - side * .4, middle + side * .8))
    lay(page, [into], THICK, colour, "main cable", gap=5, caps=False)
    if page.right is not None:
        out = port(page.right)
        lay(page, [bezier((x + side * .4, middle + side * .8), (x + 150, bottom), (W - 200, out), (W + 20, out))], THICK, colour, "main cable", gap=5, caps=False)
    box(page, page.pick(1, page.title + " " + page.note)[0], x, middle, side)


def box(page, name, x, y, side):
    """A dark box with a thing drawn on it."""
    page.rect(x - side - 9, y - side - 9, x + side + 9, y + side + 9, PAPER, side * .36)
    page.rect(x - side, y - side, x + side, y + side, INK, side * .3, mark="box")
    scale = scale_for(name, side * 1.35, side * 1.25)
    x0, y0, x1, _ = _shape(name)[2]
    path, parts, _ = bent(name, x - (x1 - x0) * scale / 2, y - y0 * scale / 2, scale)
    inside = [p for p in path if x - side * .8 < p[0] < x + side * .8]
    page.stroke(inside, 9, PAPER)
    for what, points, t in parts:
        if what == "dot":
            page.circle(*points[0], max(4, t), PAPER)
        else:
            page.stroke(points, 9 if what == "cable" else max(5, t * .9), PAPER)


def answer_strip(page):
    """One thing after another, all plugged into the same strip."""
    y = under(page, page.note, heading(page, 420, 130) + 30, 140, 54)
    colour, base = main_colour(page), port(page.left if page.left is not None else .5)
    names = page.pick(5, page.title + " " + page.note)
    strip = LOW - 74
    x0, x1 = 150, W - 90
    room, ledge = (x1 - x0) / len(names), max(y + 150, strip - 330 if strip - y > 560 else y + (strip - y) * .42)
    tall = min(ledge - y - 40, 250)
    lay(page, [[(-20, base)] + bezier((60, base), (110, base), (70, strip), (x0, strip), 20)], THICK, colour, "main cable")
    if page.right is not None:
        out = port(page.right)
        lay(page, [bezier((x1, strip), (W, strip), (W - 60, out), (W + 20, out), 20)], THICK, colour, "main cable")
    for i, name in enumerate(names):
        tone = WIRES[(WIRES.index(colour) + 1 + i) % 6]
        scale = scale_for(name, room * .8, tall)
        w = (_shape(name)[2][2] - _shape(name)[2][0]) * scale
        middle = x0 + room * (i + .5)
        path, parts, right = bent(name, middle - w / 2, ledge, scale)
        sway = 34 if i % 2 else -34
        drop = bezier((right + 6, ledge), (right + 40, ledge), (middle + sway, ledge + 60), (middle, strip - 96), 24)
        lay(page, [[(middle - w / 2 - 6, ledge), *path, *drop]], 17, tone)
        details(page, parts, 17, tone)
        plug(page, middle, strip - 96, 90, 21, tone)
    if page.before == "question":  # the loose cables of the question end here
        for height, tone, _ in crossing(page.left):
            lay(page, [bezier((-6, height), (60, height), (40, strip), (x0 + 30, strip), 30)], 15, tone, gap=3, caps=False)
    page.rect(x0, strip - 44, x1, strip + 44, INK, 26, mark="strip")
    for i in range(len(names)):
        page.rect(x0 + room * (i + .5) - 30, strip - 44, x0 + room * (i + .5) + 30, strip - 36, SOFT, 3)
        page.circle(x0 + room * (i + .5), strip + 8, 9, PAPER)


# --- Data ---

def _inline(items, size, room, value=1.24):
    """Whether every detail fits on one line with its label and value."""
    return all(not i.detail or width(i.detail, "sans", 36) <= room - width(i.value, "serif", size * value)
               - width(i.label, "sans-bold", size) - 60 for i in items)


def _row_text(page, item, x, y, size, room, inline):
    """Label, detail and value. Returns the y below: the detail has a line of its own when it does not fit."""
    value = page.fit(item.value, "serif", 400, size * 1.3, size * 1.24, 40, lines=1)
    page.put(value, x + room, y + (size - value.size) / 2, INK, "r")
    name = page.fit(item.label, "sans-bold", room - value.width - 30, size, size, 36, lines=1)
    page.put(name, x, y, INK)
    if inline and item.detail:
        detail = page.fit(item.detail, "sans", room - value.width - name.width - 40, size, 44, 36, lines=1)
        page.put(detail, x + name.width + 18, y + (size - detail.size) * .7, SOFT)
    elif item.detail:
        page.put(page.fit(item.detail, "sans", room, 40, 36, 36, lines=1), x, y + size + 4, SOFT)
    return y + size + (0 if inline else 42)


def amounts_length(page):
    """Each value is a cable, as long as the number says."""
    rows = len(page.items)
    y = under(page, page.measure, heading(page, 230 if rows < 4 else 170, 96) + 24, 110)
    run(page, [], 0, W, 0)
    bottom = closing(page, page.note)
    top = y + 40
    each = min(250, (bottom - top) / rows)
    top += (bottom - top - each * rows) / 2
    size = next(s for limit, s in ((210, 65), (160, 54), (130, 49), (0, 44)) if each > limit)
    inline = _inline(page.items, size, INNER)
    if not inline:
        size = min(size, 54 if each > 190 else 44)
    thick = min(64, each * .3, each - size - (0 if inline else 42) - 26)
    most = max(i.number for i in page.items)
    for i, item in enumerate(page.items):
        y = top + each * i + (each - size - (0 if inline else 42) - 16 - thick) / 2
        middle = _row_text(page, item, M, y, size, INNER, inline) + 18 + thick / 2
        bar(page, middle, INNER * item.number / most, thick, WIRES[(i + WIRES.index(main_colour(page))) % 6], item)


def bar(page, y, long, thick, colour, item):
    """A straight cable of exactly this length. The dark mark shows where it starts, also when it is hardly there."""
    page.rect(M - 14, y - thick / 2 - 3, M - 6, y + thick / 2 + 3, INK, 3, mark="start")
    if long > thick:
        lay(page, [[(M + thick / 2, y), (M + long - thick / 2, y)]], thick, colour, item.label)
    elif long:
        page.rect(M, y - thick / 2, M + long, y + thick / 2, EDGE[colour], long / 2, mark=item.label)
    page.scale(item, long)


def amounts_thick(page):
    """Each value is a cable, as thick as the number says."""
    most = max(i.number for i in page.items)
    least, total = min(i.number for i in page.items), sum(i.number for i in page.items)
    if len(page.items) > 4 or least * 25 < most:  # too many, or some would be hairlines
        return amounts_length(page)
    y = under(page, page.measure, heading(page, 230, 96) + 24, 110)
    run(page, [], 0, W, 0)
    bottom = closing(page, page.note)
    rows, size, top = len(page.items), 54, y + 40
    inline = _inline(page.items, size, INNER)
    text = size + 44 + (0 if inline else 42)
    rate = min(210 / most, (bottom - top - rows * text) / total)
    top += max(0, bottom - top - rows * text - total * rate) / 2
    for i, item in enumerate(page.items):
        thick = item.number * rate
        middle = _row_text(page, item, M, top, size, INNER, inline) + 18 + thick / 2
        tone = WIRES[(i + WIRES.index(main_colour(page))) % 6]
        sag = min(16, 200 / max(thick, 12))
        body = bezier((M, middle), (M + 300, middle + sag), (W - M - 300, middle - sag), (W - M, middle), 40)
        lay(page, [body], thick, tone, item.label, caps=False)
        for x in (M, W - M):
            page.rect(x - 9, middle - thick / 2 - 8, x + 9, middle + thick / 2 + 8, INK, 6)
        page.scale(item, thick)
        top += text + thick


def part_lines(page):
    """Every unit is a line. The part arrives; the rest turns away."""
    y = heading(page, 230, 96)
    run(page, [], 0, W, 0)
    bottom = closing(page, page.note)
    share, rest = page.items[0], page.items[1].label if len(page.items) > 1 else ""
    colour = main_colour(page)
    value = page.fit(share.value, "serif", 440, 130, 118, 65, lines=1, track=-10)
    legend = bottom - value.size - (60 if rest else 0)
    top, low = y + 46, legend - 40
    full, count = int(page.part), page.whole
    lost = count - math.ceil(page.part)
    step = min(100, (low - top) / (count + 1.5))
    thick = max(2.6, min(36, step * .62))
    x0, x1, turn = M + 30, W - M - 30, max(30, thick) if lost else 0
    start = low - turn - step * (count - .5) if lost else (top + low - step * (count - 1)) / 2
    start = max(top + thick, start - max(0, (low - top) - step * (count + 1.5)) / 2)
    ends = start + step * (count - 1) + turn
    for i in reversed(range(count)):
        at = start + step * i
        if i < page.part:
            tone, points = WIRES[i % 6] if thick >= 8 else colour, bezier((x0, at), (x0 + 330, at), (x1 - 330, at), (x1, at), 20)
            if i >= full:  # the last, partly counted unit
                stop = x0 + (x1 - x0) * (page.part - full)
                line(page, [(stop, at), (x1, at)], thick, OFF, "rest")
                points = [(x0, at), (stop, at)]
        else:
            r = turn + step * (count - 1 - i)
            bend = min(x0 + 210, x1 - r - 60)
            tone, points = OFF, [(x0, at), (bend, at)] + arc(bend, at + r, r, -90, 0) + [(bend + r, ends + 6)]
        line(page, points, thick, tone, "rest" if tone == OFF else "part")
    high = start - step / 2 - 14
    page.rect(M, high, M + 34, start + step * (count - .5) + 14, INK, 12, mark="start")
    if full or page.part:
        page.rect(W - M - 34, high, W - M, start + step * (math.ceil(page.part) - .5) + 14, INK, 12, mark="end")
    page.count_drawn(page.part, count, colour, OFF_EDGE, "direction")
    page.put(value, M, legend, INK)
    name = page.fit(share.label, "sans-bold", INNER - value.width - 30, value.size, 65, 40, lead=1.08)
    page.put(name, M + value.width + 30, legend + (value.size - name.height) * .6, INK)
    if rest:
        y = legend + value.size + 12
        lay(page, [[(M + 8, y + 24), (M + 60, y + 24)]], 15, OFF, "rest")
        page.put(page.fit(rest, "sans", INNER - 100, 54, 49, 36, lines=1), M + 84, y, SOFT)


def line(page, points, thick, tone, mark):
    if thick >= 8:
        lay(page, [points], thick, tone, mark, caps=False)
    else:  # too thin for an edge of its own
        page.stroke(points, thick, OFF_EDGE if tone == OFF else tone, False, mark=mark)


def before_after_lengths(page):
    """Two cables, as long as the numbers say. The long one has to turn back to fit."""
    y = under(page, page.measure, heading(page, 330, 106) + 24, 110)
    run(page, [], 0, W, 0)
    bottom = closing(page, page.note)
    top, thick, r, size = y + 46, 34, 46, 65
    small, large = sorted(i.number for i in page.items)
    inline = all(not i.detail or width(i.detail, "sans-bold", 36) < INNER - width(i.value, "serif", 79) - width(i.label, "sans", 54) - 60
                 for i in page.items)
    text = size + 26 + (0 if inline else 46)
    row = text + thick
    room = bottom - top - 2 * row - 70
    straight = INNER - 2 * r - thick
    turned = 3 * straight + 2 * math.pi * r  # three passes
    # A folded percentage would look like almost all of it
    folds = not page.items[0].value.endswith("%") and small and large / small >= 1.6 and room > 4 * r + thick
    rate = min(turned * .97 / large, INNER * .97 / small) if folds else INNER / large
    if folds and large * rate <= straight + r:
        folds, rate = False, INNER / large
    if not folds:
        thick = min(84, max(34, room * .16))
        row = text + thick
    space = min(110, max(56, bottom - top - 2 * row - (4 * r if folds else 0)) * .5)
    top += max(0, bottom - top - 2 * row - space - (4 * r if folds else 0)) / 2
    first = main_colour(page)
    for i, item in enumerate(page.items):
        long = item.number * rate
        value = page.fit(item.value, "serif", 560, 80, 79, 44, lines=1)
        page.put(value, M, top + (size - value.size) / 2, INK)
        name = page.fit(item.label, "sans", INNER - value.width - 24, 54, 54, 36, lines=1)
        page.put(name, M + value.width + 24, top + (size - name.size) * .66, SOFT)
        if item.detail and inline:
            more = page.fit(item.detail, "sans-bold", INNER - value.width - name.width - 40, 50, 49, 36, lines=1)
            page.put(more, W - M, top + (size - more.size) * .66, INK, "r")
        elif item.detail:
            page.put(page.fit(item.detail, "sans-bold", INNER, 44, 40, 36, lines=1), M, top + size + 8, INK)
        middle = top + text + thick / 2
        tone = WIRES[(WIRES.index(first) + 1 + i) % 6]
        if long <= INNER + 1:
            bar(page, middle, long, thick, tone, item)
            top += row + space
            continue
        path = folded(M + thick / 2, W - M - thick / 2, middle, r, long - thick)
        lay(page, [path], thick, tone, item.label)
        page.scale(item, length(path) + thick)
        top += row + space + (path[-1][1] - middle)


def folded(x0, x1, y, r, long):
    """A path of exactly this length that turns back at the sides."""
    whole = ([(x0, y), (x1 - r, y)] + arc(x1 - r, y + r, r, -90, 90, 40) + [(x0 + r, y + 2 * r)]
             + arc(x0 + r, y + 3 * r, r, 270, 90, 40) + [(x1, y + 4 * r)])
    if long <= x1 - x0:
        return [(x0, y), (x0 + long, y)]
    out = [whole[0]]
    for a, b in zip(whole, whole[1:]):
        d = math.dist(a, b)
        if d >= long:
            return out + [(a[0] + (b[0] - a[0]) * long / d, a[1] + (b[1] - a[1]) * long / d)]
        long -= d
        out.append(b)
    return out


# --- Words ---

def steps_route(page):
    """The cable goes past every step and draws what it is about."""
    y = heading(page, 300, 96)
    count, colour = len(page.items), main_colour(page)
    into, out = port(page.left if page.left is not None else .5), port(page.right if page.right is not None else .5)
    top, last = y + 30, 1150 if count == 3 else 1120
    each = (last - top) / count
    names = page.step_objects()
    side, r, path, parts = 34, 34, [], []
    thick = 24
    for i, (item, name) in enumerate(zip(page.items, names)):
        base = top + each * (i + 1) - 16
        tall = min(each - 62, 250)
        points, more, _ = bent(name, M + 34, base, min(scale_for(name, 220, tall), 1.5), back=i % 2 == 1)
        parts += more
        if i == 0:
            path += [(-20, into)] + arc(side - 24, into - 24, 24, 90, 0) + [(side, base + r)] + arc(side + r, base + r, r, 180, 270)[1:] + points
        elif i % 2:
            before = top + each * i - 16
            path += [(W - side - r, before)] + arc(W - side - r, before + r, r, -90, 0) + arc(W - side - r, base - r, r, 0, 90) + points
        else:
            before = top + each * i - 16
            path += [(M + 14, before)] + arc(M + 14, before + r, r, 270, 180) + arc(M + 14, base - r, r, 180, 90) + points
    base = top + each * count - 16
    if count % 2 == 0:  # the last row ran to the left, so the way out turns once more
        path += [(M + 14, base)] + arc(M + 14, base + (out - base) / 2, (out - base) / 2, 270, 90) + [(W + 20, out)]
    else:
        path += bezier((W - 260, base), (W - 100, base), (W - 130, out), (W, out), 24) + [(W + 20, out)]
    if page.right is None:
        path = path[:-1]
    lay(page, [path], thick, colour, "main cable")
    details(page, parts, thick, colour)
    x = M + 300
    for i, item in enumerate(page.items):
        name = page.fit(item.label, "serif", W - M - x, 80, 79 if each > 290 else 65, 44, lines=1, track=-8)
        text = page.fit(item.detail, "sans", W - M - x, each - name.size - 50, 49, lead=1.2)
        at = top + each * i + max(6, (each - 40 - name.size - 6 - text.height) / 2)
        page.put(text, x, page.put(name, x, at, INK) + 6, SOFT)


def statement_thing(page):
    """The sentence, and under it the thing it is about."""
    y = heading(page, 560, 118)
    y = under(page, page.note, y + 38, 260, 54)
    tall = LOW - y - 50
    names = page.pick(1 if tall < 260 else 2, page.title + " " + page.note)
    if tall > 330:
        run(page, names, 40, W - 40, min(tall, 460), (.72, 1))
    else:
        run(page, page.pick(3, page.title + " " + page.note), 40, W - 40, max(120, tall), (1, .8, .9))


def takeaway_plug(page):
    """The cable arrives."""
    y = heading(page, 420, 124)
    if page.note:
        y = page.put(page.fit(page.note, "serif-text", INNER, 260, 65, 40, lead=1.2), M, y + 40, INK)
    if page.sources:
        y = page.put(page.fit(page.source_line(), "sans", INNER, 100, 40, may_cut=True), M, y + 40, SOFT)
    colour, base = main_colour(page), port(page.left if page.left is not None else .5)
    tall = LOW + 20 - y - 40
    name = page.pick(1, page.title)[0]
    path, parts = run(page, [name], 40, 560, min(max(tall, 90), 380), end=False) if tall > 90 else ([(-20, base)], [])
    x = 700
    lay(page, [path + [(x, base)]], THICK, colour, "main cable", caps=False)
    details(page, parts, THICK, colour)
    plug(page, x - 4, base, 0, 34, colour)
    socket(page, x + 200, base - 4, min(74, max(44, FOOT - 14 - base)))


DRAW = {
    "question": [question_mark, question_things],
    "answer": [answer_tangle, answer_strip],
    "amounts": [amounts_length, amounts_thick],
    "part": [part_lines],
    "before_after": [before_after_lengths],
    "steps": [steps_route],
    "statement": [statement_thing],
    "takeaway": [takeaway_plug],
}
