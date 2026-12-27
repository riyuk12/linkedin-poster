"""What the crafted worlds share: drawings made of many shapes on a transparent layer, soft shadows, and the pictograms
of _lines as solid drawings, to be painted on a block, printed on a tin or stamped on a book."""

import math

from PIL import Image, ImageDraw, ImageFilter

from ..kit import Page, S, arc, bounds
from . import _lines as lines

# The pictograms that stand for something, without the loose loops of the cables
SIGNS = {name: words for name, (_, words) in lines.ALL.items() if words}


class Layer(Page):
    """A transparent sheet with the drawing tools of a page. Its .im goes to page.paste()."""

    def __init__(self, wide, tall):
        self.wide, self.tall, self.audit = wide, tall, False
        self.im = Image.new("RGBA", (math.ceil(wide * S), math.ceil(tall * S)), (0, 0, 0, 0))
        self.d = ImageDraw.Draw(self.im)


def turned(image, angle):
    """The picture turned clockwise, on a sheet that is large enough."""
    return image.rotate(-angle, Image.BICUBIC, expand=True) if angle else image


def spin(points, angle, x=0, y=0):
    """Points turned clockwise around x, y."""
    c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    return [(x + (a - x) * c - (b - y) * s, y + (a - x) * s + (b - y) * c) for a, b in points]


def move(points, x, y, scale=1.0):
    return [(a * scale + x, b * scale + y) for a, b in points]


def round_box(x0, y0, x1, y1, r):
    r = min(r, (x1 - x0) / 2, (y1 - y0) / 2)
    return (arc(x1 - r, y0 + r, r, -90, 0) + arc(x1 - r, y1 - r, r, 0, 90) + arc(x0 + r, y1 - r, r, 90, 180) + arc(x0 + r, y0 + r, r, 180, 270))


def limb(points, start, end):
    """The outline of a line that gets thinner or thicker, with round ends."""
    left, right = [], []
    for i, (x, y) in enumerate(points):
        (ax, ay), (bx, by) = points[max(0, i - 1)], points[min(len(points) - 1, i + 1)]
        n, r = math.hypot(bx - ax, by - ay) or 1, (start + (end - start) * i / (len(points) - 1)) / 2
        left.append((x + (ay - by) / n * r, y + (bx - ax) / n * r))
        right.append((x - (ay - by) / n * r, y - (bx - ax) / n * r))

    def cap(p, q, r):  # half a circle from p to q, away from the line
        a = math.degrees(math.atan2(p[1] - q[1], p[0] - q[0]))
        return arc((p[0] + q[0]) / 2, (p[1] + q[1]) / 2, r, a, a - 180, 10)
    return left + cap(left[-1], right[-1], end / 2) + right[::-1] + cap(right[0], left[0], start / 2)


def soft(mask, blur, strength):
    """A mask as a soft shadow. The mask needs room for the blur: about 2.5 times its size on each side."""
    return mask.filter(ImageFilter.GaussianBlur(blur * S)).point(lambda v: round(v * strength))


def shadow(page, points, colour, dx=12, dy=18, blur=6, strength=.6, whole=False):
    """The soft shadow of a shape, without the part that the shape hides: audit() looks at what is behind it.
    whole: all of it, for a shadow on the ground that belongs to something else."""
    x0, y0, x1, y1 = bounds(points)
    pad = blur * 2.5
    mask = Image.new("L", (math.ceil((x1 - x0 + 2 * pad) * S), math.ceil((y1 - y0 + 2 * pad) * S)), 0)
    ImageDraw.Draw(mask).polygon([((x - x0 + pad) * S, (y - y0 + pad) * S) for x, y in points], fill=255)
    mask = soft(mask, blur, strength)
    if not whole:
        ImageDraw.Draw(mask).polygon([((x - x0 + pad - dx) * S, (y - y0 + pad - dy) * S) for x, y in points], fill=0)
    page.shade(mask, (x0 + x1) / 2 + dx, (y0 + y1) / 2 + dy, colour)


def cast(page, image, x, y, colour, dx=12, dy=18, blur=6, strength=.6, floor=None):
    """The soft shadow of a picture that is centred on x, y, without the part that the picture hides.
    floor: the shadow ends at this height."""
    pad, solid = round(blur * 2.5 * S), image.getchannel("A")
    mask = Image.new("L", (image.width + 2 * pad, image.height + 2 * pad), 0)
    mask.paste(solid, (pad, pad))
    mask = soft(mask, blur, strength)
    mask.paste(0, (pad - round(dx * S), pad - round(dy * S)), solid.point(lambda v: 255 * (v == 255)))
    if floor is not None:
        mask.paste(0, (0, max(0, min(mask.height, round((floor - y - dy) * S + mask.height / 2))), mask.width, mask.height))
    page.shade(mask, x + dx, y + dy, colour)


def sign(sheet, name, x, y, size, ink, weight=19):
    """A pictogram of one colour in a square of this size around x, y."""
    path, details = lines.ALL[name][0]()
    x0, y0, x1, y1 = bounds(path + [p for _, points, _ in details for p in points])
    k = min(size / (x1 - x0 + weight), size / (y1 - y0 + weight))

    def put(points):
        return [(x + (a - (x0 + x1) / 2) * k, y + (b - (y0 + y1) / 2) * k) for a, b in points]
    sheet.stroke(put(path), weight * k, ink)
    for what, points, thick in details:
        if what == "dot":
            sheet.circle(*put(points)[0], thick * k, ink)
        else:
            sheet.stroke(put(points), (weight if what == "cable" else max(9, thick)) * k, ink)
