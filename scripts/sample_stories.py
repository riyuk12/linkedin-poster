"""Complete sample posts for dev_server.py: text, facts and slides that tell the same story.

Every company, study and number here is INVENTED. Never copy anything from this file into a real post.
"""

INVENTED = "(Sample post. All numbers are invented.)"


def item(label, value="", detail=""):
    return {"label": label, "value": value, "detail": detail}


def slide(kind, title, note="", measure="", items=()):
    return {"kind": kind, "title": title, "measure": measure, "note": note, "items": list(items)}


def source(title, slug):
    return {"title": title + " (invented)", "url": f"https://{slug}.example/post"}


def claim(text, slug, quote, supported=True):
    return {"claim": text, "url": f"https://{slug}.example/post", "quote": quote, "supported": supported}


def story(world, topic_title, title, pattern, alt, hook, rest, slides, **fields):
    return {
        "world": world, "topic_title": topic_title, "title": title, "pattern": pattern, "alt": alt, "hook": hook,
        "text": f"{hook}\n\n{rest.strip()}\n\n{INVENTED}", "slides": slides, **fields,
    }  # fmt: skip


def research(facts, queries, *pages):
    """What was searched and opened for a post. A title that starts with "-" could not be read."""
    shown = [{"title": title.lstrip("-"), "url": f"https://{slug}.example/post", "read": title[0] != "-"} for title, slug in pages]
    return {"facts": facts, "queries": queries, "pages": shown}


EVALS = story(
    "toolbox", "Why eval scores do not match production", "Passing tests is not proof", "familiar-answer",
    "Seven slides: why an agent solved 94% of its own tests but 61% of real tickets, and three habits that close the gap",
    "How do you know your AI agent is ready to ship?\nIt passes all the tests.\nThat is usually the wrong answer.",
    """The tests are written by the people who wrote the prompt, in the week they wrote it.

One team solved 94% of its own tests and 61% of last month's real tickets. Same model. Same prompt.

Old tests make it worse: only 2% of the cases older than six months ever failed again.

Three habits close most of the gap:

1. Collect test cases from real tickets, not from memory.
2. Freeze a set that nobody on the prompt team may read.
3. Retire any case that has passed for six months.

None of this needs a new tool. It needs someone whose job is to make the score go down.

Who owns that job on your team?""",
    [
        slide("question", "How do you know your AI agent is ready to ship?"),
        slide("answer", "It passes all the tests.", "Then look at who wrote them."),
        slide("statement", "The tests were written by the prompt's author.", "They ask what the author already thought of."),
        slide("amounts", "Same agent, two exams.", "Sample data: invented numbers.", "Solved without help",
              [item("Own tests", "94%", "written with the prompt"), item("Real tickets", "61%", "from last month")]),
        slide("part", "Old tests stop finding problems.",
              items=[item("of old cases ever failed again", "2%"), item("only ever pass")]),
        slide("steps", "Make the score go down.", items=[
            item("Collect", detail="Take cases from real tickets, not from memory."),
            item("Freeze", detail="Keep one set that the prompt team may not read."),
            item("Retire", detail="Drop any case that has passed for six months.")]),
        slide("takeaway", "A test you always pass tells you nothing.", "Who owns that job on your team?"),
    ],
    sources=[source("How we rebuilt our eval set", "eval-rebuild"), source("Test-set ageing, a study", "eval-ageing")],
    claims=[
        claim("The team solved 94% of its own tests and 61% of real tickets from the month before.", "eval-rebuild",
              "Our internal suite said 94%. The same build solved 61% of last month's tickets."),
        claim("The model and prompt were the same in both runs.", "eval-rebuild",
              "We changed nothing else that week, apart from the office.", supported=False),
        claim("Only 2% of the cases older than six months ever failed again.", "eval-ageing",
              "Of the cases older than six months, 2% ever failed again.", supported=None),
    ],
    unproven=[
        {"text": "The tests are written by the people who wrote the prompt, in the week they wrote it.", "where": "post"},
        {"text": "The tests were written by the prompt's author.", "where": 3},
    ],
    research=research(3, ["how to test an ai agent before release", "eval set ageing study", "agent test score vs real tickets"],
                      ("How we rebuilt our eval set", "eval-rebuild"), ("Test-set ageing, a study", "eval-ageing"),
                      ("-Ten tips for testing agents", "ten-tips")),
)  # fmt: skip

SMALL_MODELS = story(
    "cables", "Small models for routine work", "The boring work needs a small model", "hidden-cost",
    "Six slides: a firm moved address clean-up to a small model, lost 0.3 points of accuracy and cut the cost by 88%",
    "Do you need the biggest model for routine work?\nMost teams say yes, to be safe.\nOne firm measured it.",
    """It moved address clean-up from a very large model to a small one that it runs itself.

Accuracy went from 97.1% to 96.8%. The cost of 1,000 addresses fell from $2.50 to $0.30.

The interesting part is what it did with the saving: two people now read the failures.

What would you move first?""",
    [
        slide("question", "Do you need the biggest model for routine work?"),
        slide("answer", "Yes, to be safe.", "One firm measured what safe costs."),
        slide("before_after", "Accuracy hardly moved.", "Sample data: invented numbers.", "Addresses cleaned correctly",
              [item("large model", "97.1%"), item("small model", "96.8%", "run in house")]),
        slide("before_after", "The bill did.", measure="Cost of 1,000 addresses",
              items=[item("large model", "$2.50"), item("small model", "$0.30")]),
        slide("steps", "Move one boring job.", items=[
            item("Choose", detail="Pick a task with a clear right answer."),
            item("Compare", detail="Run both models on the same hundred cases."),
            item("Read", detail="Spend the saving on people who read the failures.")]),
        slide("takeaway", "Pay for size only where size shows.", "What would you move first?"),
    ],
    sources=[source("Case study: address clean-up", "small-models")],
    claims=[
        claim("Accuracy went from 97.1% to 96.8%.", "small-models", "The small model got 96.8% right; the old one got 97.1%.", None),
        claim("The cost of 1,000 addresses fell from $2.50 to $0.30.", "small-models", "We now pay $0.30 per 1,000 addresses, down from $2.50.", None),
    ],
)  # fmt: skip

ASK_FIRST = story(
    "toolbox", "Agents that ask before they buy", "Let the agent ask first", "before-after",
    "Five slides: why an agent that shops for you should ask before it pays, and how to ask only once",
    "Would you give an AI agent your credit card?\nOnly if it never makes a mistake.\nThat is the wrong condition.",
    """Every agent makes mistakes. What matters is whether you can still stop one.

An agent that asks first is slower. It is also the only kind I would give a card to.

Ask once, at the moment that matters: what it buys, from whom, for how much. Then remember the answer for next time.

Where should your agent always stop and ask?""",
    [
        slide("question", "Would you give an AI agent your credit card?"),
        slide("answer", "Only if it never makes a mistake.", "So never?"),
        slide("statement", "The question is not whether it errs, but whether you can stop it."),
        slide("steps", "Ask once, at the right moment.", items=[
            item("Show", detail="Say what it buys, from whom, and for how much."),
            item("Wait", detail="Pay only after a clear yes."),
            item("Remember", detail="Do not ask again for the same shop and amount.")]),
        slide("takeaway", "Slow and stoppable beats fast and sorry.", "Where should your agent always ask?"),
    ],
)  # fmt: skip

MEETINGS = story(
    "cables", "Meeting notes that nobody reads", "Perfect notes, no readers", "surprising-number",
    "Five slides: 6 of 40 colleagues opened last week's AI meeting notes, and what to send instead",
    "Every meeting now has perfect notes.\nAt one firm, 40 people got them.\nGuess how many opened them.",
    """Six.

The notes were complete, correct and four pages long. Nobody had asked for them.

What people did read was one line: who does what, by when.

What would your team miss if the notes stopped tomorrow?""",
    [
        slide("question", "Who reads the notes your AI takes?"),
        slide("answer", "Everyone. They are perfect.", "One firm counted."),
        slide("part", "Six people opened them.", "Sample data: invented numbers.",
              items=[item("opened last week's notes", "6 of 40"), item("never looked")]),
        slide("steps", "Send less.", items=[
            item("Decide", detail="Write down what was decided, in one line."),
            item("Name", detail="Say who does what, and by when.")]),
        slide("takeaway", "Notes are only useful if someone needs them.", "What would you miss if they stopped?"),
    ],
    sources=[source("What happened to our meeting notes", "meeting-notes")],
    claims=[claim("6 of 40 people opened the notes.", "meeting-notes", "Of the 40 people on the list, 6 opened the document.")],
)  # fmt: skip

CONTRACTS = story(
    "toolbox", "Choosing a model for contracts", "Your files are the benchmark", "familiar-answer",
    "Eight slides: on one team's own contracts the leaderboard order turned around, and how to build such a test",
    "Which model should read your contracts?\nThe one on top of the leaderboard.\nOn real files, the order turned around.",
    """A leaderboard tests exams. The hard part of a contract is the clause that is missing.

One team hid known problems in old contracts. The leader found 52% of the missing clauses, the runner-up 61%, and a small model with a checklist 78%.

The checklist explained 9 of its 12 wins. The cost fell from $2.40 to $0.35 a contract.

Build your own exam: collect twenty old contracts, hide the answer, and pick by what each model missed.

What is on your exam?""",
    [
        slide("question", "Which model should read your contracts?"),
        slide("answer", "The one on top of the leaderboard."),
        slide("statement", "A leaderboard tests exams. Your contracts are not an exam.", "The hard part is the clause that is missing."),
        slide("amounts", "On real documents, the order turned around.", "Sample data: invented numbers.", "Missing clauses found",
              [item("Leader", "52%", "first on the leaderboard"), item("Runner-up", "61%"), item("Small model", "78%", "with a checklist")]),
        slide("part", "The checklist did most of the work.", items=[item("of the wins came from the checklist", "9 of 12"), item("came from the model")]),
        slide("before_after", "And it cost less.", measure="Cost of one contract", items=[item("before", "$2.40"), item("after", "$0.35")]),
        slide("steps", "Build your own exam.", items=[
            item("Collect", detail="Take twenty old contracts with a known problem."),
            item("Hide", detail="Remove the answer and let every model search."),
            item("Decide", detail="Pick by what it missed, not by what it said well.")]),
        slide("takeaway", "Your files are the only benchmark that counts.", "What is on your exam?"),
    ],
    sources=[source("Testing models on our own contracts", "contract-test")],
    research=research(1, ["ai model for contracts test"], ("Testing models on our own contracts", "contract-test")),
    claims=[claim("The leader found 52%, the small model 78%.", "contract-test", "Leader 52%, runner-up 61%, small model with checklist 78%.")],
)  # fmt: skip

JUNIORS = story(
    "cables", "Should juniors still write code by hand?", "Try first, then compare", "familiar-answer",
    "Five slides: why junior developers should write a first version before they ask the model",
    "Should a junior developer still write code by hand?\nNo. The model writes it now.\nThen who notices when it is wrong?",
    """You can only review what you could have written.

So let the model help, but later. Write the first version yourself, even a bad one. Then ask the model for its version, and explain every difference.

What do you still write by hand, on purpose?""",
    [
        slide("question", "Should a junior developer still write code by hand?"),
        slide("answer", "No. The model writes it now.", "Then who notices when it is wrong?"),
        slide("statement", "You can only review what you could have written.", "Reading code is a skill that comes from writing it."),
        slide("steps", "Let the model help, but later.", items=[
            item("Try first", detail="Write the first version yourself, even a bad one."),
            item("Then compare", detail="Ask the model for its version and explain every difference.")]),
        slide("takeaway", "Use the model as a second opinion, not as a first draft.", "What do you still write by hand, on purpose?"),
    ],
)  # fmt: skip


def about(topic):
    """A short made-up story about any topic, for drafts that the fake worker writes."""

    def short(text, limit):
        return text if len(text) <= limit else text[: limit - 1].rsplit(" ", 1)[0].rstrip(",.;:") + "…"

    summary = topic.get("summary") or "Nobody has looked at this closely yet."
    angle = topic.get("note") or topic.get("angle") or "Try it on your own work before you believe it."
    steps = [item("Read", detail="Open the source, not only the headline."), item("Try", detail="Test it on one small job of your own."),
             item("Decide", detail="Keep it only if it helped.")]  # fmt: skip
    return story(
        "cables", topic["title"], short(topic["title"], 58), "familiar-answer", "Five sample slides about: " + topic["title"],
        "Did you see this week's AI news?\nMost people stop at the headline.\nThe interesting part comes after it.",
        f"{topic['title']}\n\n{summary}\n\n{angle}\n\nRead the source, try it on one small job, and keep it only if it helped.\n\nWhat would you test first?",
        [
            slide("question", short(topic["title"], 70)),
            slide("answer", "Everyone stops at the headline.", "The interesting part comes after it."),
            slide("statement", short(summary, 90), short(angle, 120)),
            slide("steps", "Do this instead.", items=steps),
            slide("takeaway", "Try it before you repeat it.", "What would you test first?"),
        ],
        sources=topic.get("sources", []),
        claims=[{"claim": summary, "url": s["url"], "quote": summary, "supported": True} for s in topic.get("sources", [])[:1]],
    )  # fmt: skip


SAFE = about({"title": "A sample post about your topic"})  # if a topic has characters that the slides cannot draw
ALL = (EVALS, SMALL_MODELS, ASK_FIRST, MEETINGS, CONTRACTS, JUNIORS, SAFE)
