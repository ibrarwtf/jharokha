"""core/front.py: the window in front read from the marks under the session's taskbar icons,
on painted taskbars at two scales, at the top and the bottom."""

from __future__ import annotations

import json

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


STRIP_RGB, BODY_RGB, TITLE = (46, 46, 46), (12, 12, 12), (220, 220, 220)


def terminal(n: int, selected: int, width: int = 200, top: int = 0) -> np.ndarray:
    """RGB pixels: a dark terminal under a taskbar `top` px high, n tabs of width from x =
    10 in a 38 px strip, the selected one cut out in the body's colour; every tab gets a
    light title and a close glyph."""
    px = np.zeros((H, W, 3), np.uint8)
    px[:] = BG
    px[top:] = BODY_RGB
    px[top : top + 38] = STRIP_RGB
    for i in range(n):
        x0 = 10 + i * width
        if i == selected:
            px[top + 4 : top + 38, x0 : x0 + width] = BODY_RGB
        px[top + 14 : top + 24, x0 + 40 : x0 + 40 + width // 3] = TITLE
        px[top + 14 : top + 24, x0 + width - 24 : x0 + width - 16] = TITLE
    return px


@pytest.mark.parametrize("top", [0, 58])
def test_the_selected_terminal_tab_is_counted_from_the_left(top):
    assert front.tab(frame(terminal(1, 0, width=300, top=top))) == 0
    assert front.tab(frame(terminal(4, 2, top=top))) == 2
    # tabs narrowing as more open keep their count
    assert front.tab(frame(terminal(8, 2, width=110, top=top))) == 2


def test_the_strip_places_every_tab_by_its_column():
    s = front.strip(frame(terminal(4, 2, top=58)))
    assert s is not None and (s.top, s.bottom, s.selected, s.width) == (58, 95, 2, 200)
    assert [s.at(x) for x in (5, 10, 209, 210, 650)] == [None, 0, 0, 1, 3]
    assert front.strip(frame(paint("bottom", LARGE, [1], active=1))) is None


def test_a_retitled_tab_is_the_same_tab():
    px = terminal(3, 1)
    px[14:24, 250:400] = TITLE  # a longer title on the selected tab
    assert front.tab(frame(px)) == 1


def test_no_terminal_strip_is_no_tab():
    px = np.zeros((H, W, 3), np.uint8)
    px[:] = APP
    assert front.tab(frame(px)) is None
    # the terminal's colours without a tab cut out of the strip
    px[:] = BODY_RGB
    px[:38] = STRIP_RGB
    assert front.tab(frame(px)) is None


def test_the_tab_rides_on_the_front_and_only_a_seen_tab_counts():
    px = terminal(3, 1, top=0)
    px[H - 58 :] = paint("bottom", LARGE, [1, 2], active=3)[H - 58 :]
    f = front.find(frame(px))
    assert f is not None and f.x is not None and f.tab == 1
    a = front.Front("top", 50, 300, 20, tab=1)
    assert a.same_tab(front.Front("top", 50, 300, 20, tab=1))
    assert not a.same_tab(front.Front("top", 50, 300, 20, tab=2))
    assert a.same_tab(front.Front("top", 50, 300, 20))  # the strip hidden on one frame


def bar(x: int | None, width: int = 20, row: int = 870, tab: int | None = None) -> front.Front:
    return front.Front("bottom", row, x, width, tab)


def test_a_taskbar_place_is_learnt_from_two_sure_readings_apart():
    p = front.Places()
    p.learn(bar(300), "teams", 0.9, 0.0)
    assert p.app(bar(300)) is None  # once is not enough: a dialog reads as the app behind
    p.learn(bar(304), "teams", 0.9, 2.0)
    assert p.app(bar(300)) is None  # nor twice within moments
    p.learn(bar(302), "teams", 0.9, 12.0)
    assert p.app(bar(306)) == "teams" and p.app(bar(355)) is None
    # a learnt place is where a click brings the app forward, whichever app is in front
    assert p.where(bar(200)) == {"teams": 300}
    assert p.where(bar(None)) == {} and p.where(bar(200, width=12)) == {}
    # unsure, generic and lock-screen readings teach nothing and forget nothing
    for app, conf in (("browser", 0.5), ("generic", 0.9), (None, 1.0)):
        p.learn(bar(300), app, conf, 30.0)
    assert p.app(bar(300)) == "teams"


def test_a_sure_reading_of_another_app_at_a_place_forgets_every_place():
    p = front.Places()
    for t in (0.0, 20.0):
        p.learn(bar(300), "teams", 0.9, t)
        p.learn(bar(200), "terminal", 0.9, t)
    assert p.app(bar(200)) == "terminal"
    p.learn(bar(300), "browser", 0.9, 40.0)  # icons shifted, or a pop-out over a page
    assert p.app(bar(300)) is None and p.app(bar(200)) is None
    p.learn(bar(300), "teams", 0.9, 45.0)  # another app between sightings starts over
    p.learn(bar(300), "browser", 0.9, 60.0)
    assert p.app(bar(300)) is None


def test_a_moved_or_rescaled_taskbar_forgets_its_places():
    p = front.Places()
    for t in (0.0, 20.0):
        p.learn(bar(300), "teams", 0.9, t)
    p.learn(bar(None, width=8), "teams", 0.9, 30.0)  # no bar: a dot's width, no scale
    assert p.app(bar(300)) == "teams"
    assert p.app(bar(300, width=12)) is None  # the smaller scale: other places
    p.learn(bar(300, width=12), "outlook", 0.9, 40.0)
    assert p.app(bar(300)) is None


def taught(path) -> None:
    p = front.Places(path)
    for t in (0.0, 20.0):
        p.learn(bar(300), "teams", 0.9, t)
        p.learn(bar(200), "terminal", 0.9, t)


def test_places_kept_across_runs_only_guide_a_click_until_confirmed(tmp_path):
    path = tmp_path / "places.json"
    taught(path)
    saved = json.loads(path.read_text())
    assert saved["layout"] == ["bottom", 870, True] and "saved_s" in saved
    assert {(r["app"], r["x"]) for r in saved["places"]} == {("teams", 300), ("terminal", 200)}
    assert set(saved) == {"layout", "places", "saved_s"}  # nothing read from the screen
    # the next run: where to click at once, but no place decides expect yet
    q = front.Places(path)
    assert q.where(bar(250)) == {"teams": 300, "terminal": 200}
    assert q.app(bar(300)) is None and q.where(bar(250, width=12)) == {}
    q.learn(bar(302), "teams", 0.9, 0.0)  # one sure reading there confirms it
    assert q.app(bar(300)) == "teams" and q.app(bar(200)) is None
    assert q.where(bar(250)) == {"teams": 302, "terminal": 200}
    # a later run that has not seen the taskbar yet keeps what it was given
    r = front.Places(path)
    r.learn(bar(None, width=8), "teams", 0.9, 0.0)
    assert r.where(bar(250)) == {"teams": 302, "terminal": 200}


def test_a_kept_place_this_run_contradicts_drops_them_all(tmp_path):
    path = tmp_path / "places.json"
    for at, app in ((300, "outlook"), (400, "teams")):  # another app there, or one moved
        taught(path)
        q = front.Places(path)
        q.learn(bar(at), app, 0.9, 0.0)
        assert q.where(bar(250)) == {} and q.app(bar(at)) is None
        assert json.loads(path.read_text())["places"] == []  # the file says so too
    # unsure readings neither confirm nor contradict; a broken file is no places
    taught(path)
    q = front.Places(path)
    q.learn(bar(300), "outlook", 0.5, 0.0)
    assert q.where(bar(250)) == {"teams": 300, "terminal": 200} and q.app(bar(300)) is None
    path.write_text("{not json")
    assert front.Places(path).where(bar(250)) == {}


def test_the_tab_last_read_at_a_place_is_kept_per_place():
    t = front.Tabs()
    t.note(bar(200, tab=0))
    t.note(bar(300))  # no tab seen there
    assert t.last(bar(204)) == 0 and t.last(bar(300)) is None
    t.note(bar(198, tab=2))
    assert t.last(bar(200)) == 2
    t.note(bar(200, width=12, tab=1))  # the taskbar at another scale
    assert t.last(bar(200)) is None and t.last(bar(200, width=12)) == 1
