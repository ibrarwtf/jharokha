"""Items in a list-like region: the messages of a chat thread, the entries of a chat list, the
mails of an inbox. OCR gives rows of text; an agent wants who said what, and when.

Grouping rules, all of them:
- Rows: lines whose centres lie inside the region, joined left to right when their vertical
  centres are within half a line height.
- Junk: a line of two characters or fewer is an icon (OCR reads them as `o`, `9`, `0)`),
  unless it is alone in its row, all digits, and starts where the row above starts, or it
  is all a tinted bubble holds (`ok`).
- messages (a thread): its boundaries are the bubbles (core.bubbles, from the pixels):
  rows whose centres lie in one bubble are one message, on the side the bubble is on, and a
  row in another bubble starts the next, the sender's next message under the same header,
  without a time of its own. Rows inside a bubble that lies inside a larger one (a card, a
  quote, a picture in a message) stay with the outer one's message. A row outside any
  bubble starting past 25% of the region's width is your own side. `Name dd/mm hh:mm` at
  the left after a blank of most of a line (or first) starts someone else's message (yours
  when the name is You); a bare `dd/mm hh:mm` on your side starts one of yours (`1148` too,
  its colon lost, when it ends where your other stamps end). A name-and-time row indented
  16 px past the message's start (or any on your side) opens a quote, which takes the rows
  at its indent until one starts left of it. Rows before any header are a message cut at
  the region's top. A row switching sides starts a new message. Without the pixels (no
  bubbles) only headers, stamps and sides split a thread.
- Rows reaching past the viewport's top or bottom (the part of the region that scrolls
  under the app's bars) are partly hidden and left out. A bubble the viewport's edge cuts is
  a message marked `cut` (its top is hidden) or `below` (its bottom is): one with no row
  OCR could read is still there, with empty text, for the next scroll to complete.
- A bordered (unfilled) bubble whose own rows are too few for its height is a picture: the
  rows inside it are what OCR made of the picture and are dropped. A bubble at least three
  lines tall holding no rows is an image-only message with empty text: the bare stamp or
  header just above gives it its time, and the next pictures stacked under that stamp are
  messages without a time of their own. A row `Edited` under a bubble is no text.
- An event row on the others' side, a stamp followed by text after a blank (`dd/mm hh:mm
  Meeting ended 16m`, `hh:mm Call ended`, an icon read as junk in front), is an item of its
  own from SYSTEM, at that stamp. With the pixels, any row on the others' side outside
  every bubble is a notice from SYSTEM too (someone joined, a recording saved), without a
  time unless it has a stamp, and never joins a message; its wrapped rest, closer than a
  line below, joins it. A quote drawn in a box of its own ends where the box does. Short
  lines side by side, each in a bordered box a line tall, are the replies the app
  suggests, no message. Boxes without rows side by side are one picture.
- A date alone on a row, centred (`Yesterday`, `Monday`, `21 March`), divides a thread
  by day: the messages after it whose time has no date get it in front (`Yesterday 14:05`).
  A read marker alone and centred (`Last read`, `New messages`) is no message.
- entries, mails (a list): a section header (`Today`, `v Chats`, ...) starts a section; the
  rows between are split at the larger of two kinds of step from one row's top to the next
  (inside an item, between items); with one kind only, each row is an item. Where the
  app draws a divider between items (an inbox) and the pixels are given, the dividers split
  them instead: a meeting card or a wrapped preview spaces a mail's rows unevenly; an item
  whose cell runs to the region's top or bottom is marked `cut` or `below`. Rows are
  title, subtitle, then text; a date or time at the right edge is the item's time.
- Names lose avatar initials glued in front (`AA Ana Alder`); a trailing `..`, `...` or `…`
  on a name, title or subtitle is cut off and the item marked truncated.

Numeric dates are day first (dd/mm), as most locales outside the US print them; month
names are read either way round (`21 March`, `Mar 21`)."""

from __future__ import annotations

import difflib
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any

from jharokha.core.bubbles import Bubble
from jharokha.core.models import Box, Line, union
from jharokha.core.people import People
from jharokha.core.text import clean, normalize

KINDS = ("messages", "entries", "mails")

_DAYS = "monday|tuesday|wednesday|thursday|friday|saturday|sunday|mon|tue|wed|thu|fri|sat|sun"
_MONTHS = (
    "january|february|march|april|may|june|july|august|september|october|november|december"
    "|jan|feb|mar|apr|jun|jul|aug|sept|sep|oct|nov|dec"
)
_YEAR = r"(?:,?\s+\d{4})?"
_DATE = (
    rf"\d{{1,2}}/\d{{1,2}}(?:/\d{{2,4}})?"
    rf"|\d{{1,2}}\s+(?:{_MONTHS})\b\.?{_YEAR}"
    rf"|(?:{_MONTHS})\.?\s+\d{{1,2}}\b{_YEAR}"
)
_CLOCK = r"\d{1,2}:\d{2}"
_DAYPART = rf"(?:(?:{_DAYS}),?\s+)?(?:{_DATE})|yesterday|today|(?:{_DAYS})\b"
# A message header always has a clock; a list may show only a date or a day.
_STAMP = rf"(?:(?:{_DAYPART})\s+)?{_CLOCK}"
_WHEN = rf"{_STAMP}|{_DAYPART}"
_IS_STAMP = re.compile(_STAMP, re.I)
_IS_WHEN = re.compile(_WHEN, re.I)
_IS_DAY = re.compile(_DAYPART, re.I)
_YOU = ("you", "me")
_CENTRED = 0.1  # of the region's width: how far off its middle a day divider may sit
_TAIL = re.compile(rf"\s(?P<when>{_WHEN})$", re.I)
_HEADER = re.compile(rf"^(?P<name>\D+?)\s+(?P<when>{_STAMP})$", re.I)
# Lazy junk: `Thu 19:48 Call ended` keeps its day rather than losing it as an icon.
# The junk in front is an icon read as one character (`o`), or as digits or symbols: a word
# of small letters is text (`at 14:30 works for me`).
_EVENT = re.compile(
    rf"^(?:(?:\S|(?-i:[^\sa-z]{{2,3}}))\s+)??(?P<when>{_STAMP})\s+(?P<text>[^\W\d_].*)$",
    re.I,
)
SYSTEM = "system"  # the sender of a thread's event rows: calls and meetings
_MARKER = re.compile(r"(?:last read|new messages?|unread messages?)", re.I)
_AVATAR = re.compile(r"^[A-Z]{2}\s+(?=[A-Z][a-z])")
# A quote's avatar reads as one letter in front of the name.
_BADGE = re.compile(r"^[A-Za-z0-9]\s+(?=[A-Z])")
_ELLIPSIS = re.compile(r"\s*(?:\.{2,}|…)$")
_EDITED = re.compile(r"\s+Edited$", re.I)
_YEAR_IN = re.compile(r"/\d{4}\b")
_AVATAR_TOKEN = re.compile(r"^\S{1,4}\s+")
_SECTION = re.compile(
    r"^(?:[v>›⌄]\s+(?P<any>[A-Z][\w &'-]{0,30})|(?P<known>today|yesterday|this week|last week"
    r"|this month|last month|older|pinned|favourites|favorites|chats|recent|unread"
    r"|teams and channels))$",
    re.I,
)
_ALONE = 2.0  # text heights from one row's top to the next's beyond which they are two entries
# Of the region's width. In Teams, others' text at 13%, the quotes inside their messages up
# to 20%, your own bubbles from 32%.
_OWN_SIDE = 0.25
# A bubble's fill starts a padding before its text: others' bubbles from 8% (12% beside an
# avatar), your own from 22%.
_OWN_BUBBLE = 0.15
_RIGHT_EDGE = 0.15  # of the region's width
_QUOTE_INDENT = 16  # px past the message's start
_ALIGN = 8  # px: rows that start this close start together
_TOUCH = 3  # px a box found along a picture's own edge (or its shadow) may run past it
# A clock whose colon OCR lost (`1148`): too small a mark at a stamp's size.
_BARE_CLOCK = re.compile(rf"(?P<day>(?:{_DAYPART})\s+)?(?:[01]?\d|2[0-3])[0-5]\d", re.I)
_TAIL_SLACK = 4  # items before a screen's worth that a merge still searches
_EDGE = 2  # px: a divided cell this close to the region's top or bottom runs on past it
# Line heights of height a picture gives each row of its own: text sits a pitch apart, and a
# card or quote box adds little padding, while OCR finds a word or two in a whole picture.
_SPARSE = 3
_PICTURE = 3  # line heights: the shortest bubble without rows that is a picture
_LINE = 16  # px: a line's height in a thread whose lines OCR read none of
# Line heights of blank under a notice that its wrapped rest leaves: the next notice is a
# line or more apart.
_WRAP = 0.6


def _said(
    sender: str, time: str, text: str, who: str | None, day: str, clock: str
) -> dict[str, object]:
    """A message or quote as a dict: as the screen shows it, or, mapped, who and day added
    and the time as its clock."""
    if who is None:
        return {"sender": sender, "time": time, "text": text}
    return {"who": who, "sender": sender, "day": day, "time": clock, "text": text}


@dataclass(frozen=True)
class Quote:
    sender: str
    time: str
    text: str
    # Set by mapped(), as on Item.
    who: str | None = None
    day: str = ""
    clock: str = ""


@dataclass(frozen=True)
class Item:
    """One message, list entry or mail. refs index the lines given to items(); box and refs
    are from the read the item was kept from."""

    kind: str  # message, entry, mail
    box: Box
    refs: tuple[int, ...]
    time: str = ""
    sender: str = ""
    text: str = ""
    own: bool = False
    quote: Quote | None = None
    title: str = ""
    subtitle: str = ""
    section: str = ""
    truncated: bool = False
    cut: bool = False  # began above the region's top
    below: bool = False  # goes on below the region's bottom
    # A message as mapped() sets it with a people map, None and empty without one: time
    # stays the screen's stamp, which since, upto and the merge go by.
    who: str | None = None
    day: str = ""
    clock: str = ""
    # A mail's unread mark as the pixels show it (core.panes.left_bar); None when they
    # cannot tell, or were not given.
    unread: bool | None = None

    def as_dict(self) -> dict[str, object]:
        if self.kind == "message":
            sender = self.sender or ("me" if self.own else "")
            out: dict[str, object] = _said(
                sender, self.time, self.text, self.who, self.day, self.clock
            )
            if q := self.quote:
                out["quote"] = _said(q.sender, q.time, q.text, q.who, q.day, q.clock)
        else:
            out = {"title": self.title, "subtitle": self.subtitle, "time": self.time}
            if self.text:
                out["text"] = self.text
            if self.section:
                out["section"] = self.section
            if self.unread is not None:
                out["unread"] = self.unread
        if self.truncated:
            out["truncated"] = True
        if self.cut:
            out["cut"] = True
        if self.below:
            out["below"] = True
        out["box"] = self.box
        out["refs"] = [f"L{i}" for i in self.refs]
        return out


def items(
    lines: list[Line],
    box: Box,
    kind: str,
    bubbles: Sequence[Bubble] = (),
    view: Box | None = None,
    cells: Sequence[Box] = (),
) -> list[Item]:
    """The items in the region box: kind is messages (a chat thread), entries (a chat list or
    any list) or mails (an inbox). bubbles: the thread's bubbles from the pixels
    (core.bubbles), for messages; view: the part of box its messages scroll in
    (core.bubbles.viewport), box itself when not given. cells: for a list, the boxes stacked
    down the region that the app draws dividers between (core.panes), one item each when
    rows fall in two or more of them. See the module docstring for how lines become items."""
    if kind not in KINDS:
        raise ValueError(f"kind must be one of {', '.join(KINDS)}, not {kind!r}")
    if kind != "messages":
        rows = _rows(lines, box)
        return _listed(rows, box, kind, cells) if rows else []
    tinted = [b.box for b in bubbles if b.filled]
    rows = _rows(lines, box, view or box, tinted)
    return _messages(rows, box, bubbles) if rows or bubbles else []


@dataclass
class _Row:
    parts: list[tuple[int, Line]]

    @property
    def box(self) -> Box:
        return union(ln.box for _, ln in self.parts)

    @property
    def text(self) -> str:
        return _text(ln for _, ln in self.parts)


def _text(lines: Iterable[Line]) -> str:
    s = " ".join(" ".join(clean(ln.text) for ln in lines).split())
    s = _CLOCKISH.sub(lambda m: m.group().translate(_CLOCK_FOLD), s)
    s = _DAY_CLOCK.sub(r"\1\2\3:\4\5", s)
    return _SPLIT_CLOCK.sub(r"\1\2", s)


# A clock with digits OCR read as letters (`10:5g`, `g:ll`), which would otherwise not start
# a message. No word is made of these letters around a colon.
_CLOCKISH = re.compile(r"(?<!\S)[\dOoIl|gq]{1,2}:[\dOoIl|gq]{2}(?!\S)")
_CLOCK_FOLD = str.maketrans("OoIl|gq", "0011199")
# A header's clock OCR split after its first digit (`Ana Alder 1 5:09`), at the end of a row
# as a stamp ends one.
_SPLIT_CLOCK = re.compile(r"(?<=[^\d\s] )([12]) (\d:[0-5]\d)$")
# The same split after a day, where an event's text follows the clock (`Monday 1 3:31 Meeting
# ended`), the colon set apart (`Yesterday 21 :34`) or the minutes split (`Friday 14:1 1`).
_DAY_CLOCK = re.compile(
    rf"\b((?:{_DAYS}|yesterday|today)\s)([12]?)\s?(\d)\s?:\s?([0-5])\s?(\d)\b", re.I
)


def _rows(
    lines: list[Line], box: Box, clip: Box | None = None, tinted: Sequence[Box] = ()
) -> list[_Row]:
    """clip: the viewport the region's lines scroll in under the app's own bars: a line
    reaching past its top or bottom is partly hidden and reads as garbage (`men we neea 10`);
    the next scroll shows it whole. tinted: bubbles a line alone in is text however short
    (`ok`), where elsewhere it would be an icon."""
    x0, y0, w, h = box
    cy0, cy1 = (clip[1], clip[1] + clip[3]) if clip else (y0, y0 + h)
    inside = sorted(
        (
            (i, ln)
            for i, ln in enumerate(lines)
            if x0 <= ln.box[0] + ln.box[2] / 2 < x0 + w
            and y0 <= ln.box[1] + ln.box[3] / 2 < y0 + h
            and not (clip and (ln.box[1] < cy0 or ln.box[1] + ln.box[3] > cy1))
        ),
        key=lambda p: p[1].box[1],
    )
    grouped: list[list[tuple[int, Line]]] = []
    for p in inside:
        b = p[1].box
        if grouped:
            q = grouped[-1][-1][1].box
            if abs(b[1] + b[3] / 2 - (q[1] + q[3] / 2)) < max(b[3], q[3]) / 2:
                grouped[-1].append(p)
                continue
        grouped.append([p])
    out: list[_Row] = []
    for parts in grouped:
        parts.sort(key=lambda p: p[1].box[0])
        keep = [p for p in parts if len(clean(p[1].text).strip()) > 2]
        if not keep and len(parts) == 1:
            ln = parts[0][1]
            aligned = bool(out) and abs(ln.box[0] - out[-1].box[0]) <= _ALIGN
            if aligned and clean(ln.text).strip().isdigit():
                keep = parts
        if not keep and _alone(parts, inside, tinted):
            keep = parts
        if keep:
            out.append(_Row(keep))
    return out


def _alone(
    parts: list[tuple[int, Line]], lines: list[tuple[int, Line]], tinted: Sequence[Box]
) -> bool:
    """Whether parts lie wholly inside a tinted bubble no other line is in: a message of a
    word or two. An avatar's presence dot read as `0` reaches past the bubble's side."""
    mine = {i for i, _ in parts}
    for b in tinted:
        if all(_inside_box(ln.box, b) for _, ln in parts) and not any(
            i not in mine and _holds(b, ln.box) for i, ln in lines
        ):
            return True
    return False


def _inside_box(a: Box, b: Box) -> bool:
    return (
        b[0] <= a[0] and b[1] <= a[1] and a[0] + a[2] <= b[0] + b[2] and a[1] + a[3] <= b[1] + b[3]
    )


def _median_height(rows: list[_Row]) -> int:
    hs = sorted(r.box[3] for r in rows)
    return hs[len(hs) // 2]


def _name(s: str) -> tuple[str, bool]:
    s = _AVATAR.sub("", s.strip())
    cut = _ELLIPSIS.sub("", s)
    return cut, cut != s


@dataclass
class _Draft:
    own: bool
    x: int
    cut: bool = False
    below: bool = False
    sender: str = ""
    time: str = ""
    rows: list[_Row] = field(default_factory=list)
    text: list[str] = field(default_factory=list)
    quote: tuple[str, str] | None = None
    quote_x: int = 0
    quote_text: list[str] = field(default_factory=list)
    quoting: bool = False
    truncated: bool = False
    you: bool = False  # a header named You on the other side
    bubble: int | None = None  # the bubble its rows are in
    pictures: list[Box] = field(default_factory=list)  # its own, without text
    quote_card: Box | None = None  # the bordered box its quote is drawn in, when found

    def item(self) -> Item:
        quote = None
        if self.quote:
            quote = Quote(self.quote[0], self.quote[1], "\n".join(self.quote_text))
        refs = tuple(sorted(i for r in self.rows for i, _ in r.parts))
        return Item(
            "message",
            union([r.box for r in self.rows] + self.pictures),
            refs,
            time=self.time,
            sender=self.sender,
            text="\n".join(self.text),
            own=self.own or self.you,
            quote=quote,
            truncated=self.truncated,
            cut=self.cut,
            below=self.below,
        )


def _dated(when: str, day: str) -> str:
    """when with the day of the divider above it, unless it has a day of its own."""
    return f"{day} {when}" if day and re.fullmatch(_CLOCK, when) else when


def _right(r: _Row) -> int:
    return r.box[0] + r.box[2]


def _stamp_edges(rows: list[_Row], side: float) -> list[int]:
    """Where your stamps end: right-aligned above your bubbles, past the text in them."""
    return [_right(r) for r in rows if r.box[0] > side and _IS_STAMP.fullmatch(r.text)]


def _holds(b: Box, r: Box) -> bool:
    """Whether r's centre lies in b."""
    cx, cy = r[0] + r[2] / 2, r[1] + r[3] / 2
    return b[0] <= cx < b[0] + b[2] and b[1] <= cy < b[1] + b[3]


def _within(a: Box, b: Box) -> bool:
    """Whether a lies inside b, and is not b. A side found along a picture's own edge may
    run a pixel or two past it."""
    e = _TOUCH
    return (
        a != b
        and b[0] - e <= a[0]
        and b[1] - e <= a[1]
        and a[0] + a[2] <= b[0] + b[2] + e
        and a[1] + a[3] <= b[1] + b[3] + e
        and a[2] * a[3] < b[2] * b[3]
    )


def _bubbled(
    rows: list[_Row], bubbles: Sequence[Bubble], h: int
) -> tuple[list[_Row], list[int | None], list[int]]:
    """rows without those OCR read out of a picture, the outermost bubble each one left is
    in (an index into bubbles), and the outermost bubbles that hold none of them and are tall
    enough to be a picture."""
    boxes = [b.box for b in bubbles]
    outer = [i for i, b in enumerate(boxes) if not any(_within(b, o) for o in boxes)]
    holders = [[i for i, b in enumerate(boxes) if _holds(b, r.box)] for r in rows]
    innermost = [min(hs, key=lambda i: boxes[i][2] * boxes[i][3]) if hs else None for hs in holders]
    pictures = set()
    for i, (b, filled, _) in enumerate(bubbles):
        if filled:
            continue
        own = sum(k == i for k in innermost)
        inside = [c for c in boxes if _within(c, b)]
        # Height its own rows could fill: not what a bubble across it takes (a picture or a
        # card above its text); one beside text leaves the rows their height.
        free = b[3] - sum(
            c[3] for c in inside if 3 * c[2] >= 2 * b[2] and not any(_within(c, o) for o in inside)
        )
        # A card's shadow bounds a second box a few pixels out: the room between the two
        # is too little for any picture.
        if _PICTURE * h <= free and own * _SPARSE * h < free:
            pictures.add(i)
    keep = [k for k, hs in enumerate(holders) if not pictures.intersection(hs)]
    where = [next((i for i in outer if i in holders[k]), None) for k in keep]
    # A bubble the viewport cuts shows too little of its rows for OCR to read: it is
    # still a message, cut.
    empty = [i for i in outer if i not in where and (boxes[i][3] >= _PICTURE * h or bubbles[i].cut)]
    return [rows[k] for k in keep], where, empty


def _stamp_only(d: _Draft, stamps: list[int]) -> bool:
    """Whether a message of yours is only rows ending where your stamps end: a stamp OCR
    spoiled (`Thursday 1 1`), the header of the bubble below, not a message of its own."""
    return (
        d.own
        and d.bubble is None
        and bool(d.rows)
        and all(any(abs(e - _right(r)) <= _ALIGN for e in stamps) for r in d.rows)
    )


def _innermost(bubbles: Sequence[Bubble], b: Box) -> Bubble | None:
    held = [x for x in bubbles if _holds(x.box, b)]
    return min(held, key=lambda x: x.box[2] * x.box[3]) if held else None


def _chips(r: _Row, bubbles: Sequence[Bubble], h: int) -> bool:
    """Whether a row is the replies the app suggests under the last message: two or more
    short lines, each in a bordered box a line tall. A message's bubble is filled."""
    if len(r.parts) < 2:
        return False
    for _, ln in r.parts:
        b = _innermost(bubbles, ln.box)
        if b is None or b.filled or b.box[3] > 2 * h:
            return False
    return True


def _card(r: _Row, bubbles: Sequence[Bubble], bub: int | None) -> Box | None:
    """The bordered box inside its message's bubble a quote's header row is in: the quote
    ends where that box does, though the message's text below starts at the same indent."""
    b = _innermost(bubbles, r.box)
    if b is None or b.filled or (bub is not None and b.box == bubbles[bub].box):
        return None
    return b.box


def _messages(rows: list[_Row], box: Box, bubbles: Sequence[Bubble] = ()) -> list[Item]:
    side = box[0] + _OWN_SIDE * box[2]
    bubble_side = box[0] + _OWN_BUBBLE * box[2]
    middle = box[0] + box[2] / 2
    h = _median_height(rows) if rows else _LINE
    where: list[int | None] = [None] * len(rows)
    empty: list[int] = []
    if bubbles:
        rows, where, empty = _bubbled(rows, bubbles, h)
        if not rows and not empty:
            return []
        h = _median_height(rows) if rows else h
    drafts: list[_Draft] = []
    cur: _Draft | None = None
    system: _Draft | None = None  # the event or notice row just above, for its wrapped rest
    above: int | None = None
    day = ""
    stamps = _stamp_edges(rows, side)
    stream: list[tuple[_Row | None, int | None]] = [*zip(rows, where, strict=True)]
    stream += [(None, i) for i in empty]
    stream.sort(key=lambda p: p[0].box[1] if p[0] is not None else bubbles[p[1] or 0].box[1])
    for r, bub in stream:
        if r is None:
            assert bub is not None
            pic = bubbles[bub].box
            own = pic[0] > bubble_side
            above = pic[1] + pic[3]
            system = None
            if (
                cur is not None
                and cur.own == own
                and cur.pictures
                and pic[1] < max(p[1] + p[3] for p in cur.pictures)
            ):
                # Beside one already there: a picture whose own edges and shades bound
                # several boxes, or pictures sent side by side. Messages stack, never sit
                # side by side.
                cur.pictures.append(pic)
                continue
            if not (
                cur is not None
                and cur.own == own
                and not cur.text
                and not cur.pictures
                and not cur.quote
                and (cur.time or cur.sender)
            ):
                # The next picture under the same stamp or header has no time of its own.
                same = cur is not None and cur.own == own
                sender = cur.sender if cur is not None and same else ""
                you = cur.you if cur is not None and same else False
                cur = _Draft(own=own, x=pic[0], sender=sender, you=you, cut=not drafts)
                drafts.append(cur)
            cur.pictures.append(pic)
            cur.bubble = bub
            continue
        x, t = r.box[0], _EDITED.sub("", r.text)
        if not t or t.casefold() == "edited":
            continue  # the mark under a bubble whose message was changed
        gap = r.box[1] - above if above is not None else None
        above = r.box[1] + r.box[3]
        last_system, system = system, None
        # In the bubble the message above is in: part of that message, whatever the gap.
        held = bub is not None and cur is not None and cur.bubble == bub
        if bubbles and not held and _chips(r, bubbles, h):
            continue
        if (
            x > side
            and _BARE_CLOCK.fullmatch(t)
            and any(abs(e - _right(r)) <= _ALIGN for e in stamps)
        ):
            # A stamp of yours whose colon OCR lost, ending where your stamps end, its day
            # in front or not.
            t = f"{t[:-2]}:{t[-2:]}"
        centred = abs(x + r.box[2] / 2 - middle) <= _CENTRED * box[2] and x > side
        if not held and centred and _IS_DAY.fullmatch(t):
            day, cur = t, None
            continue
        if not held and centred and _MARKER.fullmatch(t):
            continue
        # A bubble is on one side as a whole, wherever a row in it starts.
        own = bubbles[bub].box[0] > bubble_side if bub is not None else x > side
        event = _EVENT.match(t)
        if not held and event and not own and (gap is None or gap >= 0.8 * h):
            when = _dated(event["when"], day)
            ev = _Draft(own=False, x=x, sender=SYSTEM, time=when, text=[event["text"]])
            ev.rows.append(r)
            drafts.append(ev)
            # One row: what follows has a header of its own, or is no part of the event.
            cur, system = None, ev
            continue
        if not held and own and _IS_STAMP.fullmatch(t):
            cur = _Draft(own=True, x=x, time=_dated(t, day))
            drafts.append(cur)
            cur.rows.append(r)
            continue
        badge = _BADGE.match(t)
        head = (badge and _HEADER.match(t[badge.end() :])) or _HEADER.match(t)
        head = head if head and len(head["name"].split()) <= 5 else None
        # A quote's header has the year (14/03/2030 10:49), a message's never does: a quote
        # whose message began above the region's top is still a quote.
        quoted = bool(head and _YEAR_IN.search(head["when"]))
        indented = cur is not None and not cur.own and x >= cur.x + _QUOTE_INDENT
        if head and (own or quoted or indented):
            if not held and (
                cur is None or (own and (not cur.own or cur.quote)) or (quoted and cur.quote)
            ):
                cur = _Draft(own=own, x=x, cut=not drafts)
                drafts.append(cur)
            assert cur is not None
            if cur.quote is None:
                name, trunc = _name(head["name"])
                cur.quote, cur.quote_x, cur.quoting = (name, head["when"]), x, True
                cur.quote_card = _card(r, bubbles, bub)
                cur.truncated |= trunc
                cur.rows.append(r)
                cur.bubble = bub if bub is not None else cur.bubble
                continue
        if not held and head and not own and (gap is None or gap >= 0.8 * h):
            name, trunc = _name(head["name"])
            when = _dated(head["when"], day)
            you = name.casefold() in _YOU
            cur = _Draft(own=False, x=x, sender=name, time=when, truncated=trunc, you=you)
            drafts.append(cur)
            cur.rows.append(r)
            continue
        if (
            cur is not None
            and cur.quoting
            and own == cur.own
            and x >= cur.quote_x - _ALIGN
            and (cur.quote_card is None or _holds(cur.quote_card, r.box))
        ):
            cur.quote_text.append(t)
            cur.rows.append(r)
            continue
        # Not a row the viewport's edge cuts (shorter than a line), nor the first one right
        # under the region's top: the rest of a message scrolled up, its bubble hidden.
        first = not any(d.rows for d in drafts)
        whole = r.box[3] >= _WRAP * h and not (first and r.box[1] < box[1] + 2 * h)
        if bubbles and bub is None and not own and whole:
            # Outside every bubble on the others' side: a notice of the app's own (someone
            # joined or was added, a recording saved, an out of office), never a message's
            # text. Its wrapped rest follows it closer than the next notice does.
            if last_system is not None and gap is not None and gap <= _WRAP * h:
                system = last_system
                system.text.append(t)
            else:
                system = _Draft(own=False, x=x, sender=SYSTEM, text=[t])
                drafts.append(system)
            system.rows.append(r)
            cur = None
            continue
        if held:
            pass
        elif cur is None or own != cur.own:
            cur = _Draft(own=own, x=x, cut=not drafts)
            drafts.append(cur)
        elif bub is not None and (cur.text or cur.pictures) and not _stamp_only(cur, stamps):
            # The sender's next message under the same header: a bubble of its own. Rows
            # above it outside any bubble were one whose fill went unseen (under a toolbar).
            cur = _Draft(own=cur.own, x=cur.x, sender=cur.sender, you=cur.you)
            drafts.append(cur)
        assert cur is not None
        if not own and not cur.text and cur.sender and x < cur.x - _ALIGN:
            # The sender's avatar sits left of the header's column, beside the first row:
            # its initials, or what OCR makes of a photo, are no part of the text.
            t = _AVATAR_TOKEN.sub("", t)
        cur.quoting = False
        cur.text.append(t)
        cur.rows.append(r)
        cur.bubble = bub if bub is not None else cur.bubble
    for d in drafts:
        edge = bubbles[d.bubble].cut if d.bubble is not None else ""
        d.cut |= edge in ("top", "both") and not (d.sender or d.time)
        d.below |= edge in ("bottom", "both")
    return [d.item() for d in drafts]


def _step(above: _Row, row: _Row) -> int:
    """How far below the row above a row starts. Top to top, not the blank between: a blank
    moves with every descender and ascender in the row above (9 to 18 px between rows 22 px
    apart in one inbox), the tops by a pixel or two."""
    return row.box[1] - above.box[1]


def _split_gap(gaps: list[int]) -> float:
    """The step from which rows belong to different items: midway across the widest jump
    between step sizes when the wide ones are clearly wider, else any step."""
    s = sorted(max(0, g) for g in gaps)
    if len(s) < 2:
        return -1.0
    jumps = sorted(
        ((b - a, i) for i, (a, b) in enumerate(zip(s, s[1:], strict=False))), reverse=True
    )
    jump, i = jumps[0]
    lo, hi = s[i], s[i + 1]
    if hi >= 1.5 * lo + 2:
        return (lo + hi) / 2
    # Closer kinds (rows 22 px apart in an item, 30 between items) still split when the
    # jump between them stands out from the jitter inside each kind.
    second = jumps[1][0] if len(jumps) > 1 else 0
    if i >= 1 and jump >= max(3, 0.15 * lo) and jump >= 2 * second:
        return (lo + hi) / 2
    return -1.0


def _cell(r: _Row, cells: Sequence[Box]) -> int | None:
    x, y, w, h = r.box
    cx, cy = x + w / 2, y + h / 2
    return next(
        (i for i, c in enumerate(cells) if c[0] <= cx < c[0] + c[2] and c[1] <= cy < c[1] + c[3]),
        None,
    )


def _listed(rows: list[_Row], box: Box, kind: str, cells: Sequence[Box] = ()) -> list[Item]:
    # Dividers the app draws are the items' bounds when they hold the rows; text steps are
    # only a guess at them.
    held = [_cell(r, cells) for r in rows]
    if None in held or len(set(held)) < 2:
        held = []
    sections: list[str] = []
    gaps: list[int] = []
    prev: _Row | None = None
    for r in rows:
        m = _SECTION.match(r.text)
        sections.append((m["any"] or m["known"]) if m else "")
        if m:
            prev = None
            continue
        if prev is not None:
            gaps.append(_step(prev, r))
        prev = r
    split = _split_gap(gaps)
    # Rows of one entry are a line pitch apart, never two: Teams favourites, one row
    # each 40 px apart with 17 px text, would split on wider steps around their section
    # headers instead and come out as one entry.
    hs = sorted(r.box[3] for r in rows)
    alone = _ALONE * hs[len(hs) // 2] if hs else float("inf")
    groups: list[tuple[str, list[_Row], Box | None]] = []
    section, prev = "", None
    for k, (r, sec) in enumerate(zip(rows, sections, strict=True)):
        if sec:
            section, prev = sec, None
            continue
        if held:
            apart = held[k] != held[k - 1]
        else:
            apart = prev is not None and (_step(prev, r) > split or _step(prev, r) > alone)
        if prev is None or apart:
            c = held[k] if held else None
            groups.append((section, [], cells[c] if c is not None else None))
        groups[-1][1].append(r)
        prev = r
    edge = box[0] + box[2] * (1 - _RIGHT_EDGE)
    out = []
    for section, group, cell in groups:
        time, texts = "", []
        for r in group:
            t = r.text
            last = r.parts[-1][1]
            if not time and last.box[0] + last.box[2] >= edge:
                lt = _text([last])
                if _IS_WHEN.fullmatch(lt):
                    time, t = lt, _text(ln for _, ln in r.parts[:-1])
                elif m := _TAIL.search(t):
                    time, t = m["when"], t[: m.start()]
            if t:
                texts.append(t)
        if not texts and not time:
            continue
        title, truncated = _name(texts[0]) if texts else ("", False)
        rest = []
        for t in texts[1:]:
            short = _ELLIPSIS.sub("", t)
            truncated |= short != t
            rest.append(short)
        refs = tuple(sorted(i for r in group for i, _ in r.parts))
        # An item whose divided cell runs to the region's top or bottom edge is cut there:
        # its other rows are on the next screen, where it shows whole.
        out.append(
            Item(
                "mail" if kind == "mails" else "entry",
                union(r.box for r in group),
                refs,
                time=time,
                title=title,
                subtitle=rest[0] if rest else "",
                text="\n".join(rest[1:]),
                section=section,
                truncated=truncated,
                cut=cell is not None and cell[1] <= box[1] + _EDGE,
                below=cell is not None and cell[1] + cell[3] >= box[1] + box[3] - _EDGE,
            )
        )
    return out


def _fold(s: str) -> str:
    """What two reads of the same text share: OCR changes spacing, case and punctuation."""
    return re.sub(r"[\W_]+", "", normalize(s).lower())


def _join(a: Item, b: Item, edge: bool) -> Item | None:
    """a from the read above, b from the read below, as one item if they are the same one.
    edge: a is the last item above and b the first below."""
    if a.kind != b.kind or a.own != b.own:
        return None
    # A message with neither sender nor time began above the read below (or is the next one
    # under a header above it): only its text can tell which one it is.
    if b.cut or (b.kind == "message" and not b.sender and not b.time and not b.own):
        # b lost its header to the region's top: it is a's rows from some row on.
        ra = [_fold(t) for t in a.text.split("\n")] if a.text else []
        rb = [_fold(t) for t in b.text.split("\n")] if b.text else []
        if not rb:
            return None
        if not ra:
            # a's header was the last row above; nothing to compare, only the place.
            return replace(a, text=b.text) if edge else None
        n = len(rb)
        if any(ra[i : i + n] == rb for i in range(len(ra) - n + 1)):
            return a
        k = next((k for k in range(min(len(ra), n), 0, -1) if ra[-k:] == rb[:k]), 0)
        if not k:
            return None
        return replace(a, text="\n".join(a.text.split("\n") + b.text.split("\n")[k:]))
    if a.cut:
        return None
    if _fold(a.sender or a.title) != _fold(b.sender or b.title) or not same_time(a.time, b.time):
        return None
    ta, tb = _fold(a.subtitle + a.text), _fold(b.subtitle + b.text)
    n = min(len(ta), len(tb), 30)
    if n and difflib.SequenceMatcher(None, ta[:n], tb[:n]).ratio() < 0.85:
        return None
    # The region's bottom may have cut a short; the longer read is the whole item, and the
    # time with its day is the one to keep.
    return replace(b if len(tb) > len(ta) else a, time=max(a.time, b.time, key=len))


_TODAY = re.compile(r"^\s*today\b[,\s]*", re.I)


def same_time(a: str, b: str) -> bool:
    """Whether two reads of an item's time name the same one. A day divider above a message
    dates its bare time (`Today 10:44`) only in the read that had the divider on screen,
    so a bare clock matches the same clock under any day."""
    fa, fb = _fold(_TODAY.sub("", a)), _fold(_TODAY.sub("", b))
    if fa == fb:
        return True
    bare = [t for t in (a, b) if re.fullmatch(_CLOCK, t.strip())]
    if len(bare) != 1:
        return False
    other = b if bare[0] is a else a
    m = re.search(rf"(?:^|\s)({_CLOCK})$", other.strip())
    return bool(m) and m.group(1).lstrip("0") == bare[0].strip().lstrip("0")


def merge(older: list[Item], newer: list[Item]) -> list[Item]:
    """Items read at two scroll positions as one list, each item once: older is the read
    further up (earlier messages; later mails), newer the one below it. See merged."""
    return merged(older, newer)[0]


RECENT = 16  # items at the end of what was collected that an anchor is looked for among


def merged(older: list[Item], newer: list[Item]) -> tuple[list[Item], bool]:
    """merge, and whether the two reads overlapped: a read below that shares no item with
    the one above may have skipped items between them (the list moved more than a screen).

    The anchor first: the newest of older's last RECENT items that newer holds read the
    same way (item_key, and only one such in each). The read below continues from there:
    what newer shows above the anchor is older's already, and only the anchor and what
    follows it are matched item by item (`_fuzzy`), so nothing below it can be pulled back
    onto an older item that merely reads alike. With no anchor, every item is matched.

    A list's item cut by the edge between the two reads (`below` at the end of older, `cut`
    at the start of newer) is left out: the other read shows it whole, while its part
    matches nothing. A list's item read without its section (the header scrolled off
    above it) is in the section of the item before it."""
    if older and newer and older[-1].below and older[-1].kind != "message":
        older = older[:-1]
    if older and newer and newer[0].cut and newer[0].kind != "message":
        newer = newer[1:]
    if not older or not newer:
        return _sectioned(older + newer), True
    if at := _anchor(older, newer):
        i, j = at
        tail, _ = _fuzzy(older[i:], newer[j:])
        return _sectioned(_unique(older[:i] + tail)), True
    out, joins = _fuzzy(older, newer)
    return _sectioned(_unique(out)), joins > 0


def _sectioned(its: list[Item]) -> list[Item]:
    out: list[Item] = []
    for it in its:
        if not it.section and it.kind != "message" and out and out[-1].section:
            it = replace(it, section=out[-1].section)
        out.append(it)
    return out


def item_key(it: Item) -> str:
    """An item as two reads of it agree on it: kind and side, sender or title, the clock of
    its time (a day divider dates it in one read only), its first 40 characters, folded."""
    clock = re.search(rf"{_CLOCK}$", it.time.strip())
    when = clock.group().lstrip("0") if clock else _fold(it.time)
    text = _fold(it.subtitle + it.text)[:40]
    return "|".join((it.kind, str(it.own), _fold(it.sender or it.title), when, text))


def _anchor(older: list[Item], newer: list[Item]) -> tuple[int, int] | None:
    def once(its: list[Item]) -> dict[str, int]:
        keys: dict[str, int] = {}
        for n, it in enumerate(its):
            k = item_key(it)
            keys[k] = -1 if k in keys or it.cut or not (it.text or it.title) else n
        return keys

    recent = once(older[-RECENT:])
    below = once(newer)
    for k, i in sorted(recent.items(), key=lambda kv: -kv[1]):
        if i >= 0 and below.get(k, -1) >= 0:
            return len(older) - len(older[-RECENT:]) + i, below[k]
    return None


def _fuzzy(older: list[Item], newer: list[Item]) -> tuple[list[Item], int]:
    """Items matched in order on sender or title, time, and the first 30 characters of the
    text, folded for OCR; a message cut at newer's top joins the one above whose rows it
    continues. box and refs stay those of the read the item was taken from. With how many
    items joined.

    A screen read below can only overlap the end of what was collected above it, so only that
    end is searched: a short line it shares with a message days earlier (`ok`, a repeated
    question) would otherwise pull it, and every item after it, back to there."""
    tail = max(0, len(older) - 2 * len(newer) - _TAIL_SLACK)
    if tail:
        out, joins = _fuzzy(older[tail:], newer)
        return older[:tail] + out, joins
    out: list[Item] = []
    pending: list[Item] = []
    i = joins = 0
    for n, it in enumerate(newer):
        found = None
        for k in range(i, len(older)):
            if joined := _join(older[k], it, n == 0 and k == len(older) - 1):
                found = k, joined
                break
        if found is None:
            pending.append(it)
            continue
        j, joined = found
        out += older[i:j] + pending + [joined]
        pending = []
        i = j + 1
        joins += 1
    return out + older[i:] + pending, joins


_NEARBY = 12  # items apart a repeat is looked for: the same item read at two scroll places


def _unique(its: list[Item]) -> list[Item]:
    """its without a message read twice that the merge kept twice (its time read with its
    day in one place and without in the other): same sender, same time, same text.
    Messages without a time are left alone: two short ones under one header can be
    alike."""
    out: list[Item] = []
    for it in its:
        near = range(len(out) - 1, max(-1, len(out) - 1 - _NEARBY), -1)
        twin = next((k for k in near if _twins(out[k], it)), None)
        if twin is None:
            out.append(it)
        elif len(it.time) > len(out[twin].time):
            out[twin] = replace(out[twin], time=it.time)
    return out


def _twins(a: Item, b: Item) -> bool:
    return (
        bool(a.time and b.time)
        and a.kind == b.kind == "message"
        and a.own == b.own
        and _fold(a.sender or a.title) == _fold(b.sender or b.title)
        and _fold(a.subtitle + a.text) == _fold(b.subtitle + b.text)
        and same_time(a.time, b.time)
    )


def parse_when(s: str, now: datetime) -> tuple[datetime, bool] | None:
    """A list's or a thread's time as a datetime, and whether it had a clock: `dd/mm hh:mm`,
    `dd/mm/yyyy hh:mm`, `hh:mm` (today), `Mon 18/03`, `Mon`, `Yesterday`, `Yesterday hh:mm`,
    `21 March`, `Mar 21, 2030 hh:mm`, `Thursday 21 Mar`. A date without a year is the latest
    one not after now."""
    s = " ".join(clean(s).lower().split())
    clock = None
    if m := re.search(r"(?:^|\s)(\d{1,2}):(\d{2})$", s):
        clock = (int(m[1]), int(m[2]))
        s = s[: m.start()].strip()
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    weekday = rf"(?:(?:{_DAYS}),?\s+)?"
    try:
        dmy: tuple[str, str, str | None] | None = None
        if m := re.fullmatch(rf"{weekday}(\d{{1,2}})/(\d{{1,2}})(?:/(\d{{2,4}}))?", s):
            dmy = (m[1], m[2], m[3])
        elif m := re.fullmatch(rf"{weekday}(\d{{1,2}})\s+({_MONTHS})\.?(?:,?\s+(\d{{4}}))?", s):
            dmy = (m[1], _month(m[2]), m[3])
        elif m := re.fullmatch(rf"{weekday}({_MONTHS})\.?\s+(\d{{1,2}})(?:,?\s+(\d{{4}}))?", s):
            dmy = (m[2], _month(m[1]), m[3])
        if s in ("", "today"):
            day = today
        elif s == "yesterday":
            day = today - timedelta(days=1)
        elif dmy is not None:
            year = int(dmy[2]) if dmy[2] else today.year
            year += 2000 if year < 100 else 0
            day = today.replace(year=year, month=int(dmy[1]), day=int(dmy[0]))
            if not dmy[2] and day > today:
                day = day.replace(year=year - 1)
        elif re.fullmatch(_DAYS, s):
            wd = next(i for i, d in enumerate(_DAYS.split("|")) if d == s) % 7
            day = today - timedelta(days=(today.weekday() - wd) % 7)
        else:
            return None
        if clock is None:
            return day, False
        return day.replace(hour=clock[0], minute=clock[1]), True
    except ValueError:
        return None


def _month(name: str) -> str:
    return str(1 + [m[:3] for m in _MONTHS.split("|")[:12]].index(name[:3]))


INHERITED = "~"  # in front of a time a message got from the one above it


def mapped(items: Iterable[Item], people: People, now: datetime) -> list[Item]:
    """items with each message's who, day and clock set (see records); other items as they
    are. A message under an earlier header borrows that one's day and clock from the item
    above it, so map a whole read, after any merge (which keeps one read's fields)."""
    out: list[Item] = []
    last_day = last_clock = ""
    for it in items:
        if it.kind != "message":
            out.append(it)
            continue
        day, clock = _when(it.time, now)
        if clock:
            last_day, last_clock = day, clock
        else:
            # Under the header above: its day, and its time marked as borrowed.
            day = day or last_day
            clock = f"{INHERITED}{last_clock}" if last_clock else ""
        who = SYSTEM if it.sender == SYSTEM else people.who(it.sender, it.own)
        quote = it.quote
        if quote:
            qday, qclock = _when(quote.time, now)
            quote = replace(quote, who=people.who(quote.sender), day=qday, clock=qclock)
        out.append(replace(it, who=who, day=day, clock=clock, quote=quote))
    return out


def records(items: Iterable[Item], people: People, now: datetime) -> list[dict[str, Any]]:
    """Messages as an agent keeps them: `who` the sender's id in people ("" for one it does
    not know, SYSTEM for an event row), `day` the absolute date (ISO) when the screen gave one
    (a divider above, a date in the stamp; "" when it did not: a bare clock says nothing about
    the day), `time` the clock as `HH:MM`, or the one above's with `~` in front for a message
    under an earlier header, `text`, `own`, `cut`, and the quote's fields under `quote`."""
    out: list[dict[str, Any]] = []
    for it in mapped(items, people, now):
        if it.kind != "message":
            continue
        rec: dict[str, Any] = {
            "who": it.who,
            "day": it.day,
            "time": it.clock,
            "text": it.text,
            "own": it.own,
            "cut": it.cut,
        }
        if q := it.quote:
            rec["quote"] = {"who": q.who, "day": q.day, "time": q.clock, "text": q.text}
        out.append(rec)
    return out


def _when(time: str, now: datetime) -> tuple[str, str]:
    """A stamp as the day it names (ISO, "" when it names none) and its clock (`HH:MM`,
    "" without one)."""
    s = time.strip()
    if not s:
        return "", ""
    m = re.search(rf"(?:^|\s)({_CLOCK})$", s)
    clock = ""
    if m:
        hh, mm = m.group(1).split(":")
        clock = f"{int(hh):02d}:{mm}"
    if re.fullmatch(_CLOCK, s):
        return "", clock
    parsed = parse_when(s, now)
    return (parsed[0].date().isoformat() if parsed else ""), clock


def _start(when: datetime | str, now: datetime) -> tuple[datetime, bool]:
    if isinstance(when, str):
        parsed = parse_when(when, now)
        if parsed is None:
            raise ValueError(f"cannot read {when!r} as a date or time")
        return parsed
    return when, True


def _timed(items: list[Item], now: datetime) -> Iterable[tuple[Item, tuple[datetime, bool]]]:
    """Each item with its time. A message without a time (one of several under one header)
    has the time of the one before it; other items without a time, or none before, are
    left out."""
    last: tuple[datetime, bool] | None = None
    for it in items:
        at = parse_when(it.time, now) if it.time else None
        if at is None and it.kind == "message":
            at = last
        last = at or last
        if at is not None:
            yield it, at


def dated(items: list[Item], now: datetime) -> bool:
    """Whether any item has a time, its own or the one before it's."""
    return next(iter(_timed(items, now)), None) is not None


def _cmp(at: tuple[datetime, bool], start: tuple[datetime, bool]) -> int:
    """-1, 0 or 1 as at is before, at or after start; by day without a clock on either."""
    (dt, clock), (st, st_clock) = at, start
    a, b = (dt, st) if clock and st_clock else (dt.date(), st.date())
    return (a > b) - (a < b)  # type: ignore[operator]


def since(items: list[Item], when: datetime | str, now: datetime) -> list[Item]:
    """The items at or after when (a datetime or a string parse_when reads). Without a clock
    on either side, by day."""
    start = _start(when, now)
    return [it for it, at in _timed(items, now) if _cmp(at, start) >= 0]


def upto(items: list[Item], when: datetime | str, now: datetime) -> list[Item]:
    """The items at or before when; by day without a clock on either side, so a day keeps
    all of its messages."""
    end = _start(when, now)
    return [it for it, at in _timed(items, now) if _cmp(at, end) <= 0]


def after(items: list[Item], when: datetime | str, now: datetime) -> bool:
    """Whether an item is past when: a list scrolled on far enough to hold every item up
    to it."""
    end = _start(when, now)
    return any(_cmp(at, end) > 0 for _, at in _timed(items, now))


def before(items: list[Item], when: datetime | str, now: datetime) -> bool:
    """Whether an item is at or before when: a list scrolled back far enough to hold every
    item since then. A day without a clock is its start, so a message later that day is not
    before it: scrolled back to 18/03 11:25, 18/03's earlier messages are still to come."""
    day, clock = _start(when, now)
    start = (day, True) if clock else (day.replace(hour=0, minute=0), True)
    return any(_cmp(at, start) <= 0 for _, at in _timed(items, now))
