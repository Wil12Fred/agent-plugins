"""Tests for tools/namegate.py.

Every planted term here is invented. The real denylist is never read by these
tests: each one builds its own in a temporary repository, so the suite proves the
mechanism without having to know — or print — what the real entries are.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import namegate  # noqa: E402

PLANTED = "zorblaxcorp"
PHRASE = "quillon marsh"


def _repo(tmp_path: Path, files: dict[str, bytes | str], terms: list[str]) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            path.write_text(content, encoding="utf-8")
    subprocess.run(["git", "-C", str(root), "add", "--", *files], check=True)
    denylist = tmp_path / "denylist"
    for term in terms:
        namegate.add_term(denylist, term)
    return root


def _scan(tmp_path: Path, root: Path, exceptions: str | None = None) -> namegate.Report:
    path = None
    if exceptions is not None:
        path = tmp_path / "exceptions"
        path.write_text(exceptions, encoding="utf-8")
    return namegate.scan(root, tmp_path / "denylist", path)


def _where(report: namegate.Report) -> list[tuple[str, int, str]]:
    return [(f.path, f.line, f.kind) for f in report.findings]


def test_planted_term_fails_and_reports_location_not_text(tmp_path: Path) -> None:
    """A denylisted word anywhere in a tracked file fails, reported as file:line.

    The rendered finding must not contain the term: a public CI log is publication.
    Control: a clean file in the same repository produces nothing.
    """
    root = _repo(
        tmp_path,
        {
            "clean.md": "nothing to see\n",
            "src/leak.py": f'HOST = "api.{PLANTED.upper()}.example"\n',
        },
        [PLANTED],
    )
    report = _scan(tmp_path, root)
    assert _where(report) == [("src/leak.py", 1, "name")]
    assert PLANTED not in report.findings[0].render().casefold()
    assert namegate.main(["--root", str(root), "--denylist", str(tmp_path / "denylist")]) == 1


def test_two_word_phrase_fails_only_when_adjacent(tmp_path: Path) -> None:
    """A denylisted 2-gram matches across a word boundary, in any case or punctuation.

    Control: the same two words apart, or on different lines, are not the phrase.
    """
    root = _repo(
        tmp_path,
        {
            "a.md": "Visit Quillon-Marsh today\n",
            "b.md": "ends with quillon\nmarsh starts this\n",
            "c.md": "quillon and marsh\n",
        },
        [PHRASE],
    )
    assert _where(_scan(tmp_path, root)) == [("a.md", 1, "name")]


def test_camel_case_and_digits_are_split(tmp_path: Path) -> None:
    """A term glued into an identifier (`ZorblaxcorpClient`, `zorblaxcorp2`) still matches."""
    root = _repo(
        tmp_path,
        {"x.py": "class ZorblaxcorpClient: pass\n", "y.txt": "group zorblaxcorp2\n"},
        [PLANTED],
    )
    assert sorted(_where(_scan(tmp_path, root))) == [("x.py", 1, "name"), ("y.txt", 1, "name")]


def test_pragma_exempts_secret_shapes_but_never_names(tmp_path: Path) -> None:
    """`namegate: allow` silences the secret layer on its line, and only that layer.

    Control: the same secret without the pragma fails, and a name with the pragma
    still fails — a name has no fixture use that a pragma could excuse.
    """
    key = "AKIA" + "ABCDEFGHIJKLMNOP"  # assembled so this file does not trip the gate itself
    root = _repo(
        tmp_path,
        {
            "fixture.py": f'KEY = "{key}"  # namegate: allow\n',
            "real.py": f'KEY = "{key}"\n',
            "named.py": f"{PLANTED}  # namegate: allow\n",
        },
        [PLANTED],
    )
    assert sorted(_where(_scan(tmp_path, root))) == [
        ("named.py", 1, "name"),
        ("real.py", 1, "secret"),
    ]


@pytest.mark.parametrize(
    "line",
    [
        "-----BEGIN OPENSSH PRIVATE KEY-----",  # namegate: allow (fixture)
        "token = " + "xoxb-" + "123456789012-abcdefABCDEF",
        'api_key = "' + "0123456789abcdef" * 2 + '"',
        "SECRET: " + "123e4567-e89b-12d3-a456-426614174000",
    ],
)
def test_secret_shapes_fail(tmp_path: Path, line: str) -> None:
    """Each secret shape the gate claims to catch is caught."""
    root = _repo(tmp_path, {"f.txt": line + "\n"}, [PLANTED])
    assert _where(_scan(tmp_path, root)) == [("f.txt", 1, "secret")]


@pytest.mark.parametrize(
    "line",
    [
        "commit 0123456789abcdef0123456789abcdef01234567",
        "token_count = 42",
        "id = 123e4567-e89b-12d3-a456-426614174000",
        "password = os.environ['PASSWORD']",
    ],
)
def test_ordinary_hex_and_uuids_pass(tmp_path: Path, line: str) -> None:
    """Control for the secret layer: hex and UUIDs not assigned to a key are not secrets."""
    root = _repo(tmp_path, {"f.txt": line + "\n"}, [PLANTED])
    assert _where(_scan(tmp_path, root)) == []


def test_binary_file_is_skipped_and_counted(tmp_path: Path) -> None:
    """A binary (NUL byte) is not read as text, and the skip is counted, not silent.

    The fixture is valid UTF-8 apart from the NUL, so it is the NUL check and not
    a decode error that skips it. Control: the same bytes without the NUL are text
    and do fail.
    """
    root = _repo(
        tmp_path,
        {"img.png": b"PNG\x00\x00" + PLANTED.encode(), "t.txt": "PNG " + PLANTED},
        [PLANTED],
    )
    report = _scan(tmp_path, root)
    assert _where(report) == [("t.txt", 1, "name")]
    assert (report.scanned, report.skipped_binary) == (1, 1)


def test_tracked_path_is_scanned(tmp_path: Path) -> None:
    """A name in a file *path* fails even when the content is clean."""
    root = _repo(tmp_path, {f"docs/{PLANTED}-notes.md": "clean\n"}, [PLANTED])
    assert _where(_scan(tmp_path, root)) == [(f"docs/{PLANTED}-notes.md", 0, "name")]


def test_exception_is_per_file_and_per_entry_and_goes_stale(tmp_path: Path) -> None:
    """An exception excuses one entry in one file; one that excuses nothing fails as stale.

    Control: the same term in a second file is still reported.
    """
    root = _repo(tmp_path, {"LICENSE": f"(c) {PLANTED}\n", "README": f"{PLANTED}\n"}, [PLANTED])
    report = _scan(tmp_path, root, "LICENSE 1  # copyright holder\ngone.md 1  # was here\n")
    assert sorted(_where(report)) == [("README", 1, "name"), ("gone.md", 0, "stale exception")]


def test_exception_without_reason_is_refused(tmp_path: Path) -> None:
    """An exception with no reason is not a decision, so it refuses instead of excusing."""
    root = _repo(tmp_path, {"LICENSE": f"{PLANTED}\n"}, [PLANTED])
    with pytest.raises(namegate.Refused):
        _scan(tmp_path, root, "LICENSE 1\n")


def test_empty_denylist_refuses_rather_than_passes(tmp_path: Path) -> None:
    """A gate with nothing to look for would be green by construction; it refuses (exit 2)."""
    root = _repo(tmp_path, {"a.md": "hello\n"}, [])
    (tmp_path / "denylist").write_text("# only comments\n", encoding="utf-8")
    assert namegate.main(["--root", str(root), "--denylist", str(tmp_path / "denylist")]) == 2


def test_add_writes_only_the_digest(tmp_path: Path) -> None:
    """`--add` stores the term's SHA-256, never the plaintext; re-adding is a no-op."""
    denylist = tmp_path / "denylist"
    first = namegate.add_term(denylist, "  Quillon   MARSH ")
    again = namegate.add_term(denylist, "quillon marsh")
    text = denylist.read_text(encoding="utf-8")
    assert first[2] is True and again[2] is False and first[0] == again[0]
    assert "quillon" not in text.casefold()
    assert text.split() == [namegate.digest("quillon marsh")]


def test_add_refuses_terms_longer_than_the_ngram_window(tmp_path: Path) -> None:
    """A four-word term could never match; adding it would be a silent no-op, so it refuses."""
    with pytest.raises(namegate.Refused):
        namegate.add_term(tmp_path / "denylist", "one two three four")
