"""core/glyphs.py on a synthetic terminal: a made-up monospaced font (each glyph a fixed
random dot pattern, so any two glyphs differ) drawn on a grid, read back by matching."""

from __future__ import annotations

import random
import time
from dataclasses import replace

import numpy as np
import pytest

from jharokha.core import glyphs
from jharokha.core.models import Frame
from jharokha.core.rows import Grid
from jharokha.core.session import Where

CW, PITCH = 10, 18
OX, OY = 6, 4
COLS, ROWS = 60, 20
W, H = 640, 400
BG = (12, 12, 12)
INK = (204, 204, 204)


def _font() -> dict[str, np.ndarray]:
    """One 8 x 15 dot pattern per printable glyph, a pixel inside its 10 x 18 cell."""
    rng = random.Random(7)
    out = {}
    for code in range(33, 127):
        pat = np.zeros((15, 8), bool)
        for _ in range(24):
            pat[rng.randrange(15), rng.randrange(8)] = True
        out[chr(code)] = pat
    return out


FONT = _font()


def draw(
    rows: list[str],
    ink: tuple[int, int, int] = INK,
    inverse_rows: frozenset[int] = frozenset(),
    dy: int = 0,
    extra: dict[str, np.ndarray] | None = None,
) -> Frame:
    """rows of text on the grid; inverse_rows draw ink on a light cell; dy shifts the whole
    picture down (a grid that no longer fits)."""
    img = np.zeros((H, W, 3), np.uint8)
    img[:] = BG
    font = {**FONT, **(extra or {})}
    for r, text in enumerate(rows):
        for c, ch in enumerate(text):
            if ch == " " or ch not in font:
                continue
            y, x = OY + r * PITCH + dy, OX + c * CW
            if r in inverse_rows:
                img[y : y + PITCH, x : x + CW] = (235, 235, 235)
                fg = (10, 10, 10)
            else:
                fg = ink
            pat = font[ch]
            ys, xs = np.nonzero(pat)
            img[y + 1 + ys, x + 1 + xs] = fg
    bgra = np.dstack([img[..., 2], img[..., 1], img[..., 0], np.full((H, W), 255, np.uint8)])
    return Frame(W, H, bgra.tobytes(), 1, time.time())


GRID = Grid(float(OY), float(PITCH), float(OX), float(CW), ROWS, COLS)
BOX = (0, 0, W, H)
ALPHA_ROWS = [glyphs.ALPHABET[0], glyphs.ALPHABET[1]]


def learned() -> glyphs.Store:
    store = glyphs.Store()
    n = glyphs.learn_alphabet(glyphs.cells(draw(ALPHA_ROWS), GRID, BOX), store)
    assert n == 94 and store.learned == "alphabet" and store.grid == GRID
    return store


def texts(frame: Frame, store: glyphs.Store, **kw) -> list[str]:
    got = glyphs.read(frame, GRID, BOX, store, **kw)
    return [t or "" for t in got.texts]


def test_the_alphabet_teaches_every_glyph_and_reads_back_exactly():
    store = learned()
    rows = ["PS C:\\x> Get-Item 0O1lI5S8B2Z6G", "", "  a.b/c\\d --f=1 {x:1} [y] |z| ~`^"]
    got = texts(draw(rows), store)
    assert got[:3] == rows
    assert glyphs.read(draw(rows), GRID, BOX, store).unknown == 0


def test_colour_and_inverse_video_read_as_the_same_glyphs():
    store = learned()
    rows = ["yellow 0O1lI5S8", "inverse 0O1lI5S8", "red path/to/file.txt"]
    frame = draw(rows, ink=(240, 200, 40), inverse_rows=frozenset({1}))
    assert texts(frame, store)[:3] == rows


def test_an_unknown_glyph_is_flagged_and_read_by_the_engine_not_learned():
    store = learned()
    box_glyph = np.zeros((15, 8), bool)
    box_glyph[7, :] = True
    box_glyph[:, 3] = True
    frame = draw(["wide + box + end"], extra={"+": box_glyph})
    calls: list[list] = []

    def engine(boxes):
        calls.append(boxes)
        return ["┼"] * len(boxes)

    got = glyphs.read(frame, GRID, BOX, store, engine)
    assert got.unknown == 2 and len(calls[0]) == 2
    assert got.texts[0] == "wide ┼ box ┼ end"
    assert len(store) == 94 and store.learned == "alphabet"  # the engine teaches nothing


def test_a_scrollbar_thumb_in_the_last_column_is_not_a_glyph():
    store = learned()
    frame = draw(["abc"])
    px = np.frombuffer(frame.bgra, np.uint8).reshape(H, W, 4).copy()
    x = OX + (COLS - 1) * CW + 4  # a 2 px wide bar down the last column, two rows tall
    px[OY : OY + 2 * PITCH, x : x + 2, :3] = (90, 90, 90)
    thumbed = Frame(W, H, px.tobytes(), 2, frame.ts)
    got = glyphs.read(thumbed, GRID, BOX, store)
    assert got.unknown == 0 and got.texts[0] == "abc"
    assert glyphs.learn_alphabet(glyphs.cells(draw(ALPHA_ROWS), GRID, BOX), glyphs.Store()) == 94


def test_a_bar_cursor_after_the_prompt_is_a_blank_not_a_glyph():
    """Windows Terminal's bar cursor in the cell after `> ` must not go to the engine, which
    reads it as `1`: an empty prompt would read `> 1` and every run refuse as if someone had
    typed."""
    store = learned()
    frame = draw(["> ", "ab"])
    px = np.frombuffer(frame.bgra, np.uint8).reshape(H, W, 4).copy()
    x = OX + 2 * CW  # the third cell of the first row: a 2 px bar at its left edge, full height
    px[OY + 1 : OY + PITCH - 1, x : x + 2, :3] = (204, 204, 204)
    cursor = Frame(W, H, px.tobytes(), 2, frame.ts)
    called: list[list] = []

    def engine(boxes):
        called.append(boxes)
        return ["1"] * len(boxes)

    got = glyphs.read(cursor, GRID, BOX, store, engine)
    assert got.texts[0] == ">" and got.texts[1] == "ab" and got.unknown == 0 and not called
    bar = np.zeros((15, 8), bool)
    bar[:, 3:5] = True  # a centred stroke, as `|` draws, is still a glyph
    assert glyphs.read(draw(["a|b"], extra={"|": bar}), GRID, BOX, store).unknown == 1


def test_the_cursor_spilling_into_the_cell_above_does_not_change_its_glyph():
    """The bar cursor after `> ` can reach a pixel into the cell above, the `2` of the state
    row `JK2`; that cell must still match its template, not read the row as `JKA`."""
    store = learned()
    frame = draw(["JK2 x", "> "])
    px = np.frombuffer(frame.bgra, np.uint8).reshape(H, W, 4).copy()
    x = OX + 2 * CW
    px[OY + PITCH - 2 : OY + 2 * PITCH - 1, x : x + 2, :3] = (204, 204, 204)
    spilled = Frame(W, H, px.tobytes(), 2, frame.ts)
    got = glyphs.read(spilled, GRID, BOX, store)
    assert got.texts[:2] == ("JK2 x", ">") and got.unknown == 0


def test_the_engines_read_of_one_cell_is_lined_up_or_left_unreadable():
    store = learned()
    box_glyph = np.zeros((15, 8), bool)
    box_glyph[7, :] = True
    box_glyph[:, 3] = True
    frame = draw(["a+b"], extra={"+": box_glyph})

    def reads(text):
        return lambda boxes: [text] * len(boxes)

    # The box holds a cell either side: their known glyphs come back with the unknown one.
    assert glyphs.read(frame, GRID, BOX, store, reads("a┼b")).texts[0] == "a┼b"
    assert glyphs.read(frame, GRID, BOX, store, reads("a┼")).texts[0] == "a┼b"
    # Text that cannot be lined up with the one cell is not a neighbour's letter.
    got = glyphs.read(frame, GRID, BOX, store, reads("xy")).texts[0]
    assert got == "a" + glyphs.UNREADABLE + "b"


def test_without_an_engine_unknown_cells_stay_blank_and_count():
    store = learned()
    frame = draw(["abc"], extra={"b": np.ones((15, 8), bool)})
    got = glyphs.read(frame, GRID, BOX, store)
    assert got.unknown == 1 and got.texts[0] == "a c"


def test_unchanged_rows_are_not_read_again():
    store = learned()
    frame = draw(["one", "two"])
    first = glyphs.read(frame, GRID, BOX, store)
    again = glyphs.read(frame, GRID, BOX, store, prev=first)
    assert again.texts == first.texts and again.digests == first.digests


def test_refine_puts_a_shifted_grid_back_on_its_cells():
    store = learned()
    frame = draw(ALPHA_ROWS * 2 + ["0O1lI5S8B2Z6G"], dy=3)
    assert glyphs.read(frame, GRID, BOX, store).distance > glyphs.OFF_GRID
    fixed = glyphs.refine(frame, GRID, BOX, store)
    assert fixed.origin_y == pytest.approx(OY + 3, abs=0.5) and fixed.pitch == PITCH
    got = glyphs.read(frame, fixed, BOX, store)
    assert got.texts[4] == "0O1lI5S8B2Z6G" and got.distance < glyphs.OFF_GRID


def test_the_alphabet_is_learned_on_the_whole_pitch_the_screen_fits():
    """The pitch measured from the ink can be 23.5 (or 24) for a 23 px font; the two alphabet
    rows learn fine with it, but the rows below drift off their cells and `;` reads `i`."""
    below = ["JK7 2026-01-02 03:04:05 True 0 C:\\x", "> cls; . { gc Ana_Alder.txt }"] * 5
    frame = draw(ALPHA_ROWS + below)
    for off in (0.5, 1.0, -0.5):
        store = glyphs.learn_fitted(frame, replace(GRID, pitch=PITCH + off), BOX)
        assert len(store) == 94 and store.grid is not None and store.grid.pitch == PITCH
        got = glyphs.read(frame, store.grid, BOX, store)
        assert got.unknown == 0 and got.texts[2 : 2 + len(below)] == tuple(below)
    assert len(glyphs.learn_fitted(draw(below), GRID, BOX)) == 0  # no alphabet on screen


def test_the_alphabet_command_prints_the_alphabet_lines():
    assert "[char[]](33..79)" in glyphs.ALPHABET_COMMAND
    assert len(glyphs.ALPHABET[0]) == len(glyphs.ALPHABET[1]) == 47
    assert "".join(glyphs.ALPHABET) == "".join(chr(c) for c in range(33, 127))


def test_snapped_puts_a_grid_on_whole_pixels():
    from jharokha.core.rows import Grid as G

    g = glyphs.snapped(G(48.67, 23.13, 9.78, 12.0, 46, 95))
    assert (g.origin_y, g.pitch, g.origin_x, g.char_w) == (49.0, 23.0, 10.0, 12.0)
    assert glyphs.snapped(G(1.0, 23.5, 1.0, 11.4, 1, 1)).pitch == 23.5  # too far: kept


def _profile(tops: list[float], rng: random.Random) -> np.ndarray:
    """Ink per pixel row of text rows starting at tops: 17 px of ink each, every row's
    amounts its own (other words), over an empty 6 px gap."""
    out = np.zeros(int(max(tops)) + 40)
    for top in tops:
        for i in range(17):
            out[round(top) + i] += rng.randrange(40, 200)
    return out


def test_the_pitch_is_the_whole_period_the_rows_fold_onto():
    """Three to eight rows on screen fit any period near the pitch (20.15, 24 and 25.25 for
    23), since each puts its boundaries in a gap; folded, only 23 lands the rows on each
    other."""
    from jharokha.core import rows

    rng = random.Random(3)
    for tops in ([0, 23, 46, 115], [0, 46, 92, 138], [23 * k for k in range(40)]):
        found = rows._whole(_profile([40.0 + t for t in tops], rng), 19, 37)  # noqa: SLF001
        assert found is not None and found[0] == 23.0
        assert 17 <= (found[1] - 40) % 23 < 23  # a boundary in the gap under a row
    # One row, or rows 23.5 apart, fold onto no whole period: left to the gap fit.
    assert rows._whole(_profile([40.0], rng), 19, 37) is None  # noqa: SLF001
    half = _profile([40 + 23.5 * k for k in range(30)], rng)
    assert rows._whole(half, 19, 37) is None  # noqa: SLF001


def test_two_or_three_rows_give_the_pitch_by_the_fold_that_dips():
    """A fresh tab's banner and prompt, or an output row over a prompt: no fold stands out by
    the measure many rows need, but the pitch is still the one a pixel either side widens."""
    from jharokha.core import rows

    # A row's ink by pixel row: faint ascenders, the capitals' tops, the body, the baseline,
    # descenders; each row draws more or less of it.
    shape = np.array([6, 10, 14, 220] + [150] * 12 + [240] + [25] * 5, float)

    def profile(tops: list[int], weights: list[float]) -> np.ndarray:
        out = np.zeros(max(tops) + 40)
        for top, w in zip(tops, weights, strict=True):
            out[top : top + len(shape)] += w * shape
        return out

    assert rows._whole(profile([40, 63], [1.0, 0.6]), 17, 33) is None  # noqa: SLF001
    for tops, weights in (([40, 63], [1.0, 0.6]), ([40, 63, 86], [1.0, 1.3, 0.2])):
        found = rows._dip(profile(tops, weights), 14, 33)  # noqa: SLF001
        assert found is not None and found[0] == 23.0
    assert rows._dip(profile([40], [1.0]), 14, 33) is None  # noqa: SLF001


def test_a_fresh_tab_of_banner_and_prompt_is_read_at_its_pitch_and_waits_at_its_prompt():
    """A fresh tab shows two rows: the banner and `PS ...>` with the bar cursor after it.
    Measured a few pixels short, the grid put a third row through the prompt's descenders
    and the cursor's foot, the engine read those slivers as marks, and terminal.setup saw
    no prompt at the bottom and refused."""
    from jharokha.core import rows, shell
    from jharokha.core.models import Line

    p, cw, oy, ox = 23, 12, 10, 10
    # Ink across a glyph's columns by pixel row from its cell's top: a faint ascender, the
    # capitals' tops, the body, the baseline, descenders.
    shape = [0, 0, 1, 1, 1, 7] + [4] * 12 + [8, 1, 1, 0, 0]
    texts = ["PowerShell 7.6.0", "PS C:\\work>"]
    img = np.full((H, W, 3), 12, np.uint8)
    for r, t in enumerate(texts):
        for c, ch in enumerate(t):
            if ch == " ":
                continue
            for k, m in enumerate(shape):
                x = ox + c * cw + 2 + (c + k) % 3
                img[oy + r * p + k, x : x + m] = 204
    x = ox + len(texts[1]) * cw
    img[oy + p - 1 : oy + 2 * p, x : x + 2] = 204  # the bar, a pixel taller than its row
    bgra = np.dstack([img[..., 2], img[..., 1], img[..., 0], np.full((H, W), 255, np.uint8)])
    frame = Frame(W, H, bgra.tobytes(), 1, time.time())
    lines = [Line(t, (ox, oy + r * p + 5, cw * len(t), 15), ()) for r, t in enumerate(texts)]

    g = rows.calibrate(frame, lines, BOX)
    assert g is not None and g.pitch == p

    def engine(boxes: list) -> list[str]:
        """Each row's text where the grid puts a row of the screen, and a stroke for a
        sliver anywhere else."""
        out = []
        for b in boxes:
            r = round((b[1] - oy) / p)
            on_row = 0 <= r < len(texts) and abs(b[1] - (oy + r * p)) <= 2
            out.append(texts[r] if on_row else "1")
        return out

    got = glyphs.read(frame, rows.bounded(g, frame, BOX), BOX, glyphs.Store(), engine)
    assert shell.at_prompt([t or "" for t in got.texts])


def test_a_cursor_after_unknown_cells_keeps_their_spaces():
    """Before any glyph is known a run of cells goes to the engine with a cell either side,
    and the bar cursor after the text is read as one more stroke: one character too many,
    and the run lost its spaces (`> cd x` came back `>cdx`)."""
    frame = draw(["ab cd"])
    px = np.frombuffer(frame.bgra, np.uint8).reshape(H, W, 4).copy()
    x = OX + 5 * CW
    px[OY : OY + PITCH - 1, x : x + 2, :3] = INK  # the bar, in its cell's left edge
    frame = Frame(W, H, px.tobytes(), 2, frame.ts)
    got = glyphs.read(frame, GRID, BOX, glyphs.Store(), lambda boxes: ["ab cd|"] * len(boxes))
    assert got.texts[0] == "ab cd"


class _Engine:
    """The second engine as Session reaches it (screen.source.reread): reads nothing."""

    def __init__(self) -> None:
        self.source = self

    def reread(self, frame: Frame, boxes: list, margin: float = 0.5) -> list[str]:  # noqa: ARG002
        return [""] * len(boxes)


def _where(frame: Frame, lines: list) -> Where:
    from jharokha.core.identify import Identity

    return Where(frame, Identity("terminal", "shell", 1.0), [], lines)


def test_a_grid_kept_for_a_region_lower_down_is_not_used_where_it_starts_higher():
    """The taskbar moving, or a pane splitting the body, moves where the body starts: a grid
    kept from the old box cut cells below all the text of a fresh tab (its banner and
    prompt at the top), and the body read as empty."""
    from jharokha.core import apps
    from jharokha.core.models import Line
    from jharokha.core.session import Session, _fits

    s = Session(_Engine(), apps.load(None))  # type: ignore[arg-type]
    low = (0, OY + 10 * PITCH, W, H - OY - 10 * PITCH)
    text = ["x" * 40, "PS C:/work> dir", "y" * 30, "z" * 20, "w" * 35]
    a = draw([""] * 10 + text)
    lines_a = [
        Line(t, (OX, OY + (10 + r) * PITCH, CW * len(t), PITCH - 4), ()) for r, t in enumerate(text)
    ]
    g = s._grid(_where(a, lines_a), "body", low, apps.Grid())  # pyright: ignore[reportPrivateUsage]
    assert g is not None and _fits(g, low)
    b = draw(text[:2])
    lines_b = [
        Line(t, (OX, OY + r * PITCH, CW * len(t), PITCH - 4), ()) for r, t in enumerate(text[:2])
    ]
    g = s._grid(_where(b, lines_b), "body", BOX, apps.Grid())  # pyright: ignore[reportPrivateUsage]
    assert g is not None and _fits(g, BOX) and g.origin_y < OY + PITCH


def test_a_grid_read_that_finds_no_text_where_ocr_did_keeps_ocrs_lines():
    """Cells that come out blank under lines Windows OCR read (an engine that read nothing,
    a grid off the text) leave those lines standing: an empty body hid a fresh tab's prompt
    from terminal.setup."""
    from jharokha.core import apps
    from jharokha.core.models import Line
    from jharokha.core.session import Session

    s = Session(_Engine(), apps.load(None))  # type: ignore[arg-type]
    text = ["PowerShell 7.6.0", "PS C:/work>", "x" * 30, "y" * 20]
    f = draw(text)
    lines = [Line(t, (OX, OY + r * PITCH, CW * len(t), PITCH - 4), ()) for r, t in enumerate(text)]
    s._stores[(PITCH, CW)] = glyphs.Store()  # pyright: ignore[reportPrivateUsage]
    got = s._by_cells(_where(f, lines), "body", BOX, apps.Grid())  # pyright: ignore[reportPrivateUsage]
    assert got is None  # shape() then snaps Windows OCR's words to the grid


SET_UP = [*ALPHA_ROWS, "JK7 2026-01-02 03:04:05 True 0 C:\\x", ">"]
"""The screen terminal.setup leaves: the alphabet, its first state row and the input row."""


def _sparse(rows_: list[str]) -> tuple[Frame, list]:
    """rows_ at the top of the box, and under them, as a terminal draws them over a bar: a
    rule across the box's foot and a scrollbar's two arrows alone at its right edge."""
    from jharokha.core.models import Line

    frame = draw(rows_)
    px = np.frombuffer(frame.bgra, np.uint8).reshape(H, W, 4).copy()
    px[H - 1, :, :3] = (60, 60, 60)
    for y in (OY + 2, H - 30):
        px[y : y + 8, W - 12 : W - 4, :3] = (150, 150, 150)
    lines = [
        Line(t, (OX, OY + r * PITCH + 1, CW * len(t), PITCH - 3), ()) for r, t in enumerate(rows_)
    ]
    return Frame(W, H, px.tobytes(), 2, frame.ts), lines


def test_a_rule_and_a_lone_mark_at_the_right_edge_are_not_rows_of_text():
    """A rule under the box (a bar's edge) and a scrollbar's arrow far below the last row
    weigh, on a screen of four rows, as much as those rows in the pitch's measure: they can
    put it at nearly twice its size."""
    from jharokha.core import rows

    ink = np.zeros((300, 200), bool)
    ink[10:25, 5:120] = True  # rows of text
    ink[40:55, 5:90] = True
    ink[299, :] = True  # a rule
    ink[250:258, 190:198] = True  # an arrow, alone at the right edge
    out = rows._no_marks(ink, 15.0)  # noqa: SLF001
    assert out[10:55].sum() == ink[10:55].sum() and not out[56:].any()
    ink[70:85, 5:198:3] = True  # a row of text that runs to the edge: the mark stays
    assert rows._no_marks(ink, 15.0)[250:258].any()  # noqa: SLF001


def test_the_screen_setup_leaves_measures_its_pitch_and_teaches_the_alphabet():
    from jharokha.core import rows

    frame, lines = _sparse(SET_UP)
    g = rows.calibrate(frame, lines, BOX)
    assert g is not None and g.pitch == pytest.approx(PITCH, abs=0.5)
    store = glyphs.learn_fitted(frame, g, BOX)
    assert len(store) == 94 and store.grid is not None
    assert glyphs.read(frame, store.grid, BOX, store).texts[2] == SET_UP[2]


def test_a_grid_no_glyphs_were_learned_on_is_measured_again_on_the_next_frame():
    """A grid measured wrong on a sparse screen and kept cut every later frame across two
    rows, the setup's alphabet included, so no glyphs could ever be learned for it."""
    from jharokha.core import apps
    from jharokha.core.session import Session, _grid_key

    s = Session(_Engine(), apps.load(None))  # type: ignore[arg-type]
    frame, lines = _sparse(SET_UP)
    at = _where(frame, lines)
    wrong = replace(GRID, pitch=2.0 * PITCH + 2)
    s._grids[_grid_key(at, "body", BOX)] = wrong  # pyright: ignore[reportPrivateUsage]
    g = s._grid(at, "body", BOX, apps.Grid())  # pyright: ignore[reportPrivateUsage]
    assert g is not None and g.pitch == PITCH
