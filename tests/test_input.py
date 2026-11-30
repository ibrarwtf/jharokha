"""The foreground guard: keys reach the session or nothing is sent."""

from __future__ import annotations

import sys
from contextlib import nullcontext

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows input")

SESSION, OTHER = 100, 200


class FakeUser32:
    """GetForegroundWindow answers from a script; the last answer repeats."""

    def __init__(self, foreground: list[int]) -> None:
        self.foreground = foreground

    def GetForegroundWindow(self) -> int:  # noqa: N802
        return self.foreground.pop(0) if len(self.foreground) > 1 else self.foreground[0]

    def VkKeyScanW(self, ch: str) -> int:  # noqa: N802
        return ord(ch.upper())

    def MapVirtualKeyW(self, vk: int, kind: int) -> int:  # noqa: N802
        return vk


@pytest.fixture
def inp(monkeypatch):
    from jharokha.win import input

    sent: list[object] = []
    monkeypatch.setattr(input, "_active", lambda *a: nullcontext())
    monkeypatch.setattr(input, "_send", lambda *i: sent.extend(i))
    monkeypatch.setattr(input.time, "sleep", lambda s: None)
    input.sent = sent  # type: ignore[attr-defined]
    return input


def test_type_sends_nothing_when_the_session_is_not_in_front(inp, monkeypatch):
    monkeypatch.setattr(inp, "user32", FakeUser32([OTHER]))
    with pytest.raises(inp.NotForeground):
        inp.type_text(SESSION, "cls")
    assert inp.sent == []


def test_focus_at_clicks_first_then_types(inp, monkeypatch):
    monkeypatch.setattr(inp, "user32", FakeUser32([OTHER, SESSION]))
    inp.type_text(SESSION, "ab", focus_at=(5, 5))
    kinds = [i.type for i in inp.sent]
    assert kinds[:2] == [inp.INPUT_MOUSE, inp.INPUT_MOUSE]
    assert kinds[2:] == [inp.INPUT_KEYBOARD] * 4


def test_focus_at_is_clicked_even_when_the_session_is_in_front(inp, monkeypatch):
    """A target is what the text is for: clicked whatever window was in front. Clicked only
    to bring the session forward, a web page's field under it (a portal's filter box) never
    got the focus and the text was lost."""
    monkeypatch.setattr(inp, "user32", FakeUser32([SESSION]))
    inp.type_text(SESSION, "ab", focus_at=(5, 5))
    kinds = [i.type for i in inp.sent]
    assert kinds == [inp.INPUT_MOUSE] * 2 + [inp.INPUT_KEYBOARD] * 4
    inp.sent.clear()
    inp.press(SESSION, "ctrl+a", focus_at=(5, 5))
    assert [i.type for i in inp.sent] == [inp.INPUT_MOUSE] * 2 + [inp.INPUT_KEYBOARD] * 4
    inp.sent.clear()
    inp.type_text(SESSION, "ab")  # no target: the focus stays where it is
    assert [i.type for i in inp.sent] == [inp.INPUT_KEYBOARD] * 4


def test_typing_stops_when_focus_leaves_mid_text(inp, monkeypatch):
    monkeypatch.setattr(inp, "user32", FakeUser32([SESSION, SESSION, OTHER]))
    with pytest.raises(inp.NotForeground, match="after 1 of 3 characters, 'a' being"):
        inp.type_text(SESSION, "abc")
    assert len(inp.sent) == 2  # only "a" went, as one down and one up


def test_key_names_and_a_plus_key_in_a_chord(inp, monkeypatch):
    monkeypatch.setattr(inp, "user32", FakeUser32([SESSION]))
    assert inp._vks("ctrl+minus") == [inp.KEYS["ctrl"], 0xBD]
    assert inp._vks("ctrl+plus") == inp._vks("ctrl+equals") == [inp.KEYS["ctrl"], 0xBB]
    assert inp._vks("ctrl++") == [inp.KEYS["ctrl"], ord("+")]
    assert inp._vks("ctrl+-") == [inp.KEYS["ctrl"], ord("-")]


@pytest.fixture
def clip(inp, monkeypatch):
    """The local clipboard as a list of what was set, starting with the user's text."""
    board = ["user's text"]
    monkeypatch.setattr(inp, "clipboard", lambda: board[-1])
    monkeypatch.setattr(inp, "set_clipboard", board.append)
    return board


def test_paste_sets_the_clipboard_presses_ctrl_v_then_enter_and_restores(inp, clip, monkeypatch):
    monkeypatch.setattr(inp, "user32", FakeUser32([SESSION]))
    inp.paste_text(SESSION, "line 1\nline 2\n")
    assert clip == ["user's text", "line 1\r\nline 2", "user's text"]
    vks = [i.u.ki.wScan for i in inp.sent]  # FakeUser32 maps scan code = vk
    assert vks == [inp.KEYS["ctrl"], ord("V"), ord("V"), inp.KEYS["ctrl"]] + [inp.KEYS["enter"]] * 2


def test_paste_clicks_its_target_before_ctrl_v(inp, clip, monkeypatch):
    monkeypatch.setattr(inp, "user32", FakeUser32([SESSION]))
    inp.paste_text(SESSION, "func-request", focus_at=(5, 5))
    kinds = [i.type for i in inp.sent]
    assert kinds == [inp.INPUT_MOUSE] * 2 + [inp.INPUT_KEYBOARD] * 4


def test_paste_restores_the_clipboard_when_nothing_was_sent(inp, clip, monkeypatch):
    monkeypatch.setattr(inp, "user32", FakeUser32([OTHER]))
    with pytest.raises(inp.NotForeground):
        inp.paste_text(SESSION, "secret")
    assert inp.sent == [] and clip[-1] == "user's text"


def test_press_is_guarded_too(inp, monkeypatch):
    monkeypatch.setattr(inp, "user32", FakeUser32([OTHER]))
    with pytest.raises(inp.NotForeground):
        inp.press(SESSION, "enter")
    assert inp.sent == []


class FakeWatch:
    """The hooks' verdict as the sender reads it: the user's first key comes once `after`
    events have been sent; entered and left are recorded."""

    def __init__(self, sent: list[object], after: int | None) -> None:
        self.sent, self.after = sent, after
        self.log: list[str] = []

    def __call__(self) -> FakeWatch:
        return self

    def __enter__(self) -> FakeWatch:
        self.log.append(f"enter at {len(self.sent)}")
        return self

    def __exit__(self, *exc: object) -> None:
        self.log.append(f"exit at {len(self.sent)}")

    def user_seen(self) -> float | None:
        return 0.0 if self.after is not None and len(self.sent) >= self.after else None


def test_typing_stops_at_the_users_first_key_and_the_watch_ends(inp, monkeypatch):
    from jharokha.core.guard import TypingInterrupted

    monkeypatch.setattr(inp, "user32", FakeUser32([SESSION]))
    watch = FakeWatch(inp.sent, after=2 * 5)  # a down and an up per character
    text = "Get-ChildItem"
    with pytest.raises(TypingInterrupted, match=f"after 5 of {len(text)} characters, 'Get-C'"):
        inp.type_text(SESSION, text, watch=watch)
    assert len(inp.sent) == 10
    assert watch.log == ["enter at 0", "exit at 10"]  # removed on the way out


def test_typing_with_a_quiet_user_sends_everything_without_pauses(inp, monkeypatch):
    monkeypatch.setattr(inp, "user32", FakeUser32([SESSION]))
    slept: list[float] = []
    monkeypatch.setattr(inp.time, "sleep", slept.append)
    watch = FakeWatch(inp.sent, after=None)
    inp.type_text(SESSION, "a" * 40, watch=watch)
    assert len(inp.sent) == 80 and sum(slept) == pytest.approx(40 * inp.KEY_S)  # a pause a key
    assert watch.log == ["enter at 0", "exit at 80"]


def test_the_watch_starts_after_the_focus_click(inp, monkeypatch):
    monkeypatch.setattr(inp, "user32", FakeUser32([OTHER, SESSION]))
    watch = FakeWatch(inp.sent, after=None)
    inp.type_text(SESSION, "ab", focus_at=(5, 5), watch=watch)
    assert watch.log == ["enter at 2", "exit at 6"]  # the click is ours, not the user's


def test_paste_checks_for_the_user_before_its_enter(inp, clip, monkeypatch):
    from jharokha.core.guard import UserActive

    monkeypatch.setattr(inp, "user32", FakeUser32([SESSION]))
    watch = FakeWatch(inp.sent, after=0)
    with pytest.raises(UserActive, match="the rest was not sent"):
        inp.paste_text(SESSION, "Get-Date\n", watch=watch)
    assert len(inp.sent) == 4 and clip[-1] == "user's text"  # Ctrl+V, no Enter
    assert watch.log == ["enter at 0", "exit at 4"]
    inp.sent.clear()
    inp.paste_text(SESSION, "no enter", watch=watch)  # nothing after the paste to stop
    assert len(inp.sent) == 4 and watch.log[2:] == []


def test_every_send_is_noted_as_our_own_input(monkeypatch):
    from jharokha.win import input

    calls: list[str] = []

    class Sender:
        def SendInput(self, n, arr, size) -> int:  # noqa: N802, ANN001
            calls.append("send")
            return n

    monkeypatch.setattr(input, "user32", Sender())
    monkeypatch.setattr(input, "record_own_input", lambda: calls.append("own"))
    input._send(input._mouse(0))
    assert calls == ["send", "own"]


def test_an_action_holds_the_session_in_front_and_gives_it_back_once(monkeypatch):
    from jharokha.win import input

    fronts: list[int] = []
    state = {"front": OTHER}

    class User32:
        def GetForegroundWindow(self) -> int:  # noqa: N802
            return state["front"]

        def GetCursorPos(self, p: object) -> int:  # noqa: N802
            return 1

        def SetCursorPos(self, x: int, y: int) -> int:  # noqa: N802
            return 1

    def bring(hwnd: int) -> None:
        state["front"] = hwnd
        fronts.append(hwnd)

    monkeypatch.setattr(input, "user32", User32())
    monkeypatch.setattr(input, "_bring_to_front", bring)
    monkeypatch.setattr(input.time, "sleep", lambda s: None)
    with input.held(SESSION):
        for _ in range(3):
            with input._active(SESSION):
                pass
    # In once for the first scroll, back to the user's window once at the end.
    assert fronts == [SESSION, SESSION, SESSION, OTHER]
    assert state["front"] == OTHER


def test_an_action_gives_the_keyboard_back_while_it_waits(monkeypatch):
    """A session held in front through a run's wait for its echo would take the user's own
    keys, landing them after the typed command in the session's shell."""
    from jharokha.win import input

    fronts: list[int] = []
    state = {"front": OTHER}

    class User32:
        def GetForegroundWindow(self) -> int:  # noqa: N802
            return state["front"]

        def GetCursorPos(self, p: object) -> int:  # noqa: N802
            return 1

        def SetCursorPos(self, x: int, y: int) -> int:  # noqa: N802
            return 1

    def bring(hwnd: int) -> None:
        state["front"] = hwnd
        fronts.append(hwnd)

    monkeypatch.setattr(input, "user32", User32())
    monkeypatch.setattr(input, "_bring_to_front", bring)
    monkeypatch.setattr(input.time, "sleep", lambda s: None)
    input.release(SESSION)  # outside an action: nothing to give back
    assert fronts == []
    with input.held(SESSION):
        with input._active(SESSION):
            pass
        input.release(SESSION)
        assert state["front"] == OTHER
        input.release(SESSION)  # once is enough
        with input._active(SESSION):
            pass
        assert state["front"] == SESSION
    assert fronts == [SESSION, OTHER, SESSION, OTHER] and state["front"] == OTHER


def test_the_executor_gives_the_window_back_on_its_first_wait_after_an_input(monkeypatch):
    from jharokha.core import apps
    from jharokha.core.executor import SessionExecutor
    from jharokha.core.screen import Screen
    from jharokha.core.session import Session

    from .conftest import FakeSource

    released: list[str] = []

    class Releasing(FakeSource):
        def release(self, w) -> None:  # noqa: ANN001
            released.append(w.title)

    src = Releasing([("hello", 10, 10)])
    ex = SessionExecutor(Session(Screen(src), apps.load(None)))
    monkeypatch.setattr("jharokha.core.executor.time.sleep", lambda s: None)
    ex.wait(0.1)  # nothing sent yet: nothing to give back
    assert released == []
    ex.press("escape")
    ex.wait(0.1)
    ex.wait(0.1)
    assert released == [src.title]


class LockedUser32(FakeUser32):
    """Windows keeps the foreground on the user's window: SetForegroundWindow fails."""

    def SetForegroundWindow(self, hwnd: int) -> int:  # noqa: N802
        return 0

    def GetWindowThreadProcessId(self, hwnd: int, pid: object) -> int:  # noqa: N802
        return 7

    def AttachThreadInput(self, a: int, b: int, attach: bool) -> int:  # noqa: N802
        return 1


def test_taking_the_foreground_from_a_locked_window_sends_it_no_key(inp, monkeypatch):
    """The input that earns the foreground goes to the window in front, the user's: a
    pointer move, never a key. When Windows still refuses, nothing more is tried and the
    input fails not_foreground with no key sent."""

    class Kernel32:
        def GetCurrentThreadId(self) -> int:  # noqa: N802
            return 9

    monkeypatch.setattr(inp, "user32", LockedUser32([OTHER]))
    monkeypatch.setattr(inp, "kernel32", Kernel32())
    inp._bring_to_front(SESSION)
    assert inp.sent and all(i.type == inp.INPUT_MOUSE for i in inp.sent)
    assert all(i.u.mi.dwFlags == inp.MOUSEEVENTF_MOVE for i in inp.sent)
    assert all((i.u.mi.dx, i.u.mi.dy) == (0, 0) for i in inp.sent)
    inp.sent.clear()
    with pytest.raises(inp.NotForeground):
        inp.press(SESSION, "escape")
    assert inp.sent == []


def test_a_chord_is_checked_at_its_own_keys(inp, monkeypatch):
    """The session can lose the front between the check before an action's keys and a
    chord sent later (a paste's Escape for a terminal's question): no key goes then."""
    monkeypatch.setattr(inp, "user32", FakeUser32([OTHER]))
    with pytest.raises(inp.NotForeground):
        inp._chord(SESSION, inp._vks("escape"))
    assert inp.sent == []


def test_a_pastes_escape_goes_only_to_the_session(inp, clip, monkeypatch):
    monkeypatch.setattr(inp, "user32", FakeUser32([SESSION, OTHER]))
    with pytest.raises(inp.NotForeground):
        inp.paste_line(SESSION, "Get-Date", lambda: True, lambda: (5, 5), timeout_s=1)
    vks = [i.u.ki.wScan for i in inp.sent]
    assert vks == [inp.KEYS["ctrl"], ord("V"), ord("V"), inp.KEYS["ctrl"]]  # no Escape
    assert clip[-1] == "user's text"
