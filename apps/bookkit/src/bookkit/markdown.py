"""The Markdown subset a book is written in, rendered to well-formed XHTML.

ATX headings carrying ``<a id="N.N"></a>`` anchors, paragraphs, bullet and numbered lists
(nested by indentation), GFM tables (``\\|`` for a pipe inside a cell), ``*italic*``,
``**bold**``, ``~~strike~~``, code spans (also double-backtick ones), backslash escapes,
fenced code, blockquotes, links to ``file.md#anchor`` and ``#anchor``, autolinks
``<https://...>`` and ``---`` rules. A book carries no LaTeX: formulas are Unicode text or
fenced blocks, and ``x^2`` becomes a superscript.

Anchors become ids prefixed with ``s`` (``3.6.1`` -> ``s3.6.1``), because an XML id must not
start with a digit; every link is rewritten the same way.

A fenced block whose info string is a typed block (``exercise``, ``definition`` …) is handed
to the ``typed`` callback of :func:`render_blocks` instead of being shown as code.
"""

from __future__ import annotations

import html
import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field

from bookkit.book import AUDIENCE_MARK, LANG_SPAN, MENTION, span_of

ANCHOR = re.compile(r'<a id="([^"]+)"></a>')
HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
LIST_ITEM = re.compile(r"^(\s*)([-*+]|\d+\.)\s+(.*)$")
TABLE_SEP = re.compile(r"^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)*\|?\s*$")
FENCE = re.compile(r"^\s*(`{3,})\s*([\w+-]*)")
RULE = re.compile(r"-{3,}|\*{3,}|_{3,}")
PLACEHOLDER = re.compile("\ue000(\\d+)\ue001")
SUPERSCRIPT = re.compile(r"(?<=[\w)\]|'])\^(?:\(([^()\s][^()]{0,14})\)|([-+−]?[\w.]*\w)(?![\w(]))")

Typed = Callable[[str, list[str]], str | None]
"""``(kind, body lines) -> XHTML``, or ``None`` to render the block as code."""


def xhtml_name(md_name: str) -> str:
    return md_name[:-3] + ".xhtml"


def rewrite_href(target: str) -> str:
    if re.match(r"^[a-z][a-z0-9+.-]*:", target):
        return target
    file_part, _, anchor = target.partition("#")
    if file_part == "00-contents.md":
        return "nav.xhtml"
    out = xhtml_name(file_part) if file_part.endswith(".md") else file_part
    if anchor:
        out += "#s" + anchor
    return out


def inline(text: str) -> str:
    """Render one inline run to well-formed XHTML."""
    tokens: list[str] = []

    def protect(fragment: str) -> str:
        tokens.append(fragment)
        return f"\ue000{len(tokens) - 1}\ue001"

    # Code spans first: their content is literal, `[x](y)` inside one is not a link.
    def code(m: re.Match[str]) -> str:
        body = m.group(2)
        if len(body) > 1 and body.startswith(" ") and body.endswith(" ") and body.strip():
            body = body[1:-1]
        return protect(f"<code>{html.escape(body, quote=False)}</code>")

    text = re.sub(r"(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)", code, text)

    # A language span is a real one: a reader (and a screen reader's voice) knows its language.
    def lang(m: re.Match[str]) -> str:
        lang, mention, problem = span_of(m)
        if problem or (lang is None and not mention):
            return m.group(2)
        attrs = f' lang="{lang}" xml:lang="{lang}"' if lang else ""
        attrs += f' class="{MENTION}"' if mention else ""
        return protect(f"<span{attrs}>") + m.group(2) + protect("</span>")

    text = LANG_SPAN.sub(lang, text)
    text = re.sub(
        r"\\([!-/:-@\[-`{-~])", lambda m: protect(html.escape(m.group(1), quote=False)), text
    )
    text = re.sub(
        r"<((?:https?|mailto):[^\s<>]+)>",
        lambda m: protect(
            f'<a href="{html.escape(m.group(1))}">{html.escape(m.group(1), quote=False)}</a>'
        ),
        text,
    )
    # Raw anchors (outside headings) stay as empty targets.
    text = ANCHOR.sub(lambda m: protect(f'<a id="s{m.group(1)}"></a>'), text)
    # Links: the text keeps its own emphasis, closed inside <a>.
    text = re.sub(
        r"\[([^\]]+)\]\(([^)\s]+)\)",
        lambda m: protect(
            f'<a href="{html.escape(rewrite_href(m.group(2)))}">'
            f"{_emphasis(superscripts(html.escape(m.group(1), quote=False)))}</a>"
        ),
        text,
    )
    text = _emphasis(superscripts(html.escape(text, quote=False)))
    while PLACEHOLDER.search(text):
        text = PLACEHOLDER.sub(lambda m: tokens[int(m.group(1))], text)
    return text


def superscripts(text: str) -> str:
    """``x^2``, ``X^T``, ``2^-126``, ``x^(n-1)`` -> ``<sup>``: a book writes math as text."""
    return SUPERSCRIPT.sub(lambda m: f"<sup>{m.group(1) or m.group(2)}</sup>", text)


def _flanking(prev: str, nxt: str) -> tuple[bool, bool]:
    """CommonMark left/right flanking for a delimiter run between ``prev`` and ``nxt``."""

    def ws(c: str) -> bool:
        return not c or c.isspace()

    def punct(c: str) -> bool:
        # Apostrophes count as letters, so *She**'s lived** here* bolds 's lived.
        return bool(c) and c not in "\ue000\ue001'\u2019" and unicodedata.category(c)[0] in "PS"

    # Departure from CommonMark: a run right after a letter or digit may open before
    # punctuation, so verbo**,** bolds the comma.
    left = not ws(nxt) and (not punct(nxt) or ws(prev) or punct(prev) or prev.isalnum())
    right = not ws(prev) and (not punct(prev) or ws(nxt) or punct(nxt))
    return left, right


@dataclass
class _Delim:
    ch: str
    n: int
    orig: int
    open: bool
    close: bool
    before: list[str] = field(default_factory=list)
    after: list[str] = field(default_factory=list)
    active: bool = True


def _emphasis(text: str) -> str:
    """``*``, ``**``, ``***`` and ``~~``, paired the CommonMark way.

    A run opens only when left-flanking and closes only when right-flanking, so ``2 * 3`` or
    ``a*`` stay literal; a run left unpaired is printed as is.
    """
    parts: list[str | _Delim] = []
    i = 0
    while i < len(text):
        c = text[i]
        if c == "*" or text.startswith("~~", i):
            j = i
            while j < len(text) and text[j] == c:
                j += 1
            prev = text[i - 1] if i else ""
            nxt = text[j] if j < len(text) else ""
            left, right = _flanking(prev, nxt)
            parts.append(_Delim(c, j - i, j - i, left, right))
            i = j
            continue
        k = i
        while k < len(text) and text[k] != "*" and not text.startswith("~~", k):
            k += 1
        parts.append(text[i:k])
        i = k

    delims = [p for p in parts if isinstance(p, _Delim)]
    for ci, closer in enumerate(delims):
        while closer.close and closer.n > 0:
            opener: tuple[int, _Delim] | None = None
            for oi in range(ci - 1, -1, -1):
                o = delims[oi]
                if not (o.active and o.open and o.n > 0 and o.ch == closer.ch):
                    continue
                if closer.ch == "~" and (o.n < 2 or closer.n < 2):
                    continue
                if (
                    (o.close or closer.open)
                    and (o.orig + closer.orig) % 3 == 0
                    and not (o.orig % 3 == 0 and closer.orig % 3 == 0)
                ):
                    continue
                opener = (oi, o)
                break
            if opener is None:
                break
            oi, o = opener
            use = 2 if (o.n >= 2 and closer.n >= 2) else 1
            tag = "del" if closer.ch == "~" else ("strong" if use == 2 else "em")
            o.n -= use
            closer.n -= use
            o.after.insert(0, f"<{tag}>")
            closer.before.append(f"</{tag}>")
            for mid in delims[oi + 1 : ci]:
                mid.active = False

    out: list[str] = []
    for p in parts:
        if isinstance(p, str):
            out.append(p)
        elif p.before:
            out.extend(p.before)
            out.append(p.ch * p.n)
        else:
            out.append(p.ch * p.n)
            out.extend(p.after)
    return "".join(out)


def plain(text: str) -> str:
    """Heading text without markup, for a table of contents."""
    text = ANCHOR.sub("", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"\\([!-/:-@\[-`{-~])", r"\1", re.sub(r"(?<!\\)[*`~]", "", text))
    return text.strip()


def render_blocks(
    lines: list[str],
    headings: list[tuple[int, str, str]] | None = None,
    typed: Typed | None = None,
) -> str:
    """Render block-level Markdown; anchored headings are appended to ``headings``."""
    out: list[str] = []
    i = 0
    n = len(lines)
    while i < n:
        line = lines[i]
        stripped = line.strip()
        if not stripped or AUDIENCE_MARK.match(line):
            i += 1  # a section's audience mark is for the tools, never shown
            continue
        fence = FENCE.match(line)
        if fence:
            ticks, lang = fence.group(1), fence.group(2)
            j = i + 1
            body: list[str] = []
            while j < n and not re.match(rf"^\s*{ticks}`*\s*$", lines[j]):
                body.append(lines[j])
                j += 1
            rendered = typed(lang, body) if typed is not None else None
            if rendered is not None:
                out.append(rendered)
            else:
                cls = f' class="language-{html.escape(lang)}"' if lang else ""
                out.append(
                    f"<pre><code{cls}>{html.escape(chr(10).join(body), quote=False)}</code></pre>"
                )
            i = j + 1
            continue
        m = HEADING.match(stripped)
        if m:
            level = len(m.group(1))
            raw = m.group(2)
            anchor = ANCHOR.search(raw)
            ident = f' id="s{anchor.group(1)}"' if anchor else ""
            text = ANCHOR.sub("", raw).strip()
            out.append(f"<h{level}{ident}>{inline(text)}</h{level}>")
            if headings is not None and anchor:
                headings.append((level, "s" + anchor.group(1), plain(text)))
            i += 1
            continue
        if RULE.fullmatch(stripped):
            out.append("<hr/>")
            i += 1
            continue
        if stripped.startswith(">"):
            j = i
            quoted: list[str] = []
            while j < n and lines[j].strip().startswith(">"):
                quoted.append(re.sub(r"^\s*>\s?", "", lines[j]))
                j += 1
            out.append(f"<blockquote>{render_blocks(quoted, typed=typed)}</blockquote>")
            i = j
            continue
        if stripped.startswith("|") and i + 1 < n and TABLE_SEP.match(lines[i + 1]):
            j = i + 2
            rows: list[str] = []
            while j < n and lines[j].strip().startswith("|"):
                rows.append(lines[j])
                j += 1
            out.append(render_table(line, lines[i + 1], rows))
            i = j
            continue
        if LIST_ITEM.match(line):
            j, block = _scan_list(lines, i)
            out.append(render_list(block))
            i = j
            continue
        j = i
        para: list[str] = []
        while j < n:
            cur = lines[j]
            s = cur.strip()
            if (
                not s
                or HEADING.match(s)
                or FENCE.match(cur)
                or s.startswith(">")
                or LIST_ITEM.match(cur)
                or RULE.fullmatch(s)
                or (s.startswith("|") and j + 1 < n and TABLE_SEP.match(lines[j + 1]))
            ):
                break
            para.append(s)
            j += 1
        out.append(f"<p>{inline(' '.join(para))}</p>")
        i = j
    return "\n".join(out)


def _scan_list(lines: list[str], i: int) -> tuple[int, list[str]]:
    """Where the list starting at ``i`` ends, and its lines."""
    n = len(lines)
    j = i
    block: list[str] = []
    while j < n:
        cur = lines[j]
        if not cur.strip():
            # A blank line ends the list unless the list continues after it.
            if j + 1 < n and (LIST_ITEM.match(lines[j + 1]) or lines[j + 1].startswith("  ")):
                j += 1
                continue
            break
        if FENCE.match(cur):
            break
        if LIST_ITEM.match(cur) or cur.startswith((" ", "\t")):
            block.append(cur)
            j += 1
            continue
        if block and not HEADING.match(cur.strip()) and not cur.strip().startswith(("|", ">")):
            # Lazy continuation of the previous item.
            block.append("  " + cur)
            j += 1
            continue
        break
    return j, block


def split_row(row: str) -> list[str]:
    """Cells of a table row; ``\\|`` is a literal pipe (GFM), even inside code."""
    row = row.strip()
    if row.startswith("|"):
        row = row[1:]
    if row.endswith("|") and not row.endswith("\\|"):
        row = row[:-1]
    return [cell.strip().replace("\\|", "|") for cell in re.split(r"(?<!\\)\|", row)]


def render_table(header: str, sep: str, rows: list[str]) -> str:
    aligns = []
    for cell in split_row(sep):
        left, right = cell.startswith(":"), cell.endswith(":")
        aligns.append("center" if left and right else "right" if right else "")
    width = len(split_row(header))

    def cells(row: str, tag: str) -> str:
        values = (split_row(row) + [""] * width)[:width]
        out = []
        for k, value in enumerate(values):
            style = f' style="text-align: {aligns[k]}"' if k < len(aligns) and aligns[k] else ""
            out.append(f"<{tag}{style}>{inline(value)}</{tag}>")
        return "".join(out)

    head = cells(header, "th")
    body = "".join(f"<tr>{cells(r, 'td')}</tr>" for r in rows)
    return (
        f'<div class="table-wrap"><table><thead><tr>{head}</tr></thead>'
        f"<tbody>{body}</tbody></table></div>"
    )


def render_list(block: list[str]) -> str:
    """Nested lists by indentation."""
    items: list[tuple[int, str, list[str]]] = []
    for line in block:
        m = LIST_ITEM.match(line)
        if m:
            items.append((len(m.group(1).expandtabs(4)), m.group(2), [m.group(3)]))
        elif items:
            items[-1][2].append(line.strip())

    def build(start: int, indent: int) -> tuple[str, int]:
        marker = items[start][1]
        ordered = marker.endswith(".")
        tag = "ol" if ordered else "ul"
        attr = f' start="{int(marker[:-1])}"' if ordered and int(marker[:-1]) != 1 else ""
        parts = [f"<{tag}{attr}>"]
        k = start
        while k < len(items) and items[k][0] >= indent:
            if items[k][0] > indent:
                child, k = build(k, items[k][0])
                parts[-1] = parts[-1][: -len("</li>")] + child + "</li>"
                continue
            if items[k][1].endswith(".") != ordered:
                break  # a different kind of list starts at this level
            parts.append(f"<li>{inline(' '.join(items[k][2]))}</li>")
            k += 1
        parts.append(f"</{tag}>")
        return "".join(parts), k

    html_out = []
    k = 0
    while k < len(items):
        chunk, k = build(k, items[k][0])
        html_out.append(chunk)
    return "".join(html_out)
