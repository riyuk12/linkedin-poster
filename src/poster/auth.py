"""Login for one user: scrypt passphrase hash, signed session cookie, throttled attempts."""

import base64
import hashlib
import hmac
import ipaddress
import secrets
import time

from . import config, store

COOKIE = "__Host-poster"
KNOWN_COOKIE = "__Host-poster-known"  # marks a browser that has signed in before; it is not a session
SESSION_SECONDS = 14 * 86400
KNOWN_SECONDS = 365 * 86400
WINDOW_SECONDS = 15 * 60
MAX_ATTEMPTS = 8  # per address, or per known browser
MAX_ATTEMPTS_TOTAL = 1000  # all unknown browsers together; far too few to guess a passphrase
MAX_PASSPHRASE_BYTES = 1024

_N, _R, _P = 2**15, 8, 1  # about 32 MB, well inside the 256 MB function


class TooManyAttempts(Exception):
    pass


def _b64(data):
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _unb64(text):
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _scrypt(passphrase, salt, n, r, p):
    return hashlib.scrypt(
        passphrase.encode(), salt=salt, n=n, r=r, p=p, dklen=32, maxmem=256 * n * r
    )


def hash_passphrase(passphrase):
    """The string to store as `page_passphrase_hash`."""
    salt = secrets.token_bytes(16)
    digest = _scrypt(passphrase, salt, _N, _R, _P)
    return f"scrypt${_N}${_R}${_P}${_b64(salt)}${_b64(digest)}"


def verify_passphrase(passphrase, stored):
    if len(passphrase.encode()) > MAX_PASSPHRASE_BYTES:
        return False
    try:
        scheme, n, r, p, salt, digest = stored.split("$")
        if scheme != "scrypt":
            raise ValueError
        params = (_unb64(salt), int(n), int(r), int(p))
        expected = _unb64(digest)
    except ValueError:
        raise RuntimeError("page_passphrase_hash is not in the format hash_passphrase.py prints")
    return hmac.compare_digest(_scrypt(passphrase, *params), expected)


def _sign(name, payload):
    # The passphrase hash is part of the key, so changing the passphrase ends every session.
    key = hashlib.sha256(
        config.secret("session_secret").encode() + b"\0" + config.secret("page_passphrase_hash").encode()
    ).digest()
    return _b64(hmac.new(key, f"{name}={payload}".encode(), hashlib.sha256).digest())


def _network(ip):
    """The address, or its /64 for IPv6, because one connection owns all addresses in a /64."""
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return ip
    if address.version == 6:
        if not address.ipv4_mapped:
            return str(ipaddress.ip_network((address, 64), strict=False))
        address = address.ipv4_mapped
    return str(address)


def login(passphrase, ip, cookies=()):
    """True or False for the passphrase; raises TooManyAttempts when throttled.

    The attempt is counted before the check, so parallel guesses cannot slip past the limit.
    A browser that has signed in before has a counter of its own, so strangers cannot use up
    the attempts of the owner.
    """
    window = int(time.time()) // WINDOW_SECONDS

    def key(who):
        return f"{window}#{hashlib.sha256(who.encode()).hexdigest()[:16]}"

    known = _signed_value(cookies, KNOWN_COOKIE)
    if known:
        limits = ((key("known " + known), MAX_ATTEMPTS),)
    else:
        limits = ((key(_network(ip)), MAX_ATTEMPTS), (f"{window}#all", MAX_ATTEMPTS_TOTAL))
    if any(store.login_failures(key) >= limit for key, limit in limits):
        raise TooManyAttempts
    if any(store.count_login_failure(key, 2 * WINDOW_SECONDS) > limit for key, limit in limits):
        raise TooManyAttempts
    return verify_passphrase(passphrase, config.secret("page_passphrase_hash"))


def session_cookie():
    return _signed_cookie(COOKIE, SESSION_SECONDS)


def known_cookie():
    return _signed_cookie(KNOWN_COOKIE, KNOWN_SECONDS)


def clear_cookie():
    return _cookie(COOKIE, "", 0)


def _signed_cookie(name, seconds):
    payload = f"{int(time.time()) + seconds}.{secrets.token_hex(8)}"
    return _cookie(name, f"{payload}.{_sign(name, payload)}", seconds)


def _cookie(name, value, max_age):
    return f"{name}={value}; Max-Age={max_age}; Path=/; HttpOnly; Secure; SameSite=Strict"


def _signed_value(cookies, wanted):
    """The payload of a valid, unexpired cookie, or None. `cookies` is a list of "name=value"."""
    for cookie in cookies:
        name, _, value = cookie.strip().partition("=")
        if name != wanted:
            continue
        payload, _, signature = value.rpartition(".")
        if not payload or not hmac.compare_digest(_sign(name, payload).encode(), signature.encode()):
            continue
        if int(payload.split(".")[0]) > time.time():
            return payload
    return None


def valid_session(cookies):
    return _signed_value(cookies, COOKIE) is not None
