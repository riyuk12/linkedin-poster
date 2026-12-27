"""The things that can hang on the workshop wall, drawn from plain shapes. Our own drawings, so no licence to keep.

Each function gets a colour and its shade, and returns [(colour, polygon)], back to front, in a space about 200 tall
around (0, 0). The colour CUT makes a hole through everything before it.
"""

import math

from ..kit import arc, bezier

STEEL, STEEL_2, WOOD, WOOD_2, DARK = "#F4EDDA", "#CFC7B0", "#E9A15B", "#CC8141", "#14302A"
YELLOW, CORAL, SKY, GLASS, LIME = "#FFC42E", "#FF7452", "#8FD0F0", "#D3EDF2", "#D9F06A"
SHADES = {YELLOW: "#E5A512", CORAL: "#DE5233", SKY: "#5FAFD8"}
CUT = "cut"


# --- Shapes ---

def box(x0, y0, x1, y1, r=0):
    r = min(r, (x1 - x0) / 2, (y1 - y0) / 2)
    if r <= 0:
        return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
    return (arc(x1 - r, y0 + r, r, -90, 0) + arc(x1 - r, y1 - r, r, 0, 90)
            + arc(x0 + r, y1 - r, r, 90, 180) + arc(x0 + r, y0 + r, r, 180, 270))


def disc(x, y, r):
    return arc(x, y, r, 0, 360, 48)


def tube(points, wide):
    """Outline of a thick line."""
    left, right = [], []
    for i, (x, y) in enumerate(points):
        (ax, ay), (bx, by) = points[max(0, i - 1)], points[min(len(points) - 1, i + 1)]
        n = math.hypot(bx - ax, by - ay) or 1
        nx, ny = (ay - by) / n * wide / 2, (bx - ax) / n * wide / 2
        left.append((x + nx, y + ny))
        right.append((x - nx, y - ny))
    return left + right[::-1]


def rod(colour, points, wide):
    """A thick line with round ends."""
    return [(colour, tube(points, wide)), (colour, disc(*points[0], wide / 2)), (colour, disc(*points[-1], wide / 2))]


def smooth(points, n=10):
    """A closed curve through the points."""
    out, k = [], len(points)
    for i in range(k):
        four = points[i - 1], points[i], points[(i + 1) % k], points[(i + 2) % k]
        for j in range(n):
            t = j / n
            out.append(tuple(.5 * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - d) * t * t + (3 * b - a - 3 * c + d) * t ** 3)
                             for a, b, c, d in zip(*four)))
    return out


def mirror(points):
    return [(-x, y) for x, y in points]


# --- Tools ---

def hammer(c, d):
    claw = bezier((14, -92), (40, -92), (58, -80), (66, -50), 16) + bezier((66, -50), (50, -64), (36, -66), (14, -64), 16)
    return [(c, box(-10, -46, 10, 100, 9)), (d, box(2, -46, 10, 100, 8)), (STEEL_2, box(-8, -70, 8, -40, 2)),
            (STEEL, box(-34, -92, 18, -62, 3)), (STEEL, claw), (STEEL, box(-54, -98, -34, -56, 5)),
            (STEEL_2, box(-54, -70, -34, -56, 5)), (STEEL_2, box(-34, -72, 18, -62))]


def wrench(c, d):
    return [(STEEL, box(-11, -66, 11, 70, 4)), (STEEL, disc(0, -72, 30)), (STEEL, disc(0, 76, 24)),
            (c, box(-5, -36, 5, 44, 5)), (CUT, disc(0, 76, 12)),
            (CUT, [(-12, -110), (12, -110), (12, -80), (0, -70), (-12, -80)])]


def spanner(c, d):
    jaw = [(-16, -24), (-30, -52), (-34, -84), (-26, -104), (-14, -100), (-14, -72), (16, -72), (34, -58), (26, -36), (16, -22)]
    return [(c, box(-13, -30, 13, 100, 12)), (d, box(3, -20, 9, 72, 3)), (CUT, disc(0, 86, 6)), (STEEL, smooth(jaw, 8)),
            (STEEL_2, [(8, -72), (8, -100), (22, -100), (32, -84), (32, -64), (16, -64)]), (DARK, box(-2, -54, 20, -42, 4))]


def screwdriver(c, d):
    return [(STEEL, box(-5, -84, 5, 6, 1)), (STEEL, [(-5, -82), (5, -82), (9, -92), (6, -104), (-6, -104), (-9, -92)]),
            (STEEL_2, box(1, -84, 5, 6)), (d, box(-9, -4, 9, 16, 3)), (c, box(-17, 10, 17, 100, 15)),
            (d, box(-9, 24, -4, 84, 3)), (d, box(4, 24, 9, 84, 3))]


def saw(c, d):
    teeth = []
    for i in range(16):
        x, y = -34 + i * .6, 26 - i * 8
        teeth += [(x, y), (x - 7, y - 4)]
    grip = smooth([(-32, 22), (6, 14), (38, 26), (44, 62), (30, 98), (2, 102), (-12, 86), (-30, 66)])
    hole = smooth([(-4, 44), (18, 42), (26, 62), (16, 82), (0, 80), (-6, 62)])
    return [(STEEL, teeth + [(-24, -102), (0, -102), (34, 26)]), (STEEL_2, [(0, -102), (34, 26), (22, 26), (-6, -102)]),
            (c, grip), (CUT, hole), (d, box(-22, 30, 30, 35, 2))]


def pliers(c, d):
    leg = bezier((8, -26), (34, 6), (34, 40), (24, 96), 24)
    jaw = [(-3, -100), (3, -100)] + bezier((3, -100), (24, -84), (28, -52), (16, -24), 14) + [(-3, -24)]
    return rod(c, leg, 17) + rod(d, mirror(leg), 17) + [
        (STEEL, jaw), (STEEL_2, mirror(jaw)), (STEEL, disc(0, -28, 20)), (DARK, disc(0, -28, 6)), (DARK, box(-1.5, -98, 1.5, -50))]


def brush(c, d):
    grip = smooth([(0, 104), (-10, 90), (-6, 40), (-16, 4), (16, 4), (6, 40), (10, 90)])
    paint = [(-23, -66), (-8, -58), (6, -68), (23, -60), (20, -96), (8, -102), (-10, -100), (-20, -92)]
    return [(c, grip), (CUT, disc(0, 88, 4)), (STEEL_2, box(-26, -26, 26, 10, 3)), (STEEL, box(-26, -26, 26, -2, 3)),
            (WOOD, [(-26, -26), (26, -26), (22, -78), (-22, -78)]), (c, paint)]


def square(c, d):
    ticks = [(DARK, box(-40, y, -40 + (13 if i % 4 == 0 else 7), y + 2.4)) for i, y in enumerate(range(-90, 56, 9))]
    return [(STEEL, box(-40, -100, -18, 74, 1)), *ticks, (c, box(-48, 62, 52, 94, 5)), (d, box(-48, 82, 52, 94, 5)),
            (STEEL, disc(-29, 78, 5)), (STEEL, disc(30, 78, 5))]


def level(c, d):
    return [(c, box(-19, -102, 19, 102, 5)), (d, box(9, -102, 19, 102, 5)), (DARK, box(-13, -20, 13, 20, 4)),
            (LIME, box(-8, -16, 8, 16, 4)), (STEEL, box(-6, -5, 6, 7, 5)), (DARK, disc(0, -68, 13)), (LIME, disc(0, -68, 9)),
            (DARK, disc(0, 68, 13)), (LIME, disc(0, 68, 9))]


def scissors(c, d):
    blade = [(-6, 24), (10, 20), (22, -100), (10, -92)]
    return [(STEEL_2, mirror(blade)), (STEEL, blade), (c, tube([(4, 14), (-14, 48)], 13)), (d, tube([(-4, 14), (14, 48)], 13)),
            (c, disc(-24, 70, 27)), (d, disc(24, 70, 27)), (CUT, disc(-25, 71, 15)), (CUT, disc(25, 71, 15)), (DARK, disc(0, 10, 5))]


def chisel(c, d):
    grip = smooth([(-12, 18), (12, 18), (16, 50), (15, 92), (0, 100), (-15, 92), (-16, 50)])
    return [(STEEL, [(-9, 14), (9, 14), (13, -20), (13, -100), (-13, -100), (-13, -20)]), (STEEL_2, box(-13, -100, 13, -82)),
            (DARK, box(-12, 6, 12, 18, 2)), (c, grip), (d, box(4, 26, 10, 90, 3)), (STEEL_2, box(-13, 88, 13, 100, 4))]


def tape(c, d):
    return [(STEEL, box(-44, 40, -26, 104)), (STEEL_2, box(-52, 96, -26, 104, 1)),
            *[(DARK, box(-44, y, -36, y + 2.4)) for y in range(58, 94, 8)], (c, box(-48, -52, 52, 52, 22)),
            (d, box(-48, 30, 52, 52, 14)), (DARK, disc(2, -2, 33)), (STEEL, disc(2, -2, 25)), (c, disc(2, -2, 9))]


def trowel(c, d):
    blade = smooth([(0, -104), (16, -70), (36, -14), (30, 0), (0, 6), (-30, 0), (-36, -14), (-16, -70)], 6)
    return [(STEEL, blade), (STEEL_2, [(0, -104), (0, 6), (30, 0), (36, -14), (16, -70)]), (STEEL_2, box(-5, -6, 5, 36, 3)),
            (c, box(-13, 30, 13, 100, 12)), (d, box(3, 36, 9, 94, 3))]


def axe(c, d):
    outer = bezier((-62, -104), (-76, -70), (-74, -44), (-60, -22), 12)
    head = (bezier((-12, -84), (-34, -84), (-48, -96), (-62, -104), 10) + outer
            + bezier((-60, -22), (-44, -40), (-30, -46), (-12, -48), 10) + [(20, -48), (20, -84)])
    return [(c, tube(bezier((4, -100), (6, -30), (-6, 20), (14, 98), 24), 20)), (STEEL, head),
            (STEEL_2, outer + bezier((-60, -22), (-62, -44), (-64, -70), (-54, -100), 12)), (d, tube([(12, 80), (15, 99)], 20))]


def clamp(c, d):
    frame = [(26, -84), (-22, -84)] + arc(-22, -58, 26, -90, -180) + arc(-22, 34, 26, 180, 90) + [(26, 60)]
    return [(c, tube(frame, 18)), (c, box(16, -98, 38, -62, 4)), (d, box(14, 46, 38, 76, 4)), (STEEL, box(21, -22, 31, 96)),
            *[(STEEL_2, box(21, y, 31, y + 3)) for y in range(-14, 92, 8)], (STEEL, box(12, -30, 40, -18, 4)),
            (STEEL_2, box(6, 92, 46, 101, 4))]


def roller(c, d):
    return [(STEEL_2, tube([(46, -80), (60, -80), (60, -40), (0, -24), (0, 24)], 7)), (c, box(-56, -102, 46, -60, 9)),
            (d, box(-56, -74, 46, -60, 7)), (STEEL, box(-60, -98, -52, -64, 3)), (STEEL, box(-14, 14, 14, 100, 12)),
            (STEEL_2, box(3, 22, 9, 92, 3))]


def mallet(c, d):
    return [(WOOD, box(-9, -60, 9, 102, 8)), (WOOD_2, box(2, -60, 9, 102, 6)), (c, box(-50, -98, 50, -42, 9)),
            (d, box(-50, -60, 50, -42, 8)), (STEEL_2, box(-50, -98, -38, -42, 6)), (STEEL_2, box(38, -98, 50, -42, 6))]


def drill(c, d):
    return [(STEEL, box(-96, -55, -58, -48, 2)), (STEEL_2, [(-60, -66), (-36, -72), (-36, -32), (-60, -38)]),
            (c, [(6, -22), (44, -22), (52, 54), (18, 54)]), (d, [(34, -22), (44, -22), (52, 54), (42, 54)]),
            (c, box(-38, -82, 62, -20, 16)), (d, box(-38, -36, 62, -20, 8)), (STEEL, box(2, 50, 70, 80, 6)),
            (STEEL_2, box(2, 68, 70, 80, 6)), (STEEL_2, box(-6, -14, 6, 8, 5)), *[(d, box(x, -70, x + 6, -46, 3)) for x in (24, 36, 48)]]


def knife(c, d):
    return [(STEEL, [(-13, -52), (13, -52), (13, -72), (-13, -104)]), (STEEL_2, [(-13, -104), (-13, -90), (13, -58), (13, -72)]),
            (c, smooth([(-15, -56), (15, -56), (18, 0), (16, 60), (12, 98), (-12, 98), (-18, 60), (-13, 10)])),
            (d, box(-6, -40, 6, 0, 5)), (DARK, box(-5, -30, 5, -14, 4)), (d, box(-9, 50, 9, 56, 2)), (d, box(-9, 64, 9, 70, 2))]


def file(c, d):
    lines = [(STEEL_2, [(-15, y), (15, y - 12), (15, y - 8), (-15, y + 4)]) for y in range(-76, 16, 11)]
    grip = smooth([(-9, 30), (9, 30), (15, 56), (13, 94), (0, 102), (-13, 94), (-15, 56)])
    return [(STEEL, [(-15, 20), (15, 20), (15, -84), (8, -104), (-8, -104), (-15, -84)]), *lines, (STEEL_2, box(-6, 14, 6, 34)),
            (c, grip), (d, box(3, 42, 8, 92, 2))]


# --- Everything else a story about AI may need ---

def padlock(c, d):
    bow = [(-34, 0), (-34, -50)] + arc(0, -50, 34, 180, 360) + [(34, 0)]
    return [(STEEL, tube(bow, 17)), (c, box(-60, -16, 60, 90, 14)), (d, box(-60, 66, 60, 90, 12)), (DARK, disc(0, 26, 13)),
            (DARK, [(-6, 28), (6, 28), (10, 60), (-10, 60)])]


def key(c, d):
    return [(c, box(-10, -40, 10, 100, 3)), (c, box(4, 48, 34, 64, 3)), (c, box(4, 76, 42, 94, 3)), (d, box(3, -40, 10, 100, 2)),
            (c, disc(0, -60, 42)), (d, tube(arc(0, -60, 36, -40, 80), 10)), (CUT, disc(0, -70, 15))]


def stopwatch(c, d):
    hand = [(0, 18)] + arc(0, 18, 44, -90, -20)
    ticks = [(DARK, tube([(44 * math.cos(a), 18 + 44 * math.sin(a)), (52 * math.cos(a), 18 + 52 * math.sin(a))], 5))
             for a in (math.radians(30 * i) for i in range(12))]
    return [(STEEL_2, box(-11, -80, 11, -48)), (STEEL, box(-24, -100, 24, -78, 7)), *rod(STEEL_2, [(48, -42), (62, -56)], 15),
            (c, disc(0, 18, 80)), (STEEL, disc(0, 18, 62)), (SHADES.get(c, d) if c != STEEL else d, hand), *ticks,
            (DARK, tube([(0, 18), (41, 3)], 7)), (DARK, disc(0, 18, 7))]


def magnifier(c, d):
    return [(STEEL_2, box(-10, 16, 10, 44)), (c, box(-14, 34, 14, 104, 12)), (d, box(4, 40, 10, 98, 3)), (STEEL, disc(0, -36, 64)),
            (GLASS, disc(0, -36, 48)), *rod("#FFFFFF", arc(0, -36, 34, 190, 260), 9)]


def notebook(c, d):
    rings = [(STEEL, box(-72, y, -44, y + 9, 4)) for y in range(-74, 80, 25)]
    return [(c, box(-60, -92, 64, 96, 8)), (d, box(-60, -92, -36, 96, 8)), (STEEL, box(-18, -58, 46, -4, 5)),
            (DARK, box(-6, -44, 34, -38)), (DARK, box(-6, -26, 20, -20)), *rings]


def book(c, d):
    page = bezier((0, -52), (-22, -72), (-58, -72), (-86, -60), 14) + bezier((-86, 52), (-58, 42), (-22, 42), (0, 62), 14)
    lines = [(STEEL_2, tube(bezier((-74, y), (-54, y - 7), (-30, y - 6), (-14, y + 4), 8), 5)) for y in (-38, -18, 2, 22)]
    return [(c, box(-96, -58, 96, 74, 8)), (d, box(-96, 62, 96, 74, 6)), (STEEL, page), (STEEL, mirror(page)), *lines,
            *[(tone, mirror(p)) for tone, p in lines], (STEEL_2, box(-2, -52, 2, 62))]


def coins(c, d):
    out = []
    for i, x in enumerate((0, 6, -5, 4, -2, 3)):
        y = 74 - i * 27
        out += [(YELLOW, box(x - 58, y, x + 58, y + 27, 9)), (SHADES[YELLOW], box(x - 58, y + 18, x + 58, y + 27, 7)),
                *[(SHADES[YELLOW], box(x + k, y + 5, x + k + 5, y + 18)) for k in range(-42, 44, 16)]]
    return out


def balance(c, d):
    pan = [(-36, 0), (36, 0)] + arc(0, 0, 36, 0, 180)[1:-1]
    out = [(STEEL_2, box(-7, -74, 7, 92)), (STEEL, box(-46, 84, 46, 102, 8)), (c, tube([(-66, -58), (66, -82)], 13))]
    for x, y in ((-64, 26), (64, 2)):
        top = -58 if x < 0 else -82
        out += [(STEEL, tube([(x, top), (x - 32, y)], 5)), (STEEL, tube([(x, top), (x + 32, y)], 5)), (c, [(x + a, y + b) for a, b in pan])]
    return out + [(STEEL, disc(0, -72, 13))]


def gauge(c, d):
    return [(STEEL_2, box(-26, 62, 26, 100, 5)), (c, disc(0, -8, 88)), (STEEL, disc(0, -8, 74)),
            (LIME, tube(arc(0, -8, 56, 160, 240), 16)), (YELLOW, tube(arc(0, -8, 56, 244, 296), 16)), (CORAL, tube(arc(0, -8, 56, 300, 380), 16)),
            (DARK, tube([(0, -8), (32, -46)], 8)), (DARK, disc(0, -8, 11)), (STEEL_2, box(-26, 34, 26, 44, 4))]


def funnel(c, d):
    return [(c, [(-72, -80), (72, -80), (17, 12), (17, 84), (-17, 102), (-17, 12)]),
            (d, [(40, -80), (72, -80), (17, 12), (17, 84), (4, 91), (4, 10)]), (STEEL, box(-84, -98, 84, -74, 9))]


def battery(c, d):
    return [(STEEL_2, box(-20, -100, 20, -76, 5)), (STEEL, box(-50, -82, 50, 102, 13)), (DARK, box(-38, -68, 38, 90, 7)),
            (c, box(-29, 38, 29, 80, 4)), (c, box(-29, -10, 29, 32, 4))]


def bulb(c, d):
    neck = [(-40, 6), (40, 6), (26, 46), (-26, 46)]
    return [(YELLOW, disc(0, -36, 64)), (YELLOW, neck), *rod("#FFFFFF", arc(0, -36, 46, 190, 250), 9),
            (DARK, tube([(-12, 44), (-20, -18), (-7, -4), (0, -20), (7, -4), (20, -18), (12, 44)], 5)),
            (STEEL, box(-28, 44, 28, 88, 6)), (STEEL_2, box(-28, 56, 28, 62)), (STEEL_2, box(-28, 71, 28, 77)), (STEEL_2, box(-14, 86, 14, 102, 6))]


def bell(c, d):
    side = bezier((0, -84), (46, -84), (48, -36), (50, 6), 16) + bezier((50, 6), (52, 32), (62, 44), (74, 56), 8)
    return [(STEEL, disc(0, 78, 17)), (STEEL_2, disc(0, -88, 14)), (c, side + mirror(side)[::-1]), (d, box(-78, 50, 78, 70, 9)),
            *rod("#FFFFFF", bezier((-26, -44), (-32, -24), (-32, -6), (-34, 10), 8), 8)]


def magnet(c, d):
    path = [(-46, 88), (-46, -28)] + arc(0, -28, 46, 180, 360) + [(46, 88)]
    return [(c, tube(path, 42)), (d, tube(arc(0, -28, 60, 280, 360) + [(60, 48)], 13)), (STEEL, box(-67, 50, -25, 92, 2)),
            (STEEL, box(25, 50, 67, 92, 2)), (STEEL_2, box(54, 50, 67, 92, 2))]


def chip(c, d):
    pins = []
    for k in range(-44, 50, 22):
        pins += [(STEEL, box(k - 5, -92, k + 5, 92, 2)), (STEEL, box(-92, k - 5, 92, k + 5, 2))]
    return [*pins, (c, box(-68, -68, 68, 68, 9)), (d, box(-68, 54, 68, 68, 8)), (DARK, box(-38, -38, 38, 38, 5)), (STEEL, disc(-52, -52, 6))]


def gear(c, d):
    teeth = []
    for i in range(10):
        a = 36 * i
        for turn, r in ((-12, 70), (-8, 96), (8, 96), (12, 70)):
            teeth.append((r * math.cos(math.radians(a + turn)), r * math.sin(math.radians(a + turn))))
    return [(c, teeth), (d, tube(arc(0, 0, 56, 0, 360, 48), 9)), (CUT, disc(0, 0, 27))]


def plug(c, d):
    cord = bezier((0, 36), (0, 78), (34, 64), (34, 104), 16)
    return [(STEEL_2, tube(cord, 13)), (STEEL, box(-30, -102, -16, -50, 5)), (STEEL, box(16, -102, 30, -50, 5)),
            (c, box(-50, -56, 50, -36, 6)), (c, [(-44, -40), (44, -40), (44, 4), (18, 42), (-18, 42), (-44, 4)]),
            (d, [(24, -40), (44, -40), (44, 4), (18, 42), (4, 42), (24, 4)])]


def parcel(c, d):
    return [(WOOD, box(-84, -58, 84, 88, 4)), (WOOD_2, box(-84, 70, 84, 88, 4)), (STEEL, box(-16, -58, 16, 88)),
            (WOOD_2, box(-84, -58, 84, -46)), (STEEL_2, box(-16, -58, 16, -46)), (STEEL, box(34, 24, 72, 58, 2)), (DARK, box(40, 32, 66, 36)),
            (DARK, box(40, 44, 58, 48))]


def drawers(c, d):
    out = [(STEEL, box(-72, -98, 72, 100, 8))]
    for y in (-86, -26, 34):
        out += [(c, box(-60, y, 60, y + 52, 4)), (d, box(-60, y + 43, 60, y + 52, 4)), (DARK, box(-20, y + 19, 20, y + 28, 4))]
    return out


def clipboard(c, d):
    out = [(WOOD, box(-66, -86, 66, 102, 9)), (STEEL, box(-53, -66, 53, 88, 3)), (STEEL_2, box(-28, -102, 28, -70, 7)), (DARK, disc(0, -90, 5))]
    for y in (-38, 0, 38):
        out += [(SHADES.get(c, c), tube([(-42, y + 4), (-34, y + 13), (-19, y - 7)], 7)), (DARK, box(-6, y, 40, y + 6))]
    return out


def envelope(c, d):
    return [(STEEL, box(-96, -62, 96, 66, 8)), (STEEL_2, [(-94, 60), (-20, 0), (20, 0), (94, 60)]), (STEEL, [(-92, -58), (92, -58), (0, 20)]),
            (DARK, tube([(-92, -56), (0, 20), (92, -56)], 5)), (c, disc(0, 16, 21)), (d, disc(0, 16, 12))]


def radio(c, d):
    return [(STEEL, box(18, -104, 32, -44, 6)), (c, box(-42, -56, 42, 102, 13)), (d, box(28, -48, 42, 94, 10)), (LIME, box(-28, -40, 20, -10, 4)),
            *[(DARK, box(-26, y, 18, y + 6, 3)) for y in (8, 21, 34, 47)], (YELLOW if c != YELLOW else CORAL, disc(-12, 76, 11)), (STEEL_2, box(-34, -74, -14, -54, 4))]


def camera(c, d):
    return [(STEEL_2, box(-34, -74, 34, -40, 8)), (c, box(-92, -56, 92, 72, 15)), (d, box(-92, 50, 92, 72, 12)), (STEEL, box(-92, -26, 92, -14)),
            (STEEL, disc(0, 10, 47)), (DARK, disc(0, 10, 36)), (SKY, disc(0, 10, 22)), ("#FFFFFF", disc(-8, 2, 7)), (STEEL, box(58, -46, 80, -34, 4))]


def globe(c, d):
    land = [smooth([(-44, -52), (-14, -62), (-4, -36), (-24, -10), (-36, 14), (-52, -12)]), smooth([(12, -20), (36, -34), (48, -8), (38, 24), (22, 32), (10, 6)])]
    return [(STEEL_2, tube(arc(0, -16, 80, -60, 120), 9)), (STEEL_2, box(-7, 56, 7, 88)), (STEEL, box(-44, 84, 44, 102, 8)), (SKY, disc(0, -16, 68)),
            *[(CORAL if c == SKY else c, p) for p in land]]


def flag(c, d):
    wave = bezier((-40, -92), (-8, -112), (24, -70), (76, -92), 20)
    return [(c, wave + [(x, y + 88) for x, y in wave[::-1]]), (d, [(x, y + 74) for x, y in wave] + [(x, y + 88) for x, y in wave[::-1]]),
            (STEEL, box(-52, -104, -38, 102, 6)), (STEEL_2, disc(-45, -104, 11))]


def puzzle(c, d):
    return [(c, box(-66, -46, 54, 78, 7)), (d, box(-66, 64, 54, 78, 6)), (c, disc(-6, -62, 24)), (c, disc(70, 14, 24)), (CUT, disc(-56, 14, 23))]


def die(c, d):
    spots = [(-34, -34), (34, -34), (0, 0), (-34, 34), (34, 34)]
    return [(STEEL, box(-74, -74, 74, 74, 18)), (STEEL_2, box(-74, 56, 74, 74, 16)), *[(SHADES.get(c, c), disc(x, y - 4, 13)) for x, y in spots]]


def helmet(c, d):
    return [(c, arc(0, 34, 78, 180, 360)), (d, box(-14, -56, 14, 34, 10)), (c, box(-9, -58, 9, 34, 8)), (d, box(-100, 28, 100, 52, 11)), (c, box(-100, 28, 100, 42, 10))]


def extinguisher(c, d):
    hose = bezier((6, -66), (58, -76), (66, -20), (54, 40), 24)
    return [(STEEL_2, tube(hose, 9)), (STEEL, [(46, 36), (62, 36), (68, 66), (42, 66)]), (STEEL_2, box(-10, -78, 10, -48)), (STEEL, tube([(-40, -90), (18, -74)], 11)),
            (CORAL, box(-40, -54, 40, 102, 19)), (SHADES[CORAL], box(24, -40, 40, 92, 9)), (STEEL, box(-28, -10, 20, 46, 4)), (SHADES[CORAL], [(-4, -2), (10, 26), (-18, 26)])]


def cone(c, d):
    def slab(a, b):
        return [(-10 - (a + 96) * .28, a), (10 + (a + 96) * .28, a), (10 + (b + 96) * .28, b), (-10 - (b + 96) * .28, b)]
    return [(CORAL, slab(-96, 84)), (STEEL, slab(-52, -20)), (STEEL, slab(16, 50)), (SHADES[CORAL], box(-84, 82, 84, 102, 7))]


def ladder(c, d):
    return [(c, tube([(-26, -102), (-46, 102)], 13)), (c, tube([(26, -102), (46, 102)], 13)),
            *[(STEEL, box(-30 - (y + 80) * .1, y, 30 + (y + 80) * .1, y + 11, 3)) for y in range(-80, 90, 32)]]


def chain(c, d):
    out = []
    for y, tone in ((-62, STEEL), (62, STEEL), (0, c)):
        link = arc(0, y - 16, 23, 180, 360) + arc(0, y + 16, 23, 0, 180)
        out.append((tone, tube(link + link[:2], 15)))
    return out


def tag(c, d):
    return [(STEEL, tube(bezier((0, -58), (-34, -110), (30, -112), (2, -60), 24), 6)), (c, [(-30, -76), (30, -76), (60, -40), (60, 98), (-60, 98), (-60, -40)]),
            (d, box(-60, 84, 60, 98)), (DARK, disc(0, -50, 11)), (STEEL, box(-40, -14, 40, -4, 3)), (STEEL, box(-40, 14, 24, 24, 3))]


def trophy(c, d):
    cup = [(-54, -92), (54, -92)] + bezier((54, -92), (54, -20), (34, 8), (10, 22), 16) + bezier((-10, 22), (-34, 8), (-54, -20), (-54, -92), 16)
    ear = bezier((48, -74), (96, -84), (92, -14), (34, -12), 20)
    return [(SHADES[YELLOW], tube(ear, 12)), (SHADES[YELLOW], tube(mirror(ear), 12)), (SHADES[YELLOW], box(-10, 16, 10, 60)), (YELLOW, cup),
            (STEEL, box(-40, 54, 40, 72, 5)), (c if c != YELLOW else CORAL, box(-54, 70, 54, 100, 5)), ("#FFFFFF", box(-36, -76, -26, -30, 5))]


def bubble(c, d):
    return [(STEEL, box(-94, -82, 94, 40, 22)), (STEEL, [(-50, 30), (-4, 30), (-52, 84)]), *[(SHADES.get(c, c), disc(x, -20, 14)) for x in (-46, 0, 46)]]


def pencil(c, d):
    return [("#F2A093", box(-17, 78, 17, 104, 8)), (STEEL_2, box(-17, 62, 17, 86)), (c, box(-17, -58, 17, 64)), (d, box(6, -58, 17, 64)),
            ("#F3D3A2", [(-17, -58), (17, -58), (0, -104)]), (DARK, [(-6, -88), (6, -88), (0, -104)])]


def screen(c, d):
    return [(STEEL_2, [(-18, 50), (18, 50), (24, 84), (-24, 84)]), (STEEL, box(-52, 80, 52, 96, 7)), (STEEL, box(-100, -90, 100, 58, 11)), (DARK, box(-87, -77, 87, 45, 4)),
            (c, tube([(-68, -52), (-48, -34), (-68, -16)], 9)), (LIME, box(-34, -24, 14, -15, 3)), (STEEL_2, box(-68, 8, 36, 16, 3))]


def bug(c, d):
    legs = [(STEEL, tube([(x * 40, y), (x * 76, y - 14), (x * 84, y + 12)], 7)) for y in (-14, 18, 50) for x in (-1, 1)]
    feelers = [(STEEL, tube(bezier((x * 12, -66), (x * 16, -92), (x * 28, -96), (x * 38, -96), 10), 6)) for x in (-1, 1)]
    body = smooth([(0, -50), (42, -28), (56, 22), (38, 74), (0, 92), (-38, 74), (-56, 22), (-42, -28)])
    return [*legs, *feelers, (STEEL_2, disc(0, -48, 30)), (c, body), (d, box(-3, -48, 3, 90)), *[(DARK, disc(x, y, 9)) for x, y in ((-26, -4), (26, -4), (-26, 42), (26, 42))]]


def target(c, d):
    return [(c, disc(0, 0, 94)), (STEEL, disc(0, 0, 72)), (c, disc(0, 0, 50)), (STEEL, disc(0, 0, 28)), (c, disc(0, 0, 11)), (DARK, tube([(0, 0), (62, -62)], 6)),
            (YELLOW if c != YELLOW else CORAL, [(48, -58), (74, -90), (78, -78), (90, -74), (58, -48)])]


def server(c, d):
    out = [(STEEL, box(-72, -100, 72, 102, 8))]
    for y in (-88, -42, 4, 50):
        out += [(DARK, box(-60, y, 60, y + 38, 4)), (c, disc(-42, y + 19, 7)), (LIME, disc(-22, y + 19, 7)), (STEEL_2, box(4, y + 15, 46, y + 23, 3))]
    return out


def calendar(c, d):
    cells = [(STEEL_2, box(x, y, x + 24, y + 22, 3)) for y in (-14, 18, 50) for x in (-62, -30, 2, 34)]
    cells[6] = (SHADES.get(c, c), cells[6][1])
    return [(STEEL, box(-80, -78, 80, 90, 9)), (c, box(-80, -78, 80, -32, 9)), (c, box(-80, -50, 80, -32)), (STEEL, box(-50, -98, -38, -58, 5)), (STEEL, box(38, -98, 50, -58, 5)), *cells]


def paper(c, d):
    return [(STEEL, [(-68, -100), (30, -100), (68, -62), (68, 100), (-68, 100)]), (STEEL_2, [(30, -100), (68, -62), (30, -62)]), (c, box(-46, -66, 4, -52, 3)),
            *[(DARK, box(-46, y, x, y + 6)) for y, x in ((-28, 46), (-6, 46), (16, 30), (38, 46), (60, 8))]]


def shield(c, d):
    half = [(0, -102)] + bezier((0, -102), (26, -84), (50, -78), (76, -80), 10) + bezier((76, -80), (80, 10), (56, 66), (0, 102), 24)
    return [(c, mirror(half)), (d, half)]


def badge(c, d):
    return [(c, tube([(-34, -104), (0, -58), (34, -104)], 13)), (STEEL_2, box(-14, -72, 14, -44, 5)), (STEEL, box(-66, -50, 66, 102, 10)), (c, box(-66, -50, 66, -22, 9)),
            (DARK, disc(0, 16, 20)), (DARK, arc(0, 74, 36, 180, 360)), (STEEL_2, box(-40, 80, 40, 88, 3))]


# name: (drawing, the words it stands for). A longer word also stands for its other forms.
TOOLS = {
    "hammer": (hammer, "hammer build built"), "wrench": (wrench, "fix repair maintain tool"), "spanner": (spanner, "adjust tune tuning config setting"),
    "screwdriver": (screwdriver, "screw assembl"), "saw": (saw, "cut remove reduce"), "pliers": (pliers, "grip pull"),
    "brush": (brush, "design paint style creativ"), "square": (square, "standard format exact"), "level": (level, "stable reliab consisten"),
    "scissors": (scissors, "trim shorten split"), "chisel": (chisel, "refine carve"), "tape": (tape, "length size measur"),
    "trowel": (trowel, "layer foundation"), "axe": (axe, "drop layoff kill"), "clamp": (clamp, "constrain limit hold"),
    "roller": (roller, "cover redesign"), "mallet": (mallet, "force"), "drill": (drill, "deep dig"), "knife": (knife, "sharp slice"),
    "file": (file, "polish smooth"),
}
OTHERS = {
    "padlock": (padlock, "secur privat lock access permission"), "key": (key, "key login credential secret password unlock"),
    "stopwatch": (stopwatch, "time fast faster slow latency speed second minute hour wait quick"), "magnifier": (magnifier, "search find retriev lookup inspect"),
    "notebook": (notebook, "memory remember notes context history prompt instruction"), "book": (book, "read knowledge learn train manual library documentation"),
    "coins": (coins, "cost price money pay paid budget cheap expensive bill revenue token spend dollar"),
    "balance": (balance, "compar versus fair bias legal trade weigh"), "gauge": (gauge, "benchmark score performance quality test metric evaluat"),
    "funnel": (funnel, "filter select pipeline narrow"), "battery": (battery, "energy power electric"), "bulb": (bulb, "idea insight reason think thought"),
    "bell": (bell, "alert notif monitor warn"), "magnet": (magnet, "attention attract engag"),
    "chip": (chip, "chip gpu hardware compute model parameter"), "gear": (gear, "agent assistant autonom automat process workflow system engine"),
    "plug": (plug, "connect integrat api mcp plugin"), "parcel": (parcel, "ship product deliver release package order"),
    "drawers": (drawers, "stor database data archive folder"), "clipboard": (clipboard, "task check checklist plan rule list review"),
    "envelope": (envelope, "email mail message inbox newsletter"), "radio": (radio, "voice speech audio call phone talk listen"),
    "camera": (camera, "image photo vision video picture"), "globe": (globe, "web internet language world global translat"),
    "flag": (flag, "goal start launch finish milestone"), "puzzle": (puzzle, "problem piece fit solve solution"),
    "die": (die, "random chance guess hallucinat probab luck risk"), "helmet": (helmet, "safe safety guardrail job worker"),
    "extinguisher": (extinguisher, "incident outage emergency crash failure fail"), "cone": (cone, "block stop caution barrier refus reject deny"),
    "ladder": (ladder, "step grow scale climb improve career"), "chain": (chain, "chain link depend sequence"), "tag": (tag, "label categor classif name"),
    "trophy": (trophy, "win best leaderboard beat award"), "bubble": (bubble, "chat chatbot conversation ask question reply comment support"),
    "pencil": (pencil, "write writing edit draft text author"), "screen": (screen, "code coding software developer program terminal computer app"),
    "bug": (bug, "bug error mistake defect wrong"), "target": (target, "accura precis focus aim correct"),
    "server": (server, "cloud host infrastructure datacenter"), "calendar": (calendar, "day days week month year schedule deadline date"),
    "paper": (paper, "document report paper contract policy pdf invoice study research source quote cite citation proof evidence"), "shield": (shield, "protect trust guard defen attack privacy"),
    "badge": (badge, "user users people person customer team employee human staff"),
}
ALL = {**TOOLS, **OTHERS}
