#!/usr/bin/env python3
"""Check that every plugin skill routes, links and, where required, cites.

`claude plugin validate` checks the manifest. It does not open a skill, so a
broken link, a description with no boundary or an uncited vendor fact passes it.

Every skill: the frontmatter `name` is its directory, the `description` says when
not to use it, and each relative link resolves. Skills of a vendor plugin
(`CITED_PLUGINS`) also need a *Sources* section, with a date and an https link, in every
reference, and every reference must be linked from its SKILL.md.

Stdlib only, like namegate: it runs before anything is installed.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

CITED_PLUGINS = frozenset(
    {
        "payments",
        "booking-partners",
        "e-invoicing",
        "web-analytics",
        "cloudflare",
        "datastores",
        "cloud-ops",
        "gitlab",
        "jira",
        "mobile-release",
        "browser-automation",
        "google-workspace",
        "sdlc",
    }
)
"""Plugins about a third-party service or technology: every fact cites a dated public page."""
LINK = re.compile(r"\]\(([^)#\s]+)(?:#[^)]*)?\)")
SOURCES = re.compile(r"^## Sources \(read on \d{4}-\d{2}-\d{2}\)$", re.M)
BOUNDARY = re.compile(r"\b(do not use|not for)\b", re.I)
FENCE = re.compile(r"^```.*?^```", re.M | re.S)

# The vendors' own limits, so a skill that loads today does not fail a validator tomorrow.
NAME = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
NAME_MAX = 64
"""Codex skill-creator and Claude Code: kebab-case, at most 64 characters."""
DESCRIPTION_MAX = 1024
"""Codex's validator refuses more; Claude Code truncates description + when_to_use at 1,536."""
DESCRIPTION_BUDGET = 700
"""Ours: Codex fits every skill's description into ~2% of the context and shortens the rest."""
SKILL_LINES_MAX = 500
"""Claude Code's guidance for SKILL.md; detail belongs in references/."""
INTERFACE_MAX = 30
"""Codex `interface.displayName` and `interface.shortDescription`, for a listed plugin."""


def frontmatter(text: str) -> dict[str, str]:
    """The top-level keys of a skill's frontmatter, folded values joined."""
    if not text.startswith("---\n") or "\n---\n" not in text[4:]:
        return {}
    fields: dict[str, str] = {}
    key = ""
    for line in text[4:].split("\n---\n", 1)[0].splitlines():
        if line[:1].isalpha() and ":" in line:
            key, _, value = line.partition(":")
            fields[key] = value.strip().lstrip(">|-").strip()
        elif key:
            fields[key] = f"{fields[key]} {line.strip()}".strip()
    return fields


def broken_links(path: Path) -> list[str]:
    """Relative links of a markdown file that point at nothing."""
    body = FENCE.sub("", path.read_text(encoding="utf-8"))
    targets = [t for t in LINK.findall(body) if "://" not in t and not t.startswith("mailto:")]
    return [t for t in targets if not (path.parent / t).exists()]


def check_skill(directory: Path, *, cited: bool) -> list[str]:
    """Every problem found in one skill directory, as readable lines."""
    skill = directory / "SKILL.md"
    if not skill.is_file():
        return [f"{directory}: no SKILL.md"]
    text = skill.read_text(encoding="utf-8")
    fields = frontmatter(text)
    problems = []
    if fields.get("name") != directory.name:
        problems.append(f"{skill}: name {fields.get('name')!r} is not {directory.name!r}")
    name = fields.get("name", "")
    if not NAME.match(name) or len(name) > NAME_MAX:
        problems.append(f"{skill}: name {name!r} is not kebab-case of at most {NAME_MAX}")
    description = fields.get("description", "")
    if len(description) > DESCRIPTION_MAX:
        problems.append(f"{skill}: description is {len(description)} chars (max {DESCRIPTION_MAX})")
    elif len(description) > DESCRIPTION_BUDGET:
        problems.append(
            f"{skill}: description is {len(description)} chars (budget {DESCRIPTION_BUDGET})"
        )
    if "<" in description or ">" in description:
        problems.append(f"{skill}: description contains < or > (Codex's validator refuses it)")
    if text.count("\n") >= SKILL_LINES_MAX:
        problems.append(
            f"{skill}: {text.count(chr(10))} lines (keep SKILL.md under {SKILL_LINES_MAX})"
        )
    if not BOUNDARY.search(fields.get("description", "")):
        problems.append(f"{skill}: the description never says when not to use it")
    references = sorted(directory.glob("references/*.md"))
    for path in [skill, *references]:
        problems += [f"{path}: broken link {target}" for target in broken_links(path)]
    if cited:
        if not references:
            problems.append(f"{skill}: an integration skill needs a cited reference")
        for path in references:
            body = path.read_text(encoding="utf-8")
            match = SOURCES.search(body)
            if match is None or "https://" not in body[match.end() :]:
                problems.append(f"{path}: no dated Sources section with an https link")
            if f"references/{path.name}" not in text:
                problems.append(f"{path}: not linked from SKILL.md")
    return problems


def check_plugin(directory: Path) -> list[str]:
    """Both manifests, one version, and the Codex listing limits and icons."""
    import json

    claude, codex = (
        directory / ".claude-plugin/plugin.json",
        directory / ".codex-plugin/plugin.json",
    )
    if not claude.is_file() or not codex.is_file():
        return [f"{directory}: needs .claude-plugin/plugin.json and .codex-plugin/plugin.json"]
    c, x = json.loads(claude.read_text()), json.loads(codex.read_text())
    problems = []
    if c.get("name") != directory.name or x.get("name") != directory.name:
        problems.append(f"{directory}: a manifest name is not {directory.name!r}")
    if c.get("version") != x.get("version"):
        problems.append(
            f"{directory}: version {c.get('version')} (Claude) != {x.get('version')} (Codex)"
        )
    interface = x.get("interface") or {}
    for key in ("displayName", "shortDescription"):
        if not interface.get(key) or len(interface[key]) > INTERFACE_MAX:
            problems.append(f"{codex}: interface.{key} missing or over {INTERFACE_MAX} chars")
    for key in ("composerIcon", "logo"):
        if not interface.get(key) or not (directory / interface[key]).is_file():
            problems.append(f"{codex}: interface.{key} missing or not a file")
    return problems


def check_marketplace(root: Path) -> list[str]:
    """A version lives in plugin.json only: two copies drift, and plugin.json wins anyway."""
    import json

    path = root / ".claude-plugin/marketplace.json"
    if not path.is_file():
        return []
    entries = json.loads(path.read_text()).get("plugins", [])
    return [f"{path}: {e.get('name')} repeats a version" for e in entries if "version" in e]


def check_tree(root: Path) -> tuple[int, list[str]]:
    """Check every skill under `root`/plugins; returns how many, and the problems."""
    skills = sorted(p for p in root.glob("plugins/*/skills/*") if p.is_dir())
    problems: list[str] = check_marketplace(root)
    for plugin in sorted(p for p in root.glob("plugins/*") if (p / ".claude-plugin").is_dir()):
        problems += check_plugin(plugin)
    for directory in skills:
        cited = directory.parent.parent.name in CITED_PLUGINS
        problems += check_skill(directory, cited=cited)
    return len(skills), problems


def main() -> int:
    count, problems = check_tree(Path(__file__).resolve().parent.parent)
    if not count:
        problems.append("no skills found: checking nothing is not a pass")
    for problem in problems:
        print(problem)
    print(f"skillcheck: {count} skills, {len(problems)} problems")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
