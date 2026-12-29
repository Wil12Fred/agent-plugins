"""Heavy-job admission: thresholds one by one, the fair queue, slots per side."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import FakeClock, FakeMetrics, until, warden
from opscore.errors import ConfigError, ValidationError

from warden import heavy, runtime
from warden.config import Heavy
from warden.machine import Host, RealMetrics

LIMITS = Heavy(slots=2, max_load=20, min_mem_gb=5, min_tmp_gb=3, sides={"north": 1}, interval=1)


def host(**metrics: float) -> Host:
    return Host(metrics=FakeMetrics(**metrics), clock=FakeClock())  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("metrics", "need", "said"),
    [
        ({"load": 21.0}, heavy.Need(), "load 21.0 > max_load 20"),
        ({"mem": 4.0}, heavy.Need(), "MemAvailable 4.0 GiB < 5 GiB"),
        ({"mem": 7.0}, heavy.Need(mem_gb=8), "MemAvailable 7.0 GiB < 8 GiB"),
        ({"tmp": 2.0}, heavy.Need(), "/tmp free 2.0 GiB < min_tmp_gb 3"),
        ({"gpu": 3.0}, heavy.Need(gpu_mem_gb=4), "GPU free 3.0 GiB < 4 GiB"),
    ],
)
def test_each_threshold_blocks_on_its_own(
    metrics: dict[str, float], need: heavy.Need, said: str
) -> None:
    """Rule: each threshold alone holds a job back, and says which. The failure this replaces:
    several full suites at once took the machine to load 21 on 24 cores with 8 GB free."""
    assert heavy.blocked(LIMITS, host(**metrics), need) == [said]


def test_all_green_blocks_nothing() -> None:
    """Control: every threshold green (load at the limit, memory exactly enough) blocks
    nothing; the cases above fail for their threshold, not for every one."""
    assert (
        heavy.blocked(LIMITS, host(load=20.0, mem=8.0, gpu=4.0), heavy.Need(mem_gb=8, gpu_mem_gb=4))
        == []
    )


def admit(root: Path, h: Host, said: list[str], side: str = "default", count: int = 2) -> float:
    slots, waited, record = heavy.admit(
        root,
        LIMITS,
        h,
        side=side,
        count=count,
        need=heavy.Need(),
        who="t",
        command=["x"],
        say=said.append,
    )
    record.unlink()
    slots.release()
    return waited


def test_all_green_starts_at_once(runtime_dir: Path) -> None:
    """Rule: with room on the machine and a free slot, a job starts without a single wait."""
    h = host()
    said: list[str] = []
    assert admit(runtime.root(), h, said) == 0
    assert said == [] and isinstance(h.clock, FakeClock) and h.clock.slept == 0


@pytest.mark.parametrize("threshold", ["load", "mem", "tmp"])
def test_a_job_waits_while_a_threshold_is_red_then_starts(
    runtime_dir: Path, threshold: str
) -> None:
    """Rule: a red threshold is waited out, saying why every interval; green again, it starts."""
    metrics = FakeMetrics(**{threshold: {"load": 30.0, "mem": 1.0, "tmp": 1.0}[threshold]})
    clock = FakeClock()

    def heal(slept: float) -> None:
        if slept >= 3:
            setattr(metrics, threshold, {"load": 1.0, "mem": 32.0, "tmp": 10.0}[threshold])

    clock.on_sleep = heal
    said: list[str] = []
    waited = admit(runtime.root(), Host(metrics=metrics, clock=clock), said)
    assert waited == 3
    assert len(said) == 3 and all(("load" in s) or ("GiB" in s) for s in said)


def test_the_queue_is_first_come_first_served(runtime_dir: Path) -> None:
    """Rule: a job that came later does not start before one waiting ahead of it, even with
    green thresholds and free slots; when the one ahead leaves, it starts."""
    root = runtime.root()
    ahead = subprocess.Popen(["sleep", "60"])
    try:
        heavy.ticket(root, "default", {**runtime.me(ahead.pid), "who": "first", "since": 0})
        clock = FakeClock()
        said: list[str] = []

        def gone(slept: float) -> None:
            if slept >= 2 and ahead.poll() is None:
                ahead.kill()
                ahead.wait()

        clock.on_sleep = gone
        waited = admit(root, Host(metrics=FakeMetrics(), clock=clock), said)
        assert waited >= 2
        assert "1 ahead in the default queue (first: first)" in said[0]
    finally:
        if ahead.poll() is None:
            ahead.kill()
        ahead.wait()


def test_tickets_are_numbered_in_order_of_arrival(runtime_dir: Path) -> None:
    """Rule: the ticket counter only grows, so arrival order is the queue's order."""
    root = runtime.root()
    numbers = [
        int(heavy.ticket(root, "north", {**runtime.me(), "who": str(i)}).stem) for i in range(3)
    ]
    assert numbers == [1, 2, 3]
    assert [r["who"] for r in heavy.queue(root, "north")] == ["0", "1", "2"]


def test_a_side_has_its_own_slots(runtime_dir: Path) -> None:
    """Rule: --side takes that side's slots; slots of one side do not hold another back."""
    root = runtime.root()
    held = heavy.take(root, "north", 1, 1)
    assert held is not None
    assert heavy.take(root, "north", 1, 1) is None  # north is full
    other = heavy.take(root, "default", 2, 2)
    assert other is not None  # default is not
    held.release()
    other.release()
    assert heavy.side_of(LIMITS, "north") == ("north", 1)
    assert heavy.side_of(LIMITS, None) == ("default", 2)
    with pytest.raises(ConfigError, match="south"):
        heavy.side_of(LIMITS, "south")


def test_more_slots_than_the_side_has_refuses(runtime_dir: Path) -> None:
    """Rule: a job that could never start is refused at once, not queued forever."""
    with pytest.raises(ValidationError, match="never start"):
        heavy.admit(
            runtime.root(),
            LIMITS,
            host(),
            side="north",
            count=1,
            need=heavy.Need(slots=2),
            who="t",
            command=["x"],
            say=print,
        )


def test_no_gpu_tool_refuses_naming_it(monkeypatch: pytest.MonkeyPatch) -> None:
    """Rule: without nvidia-smi, --gpu-mem-gb is refused naming it, never passed as checked."""
    monkeypatch.setenv("PATH", "/nonexistent")
    with pytest.raises(ConfigError, match="nvidia-smi"):
        RealMetrics().gpu_free_gb()


def test_the_real_metrics_read_this_machine() -> None:
    """Control: the real port answers numbers here, so the fakes stand for something."""
    m = RealMetrics()
    assert m.load1() >= 0 and m.mem_available_gb() > 0 and m.free_gb("/tmp") >= 0


def test_the_command_runs_under_nice_and_a_scope_when_configured() -> None:
    """Rule: nice and the scope's properties come from config only; without systemd-run the
    job says it runs without them rather than pretending."""
    limits = Heavy(1, 1, 1, 1, nice=10, cpu_weight=20, memory_high="8G")
    argv, said = heavy.wrap(limits, ["make", "test"], scope=True)
    assert argv == [
        "systemd-run",
        "--user",
        "--scope",
        "--quiet",
        "--collect",
        "-p",
        "CPUWeight=20",
        "-p",
        "MemoryHigh=8G",
        "--",
        "nice",
        "-n",
        "10",
        "make",
        "test",
    ]
    argv, said = heavy.wrap(limits, ["make", "test"], scope=False)
    assert (
        argv == ["nice", "-n", "10", "make", "test"] and "without CPUWeight and MemoryHigh" in said
    )
    assert heavy.wrap(Heavy(1, 1, 1, 1), ["make"]) == (["make"], "as it is")


def test_two_real_jobs_on_one_slot_run_one_after_the_other(
    runtime_dir: Path, tmp_path: Path, procs: list[subprocess.Popen[str]]
) -> None:
    """Rule, end to end: ``warden run`` on a side of one slot starts the second job only after
    the first ends, and WARDEN_SIDE chooses the side."""
    target = tmp_path / "c.toml"
    target.write_text(
        "[heavy]\nslots = 1\nmax_load = 1000\nmin_mem_gb = 0\nmin_tmp_gb = 0\ninterval = 1\n"
        "[heavy.sides]\nnorth = 1\n"
    )
    log = tmp_path / "log"
    env = {
        "XDG_RUNTIME_DIR": str(runtime_dir),
        "WARDEN_CONFIG": str(target),
        "WARDEN_SIDE": "north",
    }
    job = (
        f"import time,sys; open({str(log)!r},'a').write('start '+sys.argv[1]+'\\n'); "
        f"time.sleep(1); open({str(log)!r},'a').write('end '+sys.argv[1]+'\\n')"
    )
    first = warden("--json", "run", "--for", "a", "--", sys.executable, "-c", job, "a", env=env)
    procs.append(first)
    until(lambda: log.exists())
    second = warden("--json", "run", "--for", "b", "--", sys.executable, "-c", job, "b", env=env)
    procs.append(second)
    out, _ = second.communicate(timeout=30)
    first.communicate(timeout=30)
    assert log.read_text().split("\n")[:4] == ["start a", "end a", "start b", "end b"]
    assert json.loads(out)["data"]["side"] == "north"
