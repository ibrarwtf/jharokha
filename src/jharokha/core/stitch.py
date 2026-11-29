"""Screens of a scrolled thread joined into one tall one by how far the pixels moved, not by
comparing what OCR read on them: the same message read twice is in the same place, and a
message between two screens cannot fall out unless the scroll moved more than a screen.

`shift` finds how far a scroll moved a region's content: rows of pixels are matched between
the two frames (each row's signature voting for the shift it implies, the best few checked
row by row), so what does not move with the content (a floating pill, a hover toolbar, a
picture that loads late in one place) is outvoted rather than trusted. `Stitch` keeps the
screens of one read at their place on the tall strip: each line once, from the screen that
shows it furthest from its viewport's edges; each bubble once, as far as any screen shows
it, read from the one screen that shows it whole when there is one, else line by line. A
line or bubble at the
same place on two screens the content moved between is drawn over the content (a pill,
suggested replies, a date that stays at the top) and is left out; rows the same edge to
edge at the view's top or bottom while the content moved are a bar over it (a compose box a
draft grew), and the screens are read as if they ended there. Where no shift is found
(the list jumped, or redrew) the reads on either side are joined by their text instead
(core.listread.merged), and the join is counted as a gap."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

from jharokha.core import bubbles as bubbles_mod
from jharokha.core import listread
from jharokha.core.lazy import LazyNumpy
from jharokha.core.models import Box, Frame, Line, Word

if TYPE_CHECKING:
    import numpy as np
else:
    np = LazyNumpy(globals())

_BLOCK = 4  # px of a row averaged into one value of its signature
_COARSE = 8  # blocks averaged into one value of a row's coarse look
_PLAIN = 3.0  # levels off the pane, or spread inside a block, for something on it
_STILL = 1.0  # levels a block may change by at one place and be the same
_CANDIDATES = 6  # shifts with the most votes checked row by row
_ROW = 4.0  # mean levels two rows may differ by and be the same row
_MATCH = 0.7  # of the rows two screens overlap in with something on them, matching
_LEAST = 24  # rows with something on them two screens must share to be stitched
_SHARE = 4  # two screens must overlap in a quarter of their height, at least
_EDGE = 0.98  # of a row's blocks unchanged at one place for it to be part of a bar


def _gray(frame: Frame, box: Box) -> np.ndarray:
    a = np.frombuffer(frame.bgra, np.uint8).reshape(frame.height, frame.width, 4)
    x, y, w, h = box
    return a[y : y + h, x : x + w, :3].astype(np.float32).mean(axis=2)


def shift(a: Frame, b: Frame, view: Box) -> int | None:
    """How many pixels the content inside view moved up from a to b (negative: down): the
    row at y in a is at y - shift in b. None when the two share too few rows to tell
    (moved more than a screen, or the content was redrawn).

    Rows are compared as signatures, a value per few pixels across. A part of a row with
    something on it that is the same at the same place on both screens is drawn over the
    content (a pill, a toolbar) and left out of both, unless nothing moved at all."""
    return _shift(a, b, view)[0]


def _shift(a: Frame, b: Frame, view: Box) -> tuple[int | None, int, int]:
    """shift, with the rows of bars over the view's top and bottom it found (0 when the
    content did not move, or no shift was found)."""
    x, y, w, h = bubbles_mod._clip(a, view)
    if w < 4 * _BLOCK or h < _LEAST or (b.width, b.height) != (a.width, a.height):
        return None, 0, 0
    n = w // _BLOCK
    sa, busy_a, text_a = _signature(_gray(a, (x, y, w, h)), n)
    sb, busy_b, text_b = _signature(_gray(b, (x, y, w, h)), n)
    if not (text_a | text_b).any():
        return None, 0, 0
    still = np.abs(sa - sb) <= _STILL
    # Unmoved: what has text on it is where it was. A bubble's flat tint at one place on
    # both screens says nothing either way.
    if still[text_a | text_b].mean() >= _MATCH:
        return 0, 0, 0
    fixed = still & busy_a & busy_b
    # A bar across the view's top or bottom (a compose box grown by a draft) stays put while
    # the content scrolls under it, so the rows it covers on one screen show content on the
    # other. Its blank inside is near the pane's level, which each screen takes from its own
    # median (a tall tinted bubble moves it): it can count as something on one screen only,
    # and escape `fixed`. Rows the same edge to edge, from the edge in, are left out whole.
    same = still.mean(axis=1) >= _EDGE
    top = int(np.argmin(same)) if not same.all() else h
    bottom = int(np.argmin(same[::-1])) if not same.all() else h
    fixed[:top] = True
    fixed[h - bottom :] = True
    moving = max(0, h - top - bottom)  # the rows the content can move in, between the bars
    busy_a, busy_b = busy_a & ~fixed, busy_b & ~fixed
    padded = np.pad(sb, ((1, 1), (0, 0)), mode="edge")
    best: tuple[tuple[int, int], int] | None = None
    for d in _candidates(sa, sb, busy_a, busy_b, fixed, moving):
        lo, hi = max(0, d), min(h, h + d)  # rows of a whose row y - d lies in b
        if hi - lo <= 0:
            continue
        keep = ~fixed[lo:hi] & ~fixed[lo - d : hi - d]
        look = keep & (busy_a[lo:hi] | busy_b[lo - d : hi - d])
        rows = look.any(axis=1)
        if rows.sum() < _LEAST:
            continue
        # Teams lays some rows out a pixel off the rest after a scroll: each row is
        # matched a pixel either side too.
        means = []
        for e in (-1, 0, 1):
            diff = np.abs(sa[lo:hi] - padded[lo - d + e + 1 : hi - d + e + 1])
            means.append((diff * look).sum(axis=1)[rows] / look.sum(axis=1)[rows])
        mean = np.min(means, axis=0)
        # Most rows matching, not the best share: a shift of nearly a screen leaves a
        # sliver that matches by chance.
        score = float((mean <= _ROW).mean())
        # The slack decides whether it matches, the rows matching exactly which of the
        # shifts a pixel apart it is.
        matched = (int((means[1] <= _ROW).sum()), int((mean <= _ROW).sum()))
        if score >= _MATCH and (best is None or matched > best[0]):
            best = (matched, d)
    return (best[1], top, bottom) if best else (None, 0, 0)


def _signature(g: np.ndarray, n: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """A row's values per block of pixels, which blocks have something on them (off the
    pane's level, or not flat inside), and which are not flat inside (text, a picture)."""
    h = g.shape[0]
    blocks = g[:, : n * _BLOCK].reshape(h, n, _BLOCK)
    s = blocks.mean(axis=2)
    pane = float(np.median(s))
    text = blocks.std(axis=2) > _PLAIN
    return s, (np.abs(s - pane) > _PLAIN) | text, text


def _candidates(
    sa: np.ndarray,
    sb: np.ndarray,
    busy_a: np.ndarray,
    busy_b: np.ndarray,
    fixed: np.ndarray,
    moving: int | None = None,
) -> list[int]:
    """The shifts under which the two screens' rows look most alike, coarsely: each row as a
    few values across (what is fixed left out), every shift tried."""
    h, n = sa.shape
    k = max(1, n // _COARSE)
    ca = sa[:, : k * _COARSE].reshape(h, k, _COARSE).mean(axis=2)
    cb = sb[:, : k * _COARSE].reshape(h, k, _COARSE).mean(axis=2)
    # What is fixed is left out on both sides of a pairing, not set to the pane's level on
    # one: a tall bubble's tint fixed at one place would else differ from the same tint
    # moved, and the true shift lose to a chance one.
    loose = ~np.asarray(fixed[:, : k * _COARSE].reshape(h, k, _COARSE).any(axis=2))
    ra, rb = np.asarray(busy_a.any(axis=1)), np.asarray(busy_b.any(axis=1))
    scores = []
    # Under a bar the content shows only between the bars: a shift nearly that tall leaves
    # a sliver of a few rows on either side that matches by chance.
    span = h if moving is None else moving
    least = max(_LEAST, span // _SHARE)
    for d in range(-(span - least), span - least + 1):
        lo, hi = max(0, d), min(h, h + d)
        rows = ra[lo:hi] | rb[lo - d : hi - d]
        if int(rows.sum()) < _LEAST:
            continue
        m = (loose[lo:hi] & loose[lo - d : hi - d])[rows]
        if int(m.any(axis=1).sum()) < _LEAST:
            continue
        diff = (np.abs(ca[lo:hi][rows] - cb[lo - d : hi - d][rows]) * m).sum() / m.sum()
        scores.append((float(diff), d))
    scores.sort()
    return [d for _, d in scores[:_CANDIDATES]]


@dataclass
class _Screen:
    frame: Frame
    lines: list[Line]
    view: Box
    found: list[bubbles_mod.Bubble]
    at: int  # where its top row is on the tall strip
    seen: list[Line] = field(default_factory=list)  # every line given, view or not
    # The bubbles found on the whole viewport: a bar's blank rows tell the pane's colour
    # on a screen a tall bubble fills otherwise.
    raw: list[bubbles_mod.Bubble] = field(default_factory=list)
    full: Box = (0, 0, 0, 0)  # the viewport raw was found on


@dataclass
class Stitch:
    """The screens of one scrolled read of a thread region box (its x and width), each
    added as it is read. items() is the thread read whole."""

    box: Box
    exclude: Sequence[Box] = ()
    up: bool = False  # each screen read above the one before (scrolling back)
    segments: list[list[_Screen]] = field(default_factory=list)
    gaps: int = 0  # joins made by text, where no shift was found

    def add(self, frame: Frame, lines: Sequence[Line]) -> int | None:
        """A screen read after the last one: its lines (the whole screen's or the region's).
        The shift from the screen before, None for the first and where none was found."""
        view = bubbles_mod.viewport(frame, self.box)
        last = self.segments[-1][-1] if self.segments else None
        d, top, bottom = _shift(last.frame, frame, view) if last else (None, 0, 0)
        # A bar the content moved under (a compose box a draft grew) hides what runs under
        # it: a message there is cut at the bar, not whole where the bar begins. The screen
        # before saw the same bar, and is read again without it.
        bare = _between(view, top if top >= _LEAST else 0, bottom if bottom >= _LEAST else 0)
        if last is not None and d == 0:
            bare = _meet(bare, last.view)  # nothing moved to tell a bar by: the same as before
        if last is not None and d is not None and _taller(last.view, bare):
            self.segments[-1][-1] = last = _clipped(last, _meet(last.view, bare))
        screen = _clipped(self._screen(frame, lines, view), bare)
        if last is not None and d is not None:
            screen.at = last.at + d
            self.segments[-1].append(screen)
            return d
        if last is not None:
            self.gaps += 1
        self.segments.append([screen])
        return d

    def _screen(self, frame: Frame, lines: Sequence[Line], view: Box) -> _Screen:
        mine = [ln for ln in lines if _within(ln.box, view)]
        found = [
            b
            for b in bubbles_mod.bubbles(frame, view, _line(mine))
            if not any(_holds(e, b.box) for e in self.exclude)
        ]
        return _Screen(frame, mine, view, found, 0, list(lines), found, view)

    def items(self) -> list[listread.Item]:
        """The thread's messages, oldest first: each segment read whole, segments joined by
        their text."""
        out: list[listread.Item] = []
        for seg in self.segments:
            its = _read(seg, self.box)
            out = listread.merged(its, out)[0] if self.up else listread.merged(out, its)[0]
        return out


def _clipped(s: _Screen, view: Box) -> _Screen:
    """s seen through view, a part of its viewport: its lines inside it, its bubbles cut at
    its edges, those whose middle is outside it (the bar itself) left out."""
    if view == s.view:
        return s
    y0, y1 = view[1], view[1] + view[3]
    # At a bar's edge a bubble's tint ends where the bar's begins whether or not it runs on
    # under it: one that reaches the edge is taken as cut there.
    f0, f1 = s.full[1], s.full[1] + s.full[3]
    found = []
    for b in s.raw:
        x, y, w, h = b.box
        if not y0 <= y + h / 2 < y1:
            continue
        top = y < y0 or (y0 > f0 and y <= y0 + 1) or b.cut in ("top", "both")
        bottom = y + h > y1 or (y1 < f1 and y + h >= y1 - 1) or b.cut in ("bottom", "both")
        cut = "both" if top and bottom else "top" if top else "bottom" if bottom else ""
        ny0, ny1 = max(y, y0), min(y + h, y1)
        found.append(bubbles_mod.Bubble((x, ny0, w, ny1 - ny0), b.filled, cut))
    mine = [ln for ln in s.seen if _within(ln.box, view)]
    return replace(s, lines=mine, view=view, found=found)


def _between(view: Box, top: int, bottom: int) -> Box:
    x, y, w, h = view
    return x, y + top, w, max(0, h - top - bottom)


def _taller(a: Box, b: Box) -> bool:
    """Whether a reaches above or below b."""
    return a[1] < b[1] or a[1] + a[3] > b[1] + b[3]


def _meet(a: Box, b: Box) -> Box:
    """a's rows that are also b's."""
    y0, y1 = max(a[1], b[1]), min(a[1] + a[3], b[1] + b[3])
    return a[0], y0, a[2], max(0, y1 - y0)


def _line(lines: Sequence[Line]) -> int:
    hs = sorted(ln.box[3] for ln in lines) or [12]
    return int(1.5 * hs[len(hs) // 2])


def _within(a: Box, b: Box) -> bool:
    return b[0] <= a[0] + a[2] / 2 < b[0] + b[2] and b[1] <= a[1] and a[1] + a[3] <= b[1] + b[3]


def _holds(b: Box, r: Box) -> bool:
    cx, cy = r[0] + r[2] / 2, r[1] + r[3] / 2
    return b[0] <= cx < b[0] + b[2] and b[1] <= cy < b[1] + b[3]


def _moved(b: Box, d: int) -> Box:
    return b[0], b[1] + d, b[2], b[3]


def _read(seg: list[_Screen], box: Box) -> list[listread.Item]:
    """One segment's screens as one tall screen read by listread."""
    top = min(s.at for s in seg)
    seg = sorted(seg, key=lambda s: s.at)
    fixed = _overlays(seg)
    # Every bubble once, in tall coordinates, with the screens that show it.
    tall: list[tuple[Box, str, bool, list[int]]] = []  # box, cut, filled, screens
    for k, s in enumerate(seg):
        for b in s.found:
            if (k, b.box) in fixed:
                continue
            tb = _moved(b.box, s.at - top)
            hit = next((t for t in tall if _same(t[0], tb)), None)
            if hit is None:
                tall.append((tb, b.cut, b.filled, [k]))
                continue
            i = tall.index(hit)
            tall[i] = (_union(hit[0], tb), _cuts(hit, tb, b.cut), hit[2] or b.filled, [*hit[3], k])
    # Each line from one screen: a bubble's from the screen that shows it whole (and
    # furthest from the edges), any other from the screen whose middle is nearest it.
    lines: list[Line] = []
    for k, s in enumerate(seg):
        for ln in s.lines:
            if (k, ln.text, ln.box) in fixed:
                continue
            tl = _moved_line(ln, s.at - top)
            # The outermost bubble holding it: a card or picture inside a bubble is read
            # with it.
            holders = [t for t in tall if _holds(t[0], tl.box)]
            owner = max(holders, key=lambda t: t[0][2] * t[0][3]) if holders else None
            # A bubble taller than any screen shows whole is read a line at a time, each from
            # the screen it is furthest inside: from one screen it would lose the rest.
            if owner is not None and _whole(seg, owner[0], top):
                if _best(seg, owner, top) == k:
                    lines.append(tl)
            elif _nearest(seg, tl.box, top) == k:
                lines.append(tl)
    found = [bubbles_mod.Bubble(b, filled, cut) for b, cut, filled, _ in tall]
    found.sort(key=lambda b: (b.box[1], b.box[0]))
    height = max(s.at + s.view[1] + s.view[3] for s in seg) - top
    tall_box = (box[0], 0, box[2], height)
    return listread.items(lines, tall_box, "messages", found, tall_box)


def _moved_line(ln: Line, d: int) -> Line:
    words = tuple(Word(w.text, _moved(w.box, d)) for w in ln.words)
    return Line(ln.text, _moved(ln.box, d), words)


def _same(a: Box, b: Box) -> bool:
    """Two sightings of one bubble: the same sides, rows in common."""
    return (
        abs(a[0] - b[0]) <= bubbles_mod._SAME
        and abs(a[0] + a[2] - b[0] - b[2]) <= bubbles_mod._SAME
        and a[1] < b[1] + b[3]
        and b[1] < a[1] + a[3]
    )


def _union(a: Box, b: Box) -> Box:
    x0, y0 = min(a[0], b[0]), min(a[1], b[1])
    x1, y1 = max(a[0] + a[2], b[0] + b[2]), max(a[1] + a[3], b[1] + b[3])
    return x0, y0, x1 - x0, y1 - y0


def _cuts(hit: tuple[Box, str, bool, list[int]], b: Box, cut: str) -> str:
    """Where the bubble seen as hit and now as b is still cut: at its top only when every
    sighting reaching its top is cut there, and so for its bottom."""
    a, was = hit[0], hit[1]
    top = (a[1] < b[1] and was in ("top", "both")) or (b[1] < a[1] and cut in ("top", "both"))
    top |= a[1] == b[1] and was in ("top", "both") and cut in ("top", "both")
    ea, eb = a[1] + a[3], b[1] + b[3]
    bottom = (ea > eb and was in ("bottom", "both")) or (eb > ea and cut in ("bottom", "both"))
    bottom |= ea == eb and was in ("bottom", "both") and cut in ("bottom", "both")
    return "both" if top and bottom else "top" if top else "bottom" if bottom else ""


def _best(seg: list[_Screen], t: tuple[Box, str, bool, list[int]], top: int) -> int:
    """The screen a bubble is read from: one that shows it uncut, the one with the most
    room around it; else the one showing the most of it."""

    def room(k: int) -> tuple[int, int]:
        s = seg[k]
        v0, v1 = s.at - top + s.view[1], s.at - top + s.view[1] + s.view[3]
        b = t[0]
        shown = min(v1, b[1] + b[3]) - max(v0, b[1])
        whole = int(v0 < b[1] and b[1] + b[3] < v1)
        return whole, min(b[1] - v0, v1 - b[1] - b[3]) if whole else shown

    return max(t[3], key=room)


def _whole(seg: list[_Screen], b: Box, top: int) -> bool:
    """Whether some screen shows the bubble at b (tall coordinates) top to bottom."""
    for s in seg:
        v0 = s.at - top + s.view[1]
        if v0 < b[1] and b[1] + b[3] < v0 + s.view[3]:
            return True
    return False


def _nearest(seg: list[_Screen], b: Box, top: int) -> int:
    cy = b[1] + b[3] / 2

    def off(k: int) -> float:
        s = seg[k]
        mid = s.at - top + s.view[1] + s.view[3] / 2
        return abs(cy - mid)

    shown = [k for k, s in enumerate(seg) if _within(b, _moved(s.view, s.at - top))]
    return min(shown or range(len(seg)), key=off)


def _overlays(seg: list[_Screen]) -> set[tuple]:
    """What stays at one place on screen while the content moves under it: lines (as
    (screen, text, box)) and bubbles (as (screen, box)) at the same place on two screens
    the content moved between."""
    out: set[tuple] = set()
    for k in range(1, len(seg)):
        a, b = seg[k - 1], seg[k]
        if a.at == b.at:
            # A screen the content did not move to (the list's end reached) proves nothing
            # itself, but what was an overlay on the one before still is.
            out |= {(k, ln.text, ln.box) for ln in b.lines if (k - 1, ln.text, ln.box) in out}
            out |= {(k, x.box) for x in b.found if (k - 1, x.box) in out}
            continue
        la = {(ln.text, ln.box) for ln in a.lines}
        for ln in b.lines:
            if (ln.text, ln.box) in la:
                out |= {(k - 1, ln.text, ln.box), (k, ln.text, ln.box)}
        # A bubble taller than the viewport fills it on both screens, and is no overlay.
        ba = {x.box for x in a.found if x.cut != "both"}
        for x in b.found:
            if x.box in ba and x.cut != "both":
                out |= {(k - 1, x.box), (k, x.box)}
    return out
