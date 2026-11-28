from collections.abc import Callable

from PIL import Image, ImageDraw

from jharokha.core.bubbles import Bubble, boxes, bubbles, viewport
from jharokha.core.models import Frame


def drawn() -> Frame:
    """A white pane with a grey bubble, a tinted one, a bordered picture and some text."""
    img = Image.new("RGB", (400, 320), (255, 255, 255))
    d = ImageDraw.Draw(img)
    d.rectangle((20, 20, 169, 59), fill=(245, 245, 245))
    d.text((30, 30), "a grey bubble", fill=(30, 30, 30))
    d.rectangle((200, 80, 379, 119), fill=(232, 235, 250))
    d.text((210, 92), "a tinted one", fill=(30, 30, 30))
    d.rectangle((40, 150, 239, 249), outline=(200, 200, 200), width=2)
    d.text((60, 190), "inside a picture", fill=(30, 30, 30))
    d.text((20, 280), "(text on the pane)", fill=(30, 30, 30))
    return Frame(img.width, img.height, img.convert("RGBA").tobytes("raw", "BGRA"), 1, 0.0)


def test_boxes_are_the_filled_and_bordered_rectangles():
    assert boxes(drawn(), (0, 0, 400, 320), line=16) == [
        (20, 20, 150, 40),
        (200, 80, 180, 40),
        (40, 150, 200, 100),
    ]


def test_bubbles_tell_a_fill_from_a_border():
    assert bubbles(drawn(), (0, 0, 400, 320), line=16) == [
        Bubble((20, 20, 150, 40), True),
        Bubble((200, 80, 180, 40), True),
        Bubble((40, 150, 200, 100), False),
    ]


def test_boxes_inside_a_region_only():
    assert boxes(drawn(), (180, 60, 220, 80), line=16) == [(200, 80, 180, 40)]


def thread(
    draw: Callable[[ImageDraw.ImageDraw], None], size: tuple[int, int] = (500, 400)
) -> Frame:
    img = Image.new("RGB", size, (255, 255, 255))
    draw(ImageDraw.Draw(img))
    return Frame(img.width, img.height, img.convert("RGBA").tobytes("raw", "BGRA"), 1, 0.0)


GREY, LILAC = (245, 245, 245), (232, 235, 250)


def test_an_avatar_over_a_bubbles_side_leaves_it_whole():
    def draw(d: ImageDraw.ImageDraw) -> None:
        d.rounded_rectangle((60, 40, 129, 86), 5, fill=GREY)  # a one-word bubble
        d.text((80, 55), "yes", fill=(30, 30, 30))
        d.ellipse((30, 43, 70, 83), fill=(200, 160, 170))  # an initials avatar over its side
        d.text((42, 57), "AB", fill=(90, 40, 50))

    found = bubbles(thread(draw), (0, 0, 500, 400), line=24)
    assert [b.box for b in found if b.filled] == [(60, 40, 70, 47)]


def test_a_bar_across_the_top_cuts_a_bubble_at_its_rule():
    def draw(d: ImageDraw.ImageDraw) -> None:
        d.rectangle((60, 10, 300, 70), fill=GREY)  # scrolled under the header bar
        d.rectangle((0, 0, 499, 30), fill=(255, 255, 255))
        d.line((0, 30, 499, 30), fill=(224, 224, 224))  # the bar's border
        d.rounded_rectangle((200, 120, 440, 170), 5, fill=LILAC)
        d.text((215, 135), "my own message", fill=(30, 30, 30))

    f = thread(draw)
    view = viewport(f, (0, 0, 500, 400))
    assert view == (0, 31, 500, 369)
    assert bubbles(f, view, line=24) == [
        Bubble((60, 31, 241, 40), True, "top"),
        Bubble((200, 120, 241, 51), True),
    ]


def test_a_bubble_cut_at_the_top_through_its_text_is_one():
    # Its top padding is hidden: its first visible row is text, whose gaps are runs too.
    def draw(d: ImageDraw.ImageDraw) -> None:
        d.rounded_rectangle((60, -20, 400, 40), 5, fill=GREY)
        for x in (70, 160, 250, 330):
            d.rectangle((x, 0, x + 40, 8), fill=(40, 40, 40))  # words, their lower half

    found = bubbles(thread(draw), (0, 0, 500, 400), line=24)
    assert found == [Bubble((60, 0, 341, 41), True, "top")]


def test_a_tall_bubble_is_not_the_pane_and_its_shades_are_one_tint():
    def draw(d: ImageDraw.ImageDraw) -> None:
        d.rectangle((40, 20, 460, 380), fill=GREY)
        d.rectangle((250, 100, 460, 200), fill=(242, 242, 242))  # the codec's block shade
        d.rectangle((60, 30, 300, 44), fill=(40, 40, 40))

    found = bubbles(thread(draw), (0, 0, 500, 400), line=24)
    assert [(b.box, b.filled) for b in found] == [((40, 20, 421, 361), True)]


def test_a_flat_disc_is_no_bubble():
    def draw(d: ImageDraw.ImageDraw) -> None:
        d.ellipse((30, 40, 80, 90), fill=(200, 160, 170))

    assert [b for b in bubbles(thread(draw), (0, 0, 500, 400), line=24) if b.filled] == []
