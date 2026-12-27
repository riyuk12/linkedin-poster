"""Shapes that one cable can be bent into. Our own drawings, so no licence to keep.

Space: x around 0, y = 0 is the cable on the ground and up is negative, about 200 tall. Each shape is
(path, details): the path starts and ends on the ground, so the cable arrives, draws the thing and runs on;
details are [(what, points, thickness)], with what = "ink" (a thin line), "cable" (more cable) or "dot".
Closed shapes run along their own ground side twice, which looks like one line.
"""

import math

from ..kit import arc, bezier


def bend(points, r=14, closed=False):
    """A line with round corners. A point may bring its own radius: (x, y, r)."""
    out, n = [], len(points)
    for i, p in enumerate(points):
        if not closed and i in (0, n - 1):
            out.append(p[:2])
            continue
        (ax, ay), (x, y), (bx, by) = points[i - 1][:2], p[:2], points[(i + 1) % n][:2]
        a, b = math.dist((ax, ay), (x, y)), math.dist((bx, by), (x, y))
        cut = min(p[2] if len(p) > 2 else r, a / 2, b / 2)
        if cut < .5:
            out.append((x, y))
            continue
        start = (x + (ax - x) * cut / a, y + (ay - y) * cut / a)
        end = (x + (bx - x) * cut / b, y + (by - y) * cut / b)
        k = .45
        out += bezier(start, (x + (start[0] - x) * k, y + (start[1] - y) * k), (x + (end[0] - x) * k, y + (end[1] - y) * k), end, 8)
    return out + out[:1] if closed else out


def _loop(points, r=14):
    """A closed outline whose last side is the ground. points: from the right end of the ground, round to the left end."""
    right, left = points[0], points[-1]
    ring = bend(points, r, closed=True)[:-1]
    # Start in the middle of the ground, go round once, and end there again
    middle = ((right[0] + left[0]) / 2, 0)
    start = min(range(len(ring)), key=lambda i: (abs(ring[i][1]) > .6, abs(ring[i][0] - right[0])))
    ring = ring[start:] + ring[:start]
    return [middle, *ring, middle]


def _circle(r, y=None):
    y = -r if y is None else y
    return arc(0, y, r, 90, -270, 72)


def ink(points, thick=9):
    return "ink", points, thick


def dot(x, y, r):
    return "dot", [(x, y)], r


def cable(points):
    return "cable", points, 0


def bulb():
    path = bend([(-60, 0), (-27, 0, 20), (-27, -34), (-30, -52)], 16) + arc(0, -122, 70, 116, 424, 60) + bend([(30, -52), (27, -34), (27, 0, 20), (60, 0)], 16)
    return path, [ink([(-20, -22), (20, -22)]), ink(bend([(-20, -62), (-28, -128), (-10, -108), (0, -130), (10, -108), (28, -128), (20, -62)], 5), 7)]


def padlock():
    return _loop([(68, 0), (68, -104), (-68, -104), (-68, 0)], 18), [
        cable([(-40, -104), (-40, -140)] + arc(0, -140, 40, 180, 360) + [(40, -140), (40, -104)]), dot(0, -62, 13), ink([(0, -60), (0, -32)], 11)]


def key():
    path = [(-160, 0), (-90, 0)] + arc(-90, -60, 60, 90, 450, 70)[1:] + bend(
        [(-90, 0), (22, 0), (22, -48), (54, -48), (54, 0), (90, 0), (90, -48), (122, -48), (122, 0), (160, 0)], 6)
    return path, [dot(-90, -66, 15)]


def clock():
    return _circle(94), [ink([(0, -94), (0, -150)], 11), ink([(0, -94), (38, -76)], 11), dot(0, -94, 9),
                         *[ink([(74 * c, -94 + 74 * s), (64 * c, -94 + 64 * s)], 7) for c, s in ((1, 0), (0, 1), (-1, 0), (0, -1))]]


def magnifier():
    x, y, r = 22, -134, 66
    foot = (x + r * math.cos(math.radians(128)), y + r * math.sin(math.radians(128)))
    return [(-74, 0), (-62, 0), *arc(x, y, r, 128, 488, 70), foot, (-62, 0), (-50, 0)], [ink(arc(x, y, 42, 190, 262), 8)]


def coins():
    out = []
    for i in range(1, 5):
        y, x = -40 * i, (8, -6, 5, -3)[i - 1]
        out.append(cable(bend([(x + 66, y), (x + 66, y - 40), (x - 66, y - 40), (x - 66, y)], 19, True)))
    return _loop([(66, 0), (66, -40), (-66, -40), (-66, 0)], 19), out


def database():
    oval = [(74 * math.cos(a), -162 + 26 * math.sin(a)) for a in (math.tau * i / 48 for i in range(49))]
    side = [(74, -14)] + bezier((74, -14), (60, 2), (30, 0), (0, 0), 12)
    return [(0, 0), *[(-x, y) for x, y in side[::-1]], *oval[24:], *side], [
        cable(oval), *[ink([(74 * math.cos(a), y + 24 * math.sin(a)) for a in (math.pi * i / 20 for i in range(1, 20))], 8) for y in (-112, -62)]]


def envelope():
    return _loop([(100, 0), (100, -130), (-100, -130), (-100, 0)], 16), [ink(bend([(-90, -120), (0, -48), (90, -120)], 16), 10)]


def paper():
    lines = [ink([(-42, y), (x, y)], 9) for y, x in ((-118, 14), (-88, 42), (-58, 42), (-28, 10))]
    return _loop([(70, 0), (70, -134), (24, -180), (-70, -180), (-70, 0)], 12), [ink(bend([(24, -172), (24, -134), (62, -134)], 6), 8), *lines]


def book():
    top = bezier((0, -112), (-30, -140), (-74, -140), (-106, -126), 14)
    path = [(0, 0), (106, 0), *[(-x, y) for x, y in top[::-1]], *top, (-106, 0), (0, 0)]
    page = [ink(bezier((-84, y), (-62, y - 9), (-40, y - 8), (-22, y + 4), 8), 7) for y in (-92, -62, -32)]
    return path, [ink([(0, -106), (0, -8)], 8), *page, *[(what, [(-x, y) for x, y in pts], t) for what, pts, t in page]]


def cloud():
    return [(0, 0), (62, 0), *arc(62, -40, 40, 90, -62), *arc(8, -90, 58, -8, -160), *arc(-62, -46, 46, -84, -270), (0, 0)], []


def gear():
    ring, r = [], 96
    for i in range(8):
        for turn, reach in ((-14, 74), (-10, 100), (10, 100), (14, 74)):
            a = math.radians(45 * i + 90 + turn)
            ring.append((reach * math.cos(a), -r + reach * math.sin(a) - 2))
    ring = bend(ring, 6, True)
    k = max(range(len(ring)), key=lambda i: ring[i][1])
    ring = ring[k:] + ring[1:k + 1]
    return [(0, 0), *ring[::-1], (0, 0)], [ink(arc(0, -r - 2, 32, 0, 360, 40), 10)]


def chip():
    legs = [ink(p, 9) for k in (-44, 0, 44) for p in ([(k, -178), (k, -206)], [(-88, -90 + k), (-112, -90 + k)], [(88, -90 + k), (112, -90 + k)])]
    return _loop([(80, 0), (80, -168), (-80, -168), (-80, 0)], 14), [*legs, ink(bend([(36, -48), (36, -120), (-36, -120), (-36, -48)], 8, True), 10)]


def bubble():
    path = [(-120, 0), (-66, 0)] + bend([(-66, 0), (-20, -46), (86, -46), (86, -170), (-100, -170), (-100, -46), (-66, -46), (-66, 0)], 20) + [(-40, 0)]
    return path, [dot(x - 7, -108, 11) for x in (-42, 0, 42)]


def pulse():
    return bend([(-120, 0), (-64, 0), (-44, -44), (-22, 0), (0, 0), (22, -170), (52, 46), (70, 0), (120, 0)], 7), []


def stairs():
    return bend([(-100, 0), (-100, -44), (-34, -44), (-34, -92), (34, -92), (34, -140), (100, -140), (100, 0)], 9), [
        ink([(66, -150), (66, -196)], 8), ink(bend([(66, -196), (96, -184), (66, -172)], 3), 8)]


def mountain():
    return bend([(-118, 0), (-8, -158, 8), (34, -92, 8), (54, -112, 8), (118, 0)], 12), [
        ink([(-8, -168), (-8, -214)], 8), ink(bend([(-8, -214), (28, -201), (-8, -188)], 3), 8), ink(bend([(-36, -106), (-18, -90), (-2, -106), (16, -92)], 5), 7)]


def trophy():
    cup = bezier((56, -190), (56, -110), (30, -86), (8, -78), 14)
    path = [(0, 0), (44, 0), (44, -22), (9, -30), *cup[::-1], *[(-x, y) for x, y in cup], (-9, -30), (-44, -22), (-44, 0), (0, 0)]
    ear = bezier((54, -172), (100, -178), (94, -112), (38, -112), 16)
    return path, [ink(ear, 10), ink([(-x, y) for x, y in ear], 10)]


def target():
    return _circle(96), [ink(arc(0, -96, 56, 0, 360, 48), 11), dot(0, -96, 20)]


def camera():
    path = _loop([(98, 0), (98, -124), (44, -124), (28, -154), (-28, -154), (-44, -124), (-98, -124), (-98, 0)], 13)
    return path, [ink(arc(0, -66, 38, 0, 360, 48), 11), dot(0, -66, 12), dot(70, -98, 8)]


def globe():
    waist = [(40 * math.cos(a), -96 + 88 * math.sin(a)) for a in (math.tau * i / 48 for i in range(49))]
    return _circle(96), [ink(waist, 8), ink([(-86, -96), (86, -96)], 8), ink([(0, -184), (0, -8)], 8)]


def bell():
    half = bezier((0, -176), (52, -176), (56, -128), (58, -78), 16) + bezier((58, -78), (60, -46), (74, -34), (92, -24), 10)
    path = [(0, 0), (92, 0), *half[::-1], *[(-x, y) for x, y in half], (-92, 0), (0, 0)]
    return path, [dot(0, -194, 11), ink(bezier((-34, -118), (-36, -98), (-36, -86), (-38, -70), 8), 8), ink([(-60, -26), (60, -26)], 7)]


def battery():
    return _loop([(90, 0), (90, -104), (-90, -104), (-90, 0)], 16), [ink([(112, -70), (112, -34)], 14), *[ink([(x, -76), (x, -28)], 22) for x in (-56, -18, 20)]]


def funnel():
    return [(-60, 0), *bend([(-60, 0), (-17, 0), (-17, -74), (-88, -170), (88, -170), (17, -74), (17, 0), (60, 0)], 12)], [ink([(-52, -140), (52, -140)], 8)]


def shield():
    half = [(0, 0)] + bezier((0, 0), (56, -34), (82, -92), (78, -170), 22) + bezier((78, -170), (50, -168), (26, -174), (0, -192), 10)
    return [*half, *[(-x, y) for x, y in half[::-1]]], [ink([(0, -162), (0, -34)], 9)]


def bug():
    legs = [ink(bend([(x * 50, y), (x * 88, y - 14), (x * 98, y + 16)], 6), 8) for y in (-96, -62, -30) for x in (-1, 1)]
    oval = [(56 * math.cos(a), -70 - 70 * math.sin(a)) for a in (math.tau * i / 60 - math.pi / 2 for i in range(61))]
    return oval, [*legs, ink([(0, -132), (0, -10)], 7), cable(arc(0, -138, 26, 180, 360)), dot(-26, -88, 9), dot(26, -88, 9), dot(-26, -48, 9), dot(26, -48, 9),
                  ink(bezier((-12, -164), (-16, -184), (-26, -190), (-36, -190), 8), 7), ink(bezier((12, -164), (16, -184), (26, -190), (36, -190), 8), 7)]


def person():
    return [(0, 0), (76, 0), *arc(0, -20, 76, 0, -180)[1:-1], (-76, 0), (0, 0)], [cable(arc(0, -150, 42, 0, 360, 48))]


def people():
    path, (head,) = person()
    side = [ink(bezier((x * 96, -92), (x * 124, -92), (x * 134, -60), (x * 134, -10), 12), 11) for x in (-1, 1)]
    return path, [head, *side, *[ink(arc(x * 92, -134, 24, 0, 360, 32), 11) for x in (-1, 1)]]


def calendar():
    cells = [dot(x, y, 8) for y in (-70, -34) for x in (-50, -17, 17, 50)]
    return _loop([(82, 0), (82, -150), (-82, -150), (-82, 0)], 14), [ink([(-72, -106), (72, -106)], 9), ink([(-40, -136), (-40, -176)], 11), ink([(40, -136), (40, -176)], 11), *cells]


def microphone():
    path = [(-46, 0), (0, 0), (0, -36), *arc(0, -94, 58, 90, 180), *arc(0, -94, 58, 180, 90)[1:], *arc(0, -94, 58, 90, 0)[1:], *arc(0, -94, 58, 0, 90)[1:], (0, 0), (46, 0)]
    return path, [cable(bend([(32, -76), (32, -204), (-32, -204), (-32, -76)], 31, True)), ink([(-14, -156), (14, -156)], 8), ink([(-14, -132), (14, -132)], 8)]


def balance():
    out = [ink([(-92, -152), (92, -172)], 11), dot(0, -164, 13)]
    for x, y in ((-84, -62), (84, -82)):
        top = -153 if x < 0 else -171
        out += [ink([(x, top), (x - 32, y)], 6), ink([(x, top), (x + 32, y)], 6), cable(arc(x, y, 34, 0, 180) + [(x + 34, y)])]
    return [(-60, 0), (0, 0), (0, -160), (0, 0), (60, 0)], out


def screen():
    path = [(-60, 0), (0, 0), (0, -34)] + bend([(0, -34), (100, -34), (100, -176), (-100, -176), (-100, -34), (0, -34)], 15) + [(0, 0), (60, 0)]
    return path, [ink(bend([(-62, -134), (-32, -108), (-62, -82)], 4), 12), ink([(-14, -78), (34, -78)], 12)]


def die():
    return _loop([(80, 0), (80, -160), (-80, -160), (-80, 0)], 26), [dot(x, y, 14) for x, y in ((-40, -120), (40, -120), (0, -80), (-40, -40), (40, -40))]


def flame():
    side = bezier((0, 0), (72, 0), (92, -70), (52, -118), 18) + bezier((52, -118), (46, -92), (34, -90), (26, -96), 8) + bezier((26, -96), (40, -150), (10, -186), (-22, -204), 14)
    back = bezier((-22, -204), (-14, -150), (-78, -128), (-78, -66), 18) + bezier((-78, -66), (-78, -22), (-44, 0), (0, 0), 12)
    return side + back, [ink(bezier((-6, -92), (-52, -60), (-34, -22), (0, -22), 14) + bezier((0, -22), (34, -22), (34, -58), (-6, -92), 14), 8)]


def warning():
    return _loop([(102, 0), (0, -178), (-102, 0)], 20), [ink([(0, -116), (0, -66)], 14), dot(0, -34, 10)]


def magnet():
    path = [(-80, 0), (-80, -100), *arc(0, -100, 80, 180, 360), (80, 0), (34, 0), (34, -100), *arc(0, -100, 34, 360, 180), (-34, 0), (-80, 0)]
    return [(-110, 0), *path, (110, 0)], [ink([(-72, -36), (-42, -36)], 9), ink([(42, -36), (72, -36)], 9)]


def rocket():
    side = bezier((44, -46), (62, -110), (40, -174), (0, -206), 20)
    fin = [(44, -82), (84, -40), (84, -6), (40, -34)]
    path = [(-40, 0), (0, 0), (0, -46), (44, -46), *side, *[(-x, y) for x, y in side[::-1]], (0, -46), (0, 0), (40, 0)]
    return path, [ink(arc(0, -128, 20, 0, 360, 32), 10), ink(bend(fin, 6), 10), ink([(-x, y) for x, y in bend(fin, 6)], 10)]


def pencil():
    def at(u, v):  # u along the pencil from the tip, v across
        a = math.radians(-58)
        return u * math.cos(a) - v * math.sin(a), u * math.sin(a) + v * math.cos(a)
    path = [(-80, 0), (0, 0)] + bend([at(0, 0), at(48, 26), at(226, 26), at(226, -26), at(48, -26), at(0, 0)], 7) + [(0, 0), (80, 0)]
    return path, [ink([at(50, 17), at(50, -17)], 8), ink([at(190, 17), at(190, -17)], 8), dot(*at(9, 0), 6)]


def folder():
    return _loop([(96, 0), (96, -124), (4, -124), (-16, -150), (-96, -150), (-96, 0)], 14), [ink([(-84, -96), (84, -96)], 9)]


def parcel():
    return _loop([(84, 0), (84, -148), (-84, -148), (-84, 0)], 10), [ink(bend([(-20, -138), (-20, -88), (20, -88), (20, -138)], 4), 9), ink([(34, -34), (62, -34)], 8)]


def server():
    out = [ink([(-68, y), (68, y)], 9) for y in (-62, -124)]
    return _loop([(80, 0), (80, -186), (-80, -186), (-80, 0)], 14), [*out, *[dot(-48, y, 9) for y in (-31, -93, -155)], *[ink([(0, y), (46, y)], 8) for y in (-31, -93, -155)]]


def wrench():
    jaw = arc(0, -156, 48, 66, -50, 24)
    path = [(-50, 0), (0, 0)] + bend([(0, 0), (20, 0), (20, -112)], 14) + jaw + bend([jaw[-1], (24, -160), (0, -148), (-24, -160), (-jaw[-1][0], jaw[-1][1])], 8) \
        + [(-x, y) for x, y in jaw[::-1]] + bend([(-20, -112), (-20, 0), (0, 0)], 14) + [(50, 0)]
    return path, [ink([(0, -86), (0, -34)], 9)]


def eye():
    top = bezier((-116, -64), (-60, -140), (60, -140), (116, -64), 30)
    low = bezier((116, -64), (70, -4), (30, 0), (0, 0), 18)
    return [(0, 0), *[(-x, y) for x, y in low[::-1]], *top, *low], [ink(arc(0, -66, 34, 0, 360, 40), 11), dot(0, -66, 13)]


def chain():
    def link(x):
        return arc(x + 34, -40, 40, 90, -90) + arc(x - 34, -40, 40, -90, -270) + [(x + 34, 0)]
    return [(-96, 0), *link(-46), *[(x, y) for x, y in link(46)], (96, 0)], []


def puzzle():
    pts = [(0, 0), (76, 0), (76, -44), *arc(88, -68, 26, 120, -120, 16), (76, -92), (76, -140), (24, -140), *arc(0, -156, 26, 30, -210, 16), (-24, -140),
           (-76, -140), (-76, -92), *arc(-66, -68, 24, -120, 120, 16), (-76, -44), (-76, 0), (0, 0)]
    return pts, []


# --- Shapes that mean nothing in particular: the cable just enjoys itself ---

def loop():
    return [(-120, 0), *arc(0, -84, 84, 90, -270, 72), (120, 0)], []


def loops():
    path = [(-150, 0)]
    for x, r in ((-78, 44), (0, 66), (84, 50)):
        path += arc(x, -r, r, 90, -270, 60)
    return [*path, (150, 0)], []


def knot():
    turn = [(118 * math.sin(2 * a) * .8, -92 - 92 * math.cos(3 * a)) for a in (math.tau * i / 120 for i in range(121))]
    k = max(range(120), key=lambda i: turn[i][1])
    return [(-120, 0), (turn[k][0], 0), *turn[k:], *turn[1:k + 1], (120, 0)], []


def wave():
    return [(x, -64 + 64 * math.cos((x + 135) / 270 * math.tau * 3)) for x in range(-135, 136, 3)], []


def spiral():
    turn = [(r * math.cos(a), -92 + r * math.sin(a)) for r, a in ((92 - 64 * i / 130, math.pi / 2 - math.tau * 1.55 * i / 130) for i in range(131))]
    return [(-110, 0), (0, 0), *turn, *turn[::-1], (110, 0)], [dot(*turn[-1], 15)]


# name: (shape, the words it stands for). A longer word also stands for its other forms.
ALL = {
    "padlock": (padlock, "secur privat lock access permission"), "key": (key, "key login credential secret password unlock"),
    "clock": (clock, "time fast faster slow latency speed second minute hour wait quick"), "magnifier": (magnifier, "search find retriev lookup inspect"),
    "coins": (coins, "cost price money pay paid budget cheap expensive bill revenue token spend dollar"),
    "database": (database, "memory remember stor database data context history"), "envelope": (envelope, "email mail message inbox newsletter"),
    "paper": (paper, "document report paper contract policy pdf invoice study research prompt instruction source quote cite citation proof evidence"),
    "book": (book, "read knowledge learn train manual library documentation"), "cloud": (cloud, "cloud host infrastructure"),
    "gear": (gear, "agent assistant autonom automat process workflow system engine"),
    "chip": (chip, "chip gpu hardware compute model parameter"), "bubble": (bubble, "chat chatbot conversation ask question reply comment support"),
    "pulse": (pulse, "health medical signal live"), "stairs": (stairs, "step grow scale climb improve progress"),
    "mountain": (mountain, "goal challenge hard milestone finish"), "trophy": (trophy, "win best leaderboard beat award"),
    "target": (target, "accura precis focus aim correct benchmark score test"), "camera": (camera, "image photo vision video picture"),
    "globe": (globe, "web internet language world global translat"), "bell": (bell, "alert notif"), "battery": (battery, "energy power electric"),
    "funnel": (funnel, "filter select pipeline narrow"), "shield": (shield, "protect trust guard defen safe safety guardrail attack privacy"),
    "bug": (bug, "bug error mistake defect wrong"), "person": (person, "user customer person"), "people": (people, "team people employee human users staff compan"),
    "calendar": (calendar, "day days week month year schedule deadline date"), "microphone": (microphone, "voice speech audio call phone talk listen"),
    "balance": (balance, "compar versus fair bias legal weigh"), "screen": (screen, "code coding software developer program terminal computer app"),
    "die": (die, "random chance guess hallucinat probab luck"), "flame": (flame, "burn fire incident outage crash fail failure"),
    "warning": (warning, "risk danger warn caution problem break stop block refus reject deny"), "magnet": (magnet, "attention attract engag"), "rocket": (rocket, "launch ship start release deliver"),
    "pencil": (pencil, "write writing edit draft text author"), "folder": (folder, "folder archive file files"), "parcel": (parcel, "product package order"),
    "server": (server, "server api mcp connect integrat"), "wrench": (wrench, "tool tools fix repair build maintain"), "eye": (eye, "see look watch monitor review view visible"),
    "chain": (chain, "chain link depend sequence"), "bulb": (bulb, "idea insight reason think thought"), "puzzle": (puzzle, "piece fit solve solution puzzle"),
    "loop": (loop, ""), "loops": (loops, ""), "knot": (knot, ""), "wave": (wave, ""), "spiral": (spiral, ""),
}
