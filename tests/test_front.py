"""core/front.py: the window in front read from the marks under the session's taskbar icons,
on painted taskbars at two scales, at the top and the bottom."""

from __future__ import annotations

import numpy as np
import pytest

from jharokha.core import front
from jharokha.core.models import Frame

W, H = 1000, 900
BG = (238, 238, 238)  # RGB: the taskbar's light colour
APP = (250, 250, 250)
DOT = (132, 132, 132)
ACCENT = (0, 120, 212)
RED = (196, 43, 28)

# icon size, icon pitch, bar width, dot width: the two scales the marks are drawn at
LARGE = (26, 55, 20, 8)
SMALL = (20, 40, 12, 5)


def paint(
    side: str,
    scale: tuple[int, int, int, int],
    running: list[int],
    active: int | None,
    *,
    mark: tuple[int, int, int] = ACCENT,
    blue_icons: bool = True,
) -> np.ndarray:
    """RGB pixels: a 58 px taskbar on one side of an app, eight icons from x = 40; running
    icons get a dot, the active one a bar (or a mark of another colour) instead."""
    px = np.zeros((H, W, 3), np.uint8)
    px[:] = APP
    top = 0 if side == "top" else H - 58
    px[top : top + 58] = BG
    size, pitch, bar_w, dot_w = scale
    marks_y = top + 46  # 4 rows, a few pixels above the taskbar's lower edge
    for i in range(8):
        cx = 40 + i * pitch + pitch // 2
        icon = ACCENT if blue_icons and i % 2 else (40, 40, 40)
        y0 = marks_y - 4 - size  # the icon sits four pixels above its mark
        px[y0 : y0 + size, cx - size // 2 : cx + size // 2] = icon
        if i == active:
            px[marks_y : marks_y + 4, cx - bar_w // 2 : cx + bar_w // 2] = mark
        elif i in running:
            px[marks_y : marks_y + 4, cx - dot_w // 2 : cx - dot_w // 2 + dot_w] = DOT
    return px


def frame(px: np.ndarray) -> Frame:
    bgra = np.dstack([px[:, :, ::-1], np.full(px.shape[:2], 255, np.uint8)])
    return Frame(px.shape[1], px.shape[0], bgra.tobytes(), 1, 0.0)


def centre(i: int, scale: tuple[int, int, int, int]) -> int:
    return 40 + i * scale[1] + scale[1] // 2


@pytest.mark.parametrize("side", ["top", "bottom"])
@pytest.mark.parametrize("scale", [LARGE, SMALL])
def test_the_bar_is_found_under_the_app_in_front(side, scale):
    f = front.find(frame(paint(side, scale, [1, 2, 3, 5], active=3)))
    assert f is not None and f.side == side and f.width == scale[2]
    assert f.x is not None and abs(f.x - centre(3, scale)) <= 1


def test_a_blue_icon_right_above_the_bar_does_not_hide_it():
    # icon 3 is blue (odd icons are), four pixels over its bar
    f = front.find(frame(paint("bottom", LARGE, [0, 1], active=3)))
    assert f is not None and f.x is not None and abs(f.x - centre(3, LARGE)) <= 1


def test_dots_without_a_bar_are_a_taskbar_with_nothing_in_front():
    f = front.find(frame(paint("top", LARGE, [0, 2, 4], active=None)))
    assert f is not None and f.side == "top" and f.x is None


def test_an_app_flashing_for_attention_is_not_in_front():
    f = front.find(frame(paint("bottom", SMALL, [0, 2, 4], active=4, mark=RED)))
    assert f is not None and f.x is None


def test_no_taskbar_and_a_lone_underline_are_nothing():
    px = np.zeros((H, W, 3), np.uint8)
    px[:] = APP
    assert front.find(frame(px)) is None
    # a selected tab's underline near the edge, no dots beside it: no taskbar to trust
    px[H - 12 : H - 8, 300:320] = ACCENT
    assert front.find(frame(px)) is None


def test_text_beside_the_marks_is_no_mark():
    px = paint("bottom", LARGE, [1, 2], active=5)
    # grey glyph-like strokes in the app just above the taskbar: dots of a dot's size,
    # but with neighbours
    for x in range(100, 600, 9):
        px[H - 80 : H - 76, x : x + 6] = DOT
        px[H - 84 : H - 70, x + 2] = DOT
    f = front.find(frame(px))
    assert f is not None and f.x is not None and abs(f.x - centre(5, LARGE)) <= 1


def test_same_front_is_the_same_icon_or_none_on_both():
    a = front.Front("top", 50, 300, 20)
    assert a.same(front.Front("top", 50, 310, 20))  # the bar redrawn a little aside
    assert not a.same(front.Front("top", 50, 355, 20))  # the next icon
    assert not a.same(front.Front("top", 50, None, 8))  # nothing in front any more
    assert front.Front("top", 50, None, 8).same(front.Front("bottom", 870, None, 5))
