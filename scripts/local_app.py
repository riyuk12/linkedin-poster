"""The parts that dev_server.py and run_local.py share: a table in memory and a web server for this computer only.

poster.store and poster.api run unchanged on top of them.
"""

import base64
import copy
import json
import os
import re
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from poster import api, auth, config, store  # noqa: E402

MAX_ROW_BYTES = 400_000  # like DynamoDB
MAX_REQUEST_BYTES = 1_000_000


def private_write(path, text):
    """Replace a file in one step. Only this user can read it."""
    new = path.with_name(path.name + ".new")
    new.unlink(missing_ok=True)
    with os.fdopen(os.open(new, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as file:
        file.write(text)
    new.replace(path)


class Refused(Exception):
    """A condition was not met."""


class Table:
    """As much of a DynamoDB table as store.py uses. With `path`, every change is saved there at once."""

    meta = SimpleNamespace(client=SimpleNamespace(exceptions=SimpleNamespace(ConditionalCheckFailedException=Refused)))

    def __init__(self, path=None):
        self.path, self.lock, self.rows = path, threading.RLock(), {}
        if path and path.exists():
            rows = json.loads(path.read_text(encoding="utf-8"))
            self.rows = {(row["pk"], row["sk"]): row for row in rows if row.get("ttl", time.time() + 1) > time.time()}

    def _save(self, row):
        if not (isinstance(row["pk"], str) and isinstance(row["sk"], str)):
            raise TypeError("A key must be text")
        text = json.dumps(row, ensure_ascii=False, default=_not_taken)
        row = json.loads(text, parse_float=_not_taken)
        if len(text.encode()) > MAX_ROW_BYTES:
            raise ValueError("This row is too large for DynamoDB")
        self.rows[row["pk"], row["sk"]] = row
        if self.path:
            private_write(self.path, json.dumps(list(self.rows.values()), ensure_ascii=False))

    def put_item(self, Item):
        with self.lock:
            self._save(Item)

    def get_item(self, Key, **_):
        with self.lock:
            row = self.rows.get((Key["pk"], Key["sk"]))
            return {"Item": copy.deepcopy(row)} if row else {}

    def query(self, ExpressionAttributeValues, KeyConditionExpression, Limit=None, ScanIndexForward=True,
              ExclusiveStartKey=None, **_):  # fmt: skip
        pk, start = ExpressionAttributeValues[":pk"], ExclusiveStartKey and ExclusiveStartKey["sk"]
        begins = ExpressionAttributeValues[":day"] if "begins_with(sk, :day)" in KeyConditionExpression else ""
        with self.lock:
            found = sorted((sk for p, sk in self.rows if p == pk and sk.startswith(begins)), reverse=not ScanIndexForward)
            if start:
                found = [sk for sk in found if (sk > start) == ScanIndexForward and sk != start]
            page = found[:Limit]
            answer = {"Items": [copy.deepcopy(self.rows[pk, sk]) for sk in page], "Count": len(page)}
        if len(page) < len(found):
            answer["LastEvaluatedKey"] = {"pk": pk, "sk": page[-1]}
        return answer

    def update_item(self, Key, UpdateExpression, ConditionExpression=None, ExpressionAttributeNames=None,
                    ExpressionAttributeValues=None, **_):  # fmt: skip
        names, values = ExpressionAttributeNames or {}, ExpressionAttributeValues or {}
        with self.lock:
            old = self.rows.get((Key["pk"], Key["sk"])) or {}

            def value(word):
                return values[word] if word.startswith(":") else old.get(names.get(word, word))

            if ConditionExpression and not _holds(ConditionExpression, value):
                raise Refused
            new = {**copy.deepcopy(old), **Key}
            for clause, body in re.findall(r"(SET|ADD) (.+?)(?= SET | ADD |$)", UpdateExpression):
                for change in body.split(", "):
                    if clause == "ADD":
                        name, amount = change.split()
                        new[names.get(name, name)] = (value(name) or 0) + value(amount)
                    else:
                        name, _, right = change.partition(" = ")
                        terms = [value(term) for term in right.split(" + ")]
                        new[names.get(name, name)] = terms[0] if len(terms) == 1 else sum(terms)
            self._save(new)
            return {"Attributes": copy.deepcopy(new)}


def _not_taken(value):
    raise TypeError(f"DynamoDB does not take {value!r}"[:200])


def _holds(condition, value):
    def term(text):
        if match := re.fullmatch(r"attribute_not_exists\((\S+)\)", text):
            return value(match[1]) is None
        if match := re.fullmatch(r"attribute_exists\((\S+)\)", text):
            return value(match[1]) is not None
        if match := re.fullmatch(r"(\S+) IN \((.+)\)", text):
            return value(match[1]) in [value(word) for word in match[2].split(", ")]
        left, sign, right = text.split()
        left, right = value(left), value(right)
        return left is not None and {"=": left == right, "<": left < right}[sign]

    return any(all(term(text) for text in part.split(" AND ")) for part in condition.split(" OR "))


def install(table, cookie):
    """Put the table under the real store. Cookies are shared by all ports of this computer, so each program has its own."""

    def no_aws(*_):
        raise RuntimeError("AWS is not used on this computer")

    store._table = lambda: table
    store._s3 = config._ssm = api._lambda_client = no_aws
    store.file_url = lambda key, download_as=None: "/dev-file/" + key + (f"?as={download_as}" if download_as else "")
    auth.COOKIE, auth.KNOWN_COOKIE = cookie, cookie + "-known"  # the real names need HTTPS


class Handler(BaseHTTPRequestHandler):
    """Turns requests into Lambda events for poster.api. `server.read_file(key)` gives (bytes, content type) or None."""

    def _serve(self):
        try:
            self._answer()
        except (BrokenPipeError, ConnectionResetError):  # the browser did not wait
            pass

    def _send(self, status, headers, body):
        self.send_response(status)
        for name, value in headers:
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def _answer(self):
        path, _, query = self.path.partition("?")
        # A web page elsewhere can point its own host name at 127.0.0.1; it must not get through.
        if (self.headers.get("Host") or "").partition(":")[0] not in ("127.0.0.1", "localhost"):
            return self._send(403, [], b"")
        length = int(self.headers.get("Content-Length") or 0)
        if length > MAX_REQUEST_BYTES:
            self.close_connection = True
            return self._send(413, [], b"")
        if path.startswith("/dev-file/"):
            body, content_type = self.server.read_file(path.removeprefix("/dev-file/")) or (b"", "text/plain")
            headers = [("Content-Type", content_type), ("Cache-Control", "private, max-age=3600")]
            if re.fullmatch(r"as=[\w.-]+", query):
                headers.append(("Content-Disposition", f'attachment; filename="{query[3:]}"'))
            return self._send(200 if body else 404, headers, body)
        response = api.handler(
            {
                "rawPath": path,
                "headers": {k.lower(): v for k, v in self.headers.items()},
                "cookies": [c.strip() for c in (self.headers.get("Cookie") or "").split(";") if c.strip()],
                "requestContext": {"http": {"method": self.command, "sourceIp": self.client_address[0]}},
                "body": self.rfile.read(length).decode(errors="replace") if length else None,
                "isBase64Encoded": False,
            },
            None,
        )
        headers = [item for item in response["headers"].items() if item[0] != "Strict-Transport-Security"]
        headers += [("Set-Cookie", cookie.replace("; Secure", "")) for cookie in response.get("cookies", [])]
        body = response["body"].encode()
        self._send(response["statusCode"], headers, base64.b64decode(body) if response.get("isBase64Encoded") else body)

    do_GET = do_POST = do_PUT = do_DELETE = _serve

    def log_message(self, format, *args):
        pass


def open_server(port, read_file):
    """A server that only this computer can reach. Port 0 takes any free one."""
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.read_file = read_file
    return server
