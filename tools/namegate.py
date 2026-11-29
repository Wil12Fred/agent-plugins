#!/usr/bin/env python3
"""namegate — fail when a tracked file names something it must not, or carries a secret.

This repository may not name a company, a product, a customer, a hostname, a
ticket key or a person's account (see AGENTS.md). Checking that in public CI has
a problem of its own: a denylist of the names, committed in plain text, *is* the
leak. So the denylist holds SHA-256 digests instead, and this tool hashes what it
reads and compares digests.

**What the hashing buys, and what it does not.** A digest of a short word can be
confirmed by anybody who already guesses the word — hash the guess, compare. So
this keeps the names out of the repository and out of CI logs; it does not make
them secret from someone who knows what to look for. That is the threat it was
built for: a reader skimming the tree, not an adversary with a wordlist.

Two layers:

- **names** — every tracked text file (and every tracked *path*) is tokenised;
  each token, each camelCase / letter-digit part of a token, and every run of up
  to three consecutive words is normalised and hashed. A digest on the denylist
  fails the gate. Matches are reported as `file:line` and the denylist entry
  number, never the text, because a public CI log is publication too. There is
  **no pragma for this layer**: a name has no legitimate fixture use here.
- **secrets** — a small set of shapes that are almost never anything else
  (private key blocks, chat-platform tokens, cloud access key ids, long hex or
  UUID values assigned to something called a key, secret, token or password).
  A line carrying `namegate: allow` is exempt from this layer only, which is how
  a test fixture that must look like a secret says so.

Exit codes: 0 clean, 1 findings, 2 refused (not a repository, no denylist, an
empty denylist). An empty denylist refuses rather than passes: a gate with
nothing to look for is green by construction, and green is what a reader trusts.

Stdlib only, on purpose: it has to run before anything is installed.
"""

from __future__ import annotations

import argparse
import getpass
import hashlib
import re
import subprocess
import sys
import unicodedata
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path

SUMMARY = "Fail when a tracked file names something it must not, or carries a secret."
DEFAULT_DENYLIST = Path(__file__).with_name("namegate.denylist")
DEFAULT_EXCEPTIONS = Path(__file__).with_name("namegate.exceptions")
MAX_NGRAM = 3
PRAGMA = "namegate: allow"
BINARY_SNIFF_BYTES = 8192

_TOKEN = re.compile(r"[^\W_]+")
# camelCase, ALLCAPS runs and digit runs inside one token: "AcmeCorp2" -> Acme, Corp, 2.
_PART = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+")

SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "private key block",
        re.compile(r"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY(?: BLOCK)?-----"),
    ),
    ("chat bot/user token", re.compile(r"\bxox[abposr]-[0-9A-Za-z]{6,}-[0-9A-Za-z-]{6,}")),
    ("chat app token", re.compile(r"\bxapp-\d-[0-9A-Za-z]{6,}-")),
    ("cloud access key id", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    (
        "code host token",
        re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{60,})"),
    ),
    ("cloud api key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    (
        "hex/uuid value assigned to a key",
        re.compile(
            r"(?i)(?:api[_-]?key|secret|token|passw(?:or)?d|access[_-]?key)[\w.-]*"
            r"[\"']?\s*[:=]\s*[\"']?"
            r"(?:[0-9a-f]{32,}|[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\b"
        ),
    ),
)


class Refused(Exception):
    """The gate cannot measure anything meaningful; says what to fix."""


@dataclass(frozen=True)
class Finding:
    path: str
    line: int
    kind: str  # "name", "secret" or "stale exception"
    detail: str
    entry: int | None = None

    def render(self) -> str:
        return f"{self.path}:{self.line}: {self.kind}: {self.detail}"


# ── normalisation and hashing ──────────────────────────────────────────────────


def _nfkc(text: str) -> str:
    return unicodedata.normalize("NFKC", text)


def _parts(token: str) -> list[str]:
    parts = _PART.findall(token)
    return parts if "".join(parts) == token else [token]


def word_sequences(text: str) -> list[list[str]]:
    """The word sequences n-grams are taken from: whole tokens, and their parts."""
    raw = _TOKEN.findall(_nfkc(text))
    whole = [t.casefold() for t in raw]
    split = [p.casefold() for t in raw for p in _parts(t)]
    return [whole] if split == whole else [whole, split]


def phrases(text: str, max_n: int = MAX_NGRAM) -> set[str]:
    """Every 1..max_n-gram of `text`, normalised the way a denylist term is."""
    out: set[str] = set()
    for seq in word_sequences(text):
        for n in range(1, max_n + 1):
            for i in range(len(seq) - n + 1):
                out.add(" ".join(seq[i : i + n]))
    return out


def normalize_term(term: str) -> str:
    """A denylist term as its canonical phrase: lowercase words joined by one space."""
    words = [t.casefold() for t in _TOKEN.findall(_nfkc(term))]
    if not words:
        raise Refused("the term is empty after normalisation; nothing to add")
    if len(words) > MAX_NGRAM:
        raise Refused(
            f"the term has {len(words)} words; the gate matches at most {MAX_NGRAM}. "
            "Add its most distinctive part instead."
        )
    return " ".join(words)


def digest(phrase: str) -> str:
    return hashlib.sha256(phrase.encode("utf-8")).hexdigest()


# ── denylist ───────────────────────────────────────────────────────────────────


def _parse_denylist(path: Path) -> dict[str, int]:
    entries: dict[str, int] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        value = line.split("#", 1)[0].strip().lower()
        if not value:
            continue
        if not re.fullmatch(r"[0-9a-f]{64}", value):
            raise Refused(f"{path}: {value[:12]}... is not a SHA-256 hex digest")
        entries.setdefault(value, len(entries) + 1)
    return entries


def load_denylist(path: Path) -> dict[str, int]:
    """digest -> entry number (1-based, counting only digest lines). Refuses when empty."""
    if not path.is_file():
        raise Refused(f"no denylist at {path}; create it or pass --denylist")
    entries = _parse_denylist(path)
    if not entries:
        raise Refused(
            f"{path} has no entries; a gate with nothing to look for passes by construction"
        )
    return entries


def add_term(path: Path, term: str) -> tuple[str, int, bool]:
    """Append the term's digest. Returns (digest, entry number, was it new)."""
    value = digest(normalize_term(term))
    existing = _parse_denylist(path) if path.is_file() else {}
    if value in existing:
        return value, existing[value], False
    with path.open("a", encoding="utf-8") as handle:
        handle.write(value + "\n")
    return value, len(existing) + 1, True


def load_exceptions(path: Path) -> dict[tuple[str, int], str]:
    """(file, denylist entry) -> reason. A missing file means no exceptions.

    An exception is one denylist entry in one file — never a file wholesale, never
    a term everywhere — and it must say why. The case it exists for is the one a
    licence forces: a copyright line names its holder.
    """
    if not path.is_file():
        return {}
    exceptions: dict[tuple[str, int], str] = {}
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        body, _, reason = line.partition("#")
        fields = body.split()
        if not fields:
            continue
        if len(fields) != 2 or not re.fullmatch(r"[0-9]+", fields[1]):
            raise Refused(f"{path}:{number}: expected `<path> <entry number>  # reason`")
        if not reason.strip():
            raise Refused(f"{path}:{number}: an exception without a reason is not a decision")
        exceptions[(fields[0], int(fields[1]))] = reason.strip()
    return exceptions


# ── scanning ───────────────────────────────────────────────────────────────────


def tracked_files(root: Path) -> list[str]:
    try:
        result = subprocess.run(
            ["git", "-C", str(root), "ls-files", "-z"],
            check=True,
            capture_output=True,
        )
    except (OSError, subprocess.CalledProcessError) as error:
        raise Refused(f"{root} is not a git work tree (git ls-files failed): {error}") from error
    return [p for p in result.stdout.decode("utf-8", "surrogateescape").split("\0") if p]


def read_text(path: Path) -> str | None:
    """The file as text, or None when it is binary (NUL byte or not UTF-8)."""
    data = path.read_bytes()
    if b"\0" in data[:BINARY_SNIFF_BYTES]:
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def scan_line(path: str, number: int, line: str, denylist: dict[str, int]) -> Iterator[Finding]:
    entries = sorted({denylist[h] for h in map(digest, phrases(line)) if h in denylist})
    for entry in entries:
        yield Finding(path, number, "name", f"denylist entry #{entry}", entry)
    if PRAGMA in line:
        return
    for label, pattern in SECRET_PATTERNS:
        if pattern.search(line):
            yield Finding(path, number, "secret", label)


@dataclass
class Report:
    findings: list[Finding]
    scanned: int
    skipped_binary: int


def scan(
    root: Path,
    denylist_path: Path,
    exceptions_path: Path | None = None,
    files: Iterable[str] | None = None,
) -> Report:
    denylist = load_denylist(denylist_path)
    exceptions = load_exceptions(exceptions_path) if exceptions_path else {}
    root = root.resolve()
    # Nothing is skipped, the gate's own files included: the denylist is digests
    # and the exceptions are paths, so a name typed into either one's comments is
    # caught like any other.
    findings: list[Finding] = []
    scanned = skipped = 0
    for relative in tracked_files(root) if files is None else files:
        full = root / relative
        # The path itself is text a reader sees, and the cheapest place to leak a name.
        findings.extend(scan_line(relative, 0, relative, denylist))
        # A symlink's content is somebody else's file; a deleted-but-tracked path has none.
        if full.is_symlink() or not full.is_file():
            continue
        text = read_text(full)
        if text is None:
            skipped += 1
            continue
        scanned += 1
        for number, line in enumerate(text.splitlines(), start=1):
            findings.extend(scan_line(relative, number, line, denylist))
    if scanned == 0:
        raise Refused(f"no text files tracked under {root}; nothing was measured")
    used = {(f.path, f.entry) for f in findings if f.kind == "name"}
    kept = [f for f in findings if f.kind != "name" or (f.path, f.entry) not in exceptions]
    # An exception that excuses nothing is stale: remove it, or it will quietly
    # excuse the next leak into that file.
    for path, entry in sorted(exceptions):
        if (path, entry) not in used:
            kept.append(Finding(path, 0, "stale exception", f"entry #{entry} no longer occurs"))
    return Report(kept, scanned, skipped)


# ── command line ───────────────────────────────────────────────────────────────


def _read_term(value: str) -> str:
    if value != "-":
        return value
    if sys.stdin.isatty():
        return getpass.getpass("term to deny (not echoed): ")
    return sys.stdin.read()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="namegate", description=SUMMARY)
    parser.add_argument("--root", type=Path, default=Path.cwd(), help="repository to scan")
    parser.add_argument("--denylist", type=Path, default=DEFAULT_DENYLIST)
    parser.add_argument("--exceptions", type=Path, default=DEFAULT_EXCEPTIONS)
    parser.add_argument(
        "--add",
        nargs="?",
        const="-",
        metavar="TERM",
        help="append TERM's digest to the denylist. Without a value it is read from stdin "
        "(not echoed on a terminal) — prefer that: an argument lands in shell history.",
    )
    args = parser.parse_args(argv)

    try:
        if args.add is not None:
            value, entry, new = add_term(args.denylist, _read_term(args.add))
            state = "added as" if new else "already present as"
            print(f"namegate: {value[:12]}... {state} entry #{entry} in {args.denylist}")
            return 0
        report = scan(args.root, args.denylist, args.exceptions)
    except Refused as error:
        print(f"namegate: refused: {error}", file=sys.stderr)
        return 2

    for finding in report.findings:
        print(finding.render())
    summary = f"{report.scanned} text files scanned, {report.skipped_binary} binary skipped"
    if report.findings:
        print(f"namegate: {len(report.findings)} finding(s); {summary}", file=sys.stderr)
        return 1
    print(f"namegate: clean; {summary}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
