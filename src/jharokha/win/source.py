"""The Windows Sources: an allowlisted client window (PrintWindow frames) or a video
capture device (Media Foundation frames), both read with Windows OCR and the second engine."""

from __future__ import annotations

import os
import threading
import time
from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Any

from jharokha.core.guard import InputLeased, UserActive, refusal, warnings
from jharokha.core.models import Box, Frame, Line, Point, WindowInfo
from jharokha.core.screen import ScreenError
from jharokha.core.text import fold
from jharokha.core.watch import changed_bbox
from jharokha.win import capture, ocr, recognize, window

ARRIVED_PX = 40  # a change at least this wide or tall is the pasted text, not the caret
WAIT_IDLE_S = 10.0


class _Text:
    """Text in a frame, wherever the frame came from: Windows OCR, and the second engine."""

    def __init__(self) -> None:
        self._ocr: ocr.Ocr | None = None
        self._recognizer: recognize.Recognizer | None = None

    def ocr(self, frame: Frame, region: Box | None) -> list[Line]:
        try:
            if self._ocr is None:
                self._ocr = ocr.Ocr()
            # A small region is a zoom: upscale so small text resolves.
            small = region is not None and region[2] * region[3] * 4 <= frame.width * frame.height
            return self._ocr.recognize(frame, region, upscale=2.0 if small else 1.0)
        except ocr.OcrUnavailable as e:
            raise ScreenError("ocr_unavailable", str(e)) from e

    def reread(self, frame: Frame, boxes: list[Box], margin: float = 0.5) -> list[str]:
        try:
            if self._recognizer is None:
                self._recognizer = recognize.Recognizer()
            return self._recognizer.read(frame, boxes, margin)
        except recognize.RecognizerUnavailable as e:
            raise ScreenError("verify_unavailable", str(e)) from e


class WindowsSource(_Text):
    def __init__(self) -> None:
        super().__init__()
        window.ensure_dpi_aware()
        env = os.environ.get("JHAROKHA_PROCESSES")
        self.processes = (
            tuple(p.strip().lower() for p in env.split(",")) if env else window.DEFAULT_PROCESSES
        )
        # How long input waits for this computer's keyboard and mouse to go idle (3 s) before
        # it is refused: the agent acts right after the user's Enter, and in a shell that
        # Enter is the user's own last input.
        self.wait_idle_s = WAIT_IDLE_S

    def held(self, w: WindowInfo) -> AbstractContextManager[None]:
        """The session window kept in front for a run of inputs (core.actions' Runner)."""
        from jharokha.win import input

        return input.held(w.hwnd)

    def release(self, w: WindowInfo) -> None:
        """Between an action's inputs, while it waits: the user's window back in front
        (win.input.release), so their keys go where they type them."""
        from jharokha.win import input

        input.release(w.hwnd)

    def window(self, window_title: str | None) -> WindowInfo | None:
        found = window.find_window(window_title, self.processes)
        return window.window_info(*found) if found else None

    def candidates(self) -> list[str]:
        return [title for _, title, _ in window.list_windows(self.processes)]

    def frame(self, w: WindowInfo) -> Frame:
        try:
            return capture.capture(w.hwnd)
        except capture.CaptureError as e:
            raise ScreenError("no_frames", f"could not capture '{w.title}': {e}") from e

    def guard_state(self, w: WindowInfo) -> dict[str, Any]:
        """What jharokha_status reports for input: parts of the client hidden from view,
        another process's lease on this window, and the user's idle time."""
        from jharokha.win import guard

        out: dict[str, Any] = {"warnings": warnings(guard.covered(w.hwnd))}
        other = guard.Lease(w.hwnd).other()
        out["input"] = {
            "lease": {"pid": other.owner_pid, "idle_s": round(other.idle_s, 1)} if other else None,
            "user_idle_s": _round(guard.user_idle_s()),
        }
        return out

    def _input(self, w: WindowInfo, fn: str, *args: Any, watched: bool = False) -> Any:
        """Every input goes through here: this process takes the window's lease (another
        jharokha sending to it refuses), nobody may have used this computer in the last few
        seconds, and while text is sent, hooks stop it at the user's first key or click."""
        from jharokha.win import guard, input

        kw: dict[str, Any] = {"watch": guard.UserWatch} if watched else {}
        try:
            guard.Lease(w.hwnd).take()
            self._wait_idle(guard.ensure_user_idle)
            return getattr(input, fn)(w.hwnd, *args, **kw)
        except input.PasteNotArrived as e:
            raise ScreenError(
                "paste_failed", f"{e}; the line may be partly in. Clear it and type instead."
            ) from e
        except (InputLeased, UserActive) as e:
            raise ScreenError(*refusal(e), sent=getattr(e, "sent", None)) from e
        except input.Covered as e:
            what = _covering(guard.covered(w.hwnd), args)
            raise ScreenError(
                "covered",
                f"{e}{what} on '{w.title}'; nothing was sent. Bring the session window to the "
                "front, or move what covers it, and retry; jharokha_status lists warnings.",
            ) from e
        except input.NotForeground as e:
            raise ScreenError(
                "not_foreground",
                f"{e} ('{w.title}'). Click into the session window once (jharokha_act "
                "op='click' on a blank point of it, or by hand) and retry.",
            ) from e
        except input.ClipboardBusy as e:
            raise ScreenError("clipboard_busy", f"{e}; nothing was sent. Retry.") from e
        except guard.WatchFailed as e:
            raise ScreenError("watch_failed", f"{e}. Retry; if it keeps failing, report it.") from e
        except ValueError as e:
            raise ScreenError("bad_key", str(e)) from e

    def _wait_idle(self, ensure: Callable[[], None]) -> None:
        deadline = time.monotonic() + self.wait_idle_s
        while True:
            try:
                return ensure()
            except UserActive:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.25)

    def scroll(self, w: WindowInfo, x: int, y: int, ticks: int) -> None:
        self._input(w, "scroll", x, y, ticks)

    def click(self, w: WindowInfo, x: int, y: int, button: str, double: bool) -> None:
        self._input(w, "click", x, y, button, double)

    def type_text(
        self, w: WindowInfo, text: str, focus_at: Point | None = None, paste: bool = False
    ) -> None:
        self._input(w, "paste_text" if paste else "type_text", text, focus_at, watched=True)

    def press(self, w: WindowInfo, combo: str, focus_at: Point | None = None) -> None:
        self._input(w, "press", combo, focus_at)

    def clipboard(self, w: WindowInfo, text: str) -> Callable[[], None]:
        """text into this machine's clipboard, which the session mirrors; what was there
        goes back when the returned call is made. No key is sent, so the lease and the
        user's own activity are not in question here: the command that reads it is."""
        from jharokha.win import input

        try:
            old = input.clipboard()
            input.set_clipboard(text)
        except input.ClipboardBusy as e:
            raise ScreenError("clipboard_busy", f"{e}; nothing was sent. Retry.") from e

        def restore() -> None:
            try:
                input.set_clipboard(old)
            except input.ClipboardBusy:
                pass  # another program took it meanwhile: theirs to keep

        return restore

    def paste_line(self, w: WindowInfo, text: str) -> None:
        """One line pasted, no Enter, returning once it is on screen (win.input.paste_line);
        a terminal's paste warning is dismissed, never accepted."""
        before = [self.frame(w)]

        def arrived() -> bool:
            now = self.frame(w)
            moved = changed_bbox(before[0], now)
            # A blinking caret is a cell wide; pasted text or a dialog is far wider.
            if moved is None or max(moved[2], moved[3]) < ARRIVED_PX:
                return False
            before[0] = now
            return True

        def warning() -> Point | None:
            for ln in self.ocr(before[0], None):
                if "pasteanyway" in fold(ln.text).replace(" ", ""):
                    x, y, bw, bh = ln.box
                    return (x + bw // 2, y + bh // 2)
            return None

        self._input(w, "paste_line", text, arrived, warning)


READ_ONLY = (
    "a capture device has no input path: jharokha only reads the screen behind it. "
    "Use read, find, wait and screenshot; input has to be made on that computer itself"
)


class DeviceSource(_Text):
    """The screen a video capture device shows (an HDMI capture card, a webcam), read
    without any window: the device's own pixels, in the mode core.device.choose picks,
    inside the black bars a card adds (core.device.Stream). Read only: every input method
    refuses. The device is opened on the first frame asked for and let go after
    win.mf.IDLE_S without one, so a viewer can have it between reads."""

    read_only = READ_ONLY

    def __init__(self, name: str, size: tuple[int, int] | None = None) -> None:
        super().__init__()
        from jharokha.core.device import Stream

        self.name = name
        self.size = size
        self.stream = Stream()
        self._reader: Any = None
        self._lock = threading.RLock()  # the ledger's watcher reads beside the tools

    def _open(self) -> Any:
        from jharokha.core.device import choose
        from jharokha.win import mf

        with self._lock:
            if self._reader is not None and not self._reader.closed:
                return self._reader
            try:
                self._reader = mf.Reader(self.name, lambda modes: choose(modes, self.size))
            except mf.DeviceError as e:
                raise _device_error(e, self.name) from e
            return self._reader

    def close(self) -> None:
        with self._lock:
            if self._reader is not None:
                self._reader.close()
                self._reader = None

    def window(self, window_title: str | None) -> WindowInfo | None:
        r = self._open()
        if self.stream.frame is None:
            # The picture's size (inside any bars) is only known from a frame.
            try:
                self.frame(WindowInfo(0, r.name, "capture device", False, True, (0, 0), 1.0))
            except ScreenError:
                pass  # the read that follows says why
        f = self.stream.frame
        size = (f.width, f.height) if f is not None else (r.mode.width, r.mode.height)
        return WindowInfo(0, r.name, "capture device", False, True, size, 1.0)

    def candidates(self) -> list[str]:
        from jharokha.win import mf

        return mf.devices()

    def describe(self) -> dict[str, Any]:
        """What jharokha_status adds: the device's mode, and where the picture lies in it
        (inside any bars), once a frame was read."""
        r = self._reader
        if r is None or r.mode is None:
            return {}
        out: dict[str, Any] = {"mode": r.mode.label()}
        if self.stream.content is not None:
            out["picture"] = list(self.stream.content)
        return out

    def frame(self, w: WindowInfo) -> Frame:
        from jharokha.core.device import NoSignal
        from jharokha.win import mf

        with self._lock:
            for _ in range(2):
                r = self._open()
                try:
                    width, height, bgra = r.read()
                except mf.DeviceError as e:
                    if e.kind == "closed":
                        continue  # let go while idle, between the open and the read
                    if e.kind != "no_signal":
                        self.close()  # unplugged or taken: opened afresh next time
                    raise _device_error(e, self.name) from e
                try:
                    return self.stream.take(width, height, bgra)
                except NoSignal:
                    raise _device_error(
                        mf.DeviceError("no_signal", f"'{r.name}' shows a black picture"),
                        self.name,
                    ) from None
            raise ScreenError("no_frames", f"'{w.title}' could not be opened again; retry.")

    def guard_state(self, w: WindowInfo) -> dict[str, Any]:
        return {"warnings": [], "input": {"lease": None, "user_idle_s": None}}

    def _refuse(self, *_: Any, **__: Any) -> Any:
        raise ScreenError("read_only", READ_ONLY + ". Nothing was sent.")

    scroll = click = type_text = press = paste_line = clipboard = _refuse


def _device_error(e: Any, name: str) -> ScreenError:
    """A win.mf.DeviceError as a tool's error, saying what to do next."""
    kind, msg = e.kind, str(e)
    if kind == "not_found":
        return ScreenError(
            "window_not_found",
            f"{msg} Plug it in, or start jharokha with --device <part of a name listed>.",
        )
    if kind == "busy":
        return ScreenError(
            "no_frames",
            f"{msg}: close the program using it (a viewer, a recorder) and retry.",
        )
    if kind == "no_signal":
        return ScreenError(
            "no_frames",
            f"no signal: {msg}. The computer behind it may be off, asleep or sending to "
            "another display: wake it or check its cable, and retry.",
        )
    if kind == "bad_mode":
        return ScreenError(
            "bad_argument", f"{msg}. Start jharokha with one of them as --device-size."
        )
    return ScreenError(
        "no_frames",
        f"{msg}. Close other programs using it, or unplug and replug it, and retry.",
    )


def _round(v: float | None) -> float | None:
    return None if v is None else round(v, 1)


def _covering(parts: list[dict], args: tuple[Any, ...]) -> str:
    """What covers the click point (args start with x, y for a click or scroll): the
    local taskbar, another app, or nothing on screen."""
    if len(args) < 2 or not all(isinstance(a, int) for a in args[:2]):
        return ""
    x, y = args[0], args[1]
    for p in parts:
        if p["kind"] == "taskbar":
            a, b = p.get("rows") or p["cols"]
            if a <= (y if "rows" in p else x) < b:
                return " (this computer's taskbar; auto-hide it or make the session full screen)"
        else:
            bx, by, bw, bh = p["box"]
            if bx <= x < bx + bw and by <= y < by + bh:
                return f" ({p.get('app') or 'off screen'})"
    return ""
