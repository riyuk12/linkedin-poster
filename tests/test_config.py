import time

import boto3
import pytest

from poster import config


def test_env_treats_empty_as_missing(monkeypatch):
    monkeypatch.setenv("SOME_SETTING", "")
    assert config.env("SOME_SETTING", "fallback") == "fallback"
    monkeypatch.setenv("SOME_SETTING", "x")
    assert config.env("SOME_SETTING", "fallback") == "x"


def test_secret_comes_from_ssm_and_is_cached(aws):
    ssm = boto3.client("ssm")
    ssm.put_parameter(Name="/linkedin-poster/demo_key", Value="one\n", Type="SecureString")
    assert config.secret("demo_key") == "one"
    ssm.put_parameter(Name="/linkedin-poster/demo_key", Value="two", Type="SecureString", Overwrite=True)
    assert config.secret("demo_key") == "one"


def test_a_changed_secret_counts_after_five_minutes(aws, monkeypatch):
    ssm = boto3.client("ssm")
    ssm.put_parameter(Name="/linkedin-poster/demo_key", Value="one", Type="SecureString")
    now = time.monotonic()
    monkeypatch.setattr(time, "monotonic", lambda: now)
    config.secret("demo_key")
    ssm.put_parameter(Name="/linkedin-poster/demo_key", Value="two", Type="SecureString", Overwrite=True)
    now += 299
    assert config.secret("demo_key") == "one"
    now += 2
    assert config.secret("demo_key") == "two"


def test_local_variable_wins(monkeypatch):
    monkeypatch.setenv("SECRET_DEMO_KEY", "local")
    assert config.secret("demo_key") == "local"


def test_missing_secret_raises(aws):
    with pytest.raises(Exception, match="ParameterNotFound"):
        config.secret("nope")
