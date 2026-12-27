"""Says on the page what is happening right now: "Checking 25 facts with Gemini Flash-Lite".

The worker names the topic, draft or search it works on; whatever it calls can then note a step without knowing for
whom. Outside such a block every note is ignored. The codes and their details are fixed in store.CODES.
"""

from contextlib import contextmanager
from contextvars import ContextVar

from . import store

_now = ContextVar("progress", default=None)


@contextmanager
def of(id):
    """What is noted inside this block belongs to the item with this id. Without an id it is ignored."""
    token = _now.set({"id": id, "question": None})
    try:
        yield
    finally:
        _now.reset(token)


def step(code, **detail):
    now = _now.get()
    if now and now["id"]:
        store.add_step(now["id"], code, **detail)


def question(code, **detail):
    """What the next question to the models is for. llm.py notes it with the name of each model that is asked."""
    now = _now.get()
    if now:
        now["question"] = code, detail


def answered():
    now = _now.get()
    if now:
        now["question"] = None


def asking(model):
    now = _now.get()
    if now and now["question"]:
        code, detail = now["question"]
        step(code, **detail, model=model)
