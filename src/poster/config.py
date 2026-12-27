"""Environment variables and secrets."""

import os
import time
from functools import lru_cache


def env(name, default=None):
    """Value of an environment variable; an empty value counts as missing."""
    return os.environ.get(name) or default


@lru_cache(maxsize=1)
def _ssm():
    import boto3

    return boto3.client("ssm")


SECRET_SECONDS = 5 * 60
_cache = {}  # name -> (value, when to read it again)


def secret(name):
    """A secret by short name, e.g. secret("session_secret").

    For local runs the environment variable SECRET_<NAME> wins over SSM. Values are cached for
    five minutes, so a changed parameter counts soon, also in a process that stays alive.
    """
    local = os.environ.get("SECRET_" + name.upper())
    if local:
        return local
    value, until = _cache.get(name, ("", 0))
    if not value or time.monotonic() >= until:
        path = env("PARAM_PREFIX", "/linkedin-poster/") + name
        value = _ssm().get_parameter(Name=path, WithDecryption=True)["Parameter"]["Value"].strip()
        _cache[name] = value, time.monotonic() + SECRET_SECONDS
    return value


def clear_cache():
    """Forget cached secrets (used by tests)."""
    _cache.clear()
