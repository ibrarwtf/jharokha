"""core/environment.py and the taskbar icons by picture in core/front.Places: painted
taskbars whose icons are made-up patterns, moved, highlighted and badged."""

from __future__ import annotations

import json

import numpy as np
import pytest

from jharokha.core import environment, front
from jharokha.core.environment import Environment
from jharokha.core.models import Frame

W, H = 1000, 900
BG = (238, 238, 238)  # RGB: the taskbar's light colour
APP = (250, 250, 250)
TILE = (252, 252, 252)  # behind the icon in front, or one the mouse is over
DOT = (132, 132, 132)
ACCENT = (0, 120, 212)
BADGE = (196, 43, 28)

# made-up icons: a base colour and a second colour in one corner
ICONS = {
    "alpha": ((40, 40, 40), (230, 230, 230), "tl"),
    "beta": ((98, 100, 167), (250, 250, 250), "br"),
    "gamma": ((0, 114, 198), (255, 200, 0), "bl"),
    "delta": ((20, 160, 90), (30, 30, 120), "tl"),
    "other": ((200, 120, 30), (60, 60, 60), "br"),
}
LARGE = (55, 20, 8)  # icon pitch, bar width, dot width
SMALL = (40, 12, 5)


def frame(px: np.ndarray) -> Frame:
    bgra = np.dstack([px[:, :, ::-1], np.full(px.shape[:2], 255, np.uint8)])
    return Frame(px.shape[1], px.shape[0], bgra.tobytes(), 1, 0.0)


def centre(i: int, scale=LARGE, start: int = 40) -> int:
    return start + i * scale[0] + scale[0] // 2


def taskbar(
    order: list[str],
    active: str | None,
    *,
    scale=LARGE,
    side: str = "bottom",
    start: int = 40,
    badge: str | None = None,
    hover: str | None = None,
) -> tuple[Frame, front.Front]:
    """A 58 px taskbar with an icon per app in order from x = start, a dot under each and a
    bar under active (on a lighter tile, as Windows draws it); badge gets a red dot on its
    upper right corner, hover a tile."""
    px = np.zeros((H, W, 3), np.uint8)
    px[:] = APP
    top = 0 if side == "top" else H - 58
    px[top : top + 58] = BG
    pitch, bar_w, dot_w = scale
    marks_y = top + 46
    for i, app in enumerate(order):
        cx = centre(i, scale, start)
        if app in (active, hover):
            px[top + 2 : marks_y - 2, cx - pitch // 2 + 3 : cx + pitch // 2 - 3] = TILE
        if app == active:
            px[marks_y : marks_y + 4, cx - bar_w // 2 : cx + bar_w // 2] = ACCENT
        else:
            px[marks_y : marks_y + 4, cx - dot_w // 2 : cx - dot_w // 2 + dot_w] = DOT
    f = front.find(frame(px))
    assert f is not None and f.x is not None
    for i, app in enumerate(order):
        x0, y0, n, _ = front.icon_box(f, centre(i, scale, start))
        s = n - 2 * front.ICON_PAD
        x0, y0 = x0 + front.ICON_PAD, y0 + front.ICON_PAD
        base, second, corner = ICONS[app]
        px[y0 + 2 : y0 + s - 2, x0 + 2 : x0 + s - 2] = base
        q = s // 3
        cy = y0 + 3 if corner[0] == "t" else y0 + s - 3 - q
        cx = x0 + 3 if corner[1] == "l" else x0 + s - 3 - q
        px[cy : cy + q, cx : cx + q] = second
        if app == badge:
            px[y0 : y0 + s // 3, x0 + s - s // 3 : x0 + s] = BADGE
    out = frame(px)
    f = front.find(out)
    assert f is not None and f.x is not None
    return out, f


def taught(p: front.Places, order: list[str], **kw) -> None:
    """p learns every app in order from two sure readings apart with it in front."""
    for t in (0.0, 20.0):
        for app in order:
            fr, f = taskbar(order, app, **kw)
            p.learn(f, app, 0.9, t, fr)


# the store


def picture(app: str) -> np.ndarray:
    fr, f = taskbar(["alpha", "beta", "gamma"], "beta")
    i = ["alpha", "beta", "gamma"].index(app)
    got = environment.crop(fr, front.icon_box(f, centre(i)))
    assert got is not None
    return got


def test_a_picture_is_found_again_where_it_is_and_nothing_else_is():
    env = Environment()
    env.learn("icon", "alpha", picture("alpha"))
    env.learn("icon", "gamma", picture("gamma"))
    fr, f = taskbar(["gamma", "beta", "alpha"], "beta", start=150)

    def at(i: int):
        x, y, w, h = front.icon_box(f, centre(i, start=150))
        return env.find("icon", fr, (x - 3, y - 1, w + 6, h + 2))

    a, g, b = at(2), at(0), at(1)
    assert a is not None and a.key == "alpha" and a.trusted and a.score >= environment.ACCEPT
    assert g is not None and g.key == "gamma"
    assert b is None  # an icon no picture is of
    assert env.find("other kind", fr, (0, 0, 50, 50)) is None and env.keys("icon") == [
        "alpha",
        "gamma",
    ]


def test_two_pictures_too_alike_to_tell_find_nothing():
    env = Environment()
    env.learn("icon", "alpha", picture("alpha"))
    env.learn("icon", "alpha again", picture("alpha"))
    fr, f = taskbar(["alpha", "beta"], "alpha")  # a lone bar is no taskbar
    x, y, w, h = front.icon_box(f, centre(0))
    assert env.find("icon", fr, (x - 3, y - 1, w + 6, h + 2)) is None


def test_pictures_are_kept_untrusted_until_confirmed_and_dropped_when_contradicted(tmp_path):
    path = tmp_path / "env.json"
    env = Environment(path)
    mask = np.ones(picture("beta").shape[:2], bool)
    mask[:10, 20:] = False
    px = picture("beta")
    px[:10, 20:] = BADGE[::-1]  # a badge on the learnt frame, outside the mask
    env.learn("icon", "beta", px, mask)
    saved = json.loads(path.read_text())
    assert saved["format"] == 1 and set(saved["pictures"]["icon"]) == {"beta"}
    again = Environment(path)
    assert again.keys("icon") == ["beta"] and not again.trusted("icon", "beta")
    fr, f = taskbar(["alpha", "beta"], "alpha")
    x, y, w, h = front.icon_box(f, centre(1))
    m = again.find("icon", fr, (x - 3, y - 1, w + 6, h + 2))
    assert m is not None and m.key == "beta" and not m.trusted
    # what was outside the mask is not kept: no badge colour in the file
    kept = again._pics["icon"]["beta"].pixels  # noqa: SLF001
    assert not (kept == np.array(BADGE[::-1], np.uint8)).all(axis=-1).any()
    again.confirm("icon", "beta")
    assert again.trusted("icon", "beta")
    again.drop("icon", "beta")
    assert Environment(path).keys("icon") == []
    path.write_text("{not json")
    assert Environment(path).keys("icon") == []


# taskbar icons in Places


ORDER = ["alpha", "beta", "gamma", "delta"]


def test_a_learnt_place_keeps_its_icon_and_follows_it_when_icons_move():
    p = front.Places()
    taught(p, ORDER)
    assert p.env.keys("taskbar-large") == sorted(ORDER)
    # reordered: the app in front is known by its picture at the bar, wherever it went
    moved = ["delta", "gamma", "alpha", "beta"]
    fr, f = taskbar(moved, "alpha", start=120)
    assert p.app(f, fr) == "alpha"
    # and every app's icon is where a click brings it forward, in front or not
    assert p.where(f, fr) == {a: centre(i, start=120) for i, a in enumerate(moved)}
    # without the frame the places stay where they were found last
    fr2, f2 = taskbar(moved, "beta", start=120)
    assert p.app(f2) == "beta"


def test_a_highlighted_or_badged_icon_is_still_found():
    p = front.Places()
    taught(p, ORDER)
    fr, f = taskbar(ORDER, "gamma", badge="beta", hover="delta")
    assert p.where(f, fr) == {a: centre(i) for i, a in enumerate(ORDER)}


def test_an_icon_no_picture_is_of_moves_nothing_and_decides_nothing():
    p = front.Places()
    taught(p, ["alpha", "beta"])
    fr, f = taskbar(["other", "alpha", "beta"], "other")
    # the bar is where alpha was learnt, but the icon over it is another: not alpha
    assert p.app(f, fr) is None
    assert p.where(f, fr) == {"alpha": centre(1), "beta": centre(2)}


def test_an_icon_surely_not_an_apps_picture_refutes_a_spot_for_it():
    p = front.Places()
    taught(p, ["alpha", "beta"])
    fr, f = taskbar(["alpha", "other", "beta"], "alpha")
    # a measured spot for beta now over another app's icon; beta's own icon is not refuted
    assert p.refutes(f, fr, "beta", centre(1)) and not p.refutes(f, fr, "beta", centre(2))
    # no picture of the app, no frame or no bar: nothing is known against the spot
    assert not p.refutes(f, fr, "gamma", centre(1))
    assert not p.refutes(f, None, "beta", centre(1)) and not p.refutes(None, fr, "beta", 0)


def test_the_taskbar_moved_to_the_other_edge_needs_no_learning_again():
    p = front.Places()
    taught(p, ORDER)
    fr, f = taskbar(ORDER, "beta", side="top")
    assert p.app(f, fr) == "beta" and p.where(f, fr)["delta"] == centre(3)
    # another scale is other pictures: nothing until learnt at that scale
    fr, f = taskbar(ORDER, "beta", scale=SMALL)
    assert p.app(f, fr) is None and p.where(f, fr) == {}


def test_a_sure_reading_of_another_app_over_a_picture_drops_it():
    p = front.Places()
    taught(p, ORDER)
    fr, f = taskbar(ORDER, "beta")
    p.learn(f, "gamma", 0.9, 40.0, fr)  # a window of gamma over beta, or a wrong picture
    assert "beta" not in p.env.keys("taskbar-large") and "gamma" not in p.env.keys("taskbar-large")
    assert p.app(f, taskbar(ORDER, "beta")[0]) is None
    assert set(p.where(f, taskbar(ORDER, "alpha")[0])) == {"alpha", "delta"}


def test_kept_pictures_guide_a_click_at_once_but_decide_only_once_confirmed(tmp_path):
    path = tmp_path / "environment.json"
    taught(front.Places(path), ORDER)
    saved = json.loads(path.read_text())
    assert set(saved["pictures"]["taskbar-large"]) == set(ORDER)
    assert "places" not in saved  # pictures, no positions
    moved = ["beta", "delta", "alpha", "gamma"]
    q = front.Places(path)
    fr, f = taskbar(moved, "alpha", start=100)
    assert q.where(f, fr) == {a: centre(i, start=100) for i, a in enumerate(moved)}
    assert q.app(f, fr) is None  # found, but not confirmed this run
    q.learn(f, "alpha", 0.5, 0.0, fr)  # an unsure reading confirms nothing
    assert q.app(f, fr) is None
    q.learn(f, "alpha", 0.9, 0.0, fr)  # one sure reading with the bar under it does
    assert q.app(f, fr) == "alpha"
    fr2, f2 = taskbar(moved, "beta", start=100)
    assert q.app(f2, fr2) is None  # beta is still only a click target


def test_a_kept_picture_found_elsewhere_than_its_app_in_front_is_dropped(tmp_path):
    path = tmp_path / "environment.json"
    taught(front.Places(path), ["alpha", "beta"])
    q = front.Places(path)
    # beta's kept picture is over a dot, while a sure reading says beta is in front at
    # an icon with no picture: the kept one is not beta's icon now
    fr, f = taskbar(["other", "beta"], "other")
    assert q.where(f, fr) == {"beta": centre(1)}
    q.learn(f, "beta", 0.9, 0.0, fr)
    assert "beta" not in q.env.keys("taskbar-large")
    # a picture learnt this run too (learnt from an icon the text misread twice): dropped
    # with its place
    p = front.Places()
    taught(p, ["alpha", "beta"])
    fr, f = taskbar(["other", "beta"], "other")
    p.learn(f, "beta", 0.9, 40.0, fr)
    assert "beta" not in p.env.keys("taskbar-large") and "beta" not in p.where(f, fr)


@pytest.mark.parametrize("scale", [LARGE, SMALL])
def test_icons_are_learnt_at_either_scale(scale):
    p = front.Places()
    taught(p, ORDER, scale=scale)
    moved = ORDER[::-1]
    fr, f = taskbar(moved, "gamma", scale=scale)
    assert p.app(f, fr) == "gamma"
    assert p.where(f, fr) == {a: centre(i, scale) for i, a in enumerate(moved)}


def test_a_known_place_whose_picture_is_not_over_the_bar_decides_nothing():
    p = front.Places()
    taught(p, ["alpha", "beta"])
    # alpha closed and another app in its place: alpha's picture is nowhere, and the place
    # learnt as alpha no longer names it
    fr, f = taskbar(["other", "beta"], "other")
    assert p.app(f, fr) is None
    assert p.app(f) == "alpha"  # without the frame, the place alone (as before pictures)


def test_a_blank_crop_is_no_picture():
    env = Environment()
    blank = np.full((36, 36, 3), 238, np.uint8)
    assert not env.learn("icon", "none", blank) and env.keys("icon") == []
