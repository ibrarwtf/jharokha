"""The passive ledger: the store (once per key, expiry, pause), the read tool's filters, the
terminal's commands from state rows, the frame path (read only once changed and settled)
and the gate that keeps the watcher off the window during a tool call. Synthetic screens
and a fake clock only."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from mcp import Client

from jharokha.core import apps, ledger
from jharokha.core.ledger import Gate, Ledger, Observer, Sight, Store, Watcher
from jharokha.core.models import Line, Word
from jharokha.core.screen import Screen
from jharokha.core.session import Session
from jharokha.core.shell import MARK
from jharokha.server import build_server
from tests.conftest import FakeSource

T0 = datetime(2030, 3, 14, 9, 0, 0).timestamp()


class Clock:
    def __init__(self, t: float = T0) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t


def store(tmp_path: Path, clock: Clock, hours: float = 48) -> Store:
    return Store(tmp_path, hours * 3600, clock)


def test_an_entry_with_a_key_is_stored_once_also_after_a_restart(tmp_path: Path) -> None:
    c = Clock()
    s = store(tmp_path, c)
    assert s.add({"kind": "teams", "text": "lunch at noon"}, "k1")
    c.t += 5
    assert not s.add({"kind": "teams", "text": "lunch at noon"}, "k1")
    assert len(s.entries()) == 1
    again = store(tmp_path, c)
    assert not again.add({"kind": "teams", "text": "lunch at noon"}, "k1")
    assert again.add({"kind": "focus", "app": "teams"})
    assert [e["kind"] for e in again.entries()] == ["teams", "focus"]


def test_entries_past_the_retention_time_are_removed_from_the_file(tmp_path: Path) -> None:
    c = Clock()
    s = store(tmp_path, c, hours=1)
    s.add({"kind": "focus", "app": "browser"}, "old")
    c.t += 1800
    s.add({"kind": "focus", "app": "teams"})
    c.t += 2400  # the first is 70 minutes old now, the second 40
    assert [e["app"] for e in s.entries()] == ["teams"]
    s.expire()
    lines = (tmp_path / ledger.FILE).read_text(encoding="utf-8").splitlines()
    assert [json.loads(x)["app"] for x in lines] == ["teams"]
    assert s.add({"kind": "focus", "app": "browser"}, "old")  # its key went with it


def test_nothing_is_written_while_paused_and_one_gap_says_so(tmp_path: Path) -> None:
    c = Clock()
    s = store(tmp_path, c)
    (tmp_path / ledger.PAUSE).touch()
    assert s.paused()
    assert not s.add({"kind": "focus", "app": "teams"})
    assert "paused=true" in ledger.recent(s)
    c.t += 600
    (tmp_path / ledger.PAUSE).unlink()
    assert s.add({"kind": "focus", "app": "teams"})
    kinds = [e["kind"] for e in s.entries()]
    assert kinds == ["gap", "focus"]
    assert "paused from 09:00:00" in ledger.recent(s, since="09:00")


def test_recent_filters_by_since_app_and_text_and_says_when_capped(tmp_path: Path) -> None:
    c = Clock()
    s = store(tmp_path, c)
    s.add({"kind": "focus", "app": "terminal", "view": "shell", "title": "build"})
    c.t += 60
    s.add(
        {
            "kind": "terminal",
            "app": "terminal",
            "command": "make test",
            "ok": True,
            "code": 0,
            "last": ["12 passed"],
            "tab": "build",
        },
        "t1",
    )
    c.t += 60
    s.add(
        {
            "kind": "teams",
            "app": "teams",
            "chat": "Kite club",
            "sender": "Wren Oduya",
            "time": "09:01",
            "text": "slides are up",
        },
        "m1",
    )
    now = datetime.fromtimestamp(c.t)
    out = ledger.recent(s, since="09:00", now=now)
    assert "entries=3" in out and 'untrusted="true"' in out
    assert "09:01:00 terminal [build] > make test => ok=true exit=0 | 12 passed" in out
    assert "teams [Kite club] Wren Oduya (09:01): slides are up" in out
    assert "entries=1" in ledger.recent(s, since="09:00:30", app="teams", now=now)
    assert "entries=1" in ledger.recent(s, since=30, text="MAKE", now=now)
    capped = ledger.recent(s, since="09:00", cap=60, now=now)
    assert "capped: 1 of 3 shown" in capped and "since='2030-03-14 09:01:00'" in capped


def test_since_takes_a_clock_time_minutes_ago_or_a_date() -> None:
    now = datetime(2030, 3, 14, 15, 30)
    assert ledger.parse_since("14:00", now) == datetime(2030, 3, 14, 14, 0)
    assert ledger.parse_since("16:00", now) == datetime(2030, 3, 13, 16, 0)  # still to come
    assert ledger.parse_since(30, now) == datetime(2030, 3, 14, 15, 0)
    assert ledger.parse_since("2h", now) == datetime(2030, 3, 14, 13, 30)
    assert ledger.parse_since("2030-03-12 08:15", now) == datetime(2030, 3, 12, 8, 15)
    assert ledger.parse_since(None, now) == datetime(2030, 3, 14, 14, 30)
    with pytest.raises(ValueError):
        ledger.parse_since("teatime", now)


def state(n: int, code: int = 0, ok: str = "True") -> str:
    return f"{MARK}{n} 2030-03-14 09:0{n % 10}:00 {ok} {code} C:\\work"


def test_commands_from_state_rows_typed_by_hand_or_run_cleared() -> None:
    typed = [state(4), "> git status", "On branch main", "nothing to commit", state(5), "> "]
    got = ledger.commands(typed)
    assert len(got) == 1
    assert got[0]["command"] == "git status" and got[0]["ok"] and got[0]["code"] == 0
    assert got[0]["last"] == ["On branch main", "nothing to commit"]
    # A run that cleared the screen leaves its numbered output and the prompt that ended it.
    cleared = ["   1 alpha", "   2 beta", state(7, 1, "False"), "> "]
    (run,) = ledger.commands(cleared)
    assert run["command"] is None and run["code"] == 1 and run["last"] == ["alpha", "beta"]
    wrapped = [state(2), "> cls; . { dir } 2>&1 | Out-String -Stream | jk", "   1 x", state(3)]
    assert ledger.commands(wrapped)[0]["command"] == "dir"
    # Still running: no state row after it yet, nothing stored.
    assert ledger.commands([state(8), "> ping host", "Reply from host"]) == []
    assert ledger.commands(typed)[0]["key"] == got[0]["key"]  # keyed by its state row


def observer(src: FakeSource, s: Store) -> Observer:
    return Observer(Session(Screen(src), apps.load(None)), s)


def frame(src: FakeSource) -> Any:
    return src.frame(src.window(None))  # type: ignore[arg-type]


def test_a_frame_is_read_only_once_changed_and_then_settled(tmp_path: Path) -> None:
    src = FakeSource([("Quarterly notes", 10, 10), ("draft two", 10, 40)])
    o = observer(src, store(tmp_path, Clock()))
    assert o.frame(frame(src)) == "moving"  # the first: changed from nothing
    assert src.ocr_calls == 0
    assert o.frame(frame(src)) == "read"
    calls = src.ocr_calls
    assert calls > 0
    for _ in range(3):
        assert o.frame(frame(src)) == "same"
    assert src.ocr_calls == calls  # an unchanged screen reads nothing
    assert o.store.entries() == []  # a screen no app knows names nothing to write
    src.items.append(("a new line", 10, 70))
    assert o.frame(frame(src)) == "moving"
    assert o.frame(frame(src)) == "read"
    assert src.ocr_calls > calls


def test_messages_seen_again_and_titles_read_twice_are_stored_once(tmp_path: Path) -> None:
    s = store(tmp_path, Clock())
    o = Observer(None, s)  # type: ignore[arg-type]
    msg = {
        "key": "message|False|wren|9:01|slidesareup",
        "sender": "Wren Oduya",
        "time": "09:01",
        "text": "slides are up",
    }
    o.saw(Sight("teams", "chat", title="Kite club", messages=[msg]))
    o.saw(Sight("teams", "chat", title="Kite c1ub", messages=[msg]))  # OCR's 1 for an l
    o.saw(Sight("teams", "chat", partial=True, messages=[msg]))
    kinds = [e["kind"] for e in s.entries()]
    assert kinds == ["focus", "teams"]
    # A header read as something else entirely is a new focus, but not a new message: the
    # message is keyed by its sender, time and text, never by a chat name OCR misreads.
    o.saw(Sight("teams", "chat", title="Kite club Chat Shared", messages=[msg]))
    assert [e["kind"] for e in s.entries()] == ["focus", "teams", "focus"]
    assert ledger._chat("9 Chat Shared Notes +1") == ""
    assert ledger._chat("Kite club  Chat  Files  +2") == "Kite club"
    assert ledger._chat("Wren Odu..., +2 (2 Chat Shared Notes +1") == "Wren Odu..., +2"


def test_the_watcher_stands_back_while_a_tool_call_runs(tmp_path: Path) -> None:
    src = FakeSource([("Quarterly notes", 10, 10)])
    t = Clock(0.0)
    gate = Gate(clock=t, quiet_s=1.0)
    o = observer(src, store(tmp_path, Clock()))
    grabbed: list[int] = []

    def grab() -> Any:
        grabbed.append(1)
        return frame(src)

    w = Watcher(o, gate, grab)
    t.t = 5.0
    with gate.call():
        assert w.step() == "busy"
    assert w.step() == "busy"  # just ended: the agent's next call usually follows
    assert grabbed == []
    t.t = 6.5
    assert w.step() == "moving"
    # A call arriving mid-look has the look stop before the readers, the change kept.
    src.items.append(("a new line", 10, 70))
    assert w.step() == "moving"
    assert o.frame(frame(src), wanted=lambda: True) == "yielded"
    assert o.dirty is not None
    assert w.step() == "read"


def test_job_lines_say_what_an_input_did_and_typed_text_only_by_length() -> None:
    did = ledger.job(
        "jharokha_do",
        {"action": "terminal.run", "args": {"command": "make test"}},
        'action=terminal.run ok=true ms=900\n<screen_text>{"ok": true, "exit_code": 2}',
        None,
    )
    assert did == {
        "kind": "job",
        "app": "terminal",
        "did": "do terminal.run",
        "what": "make test",
        "result": "ok exit=2",
    }
    typed = ledger.job("jharokha_act", {"op": "type", "text": "secret words"}, "op=type", None)
    assert typed is not None and typed["what"] == "(12 chars)" and "secret" not in str(typed)
    refused = ledger.job("jharokha_act", {"op": "click", "target": [3, 4]}, None, "wrong_app")
    assert refused is not None and refused["result"] == "wrong_app"
    assert ledger.job("jharokha_read", {}, "text", None) is None
    assert ledger.job("jharokha_do", {"action": "x.y", "dry_run": True}, "", None) is None


async def test_the_server_serves_recent_only_with_a_ledger_and_logs_input(
    source: FakeSource, tmp_path: Path
) -> None:
    async with Client(build_server(source)) as c:
        assert "jharokha_recent" not in {t.name for t in (await c.list_tools()).tools}
    book = Ledger(tmp_path, watch=False)
    async with Client(build_server(source, allow_input=True, ledger=book)) as c:
        assert "jharokha_recent" in {t.name for t in (await c.list_tools()).tools}
        await c.call_tool("jharokha_status", {})  # a look to send against
        await c.call_tool("jharokha_act", {"op": "press", "keys": "f5", "show": "none"})
        r = await c.call_tool("jharokha_recent", {"since": 5})
        out = r.content[0].text  # type: ignore[union-attr]
        assert "job act press f5 -> sent" in out
        bad = await c.call_tool("jharokha_recent", {"since": "teatime"})
        assert bad.is_error and bad.content[0].text.startswith("bad_argument")  # type: ignore[union-attr]
    assert book.watcher is None


def test_the_second_engine_stops_for_a_tool_call_a_few_boxes_at_a_time() -> None:
    asked: list[int] = []

    class Engine:
        def reread(self, frame: Any, boxes: list[Any], margin: float = 0.5) -> list[str]:
            asked.append(len(boxes))
            return ["x"] * len(boxes)

    calls = {"waiting": False}
    y = ledger._Yielding(Engine(), lambda: calls["waiting"])  # type: ignore[arg-type]
    assert len(y.reread(None, [(0, 0, 1, 1)] * 20)) == 20  # type: ignore[arg-type]
    assert asked == [8, 8, 4]
    calls["waiting"] = True
    with pytest.raises(ledger.Yielded):
        y.reread(None, [(0, 0, 1, 1)] * 20)  # type: ignore[arg-type]


def test_tabs_joined_into_one_line_are_split_at_their_close_buttons() -> None:
    words = ("Tide", "tables", "X", "Harbour", "map", "X", "+")
    boxes = [(10, 4, 30, 12), (44, 4, 40, 12), (90, 4, 8, 12), (120, 4, 50, 12)]
    boxes += [(174, 4, 26, 12), (210, 4, 8, 12), (230, 4, 8, 12)]
    joined = Line(
        " ".join(words),
        (10, 4, 228, 12),
        tuple(Word(t, b) for t, b in zip(words, boxes, strict=True)),
    )
    got = ledger._tabs([joined])
    assert [t.text for t in got] == ["Tide tables", "Harbour map"]
    assert got[1].box == (120, 4, 80, 12)


def test_an_unknown_screen_between_two_looks_at_one_app_writes_nothing(tmp_path: Path) -> None:
    s = store(tmp_path, Clock())
    o = Observer(None, s)  # type: ignore[arg-type]
    o.saw(Sight("browser", "page", title="Tide tables", host="tides.example"))
    o.saw(Sight("generic", "screen"))
    o.saw(Sight("browser", "page", title="Tide tables", host="tides.example"))
    assert [e.get("title") for e in s.entries()] == ["Tide tables"]
