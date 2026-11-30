"""What the server needs from a platform: a window, a frame of it, text in the frame.
`win/` implements it for Windows; tests implement it with synthetic screens."""

from __future__ import annotations

import io
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

from PIL import Image

from jharokha.core.cache import FrameCache
from jharokha.core.models import Box, Frame, Line, Point, WindowInfo
from jharokha.core.panes import reading_panes
from jharokha.core.text import clean, reading_order
from jharokha.core.watch import changed_bbox


class ScreenError(Exception):
    """code is one of: not_windows, window_not_found, minimized, locked, no_frames,
    ocr_unavailable, region_out_of_bounds, timeout, covered, not_foreground, bad_key,
    verify_unavailable, clipboard_busy, bad_prompt, bad_argument, read_only (a source with no
    input path: a capture device); refusals of input, where
    nothing was sent: wrong_app, front_changed, irreversible, input_leased, user_active."""

    def __init__(self, code: str, message: str, sent: int | None = None) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code
        # Typing stopped part-way (the user's own key): how many characters went before.
        self.sent = sent


class Source(Protocol):
    def window(self, window_title: str | None) -> WindowInfo | None: ...
    def candidates(self) -> list[str]: ...
    def frame(self, w: WindowInfo) -> Frame: ...
    def ocr(self, frame: Frame, region: Box | None) -> list[Line]: ...
    def reread(self, frame: Frame, boxes: list[Box], margin: float = 0.5) -> list[str]:
        """The second engine's text in each box, read with margin x its height around it:
        0.5 for a line Windows OCR found, 0 for a terminal row strip (core.rows)."""
        ...

    def scroll(self, w: WindowInfo, x: int, y: int, ticks: int) -> None: ...
    def click(self, w: WindowInfo, x: int, y: int, button: str, double: bool) -> None: ...
    def type_text(
        self, w: WindowInfo, text: str, focus_at: Point | None = None, paste: bool = False
    ) -> None: ...
    def press(self, w: WindowInfo, combo: str, focus_at: Point | None = None) -> None: ...
    def paste_line(self, w: WindowInfo, text: str) -> None:
        """One line pasted, no Enter, once it is on screen. Raises
        ScreenError("paste_failed") when it never arrived or something else did."""
        ...

    def clipboard(self, w: WindowInfo, text: str) -> Callable[[], None]:
        """text put in this machine's clipboard, where the session reads it on its own
        (Get-Clipboard); the returned call puts the clipboard back as it was."""
        ...

    def guard_state(self, w: WindowInfo) -> dict[str, Any]:
        """{"warnings": [...], "input": {...}}: parts of the client hidden from view
        (core.guard.warnings), and for input another process's lease on the window
        ({"pid", "idle_s"} or None) and the seconds since the user's last input (None
        when the last input was this process's own)."""
        ...


@dataclass(frozen=True)
class Settled:
    """How a wait for the screen to hold still ended."""

    ms: int
    ended: str  # still (quiet long enough), max (still changing when the time ran out)
    looks: int  # frames compared
    changes: int  # of them, how many differed from the one before
    quiet_ms: int  # since the last change, when it ended
    # After an input (Screen.answer): whether the screen differed from the frame before
    # it. None for a plain wait to hold still.
    changed: bool | None = None

    def head(self) -> str:
        """What a tool's head line says of it: whether an input changed anything, the
        time, and a screen that never held."""
        said = "" if self.changed is None else f"changed={str(self.changed).lower()} "
        if self.ended == "max":
            return f"{said}settled_ms={self.ms} settle=max (still changing: {self.changes} changes)"
        return f"{said}settled_ms={self.ms}"

    def as_dict(self) -> dict[str, Any]:
        return {
            "settled_ms": self.ms,
            "ended": self.ended,
            "looks": self.looks,
            "changes": self.changes,
            "quiet_ms": self.quiet_ms,
        } | ({} if self.changed is None else {"changed": self.changed})


class Screen:
    """One reading of the window: frame plus OCR lines, cached across calls."""

    def __init__(self, source: Source) -> None:
        self.source = source
        self.cache = FrameCache()
        self.last: Frame | None = None  # the latest frame, for what a tool's reply was about
        self.title: str | None = None  # its window's

    def window(self, window_title: str | None) -> WindowInfo:
        w = self.source.window(window_title)
        if w is None:
            names = ", ".join(repr(c) for c in self.source.candidates()) or "none"
            raise ScreenError(
                "window_not_found",
                f"No remote-desktop window found. Candidates: {names}. "
                "Open the remote session, or start jharokha with --window-title <part of it>.",
            )
        if w.minimized:
            raise ScreenError(
                "minimized",
                f"'{w.title}' is minimized and RDP sends no frames to a minimized window. "
                "Restore it (it may stay behind other windows) and retry.",
            )
        return w

    def frame(self, window_title: str | None) -> tuple[WindowInfo, Frame]:
        w = self.window(window_title)
        frame = self.source.frame(w)
        if not any(frame.bgra):
            raise ScreenError(
                "no_frames", f"'{w.title}' rendered black; the session may be disconnected."
            )
        self.last, self.title = frame, w.title
        return w, frame

    def settle(
        self, window_title: str | None, max_s: float = 3.0, box: Box | None = None
    ) -> Settled:
        """Wait until the window stops changing after input: at least MIN_SETTLE_S, since the
        RDP client takes a moment to paint anything, then QUIET_S without a change, or
        max_s for screens that never stop (a spinner). With box, only changes inside it count:
        a caret blinking elsewhere (Teams' compose box) never lets the whole window hold still.
        Says which of the two ended it: a screen still moving at max_s is no settled one."""
        start = time.monotonic()
        _, prev = self.frame(window_title)
        quiet_since = start
        looks = changes = 0
        while True:
            time.sleep(POLL_S)
            _, cur = self.frame(window_title)
            looks += 1
            now = time.monotonic()
            moved = changed_bbox(prev, cur)
            if moved is not None and (box is None or _meets(moved, box)):
                quiet_since = now
                changes += 1
            prev = cur
            settled = now - start >= MIN_SETTLE_S and now - quiet_since >= QUIET_S
            if settled or now - start >= max_s:
                return Settled(
                    int((now - start) * 1000),
                    "still" if settled else "max",
                    looks,
                    changes,
                    int((now - quiet_since) * 1000),
                )

    def answer(
        self,
        window_title: str | None,
        before: Frame,
        box: Box | None = None,
        elsewhere: Box | None = None,
        max_s: float = 3.0,
    ) -> Settled:
        """Wait for the screen's answer to an input: until box (the whole window when None)
        differs from before, the frame taken just before the input, then until it holds
        still for ANSWER_QUIET_S, or max_s for one that never stops (a spinner). Nothing
        different within ANSWER_S is no answer (changed=False); elsewhere, when given, is
        then looked at once, for an effect away from the box (a dialog a click opened).
        A change of at most a caret's area never counts (watch.changed_bbox), and a blink
        cannot hold the wait open: its half period is longer than the quiet time."""
        start = time.monotonic()
        prev, changed = before, False
        quiet_since = start
        looks = changes = 0
        while True:
            time.sleep(ANSWER_POLL_S)
            _, cur = self.frame(window_title)
            looks += 1
            now = time.monotonic()
            # until the first change, against the frame before the input; then frame to frame
            moved = changed_bbox(prev if changed else before, cur, box) is not None
            if not changed and not moved and now - start >= ANSWER_S and elsewhere is not None:
                box, elsewhere = elsewhere, None
                moved = changed_bbox(before, cur, box) is not None
            if moved:
                changed, quiet_since = True, now
                changes += 1
            prev = cur
            if not changed and now - start >= ANSWER_S:
                return Settled(int((now - start) * 1000), "still", looks, 0, 0, False)
            settled = changed and now - quiet_since >= ANSWER_QUIET_S
            if settled or now - start >= max_s:
                return Settled(
                    int((now - start) * 1000),
                    "still" if settled else "max",
                    looks,
                    changes,
                    int((now - quiet_since) * 1000),
                    True,
                )

    def read(self, window_title: str | None, region: Box | None) -> tuple[Frame, list[Line]]:
        w, frame = self.frame(window_title)
        return frame, self.lines(frame, region)

    def lines(self, frame: Frame, region: Box | None) -> list[Line]:
        """The frame's text (or a region's) in reading order, OCR'd once per frame."""
        if region:
            check_region(region, frame)
        lines = self.cache.get(frame, region)
        if lines is None:
            lines = reading_order(self.source.ocr(frame, region), reading_panes(frame, region))
            self.cache.put(frame, region, lines)
        return lines

    def verify(self, frame: Frame, lines: list[Line], which: list[int]) -> dict[int, str]:
        """Second readings of lines[i] for i in which (at most MAX_VERIFY), by index."""
        which = which[:MAX_VERIFY]
        texts = self.source.reread(frame, [lines[i].box for i in which]) if which else []
        return {i: clean(t) for i, t in zip(which, texts, strict=True)}


MIN_SETTLE_S, QUIET_S, POLL_S = 0.4, 0.3, 0.1
# After an input: how long the screen gets to start answering (a little past the 0.4 s
# floor the plain settle above never looked beyond), how long it must then hold still (a
# few of the remote client's frame intervals; under half a caret blink's period, so a
# blink never keeps it open), and how often it is looked at.
ANSWER_S, ANSWER_QUIET_S, ANSWER_POLL_S = 0.8, 0.15, 0.05
ANSWER_PX = 150  # half the side of the box watched around a click's point
MAX_VERIFY = 40  # about 30 ms each: a second or two at most


def watched(frame: Frame, point: Point | None, apps: Box | None = None) -> tuple[Box, Box | None]:
    """What Screen.answer watches after an input: for one at a point (a click, a scroll at
    the point), the box ANSWER_PX around it, and the apps' area elsewhere; for keys, the
    apps' area. apps is the client area less the session's taskbar (its clock ticks), the
    whole client when None."""
    area = apps or (0, 0, frame.width, frame.height)
    if point is None:
        return area, None
    x0, y0 = max(0, point[0] - ANSWER_PX), max(0, point[1] - ANSWER_PX)
    x1 = min(frame.width, point[0] + ANSWER_PX)
    y1 = min(frame.height, point[1] + ANSWER_PX)
    return (x0, y0, x1 - x0, y1 - y0), area


def check_region(region: Box, frame: Frame) -> None:
    x, y, w, h = region
    if x < 0 or y < 0 or w <= 0 or h <= 0 or x + w > frame.width or y + h > frame.height:
        raise ScreenError(
            "region_out_of_bounds",
            f"region {list(region)} is outside the {frame.width}x{frame.height} client area; "
            "region is [x, y, width, height] in client pixels.",
        )


def image(frame: Frame, region: Box | None, max_long_edge: int) -> tuple[bytes, Box, float]:
    """WebP of the region (or whole frame), downscaled so the long edge fits. Returns the
    bytes, the region used, and the scale from client pixels to image pixels."""
    img = frame.image()
    box = region or (0, 0, frame.width, frame.height)
    if region:
        check_region(region, frame)
        img = img.crop((box[0], box[1], box[0] + box[2], box[1] + box[3]))
    scale = min(1.0, max_long_edge / max(img.size))
    if scale < 1.0:
        img = img.resize(
            (round(img.width * scale), round(img.height * scale)), Image.Resampling.LANCZOS
        )
    buf = io.BytesIO()
    # The model is billed by pixels, but clients size a result by its base64: a lossless
    # PNG of a downscaled screen is 250-400 KB, which Claude Code counts as ~100k tokens
    # per call. Lossy WebP is ~5x smaller with text still legible.
    img.convert("RGB").save(buf, "WEBP", quality=80, method=6)
    return buf.getvalue(), box, scale


def _meets(a: Box, b: Box) -> bool:
    return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]
