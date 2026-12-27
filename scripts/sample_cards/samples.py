"""Development only: draws three made-up stories in every world, to judge the worlds by eye.

    python scripts/sample_cards/samples.py            -> docs/samples/auto/<world>-<story>.png
    python scripts/sample_cards/samples.py deutan     -> the same as a colour-blind reader sees it (also protan, tritan)

All facts and numbers here are INVENTED. Never copy them into a post.
"""
import io
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))
from poster import slides  # noqa: E402
from poster.slides import kit  # noqa: E402


def item(label, value="", detail=""):
    return {"label": label, "value": value, "detail": detail}


def slide(kind, title, note="", measure="", items=()):
    return {"kind": kind, "title": title, "measure": measure, "note": note, "items": list(items)}


INVENTED = [{"title": "Invented numbers, for a layout test only", "url": "https://example.org/invented"},
            {"title": "A second invented source", "url": "https://example.com/also-invented"}]
STORIES = {
    "voice": [
        slide("question", "Why do callers hang up on your voice assistant?"),
        slide("answer", "It gets the answers wrong.", "Most of them never waited for an answer."),
        slide("part", "They left before it spoke.", "Invented numbers, for a layout test.",
              items=[item("hung up during the silence", "71.5%"), item("heard a full reply")]),
        slide("amounts", "The silence has four owners.", "Together longer than a caller will wait.", "Seconds before the first word",
              [item("Hearing", "0.6 sec"), item("Thinking", "1.9 sec", "the model"), item("Looking up", "1.2 sec"), item("Speaking", "0.4 sec")]),
        slide("before_after", "One team let it say something first.", measure="Calls that ended early",
              items=[item("before", "38%", "silent while it thinks"), item("after", "14%", "says what it is doing")]),
        slide("steps", "Fill the silence honestly.", items=[
            item("Say it", detail="Tell the caller what you are looking up."), item("Split it", detail="Answer the easy half while the model works on the rest."),
            item("Time it", detail="Measure silence, not only correct answers.")]),
        slide("takeaway", "Callers forgive slow. They do not forgive silence.", "How long is your assistant quiet before its first word?"),
    ],
    "junior": [  # not one number
        slide("question", "Should a junior developer still learn to write code by hand?"),
        slide("answer", "No. The model writes it now.", "Then who notices when it is wrong?"),
        slide("statement", "You can only review what you could have written.", "Reading code is a skill that comes from writing it, slowly, and getting it wrong."),
        slide("steps", "Let the model help, but later.", items=[
            item("Try first", detail="Write the first version yourself, even a bad one."),
            item("Then compare", detail="Ask the model for its version and explain every difference.")]),
        slide("takeaway", "Use the model as a second opinion, not as a first draft.", "What do you still write by hand, on purpose?"),
    ],
    "contracts": [
        slide("question", "Which model should read your contracts?"),
        slide("answer", "The one on top of the leaderboard."),
        slide("statement", "A leaderboard tests exams. Your contracts are not an exam.", "The hard part is the clause that is missing."),
        slide("amounts", "On our own documents, the order turned around.", "Invented numbers, for a layout test.", "Missing clauses found, of those that were there",
              [item("Leader", "52%", "first on the leaderboard"), item("Runner-up", "61%"), item("Small model", "78%", "with a checklist")]),
        slide("part", "The checklist did most of the work.", items=[item("of the wins came from the checklist", "9 of 12"), item("came from the model")]),
        slide("before_after", "And it cost less.", measure="Cost for one contract", items=[item("before", "$2.40"), item("after", "$0.35")]),
        slide("steps", "Build your own exam.", items=[
            item("Collect", detail="Take twenty old contracts with a known problem."), item("Hide", detail="Remove the answer and let every model search."),
            item("Decide", detail="Pick by what it missed, not by what it said well.")]),
        slide("takeaway", "Your files are the only benchmark that counts.", "What is on your exam?"),
    ],
}


def sheet(world, name, seen=None):
    pages = [Image.open(io.BytesIO(png)) for png in slides.render(STORIES[name], INVENTED, world, seed=name)]
    wide, tall, gap = 540, 675, 20
    out = Image.new("RGB", (len(pages) * (wide + gap) + gap, tall + 2 * gap), "white")
    for i, page in enumerate(pages):
        out.paste(page.resize((wide, tall), Image.LANCZOS), (gap + i * (wide + gap), gap))
    if seen:
        flat = out.quantize(200, dither=Image.Dither.NONE)
        colours = flat.getpalette()
        flat.putpalette([v for i in range(0, len(colours), 3) for v in kit.as_seen(tuple(colours[i:i + 3]), seen)])
        out = flat.convert("RGB")
    return out


if __name__ == "__main__":
    seen = sys.argv[1] if len(sys.argv) > 1 else None
    folder = ROOT / "docs" / "samples" / "auto"
    folder.mkdir(parents=True, exist_ok=True)
    for world in slides.WORLDS:
        for name in STORIES:
            assert not slides.check(STORIES[name]), slides.check(STORIES[name])
            print(world, name, slides.audit(STORIES[name], INVENTED, world, seed=name) or "ok")
            sheet(world, name, seen).save(folder / f"{world}-{name}{'-' + seen if seen else ''}.png", optimize=True)
