"""The browser jobs (browser.click, fill, read, table) on scripted screens: what each one
finds by the text a person names it by, what it checks after, and what it refuses."""

from __future__ import annotations

from dataclasses import dataclass, field, replace

import pytest
from PIL import Image, ImageDraw

from jharokha.core import actions, readers
from jharokha.core.actions import Runner, Snapshot, _holds_text, _new_lines
from jharokha.core.guard import Policy
from jharokha.core.locate import Hit, Miss, field_for, locate, locator
from jharokha.core.models import Box, Frame, Line

from .conftest import lines_for
from .test_actions import Scripted

SCREEN: Box = (0, 0, 640, 400)
JOBS = actions.builtin()
POLICY = Policy(
    irreversible_keys=frozenset({"enter"}),
    irreversible_labels=frozenset({"save", "delete", "send", "place order"}),
)
POLICIES = {"browser": POLICY}


# Locating


def test_near_picks_one_of_several_alike_by_the_text_beside_it():
    lines = lines_for(
        [("Members", 20, 40), ("Add", 120, 40), ("Owners", 20, 200), ("Add", 120, 200)]
    )

    def at(**t: object) -> Hit | Miss:
        return locate(locator(t), lines, {}, {}, SCREEN)

    alike = at(text="Add")
    assert isinstance(alike, Miss) and "ambiguous" in alike.reason
    owners = at(text="Add", near="Owners")
    assert isinstance(owners, Hit) and owners.box[1] == 200 and "nearest 'Owners'" in owners.how
    members = at(text="Add", near="Members")
    assert isinstance(members, Hit) and members.box[1] == 40
    gone = at(text="Add", near="Guests")
    assert isinstance(gone, Miss) and "(near) is not on screen" in gone.reason
    with pytest.raises(ValueError, match="near takes text"):
        locator({"near": "Owners"})
    with pytest.raises(ValueError, match="not nth"):
        locator({"text": "Add", "near": "Owners", "nth": 2})


def test_a_field_is_found_by_its_label_beside_or_above_or_by_what_it_shows():
    lines = lines_for(
        [
            ("Name *", 20, 48),
            ("Search resources", 330, 48),
            ("Description", 20, 120),
            ("Region", 20, 300),
        ]
    )
    fields = [(120, 40, 180, 28), (320, 40, 220, 28), (20, 140, 300, 28)]
    right = field_for("Name", lines, fields)
    assert isinstance(right, Hit) and right.box == fields[0] and "right of" in right.how
    under = field_for("Description", lines, fields)
    assert isinstance(under, Hit) and under.box == fields[2] and "under" in under.how
    shows = field_for("Search resources", lines, fields)
    assert isinstance(shows, Hit) and shows.box == fields[1] and "showing" in shows.how
    lone = field_for("Region", lines, fields)
    assert isinstance(lone, Miss) and "no input field" in lone.reason
    missing = field_for("Owner", lines, fields)
    assert isinstance(missing, Miss) and "not on screen" in missing.reason


# The policy


def test_a_button_label_that_submits_is_told_from_a_sentence_that_mentions_one():
    assert POLICY.irreversible_label("Save") == "save"
    assert POLICY.irreversible_label("Save changes") == "save"
    assert POLICY.irreversible_label("Place order") == "place order"
    assert POLICY.irreversible_label("Saved views") is None
    assert POLICY.irreversible_label("Diagnose and solve problems") is None
    assert POLICY.irreversible_label("You can save the query below for later") is None
    parsed = Policy.parse({"irreversible_labels": ["Send", " Place  Order "]}, "app.x.policy")
    assert parsed.irreversible_labels == {"send", "place order"}
    with pytest.raises(ValueError, match="irreversible_labels"):
        Policy.parse({"irreversible_labels": "Send"}, "app.x.policy")


# browser.click


def page(*items: tuple[str, int, int]) -> Scripted:
    return Scripted({"browser": list(items)}, "browser")


def test_click_presses_the_text_and_says_what_it_clicked_and_that_the_page_changed():
    ex = page(("Overview", 20, 100), ("Logs", 20, 130), ("Run", 300, 60))
    r = Runner(ex, policies=POLICIES).run(JOBS["browser.click"], {"text": "Logs"})
    assert r.ok and ex.inputs == ["click 34,136"]
    assert r.fields["clicked"] == "Logs" and r.fields["changed"] is True


def test_click_on_one_of_several_alike_needs_near_or_nth_and_clicks_nothing_without():
    ex = page(("Run", 300, 60), ("Query 1", 300, 30), ("Run", 300, 260), ("Query 2", 300, 230))
    r = Runner(ex, policies=POLICIES).run(JOBS["browser.click"], {"text": "Run"})
    assert not r.ok and r.failed["code"] == "ambiguous" and ex.inputs == []  # type: ignore[index]
    r = Runner(ex, policies=POLICIES).run(JOBS["browser.click"], {"text": "Run", "near": "Query 2"})
    assert r.ok and ex.inputs == ["click 310,266"]
    r = Runner(ex, policies=POLICIES).run(JOBS["browser.click"], {"text": "Run", "nth": -1})
    assert r.ok and ex.inputs[-1] == "click 310,266"


def test_click_on_a_label_that_submits_is_refused_before_any_input_unless_allowed():
    ex = page(("Save", 300, 60), ("Discard", 360, 60))
    r = Runner(ex, policies=POLICIES).run(JOBS["browser.click"], {"text": "Save"})
    assert not r.ok and r.failed["code"] == "irreversible" and ex.inputs == []  # type: ignore[index]
    assert "allow='irreversible'" in r.failed["reason"]  # type: ignore[index]
    # A target that names no label itself is judged by the line it lands on.
    ex = page(("Save changes", 300, 60), ("Settings", 300, 30))
    r = Runner(ex, policies=POLICIES).run(
        JOBS["browser.click"], {"text": "changes", "near": "Settings"}
    )
    assert not r.ok and r.failed["code"] == "irreversible" and ex.inputs == []  # type: ignore[index]
    r = Runner(ex, allow="irreversible", policies=POLICIES).run(
        JOBS["browser.click"], {"text": "changes"}
    )
    assert r.ok and len(ex.inputs) == 1


@dataclass
class Still(Scripted):
    """A screen no click changes: the frame stays the same."""

    def click(self, x: int, y: int, button: str = "left", double: bool = False) -> None:
        self.inputs.append(f"click {x},{y}")


def test_a_click_that_changed_nothing_says_so():
    ex = Still({"browser": [("Refresh", 300, 60)]}, "browser")
    r = Runner(ex, policies=POLICIES).run(JOBS["browser.click"], {"text": "Refresh"})
    assert r.ok and r.fields["changed"] is False
    assert "nothing on screen changed" in r.fields["warning"]


def test_click_waits_for_the_text_the_caller_expects_after_it():
    @dataclass
    class Loads(Scripted):
        def click(self, x: int, y: int, button: str = "left", double: bool = False) -> None:
            super().click(x, y, button, double)
            self.screens["browser"] = [("Results", 20, 200), ("12 rows", 20, 230)]

    ex = Loads({"browser": [("Run", 300, 60)]}, "browser")
    r = Runner(ex, policies=POLICIES).run(JOBS["browser.click"], {"text": "Run", "expect": "rows"})
    assert r.ok
    ex = Loads({"browser": [("Run", 300, 60)]}, "browser")
    r = Runner(ex, policies=POLICIES).run(
        JOBS["browser.click"], {"text": "Run", "expect": "Finished"}
    )
    assert not r.ok and "'Finished' is not on screen" in r.failed["reason"]  # type: ignore[index]


def test_click_refuses_another_app_in_front():
    ex = Scripted({"terminal": [("Run", 300, 60)]}, "terminal")
    r = Runner(ex, policies=POLICIES).run(JOBS["browser.click"], {"text": "Run"})
    assert not r.ok and r.failed["code"] == "wrong_app" and ex.inputs == []  # type: ignore[index]


# browser.fill


FIELD: Box = (200, 100, 300, 30)


def drawn(size: tuple[int, int] = (640, 400), boxes: tuple[Box, ...] = (FIELD,)) -> Frame:
    img = Image.new("RGBA", size, (255, 255, 255, 255))
    d = ImageDraw.Draw(img)
    for x, y, w, h in boxes:
        d.rectangle((x, y, x + w - 1, y + h - 1), outline=(120, 120, 120, 255))
    return Frame(size[0], size[1], img.tobytes("raw", "BGRA"), 1, 0.0)


@dataclass
class Form(Scripted):
    """A page with one text field drawn at FIELD, labelled on its left; what is typed after
    a click on it shows in it (its last `width` characters), and a ctrl+a selects what it
    holds so the next key replaces it."""

    held: str = "old value"
    focused: bool = False
    selected: bool = False
    width: int = 40
    frame_: Frame = field(default_factory=drawn)
    lost: bool = False  # keys go elsewhere: the click missed the field

    def read(self) -> Snapshot:
        shown = self.held[-self.width :]
        items = [*self.screens.get(self.app, [])]
        if shown:
            items.append((shown, FIELD[0] + 6, FIELD[1] + 9))
        return replace(super().read(), lines=lines_for(items), frame=self.frame_)

    def click(self, x: int, y: int, button: str = "left", double: bool = False) -> None:
        super().click(x, y, button, double)
        fx, fy, fw, fh = FIELD
        self.focused = fx <= x < fx + fw and fy <= y < fy + fh

    def press(self, keys: str) -> None:
        super().press(keys)
        self.selected = keys == "ctrl+a" and self.focused

    def type(self, text: str) -> None:
        super().type(text)
        if not self.focused or self.lost:
            return
        self.held = text if self.selected else self.held + text
        self.selected = False


def test_fill_finds_the_field_by_its_label_replaces_its_text_and_reads_it_back():
    ex = Form({"browser": [("Display name", 100, 108)]}, "browser")
    r = Runner(ex, policies=POLICIES).run(
        JOBS["browser.fill"], {"field": "Display name", "text": "build agent seven"}
    )
    assert r.ok, r.failed
    assert ex.inputs == ["click 350,115", "press ctrl+a", "type build", "type  agent seven"]
    assert r.fields["shows"] == "build agent seven" and ex.held == "build agent seven"


def test_fill_of_a_long_text_in_a_narrow_field_is_checked_by_the_end_it_shows():
    ex = Form({"browser": [("Endpoint", 100, 108)]}, "browser", width=24)
    text = "relay.example.net:44445/health?probe=full"
    r = Runner(ex, policies=POLICIES).run(JOBS["browser.fill"], {"field": "Endpoint", "text": text})
    assert r.ok and r.fields["shows"] == text[-24:]


def test_fill_stops_after_the_first_characters_when_they_do_not_show_in_the_field():
    ex = Form({"browser": [("Display name", 100, 108)]}, "browser", lost=True)
    r = Runner(ex, policies=POLICIES).run(
        JOBS["browser.fill"], {"field": "Display name", "text": "build agent seven"}
    )
    assert not r.ok and r.failed["code"] == "not_landed"  # type: ignore[index]
    assert ex.inputs[-1] == "type build" and "nothing more was typed" in r.failed["reason"]  # type: ignore[index]


def test_fill_refuses_a_newline_and_a_label_with_no_field():
    ex = Form({"browser": [("Display name", 100, 108), ("Notes", 100, 300)]}, "browser")
    r = Runner(ex, policies=POLICIES).run(JOBS["browser.fill"], {"field": "Notes", "text": "a"})
    assert not r.ok and r.failed["code"] == "not_found" and ex.inputs == []  # type: ignore[index]
    r = Runner(ex, policies=POLICIES).run(
        JOBS["browser.fill"], {"field": "Display name", "text": "a\nb"}
    )
    assert not r.ok and r.failed["code"] == "irreversible" and ex.inputs == []  # type: ignore[index]


def test_what_a_field_shows_is_its_text_its_end_or_its_mask():
    assert _holds_text("build agent seven", "build agent seven")
    assert _holds_text("xample.net:44445/health", "relay.example.net:44445/health")
    assert _holds_text("••••••••", "hunter22")
    assert _holds_text("bulid agent seven", "build agent seven")  # a letter or two misread
    assert not _holds_text("old value", "build agent seven")
    assert not _holds_text("", "x")


# browser.read


def test_lines_new_on_a_screen_are_taken_once_and_what_stays_put_is_not_repeated():
    before = ["Overview", "Settings", "first", "second", "Show value"]
    now = ["Overview", "Settings", "second", "Show value", "Show value", "third"]
    assert _new_lines(before, now) == (["Show value", "third"], True)
    assert _new_lines(["a"], ["b"]) == (["b"], False)


@dataclass
class Long(Scripted):
    """A page longer than the screen, beside a menu that does not move: a scroll down by
    -5 shows the next rows, and nothing moves at the bottom."""

    rows: list[str] = field(default_factory=lambda: [f"row {i} of the report" for i in range(14)])
    top: int = 0
    shown: int = 6

    def read(self) -> Snapshot:
        menu = [("Overview", 10, 220), ("Settings", 10, 250)]
        body = [(t, 200, 220 + 30 * k) for k, t in enumerate(self.rows[self.top :][: self.shown])]
        self.screens["browser"] = menu + body
        return super().read()

    def scroll(self, x: int, y: int, ticks: int) -> None:
        super().scroll(x, y, ticks)
        moved = min(len(self.rows) - self.shown, self.top + 4) if ticks < 0 else self.top
        if moved != self.top:
            self.top = moved
            self.fid += 1


def test_read_scrolls_the_page_down_and_returns_each_line_once():
    ex = Long({}, "browser", regions={"browser": {"browser.page": (0, 200, 640, 200)}})
    r = Runner(ex, policies=POLICIES).run(JOBS["browser.read"], {"pages": 10})
    assert r.ok, r.failed
    rows = [f"row {i} of the report" for i in range(14)]
    assert r.lines["page"] == ["Overview", "Settings", *rows]
    assert "gaps" not in r.fields and "stopped" in r.fields
    ex = Long({}, "browser", regions={"browser": {"browser.page": (0, 200, 640, 200)}})
    r = Runner(ex, policies=POLICIES).run(JOBS["browser.read"], {"pages": 1})
    assert r.lines["page"][-1] == "row 9 of the report" and ex.inputs == ["scroll -5"]


# browser.table


GRID = [
    ("Name", 200, 220),
    ("Status", 330, 220),
    ("Count", 460, 220),
    ("alpha", 200, 250),
    ("ok", 330, 250),
    ("1840", 460, 250),
    ("beta", 200, 280),
    ("failed", 330, 280),
    ("27", 460, 280),
    ("gamma", 200, 310),
    ("ok", 330, 310),
    ("365", 460, 310),
]


@dataclass
class Grid(Scripted):
    """A page with a grid under a query; the second engine reads one cell otherwise."""

    second: dict[str, str] = field(default_factory=dict)
    asked: list[str] = field(default_factory=list)

    def read(self) -> Snapshot:
        return replace(super().read(), frame=drawn())

    def verify(self, frame: Frame, lines: list[Line], which: list[int]) -> dict[int, str]:
        self.asked += [lines[i].text for i in which]
        return {i: self.second.get(lines[i].text, lines[i].text) for i in which}


def test_table_reads_the_grid_as_header_and_rows_and_flags_cells_the_engines_disagree_on():
    query = [("Traces | where Level > 2 | take 50", 200, 205 - 60)]
    ex = Grid(
        {"browser": query + GRID},
        "browser",
        regions={"browser": {"browser.page": (0, 120, 640, 280)}},
        second={"1840": "1849"},
    )
    r = Runner(ex, policies=POLICIES).run(JOBS["browser.table"], {})
    assert r.ok, r.failed
    assert r.fields["table"] == {
        "header": ["Name", "Status", "Count"],
        "rows": [["alpha", "ok", "1840"], ["beta", "failed", "27"], ["gamma", "ok", "365"]],
    }
    assert r.fields["unsure"] == [{"row": 1, "col": "Count", "read": "1840", "second": "1849"}]
    assert "Name" not in ex.asked and "1840" in ex.asked  # only cells a misread would hide in


def test_table_starts_at_the_header_named_and_says_when_there_is_none():
    ex = Grid({"browser": GRID}, "browser", regions={"browser": {"browser.page": SCREEN}})
    r = Runner(ex, policies=POLICIES).run(JOBS["browser.table"], {"start": "Status"})
    assert r.ok and r.fields["table"]["rows"][1] == ["beta", "failed", "27"]
    r = Runner(ex, policies=POLICIES).run(JOBS["browser.table"], {"start": "Owner"})
    assert not r.ok and r.failed["code"] == "not_found"  # type: ignore[index]
    ex = Grid({"browser": [("just a sentence", 20, 220)]}, "browser")
    ex.regions = {"browser": {"browser.page": SCREEN}}
    r = Runner(ex, policies=POLICIES).run(JOBS["browser.table"], {})
    assert not r.ok and "no table" in r.failed["reason"]  # type: ignore[index]


def test_a_tables_cells_keep_the_lines_they_were_made_of():
    cells = list(enumerate(lines_for(GRID)))
    t = readers.largest_table(cells)
    assert t is not None and t.header == ("Name", "Status", "Count")
    assert t.cells[0] == ((3,), (4,), (5,)) and t.rows[2] == ("gamma", "ok", "365")


def test_a_label_in_a_column_of_labels_takes_the_field_on_its_row_not_one_under_it():
    lines = lines_for([("Endpoint *", 20, 48), ("Check", 30, 75)])
    fields = [(400, 40, 300, 28), (20, 70, 120, 28)]  # its field, and a button just under it
    hit = field_for("Endpoint", lines, fields)
    assert isinstance(hit, Hit) and hit.box == fields[0]


def test_an_empty_cell_in_a_column_of_numbers_is_unsure_never_filled_in():
    grid = [*GRID[:3], ("alpha", 200, 250), ("ok", 330, 250), ("beta", 200, 280)]
    grid += [("failed", 330, 280), ("27", 460, 280), ("gamma", 200, 310), ("ok", 330, 310)]
    grid += [("365", 460, 310)]
    ex = Grid({"browser": grid}, "browser", regions={"browser": {"browser.page": SCREEN}})
    r = Runner(ex, policies=POLICIES).run(JOBS["browser.table"], {})
    assert r.ok and r.fields["table"]["rows"][0] == ["alpha", "ok", ""]
    assert r.fields["unsure"] == [
        {"row": 1, "col": "Count", "read": "", "second": "empty in a column of numbers"}
    ]
