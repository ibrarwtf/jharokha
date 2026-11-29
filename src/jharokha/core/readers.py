"""What a named region reads as when an agent asks for items instead of lines. Each region of
an app's view names its reader (core.apps):

- text: blocks of text, a blank of more than a line apart, and any table among them (three
  or more rows of two or more cells whose columns line up) as a table item
- grid: a terminal's rows, one item a row
- list: messages, entries or mails (core.listread), as the region's `kind` says
- table: one table item, rows and columns from aligned cells, the header row told apart
- form: label and value pairs, from a `Label: value` row or a label column beside (or a
  label above) its value

All of them take the lines of a read (the region's, or the whole screen's) and the region's
box, and keep only the lines whose centre is inside it. refs index the lines given, as the
`L<n>` of a lines read of the same frame."""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any

from jharokha.core import bubbles, listread, panes
from jharokha.core.models import Box, Frame, Line, union
from jharokha.core.people import People
from jharokha.core.text import clean, fold, wrap_untrusted

READERS = ("text", "grid", "list", "table", "form")
KINDS = listread.KINDS
# Readers whose items say more than their lines; the others read as lines unless asked.
ITEM_READERS = ("list", "table", "form")

Cell = tuple[int, Line]  # index into the lines given, and the line


_GONE = Line("", (-(10**6), -(10**6), 0, 0))  # inside no region


def items(
    reader: str,
    lines: Sequence[Line],
    box: Box,
    kind: str | None = None,
    exclude: Sequence[Box] = (),
    frame: Frame | None = None,
) -> list[Any]:
    """The region's items as the reader makes them: listread Items for a list, dicts for
    the others (table, text block, row, field). Lines inside an exclude box (a region nested
    in this one, such as a compose box) are left out. frame: the pixels the lines were read
    from, for a thread's bubbles (core.bubbles)."""
    # Left out by moving them off screen, so refs still index the lines given.
    lines = [ln if not any(_inside([ln], b) for b in exclude) else _GONE for ln in lines]
    if reader == "list":
        if frame is not None and kind == "mails":
            # An inbox draws a divider under every mail, while a mail's rows are spaced as
            # unevenly as a meeting card or a wrapped preview makes them.
            cells = [p for p in panes.panes(frame, box) if p[2] >= box[2] / 2]
            return [_unread(frame, box, it) for it in listread.items(lines, box, kind, cells=cells)]
        found: list[bubbles.Bubble] = []
        view = None
        if frame is not None and kind == "messages":
            view = bubbles.viewport(frame, box)
            found = [
                b
                for b in bubbles.bubbles(frame, view, _line(_inside(lines, box)))
                if not any(_holds(e, b.box) for e in exclude)
            ]
        return listread.items(lines, box, kind or "entries", found, view)
    if reader == "table":
        t = table(_inside(lines, box))
        return [t] if t else []
    if reader == "form":
        return form(_inside(lines, box))
    if reader == "grid":
        return [
            {"text": clean(ln.text), "box": ln.box, "refs": [f"L{i}"]}
            for i, ln in _inside(lines, box)
            if ln.text.strip()
        ]
    return blocks(_inside(lines, box))


_BAR_STRIP = 30  # px from a list's left edge an unread bar lies within, short of an avatar


def _unread(frame: Frame, box: Box, it: listread.Item) -> listread.Item:
    """A mail with its unread mark from the bar at the list's left edge beside its rows
    (core.panes.left_bar), not from its bold subject: OCR reads weight unreliably."""
    w = min(_BAR_STRIP, it.box[0] - box[0])
    return replace(it, unread=panes.left_bar(frame, (box[0], it.box[1], w, it.box[3])))


_ADDRESSED = re.compile(r"^(?P<field>to|cc|bcc)\s*[:;]\s*(?P<value>.*)$", re.I)
# A presence dot or an avatar's initial OCR reads as a letter in front of a name.
_DOT = re.compile(r"^[A-Za-z0-9]\s+(?=\S\S)")
_SUBJECT = 1.2  # times the sender's text height a subject's text is at least
_HEAD_ROWS = 12  # rows from the top a header's To row is looked for in


def head(lines: Sequence[Line], box: Box) -> dict[str, str]:
    """The header of the message a reading pane shows, as far as the screen shows it:
    subject, from, to, cc, bcc, date. Generic mail layout: the subject in larger text at
    the top (a pane keeps it there while the rest scrolls), the sender's row, the `To:`
    row (and `Cc:`), the date at the right of one of those two. Without a To row near the
    top (scrolled off, or a thread) only the subject is given: the first row. A row of
    nothing but an avatar's initials is no row."""
    cells = _inside(lines, box)
    h = _height(cells)
    bands = [
        b
        for b in _bands(cells)
        if not all(_junk(ln, h) or len(ln.text.strip()) <= 2 for _, ln in b)
    ]
    if not bands:
        return {}
    out: dict[str, str] = {}
    to = next(
        (k for k, b in enumerate(bands[:_HEAD_ROWS]) if _ADDRESSED.match(_said(b)) and k > 0), None
    )
    if to is None:
        out["subject"] = _said(bands[0])
        return out
    sender = bands[to - 1]
    tall = max(ln.box[3] for _, ln in sender) * _SUBJECT
    subject = [b for b in bands[: to - 1] if max(ln.box[3] for _, ln in b) >= tall]
    out["subject"] = " ".join(_said(b) for b in (subject or bands[:1]))
    date = ""
    for b in (sender, bands[to]):
        for _, ln in b:
            t = clean(ln.text).strip()
            if not date and re.search(r"\d:\d\d", t) and listread.parse_when(t, datetime.now()):
                date = t
    shown = [_said([c for c in sender if clean(c[1].text).strip() != date])]
    out["from"] = _DOT.sub("", shown[0]).strip()
    for b in bands[to : to + 3]:
        if m := _ADDRESSED.match(_said([c for c in b if clean(c[1].text).strip() != date])):
            field = m["field"].lower()
            if field not in out:
                out[field] = _DOT.sub("", m["value"]).strip()
    if date:
        out["date"] = date
    return {k: v for k, v in out.items() if v}


def _said(band: Sequence[Cell]) -> str:
    return " ".join(" ".join(clean(ln.text) for _, ln in band).split())


def mapped(its: Sequence[Any], people: People, now: datetime) -> list[Any]:
    """A list's messages as the people map has them (listread.mapped: who, day, time as a
    clock), when there is a map; its as they are without one, or from another reader."""
    if not (people.people or people.chats) or not all(isinstance(i, listread.Item) for i in its):
        return list(its)
    return listread.mapped(its, people, now)


def _line(cells: Sequence[Cell]) -> int:
    """The least height of a bubble: half again a line's median height, past a glyph's
    tallest stroke (a parenthesis, an `l`) and under a one-line bubble with its padding."""
    hs = sorted(ln.box[3] for _, ln in cells) or [12]
    return int(1.5 * hs[len(hs) // 2])


def _holds(b: Box, r: Box) -> bool:
    cx, cy = r[0] + r[2] / 2, r[1] + r[3] / 2
    return b[0] <= cx < b[0] + b[2] and b[1] <= cy < b[1] + b[3]


def as_dicts(its: Sequence[Any]) -> list[dict[str, Any]]:
    return [it.as_dict() if hasattr(it, "as_dict") else it for it in its]


def plain(its: Sequence[Any]) -> list[dict[str, Any]]:
    """The items as an action's result holds them: concise."""
    return _concise(as_dicts(its))


def key(it: Any) -> str:
    """An item as two reads compare it: its fields but not where it is on screen, which
    moves when the list scrolls."""
    d = it.as_dict() if hasattr(it, "as_dict") else it
    plain = {k: v for k, v in d.items() if k not in ("box", "refs", "unsteady")}
    return fold(json.dumps(plain, sort_keys=True, ensure_ascii=False)).replace(" ", "")


def unsteady(its: Sequence[Any], again: Sequence[Any]) -> tuple[list[Any], int]:
    """its, each item a second look (again) did not read the same way marked
    `unsteady: true` (as a dict), and how many. Grouped reads ({region, items}) are marked
    item by item. A list still drawing, or half scrolled, reads differently a moment later:
    such an item may be garbled, or about to change."""
    flat = [i for g in again for i in g["items"]] if _grouped(again) else list(again)
    seen = {key(i) for i in flat}
    n = 0

    def mark(xs: Sequence[Any]) -> list[Any]:
        nonlocal n
        out: list[Any] = []
        for it in xs:
            if key(it) in seen:
                out.append(it)
            else:
                n += 1
                out.append(as_dicts([it])[0] | {"unsteady": True})
        return out

    if _grouped(its):
        return [g | {"items": mark(g["items"])} for g in its], n
    return mark(its), n


def _grouped(its: Sequence[Any]) -> bool:
    return bool(its) and isinstance(its[0], dict) and "items" in its[0] and "region" in its[0]


def item_text(it: Any) -> str:
    """An item's text, whatever its reader: a message's or entry's lines, a block's text, a
    table's cells, a field as `label: value`."""
    if isinstance(it, listread.Item):
        return "\n".join(t for t in (it.sender or it.title, it.subtitle, it.text) if t)
    if "table" in it:
        t = it["table"]
        return "\n".join("  ".join(r) for r in [t["header"], *t["rows"]] if any(r))
    if "label" in it:
        return f"{it['label']}: {it['value']}"
    return str(it.get("text", ""))


_TOLD = ("unread",)  # fields whose false is news: left out, they mean the pixels could not tell


def _concise(v: Any) -> Any:
    """v without refs, boxes and empty or false fields: what an item says, not where it sat
    on screen, which an agent reading it has no use for (detailed keeps them)."""
    if isinstance(v, dict):
        return {
            k: _concise(x)
            for k, x in v.items()
            if k not in ("refs", "box")
            and not ((x is False and k not in _TOLD) or x is None or x == "" or x == [])
        }
    if isinstance(v, list):
        return [_concise(x) for x in v]
    return v


def format_items(
    its: Sequence[Any], offset: int = 0, limit: int = 200, detailed: bool = False
) -> str:
    """The items as JSON inside the untrusted wrapper, paged as lines are. Concise leaves out
    refs, boxes and fields that are empty or false; detailed keeps every field."""
    page = as_dicts(its[offset : offset + limit])
    if not detailed:
        page = _concise(page)
    out = wrap_untrusted(json.dumps(page, separators=(",", ":")))
    end = offset + len(page)
    if end < len(its):
        out += f"\n[truncated: items {offset}-{end - 1} of {len(its)}; pass offset={end}]"
    return out


def _inside(lines: Sequence[Line], box: Box) -> list[Cell]:
    x0, y0, w, h = box
    return [
        (i, ln)
        for i, ln in enumerate(lines)
        if x0 <= ln.box[0] + ln.box[2] / 2 < x0 + w and y0 <= ln.box[1] + ln.box[3] / 2 < y0 + h
    ]


def _height(cells: Sequence[Cell]) -> float:
    hs = sorted(ln.box[3] for _, ln in cells)
    return float(hs[len(hs) // 2]) if hs else 12.0


def _bands(cells: Sequence[Cell]) -> list[list[Cell]]:
    """Rows of cells: a cell joins the row above when they overlap by half the smaller
    height; left to right inside a row."""
    out: list[list[Cell]] = []
    span = (0, 0)
    for c in sorted(cells, key=lambda c: (c[1].box[1], c[1].box[0])):
        top, bottom = c[1].box[1], c[1].box[1] + c[1].box[3]
        if out:
            overlap = min(bottom, span[1]) - max(top, span[0])
            if overlap >= 0.5 * min(c[1].box[3], span[1] - span[0]):
                out[-1].append(c)
                span = (min(top, span[0]), max(bottom, span[1]))
                continue
        out.append([c])
        span = (top, bottom)
    return [sorted(b, key=lambda c: c[1].box[0]) for b in out]


def _columns(cells: Sequence[Cell], h: float) -> list[int]:
    """Left edges of the columns: cells' left edges, those within a little of each other
    taken as one column (a cell's text starts a few pixels in, or not)."""
    tol = max(10.0, 0.8 * h)
    xs = sorted(ln.box[0] for _, ln in cells)
    cols: list[int] = []
    prev = None
    for x in xs:
        if prev is None or x - prev > tol:
            cols.append(x)
        prev = x
    return cols


def _col(x: int, cols: Sequence[int]) -> int:
    return max(i for i, c in enumerate(cols) if c <= x) if x >= cols[0] else 0


_DIGIT = re.compile(r"\d")


# Tables


@dataclass(frozen=True)
class Table:
    header: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]
    box: Box
    refs: tuple[int, ...]
    # The lines each cell of rows was made of, as indices into the lines given: where a
    # second reading of a line lands in the table.
    cells: tuple[tuple[tuple[int, ...], ...], ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "table": {"header": list(self.header), "rows": [list(r) for r in self.rows]},
            "box": self.box,
            "refs": [f"L{i}" for i in self.refs],
        }


def table(cells: Sequence[Cell]) -> Table | None:
    """The cells as a table. Columns are the cells' left edges lined up. Rows: when the first
    column holds a cell on most rows (an hour on a calendar, an ID in a queue), each of those
    starts a row that takes every cell starting below it and above the next, so a cell
    drawn a few pixels lower still lands in its row; the cells above the first are the
    header. Otherwise rows are the cells side by side, and the first row is the header when
    it has no digits and the rows below do."""
    if len(cells) < 2:
        return None
    h = _height(cells)
    # An icon or the edge of a drawn box reads as a glyph or two taller than the text
    # (`_l_`, `4`), and would start a column of its own.
    cells = [c for c in cells if not _junk(c[1], h)]
    if len(cells) < 2:
        return None
    cols = _columns(cells, h)
    bands = _bands(cells)
    first = [c for c in cells if _col(c[1].box[0], cols) == 0]
    tops = [b[0][1].box[1] for b in _bands(first)]
    pitch = _pitch(tops, h)
    rows: list[list[Cell]]
    head: list[Cell] = []
    if len(cols) >= 2 and len(tops) >= 3 and (pitch or len(tops) >= 0.6 * len(bands)):
        slack = 0.5 * h
        if pitch:
            # Rows a fixed pitch apart: one for every pitch down to the last cell, so a row
            # whose first cell OCR missed (a faint hour) still holds its cells.
            last = max(c[1].box[1] for c in cells)
            top = tops[0]
            # Up too, while cells start in the upper part of the row above: the header sits
            # closer above the first row than that.
            while any(top - pitch - slack <= c[1].box[1] < top - pitch / 2 for c in cells):
                top -= pitch
            tops = [top + k * pitch for k in range(int((last - top + slack) // pitch) + 1)]
        rows = [[] for _ in tops]
        for c in cells:
            y = c[1].box[1]
            if y < tops[0] - slack:
                head.append(c)
                continue
            rows[max(i for i, t in enumerate(tops) if t - slack <= y)].append(c)
    else:
        rows = [list(b) for b in bands]
    grid = [_lay(r, cols) for r in rows]
    where = [_lay_refs(r, cols) for r in rows]
    header: list[str] = []
    if head:
        header = _lay(head, cols)
    elif len(grid) >= 2 and _looks_header(grid[0], grid[1:]):
        header, grid, where = grid[0], grid[1:], where[1:]
    kept = [(r, w) for r, w in zip(grid, where, strict=True) if any(r)]
    # A column every kept row and the header leave empty (the left edge of a cell in a row
    # dropped as empty, an icon's column) says nothing.
    used = [
        k
        for k in range(len(cols))
        if (header and k < len(header) and header[k]) or any(r[k] for r, _ in kept)
    ]
    return Table(
        tuple(header[k] for k in used) if header else (),
        tuple(tuple(r[k] for k in used) for r, _ in kept),
        union(ln.box for _, ln in cells),
        tuple(sorted(i for i, _ in cells)),
        tuple(tuple(w[k] for k in used) for _, w in kept),
    )


def largest_table(cells: Sequence[Cell]) -> Table | None:
    """The table with the most lines among the blocks of cells (a grid among a page's other
    text: a query above it, a pager under it); None when no rows line up as one."""
    by = dict(cells)
    found = [b for b in blocks(cells) if "table" in b]
    if not found:
        return None
    best = max(found, key=lambda b: len(b["refs"]))
    return table([(k, by[k]) for k in (int(r[1:]) for r in best["refs"])])


def _junk(ln: Line, h: float) -> bool:
    t = ln.text.strip()
    return len(t) <= 3 and (ln.box[3] > 1.3 * h or 2 * sum(ch.isalnum() for ch in t) < len(t))


def _pitch(tops: Sequence[float], h: float) -> float | None:
    """The fixed distance between rows when the first column's cells are spaced by whole
    multiples of one (within 15%) taller than a line and a half; None otherwise."""
    diffs = [b - a for a, b in zip(tops, tops[1:], strict=False)]
    if len(diffs) < 2:
        return None
    p = min(diffs)
    if p < 1.5 * h or any(abs(d / p - round(d / p)) > 0.15 for d in diffs):
        return None
    fit = [(t - tops[0]) / round((t - tops[0]) / p) for t in tops[1:]]
    return sum(fit) / len(fit)


def _lay(cells: Sequence[Cell], cols: Sequence[int]) -> list[str]:
    out = [""] * len(cols)
    for _, ln in sorted(cells, key=lambda c: (c[1].box[1], c[1].box[0])):
        k = _col(ln.box[0], cols)
        t = " ".join(clean(ln.text).split())
        out[k] = f"{out[k]} {t}" if out[k] else t
    return out


def _lay_refs(cells: Sequence[Cell], cols: Sequence[int]) -> list[tuple[int, ...]]:
    """Which lines _lay put in each column."""
    out: list[list[int]] = [[] for _ in cols]
    for i, ln in cells:
        out[_col(ln.box[0], cols)].append(i)
    return [tuple(sorted(c)) for c in out]


def _looks_header(first: Sequence[str], body: Sequence[Sequence[str]]) -> bool:
    filled = [t for t in first if t]
    if len(filled) < 2 or any(_DIGIT.search(t) for t in filled):
        return False
    with_digits = sum(any(_DIGIT.search(t) for t in row) for row in body)
    return with_digits * 3 >= len(body)


# Text, with any tables in it


def blocks(cells: Sequence[Cell]) -> list[dict[str, Any]]:
    """Blocks of text a blank of more than a line apart, and the tables among them: runs of
    three or more rows of two or more cells whose columns mostly line up."""
    if not cells:
        return []
    h = _height(cells)
    bands = _bands(cells)
    out: list[dict[str, Any]] = []
    i = 0
    block: list[list[Cell]] = []

    def flush() -> None:
        if block:
            flat = [c for b in block for c in b]
            out.append(
                {
                    "text": "\n".join(_joined(b) for b in block),
                    "box": union(ln.box for _, ln in flat),
                    "refs": [f"L{k}" for k in sorted(k for k, _ in flat)],
                }
            )
            block.clear()

    while i < len(bands):
        run = _table_run(bands, i, h)
        if run:
            flush()
            t = table([c for b in bands[i : i + run] for c in b])
            if t:
                out.append(t.as_dict())
            i += run
            continue
        b = bands[i]
        if block:
            prev = block[-1]
            gap = min(ln.box[1] for _, ln in b) - max(ln.box[1] + ln.box[3] for _, ln in prev)
            if gap > h:
                flush()
        block.append(b)
        i += 1
    flush()
    return out


def _joined(band: Sequence[Cell]) -> str:
    return " ".join(" ".join(clean(ln.text).split()) for _, ln in band)


def _table_run(bands: Sequence[Sequence[Cell]], i: int, h: float) -> int:
    """How many rows from bands[i] on make a table: rows of two or more cells in a row,
    with at least two columns that most of them have a cell in. 0 when under three."""
    n = 0
    while i + n < len(bands) and len(bands[i + n]) >= 2:
        n += 1
    while n >= 3:
        run = bands[i : i + n]
        cols = _columns([c for b in run for c in b], h)
        hits = [0] * len(cols)
        for b in run:
            for k in {_col(ln.box[0], cols) for _, ln in b}:
                hits[k] += 1
        if sum(x >= 0.6 * n for x in hits) >= 2:
            return n
        n -= 1
    return 0


# Forms


def form(cells: Sequence[Cell]) -> list[dict[str, Any]]:
    """Label and value pairs: a row `Label: value`, a row of a label and its value beside it
    (the labels' column), or a label alone with its value on the row below."""
    out: list[dict[str, Any]] = []
    waiting: dict[str, Any] | None = None
    for b in _bands(cells):
        texts = [" ".join(clean(ln.text).split()) for _, ln in b]
        refs = [f"L{k}" for k, _ in b]
        box = union(ln.box for _, ln in b)
        if len(texts) >= 2:
            label, value = texts[0].rstrip(":").strip(), " ".join(texts[1:])
        elif m := re.fullmatch(r"([^:]{1,40}?)\s*:\s*(.*)", texts[0]):
            label, value = m[1], m[2]
        elif waiting is not None:
            waiting["value"] = texts[0]
            waiting["refs"] += refs
            waiting["box"] = union((waiting["box"], box))
            waiting = None
            continue
        else:
            label, value = texts[0], ""
        field = {"label": label, "value": value, "box": box, "refs": refs}
        out.append(field)
        waiting = field if not value else None
    return out
