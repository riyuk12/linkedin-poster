import http.client
import io
import json
import socket
import threading
import time
import urllib.error

import pytest

from poster import config, llm

SCHEMA = llm.obj(a=llm.INT)
A, B = "openrouter:x/one:free", "gemini:two"


def openrouter(text, **extra):
    return {"choices": [{"finish_reason": "stop", "message": {"content": text}, **extra}]}


def gemini(text, reason="STOP"):
    parts = [{"text": "hidden", "thought": True}, {"text": text}]
    return {"candidates": [{"finishReason": reason, "content": {"parts": parts}}]}


@pytest.fixture
def net(monkeypatch):
    """Scripted replies per provider; an exception is raised, anything else is returned."""
    replies, calls = {"openrouter": [], "gemini": []}, []

    def post(url, headers, body, timeout):
        name = "openrouter" if "openrouter" in url else "gemini"
        calls.append((name, url, headers, body, timeout))
        reply = replies[name].pop(0) if len(replies[name]) > 1 else replies[name][0]
        if isinstance(reply, Exception):
            raise reply
        return reply

    monkeypatch.setattr(llm, "post_json", post)
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    monkeypatch.setattr(config, "secret", lambda name: "KEY-" + name)
    monkeypatch.setenv("DRAFT_MODELS", f"{A}, {B}")
    post.replies, post.calls = replies, calls
    return post


def models(seconds=600):
    return llm.Models(time.monotonic() + seconds)


def ask(m=None, validate=None):
    return (m or models()).ask("DRAFT_MODELS", "sys", "user", SCHEMA, validate)


def test_model_ids_keep_later_colons(net):
    assert llm.model_list("DRAFT_MODELS") == [("openrouter", "x/one:free"), ("gemini", "two")]


def test_first_model_answers_with_expected_request(net):
    net.replies["openrouter"] = [openrouter('{"a": 1}')]
    assert ask() == ({"a": 1}, A)
    _, url, headers, body, _ = net.calls[0]
    assert url == "https://openrouter.ai/api/v1/chat/completions"
    assert headers == {"Authorization": "Bearer KEY-openrouter_api_key"}
    assert body["model"] == "x/one:free"
    assert body["response_format"]["json_schema"]["schema"] == SCHEMA


def test_gemini_request_and_thoughts_are_skipped(net):
    net.replies["openrouter"] = [llm.HttpError("HTTP 402", 402)]
    net.replies["gemini"] = [gemini('{"a": 2}')]
    assert ask() == ({"a": 2}, B)
    _, url, headers, body, _ = net.calls[1]
    assert url.endswith("/v1beta/models/two:generateContent")
    assert headers == {"x-goog-api-key": "KEY-gemini_api_key"}
    assert body["generationConfig"]["responseJsonSchema"] == SCHEMA
    assert "temperature" not in body["generationConfig"]


@pytest.mark.parametrize("bad", [
    *[llm.HttpError(f"HTTP {c}", c) for c in (400, 401, 402, 403, 404, 429, 500, 502, 503)],
    llm.HttpError("timed out"),
    {"error": {"code": 502, "message": "down"}},
    openrouter(None),
    openrouter(""),
    openrouter("no json here"),
    openrouter('{"a": '),
    openrouter('{"a": "text"}'),
    openrouter('{"b": 1}'),
    openrouter('{"a": 1}', finish_reason="length"),
    openrouter("", error={"code": 429}),
    {"choices": []},
    {},
])
def test_every_failure_falls_through(net, bad):
    net.replies["openrouter"], net.replies["gemini"] = [bad], [gemini('{"a": 2}')]
    assert ask() == ({"a": 2}, B)


def test_rejected_answer_falls_through(net):
    net.replies["openrouter"], net.replies["gemini"] = [openrouter('{"a": 1}')], [gemini('{"a": 2}')]

    def only_two(answer):
        if answer["a"] != 2:
            raise ValueError

    assert ask(validate=only_two)[1] == B


def test_second_round_after_rate_limits(net):
    net.replies["openrouter"] = [llm.HttpError("HTTP 429", 429), openrouter('{"a": 3}')]
    net.replies["gemini"] = [llm.HttpError("HTTP 503", 503)]
    assert ask() == ({"a": 3}, A)


def test_dead_model_is_not_called_again(net):
    net.replies["openrouter"], net.replies["gemini"] = [llm.HttpError("timed out")], [gemini('{"a": 2}')]
    m = models()
    ask(m), ask(m)
    assert [c[0] for c in net.calls] == ["openrouter", "gemini", "gemini"]


def test_all_fail_gives_readable_error_without_keys(net):
    net.replies["openrouter"], net.replies["gemini"] = [llm.HttpError("HTTP 404", 404)], [gemini("", "SAFETY")]
    with pytest.raises(llm.PosterError) as error:
        ask()
    assert "HTTP 404" in str(error.value) and "SAFETY" in str(error.value) and "KEY" not in str(error.value)


def test_missing_key_uses_next_provider(net, monkeypatch):
    def secret(name):
        if name == "openrouter_api_key":
            raise RuntimeError("ParameterNotFound")
        return "k"

    monkeypatch.setattr(config, "secret", secret)
    net.replies["gemini"] = [gemini('{"a": 2}')]
    assert ask()[1] == B


def test_stops_at_the_deadline(net):
    with pytest.raises(llm.PosterError, match="Ran out of time"):
        ask(models(5))
    assert not net.calls


def test_call_timeout_never_passes_the_deadline(net):
    net.replies["openrouter"] = [openrouter('{"a": 1}')]
    ask(models(60))
    assert net.calls[0][4] <= 60


def test_parse_json_tolerates_fences():
    assert llm.parse_json('Sure:\n```json\n{"a": {"b": "}"}}\n``` done') == {"a": {"b": "}"}}


class Response(io.BytesIO):
    pass


def test_post_json_hides_the_error_body(monkeypatch):
    def fail(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 429, "x", {}, io.BytesIO(b"secret detail"))

    monkeypatch.setattr(llm.urllib.request, "urlopen", fail)
    with pytest.raises(llm.HttpError) as error:
        llm.post_json("https://example.com", {}, {}, 5)
    assert error.value.status == 429 and "secret" not in str(error.value)


@pytest.mark.parametrize("raised,message", [
    (TimeoutError(), "timed out"), (urllib.error.URLError(TimeoutError()), "timed out"),
    (urllib.error.URLError(OSError()), "connection failed"), (http.client.RemoteDisconnected(), "connection failed"),
])
def test_post_json_network_errors(monkeypatch, raised, message):
    def fail(request, timeout):
        raise raised

    monkeypatch.setattr(llm.urllib.request, "urlopen", fail)
    with pytest.raises(llm.HttpError, match=message):
        llm.post_json("https://example.com", {}, {}, 5)


def test_post_json_roundtrip(monkeypatch):
    seen = {}

    def ok(request, timeout):
        seen["body"], seen["type"] = json.loads(request.data), request.headers["Content-type"]
        return Response(b'  \n {"ok": 1}')

    monkeypatch.setattr(llm.urllib.request, "urlopen", ok)
    assert llm.post_json("https://example.com", {}, {"q": "é"}, 5) == {"ok": 1}
    assert seen == {"body": {"q": "é"}, "type": "application/json"}


@pytest.mark.parametrize("step", ["headers", "body", "late-stall"])
def test_post_json_limit_covers_the_whole_call(step):
    """The server sends just often enough that no single read ever times out."""
    with socket.create_server(("127.0.0.1", 0)) as server:
        def serve():
            conn, _ = server.accept()
            with conn:
                try:
                    if step == "headers":
                        for char in "HTTP/1.1 200 OK":
                            conn.sendall(char.encode())
                            time.sleep(0.25)
                        return
                    conn.sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 999\r\n\r\n")
                    if step == "late-stall":
                        time.sleep(0.8)
                        conn.sendall(b" ")
                        time.sleep(3)
                    for _ in range(20):
                        conn.sendall(b" ")
                        time.sleep(0.25)
                except OSError:
                    pass

        threading.Thread(target=serve, daemon=True).start()
        start = time.monotonic()
        with pytest.raises(llm.HttpError, match="timed out"):
            llm.post_json(f"http://127.0.0.1:{server.getsockname()[1]}/", {}, {}, 1)
        assert time.monotonic() - start < 1.4


@pytest.mark.parametrize("model,shown", [
    ("gemini:gemini-3.5-flash-lite", "Gemini 3.5 Flash-Lite"), ("openrouter:z-ai/glm-5.3:free", "GLM 5.3"), ("sonnet", "Sonnet"),
    ("claude-sonnet-5-6", "Sonnet 5.6"), ("gemini:gemini-helium", "Gemini Helium"), ("openrouter:openai/gpt-6.2-sol", "GPT 6.2 Sol"),
])
def test_names_for_the_page(model, shown):
    assert llm.readable(model) == shown


def test_the_page_hears_which_model_is_asked_and_which_is_busy(monkeypatch):
    from poster import progress, store

    steps = []
    monkeypatch.setattr(store, "add_step", lambda id, code, **detail: steps.append((id, code, detail)))
    monkeypatch.setenv("CHEAP_MODELS", "openrouter:a/busy-1:free,openrouter:b/refused-2,gemini:good-3")
    answers = {"a/busy-1:free": llm.HttpError("HTTP 429", 429), "b/refused-2": llm.HttpError("HTTP 401", 401)}

    def call(model, *args):
        if model in answers:
            raise answers[model]
        return '{"a": "x"}'

    monkeypatch.setattr(llm, "_PROVIDERS", {"openrouter": call, "gemini": call})
    models, schema = llm.Models(time.monotonic() + 60), llm.obj(a=llm.STR)
    with progress.of("T1"):
        progress.question("checking", facts=25)
        assert models.ask("CHEAP_MODELS", "s", "u", schema)[1] == "gemini:good-3"  # it goes on instead of failing
        models.ask("CHEAP_MODELS", "s", "u", schema)  # nobody said what this one is for
    models.ask("CHEAP_MODELS", "s", "u", schema)
    assert [step for step in steps if step[1] == "checking"] == [("T1", "checking", {"facts": 25, "model": name}) for name in ("Busy 1", "Refused 2", "Good 3")]
    assert [step for step in steps if step[1] == "model_busy"] == [("T1", "model_busy", {"model": "Busy 1", "next": "Refused 2"}), ("T1", "model_busy", {"model": "Busy 1", "next": "Good 3"})]

