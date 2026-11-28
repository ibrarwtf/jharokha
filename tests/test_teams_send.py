"""teams.draft and teams.send on a scripted chat: drafting types into the empty compose box
found by its placeholder and never sends; sending clicks the box's Send icon, types nothing,
and is judged by the box and the thread. All names synthetic."""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest
from PIL import Image, ImageDraw

from jharokha.core import actions
from jharokha.core.actions import Runner, Snapshot, _plain, _shown
from jharokha.core.guard import Policy
from jharokha.core.locate import locator
from jharokha.core.models import Box, Frame, Line, inside

from .conftest import lines_for

W, H = 640, 400
REGIONS = {
    "teams.header": (200, 0, 440, 40),
    "teams.thread": (200, 40, 440, 290),
    "teams.compose": (200, 330, 440, 60),
}
ICONS = [(480, 362), (520, 362), (560, 362), (600, 362)]  # the toolbar; Send is the last
PLACEHOLDER = (215, 335)
POLICY = {"teams": Policy(newline="shift+enter", irreversible_keys=frozenset({"enter"}))}


def _frame(fid: int) -> Frame:
    im = Image.new("RGBA", (W, H), (255, 255, 255, 255))
    d = ImageDraw.Draw(im)
    for x, y in ICONS:
        d.rectangle((x, y, x + 19, y + 19), outline=(60, 60, 60, 255), width=2)
        d.line((x + 5, y + 10, x + 14, y + 10), fill=(60, 60, 60, 255), width=2)
    r, g, b, a = im.split()
    return Frame(W, H, Image.merge("RGBA", (b, g, r, a)).tobytes(), fid, 0.0)


@dataclass
class Chat:
    """A Teams chat: a header, a thread, and a compose box that holds what was typed while
    the caret was in it. A click on the placeholder puts the caret there; one on the last
    icon sends the box's text unless sends is off. lag: reads that pass before typed keys
    show."""

    name: str = "Bo Lindqvist"
    thread: list[str] = field(default_factory=lambda: ["Bo Lindqvist 09:12", "see you at ten"])
    draft: str = ""
    caret: bool = False
    takes_click: bool = True  # whether a click on the placeholder puts the caret in the box
    sends: bool = True
    lag: int = 0
    inputs: list[str] = field(default_factory=list)
    t: float = 0.0
    fid: int = 1
    _pending: str = ""
    _waits: int = 0

    def read(self) -> Snapshot:
        if self._pending and (self._waits >= self.lag or len(self._pending) < 20):
            self.draft, self._pending = self.draft + self._pending, ""
        rows = [(self.name, 220, 12)]
        rows += [(t, 215, 60 + 22 * i) for i, t in enumerate(self.thread)]
        if self.draft:
            shown = self.draft.replace(actions.WORD_JOINER, "").split("\n")
            rows += [(t, 215, 340 - 22 * (len(shown) - 1 - i)) for i, t in enumerate(shown) if t]
        else:
            rows.append(("Type a message", *PLACEHOLDER))
        return Snapshot(
            self.fid,
            (W, H),
            lines_for(rows),
            "teams",
            "chat",
            None,
            dict(REGIONS),
            frame=_frame(self.fid),
        )

    def zoom(self, box: Box) -> list[Line]:
        return inside(self.read().lines, box)

    def click(self, x: int, y: int, button: str = "left", double: bool = False) -> None:
        self.inputs.append(f"click {x},{y}")
        self.fid += 1
        px, py = PLACEHOLDER
        if not self.draft and px <= x <= px + 100 and py <= y <= py + 12:
            self.caret = self.takes_click
        if abs(x - (ICONS[-1][0] + 10)) <= 6 and abs(y - (ICONS[-1][1] + 10)) <= 6:
            if self.sends and self.draft:
                self.thread += [
                    "You 09:30",
                    *self.draft.replace(actions.WORD_JOINER, "").split("\n"),
                ]
                self.draft = ""

    def type(self, text: str) -> None:
        assert "\n" not in text
        self.inputs.append(f"type {text}")
        self.fid += 1
        if self.caret:
            self._pending += text
            self._waits = 0

    def press(self, keys: str) -> None:
        self.inputs.append(f"press {keys}")
        self.fid += 1
        if self.caret and keys == "shift+enter":
            self._pending += "\n"

    def scroll(self, x: int, y: int, ticks: int) -> None:
        self.inputs.append(f"scroll {ticks}")

    def settle(self, box: Box | None = None) -> None:
        pass

    def answer(self, point: tuple[int, int] | None = None) -> None:
        pass

    def wait(self, seconds: float) -> None:
        self.t += seconds
        self._waits += 1
        self.fid += 1

    def now(self) -> float:
        return self.t


def draft(chat: Chat, text: str, name: str = "Bo Lindqvist") -> actions.Result:
    act = actions.builtin()["teams.draft"]
    return Runner(chat, policies=POLICY).run(act, {"chat": name, "text": text})


def send(chat: Chat, name: str = "Bo Lindqvist", allow: str | None = "irreversible"):  # noqa: ANN201
    act = actions.builtin()["teams.send"]
    return Runner(chat, allow=allow, policies=POLICY).run(act, {"chat": name})


def test_a_draft_lands_in_the_box_found_by_its_placeholder_and_is_never_sent():
    chat = Chat()
    r = draft(chat, "Plan for Monday\n- check the logs\n1. rerun the batch")
    assert r.ok, r.failed
    # The placeholder clicked, the first word typed and seen, then the rest; no Enter.
    assert chat.inputs[:2] == ["click 264,341", "type Plan"]
    assert not any(i in ("press enter", "press ctrl+enter") for i in chat.inputs)
    assert chat.draft.replace(actions.WORD_JOINER, "") == (
        "Plan for Monday\n- check the logs\n1. rerun the batch"
    )
    assert chat.thread[-1] == "see you at ten"


def test_a_draft_stops_after_its_first_word_when_the_click_left_the_caret_out():
    chat = Chat(takes_click=False)
    r = draft(chat, "Plan for Monday\nand then the rest")
    assert not r.ok and r.failed["code"] == "not_landed"  # type: ignore[index]
    assert chat.inputs == ["click 264,341", "type Plan"]


def test_a_draft_is_not_typed_onto_a_draft_already_in_the_box():
    chat = Chat(draft="half a thought")
    r = draft(chat, "a new one")
    assert not r.ok and r.failed["code"] == "input_pending"  # type: ignore[index]
    assert chat.inputs == []


def test_a_long_draft_is_given_the_time_its_keys_take_to_show():
    text = "word " * 120 + "\n" + "the end of a long draft that keeps arriving"
    chat = Chat(lag=80)  # reads that pass before the keys show: past the 5 s a step gets
    r = draft(chat, text)
    assert r.ok, r.failed


def test_plain_text_keeps_lines_that_start_like_markdown_from_being_formatted():
    joined = _plain("Intro\n- one\n* two\n  3. three\na) four\n> quote\nplain line\n\tindented")
    rows = joined.split("\n")
    assert [r.startswith(actions.WORD_JOINER) for r in rows] == [
        False,
        True,
        True,
        True,
        True,
        True,
        False,
        False,
    ]
    assert rows[-1] == "    indented"  # a Tab would move the caret out of the box


def test_send_clicks_the_last_icon_of_the_box_and_checks_box_and_thread():
    chat = Chat(draft="Notes for Monday\nbring the logs")
    r = send(chat)
    assert r.ok, r.failed
    assert chat.inputs == ["click 612,372"]  # the Send icon; nothing typed, no Enter
    assert chat.thread[-1] == "bring the logs" and chat.draft == ""


def test_send_needs_allow_irreversible_and_sends_nothing_without_it():
    chat = Chat(draft="Notes for Monday")
    r = send(chat, allow=None)
    assert not r.ok and r.failed["code"] == "irreversible" and chat.inputs == []  # type: ignore[index]


def test_send_refuses_another_chat_in_front_and_an_empty_box():
    chat = Chat(draft="Notes for Monday")
    r = send(chat, name="Ana Alder")
    assert not r.ok and r.failed["code"] == "not_found" and chat.inputs == []  # type: ignore[index]
    chat = Chat()
    r = send(chat)
    assert not r.ok and r.failed["code"] == "empty" and chat.inputs == []  # type: ignore[index]


def test_send_reports_unknown_when_the_box_keeps_its_text():
    chat = Chat(draft="Notes for Monday", sends=False)
    r = send(chat)
    assert not r.ok and r.failed["code"] == "unknown"  # type: ignore[index]
    assert "still holds its text" in r.failed["reason"]  # type: ignore[index]


def test_typed_text_shows_despite_punctuation_misread_and_wrapping():
    snap = Snapshot(
        1,
        (W, H),
        lines_for(
            [
                ("Can we take ten minutes to go through it.", 215, 300),
                ("the nigthly build ran overnight and the", 215, 330),
                ("retry rule held", 215, 352),
            ]
        ),
        "teams",
        "chat",
    )
    assert _shown(snap.lines, "Can we take ten minutes to go through it?")
    assert _shown(snap.lines, "and the nightly build ran overnight and the retry rule held")
    assert not _shown(snap.lines, "and the retry rule failed twice over the weekend")


def test_the_icon_locator_takes_a_region_and_nothing_else():
    assert locator({"region": "compose", "icon": -1}).icon == -1
    for bad in ({"icon": 1}, {"region": "compose", "icon": 0}, {"text": "x", "icon": 1}):
        with pytest.raises(ValueError):
            locator(bad)


def test_text_over_the_limit_is_refused_with_what_to_do():
    r = draft(Chat(), "x" * 20001)
    assert not r.ok and "split it into parts" in r.failed["reason"]  # type: ignore[index]
