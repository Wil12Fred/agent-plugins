#!/usr/bin/env python3
"""What a ``uiautomator`` dump says of a screen's controls, and the contrast of two colours.

    ui_dump_check.py screen.xml --density 420     small, unnamed and same-named controls
    ui_dump_check.py --contrast '#777777' '#fff'  the WCAG ratio

Boxes, not touch areas: what an app adds around a control is not in the dump. Exit 1 when there is
something to look at, 2 when the input cannot be read. Standard library only.
"""

from __future__ import annotations

import argparse
import re
import sys
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path

LEAST_DP = 48
BOUNDS = re.compile(r"\[(-?\d+),(-?\d+)\]\[(-?\d+),(-?\d+)\]")
PRESSED = ("clickable", "checkable", "long-clickable")


def words(node: ET.Element) -> str:
    """What names a control: its own description or text, else that of what is inside it."""
    own = node.get("content-desc") or node.get("text") or node.get("hint") or ""
    if own.strip():
        return " ".join(own.split())
    return " ".join(filter(None, (words(child) for child in node)))


def controls(root: ET.Element) -> list[tuple[str, int, int, str]]:
    """``(name, width, height, bounds)`` in pixels of everything that can be pressed."""
    found = []
    for node in root.iter("node"):
        if node.get("enabled") == "false" or not any(node.get(k) == "true" for k in PRESSED):
            continue
        match = BOUNDS.fullmatch(node.get("bounds", ""))
        if match is None:
            continue
        left, top, right, bottom = map(int, match.groups())
        if right > left and bottom > top:
            found.append((words(node), right - left, bottom - top, match.group(0)))
    return found


def findings(root: ET.Element, density: int) -> list[str]:
    """One line per control to look at; ``density`` is the screen's dpi."""
    scale = density / 160
    every = controls(root)
    said = []
    for name, width, height, where in every:
        if not name:
            said.append(f"no name: {where}")
        if min(width, height) / scale < LEAST_DP - 0.5:  # rounding to whole pixels
            size = f"{width / scale:.0f}x{height / scale:.0f} dp"
            said.append(f"small: {size} {name[:60]!r} {where}")
    for name, times in Counter(name for name, *_ in every if name).items():
        if times > 1:
            said.append(f"same name {times} times: {name[:60]!r}")
    return said


def luminance(colour: str) -> float:
    digits = colour.lstrip("#")
    if len(digits) == 3:
        digits = "".join(d * 2 for d in digits)
    if not re.fullmatch(r"[0-9a-fA-F]{6}", digits):
        raise ValueError(f"not a colour: {colour!r} (expected #rrggbb)")
    parts = [int(digits[i : i + 2], 16) / 255 for i in (0, 2, 4)]
    r, g, b = (p / 12.92 if p <= 0.04045 else ((p + 0.055) / 1.055) ** 2.4 for p in parts)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(one: str, other: str) -> float:
    dark, light = sorted((luminance(one), luminance(other)))
    return (light + 0.05) / (dark + 0.05)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("dump", nargs="?", type=Path)
    parser.add_argument("--density", type=int, help="dpi, as `adb shell wm density` says")
    parser.add_argument("--contrast", nargs=2, metavar="COLOUR")
    asked = parser.parse_args(argv)
    try:
        if asked.contrast:
            ratio = contrast(*asked.contrast)
            print(f"{ratio:.2f}:1  text {ratio >= 4.5}  large text or a control {ratio >= 3}")
            return 0 if ratio >= 4.5 else 1
        if not asked.dump or not asked.density:
            parser.error("give a dump and --density, or --contrast with two colours")
        # What the command prints after the document is not part of it.
        text = asked.dump.read_text(encoding="utf-8", errors="replace")
        end = text.rfind("</hierarchy>")
        root = ET.fromstring(text[: end + len("</hierarchy>")] if end >= 0 else text)
    except (OSError, ValueError, ET.ParseError) as why:
        print(f"ui_dump_check: {why}", file=sys.stderr)
        return 2
    said = findings(root, asked.density)
    print("\n".join(said) or f"nothing to look at in {len(controls(root))} controls")
    return 1 if said else 0


if __name__ == "__main__":
    raise SystemExit(main())
