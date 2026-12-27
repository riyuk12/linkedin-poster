import pytest

from poster import auth

pytestmark = pytest.mark.usefixtures("aws", "login_secrets")


def pair(cookie):
    return [cookie.split(";")[0]]


def test_hash_is_salted_and_verifies():
    first, second = auth.hash_passphrase("pässword"), auth.hash_passphrase("pässword")
    assert first != second and first.startswith("scrypt$")
    assert auth.verify_passphrase("pässword", first)
    assert not auth.verify_passphrase("password", first)
    assert not auth.verify_passphrase("x" * 2000, first)


def test_production_cost_works():
    stored = auth.hash_passphrase("x")
    auth_n = 2**15
    digest = auth._scrypt("x", b"salt", auth_n, 8, 1)
    assert len(digest) == 32 and stored


def test_malformed_hash_is_a_setup_error():
    with pytest.raises(RuntimeError):
        auth.verify_passphrase("x", "not-a-hash")


def test_cookie_flags_and_session():
    cookie = auth.session_cookie()
    for part in ("__Host-", "HttpOnly", "Secure", "SameSite=Strict", "Path=/", "Max-Age=1209600"):
        assert part in cookie
    assert auth.valid_session(["other=1", *pair(cookie)])
    assert not auth.valid_session(pair(auth.clear_cookie()))
    assert not auth.valid_session([])


@pytest.mark.parametrize("value", ["", "x", "1.2.3", "99999999999.abc.", "é.é.é", "..."])
def test_forged_cookies(value):
    assert not auth.valid_session([f"{auth.COOKIE}={value}"])


def test_changed_expiry_breaks_the_signature():
    name, value = pair(auth.session_cookie())[0].split("=", 1)
    expiry, rest = value.split(".", 1)
    assert not auth.valid_session([f"{name}={int(expiry) + 1}.{rest}"])


def test_expired_session(monkeypatch):
    cookie = pair(auth.session_cookie())
    now = auth.time.time()
    monkeypatch.setattr(auth.time, "time", lambda: now + auth.SESSION_SECONDS + 1)
    assert not auth.valid_session(cookie)


def test_new_passphrase_or_secret_ends_sessions(monkeypatch):
    cookie = pair(auth.session_cookie())
    monkeypatch.setenv("SECRET_PAGE_PASSPHRASE_HASH", auth.hash_passphrase("other"))
    assert not auth.valid_session(cookie)


def test_throttle_per_address(monkeypatch):
    monkeypatch.setattr(auth.time, "time", lambda: 1_000_000)
    for _ in range(8):
        assert auth.login("wrong", "192.0.2.1") is False
    with pytest.raises(auth.TooManyAttempts):
        auth.login("open sesame", "192.0.2.1")
    assert auth.login("open sesame", "192.0.2.2") is True
    monkeypatch.setattr(auth.time, "time", lambda: 1_000_000 + auth.WINDOW_SECONDS)
    assert auth.login("open sesame", "192.0.2.1") is True


def test_throttle_total(monkeypatch):
    monkeypatch.setattr(auth.time, "time", lambda: 1_000_000)
    monkeypatch.setattr(auth, "MAX_ATTEMPTS_TOTAL", 3)
    for n in range(3):
        auth.login("wrong", f"192.0.2.{n}")
    with pytest.raises(auth.TooManyAttempts):
        auth.login("open sesame", "192.0.2.9")


def test_one_ipv6_connection_cannot_lock_out_others(monkeypatch):
    monkeypatch.setattr(auth.time, "time", lambda: 1_000_000)
    refused = 0
    for n in range(60):  # every address is new, but all are in one /64
        try:
            auth.login("wrong", f"2001:db8:1:1::{n:x}")
        except auth.TooManyAttempts:
            refused += 1
    assert refused == 52
    assert auth.login("open sesame", "2001:db8:1:2::1") is True
    assert auth.login("open sesame", "192.0.2.1") is True


def test_ipv4_written_as_ipv6_is_the_same_address(monkeypatch):
    monkeypatch.setattr(auth.time, "time", lambda: 1_000_000)
    for _ in range(8):
        auth.login("wrong", "::ffff:192.0.2.1")
    with pytest.raises(auth.TooManyAttempts):
        auth.login("open sesame", "192.0.2.1")
    assert auth.login("open sesame", "::ffff:192.0.2.2") is True


def test_known_browser_gets_in_while_strangers_use_up_every_limit(monkeypatch):
    known = pair(auth.known_cookie())
    monkeypatch.setattr(auth.time, "time", lambda: 1_000_000)
    monkeypatch.setattr(auth, "MAX_ATTEMPTS_TOTAL", 3)
    for _ in range(3):
        auth.login("wrong", "192.0.2.1")
    with pytest.raises(auth.TooManyAttempts):
        auth.login("open sesame", "192.0.2.9")
    assert auth.login("open sesame", "192.0.2.1", known) is True
    for _ in range(7):  # it still has a limit of its own
        auth.login("wrong", "192.0.2.1", known)
    with pytest.raises(auth.TooManyAttempts):
        auth.login("open sesame", "192.0.2.1", known)


def test_known_cookie_is_not_a_session_and_cannot_be_forged(monkeypatch):
    known, session = auth.known_cookie(), auth.session_cookie()
    value = pair(known)[0].split("=", 1)[1]
    assert not auth.valid_session(pair(known))
    assert not auth.valid_session([f"{auth.COOKIE}={value}"])
    stolen = pair(session)[0].split("=", 1)[1]
    assert auth._signed_value([f"{auth.KNOWN_COOKIE}={stolen}"], auth.KNOWN_COOKIE) is None
    assert "HttpOnly" in known and "Secure" in known and "SameSite=Strict" in known


def test_a_changed_passphrase_ends_sessions_in_a_running_process(aws, monkeypatch):
    import time

    import boto3

    monkeypatch.setattr(auth, "_N", 16)
    monkeypatch.delenv("SECRET_PAGE_PASSPHRASE_HASH", raising=False)
    monkeypatch.delenv("SECRET_SESSION_SECRET", raising=False)
    ssm = boto3.client("ssm")

    def put(name, value):
        ssm.put_parameter(Name="/linkedin-poster/" + name, Value=value, Type="SecureString", Overwrite=True)

    put("session_secret", "s")
    put("page_passphrase_hash", auth.hash_passphrase("old words"))
    cookie = auth.session_cookie().split(";")[0]
    assert auth.valid_session([cookie]) and auth.login("old words", "192.0.2.7")
    put("page_passphrase_hash", auth.hash_passphrase("new words"))
    now = time.monotonic()
    monkeypatch.setattr(time, "monotonic", lambda: now + 301)
    assert not auth.valid_session([cookie])
    assert not auth.login("old words", "192.0.2.7") and auth.login("new words", "192.0.2.7")
