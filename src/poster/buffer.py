"""Buffer client: publishes one approved post as a LinkedIn document (PDF) post, and reads its state back.

Docs (checked 2026-12-27): developers.buffer.com guides hosting-media, posts-and-scheduling,
error-handling and authentication, and the reference of createPost, post, channel and channels.
The key needs the scopes posts:read, posts:write, account:read and assets:write. createPost has no
protection against sending twice, so it is sent once and never repeated here. Only api.py uses this module.
"""

import base64
import json
import logging
import socket
import urllib.error
import urllib.request

from . import config

log = logging.getLogger(__name__)

API_URL = "https://api.buffer.com"
UPLOAD_URL = "https://uploads.buffer.com/uploads"
READ_SECONDS, SEND_SECONDS = 8, 20  # reading the channel, the upload and the post fit into the 60 s function

_CHANNEL = "id name displayName service type organizationId isDisconnected isLocked externalLink"
_GET_CHANNEL = f"query Channel($id: ChannelId!) {{ channel(input: {{id: $id}}) {{ {_CHANNEL} }} }}"
_GET_ACCOUNT = "query Account { account { name organizations { id name } } }"
_GET_CHANNELS = f"query Channels($org: OrganizationId!) {{ channels(input: {{organizationId: $org}}) {{ {_CHANNEL} }} }}"
_POST = "id status sentAt externalLink error { message }"
_GET_POST = f"query Post($id: PostId!) {{ post(input: {{id: $id}}) {{ {_POST} }} }}"
_CREATE_POST = f"""
mutation CreatePost($input: CreatePostInput!) {{
  createPost(input: $input) {{
    __typename
    ... on PostActionSuccess {{ post {{ {_POST} }} }}
    ... on MutationError {{ message }}
  }}
}}
"""

# Typed results and error codes that mean Buffer did not save the post. Everything else
# (UnexpectedError, RestProxyError, new types, 5xx, timeouts) may have saved it.
_REFUSED_TYPES = {"InvalidInputError", "LimitReachedError", "NotFoundError", "UnauthorizedError"}
_REFUSED_CODES = {
    "UNAUTHORIZED", "FORBIDDEN", "NOT_FOUND", "RATE_LIMIT_EXCEEDED", "BAD_USER_INPUT",
    "GRAPHQL_VALIDATION_FAILED", "GRAPHQL_PARSE_FAILED",
}  # fmt: skip


class NotConnected(Exception):
    """No key or no channel is set."""


class Refused(Exception):
    """Nothing was posted, for sure. The message is safe to show."""


class Unclear(Exception):
    """The post may or may not exist. Never repeat it automatically."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # following one could send the key to another host


_opener = urllib.request.build_opener(_NoRedirect)


# --- requests ---


def _setting(name):
    try:
        value = config.secret(name)
    except Exception as error:
        log.warning("cannot read %s: %s", name, type(error).__name__)
        value = ""
    if not value:
        raise NotConnected("LinkedIn is not connected yet.")
    return value


def _send(url, headers, body, seconds):
    """Send a POST; returns (status, JSON object) for any HTTP answer, raises OSError and the like otherwise."""
    headers = {"Authorization": "Bearer " + _setting("buffer_api_key"), "User-Agent": "linkedin-poster/1.0", **headers}
    request = urllib.request.Request(url, data=body, method="POST", headers=headers)
    try:
        with _opener.open(request, timeout=seconds) as response:
            status, raw = response.status, response.read()
    except urllib.error.HTTPError as error:
        with error:
            status, raw = error.code, error.read()
    try:
        data = json.loads(raw)
    except ValueError:
        data = {}
    return status, data if isinstance(data, dict) else {}


def _graphql(query, variables, seconds):
    body = json.dumps({"query": query, "variables": variables}).encode()
    return _send(API_URL, {"Content-Type": "application/json"}, body, seconds)


def _said(message):
    """Buffer's own words, short and without the key, should they ever repeat it."""
    return " ".join(str(message or "").split()).replace(_setting("buffer_api_key"), "(key)")[:300]


def _errors(answer):
    """(error codes, first message) of the `errors` list."""
    errors = [e for e in answer.get("errors") or [] if isinstance(e, dict)]
    codes = {(e.get("extensions") or {}).get("code") for e in errors}
    return codes, _said(errors[0].get("message")) if errors else ""


def _reason(status, codes=()):
    if status == 401 or "UNAUTHORIZED" in codes:
        return "the API key is wrong or has expired. Make a new one in Buffer (Settings, API) and enter it here"
    if status == 403 or "FORBIDDEN" in codes:
        return "the API key lacks a permission. Make a new one in Buffer with posts:read, posts:write, account:read and assets:write"
    if status == 429 or "RATE_LIMIT_EXCEEDED" in codes:
        return "too many requests, try again later"
    return {413: "the file is too large", 415: "the file type is not supported", 422: "the file could not be read"}.get(
        status, f"HTTP {status}"
    )


def _read(query, variables, field):
    """One answer of a reading request, or Refused with the reason."""
    try:
        status, answer = _graphql(query, variables, READ_SECONDS)
    except NotConnected:
        raise
    except Exception as error:
        log.warning("Buffer could not be read: %s", type(error).__name__)
        raise Refused("Buffer could not be reached.") from None
    data = answer.get("data")
    found = data.get(field) if isinstance(data, dict) else None
    if found is None:
        codes, message = _errors(answer)
        log.warning("Buffer did not answer %s: HTTP %s, codes %s", field, status, codes)
        known = codes & {"UNAUTHORIZED", "FORBIDDEN", "RATE_LIMIT_EXCEEDED"} or status != 200
        raise Refused(f"Buffer did not answer: {_reason(status, codes) if known else message or 'no data'}.")
    return found


# --- the account ---


def _show_channel(channel):
    """`problem` says in one sentence why nothing can be posted there, or is ""."""
    name, problem = channel.get("displayName") or channel.get("name") or "", ""
    if channel.get("service") != "linkedin":
        problem = "The chosen Buffer channel is not a LinkedIn channel."
    elif channel.get("type") != "profile":
        problem = "The chosen Buffer channel is a company page, not your personal profile."
    elif channel.get("isDisconnected"):
        problem = "Buffer lost its connection to LinkedIn. Open Buffer and refresh the channel there."
    elif channel.get("isLocked"):
        problem = "This channel is locked in Buffer. Open Buffer to unlock it."
    return {
        "id": channel["id"], "name": str(name)[:200], "link": channel.get("externalLink") or "",
        "linkedin": channel.get("service") == "linkedin", "organization": channel["organizationId"], "problem": problem,
    }  # fmt: skip


def account():
    """{"name", "channels"}: the account of the key, and every channel in its organizations."""
    found = _read(_GET_ACCOUNT, {}, "account")
    channels = [
        channel
        for organization in found.get("organizations") or []
        for channel in _read(_GET_CHANNELS, {"org": organization["id"]}, "channels")
    ]
    return {"name": found.get("name") or "", "channels": [_show_channel(channel) for channel in channels]}


def channel():
    """The chosen channel, as in account()."""
    _setting("buffer_api_key")
    return _show_channel(_read(_GET_CHANNEL, {"id": _setting("buffer_channel_id")}, "channel"))


# --- posting ---


def upload(pdf, name, organization):
    """Give the PDF to Buffer and return its id there. No post exists yet, so every failure is a definite no."""

    def b64(text):
        return base64.b64encode(text.encode()).decode()

    headers = {
        "Tus-Resumable": "1.0.0",
        "Content-Type": "application/offset+octet-stream",
        "Upload-Metadata": f"filename {b64(name)},organizationId {b64(organization)}",
        "Upload-Length": str(len(pdf)),
    }
    try:
        status, asset = _send(UPLOAD_URL, headers, pdf, SEND_SECONDS)
    except NotConnected:
        raise
    except Exception as error:
        log.warning("Buffer upload failed: %s", type(error).__name__)
        raise Refused("The slides could not be sent to Buffer.") from None
    if status not in (200, 201) or not asset.get("id"):
        log.warning("Buffer upload answered HTTP %s", status)
        raise Refused(f"Buffer did not take the slides: {_reason(status)}.")
    if asset.get("status", "ready") != "ready" or asset.get("type", "document") != "document":
        raise Refused("Buffer could not read the slides.")
    return asset["id"]


def publish(channel_id, text, asset_id, title):
    """Post now, once. Returns the state of the new post, as look() does; raises Refused or Unclear."""
    post = {
        "channelId": channel_id, "text": text, "schedulingType": "automatic", "mode": "shareNow",
        "assets": [{"document": {"id": asset_id, "title": title}}],
    }  # fmt: skip
    try:
        status, answer = _graphql(_CREATE_POST, {"input": post}, SEND_SECONDS)
    except NotConnected:
        raise
    except Exception as error:
        log.warning("Buffer createPost failed: %s", type(error).__name__)
        if isinstance(getattr(error, "reason", error), (socket.gaierror, ConnectionRefusedError)):
            raise Refused("Buffer could not be reached.") from None
        raise Unclear("Buffer did not answer in time.") from None
    return _read_result(status, answer)


def _read_result(status, answer):
    data = answer.get("data")
    result = (data.get("createPost") if isinstance(data, dict) else None) or {}
    if (result.get("post") or {}).get("id"):
        return _show_post(result["post"])
    kind, message = result.get("__typename"), _said(result.get("message"))
    if kind in _REFUSED_TYPES:
        raise Refused(f"Buffer refused the post: {message or kind}")
    codes, first = _errors(answer)
    if not kind and codes and codes <= _REFUSED_CODES:
        raise Refused(f"Buffer refused the post: {first or codes.pop()}")
    if not kind and not codes and 400 <= status < 500 and status != 408:
        raise Refused(f"Buffer refused the post: {_reason(status)}.")
    log.warning("Buffer createPost unclear: HTTP %s, type %s, codes %s", status, kind, codes)
    raise Unclear("Buffer gave an unclear answer.")


def _show_post(post):
    error = post.get("error") if isinstance(post.get("error"), dict) else {}
    return {
        "id": post["id"], "state": post.get("status") or "", "link": post.get("externalLink") or "",
        "sent_at": post.get("sentAt") or "", "error": _said(error.get("message")),
    }  # fmt: skip


def look(post_id):
    """{"id", "state", "link", "sent_at", "error"}. `state` is Buffer's: "sent" means it is on LinkedIn,
    "error" means LinkedIn did not take it, anything else means not yet."""
    return _show_post(_read(_GET_POST, {"id": post_id}, "post"))
