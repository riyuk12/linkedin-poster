"""Language models: one JSON answer from an ordered list of models, falling through on any failure.

Request shapes checked 2026-12-24 against
https://openrouter.ai/docs/api/api-reference/chat/send-chat-completion-request.md and
https://ai.google.dev/api/generate-content
"""

import http.client
import json
import re
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import Future

from . import config, progress

DEFAULT_MODELS = {
    "DRAFT_MODELS": "openrouter:z-ai/glm-5.3:free,gemini:gemini-helium,gemini:gemini-3.8-flash",
    "CHEAP_MODELS": "gemini:gemini-3.5-flash-lite,gemini:gemini-3.1-flash-lite,openrouter:z-ai/glm-5.3:free",
}
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{}:generateContent"
MAX_OUTPUT_TOKENS = 32000  # includes hidden reasoning, so it must be far above the answer length
MAX_RESPONSE_BYTES = 5_000_000
CALL_SECONDS = 170
RETRY_PAUSE = 20
_RETRYABLE = {408, 409, 425, 429}


class PosterError(Exception):
    """A failure whose message is short, readable and safe to show on the page."""


class HttpError(Exception):
    """A failed request. The message never contains the response body or a key."""

    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


def post_json(url, headers, body, timeout):
    """POST JSON and return the decoded JSON. `timeout` limits the whole call.

    Socket timeouts restart at every step (name lookup, connect, each read), so together they can take
    much longer. The call therefore runs in its own thread, and we stop waiting for it at the limit.
    """
    result = Future()

    def run():
        try:
            result.set_result(_post_json(url, headers, body, timeout))
        except BaseException as error:
            result.set_exception(error)

    threading.Thread(target=run, daemon=True).start()
    try:
        return result.result(timeout)
    except TimeoutError:
        raise HttpError("timed out") from None


def _post_json(url, headers, body, timeout):
    end = time.monotonic() + timeout
    request = urllib.request.Request(
        url,
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            chunks, size = [], 0
            # Some servers send keep-alive blanks while a model thinks, so read against a deadline.
            while chunk := response.read1(65536):
                chunks.append(chunk)
                size += len(chunk)
                if time.monotonic() > end:
                    raise HttpError("timed out")
                if size > MAX_RESPONSE_BYTES:
                    raise HttpError("response too large")
        return json.loads(b"".join(chunks))
    except urllib.error.HTTPError as error:
        error.close()
        raise HttpError(f"HTTP {error.code}", error.code) from None
    except TimeoutError:
        raise HttpError("timed out") from None
    except urllib.error.URLError as error:
        timed_out = isinstance(error.reason, TimeoutError)
        raise HttpError("timed out" if timed_out else "connection failed") from None
    except ValueError:
        raise HttpError("response was not JSON") from None
    except (OSError, http.client.HTTPException):
        raise HttpError("connection failed") from None


def _openrouter(model, system, user, schema, effort, timeout):
    data = post_json(
        OPENROUTER_URL,
        {"Authorization": "Bearer " + config.secret("openrouter_api_key")},
        {
            "model": model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "max_tokens": MAX_OUTPUT_TOKENS,
            "reasoning": {"effort": effort},
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": "answer", "strict": True, "schema": schema},
            },
        },
        timeout,
    )
    # OpenRouter can report a provider failure inside an HTTP 200.
    error = data.get("error") or (data.get("choices") or [{}])[0].get("error")
    if error:
        code = error.get("code") if isinstance(error, dict) else None
        raise HttpError(f"provider error {code or ''}".strip(), code if isinstance(code, int) else None)
    choice = data["choices"][0]
    if choice.get("finish_reason") not in ("stop", None):
        raise HttpError(f"stopped early ({choice['finish_reason']})")
    return choice["message"]["content"]


def _gemini(model, system, user, schema, effort, timeout):
    # Sampling settings are deprecated for these models and each has a sensible thinking default.
    data = post_json(
        GEMINI_URL.format(model),
        {"x-goog-api-key": config.secret("gemini_api_key")},
        {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": {
                "maxOutputTokens": MAX_OUTPUT_TOKENS,
                "responseMimeType": "application/json",
                "responseJsonSchema": schema,
            },
        },
        timeout,
    )
    if not data.get("candidates"):
        raise HttpError("no answer (blocked)")
    candidate = data["candidates"][0]
    if candidate.get("finishReason") not in ("STOP", None):
        raise HttpError(f"stopped early ({candidate['finishReason']})")
    parts = candidate["content"]["parts"]
    return "".join(p.get("text", "") for p in parts if not p.get("thought"))


_PROVIDERS = {"openrouter": _openrouter, "gemini": _gemini}


def parse_json(text):
    """The JSON object in a model answer, tolerating code fences and text around it."""
    start = (text or "").find("{")
    if start < 0:
        raise ValueError("no JSON object")
    value, _ = json.JSONDecoder().raw_decode(text[start:])
    return value


def check_schema(value, schema, path="answer"):
    """Raise ValueError unless value fits. Supports only the schema keywords this project uses."""
    kind = schema["type"]
    types = {"object": dict, "array": list, "string": str, "integer": int}
    if not isinstance(value, types[kind]) or (kind == "integer" and isinstance(value, bool)):
        raise ValueError(f"{path} is not {kind}")
    if "enum" in schema and value not in schema["enum"]:
        raise ValueError(f"{path} is not an allowed value")
    if kind == "object":
        for key, sub in schema["properties"].items():
            if key not in value:
                raise ValueError(f"{path}.{key} is missing")
            check_schema(value[key], sub, f"{path}.{key}")
    if kind == "array":
        for i, item in enumerate(value):
            check_schema(item, schema["items"], f"{path}[{i}]")


def obj(**properties):
    """Schema for an object whose properties are all required."""
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


def arr(items):
    return {"type": "array", "items": items}


STR = {"type": "string"}
INT = {"type": "integer"}


def model_list(setting):
    """[(provider, model), ...]; the provider ends at the FIRST colon, as model ids contain colons."""
    names = config.env(setting, DEFAULT_MODELS[setting])
    pairs = [name.strip().partition(":") for name in names.split(",") if name.strip()]
    return [(provider, model) for provider, _, model in pairs]


_NAMES = {"glm": "GLM", "gpt": "GPT", "flash_lite": "Flash-Lite", "deepseek": "DeepSeek", "minimax": "MiniMax"}


def readable(model):
    """A name for the page: "openrouter:z-ai/glm-5.3:free" is GLM 5.3, "claude-sonnet-5-6" is Sonnet 5.6."""
    name = (model.partition(":")[2] or model).split("/")[-1].partition(":")[0].removeprefix("claude-")
    words = name.replace("flash-lite", "flash_lite").split("-")
    shown = " ".join(_NAMES.get(word, word[:1].upper() + word[1:]) for word in words)
    return re.sub(r"\b(\d+) (?=\d+\b)", r"\1.", shown)[:80]


class Models:
    """The models for one worker run. A model that times out or is refused is not tried again."""

    def __init__(self, deadline):
        self.deadline = deadline  # a time.monotonic() value
        self._skip = set()

    def time_left(self):
        return self.deadline - time.monotonic()

    def ask(self, setting, system, user, schema, validate=None):
        """Return (answer dict, "provider:model") from the first model that gives a valid answer.

        `validate(answer)` may raise ValueError to reject an answer, which moves on to the next model. What the question
        is for, as progress.question() said, is shown on the page with the model that is asked.
        """
        try:
            return self._ask(setting, system, user, schema, validate)
        finally:
            progress.answered()

    def _ask(self, setting, system, user, schema, validate):
        system += "\n\nAnswer with one JSON object that fits this JSON Schema, and nothing else:\n"
        system += json.dumps(schema, separators=(",", ":"))
        effort = "high" if setting == "DRAFT_MODELS" else "low"
        failures = {}
        for attempt in range(2):
            if attempt:
                if self.time_left() < RETRY_PAUSE + 30:
                    break
                time.sleep(RETRY_PAUSE)
            retry = False
            names = [f"{provider}:{model}" for provider, model in model_list(setting)]
            for number, (provider, model) in enumerate(model_list(setting), 1):
                name = names[number - 1]
                if name in self._skip:
                    failures.setdefault(name, "failed earlier in this run")
                    continue
                timeout = min(CALL_SECONDS, self.time_left())
                if timeout < 10:
                    raise PosterError("Ran out of time waiting for the AI models. Try again.")
                progress.asking(readable(name))
                try:
                    call = _PROVIDERS[provider]
                    answer = parse_json(call(model, system, user, schema, effort, timeout))
                    check_schema(answer, schema)
                    if validate:
                        validate(answer)
                    return answer, name
                except HttpError as error:
                    failures[name] = str(error)
                    status = error.status
                    if str(error) == "timed out" or (
                        status and 400 <= status < 500 and status not in _RETRYABLE
                    ):
                        self._skip.add(name)
                    else:
                        retry = True
                    if not status or status in _RETRYABLE or status >= 500:
                        others = [other for other in names[number:] if other not in self._skip]
                        progress.step("model_busy", model=readable(name), next=readable(others[0]) if others else "")
                except (ValueError, KeyError, TypeError, IndexError, AttributeError) as error:
                    known = provider in _PROVIDERS
                    failures[name] = "invalid answer" if known else "unknown provider"
                    retry = retry or known
                    why = str(error)[:200] if isinstance(error, ValueError) else type(error).__name__
                    print(f"model {name}: {failures[name]}: {why}")
                except Exception as error:  # the API key could not be read
                    failures[name] = "API key not available"
                    self._skip.add(name)
                    print(f"model {name}: {type(error).__name__}")
                print(f"model {name} failed: {failures[name]}")
            if not retry:
                break
        detail = "; ".join(f"{name}: {why}" for name, why in failures.items())
        raise PosterError(f"No AI model gave a usable answer ({detail or 'none configured'}).")
