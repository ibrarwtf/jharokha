"""Bubbles from pixels: the filled or bordered rectangles a chat thread draws its messages,
pictures and cards in, found without any text. OCR lines cannot see them: a paragraph two
pitches below the one above in the same bubble reads like the next bubble, and a picture
holds no lines at all. They are a thread's message boundaries.

A tinted bubble is found by its colour (`_fills`): rows of its tint run from its left side
to its right past any text, at least in its padding, and its right padding keeps the tint
on every row down to its bottom, whatever an avatar hides of its left side. One the
viewport's edge cuts (`viewport`: the region below the app's bars) is marked cut there.

A rectangle's left side is a column where the background gives way to something else
(a fill, a border) on every row from its top to its bottom, its right side a column where
something gives way to the background along the same rows. Glyphs make such columns too,
but only as tall as a letter: a side must run at least a line. A hole of background inside
a rectangle bounded the other way round (something, then background, then something) is a
rectangle too: a card's white body inside a tinted bubble."""

from __future__ import annotations

from typing import TYPE_CHECKING, NamedTuple

from jharokha.core.lazy import LazyNumpy
from jharokha.core.models import Box, Frame

if TYPE_CHECKING:
    import numpy as np
else:
    np = LazyNumpy(globals())

# Levels any channel must differ from the background by. Teams paints others' bubbles
# 10 below a white pane, a picture's border 8 to 15, and leaves a flat white 1 to 3 off.
_MARGIN = 6
_SIDE = 2  # px a side may wander from row to row as the codec smears it
_SPAN = 3  # px two sides' tops (or bottoms) may differ and still bound one rectangle
_WIDE = 1.5  # line heights: the narrowest rectangle, a few characters
_SAME = 4  # px: a rectangle this close inside another on every side is the same one
# px inside a rectangle's sides where its fill is looked at: past a border, inside the
# padding a bubble keeps around its text.
_RING = (3, 7)
_AVATAR = 2  # line heights an avatar beside a bubble's first rows may hide of its left side
_FLAT = 2  # levels two neighbouring pixels of one flat colour differ by
_TINT = 4  # levels a pixel may differ from a bubble's tint and still be it
_OPEN = 8  # levels a bubble's tint differs from the pane by, at least
# px of a tinted bubble's right side looked at for its tint row by row: its padding (16 px at
# 1.25 scale) past any text, less a rounded corner's narrowing.
_PAD = 12
_EDGE = 1  # px from the viewport's edge at which a bubble is cut by it
_RULE = 0.9  # of a row's width in one colour for it to be a bar's border
_BAR = 48  # px at the region's top and bottom where a bar's border is looked for


class Bubble(NamedTuple):
    box: Box
    filled: bool  # painted in a tint, as a message is; a picture or a card is only bordered
    # "top", "bottom" or "both": the side of it the viewport's edge hides. The message goes
    # on past that edge; the next scroll shows the rest.
    cut: str = ""


def bubbles(frame: Frame, region: Box, line: int = 18) -> list[Bubble]:
    """The bubbles inside region (a thread's `viewport`), top to bottom: the tinted ones
    from runs of their colour (`_fills`), and the rectangles their sides bound (`boxes`),
    each with whether it is filled: most of a ring just inside its sides differs from the
    background (the padding of a bubble's tint around its text), rather than being the
    background inside a border (a card) or whatever a picture shows at its edge. One the
    region's top or bottom cuts says which."""
    view = _clip(frame, region)
    found, other, (rx, ry) = _scan(frame, view, line)
    sided = []
    a, b = _RING
    for x, y, w, h in found:
        m = other[y - ry : y - ry + h, x - rx : x - rx + w]
        ring = [m[a:b, a:-a], m[-b:-a, a:-a], m[b:-b, a:b], m[b:-b, -b:-a]]
        n = sum(r.size for r in ring)
        sided.append(Bubble((x, y, w, h), n > 0 and 2 * sum(int(r.sum()) for r in ring) > n))
    tinted = [Bubble(f, True) for f in _fills(frame, view, line)]
    # A tint's own runs see past an avatar over its side, which sides do not: a filled
    # box around a tinted one is that bubble with the avatar, or the region's own edges.
    sided = [
        s for s in sided if not (s.filled and any(_inside(t.box, _grown(s.box)) for t in tinted))
    ]
    out: list[Bubble] = []
    for bub in tinted + sorted(sided, key=lambda s: -s.box[2] * s.box[3]):
        if not any(_near(bub.box, o.box) for o in out):
            out.append(bub._replace(cut=_cut(bub.box, view)))
    return sorted(out, key=lambda s: (s.box[1], s.box[0]))


def _grown(b: Box) -> Box:
    return b[0] - _SAME, b[1] - _SAME, b[2] + 2 * _SAME, b[3] + 2 * _SAME


def _cut(b: Box, view: Box) -> str:
    top = b[1] <= view[1] + _EDGE
    bottom = b[1] + b[3] >= view[1] + view[3] - _EDGE
    return "both" if top and bottom else "top" if top else "bottom" if bottom else ""


def viewport(frame: Frame, region: Box) -> Box:
    """region without the app's bars across its top and bottom: what scrolls lies between
    the rule closest to its middle in its top and bottom few rows, a row of one colour
    across nearly all its width that is not the background (a header's border). A message
    scrolled under a bar is cut at the rule, not at the region's edge."""
    rx, ry, rw, rh = _clip(frame, region)
    if rw < 3 or rh < 3:
        return rx, ry, rw, rh
    a = np.frombuffer(frame.bgra, np.uint8).reshape(frame.height, frame.width, 4)
    px = a[ry : ry + rh, rx : rx + rw, :3].astype(np.int16)
    bg = np.array(_background(px), np.int16)
    mid = np.median(px, axis=1).astype(np.int16)  # each row's most common colour, nearly
    flat = (np.abs(px - mid[:, None, :]).max(axis=2) <= _TINT).mean(axis=1) >= _RULE
    rule = flat & (np.abs(mid - bg).max(axis=1) >= _MARGIN)
    band = min(rh // 4, _BAR)
    top = [y for y in range(band) if rule[y]]
    bottom = [y for y in range(rh - band, rh) if rule[y]]
    y0 = top[-1] + 1 if top else 0
    y1 = bottom[0] if bottom else rh
    return rx, ry + y0, rw, max(0, y1 - y0)


def _fills(frame: Frame, region: Box, line: int) -> list[Box]:
    """The tinted rectangles in region, from runs of one colour: a row of a bubble's tint
    at least a line long opens one (its padding above the text), and it goes on down while
    its right padding keeps the tint, whatever lies between (text, a quote's card, a
    picture). Its left side is the leftmost run it had: an avatar over that side hides it
    in some rows only. It must start and end on a row clear of its tint (or at the region's
    edge): a flat disc (an initials avatar) narrows into its rows instead."""
    rx, ry, rw, rh = _clip(frame, region)
    if rw < line or rh < 2:
        return []
    a = np.frombuffer(frame.bgra, np.uint8).reshape(frame.height, frame.width, 4)
    px = a[ry : ry + rh, rx : rx + rw, :3].astype(np.int16)
    bg = np.array(_background(px), np.int16)
    other = np.abs(px - bg).max(axis=2) >= _MARGIN
    same = np.abs(px[:, 1:] - px[:, :-1]).max(axis=2) <= _FLAT
    run = np.zeros((rh, rw + 1), np.int8)
    run[:, 1:-1] = same & other[:, 1:] & other[:, :-1]
    edges = np.diff(run, axis=1)  # a run of pixel pairs from x (+1) up to x (-1)
    open_: list[_Tint] = []
    found: list[tuple[_Tint, int]] = []  # with its last row

    def tint(y: int, x0: int, x1: int, c: np.ndarray, near: int = _TINT) -> np.ndarray:
        x0 = max(0, x0)
        return (np.abs(px[y, x0 : x1 + 1] - c).max(axis=1) <= near) & other[y, x0 : x1 + 1]

    for y in range(rh):
        starts = np.flatnonzero(edges[y] == 1)
        ends = np.flatnonzero(edges[y] == -1)
        runs = [(int(s), int(e)) for s, e in zip(starts, ends, strict=True) if e - s >= line]
        going = []
        for t in open_:
            # The codec shades one tint a few levels apart from block to block down a
            # bubble.
            if tint(y, t.x1 - _PAD, t.x1, t.rgb, 2 * _TINT).sum() < _PAD // 3:
                found.append((t, y - 1))
            else:
                going.append(t)
        for s, e in runs:
            c = px[y, (s + e) // 2]
            # Every rectangle the run overlaps in its tint is one bubble: where the viewport
            # cuts a bubble's top its first rows are text, whose gaps open pieces of it.
            over = [t for t in going if t.x0 <= e and t.x1 >= s and _alike(t.rgb, c)]
            if over:
                for t in over[1:]:
                    going.remove(t)
                t = over[0]
                t.x0 = min([s, *(o.x0 for o in over)])
                t.x1 = max([e, *(o.x1 for o in over)])
                t.top = min(o.top for o in over)
            elif not any(t.x0 <= (s + e) // 2 <= t.x1 for t in going):
                # A bubble's tint stands well off the pane; a shade barely off it is a
                # highlight or the codec's smear.
                if int(np.abs(c - bg).max()) >= _OPEN:
                    going.append(_Tint(s, e, y, c))
        open_ = going
    found += [(t, rh - 1) for t in open_]
    out: list[Box] = []
    for t, bottom in found:
        x0, x1, top = t.x0, t.x1, t.top
        h = bottom - top + 1
        touches = top <= _EDGE or bottom >= rh - 1 - _EDGE
        if h < (2 if touches else line):
            continue
        clear = True
        for y in (top - 1, bottom + 1):
            if 0 <= y < rh and 4 * int(tint(y, x0, x1, t.rgb).sum()) > x1 - x0 + 1:
                clear = False
        # A one-word bubble is still a few characters wide with its padding; a band down
        # the region's side (the next pane's edge) is narrower.
        if clear and x1 - x0 + 1 >= 2 * line:
            out.append((x0 + rx, top + ry, x1 - x0 + 1, h))
    # The codec shades one bubble's tint in blocks: a block of another shade inside a
    # bubble is no bubble of its own.
    out.sort(key=lambda b: -b[2] * b[3])
    kept: list[Box] = []
    for b in out:
        if not any(2 * _overlap(b, k) > b[2] * b[3] for k in kept):
            kept.append(b)
    return sorted(kept, key=lambda b: (b[1], b[0]))


class _Tint:
    """A tinted rectangle while its rows are being found."""

    def __init__(self, x0: int, x1: int, top: int, rgb: np.ndarray) -> None:
        self.x0, self.x1, self.top, self.rgb = x0, x1, top, rgb


def _alike(a: np.ndarray, b: np.ndarray) -> bool:
    return int(np.abs(a - b).max()) <= 2 * _TINT


def _overlap(a: Box, b: Box) -> int:
    w = min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0])
    h = min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1])
    return max(0, w) * max(0, h)


def boxes(frame: Frame, region: Box, line: int = 18) -> list[Box]:
    """The rectangles inside region that stand out from its background, at least line tall
    and a few characters wide, as (x, y, w, h) in client pixels, top to bottom."""
    return _scan(frame, region, line)[0]


def _scan(frame: Frame, region: Box, line: int) -> tuple[list[Box], np.ndarray, tuple[int, int]]:
    """boxes, the mask of what differs from the background, and the mask's origin."""
    rx, ry, rw, rh = _clip(frame, region)
    a = np.frombuffer(frame.bgra, np.uint8).reshape(frame.height, frame.width, 4)
    px = a[ry : ry + rh, rx : rx + rw, :3].astype(np.int16)
    if rw < 3 or rh < line:
        return [], np.zeros((rh, rw), np.int8), (rx, ry)
    bg = _background(px)
    other = (np.abs(px - np.array(bg, np.int16)).max(axis=2) >= _MARGIN).astype(np.int8)
    # Beyond the region is background: a rectangle the region's side cuts still has sides.
    pad = np.zeros((rh, rw + 2), np.int8)
    pad[:, 1:-1] = other
    step = np.diff(pad, axis=1)  # +1: background then something at x; -1: something then bg
    rises = _sides(step[:, :-1] == 1, line)  # at x: x is something, x - 1 background
    falls = _sides(step[:, 1:] == -1, line)  # at x: x is something, x + 1 background
    wide = int(_WIDE * line)
    outer = _pairs(rises, falls, wide, line)
    # A hole runs from the column after a fall to the one before a rise.
    hollow = _pairs(
        [(x + 1, t, e) for x, t, e in falls], [(x - 1, t, e) for x, t, e in rises], wide, line
    )
    holes = [b for b in hollow if any(_inside(b, o) and b != o for o in outer)]
    out = _distinct(outer + holes)
    found = sorted(((x + rx, y + ry, w, h) for x, y, w, h in out), key=lambda b: (b[1], b[0]))
    return found, other, (rx, ry)


def _clip(frame: Frame, region: Box) -> Box:
    x, y, w, h = region
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(frame.width, x + w), min(frame.height, y + h)
    return x0, y0, max(0, x1 - x0), max(0, y1 - y0)


def _background(px: np.ndarray) -> tuple[int, int, int]:
    """The pane its bubbles sit on: the most common colour of the rows of one colour across
    (the blanks between bubbles), else the region's most common colour on a sparse grid.
    A bubble taller than half the region would be its most common colour."""
    mid = np.median(px, axis=1).astype(np.int16)
    blank = (np.abs(px - mid[:, None, :]).max(axis=2) <= _TINT).mean(axis=1) >= _RULE
    s = mid[blank].astype(np.int32) if blank.sum() >= 2 else px[::4, ::4].reshape(-1, 3)
    s = s.astype(np.int32)
    # The codec moves a flat colour by a level or two; count colours in steps of 4.
    packed = ((s[:, 0] >> 2) << 12) | ((s[:, 1] >> 2) << 6) | (s[:, 2] >> 2)
    values, counts = np.unique(packed, return_counts=True)
    top = packed == values[int(counts.argmax())]
    r, g, b = (int(np.median(s[top, i])) for i in range(3))
    return r, g, b


def _sides(hit: np.ndarray, line: int) -> list[tuple[int, int, int]]:
    """(x, top, bottom) of each run down a column of hit at least line tall, a hit in the
    column beside counting too so a side the codec moved by a pixel stays one run."""
    near = hit.copy()
    for d in range(1, _SIDE):
        near[:, d:] |= hit[:, :-d]
        near[:, :-d] |= hit[:, d:]
    col = np.zeros((near.shape[0] + 2, near.shape[1]), np.int8)
    col[1:-1] = near
    d = np.diff(col, axis=0)
    starts = np.argwhere(d.T == 1)  # (x, y), by x then y
    ends = np.argwhere(d.T == -1)
    long = (ends[:, 1] - starts[:, 1]) >= line
    runs = [
        (int(x), int(t), int(e)) for (x, t), (_, e) in zip(starts[long], ends[long], strict=True)
    ]
    # Neighbouring columns repeat a side the codec smeared: keep the middle one.
    groups: list[list[tuple[int, int, int]]] = []
    for x, t, e in sorted(runs, key=lambda r: (r[1], r[2], r[0])):
        g = groups[-1] if groups else None
        if g and g[-1][1] == t and g[-1][2] == e and x - g[-1][0] <= _SIDE:
            g.append((x, t, e))
        else:
            groups.append([(x, t, e)])
    return [g[len(g) // 2] for g in groups]


def _pairs(
    lefts: list[tuple[int, int, int]],
    rights: list[tuple[int, int, int]],
    wide: int,
    line: int,
) -> list[Box]:
    """Each left side with the farthest right side along the same rows: a border's inner
    edge, or a line drawn inside a picture, is a nearer one. A left side that starts up to
    an avatar's height below its right side and ends with it bounds the right side's rows:
    the avatar beside a bubble's first rows hides its left side there."""
    out = []
    for xl, t, e in lefts:
        whole, part = [], []
        for xr, t2, e2 in rights:
            if xr - xl + 1 < wide:
                continue
            top, bottom = abs(t2 - t) <= _SPAN, abs(e2 - e) <= _SPAN
            if top and bottom:
                whole.append((xr, t, e))
            elif bottom and t2 < t <= t2 + _AVATAR * line:
                part.append((xr, t2, e))
        if whole or part:
            xr, t0, e0 = max(whole or part)
            out.append((xl, t0, xr - xl + 1, e0 - t0))
    return out


def _inside(a: Box, b: Box) -> bool:
    return (
        b[0] <= a[0] and b[1] <= a[1] and a[0] + a[2] <= b[0] + b[2] and a[1] + a[3] <= b[1] + b[3]
    )


def _distinct(found: list[Box]) -> list[Box]:
    """found without repeats: a rectangle within a few pixels of a larger one on every side
    (a bordered picture's white inside, a side found twice) is that one."""
    out: list[Box] = []
    for b in sorted(set(found), key=lambda b: -b[2] * b[3]):
        if any(_near(b, o) for o in out):
            continue
        out.append(b)
    return out


def _near(a: Box, b: Box) -> bool:
    return (
        abs(a[0] - b[0]) <= _SAME
        and abs(a[1] - b[1]) <= _SAME
        and abs(a[0] + a[2] - b[0] - b[2]) <= _SAME
        and abs(a[1] + a[3] - b[1] - b[3]) <= _SAME
    )
