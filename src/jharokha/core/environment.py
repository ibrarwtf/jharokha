"""The session's fixed pictures (a taskbar icon, a button, an avatar), learnt once from the
screen and found again by their pixels: no text read.

A picture is kept by kind (what it is: "taskbar-large") and key (which one: "teams"). It is
learnt from a crop with a plain border (the colour it sits on) round its ink; finding it
compares only its ink with the frame, colour for colour, and asks the rest to be plain on
whatever colour the frame has there. So a hover highlight or an attention tile behind an
icon changes nothing, and a mask leaves out a part that comes and goes (an unread badge).

Finding is strict: one picture of the kind must match well in the region and no other
nearly as well, or nothing is found. A wrong match is worse than none, so the caller falls
back to what it did without pictures.

With a path, the pictures are kept in that file across runs (pixels, no text). A picture
from an earlier run is found like any other, but `trusted` stays False until the caller
confirms it this run (`confirm`): the screen may have changed while no server ran."""

from __future__ import annotations

import base64
import json
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from jharokha.core.models import Box, Frame

INK = 40  # a pixel this far (any channel) from its crop's border colour is the picture's ink
# How far a found ink pixel may be from the learnt one: an icon is drawn the same each time,
# but its smoothed edge blends into whatever is behind it (taskbar grey, a hover tile, an
# attention colour), which moves edge pixels by up to about that colour step.
TOL = 48
# Share of the picture's ink, and of its plain part, that must agree: an icon found again
# agrees on nearly all of both; another icon, or the same one under a badge left in the
# mask, falls well short on one of them.
ACCEPT = 0.85
MARGIN = 0.15  # the best picture must beat any other of its kind in the region by this much
# A picture scored below this is surely not what the region shows: another icon scores
# well under it, the same icon (overlays aside) well over it.
REJECT = 0.5
MIN_INK = 20  # pixels: less ink than this is no picture to find (a blank spot)
SAMPLE = 200  # pixels of a picture's ink, and of its plain part, compared at most
FORMAT = 1


@dataclass(frozen=True)
class Match:
    """A picture found on a frame: its key, where it sits, how well it agrees (the lower of
    its ink's and its plain part's shares) and whether it is trusted this run."""

    key: str
    box: Box
    score: float
    trusted: bool


class _Picture:
    def __init__(self, pixels: np.ndarray, mask: np.ndarray) -> None:
        self.pixels, self.mask = pixels, mask  # h, w, 3 (blue, green, red); h, w compared
        self.px = pixels.astype(np.int16)
        ink = _ink(self.px)
        self.ink, self.plain = ink & mask, ~ink & mask
        # the pixels compared, evenly thinned: a few hundred tell icons apart as well as all
        self.at_ink, self.at_plain = _thin(self.ink), _thin(self.plain)


def _thin(m: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    ys, xs = np.nonzero(m)
    step = max(1, -(-len(ys) // SAMPLE))
    return ys[::step], xs[::step]


def _ink(px: np.ndarray) -> np.ndarray:
    """Pixels of px (h, w, 3, signed) away from the median colour of its 1 px border."""
    edge = np.concatenate([px[0], px[-1], px[1:-1, 0], px[1:-1, -1]])
    return np.abs(px - np.median(edge, axis=0)).max(axis=-1) > INK


def _score(p: _Picture, area: np.ndarray, their_ink: np.ndarray) -> tuple[float, int, int]:
    h, w = p.px.shape[:2]
    if area.shape[0] < h or area.shape[1] < w or not p.ink.any() or not p.plain.any():
        return 0.0, 0, 0
    # every place in area at once, by the picture's own pixels' coordinates
    oy, ox = np.mgrid[: area.shape[0] - h + 1, : area.shape[1] - w + 1]
    oy, ox = oy.reshape(-1, 1), ox.reshape(-1, 1)
    iy, ix = p.at_ink
    same = np.abs(area[oy + iy, ox + ix] - p.px[iy, ix]).max(axis=-1) <= TOL
    py, px_ = p.at_plain
    s = np.minimum(same.mean(axis=1), 1.0 - their_ink[oy + py, ox + px_].mean(axis=1))
    k = int(np.argmax(s))
    return float(s[k]), int(ox[k, 0]), int(oy[k, 0])


def scores(picture: np.ndarray, mask: np.ndarray, area: np.ndarray) -> tuple[float, int, int]:
    """How well picture (h, w, 3, a plain border round it) agrees with area (at least as
    large, a plain border round it too) at its best place: the share of the picture's ink
    the same colour there, or of its plain part plain there, whichever is lower; and the
    place's offset (x, y) in area. Only mask's pixels count."""
    a = area.astype(np.int16)
    return _score(_Picture(picture, mask.astype(bool)), a, _ink(a))


def pixels(frame: Frame) -> np.ndarray:
    """frame's pixels as (height, width, 3): blue, green, red."""
    a = np.frombuffer(frame.bgra, np.uint8).reshape(frame.height, frame.width, 4)
    return a[:, :, :3]


def crop(frame: Frame, box: Box) -> np.ndarray | None:
    """A copy of box's pixels on frame; None when box is not wholly on it."""
    x, y, w, h = box
    if x < 0 or y < 0 or w <= 0 or h <= 0 or x + w > frame.width or y + h > frame.height:
        return None
    return pixels(frame)[y : y + h, x : x + w].copy()


class Environment:
    """Pictures by kind and key, found again on later frames (module docstring)."""

    def __init__(self, path: Path | None = None) -> None:
        self._pics: dict[str, dict[str, _Picture]] = {}
        self._trusted: set[tuple[str, str]] = set()
        self._path = path
        if path is not None:
            self._load(path)

    def keys(self, kind: str) -> list[str]:
        return sorted(self._pics.get(kind, {}))

    def trusted(self, kind: str, key: str) -> bool:
        return (kind, key) in self._trusted

    def learn(
        self, kind: str, key: str, picture: np.ndarray, mask: np.ndarray | None = None
    ) -> bool:
        """Keeps picture (h, w, 3, blue first, a plain border round it) as key of kind,
        trusted; mask (h, w) picks the pixels compared, default all. Pixels outside mask
        are painted the border's colour: what is not compared is not kept. False, and
        nothing kept, for a picture with too little ink or no plain part to tell it by."""
        m = np.ones(picture.shape[:2], bool) if mask is None else mask.astype(bool)
        px = picture.astype(np.uint8).copy()
        edge = np.concatenate([px[0], px[-1], px[1:-1, 0], px[1:-1, -1]])
        px[~m] = np.median(edge, axis=0).astype(np.uint8)
        p = _Picture(px, m)
        if p.ink.sum() < MIN_INK or not p.plain.any():
            return False
        self._pics.setdefault(kind, {})[key] = p
        self._trusted.add((kind, key))
        self._save()
        return True

    def confirm(self, kind: str, key: str) -> None:
        """Trusts a picture kept from an earlier run: the caller saw it hold this run."""
        if key in self._pics.get(kind, {}):
            self._trusted.add((kind, key))

    def drop(self, kind: str, key: str) -> None:
        """Forgets a picture the screen contradicted; it is learnt afresh."""
        if self._pics.get(kind, {}).pop(key, None) is not None:
            self._trusted.discard((kind, key))
            self._save()

    def best(self, kind: str, frame: Frame, region: Box) -> dict[str, tuple[float, Box]]:
        """Each picture of kind at its best place in region: its score and box. region is
        where a picture is expected, give or take a few pixels (every place in it is tried),
        with a plain border: the colour behind the picture there."""
        x, y, w, h = region
        x0, y0 = max(0, x), max(0, y)
        x1, y1 = min(frame.width, x + w), min(frame.height, y + h)
        out: dict[str, tuple[float, Box]] = {}
        if x1 <= x0 or y1 <= y0:
            return out
        area = pixels(frame)[y0:y1, x0:x1].astype(np.int16)
        their_ink = _ink(area)  # the region's border is the colour behind its icon
        for key, p in self._pics.get(kind, {}).items():
            s, dx, dy = _score(p, area, their_ink)
            out[key] = (s, (x0 + dx, y0 + dy, p.pixels.shape[1], p.pixels.shape[0]))
        return out

    def find(self, kind: str, frame: Frame, region: Box) -> Match | None:
        """The one picture of kind found in region: scored ACCEPT or better and MARGIN
        ahead of every other; None when none is, or two are too alike to tell."""
        return self.choose(kind, self.best(kind, frame, region))

    def choose(self, kind: str, best: dict[str, tuple[float, Box]]) -> Match | None:
        """find's choice among best's scores (a caller that wants the scores too)."""
        got = sorted(best.items(), key=lambda kv: -kv[1][0])
        if not got or got[0][1][0] < ACCEPT:
            return None
        if len(got) > 1 and got[1][1][0] > got[0][1][0] - MARGIN:
            return None
        key, (s, box) = got[0]
        return Match(key, box, s, (kind, key) in self._trusted)

    def _state(self) -> dict[str, Any]:
        def enc(a: np.ndarray) -> str:
            return base64.b64encode(np.ascontiguousarray(a).tobytes()).decode("ascii")

        return {
            "format": FORMAT,
            "pictures": {
                kind: {
                    key: {
                        "size": list(p.pixels.shape[:2]),
                        "bgr": enc(p.pixels),
                        "mask": enc(np.packbits(p.mask)),
                    }
                    for key, p in sorted(pics.items())
                }
                for kind, pics in sorted(self._pics.items())
                if pics
            },
        }

    def _load(self, path: Path) -> None:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if data.get("format") != FORMAT:
                return
            pics: dict[str, dict[str, _Picture]] = {}
            for kind, entries in data["pictures"].items():
                for key, e in entries.items():
                    h, w = (int(v) for v in e["size"])
                    px = np.frombuffer(base64.b64decode(e["bgr"]), np.uint8).reshape(h, w, 3)
                    bits = np.frombuffer(base64.b64decode(e["mask"]), np.uint8)
                    m = np.unpackbits(bits)[: h * w].reshape(h, w).astype(bool)
                    pics.setdefault(str(kind), {})[str(key)] = _Picture(px.copy(), m)
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            return  # none yet, or not ours to read: learnt afresh
        self._pics = pics

    def _save(self) -> None:
        if self._path is None:
            return
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._path.with_suffix(".tmp")
            state = {**self._state(), "saved_s": round(time.time())}
            tmp.write_text(json.dumps(state), "utf-8")
            os.replace(tmp, self._path)  # a reader never sees half a file
        except OSError:
            pass  # the pictures still work for this run; the next change tries again
