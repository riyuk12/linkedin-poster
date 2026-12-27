import base64
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from poster import buffer

KEY = "test-buffer-key"
CHANNEL = {"id": "c1", "name": "handle", "displayName": "Sample Person", "service": "linkedin", "type": "profile",
           "organizationId": "org1", "isDisconnected": False, "isLocked": False, "externalLink": "https://www.linkedin.com/in/x"}
POST = {"id": "p1", "status": "sending", "sentAt": None, "externalLink": None, "error": None}
ASSET = (201, {"id": "asset1", "type": "document", "status": "ready", "document": {"numPages": 6}})


def data(field, value):
    return 200, {"data": {field: value}}


@pytest.fixture
def server(monkeypatch):
    """A stand-in for Buffer: answers["/uploads"] or answers[first word of the query name] is (status, json)."""

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = self.rfile.read(int(self.headers["Content-Length"]))
            name = self.path if self.path != "/" else re.search(r"(?:query|mutation) (\w+)", json.loads(body)["query"])[1]
            self.server.calls.append((name, self.headers, body))
            answer = self.server.answers[name]
            if answer is None:  # hang up without an answer
                return
            status, found = answer
            self.send_response(status)
            if status in (301, 302, 307):
                self.send_header("Location", "/elsewhere")
            self.end_headers()
            self.wfile.write(found if isinstance(found, bytes) else json.dumps(found).encode())

        def log_message(self, *args):
            pass

    http = HTTPServer(("127.0.0.1", 0), Handler)
    http.calls = []
    http.answers = {
        "/uploads": ASSET, "Channel": data("channel", CHANNEL), "Post": data("post", POST),
        "CreatePost": data("createPost", {"__typename": "PostActionSuccess", "post": POST}),
    }  # fmt: skip
    threading.Thread(target=http.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()
    base = f"http://127.0.0.1:{http.server_port}"
    monkeypatch.setattr(buffer, "API_URL", base + "/")
    monkeypatch.setattr(buffer, "UPLOAD_URL", base + "/uploads")
    monkeypatch.setenv("SECRET_BUFFER_API_KEY", KEY)
    monkeypatch.setenv("SECRET_BUFFER_CHANNEL_ID", "c1")
    yield http
    http.shutdown()
    http.server_close()


def publish():
    return buffer.publish("c1", "Hello", "asset1", "The title")


def test_the_pdf_and_the_post_are_sent_as_documented(server):
    assert buffer.upload(b"%PDF", "slides.pdf", "org1") == "asset1"
    assert publish() == {"id": "p1", "state": "sending", "link": "", "sent_at": "", "error": ""}
    (_, up, pdf), (_, create, body) = server.calls
    assert pdf == b"%PDF" and up["Authorization"] == create["Authorization"] == "Bearer " + KEY
    assert (up["Tus-Resumable"], up["Content-Type"], up["Upload-Length"]) == ("1.0.0", "application/offset+octet-stream", "4")
    meta = dict(part.split(" ") for part in up["Upload-Metadata"].split(","))
    assert {name: base64.b64decode(value) for name, value in meta.items()} == {"filename": b"slides.pdf", "organizationId": b"org1"}
    assert json.loads(body)["variables"]["input"] == {
        "channelId": "c1", "text": "Hello", "schedulingType": "automatic", "mode": "shareNow",
        "assets": [{"document": {"id": "asset1", "title": "The title"}}],
    }  # fmt: skip


@pytest.mark.parametrize("change,problem", [
    ({}, ""), ({"type": "page"}, "company page"), ({"service": "twitter"}, "not a LinkedIn"),
    ({"isDisconnected": True}, "refresh the channel"), ({"isLocked": True}, "locked"),
])  # fmt: skip
def test_channel(server, change, problem):
    server.answers["Channel"] = data("channel", {**CHANNEL, **change})
    found = buffer.channel()
    assert (found["id"], found["name"], found["organization"]) == ("c1", "Sample Person", "org1")
    assert problem in found["problem"] and bool(problem) == bool(found["problem"])


def test_account_lists_the_channels_of_every_organization(server):
    server.answers["Account"] = data("account", {"name": "Me", "organizations": [{"id": "org1"}, {"id": "org2"}]})
    server.answers["Channels"] = data("channels", [CHANNEL])
    found = buffer.account()
    assert found["name"] == "Me" and len(found["channels"]) == 2 and len(server.calls) == 3


@pytest.mark.parametrize("name", ["API_KEY", "CHANNEL_ID"])
def test_without_a_setting_nothing_is_asked(server, monkeypatch, name):
    monkeypatch.delenv("SECRET_BUFFER_" + name)
    monkeypatch.setattr(buffer.config, "_ssm", lambda: None)
    with pytest.raises(buffer.NotConnected):
        buffer.channel()
    assert server.calls == []


def typed(name):
    return data("createPost", {"__typename": name, "message": "because"})


def coded(code):
    return 200, {"data": None, "errors": [{"message": "because", "extensions": {"code": code}}]}


@pytest.mark.parametrize("answer,words", [
    (None, "could not be reached"), ((500, b"oops"), "HTTP 500"), (coded("UNAUTHORIZED"), "expired"), ((401, b""), "expired"),
    ((429, b""), "too many requests"), (coded("NOT_FOUND"), "because"), ((302, b""), "HTTP 302"),
])  # fmt: skip
def test_reading_says_why_it_failed(server, answer, words):
    server.answers["Channel"] = answer
    with pytest.raises(buffer.Refused, match=words):
        buffer.channel()


@pytest.mark.parametrize("answer,words", [
    (None, "could not be sent"), ((401, b""), "wrong or has expired"), ((403, {"error": "x"}), "assets:write"), ((429, b"slow"), "too many"),
    ((413, b""), "too large"), ((500, b"oops"), "HTTP 500"), ((302, b""), "HTTP 302"), ((201, b"?"), "HTTP 201"),
    ((201, {"id": "a", "status": "failed"}), "could not read"), ((201, {"id": "a", "type": "image", "status": "ready"}), "could not read"),
])  # fmt: skip
def test_a_failed_upload_is_a_definite_no(server, answer, words):
    server.answers["/uploads"] = answer
    with pytest.raises(buffer.Refused, match=words):
        buffer.upload(b"x", "a.pdf", "org1")
    assert len(server.calls) == 1


@pytest.mark.parametrize("answer", [
    typed("InvalidInputError"), typed("LimitReachedError"), typed("NotFoundError"), typed("UnauthorizedError"),
    coded("UNAUTHORIZED"), coded("RATE_LIMIT_EXCEEDED"), (401, b""), (403, b""), (429, b"{}"),
])  # fmt: skip
def test_definite_refusals(server, answer):
    server.answers["CreatePost"] = answer
    with pytest.raises(buffer.Refused):
        publish()
    assert len(server.calls) == 1


@pytest.mark.parametrize("answer", [
    None, typed("UnexpectedError"), typed("RestProxyError"), typed("SomethingNew"), coded("UNEXPECTED"),
    (200, {"errors": [{"message": "no code"}]}), (200, b"not json"), (200, {}), (302, b""), (408, b""), (502, b""),
])  # fmt: skip
def test_unclear_answers_are_not_repeated(server, answer):
    server.answers["CreatePost"] = answer
    with pytest.raises(buffer.Unclear):
        publish()
    assert len(server.calls) == 1


def test_an_answer_that_comes_too_late_is_unclear(server, monkeypatch):
    slow = threading.Event()
    monkeypatch.setattr(buffer, "SEND_SECONDS", 0.05)
    real = buffer._opener.open
    monkeypatch.setattr(buffer._opener, "open", lambda *a, **k: (slow.set(), (_ for _ in ()).throw(TimeoutError()))[1] if not slow.is_set() else real(*a, **k))
    with pytest.raises(buffer.Unclear):
        publish()


def test_buffer_that_cannot_be_reached_got_nothing():
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("SECRET_BUFFER_API_KEY", KEY)
        with pytest.raises(buffer.Refused, match="reached"):
            publish()


def test_looking_at_a_post(server):
    server.answers["Post"] = data("post", {**POST, "status": "sent", "sentAt": "2026-12-27T10:00:00.000Z", "externalLink": "https://l.example"})
    assert buffer.look("p1") == {"id": "p1", "state": "sent", "link": "https://l.example", "sent_at": "2026-12-27T10:00:00.000Z", "error": ""}
    server.answers["Post"] = data("post", {**POST, "status": "error", "error": {"message": "LinkedIn  said no"}})
    assert (buffer.look("p1")["state"], buffer.look("p1")["error"]) == ("error", "LinkedIn said no")


def test_the_key_never_shows(server, caplog):
    server.answers["CreatePost"] = data("createPost", {"__typename": "InvalidInputError", "message": f"bad key {KEY}"})
    server.answers["Channel"] = (200, {"errors": [{"message": f"key {KEY}", "extensions": {"code": KEY[:4]}}]})
    for ask in (publish, buffer.channel):
        with pytest.raises(buffer.Refused) as error:
            ask()
        assert KEY not in str(error.value)
    assert KEY not in caplog.text


def test_all_waiting_of_one_post_stays_under_a_minute():
    from poster import api

    assert api.PREPARE_SECONDS + buffer.SEND_SECONDS < 60


def test_only_the_api_can_post():
    source = Path(buffer.__file__).parent
    users = [f.relative_to(source).as_posix() for f in source.rglob("*.py") if re.search(r"\bbuffer_|import.*\bbuffer\b", f.read_text())]
    assert sorted(users) == ["api.py", "buffer.py"]
