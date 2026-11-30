"""A capture device's stream as the screens jharokha reads: which of its modes to open, the
picture inside the black bars a capture card adds around a source of another shape, and
frames that change only where the screen did, not where the stream's compression did.
Pure: numpy and the models only; `win/mf.py` gives the pixels."""

from __future__ import annotations

import itertools
import time
from dataclasses import dataclass

import numpy as np

from jharokha.core.models import Box, Frame

# Formats sent as they are (no lossy compression) beat MJPEG at the same size for OCR.
UNCOMPRESSED = ("YUY2", "NV12", "UYVY", "RGB32", "RGB24", "I420", "YV12")
DARK = 32  # a channel at or below this is black: a bar, or no picture at all
MIN_BAR = 4  # px: thinner black edges are the source's own, not a bar
SKEW = 2  # px: how much a card's two bars may differ, from rounding its scale
TILE = 16  # px, the side of the squares compared between frames (MJPEG's blocks)
NOISE = 48  # a square whose channels moved less than this is the same: compression noise


@dataclass(frozen=True)
class Mode:
    width: int
    height: int
    fps: float
    format: str  # FOURCC of what the device sends: MJPG, YUY2, NV12, ...

    def label(self) -> str:
        return f"{self.width}x{self.height} {self.format} {self.fps:g}fps"


def parse_size(v: str) -> tuple[int, int]:
    """'1920x1080' as (1920, 1080); ValueError otherwise."""
    w, sep, h = v.lower().partition("x")
    if not sep or not w.strip().isdigit() or not h.strip().isdigit():
        raise ValueError(f"a size is WIDTHxHEIGHT, like 1920x1080, got {v!r}")
    return int(w), int(h)


def choose(modes: list[Mode], size: tuple[int, int] | None = None) -> Mode:
    """The largest picture (or the size asked for), uncompressed over MJPEG at that size,
    then the highest frame rate: a read waits for the next frame, so a faster mode answers
    sooner. ValueError when no mode has the size asked for."""
    pool = [m for m in modes if (m.width, m.height) == size] if size else modes
    if not pool and size:
        sizes = sorted({(m.width, m.height) for m in modes}, reverse=True)
        raise ValueError(
            f"no mode of {size[0]}x{size[1]}; the device offers "
            + ", ".join(f"{w}x{h}" for w, h in sizes)
        )
    if not pool:
        raise ValueError("the device offers no video mode")
    return max(pool, key=lambda m: (m.width * m.height, m.format in UNCOMPRESSED, m.fps))


class NoSignal(Exception):
    pass


class Stream:
    """Frames from the device's pictures. The picture is what lies inside the black bars
    a card adds (_picture), joined over every frame since the mode was opened: it only
    grows, so a frame that shows less of it never moves the screen's coordinates. A frame
    equal to the last one but for compression noise is that same Frame (so the screen
    holds still and its OCR is cached), and one that changed differs from it only in the
    squares that did."""

    def __init__(self) -> None:
        self.content: Box | None = None
        self.frame: Frame | None = None
        self._size: tuple[int, int] | None = None
        self._ids = itertools.count(1)

    def take(self, width: int, height: int, bgra: bytes) -> Frame:
        """The Frame for a picture the device sent; NoSignal when it is all black."""
        px = np.frombuffer(bgra, np.uint8).reshape(height, width, 4)
        lit = px[:, :, :3].max(axis=2) > DARK
        if not lit.any():
            raise NoSignal("the picture is black")
        if self._size != (width, height):
            self._size, self.content, self.frame = (width, height), None, None
        self.content = _grow(self.content, _picture(lit, width, height))
        x, y, w, h = self.content
        cut = px[y : y + h, x : x + w].copy()
        cut[:, :, 3] = 255  # an RGB32 sample's fourth byte is padding
        prev = self.frame
        if prev is not None and (prev.width, prev.height) == (w, h):
            old = np.frombuffer(prev.bgra, np.uint8).reshape(h, w, 4)
            moved = _moved_tiles(old, cut)
            if not moved.any():
                return prev
            mask = np.repeat(np.repeat(moved, TILE, axis=0), TILE, axis=1)[:h, :w]
            cut = np.where(mask[:, :, None], cut, old)
        self.frame = Frame(w, h, cut.tobytes(), next(self._ids), time.time())
        return self.frame


def _picture(lit: np.ndarray, width: int, height: int) -> Box:
    """Where the picture lies: inside bars only as a card draws them, around a source of
    another shape scaled to fit, so on two opposite sides of equal width (within SKEW px)
    while the lit part spans the other way whole. Any other black edge is the screen's
    own (a dark desktop, a lone window on black) and is kept."""
    rows, cols = np.flatnonzero(lit.any(axis=1)), np.flatnonzero(lit.any(axis=0))
    left, right = int(cols[0]), width - int(cols[-1]) - 1
    top, bottom = int(rows[0]), height - int(rows[-1]) - 1

    def bars(a: int, b: int) -> int:
        return min(a, b) if min(a, b) >= MIN_BAR and abs(a - b) <= SKEW else 0

    if max(top, bottom) < MIN_BAR and (side := bars(left, right)):
        return (side, 0, width - 2 * side, height)
    if max(left, right) < MIN_BAR and (side := bars(top, bottom)):
        return (0, side, width, height - 2 * side)
    return (0, 0, width, height)


def _grow(a: Box | None, b: Box) -> Box:
    if a is None:
        return b
    x0, y0 = min(a[0], b[0]), min(a[1], b[1])
    x1, y1 = max(a[0] + a[2], b[0] + b[2]), max(a[1] + a[3], b[1] + b[3])
    return (x0, y0, x1 - x0, y1 - y0)


def _moved_tiles(old: np.ndarray, new: np.ndarray) -> np.ndarray:
    """Per TILE square, whether any channel moved by more than NOISE."""
    h, w = old.shape[:2]
    diff = np.abs(old[:, :, :3].astype(np.int16) - new[:, :, :3].astype(np.int16)).max(axis=2)
    th, tw = -(-h // TILE), -(-w // TILE)
    padded = np.zeros((th * TILE, tw * TILE), np.int16)
    padded[:h, :w] = diff
    return padded.reshape(th, TILE, tw, TILE).max(axis=(1, 3)) > NOISE
