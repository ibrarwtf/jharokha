"""Actions as data: the definitions, locators and the runner on a scripted executor (fast, no
OCR), then the built-in actions on the simulated session with the real Windows OCR."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import datetime

import pytest

from jharokha.core import actions, listread, people
from jharokha.core import shell as sh
from jharokha.core.actions import ActionError, Runner, Snapshot
from jharokha.core.guard import Policy
from jharokha.core.locate import Hit, Miss, RegionInfo, inside, locate, locator, unwrapped
from jharokha.core.models import Box, Line

from .conftest import lines_for, render

SCREEN: Box = (0, 0, 640, 400)


# Definitions


def test_builtin_actions_parse():
    acts = actions.builtin()
    assert set(acts) == {
        "terminal.run",
        "terminal.switch",
        "teams.switch",
        "outlook.switch",
        "browser.switch",
        "terminal.setup",
        "terminal.result",
        "terminal.read_file",
        "terminal.write_file",
        "terminal.output",
        "terminal.edit_once",
        "teams.open_chat",
        "teams.messages",
        "teams.latest",
        "teams.new",
        "teams.draft",
        "teams.send",
        "outlook.unread",
        "outlook.open",
        "outlook.mails",
        "outlook.read",
        "browser.goto",
        "browser.click_sequence",
        "browser.click",
        "browser.fill",
        "browser.read",
        "browser.table",
    }
    assert acts["teams.draft"].newline is None
    assert acts["teams.draft"].steps[-1].params["newline"] == "shift+enter"
    d = actions.describe(acts["teams.draft"])
    assert d["args"]["chat"]["required"] and "people map" in d["args"]["chat"]["doc"]


@pytest.mark.parametrize(
    ("body", "error"),
    [
        ('[[action.x.a.step]]\ndo = "type"\ntext = "{who}"', "'{who}' is not an"),
        ('[[action.x.a.step]]\ndo = "jump"', "do must be one of"),
        ('[[action.x.a.step]]\ndo = "focus"\nnope = 1', "unknown key nope"),
        ('[[action.x.a.step]]\ndo = "click"\ntarget = { near = "x" }', "locator"),
        ('[[action.x.a.step]]\ndo = "type"\ntext = "a"\nrisk = "maybe"', "unknown key risk"),
        ('[action.x.a]\nsummary = "no steps"', "needs [["),
    ],
)
def test_definitions_are_checked_when_loaded(body: str, error: str):
    with pytest.raises(ActionError, match=error.replace("[", r"\[").replace("{", r"\{")):
        actions.parse("format = 1\n" + body)


def test_arguments_are_checked_and_filled_literally_into_a_regex():
    goto = actions.builtin()["browser.goto"]
    assert actions.check_args(goto, {"url": "status.example.net"}) == {"url": "status.example.net"}
    with pytest.raises(ActionError, match="does not match"):
        actions.check_args(goto, {"url": "Get-ChildItem"})
    with pytest.raises(ActionError, match="takes no argument x; it takes url"):
        actions.check_args(goto, {"url": "a.example.net", "x": 1})
    assert actions.fill({"regex": r"{f}\s+(\d+)", "text": "{f}"}, {"f": "a.b"}) == {
        "regex": r"a\.b\s+(\d+)",
        "text": "a.b",
    }
    assert actions.fill("{n}", {"n": 3}) == 3


def test_apps_toml_holds_local_actions_beside_app_definitions():
    text = (
        'format = 1\n[app.x]\nname = "X"\n[app.x.view.main]\n'
        '[action.x.hello]\nsummary = "Say hello"\n'
        '[[action.x.hello.step]]\ndo = "type"\ntext = "hello"\n'
    )
    acts = actions.load(text)
    assert acts["x.hello"].source == "local" and "teams.draft" in acts
    from jharokha.core import apps

    assert "x" in apps.catalog(apps.parse(text)).apps


def test_the_example_apps_toml_with_a_people_map_loads_as_actions():
    # 0.33.0 refused its own people map here, and the server did not start.
    from pathlib import Path

    text = (Path(__file__).parent.parent / "apps.example.toml").read_text(encoding="utf-8")
    assert "[people." in text and "[chats." in text
    assert "teams.draft" in actions.load(text)


def test_before_a_time_by_the_list_reader():
    now = datetime(2030, 10, 18, 9, 41)
    thread = lines_for([("Ana Silva  7:05", 10, 30), ("first", 10, 52), ("You  7:12", 10, 100)])
    its = listread.items(thread, (0, 0, 640, 400), "messages")
    assert listread.before(its, "7:05", now) and not listread.before(its, "7:04", now)
    assert [m.time for m in listread.since(its, "7:06", now)] == ["7:12"]
    assert listread.after(its, "7:11", now) and not listread.after(its, "7:12", now)
    assert [m.time for m in listread.upto(its, "7:11", now)] == ["7:05"]


def test_a_day_without_a_clock_keeps_all_of_its_messages():
    now = datetime(2030, 10, 19, 12, 0)
    thread = lines_for(
        [("Ana Silva  20/09 10:47", 10, 30), ("hi", 10, 52), ("Ana Silva  26/09 15:02", 10, 100)]
    )
    its = listread.items(thread, (0, 0, 640, 400), "messages")
    assert [m.time for m in listread.upto(its, "22/09", now)] == ["20/09 10:47"]
    assert listread.after(its, "22/09", now) and not listread.after(its, "26/09", now)
    # Scrolled back to a message during the day, the start of that day is not yet reached.
    assert not listread.before(its[1:], "26/09", now)
    assert listread.before(its, "21/09", now) and listread.before(its[1:], "26/09 15:02", now)


# Locators


def screen_lines():
    return lines_for(
        [
            ("Inbox 16", 20, 40),
            ("Drafts", 20, 70),
            ("To", 200, 40),
            ("Subject", 200, 80),
            ("Ana Silva", 400, 40),
            ("Run report 120", 400, 56),
            ("Ben Okoro", 400, 100),
            ("Invite 381", 400, 116),
        ]
    )


def test_locators_resolve_to_a_box_or_a_clear_miss():
    lines = screen_lines()
    regions = {"list": (390, 30, 240, 120), "folders": (10, 30, 150, 80)}
    spots = {"session.taskbar.teams": (300, 380)}

    def at(**t: object) -> Hit | Miss:
        return locate(locator(t), lines, regions, spots, SCREEN)

    hit = at(text="Drafts")
    assert isinstance(hit, Hit) and hit.center == (41, 76)
    assert isinstance(at(text="Inbox", region="list"), Miss)
    right = at(right_of="To")
    assert isinstance(right, Hit) and right.text == "Ana"
    below = at(below="To")
    assert isinstance(below, Hit) and below.text == "Subject"
    field_ = at(right_of="Subject")  # nothing to its right on its row: the empty field
    assert isinstance(field_, Hit) and field_.how.startswith("empty field")
    assert isinstance(at(spot="taskbar.teams"), Hit)
    second = at(region="list", nth=2)
    assert isinstance(second, Hit) and second.text == "Ben Okoro\nInvite 381"
    last = at(region="list", nth=-1)
    assert isinstance(last, Hit) and last.text == second.text
    centre = at(region="folders")
    assert isinstance(centre, Hit) and centre.center == (85, 70)
    miss = at(text="Archive")
    assert isinstance(miss, Miss) and "not on screen" in miss.reason and miss.candidates
    assert "regions now: list, folders" in at(region="reading").reason  # type: ignore[union-attr]
    with pytest.raises(ValueError, match="spot stands alone"):
        locator({"spot": "x", "text": "y"})


def test_a_brief_result_is_its_answer_and_a_failure_keeps_its_steps():
    r = actions.Result("x", fields={"n": 1}, steps=[actions.StepReport("1", "read", 5)])
    assert "steps_done" not in r.to_dict(brief=True) and "steps_done" in r.to_dict()
    r.ok = False
    assert r.to_dict(brief=True)["steps_done"] == [{"step": "1", "do": "read", "ms": 5}]


def test_the_nth_item_of_a_region_is_its_readers_item():
    thread = lines_for(
        [
            ("cut off at the top", 10, 0),
            ("Ana Silva  7:05", 10, 30),
            ("first", 10, 52),
            ("You  7:12", 10, 100),
            ("second", 10, 122),
            ("and more", 10, 144),
        ]
    )
    regions = {"thread": (0, 0, 640, 200)}
    info = {"thread": RegionInfo("list", "messages")}
    hit = locate(locator({"region": "thread", "nth": -1}), thread, regions, {}, SCREEN, info)
    assert isinstance(hit, Hit) and hit.text == "You\nsecond\nand more"
    hit = locate(locator({"region": "thread", "nth": 2}), thread, regions, {}, SCREEN, info)
    assert isinstance(hit, Hit) and hit.text == "Ana Silva\nfirst"


# The runner, on a scripted executor


@dataclass
class Scripted:
    """An executor over a fixed screen per app; input is recorded, and a click on a spot
    brings that app forward."""

    screens: dict[str, list[tuple[str, int, int]]]
    app: str
    regions: dict[str, dict[str, Box]] = field(default_factory=dict)
    spots: dict[str, tuple[int, int]] = field(default_factory=dict)
    inputs: list[str] = field(default_factory=list)
    answers: list[tuple[int, int] | None] = field(default_factory=list)  # waits after input
    t: float = 0.0
    fid: int = 0

    def read(self) -> Snapshot:
        return Snapshot(
            self.fid,
            (640, 400),
            lines_for(self.screens.get(self.app, [])),
            self.app,
            "chat" if self.app == "teams" else "main",
            None,
            self.regions.get(self.app, {}),
            self.spots,
        )

    def zoom(self, box: Box) -> list[Line]:
        return inside(self.read().lines, box)

    def reread(self, boxes: list[Box]) -> list[str]:
        return []

    def click(self, x: int, y: int, button: str = "left", double: bool = False) -> None:
        self.inputs.append(f"click {x},{y}")
        self.fid += 1
        for k, (sx, sy) in self.spots.items():
            if (sx, sy) == (x, y):
                self.app = k.rsplit(".", 1)[1]

    def type(self, text: str) -> None:
        assert "\n" not in text
        self.inputs.append(f"type {text}")
        self.fid += 1

    def press(self, keys: str) -> None:
        self.inputs.append(f"press {keys}")
        self.fid += 1

    def scroll(self, x: int, y: int, ticks: int) -> None:
        self.inputs.append(f"scroll {ticks}")

    def settle(self, box=None) -> None:  # noqa: ANN001
        pass

    def answer(self, point=None) -> None:  # noqa: ANN001
        self.answers.append(point)

    def wait(self, seconds: float) -> None:
        self.t += seconds

    def now(self) -> float:
        return self.t


def one(text: str, app: str = "chat") -> actions.Action:
    return next(iter(actions.parse(f"format = 1\n[action.{app}.a]\n{text}").values()))


def test_a_step_that_sends_is_refused_before_any_input_unless_allowed():
    a = one(
        '[[action.chat.a.step]]\ndo = "type"\ntext = "hi"\n'
        '[[action.chat.a.step]]\ndo = "press"\nkeys = "Return"'
    )
    ex = Scripted({"chat": [("Type a message", 10, 300)]}, "chat")
    policies = {"chat": Policy(irreversible_keys=frozenset({"enter"}))}
    r = Runner(ex, policies=policies).run(a, {})
    assert not r.ok and ex.inputs == [] and r.failed["code"] == "irreversible"  # type: ignore[index]
    assert r.failed["step"] == "2:press" and "Return is irreversible in chat" in r.failed["reason"]  # type: ignore[index]
    assert "allow='irreversible'" in r.failed["reason"]  # type: ignore[index]
    assert Runner(ex, allow="irreversible", policies=policies).run(a, {}).ok
    assert ex.inputs == ["type hi", "press Return"]
    # Without a policy naming the key, nothing is gated: a terminal command is just a step.
    ex = Scripted({"chat": [("Type a message", 10, 300)]}, "chat")
    assert Runner(ex).run(a, {}).ok and ex.inputs == ["type hi", "press Return"]


def test_click_type_and_press_steps_wait_for_the_screen_to_answer():
    a = one(
        '[[action.chat.a.step]]\ndo = "click"\ntarget = { text = "Type a message" }\n'
        '[[action.chat.a.step]]\ndo = "type"\ntext = "hi"\n'
        '[[action.chat.a.step]]\ndo = "press"\nkeys = "esc"'
    )
    ex = Scripted({"chat": [("Type a message", 10, 300)]}, "chat")
    assert Runner(ex).run(a, {}).ok
    assert ex.answers == [(59, 306), None, None]  # the click's point; keys anywhere


def test_typed_text_must_show_in_its_field_before_the_key_that_submits_it():
    a = one(
        'args.url = { type = "text" }\n'
        '[[action.chat.a.step]]\ndo = "type"\ntext = "{url}"\nshows = "bar"\ntimeout_s = 1\n'
        '[[action.chat.a.step]]\ndo = "press"\nkeys = "enter"'
    )
    bar = {"chat": {"bar": (0, 0, 640, 40)}}
    # The keys went nowhere: the bar still holds the address it had.
    ex = Scripted({"chat": [("https://old.example.net", 10, 10)]}, "chat", regions=bar)
    r = Runner(ex).run(a, {"url": "https://status.example.net/a"})
    assert not r.ok and r.failed["code"] == "not_landed"  # type: ignore[index]
    assert ex.inputs == ["type https://status.example.net/a"]
    # A bar too short for a long address shows its end, a letter of it misread.
    long = "https://status.example.net/" + "reports/" * 12 + "latest?view=table"
    ex = Scripted(
        {"chat": [("orts/reports/reports/1atest?view=table", 10, 10)]}, "chat", regions=bar
    )
    assert Runner(ex).run(a, {"url": long}).ok and ex.inputs[-1] == "press enter"


def test_focus_takes_the_app_the_taskbar_place_names_over_what_the_text_reads_as():
    """A click on the icon of the app in front minimises it: a terminal whose output reads
    as a web page, or a browser's empty new tab, is still the app its taskbar place says."""

    class Placed(Scripted):
        def read(self) -> Snapshot:
            return replace(super().read(), app="generic", known="chat")

    a = one('[[action.chat.a.step]]\ndo = "focus"\nswitch = true')
    ex = Placed({"generic": []}, "generic", spots={"taskbar.chat": (5, 5)})
    assert Runner(ex).run(a, {}).ok and ex.inputs == []


def test_a_newline_that_is_enter_makes_typing_send():
    a = one(
        'newline = "enter"\nargs.text = { type = "text" }\n'
        '[[action.chat.a.step]]\ndo = "type"\ntext = "{text}"'
    )
    ex = Scripted({"chat": []}, "chat")
    assert Runner(ex).run(a, {"text": "one line"}).ok
    r = Runner(ex).run(a, {"text": "line one\nline two"})
    assert not r.ok and r.failed["code"] == "irreversible"  # type: ignore[index]
    assert ex.inputs == ["type one line"]
    b = one('args.text = { type = "text" }\n[[action.chat.a.step]]\ndo = "type"\ntext = "{text}"')
    r = Runner(ex).run(b, {"text": "a\nb"})  # no newline policy: forbidden at run time
    assert not r.ok and "newline" in r.failed["reason"]  # type: ignore[index]


def test_dry_run_returns_the_plan_without_input():
    ex = Scripted({}, "teams")
    r = Runner(ex).run(actions.builtin()["teams.draft"], {"chat": "Ana", "text": "a\nb"}, True)
    assert r.ok and r.dry_run and ex.inputs == []
    assert [p["do"] for p in r.plan or []] == ["focus", "click", "type"]
    assert r.plan[2]["text"] == "a\nb" and r.plan[2]["newline"] == "shift+enter"  # type: ignore[index]
    seq = Runner(ex).run(
        actions.builtin()["browser.click_sequence"], {"buttons": ["A", "B"], "times": 2}, True
    )
    assert seq.plan[1]["steps"][0]["steps"][0]["target"] == {"text": "{button}"}  # type: ignore[index]


def test_terminal_run_brings_the_terminal_forward_and_never_prepares_a_tab_it_found():
    screens = {
        "browser": [("https://requests.example.net/queue", 140, 61)],
        "terminal": [("PS C:\\Users\\X>", 10, 10)],
    }
    run = actions.builtin()["terminal.run"]
    ex = Scripted(screens, "browser")
    r = Runner(ex).run(run, {"command": "Get-ChildItem"})
    assert not r.ok and ex.inputs == []
    assert r.failed["step"] == "1:focus"  # type: ignore[index]
    assert "taskbar.terminal" in r.failed["reason"]  # type: ignore[index]
    # Brought forward by its icon, on a tab not prepared: another shell, perhaps the user's.
    ex = Scripted(screens, "browser", spots={"session.taskbar.terminal": (90, 390)})
    r = Runner(ex).run(run, {"command": "Get-ChildItem"})
    assert ex.inputs == ["click 90,390"]
    assert not r.ok and r.failed["code"] == "not_prepared"  # type: ignore[index]
    assert "brought forward shows no JK<n> state prompt" in r.failed["reason"]  # type: ignore[index]


def test_steps_check_their_outcome_and_report_where_they_failed():
    teams = {"teams": {"teams.list": (0, 0, 200, 400), "teams.header": (200, 0, 440, 40)}}
    ex = Scripted(
        {"teams": [("Ana Silva", 10, 50), ("Ben Okoro", 10, 100)], "terminal": []},
        "terminal",
        regions=teams,
        spots={"session.taskbar.teams": (300, 390)},
    )
    r = Runner(ex).run(actions.builtin()["teams.open_chat"], {"name": "Ben Okoro"})
    # Switched by the spot and clicked the chat, but the header never showed its name.
    assert ex.inputs == ["click 300,390", "click 41,106"]
    assert not r.ok and r.failed["step"] == "2:click"  # type: ignore[index]
    assert "expected name='Ben Okoro'" in r.failed["reason"]  # type: ignore[index]
    assert [s.kind for s in r.steps] == ["focus"]
    r = Runner(ex).run(actions.builtin()["teams.open_chat"], {"name": "Cy Dube"})
    assert r.failed["candidates"]  # type: ignore[index]
    assert "'Cy Dube' is not on screen in list" in r.failed["reason"]  # type: ignore[index]


def test_extract_and_repeat():
    a = one(
        'args.words = { type = "list" }\n'
        '[[action.chat.a.step]]\ndo = "repeat"\neach = "words"\nas = "w"\n'
        '[[action.chat.a.step.step]]\ndo = "click"\ntarget = { text = "{w}" }\n'
        "[[action.chat.a.step]]\ndo = \"extract\"\nregex = 'Inbox\\s+(?P<unread>\\d+)'"
    )
    ex = Scripted({"chat": [("Inbox 16", 10, 10), ("Drafts", 10, 40)]}, "chat")
    r = Runner(ex).run(a, {"words": ["Drafts", "Inbox"]})
    assert r.ok and r.fields == {"unread": "16"} and len(ex.inputs) == 2
    assert [s.label for s in r.steps] == ["1.1.1", "1.2.1", "1", "2"]


def test_header_names_match_cut_short_and_beside_icon_glyphs():
    from jharokha.core.actions import name_on
    from jharokha.core.guard import WrongApp, check_front

    from .conftest import lines_for

    assert name_on(lines_for([("@ Ana Alder", 0, 0)]), "Ana Alder")
    assert name_on(lines_for([("Ana Ald…", 0, 0)]), "Ana Alder")
    assert not name_on(lines_for([("Ana Altman", 0, 0)]), "Ana Alder")
    # A group chat's count right after the cut, unspaced.
    assert name_on(lines_for([("Ana Ald...,+2 ('2 Chat Shared", 0, 0)]), "Ana Alder, +2")
    assert not name_on(lines_for([("Ana Alt...,+2", 0, 0)]), "Ana Alder, +2")
    # A group header cut to a first name, OCR reading the ellipsis as a dot and losing
    # the comma, an icon after it.
    assert name_on(lines_for([("Anabel.  +2 42", 0, 0)]), "Anabel Alder, +2")
    assert not name_on(lines_for([("Anabel...", 0, 0)]), "Anabel Alder and Ben Brook")
    assert not name_on(lines_for([("Anabel... ,", 0, 0)]), "Anabel Alder (Guest)")
    assert name_on([], "")
    check_front("generic", "generic", "screen", 0.55)  # holds at any confidence
    with pytest.raises(WrongApp):
        check_front("generic", "teams", "chat", 1.0)


def test_typed_text_whose_last_line_wraps_is_found_by_its_end():
    from jharokha.core.actions import Snapshot, _holds

    from .conftest import lines_for

    # A long draft's last line wraps over rows in the compose box, scrolled so
    # that its first row is gone.
    text = (
        "Hi Ben\nNext: ask Ana Alder for the build logs of the nightly run, and whether "
        "the retry rule counts timeouts, then plan the second test"
    )
    shown = lines_for(
        [
            ("Hi Ben", 400, 300),
            ("Ben Brook 09:12", 40, 304),
            ("ask Ana Alder for the build logs of the nightly run, and", 400, 330),
            ("whether the retry rule counts timeouts, then plan the", 400, 352),
            ("second test", 400, 374),
        ]
    )
    snap = Snapshot(1, (1000, 800), shown, "teams", "chat")
    assert _holds({"text": text}, snap, {}) == (True, "")
    assert not _holds({"text": "Hi Ben\nand close the ticket"}, snap, {})[0]


# The people map: an action's chat argument may be an id of it (core.people), synthetic here.
PEOPLE = people.parse(
    {
        "people": {"ana": {"names": ["Ana Alder"]}, "bo": {"names": ["Bo Lindqvist"]}},
        "chats": {"team": {"names": ["Ana Alder, +2"]}, "ana": {"person": "ana"}},
    }
)
CHAT_LIST = [
    ("Ana Alder", 10, 50),
    ("10:42", 160, 50),
    ("Running late", 10, 66),
    ("Ana Alder, +2", 10, 110),
    ("09:15", 160, 110),
    ("Ana: see you there", 10, 126),
    ("Bo Lindqvist", 10, 170),
    ("Mon", 160, 170),
    ("Thanks", 10, 186),
]
LIST_BOX = (0, 40, 200, 300)


def test_a_header_shows_a_chat_of_the_people_map_by_its_id():
    from jharokha.core.actions import name_on

    header = lines_for([("Ana Ald…, +2", 0, 0), ("Chat  Files", 120, 0)])
    assert name_on(header, "team", PEOPLE)
    # The group chat is not the 1:1 chat with the person it starts with.
    assert not name_on(header, "ana", PEOPLE)
    assert name_on(lines_for([("AA Ana Alder", 0, 0)]), "ana", PEOPLE)
    # Without the map an id is only text; a display name matches as it always did.
    assert not name_on(header, "team")
    assert name_on(header, "Ana Alder, +2")
    assert name_on(header, "Ana Alder, +2", PEOPLE)


def test_the_list_entry_clicked_is_the_one_whose_title_names_the_chat():
    lines = lines_for(CHAT_LIST)
    regions = {"list": LIST_BOX}
    info = {"list": RegionInfo("list", "entries")}

    def at(name: str, pm: people.People | None = PEOPLE) -> Hit | Miss:
        loc = locator({"name": name, "region": "list"})
        return locate(loc, lines, regions, {}, SCREEN, info, pm)

    team = at("team")
    assert isinstance(team, Hit) and team.text.startswith("Ana Alder, +2")
    assert team.box[1] == 110
    # A preview quoting the person is not their chat's entry.
    ana = at("ana")
    assert isinstance(ana, Hit) and ana.box[1] == 50
    bo = at("bo")
    assert isinstance(bo, Hit) and bo.box[1] == 170
    miss = at("cy")  # no such id: text, and not on screen
    assert isinstance(miss, Miss) and "no entry in list is named 'cy'" in miss.reason
    # Without a map, a display name is found as text is.
    shown = at("Bo Lindqvist", None)
    assert isinstance(shown, Hit) and shown.box[1] == 170
    assert isinstance(at("team", None), Miss)
    # A name as agents give it: a first name, a word of the title, a cut title; never a
    # preview row, and a tie or nothing is refused with the entries to pick from.
    assert at("Bo", None).box[1] == 170  # type: ignore[union-attr]
    assert at("lindqvist", None).box[1] == 170  # type: ignore[union-attr]
    # A first name is the person's chat, not a group whose title lists them.
    assert at("Ana", None).box[1] == 50  # type: ignore[union-attr]
    assert isinstance(at("Ana Alder, +3", None), Miss)
    nobody = at("Cy North", None)
    assert isinstance(nobody, Miss) and "Bo Lindqvist" in nobody.candidates
    with pytest.raises(ValueError, match="locator name takes"):
        locator({"name": "team", "text": "Ana"})


@dataclass
class Opens(Scripted):
    """A Teams screen whose header shows the chat a click in the list opened."""

    opened: str = ""

    def read(self) -> Snapshot:
        snap = super().read()
        info = {"teams.list": RegionInfo("list", "entries")}
        return replace(snap, lines=snap.lines + lines_for([(self.opened, 220, 10)]), info=info)

    def click(self, x: int, y: int, button: str = "left", double: bool = False) -> None:
        super().click(x, y, button, double)
        self.opened = {50: "Ana Alder", 110: "Ana Ald…, +2", 170: "Bo Lindqvist"}.get(
            next(r for r in (50, 110, 170) if r <= y < r + 12), ""
        )


def test_the_teams_actions_open_a_chat_by_its_id_in_the_people_map():
    regions = {"teams": {"teams.list": LIST_BOX, "teams.header": (210, 0, 430, 32)}}
    ex = Opens({"teams": CHAT_LIST}, "teams", regions=regions, opened="Bo Lindqvist")
    r = Runner(ex, people=PEOPLE).run(actions.builtin()["teams.open_chat"], {"name": "team"})
    assert r.ok, r.failed
    assert len(ex.inputs) == 1 and 110 <= int(ex.inputs[0].rsplit(",", 1)[1]) < 122
    assert ex.opened == "Ana Ald…, +2"
    # Open already: the header shows it, so nothing is clicked again.
    r = Runner(ex, people=PEOPLE).run(actions.builtin()["teams.open_chat"], {"name": "team"})
    assert r.ok and len(ex.inputs) == 1 and "skipped" in r.steps[-1].note
    # Without the map the id is only text, which no entry shows.
    ex.opened = "Bo Lindqvist"
    r = Runner(ex).run(actions.builtin()["teams.open_chat"], {"name": "team"})
    assert not r.ok and "no entry in list is named 'team'" in r.failed["reason"]  # type: ignore[index]
    assert len(ex.inputs) == 1
    # A display name still opens its chat without one.
    r = Runner(ex).run(actions.builtin()["teams.open_chat"], {"name": "Ana Alder, +2"})
    assert r.ok and ex.opened == "Ana Ald…, +2" and len(ex.inputs) == 2


def test_a_chat_name_matches_without_its_accents_and_never_a_group_that_lists_it():
    from jharokha.core.actions import name_on

    assert name_on(lines_for([("Zoë Quist", 0, 0)]), "Zoe")
    assert name_on(lines_for([("Zoe Quist", 0, 0)]), "Zoë Quist")
    assert name_on(lines_for([("Zoë Qui…", 0, 0)]), "Zoe Quist")
    # A person's chat is not a group whose header or title lists them.
    for group in ("Bo Lindqvist, +2", "Bo Lindq…, +2", "Bo Lindq… ,", "Bo Lindqvist and Cy North"):
        assert not name_on(lines_for([(group, 0, 0)]), "Bo Lindqvist"), group
        assert not name_on(lines_for([(group, 0, 0)]), "bo", PEOPLE), group
    # Nor a group the person's chat, nor a group showing as many names with another count.
    assert not name_on(lines_for([("Ana Ald…", 0, 0)]), "Ana Alder, +2")
    assert not name_on(lines_for([("Ana Ald…, +3", 0, 0)]), "Ana Alder, +2")
    # A header cut shorter than the list entry shows the names it keeps, in order, and
    # counts the rest its own way.
    assert name_on(lines_for([("Ana Ald…, +2", 0, 0)]), "Ana Alder and Ben Brook")
    assert name_on(lines_for([("Ana Ald… , +4", 0, 0)]), "Ana Alder, Ben Brook, +3")
    assert name_on(lines_for([("Ana Alder, Ben Br…, +3", 0, 0)]), "Ana Alder, Ben Brook, +3")
    assert not name_on(lines_for([("Ana Alder, Cy Nor…, +3", 0, 0)]), "Ana Alder, Ben Brook, +3")
    assert not name_on(lines_for([("Ben Bro…, +2", 0, 0)]), "Ana Alder and Ben Brook")
    bo = people.parse({"people": {"bo": {"names": ["Bo Lindqvist"]}}})
    assert bo.chat_in("Bo Lindqvist, Cy North, +4") == ""


@dataclass
class Shows(Scripted):
    """A Teams screen whose header shows the chat of the list row clicked, by its top."""

    opened: str = ""
    rows: dict[int, str] = field(default_factory=dict)

    def read(self) -> Snapshot:
        snap = super().read()
        info = {"teams.list": RegionInfo("list", "entries")}
        return replace(snap, lines=snap.lines + lines_for([(self.opened, 220, 10)]), info=info)

    def click(self, x: int, y: int, button: str = "left", double: bool = False) -> None:
        super().click(x, y, button, double)
        self.opened = next((h for top, h in self.rows.items() if top <= y < top + 12), "")


def test_a_chat_that_is_not_on_screen_fails_with_the_candidates_and_reads_nothing():
    regions = {"teams": {"teams.list": LIST_BOX, "teams.header": (210, 0, 430, 32)}}
    shown = [("Bo Lindqvist, Cy North", 10, 50), ("10:42", 160, 50), ("Cy: done", 10, 66)]
    shown += [("Zoë Quist", 10, 110), ("09:15", 160, 110), ("Thanks", 10, 126)]
    heads = {50: "Bo Lindqvist, +2", 110: "Zoë Quist"}
    latest = actions.builtin()["teams.latest"]
    for chat, pm in (("Bo Lindqvist", None), ("bo", PEOPLE)):
        # The group open now and in the list names the person, but is not their chat.
        ex = Shows({"teams": shown}, "teams", regions=regions, opened=heads[50], rows=heads)
        r = Runner(ex, people=pm).run(latest, {"chat": chat})
        assert not r.ok and r.failed and r.failed["code"] == "not_found", (chat, r.failed)
        assert "Bo Lindqvist, Cy North" in r.failed["candidates"][0] and not ex.inputs
        assert not r.items
    # The header shows the name accented as the list does.
    ex = Shows({"teams": shown}, "teams", regions=regions, opened=heads[50], rows=heads)
    r = Runner(ex).run(actions.builtin()["teams.open_chat"], {"name": "Zoe"})
    assert r.ok and ex.opened == "Zoë Quist", r.failed


def test_a_short_line_is_typed_and_a_long_one_pasted_else_typed():
    from jharokha.core.screen import ScreenError

    class Pasting(Scripted):
        fail: bool = False

        def paste(self, text: str) -> None:
            if self.fail:
                raise ScreenError("paste_failed", "nothing came")
            self.inputs.append(f"paste {text}")

    def send(line: str, fail: bool = False) -> tuple[list[str], str]:
        ex = Pasting({"terminal": [(r"PS C:\>", 10, 10)]}, "terminal")
        ex.fail = fail
        r = Runner(ex, "irreversible")
        r.action = actions.builtin()["terminal.run"]
        r.res = actions.Result("terminal.run")
        return ex.inputs, r._put_line(line)

    long = "Get-ChildItem C:/Windows | Select-Object -First 3 Name, Length, LastWriteTime | ft" * 3
    assert send("Get-Date") == (["type Get-Date"], "typed")
    assert send(long) == ([f"paste {long}"], "pasted")
    assert send(long, fail=True) == (
        ["press escape", f"type {long}"],
        "typed: nothing came",
    )


def test_a_row_the_terminal_wrapped_is_joined_to_the_next():
    def row(text: str, y: int, right: int) -> Line:
        return Line(text, (10, y, right - 10, 16))

    lines = [
        row("a long line the terminal cut at the ed", 10, 1180),
        row("ge of the pane", 30, 200),
        row("short", 50, 100),
        row("ends near the edge but not the furthest", 70, 1160),
        row("next", 90, 80),
    ]
    assert unwrapped(lines, 1200) == [
        "a long line the terminal cut at the edge of the pane",
        "short",
        "ends near the edge but not the furthest",
        "next",
    ]


# terminal.run on a scripted shell

ALPHABET = ("".join(chr(c) for c in range(33, 80)), "".join(chr(c) for c in range(80, 127)))
_WRAPPED = re.compile(r"\. \{ (.*) \} 2>&1 \| Out-String -Stream \| jk(?: (\d+))?")
_PAGE = re.compile(r"\$__jk\.GetRange\((\d+), (\d+)\) \| jk (\d+) -p")
_FROM = re.compile(
    r'"total=\$\(\$__jk\.Count\)"; \$__jk \| Select-Object -Skip (\d+) -First (\d+) \| jk (\d+) -p'
)


class Shell(Scripted):
    """A PowerShell in a 10-row view, prepared as core.shell prepares one (the state prompt,
    the `jk` filter and its variable), scripted: a typed line shows on the input row
    (unless dropped), Enter runs it (cls clears the rows above), a wrapped command prints
    its output numbered, a page shows part of it again, and the next state prompt follows
    unless the command never finishes; the wheel moves the view a row a notch."""

    height = 10  # rows the view shows

    def __init__(
        self, output: list[str], drop: int = 0, finish: bool = True, prepared: bool = True
    ) -> None:
        super().__init__({}, "terminal", regions={"terminal": dict(SCREEN_REGIONS)})
        self.output, self.drop, self.finish = output, drop, finish
        self.n = 1 if prepared else 0  # the prompt counter; 0 before the tab is prepared
        self.ok, self.code = True, 0
        self.rows: list[str] = []
        self.typed = ""
        self.view = 0  # rows scrolled up from the bottom
        self.running = False
        self.kept: list[str] = []  # $__jk
        self.ran: list[str] = []  # the bare commands, in order
        self.held: list[str | None] = []  # the clipboard: held, then None when put back

    def _prompt(self) -> list[str]:
        if not self.n:
            return [r"PS C:\> " + self.typed]
        return [f"JK{self.n} 2030-10-23 10:00:00 {self.ok} {self.code} ..\\a\\b", "> " + self.typed]

    def _all(self) -> list[str]:
        return self.rows + ([] if self.running else self._prompt())

    def read(self) -> Snapshot:
        # 80 columns: a longer row wraps, as a terminal's does.
        rows = [t[i : i + 80] or t for t in self._all() for i in range(0, max(1, len(t)), 80)]
        end = len(rows) - self.view
        shown = rows[max(0, end - self.height) : end]
        pitch = 380 // self.height
        lines = lines_for([(t, 10, 10 + pitch * i) for i, t in enumerate(shown) if t])
        return Snapshot(self.fid, (640, 400), lines, "terminal", "shell", None, SCREEN_REGIONS)

    def type(self, text: str) -> None:
        super().type(text)
        if self.drop:
            self.drop -= 1
        else:
            self.typed = text

    def clipboard(self, text: str) -> Callable[[], None]:
        self.held.append(text)
        return lambda: self.held.append(None)

    def command(self, cmd: str) -> list[str]:
        """What a bare command prints: the scripted output, whatever the command."""
        self.ran.append(cmd)
        return self.output

    def press(self, keys: str) -> None:
        super().press(keys)
        if keys == "escape":
            self.typed = ""
        elif keys == "enter":
            line, self.typed = self.typed, ""
            if line.startswith("cls; "):
                self.rows, line = [], line[5:]
            else:
                self.rows += self._prompt()[:-1] + [self._prompt()[-1] + line]
            if line.startswith("function prompt"):
                self.n = 0
                self.rows = list(ALPHABET)
            elif line == "-join [char[]](33..79); -join [char[]](80..126)":
                self.rows += ALPHABET
            elif m := _WRAPPED.fullmatch(line):
                base = int(m[2] or 0)
                self.kept = self.command(m[1])
                self.rows += [f"{base + i + 1:4d} {t}" for i, t in enumerate(self.kept)]
            elif m := _PAGE.fullmatch(line):
                a, c, b = (int(x) for x in m.groups())
                self.rows += [f"{b + i + 1:4d} {t}" for i, t in enumerate(self.kept[a : a + c])]
            elif m := _FROM.fullmatch(line):
                a, c, b = (int(x) for x in m.groups())
                self.rows += [f"total={len(self.kept)}"]
                self.rows += [f"{b + i + 1:4d} {t}" for i, t in enumerate(self.kept[a : a + c])]
            else:
                self.rows += [f"? {line}"]
            if self.finish:
                self.n += 1
            else:
                self.running = True

    def scroll(self, x: int, y: int, ticks: int) -> None:
        super().scroll(x, y, ticks)
        self.view = max(0, min(self.view + ticks, len(self._all()) - self.height))
        self.view = max(0, self.view)


SCREEN_REGIONS: dict[str, Box] = {"terminal.body": SCREEN}


def run(ex: Shell, **args: object) -> actions.Result:
    return Runner(ex).run(actions.builtin()["terminal.run"], {"command": "Get-Thing", **args})


def test_a_run_that_timed_out_is_finished_by_terminal_result():
    ex = Shell(["one", "two"], finish=False)
    r = run(ex, timeout_s=5)
    assert not r.ok and r.fields["finished"] is False
    assert "terminal.result" in r.failed["reason"]  # type: ignore[index]
    result = actions.builtin()["terminal.result"]
    r = Runner(ex).run(result, {"timeout_s": 5})
    assert not r.ok and r.fields["finished"] is False  # still running: call it again
    ex.running, ex.n = False, ex.n + 1  # the command ends
    r = Runner(ex).run(result, {})
    assert r.ok and r.output == ["one", "two"] and r.exit_code == 0
    assert r.fields["prompt"] == 1
    sent = len(ex.inputs)
    r = Runner(ex).run(result, {})  # ended already: at once, nothing sent
    assert r.ok and r.output == ["one", "two"] and len(ex.inputs) == sent


def test_a_command_is_wrapped_numbered_and_read_up_to_the_next_prompt():
    ex = Shell(["one", "two"])
    r = run(ex)
    assert r.ok and r.output == ["one", "two"] and r.exit_code == 0 and r.fields["ok"] is True
    assert r.fields["lines"] == 2 and r.fields["cwd"] == "..\\a\\b"
    assert ex.inputs == ["type cls; . { Get-Thing } 2>&1 | Out-String -Stream | jk", "press enter"]
    assert ex.ran == ["Get-Thing"] and not any("scroll" in i for i in ex.inputs)


def test_status_and_exit_code_come_from_the_prompt():
    ex = Shell(["Exception: x"])
    ex.ok, ex.code = False, 3
    r = run(ex)
    assert r.ok and r.output == ["Exception: x"] and r.exit_code == 3 and r.fields["ok"] is False


def test_a_reply_longer_than_the_screen_is_paged_back_from_the_shell():
    ex = Shell([f"row {i}" for i in range(25)])
    r = run(ex)
    assert r.ok and r.output == [f"row {i}" for i in range(25)] and r.fields["lines"] == 25
    pages = [i for i in ex.inputs if "GetRange" in i]
    assert pages[0] == "type cls; $__jk.GetRange(11, 6) | jk 11 -p" and len(pages) == 3
    assert r.fields["pages"] == 4 and not any("scroll" in i for i in ex.inputs)


def test_paging_that_fails_after_the_command_ran_keeps_its_result():
    """A run whose start scrolled off and cannot be paged back (no empty prompt to type the
    page into) must not fail with "Nothing was sent", since the command ran: a caller would
    run it twice."""

    class Breaks(Shell):
        left: int | None = None

        def read(self) -> Snapshot:
            if self.left is not None:
                if self.left == 0:
                    self.typed = "x"  # the input no longer reads empty
                else:
                    self.left -= 1
            return super().read()

        def press(self, keys: str) -> None:
            super().press(keys)
            if keys == "enter" and self.ran and self.left is None:
                self.left = 2  # the reply's look and the page's measure, then no prompt

    ex = Breaks([f"row {i}" for i in range(25)])
    r = run(ex)
    assert r.ok and r.exit_code == 0 and r.output and r.output[-1] == "row 24"
    assert r.fields["missing_lines"][0] == 1 and "the command itself ran" in r.fields["warning"]
    assert "nothing was sent" not in r.fields["warning"].lower()
    assert ex.ran == ["Get-Thing"]  # run once


def test_a_long_command_behind_another_app_times_out_without_wrong_app():
    """A switch to the browser during a long command must not fail it wrong_app, since it
    was typed and is running."""

    class Left(Shell):
        def read(self) -> Snapshot:
            snap = super().read()
            return replace(snap, app="browser", view="page") if self.running else snap

    ex = Left(["working"], finish=False)
    r = run(ex, timeout_s=2)
    reason = r.failed["reason"]  # type: ignore[index]
    assert not r.ok and "browser is in front now" in reason and "wrong_app" not in str(r.failed)
    assert r.fields["finished"] is False and not any("scroll" in i for i in ex.inputs)


def test_a_timeout_returns_what_was_printed_so_far():
    ex = Shell(["working", "still working"], finish=False)
    r = run(ex, timeout_s=2)
    assert not r.ok and "within 2 s" in r.failed["reason"]  # type: ignore[index]
    assert r.output == ["working", "still working"] and r.fields["finished"] is False
    assert "scroll -300" in ex.inputs  # once to the bottom, in case the view was scrolled up
    bad = run(Shell([]), timeout_s=301)
    assert not bad.ok and bad.failed["code"] == "bad_argument"  # type: ignore[index]


def test_a_line_that_does_not_show_is_sent_again_then_cleared_and_not_run():
    ex = Shell(["x"], drop=2)
    r = run(ex)
    assert not r.ok and "where the sent line should be" in r.failed["reason"]  # type: ignore[index]
    assert "press enter" not in ex.inputs and ex.inputs[-1] == "press escape"
    ex = Shell(["x"], drop=1)
    r = run(ex)
    assert r.ok and r.output == ["x"] and r.fields["input"] == "typed; typed again"


def test_a_line_half_in_is_waited_for_not_run():
    class Slow(Shell):
        """The line shows in three parts, a look apart each."""

        def type(self, text: str) -> None:
            Scripted.type(self, text)
            self.parts = [text[: len(text) // 3], text[: 2 * len(text) // 3], text]

        def read(self) -> Snapshot:
            if getattr(self, "parts", None):
                self.typed = self.parts.pop(0)
            return super().read()

    ex = Slow(["done"])
    r = run(ex)
    assert r.ok and r.output == ["done"] and r.fields["input"] == "typed"
    assert ex.inputs.count("press escape") == 0


def test_text_already_in_the_input_refuses_the_run():
    ex = Shell(["x"])
    ex.typed = "gc Dockerfile"
    r = run(ex)
    assert not r.ok and "someone typed into it" in r.failed["reason"]  # type: ignore[index]
    assert ex.inputs == []


def test_a_shell_without_an_empty_prompt_is_not_typed_into():
    ex = Shell(["x"])
    ex.rows = [*ex._prompt()[:-1], "> Start-Sleep 99", "working"]
    ex.running = True  # a command running: no prompt at the bottom
    r = run(ex, timeout_s=2)
    assert not r.ok and "no empty prompt" in r.failed["reason"]  # type: ignore[index]
    assert [i for i in ex.inputs if i.startswith("type")] == []
    assert "scroll -300" in ex.inputs  # brought down once, in case it was scrolled up


def test_a_tab_is_prepared_only_by_an_explicit_setup():
    """A run that finds no state prompt must not prepare the tab in front by itself: it may
    be another program's, such as an agent's, and the setup line would go into its input."""
    ex = Shell(["out"], prepared=False)
    for name, args in (
        ("terminal.run", {"command": "Get-Thing"}),
        ("terminal.read_file", {"path": "a.txt"}),
        ("terminal.output", {}),
        ("terminal.edit_once", {"path": "a.txt", "old": "a", "new": "b"}),
    ):
        r = Runner(ex).run(actions.builtin()[name], args)
        assert not r.ok and r.failed["code"] == "not_prepared", name  # type: ignore[index]
        assert r.failed["reason"].startswith("nothing was sent")  # type: ignore[index]
    w = Runner(ex).run(actions.builtin()["terminal.write_file"], {"path": "a", "text": "t"})
    assert not w.ok and w.failed["code"] == "not_prepared"  # type: ignore[index]
    assert ex.inputs == [] and ex.held == []
    r = Runner(ex).run(actions.builtin()["terminal.setup"], {})
    assert r.ok and r.fields["prepared"] is True
    assert ex.inputs[0].startswith("type function prompt") and ex.inputs[1] == "press enter"
    assert "warning" in r.fields  # no glyph learner in this executor
    r = run(ex)
    assert r.ok and r.output == ["out"] and not any("function prompt" in i for i in ex.inputs[2:])


# What Claude Code's TUI shows in a terminal tab (generic text of its own UI).
TUI = [
    "Ran 3 shell commands",
    "* Crunched for 1m 10s · done 15:54",
    "❯",
    "auto mode on (shift+tab to cycle) · ← 2 agents",
]


def test_a_tab_running_claude_code_is_no_shell_for_any_terminal_action():
    for cue in TUI[1:]:
        assert sh.not_a_shell(["PS C:\\> claude", cue]) is not None, cue
    # Output above an idle state prompt may say anything.
    rows = ["   1 auto mode on (shift+tab to cycle)", "JK3 2030-11-05 15:59:00 True 0 C:\\x", "> "]
    assert sh.not_a_shell(rows) is None and sh.idle(rows) is not None
    for prepared in (False, True):
        ex = Shell(["out"], prepared=prepared)
        ex.rows, ex.running = list(TUI), True
        for name, args in (
            ("terminal.run", {"command": "Get-Thing"}),
            ("terminal.setup", {}),
            ("terminal.read_file", {"path": "a.txt"}),
        ):
            r = Runner(ex).run(actions.builtin()[name], args)
            assert not r.ok and r.failed["code"] == "not_a_shell", name  # type: ignore[index]
        assert ex.inputs == []  # nothing typed, not even a scroll to the bottom
    ex = Shell([], prepared=False)
    ex.rows, ex.running = ["Running tests...", "   collected 300 items"], True
    r = Runner(ex).run(actions.builtin()["terminal.setup"], {})
    assert not r.ok and r.failed["code"] == "no_prompt" and ex.inputs == []  # type: ignore[index]


def test_setup_in_a_tab_just_opened_waits_for_its_prompt_under_the_banner():
    """A new tab draws PowerShell's banner a moment before its prompt: setup waits for the
    prompt rather than refusing no_prompt, and sends nothing before it shows."""

    class Opening(Shell):
        looks = 0

        def read(self) -> Snapshot:
            self.looks += 1
            self.running = self.looks < 4
            if self.running:
                assert self.inputs == []
            return super().read()

    ex = Opening([], prepared=False)
    ex.rows = ["PowerShell 7.9.1"]
    r = Runner(ex).run(actions.builtin()["terminal.setup"], {})
    assert r.ok and r.fields["prepared"] is True and ex.looks >= 4
    assert ex.inputs[0].startswith("type function prompt")


def test_setup_prepares_again_and_learns_the_font():
    class Learning(Shell):
        known = 0

        def glyphs(self) -> int:
            return self.known

        def learn_glyphs(self) -> int:
            self.known = 94
            return 94

    ex = Learning([])
    r = Runner(ex).run(actions.builtin()["terminal.setup"], {})
    assert r.ok and r.fields["glyphs"] == 94 and ex.n == 1
    assert ex.inputs[0].startswith("type function prompt") and "warning" not in r.fields


def test_the_font_is_learned_before_the_first_command_in_a_prepared_tab():
    class Unlearned(Shell):
        known = 0

        def glyphs(self) -> int:
            return self.known

        def learn_glyphs(self) -> int:
            self.known = 94
            return 94

    ex = Unlearned(["out"])
    r = run(ex)
    assert r.ok and r.output == ["out"] and r.fields["glyphs"] == 94
    # The whole setup, sent unchecked: its echo cannot be read before the font is known.
    assert ex.inputs[0] == f"type {sh.SETUP}"
    assert ex.inputs.count("press enter") == 2
    r = run(ex)
    assert ex.inputs.count("press enter") == 3  # learned once


def test_read_file_numbers_from_the_first_line_asked_for():
    ex = Shell(["five", "six", "seven"])
    a = actions.builtin()["terminal.read_file"]
    r = Runner(ex).run(a, {"path": "a.txt", "from": 5, "count": 3})
    assert r.ok and r.output == ["five", "six", "seven"] and r.fields["lines"] == 7
    assert ex.ran == ["Get-Content -LiteralPath 'a.txt' | Select-Object -Skip (5-1) -First 3"]
    assert ex.inputs[0].endswith("| jk 4")
    bad = Runner(ex).run(a, {"path": "it's.txt"})
    assert not bad.ok and bad.failed["code"] == "bad_argument"  # type: ignore[index]


def test_write_file_holds_the_clipboard_types_one_command_and_checks_the_hash():
    text = "line one\nline two with 'quotes'\n"

    class Writing(Shell):
        def command(self, cmd: str) -> list[str]:
            self.ran.append(cmd)
            assert self.held and self.held[-1] == text  # read while the clipboard holds it
            return [hashlib.sha256(text.encode()).hexdigest().upper()]

    ex = Writing([])
    a = actions.builtin()["terminal.write_file"]
    r = Runner(ex).run(a, {"path": "C:\\t\\out.txt", "text": text})
    assert r.ok and r.fields["hash_check"] == "exact" and r.fields["size"] == len(text)
    assert ex.ran == [sh.write_file("C:\\t\\out.txt")]
    assert ex.held == [text, None] and not any(i.startswith("paste") for i in ex.inputs)
    assert not any(text.split("\n")[0] in i for i in ex.inputs)  # nothing of it typed

    ex = Shell(["0" * 64])
    r = Runner(ex).run(a, {"path": "out.txt", "text": text})
    assert not r.ok and "SHA-256" in r.failed["reason"] and ex.held == [text, None]  # type: ignore[index]
    assert r.fields["hash_check"] == "mismatch"
    # a folder that does not exist is said so, not taken for a clipboard that went wrong
    ex = Shell(["nofolder"])
    r = Runner(ex).run(a, {"path": "C:\\t\\new\\out.txt", "text": text})
    assert not r.ok and r.failed and r.failed["code"] == "path_not_found"
    assert "'C:\\\\t\\\\new'" in r.failed["reason"] and ex.held == [text, None]


def test_a_scroll_back_doubles_its_stride_and_a_run_ends_scrolled_down():
    a = one(
        '[[action.chat.a.step]]\ndo = "scroll"\nregion = "thread"\nticks = 7\n'
        'max_ticks = 50\nmax = 5\nuntil = { text = "never" }'
    )

    class Moving(Scripted):
        def read(self) -> Snapshot:
            self.fid += 1  # a list that keeps moving
            snap = super().read()
            return Snapshot(
                snap.frame_id,
                snap.size,
                lines_for([(f"m{self.fid}", 10, 10)]),
                "chat",
                "main",
                None,
                {"chat.thread": SCREEN},
            )

    ex = Moving({}, "chat")
    r = Runner(ex).run(a, {})
    scrolls = [i for i in ex.inputs if i.startswith("scroll")]
    assert scrolls == [
        "scroll 7",
        "scroll 14",
        "scroll 28",
        "scroll 50",
        "scroll 50",
        "scroll -298",
    ]
    assert not r.ok and "scrolled back down" in r.failed["reason"]  # type: ignore[index]

    class Dimming(Moving):
        """The app still reads as itself, but under the guard's 0.6 once scrolled up; it must
        not be left scrolled up."""

        def read(self) -> Snapshot:
            snap = super().read()
            up = len([i for i in self.inputs if i.startswith("scroll")]) >= 2
            return replace(snap, confidence=0.59 if up else 0.9)

        def settle(self, box=None) -> None:  # noqa: ANN001
            self.t += 0.5

    ex = Dimming({}, "chat")
    r = Runner(ex).run(a, {})
    assert ex.inputs[-1].startswith("scroll -")
    assert "scrolled back down" in r.failed["reason"]  # type: ignore[index]


def test_a_scroll_back_that_reaches_the_start_ends_there_with_a_warning():
    """When every message of a new chat is newer than `from`, scrolling up stops at its
    start; after a wait for history to load, that is the start, not a failure."""
    a = one(
        '[[action.chat.a.step]]\ndo = "scroll"\nregion = "thread"\nticks = 7\n'
        'max = 20\nuntil = { text = "never" }'
    )

    class Still(Scripted):
        def read(self) -> Snapshot:
            snap = super().read()
            return replace(snap, lines=lines_for([("hi", 10, 10)]), regions={"chat.thread": SCREEN})

    ex = Still({}, "chat")
    r = Runner(ex).run(a, {})
    assert r.ok and "nothing older loaded" in r.fields["warning"]
    assert len([i for i in ex.inputs if i == "scroll 7"]) == 3


class LongThread(Scripted):
    """A Teams chat of 120 messages three minutes apart from 06:00, two rows each, in a view
    ten rows tall; the wheel moves it a row a notch."""

    def __init__(self) -> None:
        regions = {
            "teams.header": (0, 0, 640, 20),
            "teams.thread": (0, 20, 640, 280),
            "teams.compose": (0, 300, 640, 100),
        }
        super().__init__({}, "teams", regions={"teams": regions})
        self.rows: list[str] = []
        for i in range(120):
            m = 360 + 3 * i
            self.rows += [f"Ana Silva  {m // 60}:{m % 60:02d}", f"message {i}"]
        self.up = 0
        self.reads = 0

    def read(self) -> Snapshot:
        self.reads += 1
        end = len(self.rows) - self.up
        shown = self.rows[max(0, end - 10) : end]
        lines = lines_for([(t, 10, 30 + 26 * i) for i, t in enumerate(shown)])
        info = {"teams.thread": RegionInfo("list", "messages")}
        regions = self.regions["teams"]
        return Snapshot(self.up, (640, 400), lines, "teams", "chat", True, regions, info=info)

    def scroll(self, x: int, y: int, ticks: int) -> None:
        super().scroll(x, y, ticks)
        self.up = max(0, min(len(self.rows) - 10, self.up + ticks))


def test_a_long_read_back_narrows_its_overshoot_before_collecting():
    """150-notch strides overshoot `from` by up to a stride; unnarrowed, the collect would
    read every screen of the overshoot on its way down."""
    ex = LongThread()
    r = Runner(ex).run(actions.builtin()["teams.messages"], {"from": "08:00", "to": "08:30"})
    assert r.ok, r.failed
    texts = [m["text"] for m in r.items["messages"]]
    assert texts[0] == "message 40" and texts[-1] == "message 50"
    collect = [i for i in ex.inputs if i == "scroll -7"]
    assert len(collect) <= 5, (len(collect), ex.reads)


class TallMessageThread(LongThread):
    """LongThread with message 39 thirty rows long: more than a screen with no time on it,
    just above the first message asked for."""

    def __init__(self, at: str = "message 39") -> None:
        super().__init__()
        i = self.rows.index(at)
        self.rows[i : i + 1] = [f"{at} row {k}" for k in range(30)]


def test_a_narrowing_probe_inside_a_message_taller_than_a_screen_goes_on():
    """A probe that lands inside a message with no time on screen says neither way; undone
    as a miss, the collect would start a stride above the edge and read every screen of it
    on its way down."""
    ex = TallMessageThread()
    r = Runner(ex).run(actions.builtin()["teams.messages"], {"from": "08:00", "to": "08:30"})
    assert r.ok, r.failed
    texts = [m["text"] for m in r.items["messages"]]
    assert texts[0] == "message 40" and texts[-1] == "message 50"
    collect = [i for i in ex.inputs if i == "scroll -7"]
    assert len(collect) <= 4, (len(collect), ex.inputs)


def test_a_stitched_list_ends_at_a_short_move_then_none():
    assert actions._ran_out([266, 219, 0])
    assert not actions._ran_out([266, 266, 0])  # a whole stride: maybe more to come
    assert not actions._ran_out([None, 219, 0])
    assert not actions._ran_out([219, 0])


def test_an_app_in_front_without_its_ready_cue_is_not_waited_for_long():
    """A draft hides Teams' compose placeholder, its ready cue, for good: the app already in
    front gets a moment, not the step's whole timeout."""
    a = one('[[action.teams.a.step]]\ndo = "focus"\nview = "chat"\ntimeout_s = 20', "teams")

    class Draft(Scripted):
        def read(self) -> Snapshot:
            return replace(super().read(), ready=False)

    ex = Draft({"teams": [("Ana Silva", 10, 10)]}, "teams")
    r = Runner(ex).run(a, {})
    assert r.ok, r.failed
    assert ex.t <= actions.READY_IN_FRONT_S + 0.5
    assert "not shown ready" in r.steps[0].note


def test_teams_latest_reads_the_last_n_without_scrolling_back():
    thread = [
        ("Ana Silva  7:05", 10, 30),
        ("first", 10, 52),
        ("Ana Silva  7:09", 10, 100),
        ("second", 10, 122),
        ("Ana Silva  7:12", 10, 170),
        ("third", 10, 192),
    ]
    regions = {
        "teams.header": (0, 0, 640, 20),
        "teams.thread": (0, 20, 640, 280),
        "teams.compose": (0, 300, 640, 100),
    }

    class Thread(Scripted):
        def read(self) -> Snapshot:
            snap = super().read()
            info = {"teams.thread": RegionInfo("list", "messages")}
            return Snapshot(
                snap.frame_id,
                snap.size,
                snap.lines,
                "teams",
                "chat",
                True,
                snap.regions,
                info=info,
            )

    ex = Thread({"teams": thread}, "teams", regions={"teams": regions})
    r = Runner(ex).run(actions.builtin()["teams.latest"], {"n": 2})
    assert r.ok, r.failed
    assert [(m["time"], m["text"]) for m in r.items["messages"]] == [
        ("7:09", "second"),
        ("7:12", "third"),
    ]
    assert [i for i in ex.inputs if i.startswith("scroll")] == ["scroll -150"]

    # teams.new: what came since its last check of the chat, kept by the caller.
    marks: dict[str, str] = {}
    new = actions.builtin()["teams.new"]
    r = Runner(ex, marks=marks).run(new, {"n": 2})
    assert [m["text"] for m in r.items["messages"]] == ["second", "third"]
    assert r.fields["new"].startswith("first check")
    r = Runner(ex, marks=marks).run(new, {"n": 2})
    assert r.ok and r.items.get("messages", []) == []
    assert r.fields["new"] == "0 since the last check"
    thread += [("Ana Silva  7:20", 10, 240), ("fourth", 10, 262)]
    r = Runner(ex, marks=marks).run(new, {"n": 2})
    assert [m["text"] for m in r.items["messages"]] == ["fourth"]
    thread[:] = [("Ana Silva  7:30", 10, 30), ("fifth", 10, 52)]  # the mark scrolled off
    r = Runner(ex, marks=marks).run(new, {"n": 2})
    assert [m["text"] for m in r.items["messages"]] == ["fifth"]
    assert "not on screen any more" in r.fields["warning"]


def test_an_ambiguous_text_target_is_refused_not_guessed():
    lines = lines_for(
        [
            ("Ana Alder", 20, 40),
            ("Ana Alder: see you then", 20, 60),
            ("Reports", 20, 100),
            ("Reports", 300, 100),
            ("Reports archive", 20, 140),
        ]
    )

    def at(**t: object) -> Hit | Miss:
        return locate(locator(t), lines, {}, {}, SCREEN)

    # The whole line ranks above a line that only starts with it: no ambiguity.
    hit = at(text="Ana Alder")
    assert isinstance(hit, Hit) and hit.center[1] == 46
    miss = at(text="Reports")
    assert isinstance(miss, Miss) and "ambiguous: 2 matches alike" in miss.reason
    assert miss.candidates == ("Reports", "Reports archive")
    second = at(text="Reports", nth=2)
    assert isinstance(second, Hit) and second.center[0] > 300
    assert isinstance(at(regex=r"Repo\w+"), Miss)


def test_a_read_of_items_looks_twice_and_flags_what_changed():
    a = one('[[action.chat.a.step]]\ndo = "read"\nregion = "thread"\nas = "items"\ninto = "m"')

    class Drawing(Scripted):
        def read(self) -> Snapshot:
            self.fid += 1
            text = "half drawn" if self.fid == 1 else "fully drawn"
            lines = lines_for([("Ana Silva  7:05", 10, 30), ("first", 10, 52)])
            lines += lines_for([("Ben Okoro  7:09", 10, 100), (text, 10, 122)])
            info = {"chat.thread": RegionInfo("list", "messages")}
            return Snapshot(
                self.fid,
                (640, 400),
                lines,
                "chat",
                "main",
                None,
                {"chat.thread": SCREEN},
                info=info,
            )

    r = Runner(Drawing({}, "chat")).run(a, {})
    assert r.ok and [m.get("unsteady") for m in r.items["m"]] == [None, True]
    assert "1 unsteady" in r.steps[0].note


def test_a_collecting_scroll_reports_reads_that_shared_nothing():
    a = one(
        '[[action.chat.a.step]]\ndo = "scroll"\nregion = "thread"\nticks = -7\nmax = 2\n'
        'collect = "m"'
    )

    class Jumping(Scripted):
        def read(self) -> Snapshot:
            self.fid += 1
            n = self.fid
            lines = lines_for([(f"Ana Silva  7:{n:02}", 10, 30), (f"message {n}", 10, 52)])
            info = {"chat.thread": RegionInfo("list", "messages")}
            return Snapshot(
                n, (640, 400), lines, "chat", "main", None, {"chat.thread": SCREEN}, info=info
            )

    r = Runner(Jumping({}, "chat")).run(a, {})
    assert r.ok and r.fields["gaps"] == 2 and "may be missing" in r.fields["warning"]
    assert len(r.items["m"]) == 3


def test_a_collect_maps_the_merged_messages_by_the_people_map():
    a = one(
        '[[action.chat.a.step]]\ndo = "scroll"\nregion = "thread"\nticks = -7\nmax = 1\n'
        'collect = "m"'
    )
    reads = [
        [
            ("Ana Alder  22/10 9:05", 10, 30),
            ("first", 10, 46),
            ("second, same header", 10, 90),
        ],
        # A scroll on: the message under Ana's header at the top, cut from it, then Bo's.
        [
            ("second, same header", 10, 30),
            ("Bo Lindqvist  22/10 9:10", 10, 74),
            ("Fixed it", 10, 90),
        ],
    ]

    # Each message in a bubble of its own.
    tints = [[(4, 42, 200, 20), (4, 86, 200, 20)], [(4, 26, 200, 20), (4, 86, 200, 20)]]

    class Down(Scripted):
        def read(self) -> Snapshot:
            n = len([i for i in self.inputs if i.startswith("scroll")])
            info = {"chat.thread": RegionInfo("list", "messages")}
            return Snapshot(
                n, (640, 400), lines_for(reads[n]), "chat", "main", None,
                {"chat.thread": SCREEN}, info=info, frame=render(reads[n], tints=tints[n]),
            )  # fmt: skip

    r = Runner(Down({}, "chat"), people=PEOPLE).run(a, {})
    assert r.ok, r.failed
    got = r.items["m"]
    assert [(m.get("who"), m["sender"], m["time"], m["text"]) for m in got] == [
        ("ana", "Ana Alder", "09:05", "first"),
        ("ana", "Ana Alder", "~09:05", "second, same header"),
        ("bo", "Bo Lindqvist", "09:10", "Fixed it"),
    ]
    assert all(m["day"].endswith("-10-22") for m in got)
    # Without a map, the screen's stamps.
    r = Runner(Down({}, "chat")).run(a, {})
    assert [(m.get("who"), m.get("time")) for m in r.items["m"]] == [
        (None, "22/10 9:05"),
        (None, None),
        (None, "22/10 9:10"),
    ]


# The terminal's long waits, paging, edits and the user's keys mid-line


def test_a_result_says_still_running_or_unknown_by_code():
    ex = Shell(["one"], finish=False)
    r = run(ex, timeout_s=2)
    assert r.failed["code"] == "still_running" and r.fields["state"] == "running"  # type: ignore[index]
    result = actions.builtin()["terminal.result"]
    r = Runner(ex).run(result, {"timeout_s": 1200})
    assert not r.ok and r.failed["code"] == "still_running"  # type: ignore[index]
    # A long wait looks once a second after its first ten, not ten times a second.
    assert ex.t >= 1200 and ex.fid < 400

    class Away(Shell):
        looks = 0

        def read(self) -> Snapshot:
            self.looks += 1  # the user switches to the browser while it runs
            snap = super().read()
            return replace(snap, app="browser", view="page") if self.looks > 2 else snap

    ex = Away(["one"], finish=False)
    ex.running = True
    r = Runner(ex).run(result, {"timeout_s": 2})
    assert not r.ok and r.failed["code"] == "unknown" and r.fields["state"] == "unknown"  # type: ignore[index]
    ex = Shell(["one"])
    ex.typed = "gc x"
    r = Runner(ex).run(result, {"timeout_s": 2})
    assert r.failed["code"] == "input_pending"  # type: ignore[index]
    bad = Runner(ex).run(result, {"timeout_s": 1801})
    assert bad.failed["code"] == "bad_argument"  # type: ignore[index]


def test_output_pages_the_last_commands_lines_from_the_shell_not_the_screen():
    ex = Shell([f"row {i}" for i in range(1, 31)])
    assert run(ex).ok
    ran = list(ex.ran)
    out = actions.builtin()["terminal.output"]
    r = Runner(ex).run(out, {"first": 3, "count": 12})
    assert r.ok and r.output == [f"row {i}" for i in range(3, 15)]
    assert r.fields["total"] == 30 and r.fields["more"] is True and r.fields["last"] == 14
    assert ex.ran == ran  # nothing ran again: pages of the kept lines
    r = Runner(ex).run(out, {"first": 25, "count": 100})
    assert r.ok and r.output == [f"row {i}" for i in range(25, 31)] and r.fields["more"] is False
    r = Runner(ex).run(out, {"first": 40})
    assert r.ok and r.output == [] and r.fields["total"] == 30


def test_edit_once_replaces_only_a_text_found_once_through_the_clipboard():
    edit = actions.builtin()["terminal.edit_once"]
    sha = "ab" * 32

    class Editing(Shell):
        height = 20  # the command wraps over a dozen 80-column rows
        prints: list[str] = []

        def command(self, cmd: str) -> list[str]:
            self.ran.append(cmd)
            assert self.held and self.held[-1] == sh.edit_payload("a = 1", "a = 2")
            return self.prints

    ex = Editing([])
    ex.prints = ["count=1", f"sha256={sha.upper()}"]
    r = Runner(ex).run(edit, {"path": "C:\\x\\f.py", "old": "a = 1", "new": "a = 2"})
    assert r.ok and r.fields["count"] == 1 and r.fields["sha256"] == sha
    assert ex.held == [sh.edit_payload("a = 1", "a = 2"), None]
    assert ex.ran == [sh.edit_once("C:\\x\\f.py", "a = 1", "a = 2")]
    assert not any("a = 1" in i for i in ex.inputs)  # neither text typed
    for prints, code in ((["count=2"], "edit_count"), (["count=0"], "edit_count")):
        ex = Editing([])
        ex.prints = prints
        r = Runner(ex).run(edit, {"path": "f.py", "old": "a = 1", "new": "a = 2"})
        assert not r.ok and r.failed["code"] == code and "nothing was written" in r.failed["reason"]  # type: ignore[index]
    ex = Editing([])
    ex.prints = ["clip=bad"]
    r = Runner(ex).run(edit, {"path": "f.py", "old": "a = 1", "new": "a = 2"})
    assert r.failed["code"] == "clipboard_mismatch"  # type: ignore[index]
    ex.prints = ["nofile"]
    r = Runner(ex).run(edit, {"path": "f.py", "old": "a = 1", "new": "a = 2"})
    assert r.failed["code"] == "file_not_found" and "'f.py'" in r.failed["reason"]  # type: ignore[index]
    r = Runner(ex).run(edit, {"path": "f.py", "old": "", "new": "x"})
    assert r.failed["code"] == "bad_argument"  # type: ignore[index]
    plan = Runner(ex).run(edit, {"path": "f.py", "old": "secret", "new": "x"}, dry_run=True)
    assert "secret" not in str(plan.plan)


def test_a_line_the_users_key_stopped_is_cleared_and_sent_again():
    from jharokha.core.screen import ScreenError

    class Interrupted(Shell):
        stops = 1

        def type(self, text: str) -> None:
            if self.stops:
                self.stops -= 1
                self.typed = text[:5]
                self.inputs.append(f"type {text[:5]}")
                raise ScreenError("user_active", "someone used this computer", sent=5)
            super().type(text)

    ex = Interrupted(["out"])
    r = run(ex)
    assert r.ok and r.output == ["out"] and "again after the user's key" in r.fields["input"]
    assert ex.inputs[1] == "press escape"
    ex = Interrupted(["out"])
    ex.stops = 2
    r = run(ex)
    assert not r.ok and r.failed["code"] == "user_active"  # type: ignore[index]
    assert ex.inputs[-1] == "press escape" and ex.typed == "" and "press enter" not in ex.inputs


def test_a_line_whose_end_wrapped_out_of_sight_is_not_called_lost_keys():
    class Cut(Shell):
        def read(self) -> Snapshot:
            full, self.typed = self.typed, self.typed[:30]
            try:
                return super().read()
            finally:
                self.typed = full

    r = run(Cut(["x"]))
    assert not r.ok and r.failed["code"] == "echo_mismatch"  # type: ignore[index]
    assert "wrapped onto a row below" in r.failed["reason"]  # type: ignore[index]
    r = run(Shell(["x"], drop=2))
    assert "Nothing arrived" in r.failed["reason"]  # type: ignore[index]


@dataclass
class TabStrip(Scripted):
    """A dark terminal whose tab strip is painted: tabs 200 px wide from x = 10, the
    selected one cut out in the body's colour, each label OCR'd on the strip's rows. A
    click on a tab selects it, unless the terminal ignores clicks."""

    labels: list[str] = field(default_factory=list)
    selected: int = 0
    deaf: bool = False

    def read(self) -> Snapshot:
        import numpy as np

        from jharokha.core.models import Frame

        w, h = 900, 400
        px = np.full((h, w, 3), 12, np.uint8)
        px[:38] = 46
        x0 = 10 + self.selected * 200
        px[4:38, x0 : x0 + 200] = 12
        bgra = np.dstack([px, np.full((h, w), 255, np.uint8)]).tobytes()
        tabs = [(t, 10 + i * 200 + 40, 14) for i, t in enumerate(self.labels)]
        lines = lines_for([*tabs, ("x", 870, 14), ("PS C:\\>", 10, 60)])
        return replace(
            super().read(), size=(w, h), lines=lines, frame=Frame(w, h, bgra, self.fid, 0)
        )

    def click(self, x: int, y: int, button: str = "left", double: bool = False) -> None:
        super().click(x, y, button, double)
        if not self.deaf and y < 38 and 0 <= (x - 10) // 200 < len(self.labels):
            self.selected = (x - 10) // 200


def test_a_terminal_tab_is_selected_by_its_label_and_checked() -> None:
    switch = actions.builtin()["terminal.switch"]
    labels = ["claude", "workbench", "PowerShell", "PowerShell"]
    ex = TabStrip({}, "terminal", labels=labels)
    r = Runner(ex).run(switch, {"window": "workbench"})
    assert r.ok, r.failed
    assert ex.selected == 1 and len(ex.inputs) == 1 and r.fields["tab"] == "workbench"
    # selected already: nothing clicked
    r = Runner(ex).run(switch, {"window": "Workbench"})
    assert r.ok and len(ex.inputs) == 1
    # a part of a label is enough when only one tab has it
    assert Runner(ex).run(switch, {"window": "clau"}).ok and ex.selected == 0
    # no such tab: the labels seen, nothing clicked
    n = len(ex.inputs)
    r = Runner(ex).run(switch, {"window": "deploy"})
    assert not r.ok and r.failed and r.failed["code"] == "not_found" and len(ex.inputs) == n
    assert r.failed["candidates"] == labels
    # two tabs alike: nothing picked
    r = Runner(ex).run(switch, {"window": "PowerShell"})
    assert not r.ok and r.failed and r.failed["code"] == "ambiguous" and len(ex.inputs) == n
    # a click that left another tab selected is no success
    ex.deaf = True
    r = Runner(ex).run(switch, {"window": "workbench"})
    assert not r.ok and r.failed and r.failed["code"] == "unknown" and ex.selected == 0
    # without a name the tab is left as it is
    assert Runner(ex).run(switch, {}).ok and ex.selected == 0


def screen(*cards: tuple[Box, int], size: tuple[int, int] = (1200, 1200), bg: int = 32):
    """A synthetic screen: a plain background and plain cards (box, grey), each with a
    thumbnail under its title strip, as a taskbar's window picker draws them."""
    from PIL import Image, ImageDraw

    from jharokha.core.models import Frame

    img = Image.new("RGB", size, (bg, bg, bg))
    d = ImageDraw.Draw(img)
    for (x, y, w, h), grey in cards:
        d.rounded_rectangle((x, y, x + w - 1, y + h - 1), radius=8, fill=(grey, grey, grey))
        if h > 80:
            d.rectangle((x + 10, y + 52, x + w - 11, y + h - 11), fill=(90, 120, 160))
    return Frame(size[0], size[1], img.convert("RGBA").tobytes("raw", "BGRA"), 1, 0.0)


def picker_for(icon_x: int, top: int = 76, w: int = 320) -> tuple[Box, int]:
    return (icon_x - w // 2, top, w, 198), 249


def test_a_taskbar_window_picker_gives_its_titles_and_only_them() -> None:
    from jharokha.core.models import Line, Word

    def ln(*words: tuple[str, int]) -> Line:
        ws = tuple(Word(t, (x, 96, 7 * len(t), 14)) for t, x in words)
        x0 = ws[0].box[0]
        return Line(
            " ".join(w.text for w in ws), (x0, 96, ws[-1].box[0] + ws[-1].box[2] - x0, 14), ws
        )

    card = screen(picker_for(426))

    def snap(*lines: Line, frame=card) -> Snapshot:  # noqa: ANN001
        return Snapshot(1, (1200, 1200), list(lines), "teams", "chat", frame=frame)

    icon = (426, 30)
    header = ln(("Ana", 600), ("Alder", 640))  # the app's own text in the band
    a, b = ln(("Calendar", 305), ("-", 366), ("l...", 377)), ln(("Weekly", 467), ("notes...", 514))
    # a picker the click opened: its titles are new
    assert [t.text for t in actions.picked(snap(header), snap(header, a, b), icon)] == [
        a.text,
        b.text,
    ]
    # left open under the pointer with another window in it now: the title that stayed
    # where it was counts beside the new one, cut with an ellipsis or not
    plain = ln(("Weekly", 467), ("notes", 514))
    assert len(actions.picked(snap(header, plain), snap(header, a, plain), icon)) == 2
    # the app's own text beside the card is not on it
    assert len(actions.picked(snap(header, a, b), snap(header, a, b), icon)) == 2
    assert not actions.picked(snap(header), snap(header), icon)  # never the app's text
    assert not actions.picked(snap(header), snap(header), icon)
    # two titles OCR read as one line over a dark terminal are two targets
    joined = ln(("Team-report...", 195), ("TKT0001234...", 357))
    over = screen(picker_for(317))
    got = actions.picked(snap(frame=over), snap(joined, frame=over), (317, 30))
    assert [t.text for t in got] == ["Team-report...", "TKT0001234..."]
    assert got[1].box[0] == 357
    # at the screen's edge the card is pushed in, off its icon's centre
    edge = screen(((4, 76, 320, 198), 249))
    near = ln(("Draft...", 60), ("Plan...", 220))
    assert len(actions.picked(snap(frame=edge), snap(near, frame=edge), (90, 30))) == 2
    # the pointer on one window's tile lightens it: still one card
    lit = screen(picker_for(426), ((426, 76, 160, 198), 253))
    assert len(actions.picked(snap(header, frame=lit), snap(header, a, b, frame=lit), icon)) == 2


def test_new_text_at_a_taskbar_icon_with_no_picker_card_is_no_picker() -> None:
    """A click on an icon that brought no picker, but a window, its tab titles or its
    lines, near the icon: nothing there is a title to click."""
    from jharokha.core.models import Line, Word

    def ln(text: str, x: int, y: int = 96) -> Line:
        return Line(text, (x, y, 7 * len(text), 14), (Word(text, (x, y, 7 * len(text), 14)),))

    def snap(*lines: Line, frame) -> Snapshot:  # noqa: ANN001
        return Snapshot(1, (1200, 1200), list(lines), "browser", "page", frame=frame)

    icon = (426, 30)
    titles = [ln("Calendar - l...", 305), ln("Weekly notes...", 467)]
    # plain background: the same titles without a card under them
    bare = screen()
    assert not actions.picked(snap(frame=bare), snap(*titles, frame=bare), icon)
    # a window's tab strip just under the bar: plain, but short and off the icon's centre
    tabs = screen(((250, 64, 300, 44), 51))
    tab = [ln("Report - Browser", 280, 78)]
    assert not actions.picked(snap(frame=tabs), snap(*tab, frame=tabs), icon)
    # a light editor window come up over the icon: its lines are no titles
    editor = screen(size=(1200, 1200), bg=255)
    line = [ln("print(total)", 300)]
    assert not actions.picked(snap(frame=editor), snap(*line, frame=editor), icon)
    # a card that belongs to no icon here (a dialog, another app's picker)
    aside = screen(picker_for(700))
    there = [ln("Notes...", 600), ln("Plan...", 760)]
    assert not actions.picked(snap(frame=aside), snap(*there, frame=aside), icon)
    # without the pixels a picker cannot be told from a window
    assert not actions.picked(
        snap(frame=None), Snapshot(1, (1200, 1200), titles, "teams", "chat"), icon
    )


@dataclass
class Picker(Scripted):
    """A click on the browser's taskbar icon brings no window forward: it shows a picker
    of the browser's windows when card is set, else only a light window that came up
    there with a line of text near the icon. A click on a picker title brings it."""

    card: bool = False
    shown: bool = False

    def read(self) -> Snapshot:
        lines = lines_for([("Search", 10, 10)])
        frame = screen(bg=240)
        if self.shown and self.card:
            lines = lines_for([("Report...", 340, 96), ("Notes...", 500, 96)])
            frame = screen(picker_for(426), bg=240)
        elif self.shown:
            lines = lines_for([("Notes - Editor", 300, 96)])
        return replace(super().read(), size=(1200, 1200), lines=lines, frame=frame)

    def click(self, x: int, y: int, button: str = "left", double: bool = False) -> None:
        self.inputs.append(f"click {x},{y}")
        self.fid += 1
        if (x, y) == (426, 30):
            self.shown = True
        elif self.shown and self.card and 70 < y < 130:
            self.app, self.shown = "browser", False


def test_a_focus_click_that_shows_no_picker_sends_nothing_more_and_fails():
    switch = actions.builtin()["browser.switch"]
    spots = {"session.taskbar.browser": (426, 30)}
    ex = Picker({}, "teams", spots=spots)
    r = Runner(ex).run(switch, {})
    assert ex.inputs == ["click 426,30", "click 426,30"]  # the icon only, never the window
    assert not r.ok and "switching to browser" in r.failed["reason"]  # type: ignore[index]
    ex = Picker({}, "teams", spots=spots, card=True)
    r = Runner(ex).run(switch, {"window": "Notes"})
    assert r.ok, r.failed
    assert ex.inputs[0] == "click 426,30" and ex.inputs[-1] == "click 528,102"
    assert r.fields["window"] == "Notes..."


def test_a_picker_left_open_is_picked_from_without_clicking_its_icon_again():
    """A call that named no window in the picker leaves it open; the next call, naming one,
    clicks that title: a click on the icon would close the picker and the one after open
    it again, too late to be seen."""
    switch = actions.builtin()["browser.switch"]
    spots = {"session.taskbar.browser": (426, 30)}
    ex = Picker({}, "terminal", spots=spots, card=True, shown=True)
    r = Runner(ex).run(switch, {"window": "Notes"})
    assert r.ok, r.failed
    assert ex.inputs == ["click 528,102"] and r.fields["window"] == "Notes..."


def test_no_key_is_sent_while_a_taskbar_picker_holds_the_keyboard():
    """With a picker open the app under it still reads as the one in front, but the keys
    go to the taskbar: refused as covered, naming the picker, before anything is sent."""
    a = one('[[action.chat.a.step]]\ndo = "type"\ntext = "hi"')
    spots = {"session.taskbar.start": (40, 30), "session.taskbar.browser": (426, 30)}
    ex = Picker({}, "chat", spots=spots, card=True, shown=True)
    r = Runner(ex).run(a, {})
    assert not r.ok and ex.inputs == []
    assert r.failed and r.failed["code"] == "covered"
    assert "window picker of browser" in r.failed["reason"]
    assert "Notes..." in r.failed["reason"] and "nothing was sent" in r.failed["reason"]
    ex.shown = False  # closed: the same step types
    assert Runner(ex).run(a, {}).ok and ex.inputs == ["type hi"]


def test_one_line_on_a_card_or_a_panel_at_the_screens_edge_is_no_open_picker():
    from jharokha.core.models import Line, Word

    def ln(text: str, x: int, y: int = 96) -> Line:
        return Line(text, (x, y, 7 * len(text), 14), (Word(text, (x, y, 7 * len(text), 14)),))

    spots = {"session.taskbar.browser": (426, 30), "session.taskbar.terminal": (90, 30)}

    def snap(*lines: Line, frame) -> Snapshot:  # noqa: ANN001
        return Snapshot(1, (1200, 1200), list(lines), "chat", "main", spots=spots, frame=frame)

    card = screen(picker_for(426))
    assert actions.open_picker(snap(ln("Report...", 340), ln("Notes...", 500), frame=card))
    assert not actions.open_picker(snap(ln("Notes...", 500), frame=card))  # one window
    edge = screen(((4, 76, 320, 198), 249))  # pushed to the edge: a panel there, as often
    assert not actions.open_picker(snap(ln("Draft...", 60), ln("Plan...", 220), frame=edge))


def test_a_picker_is_found_in_the_ocr_lines_a_terminal_read_reshaped():
    """A full read of a terminal replaces Windows OCR's lines with its grid's rows, which
    run a picker's titles into the row under them; the titles are found in the OCR lines."""
    from jharokha.core.models import Line, Word

    def ln(text: str, x: int, y: int = 96) -> Line:
        return Line(text, (x, y, 7 * len(text), 14), (Word(text, (x, y, 7 * len(text), 14)),))

    card = screen(picker_for(426))
    titles = [ln("Report...", 340), ln("Notes...", 500)]
    row = [ln("  2 used raReport... Notes...lio1", 10)]
    shaped = Snapshot(1, (1200, 1200), row, "terminal", "shell", frame=card, raw=titles)
    assert [t.text for t in actions.picked(shaped, shaped, (426, 30))] == [
        "Report...",
        "Notes...",
    ]


def test_a_collect_stitches_a_threads_screens_by_their_pixels():
    from .test_stitch import TALL, screen

    a = one(
        '[[action.chat.a.step]]\ndo = "scroll"\nregion = "thread"\nticks = -7\nmax = 3\n'
        'collect = "m"'
    )
    places = [0, 170, 340, 460]  # each scroll short of a screen; a pill floats on all

    class Down(Scripted):
        def read(self) -> Snapshot:
            n = len([i for i in self.inputs if i.startswith("scroll")])
            f, lines = screen(places[n], pill=True)
            info = {"chat.thread": RegionInfo("list", "messages")}
            return Snapshot(
                n, (f.width, f.height), lines, "chat", "main", None,
                {"chat.thread": (0, 0, f.width, f.height)}, info=info, frame=f,
            )  # fmt: skip

    r = Runner(Down({}, "chat")).run(a, {})
    assert r.ok, r.failed
    assert [m["text"] for m in r.items["m"]] == ["\n".join(t) for _, t, _ in TALL]
    assert "gaps" not in r.fields
