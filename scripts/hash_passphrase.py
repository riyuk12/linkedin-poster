#!/usr/bin/env python3
"""Ask for a passphrase and print its hash for the `page_passphrase_hash` parameter.

The passphrase is never shown, stored or taken from the command line.
Run it with the project's Python 3.13: some system Pythons lack scrypt.
"""

import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from poster import auth  # noqa: E402

MIN_LENGTH = 14


def main():
    # Prompts go to the terminal or stderr, so only the hash reaches stdout.
    passphrase = getpass.getpass("New passphrase: ", stream=sys.stderr)
    if len(passphrase) < MIN_LENGTH:
        sys.exit(f"Use at least {MIN_LENGTH} characters, for example four or five random words.")
    if len(passphrase.encode()) > auth.MAX_PASSPHRASE_BYTES:
        sys.exit("That passphrase is too long.")
    if getpass.getpass("Same again: ", stream=sys.stderr) != passphrase:
        sys.exit("The two did not match. Nothing was printed.")
    print(auth.hash_passphrase(passphrase))


if __name__ == "__main__":
    main()
