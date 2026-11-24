"""Which window is in front of the session, from its taskbar's pixels: no text read.

Windows 11 marks every running app on the taskbar with a small grey dot under its icon and
the app in front with a short accent-coloured bar in the dot's place. The marks share one
row under the icons, whether the taskbar is at the top or the bottom of the screen and at
any scale; app content beside the taskbar rarely draws a row of pills like it. A blue icon
sits right above the bar, so nothing above the bar is required to be blank. The light
theme's grey dots and the default blue accent are what is looked for.

`find` is cheap (two edge strips, a few ms) so it can run on every frame: the input guard
compares the front of the frame a caller last looked at with the front just before input
is sent."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from jharokha.core.models import Frame

STRIP = 0.07  # of the height, at least 72 px: the edge strips a taskbar can be in
PILL_H = (3, 6)  # px: a mark's height at the scales seen, its smoothed ends left out
BAR_W = (8, 32)  # px: the bar under the app in front
DOT_W = (4, 10)  # px: the dot under another running app
SPAN = 2  # px a mark's ends may move from one of its rows to the next
# Windows' default accent, blue: far more blue than red, more than green. A red or orange
# tile (an app asking for attention) is no bar.
BLUE_OVER_RED, BLUE_OVER_GREEN, BLUE_MIN = 80, 30, 140
PLAIN = 40  # the most a channel varies along the taskbar's plain colour beside a mark
GREY_SPREAD, GREY_LEVEL = 24, (50, 175)  # a dot's channels differ this little, within these


@dataclass(frozen=True)
class Front:
    """The taskbar's marks on a frame. x is the bar's centre, None when no app is in front
    (focus is outside the session's windows, or the app in front flashes for attention)."""

    side: str  # "top" or "bottom"
    row: int  # y of the marks' centre
    x: int | None
    width: int  # the bar's width, or the widest dot's: the scale the marks are drawn at

    def same(self, other: Front) -> bool:
        """Whether two frames have the same window in front: the bar under the same icon,
        or none on both. Icons are a bar's width and a gap apart or more, so a bar within
        its width of the other is under the same icon; counting icons instead would need
        the bar's height, which the marks do not give."""
        if self.x is None or other.x is None:
            return self.x is None and other.x is None
        return abs(self.x - other.x) <= max(self.width, other.width)


@dataclass(frozen=True)
class _Pill:
    y0: int
    y1: int  # inclusive
    x0: int
    x1: int  # exclusive

    @property
    def cy(self) -> float:
        return (self.y0 + self.y1) / 2

    @property
    def w(self) -> int:
        return self.x1 - self.x0


def _plain(c: np.ndarray) -> bool:
    return c.size == 0 or int((c.max(axis=0) - c.min(axis=0)).max()) <= PLAIN


def _alone(c: np.ndarray, y0: int, y1: int, x0: int, x1: int, above: bool) -> bool:
    """Whether the taskbar's plain colour surrounds a mark two pixels out (its rounded,
    smoothed ends take one): text strokes, and an icon's parts, have neighbours. Above a
    bar may be its icon."""
    h, w = c.shape[:2]
    sides = []
    if y1 + 2 < h:
        sides.append(c[y1 + 2, max(0, x0 - 2) : x1 + 2])
    if above and y0 >= 2:
        sides.append(c[y0 - 2, max(0, x0 - 2) : x1 + 2])
    if x0 >= 2:
        sides.append(c[y0 : y1 + 1, x0 - 2])
    if x1 + 1 < w:
        sides.append(c[y0 : y1 + 1, x1 + 1])
    return all(_plain(s) for s in sides)


def _pills(m: np.ndarray, c: np.ndarray, widths: tuple[int, int], bar: bool) -> list[_Pill]:
    """Short runs of mask m stacked a few rows high with the same ends, alone on c."""
    pad = np.zeros((m.shape[0], 1), np.int8)
    d = np.diff(np.hstack([pad, m.astype(np.int8), pad]), axis=1)
    rs, ss = np.nonzero(d == 1)
    _, es = np.nonzero(d == -1)
    # A mark's first and last rows are shorter (its ends are rounded): runs from two pixels
    keep = ((es - ss) >= 2) & ((es - ss) <= widths[1])
    # Stacks by the start of their last row's run: a run joins the stack ending on the row
    # above whose last run starts and ends within SPAN of its own.
    groups: list[list[int]] = []  # y0, y1, x0, x1, last run's start, last run's end
    prev: dict[int, list[int]] = {}
    cur: dict[int, list[int]] = {}
    row = -1
    for y, s, e in zip(*(a[keep].tolist() for a in (rs, ss, es)), strict=True):
        if y != row:
            prev, cur, row = (cur if y == row + 1 else {}), {}, y
        g = next(
            (
                g
                for k in range(s - SPAN, s + SPAN + 1)
                if (g := prev.get(k)) is not None and abs(g[5] - e) <= SPAN
            ),
            None,
        )
        if g is None:
            g = [y, y, s, e, s, e]
            groups.append(g)
        else:
            g[1], g[2], g[3], g[4], g[5] = y, min(g[2], s), max(g[3], e), s, e
        cur[s] = g
    out = []
    for y0, y1, x0, x1, _, _ in groups:
        if not PILL_H[0] <= y1 - y0 + 1 <= PILL_H[1] or x1 - x0 < widths[0]:
            continue
        if _alone(c, y0, y1, x0, x1, above=not bar):
            out.append(_Pill(y0, y1, x0, x1))
    return out


def _marks(strip: np.ndarray) -> tuple[list[_Pill], list[_Pill]]:
    c = strip.astype(np.int16)
    b, g, r = c[:, :, 0], c[:, :, 1], c[:, :, 2]
    blue = (b >= BLUE_MIN) & (b - r >= BLUE_OVER_RED) & (b - g >= BLUE_OVER_GREEN)
    hi, lo = np.maximum(np.maximum(b, g), r), np.minimum(np.minimum(b, g), r)
    grey = (hi - lo <= GREY_SPREAD) & (lo >= GREY_LEVEL[0]) & (hi <= GREY_LEVEL[1])
    return _pills(blue, c, BAR_W, True), _pills(grey, c, DOT_W, False)


def _same_row(a: _Pill, b: _Pill) -> bool:
    return abs(a.y0 - b.y0) <= 1 and abs(a.y1 - b.y1) <= 1


def _row(bars: list[_Pill], dots: list[_Pill]) -> tuple[list[_Pill], list[_Pill]]:
    """The marks' row: the most marks drawn alike (dots of one size, and bars) on exactly
    the same rows; its dots and bars."""
    best: tuple[list[_Pill], list[_Pill]] = ([], [])
    for d in dots:
        row = [o for o in dots if _same_row(o, d) and abs(o.w - d.w) <= SPAN]
        on = [b for b in bars if _same_row(b, d) and b.w > d.w]
        if len(row) + len(on) > len(best[0]) + len(best[1]):
            best = (row, on)
    return best


def _in_strip(strip: np.ndarray, side: str, y0: int) -> tuple[int, Front | None]:
    """The marks in one edge strip and how many there are."""
    bars, dots = _marks(strip)
    row, on = _row(bars, dots)
    # A lone bar (only the app in front running) is too like a selected tab's underline in
    # an app beside the taskbar to count on its own.
    if len(row) + len(on) < 2:
        return 0, None
    cy = y0 + round(row[0].cy)
    if not on:
        return len(row), Front(side, cy, None, max(d.w for d in row))
    bar = max(on, key=lambda p: p.w)
    # a bar counts double: a row with one is the taskbar's more surely than dots alone
    return len(row) + 2, Front(side, cy, (bar.x0 + bar.x1) // 2, bar.w)


def find(frame: Frame) -> Front | None:
    """The marks on the session's taskbar, at the top or the bottom of the frame; None when
    neither edge shows them (the taskbar hidden, covered, or no app running)."""
    a = np.frombuffer(frame.bgra, np.uint8).reshape(frame.height, frame.width, 4)
    n = min(frame.height // 2, max(72, int(frame.height * STRIP)))
    bottom = _in_strip(a[frame.height - n :, :, :3], "bottom", frame.height - n)
    top = _in_strip(a[:n, :, :3], "top", 0)
    return max(bottom, top, key=lambda sf: sf[0])[1]  # a tie goes to the bottom, Windows' place
