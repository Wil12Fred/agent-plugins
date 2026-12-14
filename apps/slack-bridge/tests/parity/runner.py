"""Build both sides, run the corpus through each, and list what differs."""

from __future__ import annotations

import difflib
import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
APPS = HERE.parents[2]
ROOT = APPS.parent
BEFORE = "a321c4e"
"""The commit whose behaviour is the reference: one package holding all of it."""
OLD_PACKAGES = ("opscore", "terminals", "claude-sessions", "codex-sessions", "slack-bridge")
NEW_PACKAGES = (*OLD_PACKAGES, "agent-sessions", "slackctl", "slack-app")


@dataclass(frozen=True)
class Difference:
    scenario: str
    stream: str
    old: list[Any]
    new: list[Any]

    def __str__(self) -> str:
        def lines(mark: str, values: list[Any]) -> str:
            return "\n".join(f"  {mark} {json.dumps(v, ensure_ascii=False)}" for v in values)

        both = "\n".join(x for x in (lines("-", self.old), lines("+", self.new)) if x)
        return f"{self.scenario} [{self.stream}]\n{both}"


def build(target: Path, source: Path, packages: tuple[str, ...]) -> Path:
    """A virtual environment holding exactly ``packages`` of ``source``; its python."""
    uv = shutil.which("uv")
    assert uv, "uv is required"
    env = {k: v for k, v in os.environ.items() if k != "VIRTUAL_ENV"}
    python = target / "bin/python"
    subprocess.run([uv, "venv", "-q", "--python", sys.executable, str(target)], check=True, env=env)
    paths = [str(source / "apps" / p) for p in packages]
    subprocess.run(
        [uv, "pip", "install", "-q", "--python", str(python), *paths], check=True, env=env
    )
    return python


def export(target: Path) -> Path:
    """The reference commit's tree."""
    target.mkdir(parents=True)
    archive = subprocess.run(
        ["git", "-C", str(ROOT), "archive", BEFORE, "pyproject.toml", "apps"],
        check=True,
        capture_output=True,
    )
    subprocess.run(["tar", "x", "-C", str(target)], input=archive.stdout, check=True)
    return target


def run(side: str, python: Path, scenarios: dict[str, Any], work: Path) -> dict[str, Any]:
    work.mkdir(parents=True)
    corpus, out = work / "corpus.json", work / "out.json"
    corpus.write_text(json.dumps(scenarios))
    subprocess.run(
        [str(python), str(HERE / "driver.py"), side, str(corpus), str(out), str(work / "w")],
        check=True,
        cwd=work,
    )
    found: dict[str, Any] = json.loads(out.read_text())
    return found


def differences(old: dict[str, Any], new: dict[str, Any]) -> list[Difference]:
    found: list[Difference] = []
    for name in old:
        for stream in sorted({*old[name], *new[name]}):
            one, two = old[name].get(stream, []), new[name].get(stream, [])
            dumped = [[json.dumps(v, sort_keys=True) for v in side] for side in (one, two)]
            matcher = difflib.SequenceMatcher(None, *dumped, autojunk=False)
            for tag, a, b, c, d in matcher.get_opcodes():
                if tag == "equal":
                    continue
                if b - a == d - c:  # pair them, so each difference is judged on its own
                    found += [
                        Difference(name, stream, [x], [y])
                        for x, y in zip(one[a:b], two[c:d], strict=True)
                    ]
                else:
                    found.append(Difference(name, stream, one[a:b], two[c:d]))
    return found


if __name__ == "__main__":  # a developer's loop: runner.py <work> [scenario prefix]
    import corpus

    work = Path(sys.argv[1])
    wanted = {
        n: s
        for n, s in corpus.SCENARIOS.items()
        if n.startswith(sys.argv[2] if sys.argv[2:] else "")
    }
    old_python = work / "old/bin/python"
    if not old_python.exists():
        build(work / "old", export(work / "src"), OLD_PACKAGES)
    shutil.rmtree(work / "run", ignore_errors=True)
    before = run("old", old_python, wanted, work / "run/old")
    after = run("new", Path(sys.executable), wanted, work / "run/new")
    (work / "before.json").write_text(json.dumps(before, ensure_ascii=False, indent=1))
    (work / "after.json").write_text(json.dumps(after, ensure_ascii=False, indent=1))
    for each in differences(before, after):
        print(each)
