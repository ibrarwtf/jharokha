"""A passive ledger of what the session showed, so an agent asks "what happened since
14:00" once instead of looking again and again. Written by jharokha alone, no model
involved, and only with a directory given (`--ledger DIR`).

A watcher thread takes a frame about once a second and compares it with the one before;
an unchanged screen costs that comparison and writes nothing. Once the screen has changed
and then held still for a look, it is read, only the app's focus region when nothing else
changed, and what it shows becomes events, not screenshots:

- focus: the app in front and its title (a chat's name, a terminal tab, a browser page's
  title and host), when that changes
- terminal: each command terminal.run ended, from its result (the command, ok and exit
  code, its last lines), and each other command a prepared tab ended (core.shell's state
  rows): the command when it is on screen, ok and exit code, its last lines
- teams: each message seen in a thread (chat, sender, time, text), once; the chat as the
  header names it, by its people-map id when the map knows it
- job: what jharokha's own act and do calls did and how they ended
- gap: a time the ledger was paused

Not kept: images, a page's text, unchanged screens, a lock screen, a minimized window.
The watcher only reads: no input, no lease, nothing brought forward. It shares the window
with the tools through a Gate: it never starts while a call runs, and a call that comes
during a look has the look stop at its next step.

Storage is one JSON lines file, ledger.jsonl: appended to, read whole (a day is a few
hundred kilobytes), and rewritten without the entries past the retention time. A file
`PAUSE` in the directory pauses it without a restart: nothing is read or written while
it is there, and one gap entry says so afterwards. The file lives as long as the server
that writes it: removed when that server starts and when it stops, so what a screen showed
is never left on disk for a later run."""

from __future__ import annotations

import contextlib
import difflib
import functools
import hashlib
import json
import os
import re
import threading
import time
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, cast

from jharokha.core import glyphs, listread, readers
from jharokha.core import shell as sh
from jharokha.core.locate import row_texts, unwrapped
from jharokha.core.models import Box, Frame, Line, Word, inside, union, within
from jharokha.core.screen import Screen, ScreenError, Source
from jharokha.core.session import Session, Where
from jharokha.core.text import clean, fold, looks_locked, reading_order, wrap_untrusted
from jharokha.core.watch import changed_bbox

FILE = "ledger.jsonl"
PAUSE = "PAUSE"
RETENTION_H = 48.0
EXPIRE_EVERY_S = 600.0
PERIOD_S = 1.0
QUIET_S = 1.0  # after a call ends: the agent's next call usually follows within this
CAP = 6000  # characters a recent() answer holds
TEXT = 400  # characters of a message or a command kept
LAST_LINES = 3
SAME_TITLE = 0.8  # titles this alike are one title read twice by OCR


def _key(*parts: str) -> str:
    return hashlib.blake2b("|".join(parts).encode("utf-8"), digest_size=8).hexdigest()


def _cut(s: str, n: int = TEXT) -> str:
    s = " ".join(clean(s).split())
    return s if len(s) <= n else s[: n - 1] + "…"


class Store:
    """The ledger file: entries appended once each (by key), expired after retention_s,
    nothing written while paused. Safe to share between the watcher and the tools."""

    def __init__(
        self,
        directory: str | os.PathLike[str],
        retention_s: float = RETENTION_H * 3600,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.dir = Path(directory)
        self.path = self.dir / FILE
        self.retention_s = retention_s
        self.clock = clock
        self._lock = threading.Lock()
        self._keys: set[str] = set()
        self._paused_at: float | None = None
        self._expired_at = 0.0
        self._closed = False
        self.dir.mkdir(parents=True, exist_ok=True)
        self.expire()

    def clear(self, close: bool = False) -> None:
        """Removes the file; with close, nothing is written after it either (a look that
        was under way when the server stopped would put the file back)."""
        with self._lock:
            self._closed = self._closed or close
            self._keys.clear()
            for path in (self.path, self.path.with_suffix(".tmp")):
                with contextlib.suppress(OSError):
                    path.unlink(missing_ok=True)

    def paused(self) -> bool:
        """Whether the PAUSE file is there; leaving the pause writes one gap entry."""
        on = (self.dir / PAUSE).exists()
        with self._lock:
            now = self.clock()
            if on and self._paused_at is None:
                self._paused_at = now
            elif not on and self._paused_at is not None and not self._closed:
                self._write({"t": now, "kind": "gap", "from": self._paused_at})
                self._paused_at = None
        return on

    def add(self, entry: Mapping[str, Any], key: str | None = None) -> bool:
        """Appends entry, stamped now, unless paused or its key was written already."""
        if self.paused():
            return False
        with self._lock:
            if self._closed:
                return False
            if key is not None:
                if key in self._keys:
                    return False
                self._keys.add(key)
            rec = {"t": round(self.clock(), 3), **entry} | ({"k": key} if key else {})
            self._write(rec)
        if self.clock() - self._expired_at >= EXPIRE_EVERY_S:
            self.expire()
        return True

    def _write(self, rec: Mapping[str, Any]) -> None:
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False, separators=(",", ":")) + "\n")

    def _read(self) -> list[dict[str, Any]]:
        try:
            text = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return []
        out = []
        for line in text.splitlines():
            with contextlib.suppress(ValueError):
                rec = json.loads(line)
                if isinstance(rec, dict) and isinstance(rec.get("t"), int | float):
                    out.append(rec)
        return out

    def entries(self, since: float = 0.0) -> list[dict[str, Any]]:
        """The entries from since on, within the retention time, oldest first."""
        floor = max(since, self.clock() - self.retention_s)
        with self._lock:
            got = self._read()
        return sorted((e for e in got if e["t"] >= floor), key=lambda e: e["t"])

    def expire(self) -> None:
        """Rewrites the file without the entries past the retention time."""
        with self._lock:
            now = self.clock()
            self._expired_at = now
            got = self._read()
            kept = [e for e in got if e["t"] >= now - self.retention_s]
            self._keys = {e["k"] for e in kept if isinstance(e.get("k"), str)}
            if len(kept) == len(got):
                return
            tmp = self.path.with_suffix(".tmp")
            with tmp.open("w", encoding="utf-8") as f:
                for e in kept:
                    f.write(json.dumps(e, ensure_ascii=False, separators=(",", ":")) + "\n")
            os.replace(tmp, self.path)


class Gate:
    """Keeps the watcher off the window while a tool call runs: a look starts only with no
    call running and QUIET_S after the last one ended; a call that comes during a look waits
    for it, and the look stops at its next step (wanted)."""

    def __init__(self, clock: Callable[[], float] = time.monotonic, quiet_s: float = QUIET_S):
        self.clock, self.quiet_s = clock, quiet_s
        self._cv = threading.Condition()
        self._calls = 0
        self._looking = False
        self._ended = float("-inf")

    @contextlib.contextmanager
    def call(self) -> Iterator[None]:
        with self._cv:
            self._calls += 1
            while self._looking:
                self._cv.wait()
        try:
            yield
        finally:
            with self._cv:
                self._calls -= 1
                self._ended = self.clock()
                self._cv.notify_all()

    def wanted(self) -> bool:
        """Whether a call is waiting for the look to end."""
        return self._calls > 0

    @contextlib.contextmanager
    def look(self) -> Iterator[bool]:
        with self._cv:
            ok = (
                not self._calls and not self._looking and self.clock() - self._ended >= self.quiet_s
            )
            if ok:
                self._looking = True
        try:
            yield ok
        finally:
            if ok:
                with self._cv:
                    self._looking = False
                    self._cv.notify_all()


class Yielded(Exception):
    """A tool call came: the look stops, and the screen is read again later."""


@dataclass
class Sight:
    """What one settled frame showed, as the ledger keeps it."""

    app: str | None
    view: str | None = None
    title: str = ""
    host: str = ""
    commands: list[dict[str, Any]] = field(default_factory=list)
    messages: list[dict[str, Any]] = field(default_factory=list)
    partial: bool = False  # only the focus region was read: app and title are the last ones


# The input row under a state row (core.shell), and a line the `jk` filter numbered.
_INPUT = re.compile(r"^[>v≥]\s?(.*)$")
_NUMBERED = re.compile(r"^\s{0,3}\d+(?: (.*))?$")
# What terminal.run types around a command (core.shell.wrapped), and the lines that page
# its output again (core.shell.page): all of them pipe into `jk`.
_WRAPPED = re.compile(r"^(?:cls;\s*)?\.\s*\{\s*(.*?)\s*\}\s*2>&1\s*\|\s*Out-String.*$")
_OWN = re.compile(r"^cls;|\|\s*jk\b")
_NUMBER = re.compile(r"^\s{0,4}(\d+)(?: |$)")


def _jk(rows: list[str]) -> bool:
    """Whether rows are output the `jk` filter numbered: most rows carry a number, one up
    from the last (a wrapped row carries none). One number among other rows can be any
    output's."""
    ns = [int(m[1]) for r in rows if (m := _NUMBER.match(r))]
    enough = 2 * len(ns) >= len(rows) > 0 and len(ns) >= min(2, len(rows))
    return enough and all(b == a + 1 for a, b in zip(ns, ns[1:], strict=False))


def commands(rows: list[str]) -> list[dict[str, Any]]:
    """Each command a prepared tab shows ended: the state row that ended it (its counter,
    date and time key it), ok and exit code, the command when its own prompt is still on
    screen (a run that cleared the screen leaves only its output), and its last lines.
    own: jharokha typed it (terminal.run, a page of its output), whose result says more
    than the screen: the command, which the cleared screen no longer shows."""
    ps = sh.prompts(rows)
    out = []
    for i, q in enumerate(ps):
        p = ps[i - 1] if i else None
        body = rows[p.row + 1 if p else 0 : q.row]
        command = None
        own = False
        if p is not None:
            m = _INPUT.match(body[0]) if body else None
            if not m:
                continue
            command, body = m[1].strip(), body[1:]
            own = bool(_OWN.search(command))
            if w := _WRAPPED.match(command):
                command = w[1]
        shown = [r for r in body if r.strip()]
        # terminal.setup clears the screen and prints the glyph alphabet.
        setup = any(r.strip().startswith(glyphs.ALPHABET[1][:12]) for r in shown)
        own = own or (command is None and (_jk(shown) or setup))
        if shown and all(_NUMBERED.match(r) for r in shown):
            shown = [(_NUMBERED.match(r) or [None, ""])[1] or "" for r in shown]
            shown = [r for r in shown if r.strip()]
        if not command and not shown:
            continue
        out.append(
            {
                "key": _key("terminal", str(q.n), q.date, q.time),
                "command": _cut(command, TEXT) if command else None,
                "ok": q.ok,
                "code": q.code,
                "ended": q.time,
                "last": [_cut(r, 160) for r in shown[-LAST_LINES:]],
                "own": own,
            }
        )
    return out


def _text_of(lines: list[Line]) -> str:
    return _cut(" ".join(ln.text for ln in reading_order(lines)), 120)


def _tabs(lines: list[Line]) -> list[Line]:
    """Each tab's title on its own: OCR joins neighbouring tabs into one line, split at the
    close buttons (`X`) between them."""
    out: list[Line] = []
    for ln in lines:
        part: list[Word] = []
        for w in (*ln.words, None):
            if w is None or w.text in _CLOSE:
                if part:
                    text = " ".join(x.text for x in part)
                    out.append(Line(text, union(x.box for x in part), tuple(part)))
                part = []
            else:
                part.append(w)
        if not ln.words:
            out.append(ln)
    return [ln for ln in out if ln.text.strip(" +")]


_CLOSE = {"X", "x", "×", "+"}


def _browser_tab(frame: Frame, lines: list[Line], box: Box) -> str:
    """The selected tab's title: the tab whose background is the toolbar's colour (the
    pixels just under the strip), as browsers draw the selected one."""
    tabs = _tabs(lines)
    if not tabs:
        return ""
    img = frame.image()
    below = min(frame.height - 1, box[1] + box[3] + 4)

    def off(ln: Line) -> int:
        x, y, w, h = ln.box
        bx = max(0, x - 4)
        a = img.getpixel((bx, min(frame.height - 1, y + h // 2)))
        b = img.getpixel((min(frame.width - 1, x + w // 2), below))
        assert isinstance(a, tuple) and isinstance(b, tuple)
        return sum(abs(int(u) - int(v)) for u, v in zip(a[:3], b[:3], strict=True))

    return _cut(min(tabs, key=off).text.strip(" ,'"), 120)


def _terminal_tab(frame: Frame, lines: list[Line]) -> str:
    """The selected tab's title in a dark Windows Terminal (core.front.strip)."""
    from jharokha.core import front  # numpy: imported late, as the server does

    s = front.strip(frame)
    if s is None:
        return ""
    x0 = s.left + s.selected * s.width
    mine = [
        ln
        for ln in lines
        if s.top - 2 <= ln.box[1] + ln.box[3] // 2 <= s.bottom + 2
        and x0 <= ln.box[0] + ln.box[2] // 2 < x0 + s.width
    ]
    return _text_of(mine)


def look(
    session: Session,
    frame: Frame,
    changed: Box | None = None,
    wanted: Callable[[], bool] = lambda: False,
) -> Sight | None:
    """What frame shows, read as little as needed: only the focus region of the app last
    seen when the change lies inside it, else the whole screen. None on a lock screen.
    Raises Yielded when wanted() says a tool call is waiting."""
    screen = session.screen
    last = session.last
    focus = session.focus_box(last) if last is not None else None
    partial = bool(last and focus and changed and within(changed, focus[1]))
    if partial:
        assert focus is not None
        region = screen.lines(frame, focus[1])
        at = session.around(frame, focus[1], region, lambda: screen.lines(frame, None))
        lines = at.lines
    else:
        lines = screen.lines(frame, None)
        at = session.where(frame, lines)
    if looks_locked(lines):
        return None
    ident = at.ident
    sight = Sight(ident.app, ident.view, partial=partial)
    if ident.app is None or ident.view is None:
        return sight
    if wanted():
        raise Yielded
    app, view = ident.app, ident.view
    if app == "terminal":
        if not partial:
            sight.title = _terminal_tab(frame, lines)
        if wanted():
            raise Yielded
        rows = _shell_rows(session, at, lines)
        sight.commands = commands(rows) if rows else []
    elif app == "teams":
        sight.title = "" if partial else _header_chat(session, at, lines)
        sight.messages = _items(session, at, "thread", lines)
    elif app == "browser" and not partial:
        placed = session.place(at, app, view, "tabs")
        if placed:
            sight.title = _browser_tab(frame, inside(lines, placed[0]), placed[0])
        url = ident.facts.get("url", "")
        # OCR adds a letter in front of the scheme at times (`Jhttps://`).
        m = re.match(r"(?:\S*?://)?([^/\s]+)", url.strip())
        sight.host = _cut(m[1], 80) if m else ""
    return sight


def _shell_rows(session: Session, at: Where, lines: list[Line]) -> list[str] | None:
    placed = session.place(at, "terminal", at.ident.view or "", "body")
    if placed is None:
        return None
    box = placed[0]
    shaped = session.shape(at, lines, box)
    return sh.split(unwrapped(inside(shaped, box), box[0] + box[2]))


def _header_chat(session: Session, at: Where, lines: list[Line]) -> str:
    """The open chat as the header shows it: its people-map id when the map knows it (as
    the teams actions name a chat), else its name. The header region placed on its pane
    also holds the window's title bar above the name, and in a narrow window the thread's
    tabs on a row of their own below it."""
    app, view = at.ident.app or "", at.ident.view or ""
    placed = session.place(at, app, view, "header")
    if placed is None:
        return ""
    reg = session.catalog.apps[app].views[view].regions["header"]
    rows = [r for r in row_texts(inside(lines, placed[0])) if not _TITLE_BAR.search(r)]
    rows = [r for r in rows if not reg.banner or fold(r) != fold(reg.banner)]
    people = session.catalog.people
    named = [
        (bool(_TABS.search(r)), bool(cid), i, cid or _cut(n, 120))
        for i, r in enumerate(rows)
        if (n := _chat(r))
        for cid in [people.chat_in(n) or people.chat_in(r)]
    ]
    # The row with the tabs is the name's; else the lowest a chat of the map is named on
    # (a tooltip may hang below the name), else the lowest: the title bar is above it.
    return max(named)[3] if named else ""


def _items(session: Session, at: Where, name: str, lines: list[Line]) -> list[dict[str, Any]]:
    """A thread region's messages, as the region's reader makes them (core.readers),
    with the people map when apps.toml has one; items cut at the region's top are left
    for a read that shows them whole."""
    app, view = at.ident.app or "", at.ident.view or ""
    reg = session.catalog.apps[app].views[view].regions.get(name)
    placed = session.place(at, app, view, name) if reg else None
    if reg is None or placed is None:
        return []
    inner = session.nested(at, app, view, name)
    its = readers.items(reg.reader, lines, placed[0], reg.kind, inner, at.frame)
    its = readers.mapped(its, session.catalog.people, datetime.now())
    out = []
    for it in its:
        if not isinstance(it, listread.Item) or it.cut:
            continue
        k = listread.item_key(it)
        if it.kind == "message":
            sender = it.who or it.sender or ("me" if it.own else "")
            text = _cut(it.text)
            if not sender or not text:
                # The rest of a message whose header is above the thread's top, or a picture:
                # kept when a read shows who wrote it, and what.
                continue
            out.append({"key": k, "sender": _cut(sender, 80), "time": it.clock or it.time})
            out[-1]["text"] = text
    return out


# The thread's tabs beside a chat's name in its header (`Chat  Shared  Notes  +1`), or
# their count alone when the window is narrow (`Chat +4`).
_TABS = re.compile(r"\s*\bChat\s+(?:Shared|Files|Notes|Photos|Recap|Join|\+\d+)\b.*$", re.I)
# A row of tabs alone, an icon read as a letter in front (`@ Chat`) or its menu's arrow
# after it (`Chat v`).
_TAB_ROW = re.compile(r"^\S{0,2}\s*Chat(?:\s+\S{1,2})?$", re.I)
# The window's title bar ends at its close button, read as a letter.
_TITLE_BAR = re.compile(r"\s[xX×]$|^[xX×]$")
# The rename pencil after a group's count (`+2 (2`, `+2 42`), or alone (`(2`).
_PENCIL = re.compile(r"(?:(?<=\+\d)|(?<=\+\d\d))\s+\S{1,3}$|\s+\(\S?$")


def _chat(header: str) -> str:
    """A chat's name from its header row: the tabs after it cut off, with the rename
    pencil OCR reads as a bracket and a digit (`(2`), a presence icon or an avatar's
    initials in front, and an avatar's initials or a digit read alone dropped."""
    if _TAB_ROW.match(header.strip()):
        return ""
    name = _PENCIL.sub("", _TABS.sub("", header)).strip(" (")
    # A group's count follows a comma (`Ana Ald…, +2`), which OCR drops at times; without
    # it the name reads as the person's.
    name = re.sub(r"(?<=[^,\s])\s+(\+\d+)$", r", \1", name)
    words = name.split()
    if len(words) > 1 and (len(words[0].strip("()")) <= 1 or _initials(words[0], words[1:])):
        name = " ".join(words[1:])
    return "" if len(name) <= 2 else name


def _initials(head: str, rest: list[str]) -> bool:
    """Whether head is an avatar's initials of the name rest: its first letter and the
    first letter of a later word (`FK Fay Kerr`); a name's own short first word is not."""
    first = [w[0] for w in rest if w[:1].isalpha()]
    return (
        len(head) == 2
        and head.isupper()
        and bool(first)
        and head[0] == first[0].upper()
        and head[1] in (c.upper() for c in first[1:])
    )


def _alike(a: str, b: str) -> bool:
    a, b = fold(a), fold(b)
    return a == b or difflib.SequenceMatcher(None, a, b).ratio() >= SAME_TITLE


class Observer:
    """The path a frame takes once captured: compared with the last one, read once the
    screen has changed and then held still, and what it showed written to the store."""

    def __init__(self, session: Session, store: Store) -> None:
        self.session, self.store = session, store
        self.prev: Frame | None = None
        self.dirty: Box | None = None  # where the screen changed since the last read
        self.focus: tuple[str, str] | None = None  # the app and title written last

    def lost(self) -> None:
        """The window could not be seen (minimized, gone, locked, paused): the next frame
        is read whole and its focus written again."""
        self.prev, self.dirty, self.focus = None, None, None

    def frame(self, frame: Frame, wanted: Callable[[], bool] = lambda: False) -> str:
        """What the frame cost: same, moving, read, locked or yielded."""
        bb = changed_bbox(self.prev, frame)
        self.prev = frame
        if bb is not None:
            self.dirty = bb if self.dirty is None else union([self.dirty, bb])
            return "moving"
        if self.dirty is None:
            return "same"
        changed, self.dirty = self.dirty, None
        try:
            sight = look(self.session, frame, changed, wanted)
        except Yielded:
            self.dirty = changed
            return "yielded"
        if sight is None:
            self.focus = None
            return "locked"
        self.saw(sight)
        return "read"

    def saw(self, sight: Sight) -> int:
        """Writes what sight holds that is new; how many entries."""
        n = 0
        app = sight.app or "unknown"
        # A screen no app definition knows (a menu, a preview over the taskbar) names nothing
        # and passes: it is not written, and the app it was over is not written again.
        if not sight.partial and not (sight.app == "generic" and not sight.title):
            here = (f"{app}.{sight.view}" if sight.view else app, sight.title)
            if self.focus is None or self.focus[0] != here[0] or not _alike(self.focus[1], here[1]):
                entry = {"kind": "focus", "app": app, "view": sight.view, "title": sight.title}
                if sight.host:
                    entry["host"] = sight.host
                n += self.store.add(entry)
                self.focus = here
        title = self.focus[1] if self.focus else ""
        for c in sight.commands:
            if c["own"]:
                continue  # its job entry has it, from the run's result
            e = {k: v for k, v in c.items() if k not in ("key", "own")}
            e |= {"kind": "terminal", "app": app}
            n += self.store.add(e | {"tab": title}, c["key"])
        for m in sight.messages:
            e = {k: v for k, v in m.items() if k != "key"}
            n += self.store.add(
                e | {"kind": "teams", "app": app, "chat": title},
                # Not by the chat: its name in the header reads differently from look to look.
                _key("teams", m["key"]),
            )
        return n


class Watcher:
    """The thread: a frame a period, through the observer, between tool calls."""

    def __init__(
        self,
        observer: Observer,
        gate: Gate,
        grab: Callable[[], Frame],
        period_s: float = PERIOD_S,
    ) -> None:
        self.observer, self.gate, self.grab, self.period_s = observer, gate, grab, period_s
        self._stop = threading.Event()
        self.errors = 0

    def step(self) -> str:
        if self.observer.store.paused():
            self.observer.lost()
            return "paused"
        with self.gate.look() as ok:
            if not ok:
                return "busy"
            try:
                f = self.grab()
            except ScreenError as e:
                self.observer.lost()
                return e.code
            return self.observer.frame(f, self.gate.wanted)

    def run(self) -> None:
        while not self._stop.is_set():
            start = time.monotonic()
            try:
                self.step()
            except Exception:  # noqa: BLE001
                # A reader failing on one odd screen must not end the ledger for the session.
                self.errors += 1
                self.observer.lost()
            self._stop.wait(max(0.05, self.period_s - (time.monotonic() - start)))

    def start(self) -> threading.Thread:
        t = threading.Thread(target=self.run, name="jharokha-ledger", daemon=True)
        t.start()
        return t

    def stop(self) -> None:
        self._stop.set()


class _Yielding:
    """The source as the watcher uses it: the second engine's reads (a terminal's unknown
    cells, seconds for a fresh screen) go a few boxes at a time and stop for a tool call
    (Yielded), which would otherwise wait for all of them."""

    STEP = 8

    def __init__(self, source: Source, wanted: Callable[[], bool]) -> None:
        self._source, self._wanted = source, wanted

    def __getattr__(self, name: str) -> Any:
        return getattr(self._source, name)

    def reread(self, frame: Frame, boxes: list[Box], margin: float = 0.5) -> list[str]:
        out: list[str] = []
        for i in range(0, len(boxes), self.STEP):
            if self._wanted():
                raise Yielded
            out += self._source.reread(frame, boxes[i : i + self.STEP], margin)
        return out


class Ledger:
    """The store, the gate the tools share with the watcher, and the watcher itself."""

    def __init__(
        self,
        directory: str | os.PathLike[str],
        retention_h: float = RETENTION_H,
        watch: bool = True,
    ) -> None:
        self.store = Store(directory, retention_h * 3600)
        self.gate = Gate()
        self.watch = watch
        self.watcher: Watcher | None = None
        if watch:
            # A server killed outright never ran close: its file is still there.
            self.store.clear()

    def close(self) -> None:
        """The server is stopping: the watcher ends and the file goes with it."""
        if self.watcher is not None:
            self.watcher.stop()
        if self.watch:
            self.store.clear(close=True)

    def start(self, source: Source, session: Session, window_title: str | None) -> None:
        """Starts the watcher over its own Screen and Session (its own caches, last identity
        and capture-free, so a tool's never change under it); session gives the catalog and
        the terminal glyphs it has learnt."""
        if not self.watch or self.watcher is not None:
            return
        mine = Session(Screen(cast(Source, _Yielding(source, self.gate.wanted))), session.catalog)
        # The terminal's glyphs and grids are facts about pixels, learnt once (terminal.setup
        # teaches the font): without them every cell of a fresh read goes to the second
        # engine, seconds a screen. Shared, never used at once: the gate.
        mine._stores = session._stores  # noqa: SLF001
        mine._grids = session._grids  # noqa: SLF001

        def grab() -> Frame:
            return mine.screen.frame(window_title)[1]

        self.watcher = Watcher(Observer(mine, self.store), self.gate, grab)
        self.watcher.start()

    def around(self, fn: Callable[..., Any]) -> Callable[..., Any]:
        """fn run with the watcher kept off, and a job entry for what an input call did."""

        @functools.wraps(fn)
        def inner(*a: Any, **kw: Any) -> Any:
            with self.gate.call():
                try:
                    result = fn(*a, **kw)
                except ScreenError as e:
                    self._job(fn.__name__, kw, None, e.code)
                    raise
            self._job(fn.__name__, kw, result, None)
            return result

        return inner

    def _job(self, tool: str, args: Mapping[str, Any], result: Any, code: str | None) -> None:
        text = getattr(result, "content", None)
        if isinstance(text, list) and text:
            if getattr(result, "is_error", False):
                code = str(getattr(text[0], "text", "")).partition(":")[0] or "error"
            text = str(getattr(text[0], "text", ""))
        entry = job(tool, args, text if isinstance(text, str) else result, code)
        if entry is not None:
            self.store.add(entry)


_ARG = ("command", "chat", "url", "path", "folder", "name", "tab")


def job(tool: str, args: Mapping[str, Any], result: Any, code: str | None) -> dict[str, Any] | None:
    """One line of what an act or do call did: the action or input, its main argument (a
    typed text only by its length), and how it ended."""
    text = result if isinstance(result, str) else ""
    if tool == "jharokha_do":
        if args.get("dry_run"):
            return None
        action = str(args.get("action", ""))
        given = args.get("args") or {}
        what = next((str(given[k]) for k in _ARG if isinstance(given, dict) and given.get(k)), "")
        if isinstance(given, dict) and isinstance(given.get("text"), str):
            what = (what + " " if what else "") + f"({len(given['text'])} chars)"
        if code is None:
            ok = re.search(r"\bok=(true|false)", text)
            exit_code = re.search(r'"exit_code":\s*(-?\d+)', text)
            failed = re.search(r'"code":\s*"(\w+)"', text)
            ended = "ok" if ok and ok[1] == "true" else (failed[1] if failed else "failed")
            code = ended + (f" exit={exit_code[1]}" if exit_code else "")
        app = action.partition(".")[0]
        if action == "terminal.run" and (ran := _ran(text)) is not None:
            return {"kind": "terminal", "app": app, "by": "jharokha", "command": _cut(what)} | ran
        what = _cut(what, 200)
        return {"kind": "job", "app": app, "did": f"do {action}", "what": what, "result": code}
    if tool == "jharokha_act":
        op = str(args.get("op", ""))
        target = args.get("target")
        what = json.dumps(target, ensure_ascii=False) if target is not None else ""
        if args.get("keys"):
            what += f" {args['keys']}"
        if isinstance(args.get("text"), str):
            what += f" ({len(args['text'])} chars)"
        now = re.search(r"\bnow=(\w+)", text)
        app = str(args.get("expect") or (now[1] if now else "")).partition(".")[0] or None
        what = _cut(what.strip(), 200)
        code = code or "sent"
        return {"kind": "job", "app": app, "did": f"act {op}", "what": what, "result": code}
    return None


def _ran(text: str) -> dict[str, Any] | None:
    """How a command terminal.run ran ended, from its result: ok, exit code and its last
    lines; None when it did not end (refused, still running)."""
    m = re.search(r"\{.*\}", text, re.S)
    try:
        got = json.loads(m[0]) if m else None
    except ValueError:
        return None
    if not isinstance(got, dict) or not isinstance(got.get("exit_code"), int):
        return None
    fields = got.get("fields")
    fields = fields if isinstance(fields, dict) else {}
    output = [str(x) for x in got.get("output") or [] if str(x).strip()]
    return {
        "ok": bool(fields.get("ok", got["exit_code"] == 0)),
        "code": got["exit_code"],
        "last": [_cut(r, 160) for r in output[-LAST_LINES:]],
    }


def parse_since(since: str | int | float | None, now: datetime) -> datetime:
    """since as a time: minutes ago (a number, or '90m', '2h'), a clock time today ('14:00',
    '14:00:30'; yesterday's when that is still to come) or 'YYYY-MM-DD HH:MM'. Default: an
    hour ago."""
    if since is None or since == "":
        return now - timedelta(hours=1)
    if isinstance(since, int | float):
        return now - timedelta(minutes=float(since))
    s = since.strip().lower()
    if m := re.fullmatch(r"(\d+(?:\.\d+)?)\s*(m|min|mins|minutes|h|hours?)?(?:\s+ago)?", s):
        n = float(m[1])
        return now - (timedelta(hours=n) if (m[2] or "m").startswith("h") else timedelta(minutes=n))
    if m := re.fullmatch(r"(?:(\d{4}-\d\d-\d\d)[ t])?(\d{1,2}):(\d\d)(?::(\d\d))?", s):
        day = datetime.strptime(m[1], "%Y-%m-%d") if m[1] else now
        at = day.replace(hour=int(m[2]), minute=int(m[3]), second=int(m[4] or 0), microsecond=0)
        if not m[1] and at > now:
            at -= timedelta(days=1)
        return at
    raise ValueError(f"since is a clock time like '14:00', minutes ago like 30, or '2h': {since!r}")


def line(e: Mapping[str, Any], now: datetime) -> str:
    """One entry as one compact line."""
    t = datetime.fromtimestamp(e["t"])
    stamp = t.strftime("%H:%M:%S") if t.date() == now.date() else t.strftime("%m-%d %H:%M:%S")
    kind = e.get("kind", "")
    if kind == "focus":
        where = f"{e.get('app')}.{e['view']}" if e.get("view") else str(e.get("app"))
        title = f' "{e["title"]}"' if e.get("title") else ""
        host = f" ({e['host']})" if e.get("host") else ""
        return f"{stamp} focus {where}{title}{host}"
    if kind == "terminal":
        tab = f"[{e['tab']}] " if e.get("tab") else ""
        tab = f"(jharokha) {tab}" if e.get("by") == "jharokha" else tab
        cmd = f"> {e['command']}" if e.get("command") else "(command off screen)"
        status = f"ok={str(e.get('ok')).lower()} exit={e.get('code')}"
        last = "".join(f" | {x}" for x in e.get("last") or [])
        return f"{stamp} terminal {tab}{cmd} => {status}{last}"
    if kind == "teams":
        when = f" ({e['time']})" if e.get("time") else ""
        who = f"[{e.get('chat', '')}] {e.get('sender', '')}{when}"
        return f"{stamp} teams {who}: {e.get('text', '')}"
    if kind == "job":
        what = f" {e['what']}" if e.get("what") else ""
        return f"{stamp} job {e.get('did', '')}{what} -> {e.get('result', '')}"
    if kind == "gap":
        start = datetime.fromtimestamp(float(e.get("from", e["t"]))).strftime("%H:%M:%S")
        return f"{stamp} paused from {start}: nothing recorded"
    return f"{stamp} {kind}"


def recent(
    store: Store,
    since: str | int | float | None = None,
    app: str | None = None,
    text: str | None = None,
    cap: int = CAP,
    now: datetime | None = None,
) -> str:
    """The entries from since on, filtered by app and a text, as time-ordered lines up to
    cap characters; capped, it says where to go on from."""
    now = now or datetime.fromtimestamp(store.clock())
    start = parse_since(since, now)
    got = store.entries(start.timestamp())
    if app:
        got = [e for e in got if e.get("app") == app or e.get("kind") == "gap"]
    rows = [(e, line(e, now)) for e in got]
    if text:
        want = fold(text)
        rows = [(e, r) for e, r in rows if want in fold(r)]
    shown: list[str] = []
    size = 0
    for _, r in rows:
        if size + len(r) + 1 > cap and shown:
            break
        shown.append(r)
        size += len(r) + 1
    head = f"ledger since={start.strftime('%Y-%m-%d %H:%M:%S')} entries={len(rows)}"
    if store.paused():
        head += " paused=true (the PAUSE file is in the ledger directory: nothing is recorded)"
    body = wrap_untrusted("\n".join(shown) or "(nothing recorded)")
    if len(shown) < len(rows):
        # From the next entry's second on: one written in the same second as the last
        # shown comes again, which beats leaving it out.
        at = datetime.fromtimestamp(rows[len(shown)][0]["t"]).strftime("%Y-%m-%d %H:%M:%S")
        body += (
            f"\n[capped: {len(shown)} of {len(rows)} shown; call again with since='{at}' "
            "for the rest, or narrow with app or text]"
        )
    return f"{head}\n{body}"
