"""Leases between real processes: ``warden lease`` in processes of its own, over real flocks."""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
from pathlib import Path

from conftest import until, warden

from warden import leases, runtime


def holder(marker: Path, seconds: int = 60) -> list[str]:
    """A command that says it started, then holds on."""
    return [
        sys.executable,
        "-c",
        f"import os,pathlib,time; pathlib.Path({str(marker)!r}).write_text(str(os.getpid())); "
        f"time.sleep({seconds})",
    ]


def env(runtime_dir: Path) -> dict[str, str]:
    return {"XDG_RUNTIME_DIR": str(runtime_dir)}


def start(
    procs: list[subprocess.Popen[str]], runtime_dir: Path, *args: str
) -> subprocess.Popen[str]:
    p = warden(*args, env=env(runtime_dir))
    procs.append(p)
    return p


def test_two_shared_leases_coexist(runtime_dir: Path, tmp_path: Path, procs: list) -> None:
    """Rule: readers do not wait for readers. Two builds of one checkout run side by side."""
    a = tmp_path / "a"
    start(procs, runtime_dir, "lease", "quill", "--for", "build-a", "--", *holder(a))
    until(a.exists)
    b = start(
        procs,
        runtime_dir,
        "--json",
        "lease",
        "quill",
        "--for",
        "build-b",
        "--wait",
        "5",
        "--",
        sys.executable,
        "-c",
        "print('read')",
    )
    out, err = b.communicate(timeout=20)
    assert b.returncode == 0, err
    assert json.loads(out)["data"]["exit_code"] == 0


def test_exclusive_waits_for_shared_and_names_the_holder(
    runtime_dir: Path, tmp_path: Path, procs: list
) -> None:
    """Rule: a pull waits for the build reading the checkout, and a timeout says who holds it.
    The failure this replaces: a fast-forward mid-build killed the build with an ImportError."""
    a = tmp_path / "a"
    start(procs, runtime_dir, "lease", "quill", "--for", "build-a", "--", *holder(a))
    until(a.exists)
    pull = start(
        procs,
        runtime_dir,
        "--json",
        "lease",
        "quill",
        "--exclusive",
        "--for",
        "puller",
        "--wait",
        "1",
        "--",
        "true",
    )
    out, err = pull.communicate(timeout=20)
    assert pull.returncode == 75
    said = json.loads(out)
    assert said["error"] == "BusyError" and "build-a" in said["message"]
    assert "build-a" in err  # told while waiting, not only at the end


def test_shared_waits_for_exclusive(runtime_dir: Path, tmp_path: Path, procs: list) -> None:
    """Rule: a build waits for a pull under way, so it never reads half a fast-forward."""
    a = tmp_path / "a"
    start(procs, runtime_dir, "lease", "quill", "--exclusive", "--for", "puller", "--", *holder(a))
    until(a.exists)
    build = start(
        procs, runtime_dir, "lease", "quill", "--for", "build", "--wait", "1", "--", "true"
    )
    build.communicate(timeout=20)
    assert build.returncode == 75


def test_a_lease_is_released_when_its_holder_is_killed(
    runtime_dir: Path, tmp_path: Path, procs: list
) -> None:
    """Rule: a lease dies with its process: no stale lock after a SIGKILL. And the command it
    guarded dies too, so it never runs on unguarded."""
    a = tmp_path / "a"
    first = start(
        procs, runtime_dir, "lease", "quill", "--exclusive", "--for", "doomed", "--", *holder(a)
    )
    until(a.exists)
    child = int(a.read_text())
    root = runtime_dir / "warden"
    assert [r["who"] for r in leases.holders(root, "quill")] == ["doomed"]
    first.send_signal(signal.SIGKILL)
    first.wait(timeout=10)
    until(lambda: runtime.started(child) is None)
    after = start(
        procs,
        runtime_dir,
        "lease",
        "quill",
        "--exclusive",
        "--for",
        "next",
        "--wait",
        "5",
        "--",
        "true",
    )
    after.communicate(timeout=20)
    assert after.returncode == 0
    assert leases.holders(root, "quill") == []  # the dead holder's record was pruned


def test_a_waiting_writer_holds_off_readers_that_come_after_it(
    runtime_dir: Path, tmp_path: Path, procs: list
) -> None:
    """Rule: readers cannot starve a writer. A build arriving while a pull waits goes after
    the pull, though the checkout is only shared-held."""
    a = tmp_path / "a"
    start(procs, runtime_dir, "lease", "quill", "--for", "build-a", "--", *holder(a))
    until(a.exists)
    start(procs, runtime_dir, "lease", "quill", "--exclusive", "--for", "puller", "--", "true")
    root = runtime_dir / "warden"
    until(lambda: any(r["state"] == "waiting" for r in leases.holders(root, "quill")))
    late = start(
        procs, runtime_dir, "lease", "quill", "--for", "build-b", "--wait", "1", "--", "true"
    )
    late.communicate(timeout=20)
    assert late.returncode == 75


def test_the_command_exit_code_is_returned(runtime_dir: Path, procs: list) -> None:
    """Rule: ``lease`` is transparent to its command's result, so `make` failing still fails."""
    p = start(procs, runtime_dir, "lease", "x", "--for", "t", "--", "sh", "-c", "exit 3")
    p.communicate(timeout=20)
    assert p.returncode == 3
    ok = start(procs, runtime_dir, "lease", "x", "--for", "t", "--", "true")
    ok.communicate(timeout=20)
    assert ok.returncode == 0


def test_a_record_of_a_dead_process_is_pruned(runtime_dir: Path) -> None:
    """Rule: a record whose pid is gone (or reused by another process) is not reported."""
    root = runtime.root()
    done = subprocess.run(["true"], check=True)
    assert done.returncode == 0
    gone = root / "leases" / "x" / "holders"
    runtime.write(gone / "1.json", {"pid": 2**22 + 7, "start": 1, "who": "ghost", "since": 0})
    runtime.write(gone / "2.json", {**runtime.me(), "who": "me", "since": 0, "state": "held"})
    runtime.write(gone / "3.json", {"pid": os.getpid(), "start": -1, "who": "reused", "since": 0})
    assert [r["who"] for r in leases.holders(root, "x")] == ["me"]
    assert sorted(p.name for p in gone.iterdir()) == ["2.json"]
