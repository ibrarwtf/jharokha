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

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import numpy as np

from jharokha.core.environment import REJECT, Environment, crop
from jharokha.core.guard import EXPECT_CONFIDENCE, GENERIC
from jharokha.core.models import Box, Frame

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
SCALE_W = 15  # px: bars wider than this are the larger taskbar scale's
# An icon over its mark, by scale (larger?): its side and the rows between its lower edge
# and the marks' row, the same at the top and the bottom; and the plain margin a picture of
# it keeps round it (less than half the gap to the next icon at either scale).
ICON = {True: (30, 7), False: (20, 12)}
ICON_PAD = 3
# px an icon is looked for either side of where its mark puts it: a bar's centre moves a
# pixel as it grows, and the icon's row is fixed by the marks'.
PLAY_X, PLAY_Y = 3, 1

# A place on the taskbar is learnt as an app after this many sure readings there, this far
# apart: a dialog over another app's window reads as that app for as long as it is open,
# often over several frames a second or two apart.
SIGHTINGS, SIGHTING_GAP_S = 2, 10.0

# Windows Terminal's dark theme: the tab strip one dark grey ((46, 46, 46), darker while the
# window is not active) and, cut out of it, the selected tab in the body's colour ((12, 12,
# 12), as low as 8): both measured on the frame rather than fixed.
TAB_AREA = 0.2  # of the height: the strip sits at the top, under a taskbar there
TAB_GREY = (20, 70)  # the strip's grey
TAB_SAME = 3  # how far one row's typical grey may stray from the strip's
TAB_STEP = 12  # the least the body is darker than the strip
TAB_BODY_MAX = 24
TAB_TOL = 6
TAB_H = (20, 60)  # px: the strip's rows at the scales seen
TAB_MIN_W = 40  # px: the narrowest a tab gets before the terminal scrolls them
TAB_MARGIN = 24  # px: the most the first tab starts from the strip's left edge
TAB_FILL = 0.6  # of the cut-out in the body's colour


@dataclass(frozen=True)
class Front:
    """The taskbar's marks on a frame. x is the bar's centre, None when no app is in front
    (focus is outside the session's windows, or the app in front flashes for attention).
    tab is the selected tab of a dark Windows Terminal on the frame (see `tab`), None when
    none is seen."""

    side: str  # "top" or "bottom"
    row: int  # y of the marks' centre
    x: int | None
    width: int  # the bar's width, or the widest dot's: the scale the marks are drawn at
    tab: int | None = None
    dots: tuple[int, ...] = field(default=(), compare=False)  # the other marks' centres

    @property
    def wide(self) -> bool:
        """Whether the marks are the larger taskbar scale's; only a bar tells."""
        return self.width > SCALE_W

    def same(self, other: Front) -> bool:
        """Whether two frames have the same window in front: the bar under the same icon,
        or none on both. Icons are a bar's width and a gap apart or more, so a bar within
        its width of the other is under the same icon; counting icons instead would need
        the bar's height, which the marks do not give."""
        if self.x is None or other.x is None:
            return self.x is None and other.x is None
        return abs(self.x - other.x) <= max(self.width, other.width)

    def same_tab(self, other: Front) -> bool:
        """Whether a terminal shows the same tab selected on both frames; a frame where no
        tab is seen (a dialog over the strip) does not count as a change."""
        return self.tab is None or other.tab is None or self.tab == other.tab


def icon_box(f: Front, x: int) -> tuple[int, int, int, int]:
    """The picture of the icon over the mark at x on f's taskbar: the icon and a plain
    margin round it (x, y, w, h). f must show a bar, the only mark that tells the scale."""
    side, gap = ICON[f.wide]
    n = side + 2 * ICON_PAD
    return (x - side // 2 - ICON_PAD, f.row - gap - side - ICON_PAD, n, n)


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
    dots = tuple(sorted((d.x0 + d.x1) // 2 for d in row))
    if not on:
        return len(row), Front(side, cy, None, max(d.w for d in row), dots=dots)
    bar = max(on, key=lambda p: p.w)
    # a bar counts double: a row with one is the taskbar's more surely than dots alone
    return len(row) + 2, Front(side, cy, (bar.x0 + bar.x1) // 2, bar.w, dots=dots)


class Places:
    """Which app each place on the taskbar is, learnt over a server run: a place on the
    taskbar is an app, so once a frame read surely as an app by its text had the bar there,
    the bar there names that app on any later frame, whatever its text shows (a cleared
    terminal, a page under a tooltip, a web app with no page text).

    The text misreads in one way that matters here: a small window in front (a dialog, a
    task list, a pop-out) over a big one of another app reads as the app behind. So a place
    is learnt only after SIGHTINGS sure readings of the same app there, SIGHTING_GAP_S
    apart, with no sure reading of another app in between; a remembered place read surely
    as another app forgets every place, and so does a taskbar that moved or changed scale.
    Forgetting is the safe side: the text decides again.

    Given the frames, a place learnt also keeps its icon's picture (core.environment), and
    every later frame looks for the known pictures over the taskbar's marks: an icon that
    moved (one pinned, closed or reordered, the taskbar moved to the other edge) moves its
    place with it, and `where` gives each app's icon where it is now, in front or not. A
    picture that is not found surely moves nothing.

    With path, the pictures are kept in that file across runs (pixels of icons, no text,
    no places). One from an earlier run is where a click brings its app forward as soon as
    it is found on screen, but decides nothing about the app in front until one sure
    reading with the bar under it confirms it this run; a sure reading of another app
    there, or of that app elsewhere, drops it."""

    def __init__(self, path: Path | None = None) -> None:
        self._layout: tuple[str, int, bool] | None = None
        self._known: dict[int, tuple[str, int]] = {}  # bar x -> app, bar width
        # places read surely but not learnt yet: x -> app, bar width, sightings, last one's time
        self._seen: dict[int, tuple[str, int, int, float]] = {}
        self.env = Environment(path)
        # the pictures found on the frame looked at last: app -> x, trusted; the one at the bar
        self._frame: Frame | None = None
        self._found: dict[str, tuple[int, bool]] = {}
        self._at_bar: str | None = None
        self._bar_scores: dict[str, float] = {}  # each picture's score over the bar

    @staticmethod
    def _key(f: Front) -> tuple[str, int, bool]:
        # On a taskbar at the top the marks' row is the same at both scales: the bar's
        # width tells them apart.
        return (f.side, f.row, f.wide)

    @staticmethod
    def _at(table: Mapping[int, tuple[Any, ...]], x: int, width: int) -> int | None:
        """The place in table under the same icon as a bar at x (Front.same's test)."""
        return next((k for k, v in table.items() if abs(k - x) <= max(width, v[1])), None)

    @staticmethod
    def kind(f: Front) -> str:
        """The environment's kind for f's icons: a picture is of one scale."""
        return "taskbar-large" if f.wide else "taskbar-small"

    def _relayout(self, f: Front) -> None:
        if self._key(f) != self._layout:
            self._layout, self._known, self._seen = self._key(f), {}, {}

    def look(self, f: Front | None, frame: Frame | None) -> None:
        """Finds the known pictures over f's marks on frame and moves the places learnt this
        run to where their icons are now. Once per frame; app, where and learn call it."""
        if frame is None or frame is self._frame:
            return
        self._frame, self._found, self._at_bar, self._bar_scores = frame, {}, None, {}
        if f is None or f.x is None or not self.env.keys(self.kind(f)):
            return
        self._relayout(f)
        hits: dict[str, list[tuple[int, bool]]] = {}
        for x in (f.x, *f.dots):
            x0, y0, w, h = icon_box(f, x)
            best = self.env.best(
                self.kind(f), frame, (x0 - PLAY_X, y0 - PLAY_Y, w + 2 * PLAY_X, h + 2 * PLAY_Y)
            )
            if x == f.x:
                self._bar_scores = {k: v[0] for k, v in best.items()}
            m = self.env.choose(self.kind(f), best)
            if m is not None:
                hits.setdefault(m.key, []).append((x, m.trusted))
                if x == f.x:
                    self._at_bar = m.key
        # an app's icon is on the taskbar once: a picture over two marks is unsure of both
        self._found = {a: xs[0] for a, xs in hits.items() if len(xs) == 1}
        if self._at_bar not in self._found:
            self._at_bar = None
        for app, (x, trusted) in self._found.items():
            if not trusted:
                continue
            for k in [k for k, (a, w) in self._known.items() if a == app or abs(k - x) <= w]:
                del self._known[k]
            self._known[x] = (app, f.width)

    def app(self, f: Front | None, frame: Frame | None = None) -> str | None:
        """The app learnt at the bar's place on f; None when the place is not known yet, or
        frame shows the bar under an icon that is surely not that app's picture (another
        app's icon moved there, or its own under something the picture does not match): the
        text decides then. A picture unsure there (alike to another icon) leaves the place
        to decide, as before pictures."""
        self.look(f, frame)
        if f is None or f.x is None or self._key(f) != self._layout:
            return None
        k = self._at(self._known, f.x, f.width)
        if k is None:
            return None
        app = self._known[k][0]
        if frame is not None and frame is self._frame and app in self._bar_scores:
            if self._bar_scores[app] < REJECT:
                return None
        return app

    def where(self, f: Front | None, frame: Frame | None = None) -> dict[str, int]:
        """The x of each app's icon on f's taskbar: where a click brings that app forward.
        A place learnt this run (moved to its icon's picture on frame, when given), else a
        kept picture found on frame; empty while f shows no bar to tell the scale by."""
        self.look(f, frame)
        if f is None or f.x is None:
            return {}
        out = {a: x for a, (x, _) in self._found.items()} if frame is self._frame else {}
        if self._key(f) == self._layout:
            out.update({app: x for x, (app, _) in self._known.items()})
        return out

    def refutes(self, f: Front | None, frame: Frame | None, app: str, x: int) -> bool:
        """app's kept picture is surely not the icon at x on f's taskbar: a click there
        would bring another app forward. False without a picture of app at f's scale, or
        without a bar to tell the scale by: then nothing is known against x."""
        if frame is None or f is None or f.x is None or app not in self.env.keys(self.kind(f)):
            return False
        x0, y0, w, h = icon_box(f, x)
        best = self.env.best(
            self.kind(f), frame, (x0 - PLAY_X, y0 - PLAY_Y, w + 2 * PLAY_X, h + 2 * PLAY_Y)
        )
        return best[app][0] < REJECT

    def learn(
        self,
        f: Front | None,
        app: str | None,
        confidence: float,
        now: float,
        frame: Frame | None = None,
    ) -> None:
        """One frame's evidence: its front, the app its text names and how surely, at now
        (seconds, monotonic), and its pixels for the icons' pictures."""
        self.look(f, frame)
        if f is None or f.x is None:
            return  # without a bar the width is a dot's, which says nothing of the scale
        self._relayout(f)
        if app is None or app == GENERIC or confidence < EXPECT_CONFIDENCE:
            return
        kind, looked = self.kind(f), frame is not None and frame is self._frame
        if looked:
            pic = self._at_bar
            if pic is not None and pic != app:
                # the icon there is another app's, or the text misread a window over another:
                # both pictures are suspect, and every place with them
                self.env.drop(kind, pic)
                self.env.drop(kind, app)
                self._known, self._seen, self._found, self._at_bar = {}, {}, {}, None
            elif pic is None and app in self._found:
                # its picture over another icon: that is not its icon now, or the text
                # misread; either way the picture and its place are suspect
                self.env.drop(kind, app)
                del self._found[app]
                self._known = {k: v for k, v in self._known.items() if v[0] != app}
            elif pic == app and not self.env.trusted(kind, app):
                # the icon held while no server ran: one sure reading confirms what two
                # readings apart taught then
                self.env.confirm(kind, app)
                self._found[app] = (f.x, True)
                self.look_again(f, frame)
        k = self._at(self._known, f.x, f.width)
        if k is not None:
            if self._known[k][0] == app:
                if looked and app not in self.env.keys(kind):
                    self._keep(f, app, frame)
                return
            self._known, self._seen = {}, {}
        k = self._at(self._seen, f.x, f.width)
        if k is None or self._seen[k][0] != app:
            if k is not None:
                del self._seen[k]
            k, self._seen[f.x] = f.x, (app, f.width, 1, now)
        elif now - self._seen[k][3] >= SIGHTING_GAP_S:
            self._seen[k] = (app, f.width, self._seen[k][2] + 1, now)
        if self._seen[k][2] >= SIGHTINGS:
            self._known[k] = (app, self._seen.pop(k)[1])
            if looked:
                self._keep(f, app, frame)

    def look_again(self, f: Front, frame: Frame | None) -> None:
        self._frame = None
        self.look(f, frame)

    def _keep(self, f: Front, app: str, frame: Frame | None) -> None:
        """The icon over the bar on frame kept as app's picture, its badge corner left out."""
        if frame is None or f.x is None:
            return
        px = crop(frame, icon_box(f, f.x))
        if px is None:
            return
        side = ICON[f.wide][0]
        mask = np.ones(px.shape[:2], bool)
        # Windows draws an icon's badge (unread count, status, attention) over its upper
        # right corner, and it comes and goes
        mask[: ICON_PAD + side // 2, ICON_PAD + side // 2 :] = False
        self.env.learn(self.kind(f), app, px, mask)
        self.look_again(f, frame)


class Tabs:
    """The terminal tab last read at each taskbar place, for the input guard: a terminal
    brought back to the front shows whichever tab was selected in it meanwhile (another
    one opened, or picked by someone else), not the one jharokha last read there. Noted
    from frames jharokha read and from its own looks after input that kept the window in
    front (a click on a tab is ours to make); a taskbar switch teaches nothing, so the tab
    it brings back is checked. Forgotten when the taskbar moves or changes scale."""

    def __init__(self) -> None:
        self._layout: tuple[str, int, bool] | None = None
        self._tabs: dict[int, tuple[int, int]] = {}  # bar x -> tab, bar width

    def note(self, f: Front | None) -> None:
        if f is None or f.x is None:
            return
        key = Places._key(f)
        if key != self._layout:
            self._layout, self._tabs = key, {}
        if f.tab is None:
            return
        k = Places._at(self._tabs, f.x, f.width)
        if k is not None:
            del self._tabs[k]
        self._tabs[f.x] = (f.tab, f.width)

    def last(self, f: Front | None) -> int | None:
        """The tab last read at the bar's place on f; None when none was."""
        if f is None or f.x is None or Places._key(f) != self._layout:
            return None
        k = Places._at(self._tabs, f.x, f.width)
        return None if k is None else self._tabs[k][0]


def find(frame: Frame) -> Front | None:
    """The marks on the session's taskbar, at the top or the bottom of the frame, and the
    terminal tab selected (`tab`); None when neither edge shows marks (the taskbar hidden,
    covered, or no app running)."""
    a = np.frombuffer(frame.bgra, np.uint8).reshape(frame.height, frame.width, 4)
    n = min(frame.height // 2, max(72, int(frame.height * STRIP)))
    bottom = _in_strip(a[frame.height - n :, :, :3], "bottom", frame.height - n)
    top = _in_strip(a[:n, :, :3], "top", 0)
    f = max(bottom, top, key=lambda sf: sf[0])[1]  # a tie goes to the bottom, Windows' place
    return None if f is None else replace(f, tab=_tab(a[:, :, :3]))


# px from the marks to the taskbar's far edge: up from a taskbar at the bottom (the marks
# sit at its foot; it is 60 px tall at 125%), down from one at the top
TASKBAR_PX, TASKBAR_EDGE_PX = 64, 12


def apps_area(frame: Frame, f: Front | None) -> Box | None:
    """The client area less the session's taskbar, whose marks f are (find); None when no
    taskbar is seen. What changes there after an input (the clock) is not the input's."""
    if f is None:
        return None
    if f.side == "bottom":
        return (0, 0, frame.width, max(1, f.row - TASKBAR_PX))
    top = min(frame.height - 1, f.row + TASKBAR_EDGE_PX)
    return (0, top, frame.width, frame.height - top)


def tab(frame: Frame) -> int | None:
    """The selected tab of a Windows Terminal in the dark theme near the top of the frame,
    counted from 0 at the left; None when no such tab strip is seen.

    The strip is one colour and the selected tab is cut out of it in the body's colour, so
    it is found from the pixels alone, whatever its title says. Tabs are equally wide (the
    terminal's default), so the tab's left edge over its width counts the tabs before it:
    a title that changes moves nothing, and tabs narrowing as more open keep their count."""
    a = np.frombuffer(frame.bgra, np.uint8).reshape(frame.height, frame.width, 4)
    return _tab(a[:, :, :3])


@dataclass(frozen=True)
class Strip:
    """A dark Windows Terminal's tab strip: its rows (bottom inclusive), where its first tab
    starts, how wide every tab is and which one is selected."""

    top: int
    bottom: int
    left: int
    width: int
    selected: int

    def at(self, x: int) -> int | None:
        """The tab under column x; None left of the first."""
        return None if x < self.left else (x - self.left) // self.width


def strip(frame: Frame) -> Strip | None:
    """The tab strip of a dark Windows Terminal near the top of the frame, as `tab` finds
    it; None when none is seen."""
    a = np.frombuffer(frame.bgra, np.uint8).reshape(frame.height, frame.width, 4)
    found = _tab_span(a[:, :, :3])
    if found is None:
        return None
    y0, y1, x0, x1 = found
    k = _index(x0, x1)
    return None if k is None else Strip(y0, y1, x0 - k * (x1 - x0), x1 - x0, k)


def _strip(grey: np.ndarray) -> tuple[int, int, float, float] | None:
    """The tab strip in the rows' typical greys (grey: each row's commonest): the first run of
    TAB_H rows of one dark grey with the body, darker still, right under it; its first and
    last row, its grey and the body's."""
    y, n = 0, len(grey)
    while y < n:
        g = grey[y]
        end = y
        while end + 1 < n and abs(grey[end + 1] - g) <= TAB_SAME:
            end += 1
        under = grey[end + 3] if end + 3 < n else None
        if (
            TAB_GREY[0] <= g <= TAB_GREY[1]
            and TAB_H[0] <= end - y + 1 <= TAB_H[1]
            and under is not None
            and under <= min(TAB_BODY_MAX, g - TAB_STEP)
        ):
            return y, end, float(g), float(under)
        y = end + 1
    return None


def _tab(px: np.ndarray) -> int | None:
    span = _tab_span(px)
    return None if span is None else _index(span[2], span[3])


def _index(x0: int, x1: int) -> int | None:
    k = round(x0 / (x1 - x0))
    # equal tabs from a small margin at the left: a cut-out elsewhere is no tab (a pop-up
    # over the strip leaves a piece of the selected one)
    return k if 0 <= x0 - k * (x1 - x0) <= TAB_MARGIN else None


def _tab_span(px: np.ndarray) -> tuple[int, int, int, int] | None:
    """The strip's first and last row and the selected tab's columns, x1 exclusive."""
    h, w = px.shape[:2]
    top = px[: max(1, int(h * TAB_AREA))]
    # each row's commonest grey: the strip's on its rows, a wide selected tab, or one the
    # mouse is over, aside (every fourth pixel is plenty, and quick)
    levels = top[:, ::4].sum(axis=2, dtype=np.int64) // 3
    found_strip = _strip(np.array([np.bincount(r).argmax() for r in levels], float))
    if found_strip is None:
        return None
    y0, y1, strip_g, body_g = found_strip
    c = top[y0 : y1 + 4].astype(np.int16)
    grey = c.mean(axis=2)
    # the body's colour: grey, within a few levels of the body under the strip
    body = (np.abs(grey - body_g) <= TAB_TOL) & (c.max(axis=2) - c.min(axis=2) <= TAB_TOL)
    between = (grey >= body_g + TAB_STEP / 2) & (grey <= strip_g + TAB_SAME)
    last = y1 - y0  # the strip's last row, in c
    y = last - 4  # under the titles, above the strip's lower edge
    d = np.diff(np.concatenate([[0], body[y].astype(np.int8), [0]]))
    found = []
    for x0, x1 in zip(np.nonzero(d == 1)[0].tolist(), np.nonzero(d == -1)[0].tolist(), strict=True):
        if x1 - x0 < TAB_MIN_W:
            continue
        # the strip beside it, or a tab the mouse is over (between the two greys), two
        # pixels of smoothing allowed, or the frame's edge; not a pop-up over the strip
        left = x0 < 3 or bool(between[y, max(0, x0 - 4) : x0].any())
        right = x1 > w - 3 or bool(between[y, x1 : x1 + 4].any())
        # cut out to near the strip's top, title and icon aside, and open into the body
        fill = float(body[8 : y + 1, x0 + 6 : x1 - 6].mean())
        open_below = float(body[last + 3, x0:x1].mean()) >= TAB_FILL
        if left and right and fill >= TAB_FILL and open_below:
            found.append((x0, x1))
    return (y0, y1, *found[0]) if len(found) == 1 else None
