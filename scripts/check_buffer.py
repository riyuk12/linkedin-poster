"""Shows which Buffer account and LinkedIn channels a key reaches. It uploads nothing and posts nothing.

    python scripts/check_buffer.py

It asks for the personal Buffer key without showing it, or takes it from SECRET_BUFFER_API_KEY, and only reads:
the account name and its channels. The channel id it prints is not a secret; it is the value for buffer_channel_id on AWS.
"""

import getpass
import os
import re
import sys
import warnings
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from poster import buffer, config  # noqa: E402


def main(ask=getpass.getpass):
    key = os.environ.get("SECRET_BUFFER_API_KEY") or ask("Buffer API key (nothing is shown): ").strip()
    if not re.fullmatch(r"[!-~]+", key):
        print("That does not look like a key.")
        return 1
    config.secret = {"buffer_api_key": key}.__getitem__
    try:
        account = buffer.account()
    except buffer.Refused as error:
        print(f"FAIL  {error}")
        return 1
    print(f"PASS  The key works. Account: {account['name'] or 'without a name'}")
    found = [channel for channel in account["channels"] if channel["linkedin"]]
    for channel in found:
        print(f"{'FAIL' if channel['problem'] else 'PASS'}  LinkedIn channel: {channel['name']}"
              + (f". {channel['problem']}" if channel["problem"] else f"\n      buffer_channel_id: {channel['id']}"))  # fmt: skip
    if not found:
        print("FAIL  No LinkedIn channel. Connect your own profile in Buffer.")
    print("Nothing was uploaded or posted. Whether the key may upload and post shows only with your first post.")
    return 0 if any(not channel["problem"] for channel in found) else 1


if __name__ == "__main__":
    warnings.simplefilter("error", getpass.GetPassWarning)  # rather stop than show the key
    sys.exit(main())
