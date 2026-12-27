import os
import socket
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

# Fake credentials, set before any AWS client exists, so tests can never reach a real account.
os.environ.pop("AWS_PROFILE", None)
os.environ.update(
    AWS_ACCESS_KEY_ID="testing",
    AWS_SECRET_ACCESS_KEY="testing",
    AWS_SESSION_TOKEN="testing",
    AWS_DEFAULT_REGION="us-east-1",
    AWS_REGION="us-east-1",
    AWS_CONFIG_FILE="/dev/null",
    AWS_SHARED_CREDENTIALS_FILE="/dev/null",
    AWS_EC2_METADATA_DISABLED="true",
    TABLE_NAME="test-table",
    BUCKET_NAME="test-bucket",
    WORKER_FUNCTION_NAME="test-worker",
)


_OWNERS = str(Path(__file__).resolve().parent.parent / ".local")
_CHANGES = {"os.mkdir", "os.chmod", "os.remove", "os.rename", "os.rmdir", "os.truncate", "os.link", "os.symlink", "shutil.rmtree"}


def _not_the_owners_data(event, given):
    """The owner may be using .local/ right now. No test may write there."""
    if event == "open":
        path, mode, flags = given
        writes = flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT) if isinstance(flags, int) else set(mode or "") & set("wax+")
    elif event in _CHANGES:
        path, writes = given[0], True
    else:
        return
    if writes and isinstance(path, (str, os.PathLike)) and (os.path.abspath(path) + os.sep).startswith(_OWNERS + os.sep):
        raise AssertionError("A test tried to change .local/")


sys.addaudithook(_not_the_owners_data)
_connect, _look_up = socket.socket.connect, socket.getaddrinfo


def _only_this_computer(host):
    host = host.decode() if isinstance(host, bytes) else host
    if host not in (None, "", "localhost", "::1") and not str(host).startswith("127."):
        raise AssertionError(f"A test tried to reach {host}")


def _guarded_connect(self, address):
    if self.family in (socket.AF_INET, socket.AF_INET6):
        _only_this_computer(address[0])
    return _connect(self, address)


def _guarded_look_up(host, *args, **more):
    try:
        socket.inet_aton(host)  # a number needs no question to a name server
    except (OSError, TypeError):
        _only_this_computer(host)
    return _look_up(host, *args, **more)


# For the whole run, and also for threads that outlive their test. Nothing here may reach another computer.
socket.socket.connect, socket.getaddrinfo = _guarded_connect, _guarded_look_up


@pytest.fixture(autouse=True)
def never_the_real_buffer():
    """No test can reach Buffer. test_buffer.py puts a stand-in on this computer in its place."""
    from poster import buffer

    with pytest.MonkeyPatch.context() as patch:  # its own, so that it does not change when others are undone
        patch.setattr(buffer, "API_URL", "http://127.0.0.1:9/")
        patch.setattr(buffer, "UPLOAD_URL", "http://127.0.0.1:9/uploads")
        yield


@pytest.fixture
def aws():
    """In-memory DynamoDB table, S3 bucket and SSM (moto)."""
    from moto import mock_aws

    import boto3

    from poster import config, store

    def reset():
        store._table.cache_clear()
        store._s3.cache_clear()
        config._ssm.cache_clear()
        config.clear_cache()

    with mock_aws():
        reset()
        boto3.client("dynamodb").create_table(
            TableName="test-table",
            KeySchema=[
                {"AttributeName": "pk", "KeyType": "HASH"},
                {"AttributeName": "sk", "KeyType": "RANGE"},
            ],
            AttributeDefinitions=[
                {"AttributeName": "pk", "AttributeType": "S"},
                {"AttributeName": "sk", "AttributeType": "S"},
            ],
            BillingMode="PROVISIONED",
            ProvisionedThroughput={"ReadCapacityUnits": 5, "WriteCapacityUnits": 5},
        )
        boto3.client("s3").create_bucket(Bucket="test-bucket")
        yield
        reset()


@pytest.fixture
def login_secrets(monkeypatch):
    """A cheap passphrase hash, so tests stay fast. The passphrase is "open sesame"."""
    from poster import auth

    monkeypatch.setattr(auth, "_N", 16)
    monkeypatch.setenv("SECRET_PAGE_PASSPHRASE_HASH", auth.hash_passphrase("open sesame"))
    monkeypatch.setenv("SECRET_SESSION_SECRET", "test session secret")
