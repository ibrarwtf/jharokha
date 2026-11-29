"""Where on the current screen an action's step points: a locator resolved against the
screen's lines, the view's named regions, its panes and the session's spots, to a box and
its centre, or a clear miss with the closest texts on screen.

    { text = "Inbox" }                        fuzzy find, anywhere
    { text = "Inbox", region = "folders" }    only inside a named region
    { right_of = "To" }                       the nearest text right of it on its row, or the
                                              empty field there when the row has none
    { below = "Inbox" }                       the nearest text under it (left_of, above too)
    { region = "compose" }                    a region's centre
    { spot = "taskbar.teams" }                a session spot (a taskbar icon)
    { spot = "tickets.reply" }                an app's spot: its icon, while one is there
    { region = "list", nth = 2 }              the second item of a region (-1: the last), as
                                              its reader makes items (core.readers)
    { text = "Open", nth = 2 }                the second match
    { text = "Run", near = "Logs" }           of several matches, the one nearest the text
                                              near names (a list: nearest all of them)
    { region = "compose", icon = -1 }         the region's last icon without text, in
                                              reading order (core.elements, from the pixels)
    { name = "team", region = "list" }        the entry whose title names a chat: an id of
                                              the people map (core.people), a chat's or a
                                              person's, under any of its names as the
                                              screen cuts them; anything else is text

Pure: no input, no reading; the caller passes what was read."""

from __future__ import annotations

import difflib
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace

from jharokha.core import readers
from jharokha.core.models import Box, Frame, Line, Point, Word, inside, rows, union
from jharokha.core.people import People, lists
from jharokha.core.text import clean, find, fold, unaccented

KEYS = (
    "text",
    "regex",
    "name",
    "region",
    "right_of",
    "left_of",
    "below",
    "above",
    "spot",
    "nth",
    "icon",
    "near",
)
_SIDES = ("right_of", "left_of", "below", "above")
_SPOT = 16  # px; the box a spot stands for, about an icon's middle
Spot = tuple[int, ...]  # a spot in pixels: x, y (and a size, if apps.toml gives one)


@dataclass(frozen=True)
class Locator:
    text: str | None = None
    regex: bool = False
    name: str | None = None
    region: str | None = None
    right_of: str | None = None
    left_of: str | None = None
    below: str | None = None
    above: str | None = None
    spot: str | None = None
    nth: int | None = None  # 1-based; negative counts from the end
    icon: int | None = None  # the nth icon in the region, as nth counts
    near: tuple[str, ...] = ()  # of several text matches, the one nearest these texts

    def describe(self) -> str:
        parts = []
        for k in KEYS:
            v = getattr(self, k)
            if v not in (None, False, ()):
                parts.append(f"{k}={v!r}")
        return "{" + ", ".join(parts) + "}"


@dataclass(frozen=True)
class Hit:
    box: Box
    center: Point
    how: str
    text: str = ""  # untrusted screen text of what was found


@dataclass(frozen=True)
class Miss:
    reason: str
    candidates: tuple[str, ...] = ()  # untrusted: the closest texts on screen


@dataclass(frozen=True)
class RegionInfo:
    """How a named region reads as items: its reader and list kind (core.apps.Region),
    and the boxes of the regions nested in it (a compose box), whose lines are not its."""

    reader: str = "text"
    kind: str | None = None
    inner: tuple[Box, ...] = ()


def locator(t: Mapping[str, object]) -> Locator:
    """A Locator from a TOML inline table; ValueError on a key or value it does not take."""
    extra = sorted(set(t) - set(KEYS))
    if extra:
        raise ValueError(f"unknown locator key {', '.join(extra)}; use {', '.join(KEYS)}")
    kw: dict[str, object] = {}
    for k in ("text", "name", "region", "spot", *_SIDES):
        if k in t:
            if not isinstance(t[k], str) or not str(t[k]).strip():
                raise ValueError(f"locator {k} must be text")
            kw[k] = t[k]
    if "near" in t:
        near = t["near"] if isinstance(t["near"], list) else [t["near"]]
        if not near or not all(isinstance(n, str) and n.strip() for n in near):
            raise ValueError("locator near must be text, or a list of texts")
        kw["near"] = tuple(near)
    if "regex" in t:
        if not isinstance(t["regex"], str):
            raise ValueError("locator regex must be a regex")
        kw["text"], kw["regex"] = t["regex"], True
        if "text" in t:
            raise ValueError("locator takes text or regex, not both")
    for k in ("nth", "icon"):
        if k in t:
            n = t[k]
            if not isinstance(n, int) or isinstance(n, bool) or n == 0:
                raise ValueError(f"locator {k} must be a whole number other than 0")
            kw[k] = n
    loc = Locator(**kw)  # type: ignore[arg-type]
    if sum(getattr(loc, k) is not None for k in _SIDES) > 1:
        raise ValueError("locator takes one of right_of, left_of, below, above")
    if loc.spot and (loc.text or loc.name or loc.region or any(getattr(loc, k) for k in _SIDES)):
        raise ValueError("locator spot stands alone")
    if loc.icon is not None and (set(t) - {"icon", "region"} or not loc.region):
        raise ValueError("locator icon takes a region and nothing else")
    if loc.name and (loc.text or any(getattr(loc, k) for k in _SIDES)):
        raise ValueError("locator name takes a region and nth, not text, regex or a side")
    if loc.near and (not loc.text or loc.nth is not None or any(getattr(loc, k) for k in _SIDES)):
        raise ValueError("locator near takes text (or regex) and a region, not nth or a side")
    if not (loc.text or loc.name or loc.region or loc.spot or any(getattr(loc, k) for k in _SIDES)):
        raise ValueError("locator needs text, regex, name, region, spot or a side (right_of, ...)")
    return loc


def spot_px(spot: Sequence[float], width: int, height: int) -> Spot:
    """A spot in fractions of the client area (x, y and maybe width, height) in pixels."""
    return tuple(round(v * (width if i % 2 == 0 else height)) for i, v in enumerate(spot))


def row_texts(lines: list[Line]) -> list[str]:
    """One text per screen row, the row's lines joined by two spaces."""
    return ["  ".join(clean(ln.text) for ln in r) for r in rows(lines)]


def unwrapped(lines: list[Line], right: int) -> list[str]:
    """row_texts of a terminal, with a row the terminal wrapped joined to the next: one that
    ends within a few characters of right (the pane's edge) and as far right as any row,
    since a row that merely ends near the edge is not cut."""
    rs = rows(lines)
    edge = max((r[-1].box[0] + r[-1].box[2] for r in rs), default=0)
    out: list[str] = []
    carry = False
    for r in rs:
        text = "  ".join(clean(ln.text) for ln in r)
        if carry:
            out[-1] += text
        else:
            out.append(text)
        end, h = r[-1].box[0] + r[-1].box[2], r[-1].box[3]
        carry = end >= right - 3 * h and end >= edge - h / 2
    return out


def _center(b: Box) -> Point:
    return (b[0] + b[2] // 2, b[1] + b[3] // 2)


def _candidates(lines: list[Line], query: str, n: int = 3) -> tuple[str, ...]:
    q = fold(query)
    scored = sorted(
        ((difflib.SequenceMatcher(None, q, fold(ln.text)).ratio(), clean(ln.text)) for ln in lines),
        key=lambda s: -s[0],
    )
    return tuple(t for _, t in scored[:n] if t)


def _rank(line: str, query: str) -> int:
    """How closely a line that matched query matches it, best first: the whole line, its
    start, whole words inside it, part of a word. Two matches at the best rank are
    ambiguous, and a click on either is a guess."""
    f, q = fold(line).strip(), fold(query).strip()
    if f.replace(" ", "") == q.replace(" ", ""):
        return 0
    word = rf"(?<![^\W_]){re.escape(q)}(?![^\W_])"
    if re.match(word, f):
        return 1
    return 2 if re.search(word, f) else 3


def _pick(found: list[Hit], nth: int | None) -> Hit | None:
    if not found:
        return None
    i = (nth or 1) - 1 if (nth or 1) > 0 else len(found) + (nth or 0)
    return found[i] if 0 <= i < len(found) else None


def locate(
    loc: Locator,
    lines: list[Line],
    regions: Mapping[str, Box],
    spots: Mapping[str, Spot],
    screen: Box,
    info: Mapping[str, RegionInfo] | None = None,
    people: People | None = None,
    icons: Sequence[Box] = (),
    frame: Frame | None = None,
) -> Hit | Miss:
    """loc on this screen. lines are the whole screen's; regions are the placed named
    regions of the view on screen and the session (full names, `teams.list`, or the short
    ones the caller resolved), info how each reads as items (text blocks when not given);
    spots the session's spots and the front app's, in pixels; people the map a name's id
    is looked up in; icons the boxes of the screen's icons in reading order, for an icon
    locator; frame the screen's pixels, for a thread's bubbles when an item is counted."""
    if loc.spot:
        p = spots.get(loc.spot) or spots.get(f"session.{loc.spot}")
        if p is None:
            known = ", ".join(spots) or "none"
            return Miss(
                f"no spot '{loc.spot}' here (spots: {known}); an app's spots count only while "
                "it is in front"
            )
        at = (p[0], p[1])
        b = (at[0] - _SPOT // 2, at[1] - _SPOT // 2, _SPOT, _SPOT)
        return Hit(b, at, f"spot {loc.spot}")
    bounds = screen
    if loc.region:
        if loc.region not in regions:
            known = ", ".join(regions) or "none"
            return Miss(f"region '{loc.region}' is not on this screen (regions now: {known})")
        bounds = regions[loc.region]
    pool = inside(lines, bounds) if loc.region else lines
    if loc.icon is not None:
        bx, by, bw, bh = bounds
        found = [
            Hit(b, _center(b), f"icon {loc.icon} of {loc.region}")
            for b in icons
            if bx <= _center(b)[0] < bx + bw and by <= _center(b)[1] < by + bh
        ]
        hit = _pick(found, loc.icon)
        if hit is None:
            return Miss(f"region '{loc.region}' shows {len(found)} icons, not icon {loc.icon}")
        return hit
    if loc.name:
        cid = people.chat_of(loc.name) if people else ""
        if people and cid:
            return _named(loc, cid, people, pool, bounds, info)
        reg = (info or {}).get(loc.region or "")
        if reg is not None and reg.reader == "list":
            return _titled(loc, pool, bounds, reg)
        loc = replace(loc, text=loc.name, name=None)
    side = next((k for k in _SIDES if getattr(loc, k)), None)
    if side:
        anchor_q = getattr(loc, side)
        anchors = find(pool, anchor_q, all=True)
        if not anchors:
            return Miss(f"'{anchor_q}' is not on screen", _candidates(pool, anchor_q))
        a = anchors[0].box
        hits = _beside(pool, a, side, loc.text, loc.regex)
        if hits:
            hit = _pick(hits, loc.nth)
            if hit is None:
                return Miss(f"only {len(hits)} texts {side.replace('_', ' ')} '{anchor_q}'")
            return hit
        if loc.text:
            return Miss(
                f"'{loc.text}' is not {side.replace('_', ' ')} '{anchor_q}'",
                _candidates(pool, loc.text),
            )
        return Hit(*_field(a, side, bounds), f"empty field {side.replace('_', ' ')} '{anchor_q}'")
    if loc.text:
        where = f" in {loc.region}" if loc.region else ""
        matches = find(pool, loc.text, regex=loc.regex, all=True)
        found = [
            Hit(m.box, m.center, f"text in {loc.region}" if loc.region else "text", m.text)
            for m in matches
        ]
        if loc.near and found:
            return _nearest(found, pool, loc.near, where)
        if loc.nth is None and len(found) > 1:
            ranks = [
                0 if loc.regex else _rank(pool[int(m.ref[1:])].text, loc.text) for m in matches
            ]
            best = [h for h, r in zip(found, ranks, strict=True) if r == min(ranks)]
            if len(best) > 1:
                shown = tuple(clean(pool[int(m.ref[1:])].text) for m in matches)
                return Miss(
                    f"'{loc.text}'{where} is ambiguous: {len(best)} matches alike; nothing "
                    "was picked. Give nth (1 is the first in reading order, -1 the last) or "
                    "a region, or more of the text",
                    tuple(dict.fromkeys(shown))[:5],
                )
            found = best
        hit = _pick(found, loc.nth)
        if hit is None:
            if found:
                return Miss(f"'{loc.text}'{where} is on screen {len(found)} times, not {loc.nth}")
            return Miss(f"'{loc.text}' is not on screen{where}", _candidates(pool, loc.text))
        return hit
    assert loc.region
    if loc.nth is not None:
        reg = (info or {}).get(loc.region, RegionInfo())
        its = readers.items(reg.reader, pool, bounds, reg.kind, reg.inner, frame)
        boxes = [tuple(i.box if hasattr(i, "box") else i["box"]) for i in its]
        found = [
            Hit(b, _center(b), "", readers.item_text(i))  # type: ignore[arg-type]
            for b, i in zip(boxes, its, strict=True)
        ]
        it = _pick(found, loc.nth)
        if it is None:
            return Miss(f"region '{loc.region}' shows {len(its)} items, not item {loc.nth}")
        return Hit(it.box, it.center, f"item {loc.nth} of {loc.region}", it.text)
    return Hit(bounds, _center(bounds), f"centre of {loc.region}")


def _nearest(found: list[Hit], pool: list[Line], nears: tuple[str, ...], where: str) -> Hit | Miss:
    """Of the matches found, the one whose centre is nearest a match of near: a button
    named like others (`Run`, `Add`) told apart by the text beside it, as a person says
    "the Add under Members". With several texts, the sum of the distances to the nearest
    match of each: a mail by its subject told from another of that subject by its sender
    above and its time beside. A tie is ambiguous, as a click on either is a guess."""
    each = []
    for q in nears:
        anchors = find(pool, q, all=True)
        if not anchors:
            return Miss(f"'{q}' (near) is not on screen{where}", _candidates(pool, q))
        each.append(anchors)
    near = ", ".join(nears)

    def dist(h: Hit) -> float:
        # A match is never its own anchor: `Run` near `Run query` is another Run.
        return sum(
            min(
                (math.dist(h.center, a.center) for a in anchors if a.box != h.box), default=math.inf
            )
            for anchors in each
        )

    ranked = sorted(found, key=dist)
    best = dist(ranked[0])
    if best == math.inf:
        return Miss(f"only the text itself matches near '{near}'{where}")
    if len(ranked) > 1 and abs(dist(ranked[1]) - best) < 2:
        return Miss(
            f"{len(ranked)} matches are alike near '{near}'{where}; nothing was picked",
            tuple(h.text for h in ranked[:5]),
        )
    hit = ranked[0]
    return replace(hit, how=f"{hit.how}, nearest '{near}'")


def _named(
    loc: Locator,
    cid: str,
    people: People,
    pool: list[Line],
    bounds: Box,
    info: Mapping[str, RegionInfo] | None,
) -> Hit | Miss:
    """The entry whose title names chat cid: the top row of each item of a list region (a
    preview below may quote a person, and is not the entry's name), else any row."""
    reg = (info or {}).get(loc.region or "")
    if reg is not None and reg.reader == "list":
        its = readers.items(reg.reader, pool, bounds, reg.kind, reg.inner)
        titles = [rows([pool[i] for i in it.refs])[0] for it in its if it.refs]
    else:
        titles = rows(pool)
    where = f" in {loc.region}" if loc.region else ""
    shown = ["  ".join(clean(ln.text) for ln in r) for r in titles]
    found = []
    for r, text in zip(titles, shown, strict=True):
        if people.chat_in(text) == cid:
            b = union(ln.box for ln in r)
            found.append(Hit(b, _center(b), f"name{where}", text))
    if loc.nth is None and len(found) > 1:
        return Miss(
            f"'{loc.name}'{where} is ambiguous: {len(found)} entries name it; nothing was "
            "picked. Give nth (1 is the first in reading order, -1 the last)",
            tuple(h.text for h in found)[:5],
        )
    hit = _pick(found, loc.nth)
    if hit is None:
        if found:
            return Miss(f"'{loc.name}'{where} is on screen {len(found)} times, not {loc.nth}")
        return Miss(f"nothing{where} names the chat '{loc.name}'", tuple(shown)[:5])
    return hit


def _plain(s: str) -> str:
    """fold without accents: a name typed as `bea` is the `Béa` the list shows."""
    return fold(unaccented(s))


def _title_score(title: str, name: str) -> int:
    """How well a list entry's title names name: 3 the whole title, 2 the title cut short
    where name goes on (`Ana Ald…`) or name the start of the title (a first name), 1 each
    word of name starting a word of the title (`bea` in `Ana-Lou Béa Brook`), else 0. A
    title listing several people is a group's: 0 for a name that lists nobody else."""
    if lists(title) and not lists(name):
        return 0
    cut = bool(re.search(r"(?:\.{2,}|…)\s*$", title))
    t = _plain(re.sub(r"(?:\.{2,}|…)\s*$", "", title)).strip()
    q = _plain(name).strip()
    tc, qc = re.sub(r"[\W_]+", "", t), re.sub(r"[\W_]+", "", q)
    if not tc or not qc:
        return 0
    if tc == qc:
        return 3
    if (cut and len(tc) >= 4 and qc.startswith(tc)) or (len(qc) >= 4 and tc.startswith(qc)):
        return 2
    words = re.findall(r"[^\W_]+", t)
    if all(any(w.startswith(qw) for w in words) for qw in re.findall(r"[^\W_]+", q)):
        return 1
    return 0


def _titled(loc: Locator, pool: list[Line], bounds: Box, reg: RegionInfo) -> Hit | Miss:
    """The list entry whose title names loc.name, by _title_score: the one best, never a
    preview row that quotes the name. None or a tie: a miss listing every title on screen,
    with its section, to pick from or to give whole."""
    assert loc.name is not None
    its = readers.items(reg.reader, pool, bounds, reg.kind, reg.inner)
    entries = [(it, rows([pool[i] for i in it.refs])[0]) for it in its if it.refs]
    scored = [(_title_score(it.title, loc.name), it, r) for it, r in entries if it.title]
    best = max((s for s, _, _ in scored), default=0)
    top = [(it, r) for s, it, r in scored if s == best and best > 0]
    where = f" in {loc.region}" if loc.region else ""
    shown = tuple(f"{it.title} ({it.section})" if it.section else it.title for _, it, _ in scored)
    if len(top) == 1 or (top and loc.nth is not None):
        hit = _pick(
            [
                Hit(
                    union(ln.box for ln in r),
                    _center(union(ln.box for ln in r)),
                    f"name{where}",
                    it.title,
                )
                for it, r in top
            ],
            loc.nth,
        )
        if hit is not None:
            return hit
    if len(top) > 1:
        return Miss(
            f"'{loc.name}'{where} is ambiguous: {len(top)} entries name it alike; nothing was "
            "picked. Give more of the name, or nth",
            tuple(it.title for it, _ in top),
        )
    return Miss(f"no entry{where} is named '{loc.name}'; the entries on screen:", shown[:20])


def _side(b: Box, a: Box, side: str) -> float | None:
    """How far b is from anchor box a on that side, or None when it is not there: on a's row
    for left and right, in its column for above and below."""
    x, y, w, h = b
    ax, ay, aw, ah = a
    same_row = y < ay + ah and y + h > ay
    same_col = x < ax + aw and x + w > ax
    if side == "right_of" and same_row and x >= ax + aw - 2:
        return x - (ax + aw)
    if side == "left_of" and same_row and x + w <= ax + 2:
        return ax - (x + w)
    if side == "below" and same_col and y >= ay + ah - 2:
        return y - (ay + ah)
    if side == "above" and same_col and y + h <= ay + 2:
        return ay - (y + h)
    return None


def _beside(lines: list[Line], a: Box, side: str, text: str | None, regex: bool) -> list[Hit]:
    """Words beside anchor box a, nearest first; only those matching text when given."""
    ax, ay, aw, ah = a
    out: list[tuple[float, Hit]] = []
    for ln in lines:
        for w in ln.words or (Word(ln.text, ln.box),):
            x, y, ww, wh = w.box
            if x >= ax and x + ww <= ax + aw and y >= ay and y + wh <= ay + ah:
                continue  # the anchor itself
            d = _side(w.box, a, side)
            if d is not None:
                out.append((d, Hit(w.box, _center(w.box), side.replace("_", " "), clean(w.text))))
    out.sort(key=lambda o: o[0])
    hits = [h for _, h in out]
    if text:
        hits = [
            h
            for h in hits
            if find([Line(h.text, h.box, (Word(h.text, h.box),))], text, regex=regex)
        ]
    return hits


def _field(a: Box, side: str, bounds: Box) -> tuple[Box, Point]:
    """The blank space beside an anchor with nothing next to it: a label's empty field."""
    ax, ay, aw, ah = a
    bx, by, bw, bh = bounds
    if side == "right_of":
        b = (ax + aw + 4, ay, max(8, min(300, bx + bw - ax - aw - 4)), ah)
    elif side == "left_of":
        w = max(8, min(300, ax - bx - 4))
        b = (ax - 4 - w, ay, w, ah)
    elif side == "below":
        b = (ax, ay + ah + 4, aw, ah)
    else:
        b = (ax, ay - 4 - ah, aw, ah)
    return b, _center(b)


FIELD_REACH = 600  # px right of a label its field may start: a form's label column
FIELD_GAP = 2.5  # label heights between a label and a field under it


def field_for(
    query: str, lines: list[Line], fields: Sequence[Box], nth: int | None = None
) -> Hit | Miss:
    """The input field query names, among fields (boxes from the pixels, core.elements):
    the one that shows it (its placeholder, or what it holds), else the nearest right of
    it on its row or under it (its label). A form says what a field is by text beside it,
    so a field is found by that text, never by where a screenshot showed it."""
    matches = find(lines, query, all=True)
    if not matches:
        return Miss(f"'{query}' is not on screen", _candidates(lines, query))
    out: list[tuple[int, Hit]] = []
    for m in matches:
        line = lines[int(m.ref[1:])]
        cx, cy = m.center
        holding = [f for f in fields if f[0] <= cx < f[0] + f[2] and f[1] <= cy < f[1] + f[3]]
        if holding:
            f = min(holding, key=lambda b: b[2] * b[3])
            hit = Hit(f, _center(f), "field showing it", clean(line.text))
        elif (beside := _field_beside(m.box, fields)) is not None:
            f, side = beside
            hit = Hit(f, _center(f), f"field {side} it", clean(line.text))
        else:
            continue
        if all(h.box != hit.box for _, h in out):
            out.append((_rank(line.text, query), hit))
    if not out:
        return Miss(
            f"'{query}' is on screen, but no input field shows it or lies right of it or under it",
            tuple(dict.fromkeys(clean(lines[int(m.ref[1:])].text) for m in matches))[:5],
        )
    if nth is None and len(out) > 1:
        top = min(r for r, _ in out)
        best = [h for r, h in out if r == top]
        if len(best) > 1:
            return Miss(
                f"'{query}' names {len(best)} fields alike; nothing was picked. Give nth (1 "
                "is the first in reading order) or more of the label",
                tuple(h.text for h in best)[:5],
            )
        return best[0]
    hit = _pick([h for _, h in out], nth)
    if hit is None:
        return Miss(f"'{query}' names {len(out)} fields, not field {nth}")
    return hit


def _field_beside(a: Box, fields: Sequence[Box]) -> tuple[Box, str] | None:
    """The field nearest label box a right of it on its row, else the nearest under it and
    lined up with it. The row first: in a form whose labels make a column the field under
    a label is the next label's (or a button's), however close."""
    ax, ay, aw, ah = a
    right: list[tuple[float, Box]] = []
    under: list[tuple[float, Box]] = []
    for f in fields:
        fx, fy, fw, fh = f
        if fy < ay + ah and fy + fh > ay and fx >= ax + aw - 4 and fx - (ax + aw) <= FIELD_REACH:
            right.append((float(fx - (ax + aw)), f))
        elif (
            0 <= fy - (ay + ah) + 4
            and fy - (ay + ah) <= FIELD_GAP * ah + 8
            and (fx < ax + aw and fx + fw > ax)
        ):
            under.append((float(fy - (ay + ah)), f))
    if right:
        return min(right)[1], "right of"
    if under:
        return min(under)[1], "under"
    return None
