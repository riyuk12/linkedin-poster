"""Marbles: a wooden marble run on a blue wall. One track runs through the whole story and a marble sits on every edge
between two slides. Things are painted on toy blocks; numbers are marbles that can be counted, or fill a tube to scale."""

import math
import random
from functools import lru_cache

from PIL import Image

from ..kit import FACES, H, INNER, M, TOP, W, Page, arc, bezier, mix, width
from ._craft import SIGNS, Layer, cast, limb, move, round_box, shadow, sign, spin, turned

FITS = "stories about many tries or steps: agents, reliability, tests, error rates, pipelines, automation, chance."
AVOID = "sad or serious news and formal topics, because it looks like a toy."
FOOT_INK = "#D8E0FF"

FACES.setdefault("toy", ("Jost.ttf", {"wght": 800}))
FACES.setdefault("toy-text", ("Jost.ttf", {"wght": 600}))

WALL, SHADE, CREAM, PALE, NAVY = "#1F3CBA", "#101F70", "#FFF5DF", "#D8E0FF", "#1B1140"
BIRCH, BIRCH_L, BIRCH_D, PLY = "#EDC48A", "#FBE6C0", "#BC8648", "#CF9C5E"
YELLOW, CORAL, MINT, MILK = "#FFC832", "#FF7F5E", "#64DDBE", "#F6F1E6"
COLOURS = (YELLOW, MINT, CORAL, MILK)
DARKER = {YELLOW: "#DF9F12", CORAL: "#D9512F", MINT: "#2FAE8E", MILK: "#CFC7B4", BIRCH: BIRCH_D}
DENT, RIM = "#152A8C", "#93A6F2"
BASE = 1190  # top of the track that runs through the story
THICK = 34  # of a track
R = 32  # of a loose marble


def ground(page):
    page.rect(0, 0, W, H, WALL)


# --- Wood and glass ---

@lru_cache(maxsize=64)
def _marble(colour, r, turn):
    """A glass marble with a twist of colour inside."""
    wide, c = 2 * r + 2, r + 1
    light, pale, dark = Layer(wide, wide), mix(colour, "#FFFFFF", .55), mix(colour, NAVY, .3)
    light.rect(0, 0, wide, wide, colour)
    twist = bezier((-r * 1.1, r * .12), (-r * .3, -r * .62), (r * .3, r * .5), (r * 1.1, -r * .16), 24)
    back = bezier((r * 1.1, r * .1), (r * .3, r * .98), (-r * .3, r * .04), (-r * 1.1, r * .36), 24)
    low = bezier((-r * 1.1, r * .44), (-r * .3, r * .2), (r * .3, r * .9), (r * 1.1, r * .32), 24)
    low += bezier((r * 1.1, r * .42), (r * .2, r * 1.06), (-r * .4, r * .4), (-r * 1.1, r * .52), 24)
    light.poly(move(spin(twist + back, turn * 45), c, c), pale)
    light.poly(move(spin(low, turn * 45), c, c), dark)
    # The side away from the light: the same glass, darker, outside a second circle
    lit, whole = Layer(wide, wide), Layer(wide, wide)
    lit.circle(c - r * .18, c - r * .2, r * 1.11, "#FFFFFF")
    whole.circle(c, c, r, "#FFFFFF")
    image = Image.composite(light.im, Image.blend(light.im, Image.new("RGBA", light.im.size, NAVY), .42), lit.im.getchannel("A"))
    light.im.paste(image)
    light.poly(limb(arc(c, c, r * .67, 202, 252, 8), r * .2, r * .12), "#FFFFFF")
    light.im.putalpha(whole.im.getchannel("A"))
    return light.im


def marble(page, x, y, r, colour, turn=0, shade=True, mark="marble", part=1.0):
    """part: how much of it is there, from the left."""
    picture = _marble(colour, round(r * 2) / 2, turn % 8)
    if shade:
        cast(page, picture, x, y, SHADE, r * .3, r * .5, max(1.5, r * .13), .65)
    if part < 1:
        keep, picture = picture, picture.copy()
        picture.paste((0, 0, 0, 0), (0, 0, picture.width, picture.height))
        cut = max(1, round(keep.width * part))
        picture.paste(keep.crop((0, 0, cut, keep.height)), (0, 0))
    page.paste(picture, x, y, mark)


def _slab(p, q, thick):
    n = math.dist(p, q)
    c, s = (q[0] - p[0]) / n, (q[1] - p[1]) / n
    return [(p[0] + a * c - b * s, p[1] + a * s + b * c) for a, b in round_box(0, 0, n, thick, 8)]


def rail(page, p, q, thick=THICK, pegs=(.16, .84), drop=20):
    """A plywood track from p to q, seen from the side; both are on its upper edge."""
    if p[0] > q[0]:
        p, q = q, p
    n = math.dist(p, q)
    c, s = (q[0] - p[0]) / n, (q[1] - p[1]) / n
    body = _slab(p, q, thick)
    shadow(page, body, SHADE, drop * .6, drop, drop * .3)
    page.poly(body, BIRCH, mark="track")
    for down, wide, colour in ((.13, .24, BIRCH_L), (.46, .1, PLY), (.68, .1, PLY), (.9, .2, BIRCH_D)):
        at = [(a[0] - s * down * thick + c * k, a[1] + c * down * thick + s * k) for a, k in ((p, 4), (q, -4))]
        page.stroke(at, wide * thick, colour, False)
    for t in pegs:
        x, y = p[0] + (q[0] - p[0]) * t - s * thick / 2, p[1] + (q[1] - p[1]) * t + c * thick / 2
        page.circle(x, y, thick * .25, "#8A5A28")
        page.circle(x - 1, y - 1, thick * .19, CORAL)


def on(p, q, t, r):
    """Where a marble lies on the track from p to q."""
    n = math.dist(p, q)
    c, s = (q[0] - p[0]) / n, (q[1] - p[1]) / n
    if c < 0:
        c, s = -c, -s
    return p[0] + (q[0] - p[0]) * t + s * r, p[1] + (q[1] - p[1]) * t - c * r


def base(page, x0=-20, x1=W + 20):
    """The track that runs through the story, with a marble on each edge between two slides."""
    first = 90 + 60 * page.rng.random()
    rail(page, (x0, BASE), (x1, BASE), pegs=[(x - x0) / (x1 - x0) for x in (first, first + 420, first + 840) if x0 + 30 < x < x1 - 30])
    for edge, x in ((page.left, 0), (page.right, W)):
        if edge is not None and x0 < x < x1:
            rnd = random.Random(int(edge * 1e9))
            marble(page, x, BASE - R, R, rnd.choice(COLOURS), rnd.randrange(8))


def dash(page, points, wide=11):
    """The way a marble came."""
    page.poly(limb(points, 1.5, wide), "#93A6F2")


def cube(page, x, y, half, angle):
    """A thing that does not roll."""
    sheet, c = Layer(3 * half, 3 * half), 1.5 * half
    sheet.poly(move(spin(round_box(-half, -half, half, half, 5), angle), c, c), CORAL)
    ell = [(half * .62, -half * .9), (half * .92, -half * .9), (half * .92, half * .92), (-half * .9, half * .92), (-half * .9, half * .62), (half * .62, half * .62)]
    sheet.poly(move(spin(ell, angle), c, c), DARKER[CORAL])
    sheet.poly(move(spin(round_box(-half * .7, -half * .7, half * .25, -half * .5, 4), angle), c, c), "#FFD0C2")
    cast(page, sheet.im, x, y, SHADE, half * .3, half * .5, 4)
    page.paste(sheet.im, x, y, "cube")


# --- Things: painted blocks, and a few toys of its own. Toys stand on y = 0, up is negative, about 200 tall. ---

def _top(c, d):
    half = [(0, -164), (54, -152), (92, -112), (60, -62), (0, 0)]
    return [(BIRCH, round_box(-9, -204, 9, -150, 6)), (c, [(-x, y) for x, y in half] + half[::-1]), (d, half),
            (MILK, [(-92, -112), (92, -112), (79, -92), (-79, -92)]), (NAVY, [(-66, -72), (66, -72), (57, -58), (-57, -58)])]


def _skittle(c, d):
    half = bezier((0, -204), (36, -204), (32, -160), (15, -142), 12) + bezier((15, -142), (16, -110), (46, -84), (44, -46), 14) + bezier((44, -46), (42, -20), (32, -8), (26, 0), 8) + [(0, 0)]
    return [(c, [(-x, y) for x, y in half] + half[::-1]), (d, [(12, -198), *[p for p in half if p[1] > -198], (12, 0)]), (MILK, [(-17, -130), (17, -130), (23, -112), (-23, -112)])]


def _arch(c, d):
    door = arc(0, -46, 46, 180, 360, 24)
    return [(c, [(-96, 0), (-96, -112), (96, -112), (96, 0), (46, 0), *door[::-1], (-46, 0)]), (d, [(70, 0), (70, -112), (96, -112), (96, 0)]),
            (YELLOW if c != YELLOW else CORAL, [(-78, -114), (0, -200), (78, -114)]), (DARKER[YELLOW if c != YELLOW else CORAL], [(22, -114), (0, -200), (78, -114)])]


def _wheel(c, d):
    spokes = [(BIRCH_D, move(spin(round_box(-76, -7, 76, 7, 3), a), 0, -98)) for a in (15, 75, 135)]
    ring = arc(0, -98, 98, 0, 360, 72) + arc(0, -98, 68, 360, 0, 72)
    return [(DENT, arc(0, -98, 72, 0, 360, 60)), *spokes, (c, ring), (d, arc(0, -98, 98, 10, 100, 24) + arc(0, -98, 84, 100, 10, 24)),
            (BIRCH, arc(0, -98, 24, 0, 360, 30)), (CORAL if c != CORAL else YELLOW, arc(0, -98, 12, 0, 360, 24))]


def _stacker(c, d):
    out = [(BIRCH, round_box(-9, -190, 9, -20, 6)), (BIRCH_D, round_box(-86, -20, 86, 0, 8))]
    for i, colour in enumerate((c, *[k for k in COLOURS if k != c][:3])):
        w, y = 82 - 15 * i, -20 - 37 * i
        out += [(colour, round_box(-w, y - 36, w, y - 1, 17)), (DARKER[colour], round_box(w * .3, y - 36, w, y - 1, 17)), (colour, round_box(w * .1, y - 36, w * .7, y - 1, 0))]
    return out + [(CORAL if c != CORAL else YELLOW, arc(0, -184, 20, 0, 360, 30))]


def _car(c, d):
    wheels = [(tone, arc(x, -28, r, 0, 360, 36)) for x in (-60, 62) for tone, r in ((NAVY, 30), (BIRCH, 20), (NAVY, 6))]
    return [(c, bezier((-112, -30), (-116, -84), (-104, -86), (-70, -88), 10) + bezier((-70, -88), (-50, -142), (-30, -146), (12, -146), 10)
                + bezier((12, -146), (40, -146), (50, -110), (62, -90), 10) + bezier((62, -90), (112, -86), (116, -70), (114, -30), 10)),
            (d, round_box(-112, -52, 114, -28, 8)), (MILK, [(-50, -92), (-36, -128), (-6, -128), (-6, -92)]), (MILK, [(8, -92), (8, -128), (20, -126), (42, -92)]), *wheels]


def _bucket(c, d):
    handle = arc(0, -140, 70, 180, 360, 30) + arc(0, -140, 61, 360, 180, 30)
    return [(BIRCH_D, handle), (c, [(-78, -140), (78, -140), (58, 0), (-58, 0)]), (d, [(34, -140), (78, -140), (58, 0), (26, 0)]), (MILK, round_box(-84, -152, 84, -130, 8))]


def _bell(c, d):
    half = bezier((0, -176), (46, -176), (52, -130), (56, -86), 14) + bezier((56, -86), (60, -52), (74, -42), (88, -30), 10) + [(0, -30)]
    return [(BIRCH_D, arc(0, -188, 15, 0, 360, 24)), (NAVY, arc(0, -22, 20, 0, 360, 24)), (c, [(-x, y) for x, y in half] + half[::-1]),
            (d, [(20, -168), *[p for p in half if p[0] > 20], (30, -30)]), (MILK, [(-59, -66), (59, -66), (63, -52), (-63, -52)])]


TOYS = {
    "top": (_top, "spin turn balance"), "skittle": (_skittle, "fall drop throw"), "arch": (_arch, "bridge structure foundation architect"),
    "wheel": (_wheel, "loop cycle repeat iterat retry again"), "stacker": (_stacker, "layer stack level size"),
    "car": (_car, "car drive vehicle travel"), "bucket": (_bucket, "collect batch bucket gather"),
}
SHAPES = {  # painted on a block, right for any subject
    "circle": arc(0, 0, 1, 0, 360, 60), "square": round_box(-.86, -.86, .86, .86, .1), "triangle": [(0, -.98), (1.02, .8), (-1.02, .8)],
    "diamond": [(0, -1.08), (.92, 0), (0, 1.08), (-.92, 0)], "cross": [(a * x, b * y) for x, y, a, b in (
        (.34, 1, -1, -1), (.34, 1, 1, -1), (.34, .34, 1, -1), (1, .34, 1, -1), (1, .34, 1, 1), (.34, .34, 1, 1), (.34, 1, 1, 1), (.34, 1, -1, 1),
        (.34, .34, -1, 1), (1, .34, -1, 1), (1, .34, -1, -1), (.34, .34, -1, -1))],
    "star": [p for i in range(5) for p in (arc(0, .06, 1.08, i * 72 - 90, i * 72 - 90, 1)[0], arc(0, .06, .5, i * 72 - 54, i * 72 - 54, 1)[0])]}
OBJECTS = {**{name: words for name, (_, words) in TOYS.items()}, **{name: "" for name in SHAPES}, **SIGNS}
NEUTRAL = (*TOYS, *SHAPES)


def blocks(page, count, text):
    """Names of things that can carry something, so no toys: a geometric block takes the place of each toy."""
    names = page.pick(count, text)
    spare = [name for name in page.rng.sample(sorted(SHAPES), len(SHAPES)) if name not in names]
    return [spare.pop() if name in TOYS else name for name in names]


@lru_cache(maxsize=24)
def _thing(name, colour, size, angle):
    """A block or a toy as a picture, and how far its middle is from the middle of what stands on the ground."""
    if name in TOYS or name == "bell":
        draw = _bell if name == "bell" else TOYS[name][0]
        k = size / 204
        sheet = Layer(236 * k, size + 4)
        for tone, points in draw(colour, DARKER[colour]):
            sheet.poly(move(points, 118 * k, size + 2, k), tone)
        return turned(sheet.im, angle)
    d, rise = size * .13, size * .1  # the top and the right side, seen a little from above
    sheet = Layer(size + 2 * d + 4, size + rise + 4)
    x, y, r = d + 2, rise + 2, size * .06
    sheet.poly([(x + r, y), (x + d, y - rise), (x + size + d, y - rise), (x + size - r, y + 1)], BIRCH_L)
    sheet.poly([(x + size, y + r), (x + size - r, y), (x + size + d, y - rise), (x + size + d, y + size - rise - r), (x + size, y + size - r)], BIRCH_D)
    sheet.poly(round_box(x, y, x + size, y + size, r), BIRCH)
    b = size * .075
    sheet.poly(round_box(x + b, y + b, x + size - b, y + size - b, r), DARKER[colour])
    sheet.poly(round_box(x + b, y + b + size * .02, x + size - b, y + size - b, r), colour)
    if name in SHAPES:
        sheet.poly(move(SHAPES[name], x + size / 2, y + size / 2, size * .25), NAVY)
    else:
        sign(sheet, name, x + size / 2, y + size / 2, size * .6, NAVY)
    return turned(sheet.im, angle)


def stand(page, name, x, floor, size, colour, angle=0):
    """A thing that stands on the floor, its middle at x."""
    picture = _thing(name, colour, round(size), angle)
    # The picture of a block is a little higher than the block, and a turned one has empty corners
    a = math.radians(abs(angle))
    low = size / 2 * (math.cos(a) + math.sin(a)) if name not in TOYS and name != "bell" else size / 2
    y = floor - low - (size * .05 * math.cos(a) if name not in TOYS and name != "bell" else 0) + 1
    cast(page, picture, x, y, SHADE, size * .07, size * .09, max(3, size * .035), .55)
    page.paste(picture, x, y, "toy" if name in TOYS else "block")


def row(page, names, x0, x1, floor, size, start=0):
    """Things side by side on a floor, spread over the width."""
    size = min(size, (x1 - x0) / len(names) / 1.22)
    for i, name in enumerate(names):
        stand(page, name, x0 + (x1 - x0) * (i + .5) / len(names), floor, size, COLOURS[(i + start) % 4])


def pile(page, names, middle, rows, size, start=0):
    """A pyramid of blocks around x = middle. The first name is on top."""
    i = len(names)
    # From the ground up and from right to left, because the sides of the blocks point up and right
    for level in range(rows):
        count = rows - level
        spots = [middle + (n - (count - 1) / 2) * size * 1.2 + page.rng.uniform(-.05, .05) * size for n in range(count)]
        for x in spots[::-1]:
            i -= 1
            stand(page, names[i], x, BASE - level * size, size, COLOURS[(i + start) % 4], page.rng.choice((-2, 2)) if rows > 1 and level == rows - 1 else 0)


# --- Words ---

def heading(page, tall=330, largest=106):
    return page.put(page.fit(page.title, "toy", INNER, tall, largest, 44, lead=1.08, track=-10), M, TOP, CREAM)


def under(page, text, y, tall=130, largest=49, gap=26):
    return page.put(page.fit(text, "toy-text", INNER, tall, largest, lead=1.2), M, y + gap, PALE) if text else y


def plank(page, text, floor, tall=130, largest=49):
    """The note, painted on a board that lies on the floor: (its upper edge, what draws it). Draw it last: things that
    stand on it throw their shadow on it."""
    if not text:
        return floor, lambda: None
    block = page.fit(text, "toy-text", INNER - 72, tall, largest, lead=1.16)
    top = floor - block.height - 40

    def draw():
        page.poly(round_box(M - 20, top, W - M + 20, floor, 8), BIRCH, mark="board")
        page.rect(M - 14, top, W - M + 14, top + 7, BIRCH_L)
        page.rect(M - 14, floor - 8, W - M + 14, floor, BIRCH_D)
        page.put(block, M + 36, top + 19, NAVY)
    return top, draw


# --- Question ---

def _hopper(page, x, mouth, k, colours):
    """A hopper full of marbles; its opening ends at `mouth`."""
    r = R * min(1, k * 1.05)
    for i, (dx, dy) in enumerate(((-72, -188), (0, -196), (72, -188), (-37, -246), (37, -248))):
        marble(page, x + dx * k, mouth + dy * k, r, colours[i % len(colours)], i * 3, False)
    body = [(-120, -170), (120, -170), (30, -54), (30, 0), (-30, 0), (-30, -54)]
    shadow(page, move(body, x, mouth, k), SHADE, 12, 20, 6)
    page.poly(move(body, x, mouth, k), BIRCH, mark="hopper")
    page.poly(move([(30, -54), (30, 0), (12, 0), (12, -58), (92, -170), (120, -170)], x, mouth, k), BIRCH_D)
    page.poly(move(round_box(-136, -190, 136, -160, 9), x, mouth, k), BIRCH_L)
    page.poly(move(round_box(-136, -172, 136, -160, 6), x, mouth, k), PLY)


def question_run(page):
    """Marbles leave the hopper, and not all of them arrive."""
    y = under(page, page.note, heading(page, 560, 144), gap=30)
    free = BASE - y
    if free < 470:
        return _blocks(page, y)
    colours = page.rng.sample(COLOURS, 4)
    k = min(1, free / 700)
    mouth = y + 40 + 262 * k
    base(page)
    a = (56, mouth + 2 * R + 14), (800, mouth + 2 * R + 14 + 66 * k)
    second = free > 640
    names = page.pick(2, page.title)
    if second:
        drop = 100 + 70 * (free - 640) / 200 if free < 840 else 170
        b = (1012, a[1][1] + drop), (300, a[1][1] + drop + 46)
        room = BASE - b[0][1] - 30 - THICK - 26
    else:
        room = BASE - a[0][1] - 32 * k - THICK - 44
    size = min(200, room / 1.12)
    if size >= 84:
        for i, name in enumerate(names):
            stand(page, name, ((600, 850) if second else (190, 440))[i], BASE, size, colours[i])
    _hopper(page, 190, mouth, k, colours)
    tracks = [(a, (.18, .46, .66)[:3])] + ([(b, (.22, .52, .7))] if second else [])
    for n, ((p, q), spots) in enumerate(tracks):
        rail(page, p, q)
        for i, t in enumerate(spots):
            marble(page, *on(p, q, t + page.rng.uniform(-.03, .03), R), R, colours[(i + n) % 4], i * 3 + n)
    # One that flies off, and one that lands
    end = a[1]
    dash(page, bezier((end[0] + 24, end[1] - 74), (end[0] + 110, end[1] - 84), (end[0] + 156, end[1] - 50), (end[0] + 170, end[1] - 4)))
    marble(page, end[0] + 176, end[1] + 28, R, colours[3], 2)
    if second:
        x, top = b[1][0] - 90, b[1][1]
        dash(page, bezier((b[1][0] - 20, top - 50), (x + 24, top - 50), (x + 4, top - 10), (x, top + 30)))
        marble(page, x - 2, max(top + 62, BASE - R - 60) if BASE - R - top > 150 else BASE - R, R, colours[2], 5)


def _blocks(page, y):
    """What fits under a long question: a row of blocks and one marble."""
    base(page)
    free = BASE - y - 50
    size = min(200, free / 1.12)
    row(page, page.pick(4 if size < 150 else 3, page.title), M - 10, W - 210, BASE, size, page.rng.randrange(4))
    marble(page, W - 140, BASE - R, R, page.rng.choice(COLOURS), 3)


def question_tower(page):
    """A tower of blocks with a marble on top."""
    y = under(page, page.note, heading(page, 560, 144), gap=30)
    free = BASE - y - 60
    rows = next((n for n in (3, 2) if (free - 70) / n / 1.02 >= 130), 0)
    if not rows:
        return _blocks(page, y)
    base(page)
    size = min(205, (free - 70) / rows / 1.02)
    middle, start = page.rng.uniform(400, 640), page.rng.randrange(4)
    pile(page, blocks(page, rows * (rows + 1) // 2, page.title), middle, rows, size, start)
    top = BASE - rows * size
    r = min(46, size * .26)
    marble(page, middle - size * .02, top - r - size * .03, r, COLOURS[(start + 2) % 4], 1)
    side = 1 if middle < 520 else -1
    x = middle + side * (size * rows * .62 + 110)
    dash(page, bezier((middle + side * size * .5, top - r * 1.4), (middle + side * size * 1.1, top - r * 1.6), (x, top + 40), (x, (top + BASE) / 2 - R - 14)))
    marble(page, x, (top + BASE) / 2 + 14, R, COLOURS[(start + 3) % 4], 6)


# --- Answer ---

def answer_parade(page):
    """Everybody takes the same way: one long ramp on piles of blocks, and one cube that does not roll."""
    y = under(page, page.note, heading(page, 470, 144), gap=30)
    free = BASE - y - 2 * R - THICK - 76
    piles = next(((3, 2, 1)[3 - n:] for n in (3, 2) if free / n / 1.05 >= 96), None)
    if not piles:
        return _blocks(page, y)
    base(page)
    size = min(170, free / piles[0] / 1.05)
    gap = 310 if len(piles) == 3 else 460
    first = 200 if len(piles) == 3 else 250
    names, i = blocks(page, sum(piles), page.title + " " + page.note), 0
    for n, many in list(enumerate(piles))[::-1]:
        for level in range(many):
            stand(page, names[i % len(names)], first + n * gap, BASE - level * size, size, COLOURS[(i + n) % 4])
            i += 1
    slope = size / gap

    def edge(x):  # upper edge of the ramp, which rests on the right corners of the piles
        return BASE - piles[0] * size * 1.0 - size * .1 + slope * (x - first - size * .63) - THICK * 1.02
    p, q = (24, edge(24)), (964, edge(964))
    rail(page, p, q)
    colour, long = page.rng.choice((YELLOW, MINT, MILK)), math.dist(p, q)
    odd = page.rng.choice((2, 3, 4))
    at = long - 70
    for n in range(8):
        half = R * 1.02 if n == odd else R
        x, y2 = on(p, q, at / long, half)
        if n == odd:
            cube(page, x, y2, half, math.degrees(math.atan(slope)))
        else:
            marble(page, x, y2, R, colour, n * 3)
        at -= 2 * R + 6 + (8 if n in (odd, odd - 1) else 0)


def answer_hopper(page):
    """Far more marbles than the hopper can take."""
    y = under(page, page.note, heading(page, 470, 144), gap=30)
    free = BASE - y - 30
    if free < 380:
        return _blocks(page, y)
    base(page)
    k = min(1.35, free / 560)
    colours = page.rng.sample(COLOURS, 4)
    x, mouth = W / 2, BASE - 2 * R - 16
    body = [(-290, -300), (290, -300), (46, -92), (46, 0), (-46, 0), (-46, -92)]
    rim, half = mouth - 300 * k, 290 * k
    size = min(210, (mouth - rim) * .56)
    names = page.pick(2, page.title + " " + page.note)
    for side, name, c in zip((-1, 1), names, colours):
        stand(page, name, x + side * (330 if size > 150 else 300), BASE, size, c, 0)
    r, i = R, 0
    top = y + 40 + r
    for level in range(12):
        cy = rim - r * .5 - level * r * 1.74
        reach = half * 1.02 * (1 - (level / 7.5) ** 1.5) if level < 7 else 0
        count = int(reach * 2 / (2 * r))
        if cy < top or count < 1:
            break
        for n in range(count):
            i += 1
            marble(page, x + (n - (count - 1) / 2) * 2 * r + page.rng.uniform(-2, 2), cy, r, colours[(i * 7 + level) % 4], i * 5, False)
    shape = move(body, x, mouth, k)
    shadow(page, shape, SHADE, 12, 22, 7)
    page.poly(shape, BIRCH, mark="hopper")
    page.poly(move([(46, -92), (46, 0), (16, 0), (16, -100), (216, -300), (290, -300)], x, mouth, k), BIRCH_D)
    page.poly(move(round_box(-314, -324, 314, -286, 10), x, mouth, k), BIRCH_L)
    page.poly(move(round_box(-314, -300, 314, -286, 6), x, mouth, k), PLY)
    marble(page, x, BASE - R, R, colours[0], 4)
    for side in (-1, 1):  # these fall off the rim
        out = min(W / 2 - 60, half + 78)
        dash(page, bezier((x + side * (half + 6), rim - 60), (x + side * (out - 10), rim - 70), (x + side * out, rim - 20), (x + side * out, rim + 26)))
        marble(page, x + side * out, rim + 58, R, colours[2 + (side > 0)], side + 3)


# --- Data ---

def _counts(page):
    """The number of marbles that is full, when every value can be shown marble by marble."""
    numbers = [i.number for i in page.items]
    if any(n != int(n) for n in numbers) or max(numbers) > 100:
        return 0
    return 100 if "%" in page.items[0].value else int(max(numbers))


def _grid(count, room, tall, most=78):
    """(columns, size) that make the marbles as large as possible; full rows are easier to count."""
    def size(c):
        return min(most, room / c, tall / math.ceil(count / c))
    best = max(range(1, min(count, 25) + 1), key=size)
    full = [c for c in (1, 2, 3, 4, 5, 10, 20) if c <= count and count % c == 0 and size(c) > .72 * size(best)]
    top = max(map(size, full), default=0)
    cols = min((c for c in full if size(c) > .8 * top), default=best)  # nearly as large, but taller
    return cols, size(cols)


def _glass(page, x0, x1, top, floor):
    """An open glass tube standing on the floor."""
    shadow(page, round_box(x0 - 10, top, x1 + 10, floor, 14), SHADE, 14, 16, 7, .5)
    page.rect(x0 - 10, top, x1 + 10, floor, RIM, 14, mark="tube")
    page.rect(x0 - 6, top, x1 + 6, floor - 4, DENT, 10)


def _shine(page, x0, x1, top, floor):
    page.rect(x0 - 16, top - 10, x1 + 16, top + 3, RIM, 6)
    page.rect(x0 - 1, top + 12, x0 + 3, floor - 18, "#4C63C8", 2)


def _lid(page, x0, x1, y):
    """The weight on top of the marbles. Its lower edge is the value."""
    page.rect(x0 - 5, y - 22, x1 + 5, y, BIRCH, 5, mark="lid")
    page.rect(x0 - 5, y - 22, x1 + 5, y - 15, BIRCH_L, 4)
    page.rect(x0 - 5, y - 5, x1 + 5, y, BIRCH_D, 3)
    page.rect((x0 + x1) / 2 - 9, y - 40, (x0 + x1) / 2 + 9, y - 20, CORAL, 6)


def _tube(page, item, x, room, top, floor, colour, most, full):
    """One value as a tube of marbles around x. full: marbles that fill it when they can be counted, else 0."""
    n = item.number
    if full:
        cols, d = _grid(full, room, floor - top - 8)
        rows = math.ceil(full / cols)
        x0, x1, low = x - cols * d / 2, x + cols * d / 2, floor - 6
        _glass(page, x0, x1, low - rows * d - 6, floor)
        for i in range(int(n)):
            marble(page, x0 + d * (i % cols + .5), low - d * (i // cols + .5), d / 2 - .4, colour, i * 5 + i // cols * 3, False, "marble" if i < 2 else "")
        _shine(page, x0, x1, low - rows * d - 6, floor)
        page.scale(item, n * d)
        return
    cols = max(2, round(room / 44))
    d = min(48, room / cols)
    x0, x1, low = x - cols * d / 2, x + cols * d / 2, floor - 6
    long = (low - top - 46) * n / most
    _glass(page, x0, x1, top, floor)
    for level in range(math.ceil(long / d)):
        for c in range(cols):
            y = low - d * (level + .5)
            if y + d / 2 > low - long + 1:
                marble(page, x0 + d * (c + .5), y, d / 2 - .4, colour, level * 3 + c * 5, False, "marble" if level < 1 else "")
    page.rect(x0 - 6, max(top, low - long - d - 2), x1 + 6, low - long, DENT)  # nothing above the value
    _lid(page, x0, x1, low - long)
    _shine(page, x0, x1, top, floor)
    page.scale(item, long)


def _columns(page, y, floor, largest):
    """Values as tubes next to each other, with their words above. False when the words are too long for that."""
    count = len(page.items)
    gap = 26
    room = (INNER + 24 - gap * (count - 1)) / count
    sizes = {}
    for what, face, sizes_ in (("value", "toy", (largest, 87, 79, 72, 65, 59, 54, 49, 44)), ("label", "toy-text", (49, 44, 40)), ("detail", "toy-text", (40, 36))):
        words = [getattr(i, what) for i in page.items if getattr(i, what)]
        parts = words if what == "value" else [w for text in words for w in text.split()]
        size = next((s for s in sizes_ if all(width(w, face, s) <= room for w in parts)), None)
        if size is None:
            return False
        sizes[what] = size
    texts = [(page.fit(i.value, "toy", room, 120, sizes["value"], sizes["value"], lines=1),
              page.fit(i.label, "toy-text", room, 140, sizes["label"], sizes["label"], lead=1.1, lines=3),
              page.fit(i.detail, "toy-text", room, 140, sizes["detail"], sizes["detail"], lead=1.1, lines=3) if i.detail else None) for i in page.items]
    if any(t and t.cut for three in texts for t in three):
        return False
    high = max(sum(block.height + 10 for block in three if block) - 10 for three in texts)
    top = y + 30 + high + 30
    if floor - top < 250:
        return False
    top = max(top, floor - 620)
    full = _counts(page)
    most = max(i.number for i in page.items)
    for i, (item, (value, label, detail)) in enumerate(zip(page.items, texts)):
        x = M - 12 + room / 2 + i * (room + gap)
        _tube(page, item, x, min(room - 26, 400), top, floor, COLOURS[i % 4], most, full)
        at = top - 30 - high
        at = page.put(value, x, at, CREAM, "m") + 10
        at = page.put(label, x, at, CREAM, "m") + 10
        if detail:
            page.put(detail, x, at, PALE, "m")
    return True


def _rows(page, y, bottom):
    """Values as marbles on tracks below each other: room for long words."""
    rows = len(page.items)
    top = y + 26
    each = min(250, (bottom + 14 - top) / rows)
    top += max(0, bottom + 14 - top - each * rows) / 2
    most = max(i.number for i in page.items)
    size = next(s for limit, s in ((230, 72), (180, 59), (140, 49), (0, 44)) if each > limit)

    def spare(item, size):
        return INNER - width(item.value, "toy", size) - width(item.label, "toy", size) - 50
    second = 0
    if any(i.detail and width(i.detail, "toy-text", 36) > spare(i, size) for i in page.items):
        size, second = min(size, 54 if each > 180 else 44 if each > 150 else 40 if each > 132 else 36), 42 if each > 150 else 36
    thick = 16 if each > 150 else 10
    d = max(18, min(62, each - size - second - 12 - thick - 14))
    rate = (INNER - 34) / most
    for i, item in enumerate(page.items):
        at = top + i * each
        value = page.fit(item.value, "toy", 420, size * 1.1, size, 36, lines=1)
        words = at if item.detail or not second else at + second * .6
        page.put(value, W - M, words, CREAM, "r")
        label = page.fit(item.label, "toy", INNER - value.width - 30, size * 1.1, size, 36, lines=1)
        page.put(label, M, words, CREAM)
        if item.detail and second:
            page.put(page.fit(item.detail, "toy-text", INNER, 44, 40 if each > 150 else 36, 36, lines=1), M, at + size, PALE)
        elif item.detail:
            text = page.fit(item.detail, "toy-text", spare(item, size) + 16, size, 44, 36, lines=1)
            page.put(text, M + label.width + 18, at + (size - text.size) * .6, PALE)
        floor, colour, long = at + size + second + 12 + d, COLOURS[i % 4], item.number * rate
        rail(page, (M - 10, floor), (W - M + 10, floor), thick, (), thick * .35)
        for n in range(math.ceil(long / d)):
            marble(page, M + d * (n + .5), floor - d / 2, d / 2 - .4, colour, n * 3 + i, False, "marble" if n < 1 else "", min(1, (long - n * d) / d))
        page.rect(M + long, floor - d - 6, M + long + 20, floor, CREAM, 5, mark="stop")  # its left side is the value
        page.rect(M + long + 13, floor - d - 6, M + long + 20, floor, DARKER[MILK], 3)
        page.scale(item, long)


def amounts_marbles(page):
    """Every value is a heap of marbles: counted one by one where that is possible, else filled to scale."""
    many = len(page.items) > 4
    y = heading(page, 170 if many else 230, 96)
    y = under(page, page.measure, y, 100, 40 if many else 44, 22)
    base(page)
    floor, board = plank(page, page.note, BASE, 130, 40 if many else 44)
    if not _columns(page, y, floor, 87):
        _rows(page, y, floor - 24)
    board()


def before_after_tubes(page):
    """Two wide tubes."""
    y = heading(page, 330, 106)
    y = under(page, page.measure, y, 100, 49, 24)
    base(page)
    floor, board = plank(page, page.note, BASE, 120, 49)
    if not _columns(page, y, floor, 106):
        _rows(page, y, floor - 24)
    board()


def part_tray(page):
    """A tray with a dent for every unit. The part is there; the rest is only the dents."""
    y = heading(page, 230, 96)
    share, rest = page.items[0], page.items[1].label if len(page.items) > 1 else ""
    value = page.fit(share.value, "toy", 430, 106, 106, 54, lines=1, track=-10)
    label = page.fit(share.label, "toy-text", INNER - value.width - 26, max(value.size, 118), 65, lead=1.04)
    below = label.cut  # long words next to a wide value: the label goes under it
    if below:
        label = page.fit(share.label, "toy-text", INNER, 60, 54, lines=1)
    high = max(value.size, 0 if below else label.height)
    y += 34
    page.put(value, M, y + (high - value.size) / 2, YELLOW)
    if below:
        y = page.put(label, M, y + high + 6, CREAM) + 14
    else:
        page.put(label, M + value.width + 26, y + (high - label.height) * .6, CREAM)
        y += high + 20
    if rest:
        page.circle(M + 21, y + 25, 21, RIM, mark="dent")
        page.circle(M + 21, y + 25, 17, DENT)
        text = page.fit(rest, "toy-text", INNER - 60, 54, 44, 36, lines=1)
        y = page.put(text, M + 58, y + (50 - text.size) / 2, PALE) + 8
    base(page)
    floor, board = plank(page, page.note, BASE, 130, 44)
    room, tall = INNER - 10, floor - y - 26 - 36
    cols, d = _grid(page.whole, room, tall, 230)
    rows = math.ceil(page.whole / cols)
    x0, top = W / 2 - cols * d / 2, floor - 18 - rows * d
    frame = round_box(x0 - 18, top - 18, x0 + cols * d + 18, floor, 16)
    shadow(page, frame, SHADE, 14, 18, 7)
    page.poly(frame, BIRCH, mark="tray")
    page.poly(round_box(x0 - 14, top - 18, x0 + cols * d + 14, top - 11, 4), BIRCH_L)
    page.rect(x0 - 8, top - 8, x0 + cols * d + 8, floor - 10, DENT, 10)
    full, r = int(page.part), d * .43
    for i in range(page.whole):
        x, at = x0 + d * (i % cols + .5), top + d * (i // cols + .5)
        if i >= page.part or i >= full:
            page.circle(x, at, r, RIM, mark="dent")
            page.circle(x, at, r - max(1.6, r * .09), "#0E1C66")
        if i < page.part:
            marble(page, x, at, r, YELLOW, i * 5 + i // cols, False, "marble" if i < full else "", 1 if i < full else page.part - full)
    page.count_drawn(page.part, page.whole, YELLOW, DENT, "outline")
    board()


# --- Words with pictures ---

def steps_machine(page):
    """One marble passes all the steps, from track to track."""
    count = len(page.items)
    y = heading(page, 300 if count < 3 else 230, 96)
    top = y + 34
    each = min(350, (BASE - 20 - top) / count)
    top += (BASE - 20 - top - each * count) / 2
    base(page)
    colour, x, tilt = page.rng.choice((YELLOW, MINT, MILK)), 520, 26
    r = min(R, each * .12)
    tracks = []
    for i in range(count):
        floor = top + each * (i + 1) - THICK - 22
        tracks.append(((50, floor - tilt), (420, floor)) if i % 2 == 0 else ((462, floor - tilt), (92, floor)))
    for i, (item, name, (p, q)) in enumerate(zip(page.items, page.step_objects(), tracks)):
        side = 1 if i % 2 == 0 else -1  # which way it runs down
        size = min(190, (each - THICK - 40 - tilt) / 1.12)
        slope = math.degrees(math.atan2(tilt, 370)) * side
        t = .1 + size / 2 / 370
        rail(page, p, q, THICK * .85, (.5,))
        spot = p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t
        stand(page, name, spot[0], spot[1] + size * math.sin(math.radians(abs(slope))) * .5 + 1, size, COLOURS[(COLOURS.index(colour) + 1 + i) % 4], slope)
        mx, my = on(p, q, .86, r)
        marble(page, mx, my, r, colour, i * 3)
        # Over the end and down to the next track, or to the one that runs on to the next slide
        low = (tracks[i + 1][0][1] if i < count - 1 else BASE) - 18
        out = q[0] + side * 26
        if low - q[1] > 30:
            dash(page, bezier((mx + side * (r + 6), my), (out, my + 2), (out + side * 4, q[1] - 10), (out + side * 4, low)), 8)
        name_ = page.fit(item.label, "toy", W - M - x, 72, 65 if each > 280 else 54, 36, lines=1)
        text = page.fit(item.detail, "toy-text", W - M - x, each - name_.size - 22, 49, lead=1.16)
        at = top + each * i + (each - 10 - name_.height - 8 - text.height) / 2
        page.put(text, x, page.put(name_, x, at, YELLOW) + 8, CREAM)


def statement_jump(page):
    """The marble has left the track, towards the things the sentence is about."""
    y = under(page, page.note, heading(page, 620, 118), 230, 54, 40)
    free = BASE - y - 40
    if free < 330:
        return _blocks(page, y)
    base(page)
    rows = 2 if free > 480 else 1
    names = (blocks if rows == 2 else Page.pick)(page, 3, page.title + " " + page.note)
    colours = page.rng.sample(COLOURS, 4)
    size = min(200, free / 2.7)
    x = 800
    stand(page, names[1], x + size * .62, BASE, size, colours[1])
    stand(page, names[2], x - size * .62, BASE, size, colours[2])
    if rows == 2:
        stand(page, names[0], x, BASE - size, size, colours[0], -3)
    end = (400, BASE - free * .5)
    rail(page, (-20, end[1] - 74), end)
    marble(page, *on((-20, end[1] - 74), end, .34, R), R, colours[3], 2)
    land = (x - size * (.2 if rows == 2 else .62), BASE - rows * size - size * .1 - R - 26)
    lift = min(end[1], land[1]) - min(90, free * .16)
    way = bezier((end[0] + 10, end[1] - 58), (end[0] + 110, lift), (land[0] - 90, lift - 10), (land[0] - 24, land[1] - 26))
    dash(page, way)
    marble(page, *land, R, colours[3], 6)


def takeaway_bell(page):
    """The marble arrives: at the end of the track it rings the bell."""
    y = heading(page, 440, 118)
    if page.note:
        y = page.put(page.fit(page.note, "toy-text", INNER, 230, 65, 40, lead=1.18), M, y + 34, CREAM)
    if page.sources:
        y = page.put(page.fit(page.source_line(), "toy-text", INNER, 90, 40, may_cut=True), M, y + 34, PALE)
    end = 1000
    base(page, x1=end)
    free = BASE - y - 40
    size = min(270, free / 1.25)
    # The bell hangs from a post at the end of the track, as high as the marble
    x, hook = 872, BASE - size * 1.12
    page.rect(end - 34, hook - 14, end - 14, BASE, BIRCH, 5, mark="post")
    page.rect(end - 21, hook - 14, end - 14, BASE, BIRCH_D, 4)
    page.rect(x - 20, hook - 14, end - 14, hook + 4, BIRCH_L, 5)
    stand(page, "bell", x, BASE - size * .1, size * .94, YELLOW, -8)
    r = min(44, size * .18)
    marble(page, x - size * .48 - r, BASE - r, r, CORAL, 4)
    left = x - size * .48 - r * 2 - 100
    dash(page, [(left + 14, BASE - r), (left + 88, BASE - r)])
    for turn in (205, 235, 265):  # the sound
        a, b = (arc(x - 8, BASE - size * .5, size * k, turn, turn, 1)[0] for k in (.66, .78))
        page.stroke([a, b], 8, YELLOW)
    if free > 400:
        pile(page, blocks(page, 3, page.title), 60 + (left - 60) / 2, 2, min(205, (left - 70) / 2.35, (free - 20) / 2.1), page.rng.randrange(4))
    elif size > 110:
        row(page, page.pick(2, page.title), 50, left, BASE, size * .8)


DRAW = {
    "question": [question_run, question_tower],
    "answer": [answer_parade, answer_hopper],
    "amounts": [amounts_marbles],
    "part": [part_tray],
    "before_after": [before_after_tubes],
    "steps": [steps_machine],
    "statement": [statement_jump],
    "takeaway": [takeaway_bell],
}
