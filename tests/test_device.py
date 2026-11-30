"""A capture device as a source: which mode is opened, the picture inside a card's bars,
frames that hold still through compression noise, the errors a busy or silent device gives,
and that nothing can be sent through it. Pictures are synthetic; no device is opened."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

import numpy as np
import pytest
from mcp import Client
from PIL import Image, ImageDraw

from jharokha.core import device
from jharokha.core.device import NOISE, TILE, Mode, NoSignal, Stream, choose, parse_size
from jharokha.core.screen import ScreenError
from jharokha.server import build_server

from .test_server import text

MODES = [
    Mode(1280, 720, 60, "MJPG"),
    Mode(1920, 1080, 30, "MJPG"),
    Mode(1920, 1080, 60, "MJPG"),
    Mode(1920, 1080, 30, "NV12"),
    Mode(640, 480, 30, "YUY2"),
]


def picture(
    size: tuple[int, int] = (320, 180),
    bars: tuple[int, int] = (0, 0),
    text: str = "Quarterly report saved",
    bg: tuple[int, int, int] = (230, 230, 230),
    taskbar: bool = True,
) -> bytes:
    """BGRA of a screen inside black bars (left/right, top/bottom), the fourth byte 0 as
    in an RGB32 sample."""
    w, h = size
    img = Image.new("RGB", size, (0, 0, 0))
    inner = (bars[0], bars[1], w - bars[0] - 1, h - bars[1] - 1)
    d = ImageDraw.Draw(img)
    d.rectangle(inner, fill=bg)
    if taskbar:
        d.rectangle((inner[0], inner[3] - 12, inner[2], inner[3]), fill=(40, 60, 90))
    d.text((inner[0] + 10, inner[1] + 10), text, fill=(0, 0, 0))
    px = np.array(img.convert("RGBA"))[:, :, [2, 1, 0, 3]].copy()
    px[:, :, 3] = 0
    return px.tobytes()


def test_choose_the_largest_uncompressed_then_fastest_mode():
    assert choose(MODES) == Mode(1920, 1080, 30, "NV12")
    assert choose(MODES[:3]) == Mode(1920, 1080, 60, "MJPG")
    assert choose(MODES, (640, 480)) == Mode(640, 480, 30, "YUY2")
    with pytest.raises(
        ValueError, match="no mode of 1234x5; the device offers 1920x1080, 1280x720"
    ):
        choose(MODES, (1234, 5))
    assert Mode(1920, 1080, 59.94, "MJPG").label() == "1920x1080 MJPG 59.94fps"


def test_parse_size():
    assert parse_size("1920x1080") == (1920, 1080) == parse_size("1920X1080")
    for bad in ("1920", "1920x", "wide x tall", "1920*1080"):
        with pytest.raises(ValueError, match="WIDTHxHEIGHT"):
            parse_size(bad)


def test_the_picture_is_cut_from_a_cards_bars():
    s = Stream()
    f = s.take(320, 180, picture(bars=(16, 0)))
    assert (f.width, f.height) == (288, 180) and s.content == (16, 0, 288, 180)
    assert f.image().getpixel((0, 0)) == (230, 230, 230, 255)  # opaque, not RGB32's padding
    s = Stream()
    assert s.take(320, 180, picture(bars=(0, 10))).height == 160
    # bars a pixel or two apart are one card's rounding
    s = Stream()
    assert s.take(320, 180, picture(bars=(15, 0)))
    assert s.take(320, 180, picture(bars=(15, 0))).width == 290


def test_a_dark_screen_is_not_taken_for_bars():
    """Black edges that are the screen's own (a dark desktop with one window, not centred,
    or not reaching the other sides) keep the whole frame."""
    img = Image.new("RGB", (320, 180), (0, 0, 0))
    ImageDraw.Draw(img).rectangle((200, 120, 260, 140), fill=(200, 200, 200))
    px = np.array(img.convert("RGBA"))[:, :, [2, 1, 0, 3]].tobytes()
    s = Stream()
    assert (s.take(320, 180, px).width, s.content) == (320, (0, 0, 320, 180))
    # centred, but not the full height: no card scales a picture like that
    s = Stream()
    assert s.take(320, 180, picture(bars=(16, 8))).width == 320


def test_the_picture_only_grows():
    s = Stream()
    assert s.take(320, 180, picture(bars=(0, 0))).width == 320
    # a later frame that looks pillarboxed does not move the coordinates read before
    assert s.take(320, 180, picture(bars=(16, 0))).width == 320
    s = Stream()
    assert s.take(320, 180, picture(bars=(16, 0))).width == 288
    assert s.take(320, 180, picture(bars=(0, 0))).width == 320
    # a new mode starts afresh
    assert s.take(640, 360, picture((640, 360), bars=(32, 0))).width == 576


def test_a_black_picture_is_no_signal():
    with pytest.raises(NoSignal):
        Stream().take(64, 32, bytes(64 * 32 * 4))
    near_black = np.full((32, 64, 4), device.DARK, np.uint8).tobytes()
    with pytest.raises(NoSignal):
        Stream().take(64, 32, near_black)


def test_compression_noise_is_no_change():
    s = Stream()
    first = s.take(320, 180, picture())
    noisy = np.frombuffer(picture(), np.uint8).reshape(180, 320, 4).copy()
    rng = np.random.default_rng(7)
    jitter = rng.integers(-NOISE // 2, NOISE // 2, noisy.shape[:2] + (3,))
    noisy[:, :, :3] = np.clip(noisy[:, :, :3].astype(int) + jitter, 0, 255).astype(np.uint8)
    assert s.take(320, 180, noisy.tobytes()) is first  # same frame: same id, OCR cached


def test_a_change_is_kept_only_where_the_screen_changed():
    s = Stream()
    first = s.take(320, 180, picture())
    noisy = np.frombuffer(picture(text="Quarterly report saved."), np.uint8)
    noisy = noisy.reshape(180, 320, 4).copy()
    noisy[100:110, 200:210, :3] += 5  # noise far from the change
    f = s.take(320, 180, noisy.tobytes())
    assert f is not first and f.frame_id == first.frame_id + 1
    a = np.frombuffer(first.bgra, np.uint8).reshape(180, 320, 4)
    b = np.frombuffer(f.bgra, np.uint8).reshape(180, 320, 4)
    rows, cols = np.nonzero((a != b).any(axis=2))
    # only the squares around the new full stop, not the noise
    assert rows.max() < 2 * TILE and cols.max() < 200 and cols.max() - cols.min() < TILE


class FakeReader:
    """win.mf.Reader over a list of pictures (or errors to raise)."""

    opened = 0
    pictures: list[Any] = []

    def __init__(self, name_part: str, choose_mode: Any) -> None:
        from jharokha.win import mf

        if "nothing" in name_part:
            raise mf.DeviceError("not_found", f"no video capture device named like '{name_part}'.")
        FakeReader.opened += 1
        self.name = "Test Capture HD"
        self.modes = [Mode(320, 180, 60, "MJPG"), Mode(160, 90, 60, "MJPG")]
        try:
            self.mode = choose_mode(self.modes)
        except ValueError as e:
            raise mf.DeviceError("bad_mode", f"'{self.name}': {e}") from None
        self.closed = False

    def read(self, timeout_s: float = 5.0) -> tuple[int, int, bytes]:
        got = FakeReader.pictures.pop(0) if FakeReader.pictures else picture()
        if isinstance(got, Exception):
            self.closed = getattr(got, "kind", "") == "closed"
            raise got
        return self.mode.width, self.mode.height, got

    def close(self) -> None:
        self.closed = True


@pytest.fixture
def dev(monkeypatch):
    if sys.platform != "win32":
        pytest.skip("the device source is Windows only")
    from jharokha.win import mf
    from jharokha.win.source import DeviceSource

    monkeypatch.setattr(mf, "Reader", FakeReader)
    FakeReader.opened, FakeReader.pictures = 0, []
    return DeviceSource("test capture")


def test_device_window_is_the_picture(dev):
    FakeReader.pictures = [picture(bars=(16, 0))]
    w = dev.window(None)
    assert (w.title, w.process, w.client_size, w.foreground, w.minimized) == (
        "Test Capture HD",
        "capture device",
        (288, 180),
        True,
        False,
    )
    assert dev.describe() == {"mode": "320x180 MJPG 60fps", "picture": [16, 0, 288, 180]}


def test_device_errors_say_what_to_do(dev):
    from jharokha.win import mf
    from jharokha.win.source import DeviceSource

    w = dev.window(None)
    FakeReader.pictures = [mf.DeviceError("busy", "'Test Capture HD' is in use by another program")]
    with pytest.raises(ScreenError, match="no_frames: .* in use .*close the program using it"):
        dev.frame(w)
    assert dev._reader is None  # let go: opened afresh on the next read
    FakeReader.pictures = [mf.DeviceError("no_signal", "'Test Capture HD' sent no frame in 5 s")]
    with pytest.raises(ScreenError, match="no_frames: no signal: .*wake it"):
        dev.frame(w)
    FakeReader.pictures = [bytes(320 * 180 * 4)]
    with pytest.raises(ScreenError, match="no_frames: no signal: .* black picture"):
        dev.frame(w)
    with pytest.raises(ScreenError, match="window_not_found: .*--device"):
        DeviceSource("nothing like it").window(None)
    with pytest.raises(ScreenError, match="bad_argument: .*no mode of 100x100"):
        DeviceSource("test", (100, 100)).window(None)


def test_device_let_go_while_idle_is_opened_again(dev):
    from jharokha.win import mf

    w = dev.window(None)
    FakeReader.pictures = [mf.DeviceError("closed", "let go"), picture()]
    assert dev.frame(w).width == 320 and FakeReader.opened == 2


def test_device_sends_nothing(dev):
    w = dev.window(None)
    for call in (
        lambda: dev.click(w, 1, 1, "left", False),
        lambda: dev.scroll(w, 1, 1, -3),
        lambda: dev.type_text(w, "hello"),
        lambda: dev.press(w, "enter"),
        lambda: dev.paste_line(w, "dir"),
        lambda: dev.clipboard(w, "x"),
    ):
        with pytest.raises(ScreenError, match="read_only: a capture device has no input path"):
            call()


async def test_server_over_a_device_is_read_only(dev):
    async with Client(build_server(dev, allow_input=True)) as c:
        tools = {t.name for t in (await c.list_tools()).tools}
        assert "jharokha_act" not in tools and "jharokha_read" in tools
        s = json.loads(text(await c.call_tool("jharokha_status", {})))
        assert s["input_allowed"] is False and s["read_only"].startswith("a capture device")
        assert (s["title"], s["mode"], s["client_size"]) == (
            "Test Capture HD",
            "320x180 MJPG 60fps",
            [320, 180],
        )
        r = await c.call_tool("jharokha_do", {"action": "terminal.setup"})
        assert r.is_error and "read_only:" in text(r)
        r = await c.call_tool("jharokha_do", {"action": "terminal.setup", "dry_run": True})
        assert not r.is_error


def test_cli_refuses_input_with_a_device():
    if sys.platform != "win32":
        pytest.skip("the device source is Windows only")
    from jharokha import __main__ as cli

    def args(**kw: Any) -> argparse.Namespace:
        base = {"device": "cap", "allow_input": False, "cmd": "read", "window_title": None}
        return argparse.Namespace(**(base | {"device_size": None} | kw))

    for bad in (args(cmd="act"), args(allow_input=True)):
        with pytest.raises(SystemExit, match="read_only: a capture device has no input path"):
            cli._source(bad)
    with pytest.raises(SystemExit, match="bad_argument: --device and --window-title"):
        cli._source(args(window_title="Remote"))
    with pytest.raises(SystemExit, match="bad_argument: --device-size goes with --device"):
        cli._source(args(device=None, device_size=(1280, 720)))
    assert getattr(cli._source(args()), "size", 0) is None


def test_media_foundation_rows_and_formats():
    if sys.platform != "win32":
        pytest.skip("Media Foundation is Windows only")
    import ctypes

    from jharokha.win import mf

    rows = [bytes([y] * 8) for y in range(3)]  # 2 px of 4 bytes, rows 0..2
    top_down = ctypes.create_string_buffer(b"".join(rows))
    assert mf._rows(ctypes.addressof(top_down), 8, 2, 3) == b"".join(rows)
    padded = ctypes.create_string_buffer(b"".join(r + b"\xff" * 4 for r in rows))
    assert mf._rows(ctypes.addressof(padded), 12, 2, 3) == b"".join(rows)
    bottom_up = ctypes.create_string_buffer(b"".join(reversed(rows)))
    top = ctypes.addressof(bottom_up) + 16  # the top row is stored last
    assert mf._rows(top, -8, 2, 3) == b"".join(rows)
    assert mf._fourcc(mf._guid("47504a4d-0000-0010-8000-00aa00389b71")) == "MJPG"
    assert mf._fourcc(mf._RGB32) == "RGB32"
