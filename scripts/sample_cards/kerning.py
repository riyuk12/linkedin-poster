"""Development only: writes src/poster/fonts/kerning.json for every face in kit.FACES and in the worlds.

Pillow's basic layout ignores modern (GPOS) kerning, which shows in large type.
    uv run --no-project --with uharfbuzz --with pillow python scripts/sample_cards/kerning.py
"""
import json
import sys
from pathlib import Path

import uharfbuzz as hb

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))
from poster.slides import kit  # noqa: E402  (loads the worlds, which may add faces)

CHARS = [chr(c) for c in range(33, 127)] + list("’‘“”–…é")


def width(font, text):
    buf = hb.Buffer()
    buf.add_str(text)
    buf.guess_segment_properties()
    hb.shape(font, buf, {"kern": True, "liga": False, "calt": False, "clig": False})
    return sum(p.x_advance for p in buf.glyph_positions)


out = {}
for name, (file, axes) in kit.FACES.items():
    face = hb.Face(hb.Blob.from_file_path(str(kit.FONTS / file)))
    font = hb.Font(face)
    font.set_variations(axes)
    single = {c: width(font, c) for c in CHARS}
    pairs = {a + b: round((width(font, a + b) - single[a] - single[b]) * 1000 / face.upem) for a in CHARS for b in CHARS}
    out[name] = {pair: k for pair, k in pairs.items() if abs(k) >= 3}
    print(name, len(out[name]))
(kit.FONTS / "kerning.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")))
