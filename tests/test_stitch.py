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
