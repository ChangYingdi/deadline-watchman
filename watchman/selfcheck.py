"""Zero-credential self-check.

Lists environment variable *names* that look credential-shaped (never
values) and scans the source tree for secret-shaped strings. The
scanner file itself is excluded because it contains the patterns.
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
CRED_NAME = re.compile(r"(KEY|TOKEN|SECRET|PASSWORD|CREDENTIAL)", re.I)
PATTERNS = [
    re.compile(p) for p in (
        r"s" + r"k-[A-Za-z0-9]{16,}",
        r"gh" + r"p_[A-Za-z0-9]{16,}",
        r"AK" + r"IA[0-9A-Z]{16}",
        r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
        r"(?i)bearer\s+[A-Za-z0-9._-]{16,}",
    )
]
SKIP_DIRS = {".git", "__pycache__", "tests"}
SKIP_FILES = {"selfcheck.py", "state.json"}


def scan_tree(root=BASE):
    root = Path(root)
    if not root.is_dir():
        # A missing root must never report "clean".
        raise FileNotFoundError(f"scan root does not exist: {root}")
    hits = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.name in SKIP_FILES:
            continue
        # Only directory components *inside* the root count: a root that
        # itself lives under e.g. tests/ must not skip the whole tree.
        if any(part in SKIP_DIRS for part in path.relative_to(root).parts[:-1]):
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for pattern in PATTERNS:
            if pattern.search(text):
                hits.append(str(path.relative_to(root)))
                break
    return hits


def main():
    names = sorted(name for name in os.environ if CRED_NAME.search(name))
    print("Credential-shaped env var names (values never printed):",
          names or "none")
    try:
        hits = scan_tree()
    except FileNotFoundError as exc:
        print("Secret-shaped strings in source tree: scan failed:", exc)
        return 1
    print("Secret-shaped strings in source tree:", hits or "none")
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main())
