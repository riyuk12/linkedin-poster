"""Check that `sam build` made packages Lambda can load: arm64, Python 3.13, right contents and not too big.

Run after `sam build`. Only reads files, so it works on an x86 machine.
"""

import re
import sys
from pathlib import Path

BUILD = Path(".aws-sam/build")
AARCH64 = 0xB7
GLIBC = (2, 34)  # what Lambda's Python 3.13 (Amazon Linux 2023) has
MB = 1024 * 1024
# Lambda refuses more than 250 MB. The page's function holds only our own code.
MAX_UNZIPPED = {"WorkerFunction": 250 * MB, "ApiFunction": 5 * MB}
# Files that are easy to lose, because no import statement names them.
REQUIRED = [
    "poster/agent/skills/write-post/patterns.md",
    "poster/slides/worlds/toolbox.py",
    "poster/fonts/kerning.json",
]
PACKAGES = {
    "WorkerFunction": ["PIL/_imaging.*.so", "e2b/__init__.py", "pyqwest/_pyqwest.*.so"],
    "ApiFunction": [],
}


def our_files():
    """Everything in src/poster: code, page, skills, fonts and pictures. All of it must be in both packages."""
    for path in Path("src/poster").rglob("*"):
        if path.is_file() and "__pycache__" not in path.parts and path.name != ".DS_Store":
            yield str(path.relative_to("src"))


def problems(folder):
    for pattern in sorted({*our_files(), *REQUIRED, *PACKAGES[folder.name]}):
        if not any(folder.glob(pattern)):
            yield f"missing {pattern}"
    if folder.name == "ApiFunction" and (extra := {p.name for p in folder.iterdir()} - {"poster"}):
        yield f"should hold only our code, but has {', '.join(sorted(extra))}"
    size = 0
    for path in folder.rglob("*"):
        if not path.is_file():
            continue
        size += path.stat().st_size
        if ".so" not in path.suffixes:
            continue
        name, data = path.relative_to(folder), path.read_bytes()
        if data[:4] != b"\x7fELF" or int.from_bytes(data[18:20], "little") != AARCH64:
            yield f"not a Linux arm64 file: {name}"
        if ".cpython-" in path.name and ".cpython-313-" not in path.name:
            yield f"built for another Python: {name}"
        needs = max(((int(a), int(b)) for a, b in re.findall(rb"GLIBC_(\d+)\.(\d+)", data)), default=(0, 0))
        if needs > GLIBC:
            yield f"needs glibc {needs[0]}.{needs[1]}, newer than Lambda's: {name}"
    if size > MAX_UNZIPPED[folder.name]:
        yield f"too big: {size / MB:.1f} MB unzipped"
    print(f"{folder.name}: {size / MB:.1f} MB unzipped")


def main():
    # GitHub keeps this folder for a day where everybody can download it, so nothing else may be in it.
    extra = {p.name for p in BUILD.iterdir()} - {"template.yaml", *PACKAGES} if BUILD.is_dir() else set()
    found = [f"does not belong in the build: {name}" for name in sorted(extra)]
    for name in PACKAGES:
        folder = BUILD / name
        if not folder.is_dir():
            found.append(f"{name}: not built")
            continue
        found += [f"{name}: {p}" for p in problems(folder)]
    print("\n".join(found) or "Packages look right.")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
