"""core.actions' Executor over a Session: a frame read as the read tools read it (the app and
view identified, its regions placed, terminal grids read row by row), and input sent
through the Source, whose own guards (another agent's lease, someone at this computer)
refuse it with the same codes as the input tools."""

from __future__ import annotations

import time
from collections.abc import Callable
from typing import Any

from jharokha.core.actions import Snapshot
from jharokha.core.models import Box, Frame, Line, Point, WindowInfo
from jharokha.core.screen import MAX_VERIFY, ScreenError, Settled, watched
from jharokha.core.session import Session
from jharokha.core.text import looks_locked
from jharokha.core.watch import changed_bbox

# kind (click, type, press, scroll), what was sent, and "sent" or the error code
OnInput = Callable[[str, dict[str, Any], str], None]


class SessionExecutor:
    def __init__(
        self,
        session: Session,
        window_title: str | None = None,
        on_input: OnInput | None = None,
        placed: Callable[[Frame], str | None] | None = None,
    ) -> None:
        self.session, self.title = session, window_title
        self.on_input = on_input
        # the app learnt at the taskbar place in front of a frame (the server's
        # core.front.Places), which decides the app in front over the text
        self.placed = placed
        self._frame_seen: Frame | None = None
        self._snap: Snapshot | None = None
        self._glanced: Snapshot | None = None  # a fast read: Windows OCR's text only
        self.reads = 0  # screens OCR'd and identified
        self.inputs: list[str] = []  # what was sent, in order
        self._released = True  # the session window given back since the last input
        # the frame looked at last before the first input since the last wait: what the
        # screen's answer to those inputs is told from (answer)
        self._sent_on: Frame | None = None

    @property
    def front(self) -> str | None:
        """The app and view on the screen read last, as a trace names them."""
        s = self._snap
        return f"{s.app}.{s.view}" if s and s.app else None

    def _window(self) -> WindowInfo:
        return self.session.screen.window(self.title)

    def _frame(self) -> Frame:
        """The frame now; the one read before while the pixels have not changed, so a frame
        id tells an unchanged screen (a scroll at the end of a list) from a changed one."""
        _, f = self.session.screen.frame(self.title)
        if self._frame_seen is not None and changed_bbox(self._frame_seen, f) is None:
            return self._frame_seen
        self._frame_seen = f
        return f

    def glance(self) -> Snapshot:
        """The screen identified and its regions placed, its text Windows OCR's alone: what
        polling for a marker or checking the app in front needs, at a tenth of a read that
        also reads a terminal's rows with the second engine."""
        return self.read(fast=True)

    def read(self, fast: bool = False) -> Snapshot:
        frame = self._frame()
        if self._snap and self._snap.frame_id == frame.frame_id:
            return self._snap
        if fast and self._glanced and self._glanced.frame_id == frame.frame_id:
            return self._glanced
        self.reads += 1
        s = self.session
        lines = s.screen.lines(frame, None)
        size = (frame.width, frame.height)
        at = s.where(frame, lines)
        regions, info = s.regions(at)
        if looks_locked(lines):
            # A lock screen is no app: only the session's own regions and spots.
            regions = {k: b for k, b in regions.items() if k.startswith("session.")}
            spots = s.spots(at, None)
            snap = Snapshot(frame.frame_id, size, lines, None, None, None, regions, spots, True)
        else:
            ident = at.ident
            spots = s.spots(at, ident.app)
            raw, lines = lines, (lines if fast else s.shape(at, lines))
            snap = Snapshot(
                frame.frame_id,
                size,
                lines,
                ident.app,
                ident.view,
                ident.ready,
                regions,
                spots,
                confidence=ident.confidence,
                info=info,
                frame=frame,
                lead=ident.lead,
                known=self.placed(frame) if self.placed else None,
                raw=None if lines is raw else raw,
            )
        if fast:
            self._glanced = snap
        else:
            self._snap = snap
        return snap

    def glyphs(self) -> int | None:
        """How many glyphs are known for the terminal font on screen now; None when no
        terminal grid is on screen."""
        self.read()
        return self.session.glyphs

    def unknown_cells(self) -> int:
        """Cells of the last full read no learned glyph matched (read by the engine)."""
        return self.session.unknown

    def learn_glyphs(self) -> int:
        """The terminal glyphs learned from the alphabet lines on screen now
        (Session.learn_glyphs); the next read reads with them."""
        frame = self._frame()
        s = self.session
        n = s.learn_glyphs(s.where(frame, s.screen.lines(frame, None)))
        if n:
            self._snap = None
        return n

    def zoom(self, box: Box) -> list[Line]:
        """box read on its own: a Source upscales a small one, as for a region read."""
        frame = self._frame()
        x, y = max(0, box[0]), max(0, box[1])
        w, h = min(box[2], frame.width - x), min(box[3], frame.height - y)
        if w <= 0 or h <= 0:
            return []
        self.reads += 1
        return self.session.screen.lines(frame, (x, y, w, h))

    def verify(self, frame: Frame, lines: list[Line], which: list[int]) -> dict[int, str]:
        """lines[i] for i in which read again by the second engine, by index, in the
        batches the screen reads at a time."""
        out: dict[int, str] = {}
        for start in range(0, len(which), MAX_VERIFY):
            out |= self.session.screen.verify(frame, lines, which[start : start + MAX_VERIFY])
        return out

    def _send(
        self, kind: str, said: str, fields: dict[str, Any], send: Callable[[WindowInfo], None]
    ) -> None:
        w = self._window()
        first = self._sent_on is None
        if first:
            self._sent_on = self.session.screen.last
        try:
            send(w)
        except ScreenError as e:
            if first:
                self._sent_on = None
            if self.on_input:
                self.on_input(kind, fields, e.code)
            raise
        self.inputs.append(f"{kind} {said}")
        self._released = False
        if self.on_input:
            self.on_input(kind, fields, "sent")

    def click(self, x: int, y: int, button: str = "left", double: bool = False) -> None:
        src = self.session.screen.source
        fields = {"point": (x, y), "keys": button + (" double" if double else "")}
        self._send("click", f"{x},{y}", fields, lambda w: src.click(w, x, y, button, double))

    def type(self, text: str) -> None:
        if "\n" in text or "\r" in text:
            raise ValueError("a newline is a key, pressed on its own")
        src = self.session.screen.source
        self._send("type", text, {"text": text}, lambda w: src.type_text(w, text))

    def paste(self, text: str) -> None:
        """One line pasted, no Enter, once it is on screen (Source.paste_line)."""
        src = self.session.screen.source
        self._send("paste", text, {"text": text}, lambda w: src.paste_line(w, text))

    def press(self, keys: str) -> None:
        src = self.session.screen.source
        self._send("press", keys, {"keys": keys}, lambda w: src.press(w, keys))

    def clipboard(self, text: str) -> Callable[[], None]:
        """text held in this machine's clipboard for the session to read (a write_file);
        the returned call puts the clipboard back. Traced as an input: the text reaches
        the session, by a command rather than by keys."""
        src = self.session.screen.source
        restore: list[Callable[[], None]] = []
        self._send(
            "clipboard",
            f"{len(text)} characters",
            {"text": text},
            lambda w: restore.append(src.clipboard(w, text)),
        )
        return restore[0]

    def scroll(self, x: int, y: int, ticks: int) -> None:
        src = self.session.screen.source
        fields = {"point": (x, y), "keys": f"wheel {ticks}"}
        self._send("scroll", f"{x},{y} {ticks}", fields, lambda w: src.scroll(w, x, y, ticks))

    def settle(self, box: Box | None = None) -> Settled:
        self._sent_on = None
        return self.session.screen.settle(self.title, box=box)

    def answer(self, point: Point | None = None) -> Settled:
        """The wait after a click (at point) or keys: until the screen differs from the
        frame before them and then holds still (Screen.answer), instead of settle's fixed
        floor; settle when no frame was looked at before them."""
        before, self._sent_on = self._sent_on, None
        if before is None:
            return self.settle()
        from jharokha.core.front import apps_area, find

        box, elsewhere = watched(before, point, apps_area(before, find(before)))
        return self.session.screen.answer(self.title, before, box, elsewhere)

    def wait(self, seconds: float) -> None:
        """A pause between looks; the first after an input gives this computer's keyboard
        back to the user's window (Source.release) until the next input takes it."""
        release = getattr(self.session.screen.source, "release", None)
        if release is not None and not self._released:
            self._released = True
            try:
                release(self._window())
            except ScreenError:
                pass  # no window to give back: the next input says so
        time.sleep(seconds)

    def now(self) -> float:
        return time.monotonic()
