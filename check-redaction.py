#!/usr/bin/env python3
"""Pre-publish redaction self-check.

Scans every tracked text file in this repository for patterns that should never
be published: private network addresses, home directories, e-mail addresses,
credential-shaped assignments, long opaque blobs that are not the known gate
hashes, and host-specific layout paths.

It contains **no real sensitive values** — only generic shapes. To add your own
hostnames, usernames or domains, put one regular expression per line in a file
and point REDACT_DENY_FILE at it; that file is gitignored, so your values never
enter the repository.

Usage:
  python3 check-redaction.py                 # scan the repository
  python3 check-redaction.py path [path...]  # scan specific files or directories
  REDACT_DENY_FILE=redact-deny.txt python3 check-redaction.py

Exit codes: 0 clean / 1 something matched / 2 nothing to scan.
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent

# Text files worth scanning; everything else (images, archives) is skipped.
TEXT_SUFFIXES = {
    ".md", ".py", ".sh", ".js", ".mjs", ".json", ".yml", ".yaml", ".txt",
    ".cfg", ".ini", ".toml", ".gitignore", "",
}
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv"}
SKIP_FILES = {"check-redaction.py"}
# Upstream modules that tests/setup.sh copies in; they are gitignored, so they are
# not part of what gets published and must not be reported.
SKIP_PATHS = {"tests/dryrun/platforms", "tests/dryrun/format.js", "tests/markdown-code.js"}

# 64-hex digests that are meant to be public: the gate hashes in patch-dsbot.py.
# Anything else that looks like a long opaque blob is reported.
KNOWN_HASHES: set[str] = set()
patcher = REPO / "patch-dsbot.py"
if patcher.is_file():
    KNOWN_HASHES.update(re.findall(r"\b[0-9a-f]{64}\b", patcher.read_text(encoding="utf-8")))

RULES: list[tuple[str, re.Pattern[str], str]] = [
    ("private IPv4 address", re.compile(
        r"\b(?:192\.168\.\d{1,3}\.\d{1,3}"
        r"|10\.\d{1,3}\.\d{1,3}\.\d{1,3}"
        r"|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3})\b"), "generic private range"),
    ("home directory path", re.compile(r"/(?:home|Users)/[A-Za-z0-9._-]+/"), "generic layout"),
    ("root home path", re.compile(r"(?<![\w.])/root/"), "generic layout"),
    ("e-mail address", re.compile(
        r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"), "generic shape"),
    ("URL with an explicit port", re.compile(r"https?://[^\s/]+:\d{2,5}"), "generic shape"),
    ("credential-shaped assignment", re.compile(
        r"(?i)\b(?:[a-z0-9]+[_-])*(?:secret|token|password|passwd|api[_-]?key|authorization|bearer)\b"
        r"\s*[:=]\s*[\"'][^\"']{8,}[\"']"), "generic shape"),
    ("explicit port", re.compile(r"(?i)\bport\s*[:=]?\s*\d{2,5}\b|:\d{4,5}\b"), "generic shape"),
    ("unknown 64-hex digest", re.compile(r"\b[0-9a-f]{64}\b"), "not in the gate hash list"),
    ("host-specific workspace layout", re.compile(
        r"bot/workspace|\.work/|/tmp/dsbot-"), "internal layout of the original author"),
    ("internal issue reference", re.compile(r"#\d{3,}\b"), "issue numbers belong upstream"),
]


def extra_rules() -> list[tuple[str, re.Pattern[str], str]]:
    path = os.environ.get("REDACT_DENY_FILE")
    if not path:
        return []
    file = Path(path)
    if not file.is_file():
        print(f"note: REDACT_DENY_FILE {file} not found; only built-in rules ran", file=sys.stderr)
        return []
    rules = []
    for line in file.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line == "" or line.startswith("#"):
            continue
        rules.append((f"denylist {line!r}", re.compile(line), "from REDACT_DENY_FILE"))
    return rules


def iter_files(targets: list[Path]):
    for target in targets:
        if target.is_file():
            yield target
            continue
        for path in sorted(target.rglob("*")):
            if not path.is_file():
                continue
            if any(part in SKIP_DIRS for part in path.parts):
                continue
            if path.name in SKIP_FILES:
                continue
            if path.is_relative_to(REPO):
                relative = path.relative_to(REPO).as_posix()
                if any(relative == skip or relative.startswith(f"{skip}/") for skip in SKIP_PATHS):
                    continue
            if path.suffix.lower() in TEXT_SUFFIXES or path.name in {".gitignore", "LICENSE"}:
                yield path


def main(argv: list[str]) -> int:
    targets = [Path(arg).resolve() for arg in argv[1:]] or [REPO]
    rules = RULES + extra_rules()
    scanned = 0
    findings: list[str] = []

    for path in iter_files(targets):
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        scanned += 1
        shown = path.relative_to(REPO) if path.is_relative_to(REPO) else path
        for number, line in enumerate(text.splitlines(), 1):
            for label, pattern, why in rules:
                for match in pattern.finditer(line):
                    value = match.group(0)
                    if label == "unknown 64-hex digest" and value in KNOWN_HASHES:
                        continue
                    findings.append(f"{shown}:{number}: {label} ({why}): {value[:80]}")

    print(f"scanned {scanned} file(s) with {len(rules)} rule(s)")
    if not findings:
        print("redaction check: clean (0 findings)")
        return 0
    for finding in findings:
        print(f"finding: {finding}")
    print(f"redaction check: {len(findings)} finding(s)")
    return 1


if __name__ == "__main__":
    targets = sys.argv[1:]
    if targets and not any(Path(arg).exists() for arg in targets):
        print(f"nothing to scan: {targets}", file=sys.stderr)
        raise SystemExit(2)
    raise SystemExit(main(sys.argv))
