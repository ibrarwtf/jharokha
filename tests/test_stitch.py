from PIL import Image, ImageDraw

from jharokha.core.models import Frame
from jharokha.core.stitch import Stitch, shift

from .conftest import lines_for

GREY = (235, 235, 235)
W, H = 480, 300  # a screen of the thread
# A tall thread, invented: (header, text rows, top of its bubble) one message each.
TALL = [
    ("Ana Alder 11/10 09:00", ["the build is red again", "on the nightly run"], 20),
    ("Ben Brook 11/10 09:05", ["looking at it now"], 140),
    ("Ana Alder 11/10 09:12", ["thanks", "it was the cache", "cleared it"], 230),
    ("Ben Brook 11/10 09:20", ["green now"], 380),
    ("Ana Alder 11/10 09:31", ["shipping the release", "at noon"], 470),
    ("Ben Brook 11/10 09:40", ["ok"], 590),
]


def layout() -> tuple[Image.Image, list[tuple[str, int, int]]]:
    """The tall thread drawn, and its lines as (text, x, y)."""
    img = Image.new("RGB", (W, 760), (255, 255, 255))
    d = ImageDraw.Draw(img)
    rows: list[tuple[str, int, int]] = []
    for head, texts, top in TALL:
        rows.append((head, 20, top - 18))
        d.text((20, top - 18), head, fill=(90, 90, 90))
        d.rectangle((24, top, 300, top + 8 + 16 * len(texts)), fill=GREY)
        for i, t in enumerate(texts):
            rows.append((t, 34, top + 4 + 16 * i))
            d.text((34, top + 4 + 16 * i), t, fill=(20, 20, 20))
    return img, rows


def screen(at: int, pill: bool = False) -> tuple[Frame, list]:
    """The screen scrolled to show the tall thread from row at, its lines as OCR would read
    them (whole ones only); pill: a floating button at one place on every screen."""
    img, rows = layout()
    crop = img.crop((0, at, W, at + H))
    seen = [(t, x, y - at) for t, x, y in rows if 0 <= y - at and y - at + 12 <= H]
    if pill:
        d = ImageDraw.Draw(crop)
        d.rectangle((360, 250, 460, 280), fill=(200, 210, 250))
        d.text((372, 258), "Jump down", fill=(20, 20, 120))
        seen.append(("Jump down", 372, 258))
    f = Frame(W, H, crop.convert("RGBA").tobytes("raw", "BGRA"), at, 0.0)
    return f, lines_for(seen)


BOX = (0, 0, W, H)


def test_shift_is_how_far_the_content_moved():
    (a, _), (b, _) = screen(0), screen(170)
    assert shift(a, b, BOX) == 170
    assert shift(b, a, BOX) == -170
    assert shift(a, screen(0)[0], BOX) == 0
    # More than a screen apart: nothing shared.
    assert shift(a, screen(420)[0], BOX) is None


def test_a_pill_that_stays_put_does_not_move_the_shift():
    (a, _), (b, _) = screen(0, pill=True), screen(170, pill=True)
    assert shift(a, b, BOX) == 170


def test_screens_stitched_read_each_message_once():
    st = Stitch(BOX)
    shifts = [st.add(*screen(at, pill=True)) for at in (0, 170, 340, 460)]
    assert shifts == [None, 170, 170, 120] and st.gaps == 0
    got = st.items()
    assert [(m.sender, m.time, m.text) for m in got] == [
        (head.rsplit(" ", 2)[0], " ".join(head.split()[-2:]), "\n".join(texts))
        for head, texts, _ in TALL
    ]
    assert not any(m.cut or m.below for m in got)


def test_a_screen_with_no_shift_is_joined_by_text_and_counted():
    st = Stitch(BOX)
    st.add(*screen(0))
    st.add(*screen(170))
    assert st.add(*screen(460)) is None  # more than a screen down
    assert st.gaps == 1
    got = st.items()
    assert [m.time for m in got] == [
        "11/10 09:00",
        "11/10 09:05",
        "11/10 09:12",
        "11/10 09:20",
        "11/10 09:31",
        "11/10 09:40",
    ]


# A thread under a compose box grown by a draft: the box stays put across the view's bottom
# while the content scrolls under it, its inside the pane's own white. One message is taller
# than the part of a screen above the box; its tint fills some screens nearly whole, which
# moves the level a screen takes for its pane.
TINT = (226, 226, 244)
BAR = 70  # rows of the screen the box covers
WORDS = "the nightly run went red after the cache change and nobody saw it until noon".split()
LONG = [" ".join(WORDS[i % 7 : i % 7 + 2 + (i * 5) % 9]) + f" {i}" for i in range(26)]


def long_layout() -> tuple[Image.Image, list[tuple[str, int, int]]]:
    img = Image.new("RGB", (W, 1100), (255, 255, 255))
    d = ImageDraw.Draw(img)
    rows: list[tuple[str, int, int]] = []

    def message(head: str, texts: list[str], top: int) -> None:
        rows.append((head, 20, top - 18))
        d.text((20, top - 18), head, fill=(90, 90, 90))
        d.rectangle((24, top, 400, top + 8 + 16 * len(texts)), fill=TINT)
        for i, t in enumerate(texts):
            rows.append((t, 34, top + 4 + 16 * i))
            d.text((34, top + 4 + 16 * i), t, fill=(20, 20, 20))

    message("Ana Alder 11/10 09:00", ["the build is red again"], 30)
    message("Ana Alder 11/10 09:05", LONG, 110)
    message("Ana Alder 11/10 09:40", ["shipping at noon"], 600)
    message("Ana Alder 11/10 09:41", ["after the review"], 680)
    return img, rows


def barred(at: int) -> tuple[Frame, list]:
    img, rows = long_layout()
    crop = img.crop((0, at, W, at + H))
    top = H - BAR
    seen = [(t, x, y - at) for t, x, y in rows if 0 <= y - at and y - at + 12 <= top]
    d = ImageDraw.Draw(crop)
    d.rectangle((0, top, W - 1, H - 1), fill=(255, 255, 255))
    d.rectangle((6, top + 6, W - 8, H - 4), outline=(190, 190, 190), fill=(255, 255, 255))
    for i, t in enumerate(["a draft not sent", "second draft line"]):
        d.text((16, top + 16 + 18 * i), t, fill=(40, 40, 40))
        seen.append((t, 16, top + 16 + 18 * i))
    f = Frame(W, H, crop.convert("RGBA").tobytes("raw", "BGRA"), at, 0.0)
    return f, lines_for(seen)


def test_a_bar_over_the_bottom_neither_breaks_the_stitch_nor_cuts_a_long_message():
    st = Stitch(BOX)
    stops = (0, 90, 180, 270, 360, 450, 540, 560, 560)  # the end reached: no move at last
    shifts = [st.add(*barred(at)) for at in stops]
    assert shifts == [None, 90, 90, 90, 90, 90, 90, 20, 0] and st.gaps == 0
    got = st.items()
    assert [(m.time, m.text) for m in got] == [
        ("11/10 09:00", "the build is red again"),
        ("11/10 09:05", "\n".join(LONG)),
        ("11/10 09:40", "shipping at noon"),
        ("11/10 09:41", "after the review"),
    ]
    assert not any(m.cut or m.below for m in got)
