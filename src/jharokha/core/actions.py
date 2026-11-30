"""Actions as data. An action is a named sequence of steps an agent calls with arguments and
gets a structured result from; anyone can add one in a TOML file (apps.toml, or the file
$JHAROKHA_ACTIONS names). Built-in ones ship in jharokha/apps/actions/.

    format = 1
    [action.teams.draft]                  # the action teams.draft; its app is teams
    summary = "Type a draft into a chat's compose box; never sends."
    args.chat = { type = "text" }
    args.text = { type = "text", max_len = 2000 }

    [[action.teams.draft.step]]
    do = "click"
    target = { text = "{chat}", region = "list" }
    expect = { text = "{chat}", region = "header" }

Steps (`do`), each with `expect` (a condition that must hold after it), `unless` (a
condition under which it is skipped, checked before it: no click on a chat already open)
and `timeout_s`:

    focus     app, view, switch (by the session spot `taskbar.<app>`), else check it is in front;
              window picks one of the app's windows, tab one of a terminal's tabs by label
    click     target (a locator, core.locate), button, double; check: the result says what
              was clicked and whether the screen changed. A label the app's policy calls
              irreversible (Save, Delete on a page) needs allow="irreversible". A target
              whose text is only an argument the call left out is no target: skipped
    type      text, newline (enter | shift+enter | forbid), target to click first; or the
              placeholder of an empty field, clicked, and the first characters seen to
              replace it before the rest; plain: no line starts as auto-formatted Markdown
    fill      field (its label beside or above it, or the placeholder or text it shows;
              nth of several), text: the field from the pixels (core.elements) clicked,
              what it holds selected and replaced, the first characters seen in it before
              the rest, and the text read back from it; never a newline
    send      target (the send button) clicked once the field showing placeholder when
              empty holds text; done when it shows it again and the text's last row
              shows in region
    press     keys
    scroll    region, ticks, until (a condition), end (one marking the list's end), max;
              collect the region's items into a list (limit: at most that many, the scroll
              stops once it has them), or as = lines its text lines, each once (what stays
              put, a page's menu beside it, is not taken again); aim = "blank": the wheel
              turned over the point nearest the middle on no text or icon; home = "top":
              scrolled back up when the run ends (else a list scrolled up goes back down)
    wait      for = ready | settled, or until (a condition)
    read      region as items (by the region's reader, core.readers) or lines into a result,
              since a time (a list region); zoom reads it close; as = table: the largest
              table in it (or the one whose header holds start) as header and rows, cells
              as read, and with verify those with digits read again by the second engine,
              any it reads otherwise listed as unsure, never corrected; as = head: a
              message's header (core.readers.head) into a field
    extract   regex on a region into result fields, or a field of collected items
    repeat    times | each (a list argument) | until, max; steps inside
    run       command in the prepared shell in front (core.shell: ended by its next state
              prompt, output numbered and paged), its exit code and status; clear (cls)
              first; first = the number of its first output line; setup = true prepares
              the tab instead and learns the terminal's glyphs (core.glyphs); result =
              true waits for the last command's end; output = true pages the last
              command's output (first, count) from the shell's variable
    write_file  path, text: the text put in this machine's clipboard, written from it by
              one command and its SHA-256 checked; nothing of it typed or shown
    edit_file path, old, new: old replaced by new where it occurs exactly once, both
              through the clipboard as plain JSON; the file's new SHA-256 returned

Items are what jharokha_read format=items gives for the region (a Teams thread's
messages: sender, time, text; who and day too with a people map, mapped once the scroll
has merged its reads); `fields = { author = "sender" }` renames their fields. A
marker Windows OCR drops at 1x (it does, on Cascadia rows) is looked for again in the
rows read up close, then by the second engine, once the screen holds still.

Conditions: text, regex, gone (in region), name (a name as a header shows it: cut short
with an ellipsis, icon glyphs beside it, a letter misread; or an id of the local people
map, the chat it names under any of its names; core.actions.name_on), app,
view, ready, before (an item of a list region at or before this time), after (one past
it). A scroll's collected items keep those since a time and upto one. An empty text or
name (an optional argument left out) holds. Arguments fill `{name}` in step values; in a
regex they are escaped. Only arguments and repeat variables fill placeholders, never text
read off the screen: what is on screen goes into the result, and never becomes a step, a
click target or typed text.

The guard is core.guard's, as for the input tools, with the same codes: before every input
step the app in front must be the action's (wrong_app); a step that presses a key the
app's policy calls irreversible (Enter in Teams sends), or types a newline that is one, or
a send step, is refused before any input unless the call allows it (irreversible); and the
Source refuses input while another agent holds the window (input_leased) or someone uses
this computer (user_active). A typed newline is the policy's newline (Shift+Enter in
Teams), and typed text never carries a raw newline, so Enter is only ever a declared key.
A terminal command is none of the guard's business: its app's policy names no key."""

from __future__ import annotations

import difflib
import ntpath
import re
import tomllib
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime
from functools import cache
from importlib import resources
from typing import TYPE_CHECKING, Any, Protocol

from jharokha.core import guard, listread, readers, stitch
from jharokha.core import shell as sh
from jharokha.core.apps import GENERIC
from jharokha.core.guard import Policy
from jharokha.core.locate import (
    Hit,
    Locator,
    Miss,
    RegionInfo,
    Spot,
    field_for,
    locate,
    locator,
    row_texts,
    unwrapped,
)
from jharokha.core.models import Box, Frame, Line, Word, inside, union
from jharokha.core.people import People, lists
from jharokha.core.screen import ScreenError, Settled
from jharokha.core.text import agree, find, fold, suspect, unaccented

if TYPE_CHECKING:
    from jharokha.core.front import Strip

FORMAT = 1
NEWLINES = ("enter", "shift+enter", "forbid")
ARG_TYPES = ("text", "number", "list", "choice")
COND_KEYS = ("text", "regex", "gone", "name", "region", "app", "view", "ready", "before", "after")
COMMON = ("do", "expect", "unless", "timeout_s", "label")
INPUT = ("click", "type", "fill", "press", "scroll", "run", "write_file", "edit_file", "send")
# Refusals, where nothing more was sent: the input tools' codes (core.guard), and locked.
REFUSALS = ("wrong_app", "irreversible", "input_leased", "user_active", "locked")
# Codes of a failed step, beside the refusals, for targets and the terminal: whether
# anything was sent is in each one's reason.
FAIL_CODES = {
    "not_found": "the target, or the chat a step expected, is not on screen; candidates "
    "lists what is",
    "ambiguous": "several things on screen fit the target alike; nothing was picked",
    "not_prepared": "no JK state prompt in the tab in front; nothing was sent",
    "not_a_shell": "the tab in front runs a full-screen program (a TUI), not a shell; "
    "nothing was sent",
    "no_prompt": "no empty prompt at the bottom of the shell; nothing was sent",
    "input_pending": "the shell's input, or the field, already holds text; nothing was sent",
    "not_landed": "the first characters typed did not show in the field; nothing more was typed",
    "empty": "the field to send holds nothing; nothing was sent",
    "echo_mismatch": "the sent line did not show as sent; Escape cleared it, nothing was run",
    "still_running": "the command was sent and is still running",
    "unknown": "it was sent; whether it ended, or went out, cannot be read now",
    "edit_count": "the text to replace is not in the file exactly once; nothing was written",
    "clipboard_mismatch": "the clipboard did not reach the session as sent; nothing written",
    "path_not_found": "the folder a file was to be written in does not exist; nothing written",
    "file_not_found": "no file at the path to edit; nothing was written",
}
PARAMS: dict[str, tuple[str, ...]] = {
    "focus": ("app", "view", "switch", "spot", "window", "tab"),
    "click": ("target", "button", "double", "check"),
    "type": ("text", "newline", "target", "placeholder", "plain", "shows"),
    "fill": ("field", "text", "nth"),
    "send": ("target", "placeholder", "region"),
    "press": ("keys",),
    "scroll": (
        "region",
        "ticks",
        "max_ticks",
        "until",
        "end",
        "max",
        "collect",
        "fields",
        "exclude",
        "since",
        "upto",
        "as",
        "limit",
        "aim",
        "home",
    ),
    "wait": ("for", "until"),
    "read": (
        "region",
        "as",
        "into",
        "fields",
        "exclude",
        "since",
        "last",
        "zoom",
        "mark",
        "start",
        "verify",
    ),
    "extract": ("region", "regex", "items", "field", "pick", "into", "required", "zoom"),
    "repeat": ("times", "each", "as", "until", "max", "step"),
    "run": ("command", "region", "clear", "first", "setup", "result", "output", "count"),
    "write_file": ("path", "text", "region"),
    "edit_file": ("path", "old", "new", "region"),
}
_PLACEHOLDER = re.compile(r"\{([A-Za-z_]\w*)\}")
TIMEOUT_S = 5.0
POLL_S = 0.1
MAX_REPEAT = 50  # passes of a repeat, whatever times says
STILL_ENDS = 3  # scrolls in a row that change nothing: the end of a list
LOAD_WAIT_S = 3.0  # how long a list that stopped going back gets to load older items
# A line this short is typed: under 2 s at about 100 characters a second, what a
# paste takes to arrive and settle.
TYPE_MAX = 200
ARRIVE_S = 2.0  # for a sent line to start showing in the shell
ARRIVE_CPS = 40  # characters a second a line is given to show, at the slowest measured
STABLE_S = 1.0  # an input row unchanged this long has stopped arriving
BOTTOM_TICKS = 300  # wheel notches down that bring any view back to its newest rows
PAGE_MAX = 40  # pages of output fetched from the shell's variable at most
ROW_PX = 23  # a terminal row's pitch when the screen shows too little to measure it
GLYPHS_MIN = 60  # templates a terminal needs before its cells read without OCR
UNKNOWN_WARN = 20  # cells read by OCR in a reply, past which the result warns
AGREE_S = 0.3  # between the two looks a read of items takes
VERIFY_MAX = 160  # lines of a table read again, about 30 ms each
STRIP_OVERLAP = 40  # px two bands of a close read share: a row of text and more


class ActionError(ValueError):
    pass


# Definitions


@dataclass(frozen=True)
class Arg:
    name: str
    type: str = "text"
    required: bool = True
    default: Any = None
    pattern: str | None = None
    choices: tuple[str, ...] = ()
    max_len: int | None = None
    max: float | None = None  # of a number
    doc: str = ""


@dataclass(frozen=True)
class Step:
    kind: str
    params: dict[str, Any]
    expect: dict[str, Any] | None = None
    timeout_s: float = TIMEOUT_S
    label: str = ""
    steps: tuple[Step, ...] = ()  # a repeat's
    unless: dict[str, Any] | None = None  # skipped when this holds before it
    timeout_arg: str = ""  # the argument timeout_s comes from, per run


@dataclass(frozen=True)
class Action:
    id: str
    app: str
    summary: str
    args: dict[str, Arg]
    steps: tuple[Step, ...]
    newline: str | None = None  # a typed newline: None is the app's policy, else forbidden
    source: str = "built-in"


def _only(t: Mapping[str, Any], allowed: tuple[str, ...], where: str) -> None:
    extra = sorted(set(t) - set(allowed))
    if extra:
        raise ActionError(f"{where}: unknown key {', '.join(extra)}")


def _arg(name: str, t: Any, where: str) -> Arg:
    if not isinstance(t, dict):
        raise ActionError(f'{where} must be a table like {{ type = "text" }}')
    _only(t, ("type", "required", "default", "pattern", "choices", "max_len", "max", "doc"), where)
    kind = t.get("type", "text")
    if kind not in ARG_TYPES:
        raise ActionError(f"{where}.type must be one of {', '.join(ARG_TYPES)}")
    if "pattern" in t:
        try:
            re.compile(t["pattern"])
        except (re.error, TypeError) as e:
            raise ActionError(f"{where}.pattern must be a regex: {e}") from e
    choices = tuple(t.get("choices", ()))
    if kind == "choice" and not choices:
        raise ActionError(f"{where}: a choice needs choices")
    return Arg(
        name,
        kind,
        bool(t.get("required", "default" not in t)),
        t.get("default"),
        t.get("pattern"),
        choices,
        t.get("max_len"),
        t.get("max"),
        str(t.get("doc", "")),
    )


def _check_condition(c: Any, where: str) -> dict[str, Any]:
    if not isinstance(c, dict) or not c:
        raise ActionError(f"{where} must be a table of {', '.join(COND_KEYS)}")
    _only(c, COND_KEYS, where)
    for k in ("regex",):
        if k in c and not _PLACEHOLDER.search(c[k]):
            try:
                re.compile(c[k])
            except re.error as e:
                raise ActionError(f"{where}.{k} must be a regex: {e}") from e
    return dict(c)


def _step(t: Any, where: str, names: set[str]) -> Step:
    if not isinstance(t, dict) or "do" not in t:
        raise ActionError(f"{where} needs do = one of {', '.join(PARAMS)}")
    kind = t["do"]
    if kind not in PARAMS:
        raise ActionError(f"{where}.do must be one of {', '.join(PARAMS)}")
    _only(t, COMMON + PARAMS[kind], where)
    params = {k: v for k, v in t.items() if k not in COMMON and k != "step"}
    inner_names = set(names)
    if kind == "repeat":
        if not any(k in t for k in ("times", "each", "until")):
            raise ActionError(f"{where}: repeat needs times, each or until")
        if "each" in t:
            if t["each"] not in names:
                raise ActionError(f"{where}.each must name a list argument")
            inner_names.add(t.get("as", "item"))
        inner = t.get("step", [])
        if not isinstance(inner, list) or not inner:
            raise ActionError(f"{where}: repeat needs [[...step]] inside")
        steps = tuple(_step(s, f"{where}.step[{i}]", inner_names) for i, s in enumerate(inner))
    else:
        steps = ()
    for key in ("target",):
        if key in params:
            if not isinstance(params[key], dict):
                raise ActionError(f"{where}.{key} must be a locator table")
            try:
                locator(_sample(params[key]))
            except ValueError as e:
                raise ActionError(f"{where}.{key}: {e}") from e
    for key in ("until", "end"):
        if key in params:
            _check_condition(params[key], f"{where}.{key}")
    if "fields" in params and not (
        isinstance(params["fields"], dict)
        and all(isinstance(v, str) for v in params["fields"].values())
    ):
        raise ActionError(f'{where}.fields renames item fields, like {{ who = "sender" }}')
    for key, only in (("aim", "blank"), ("home", "top")):
        if key in params and params[key] != only:
            raise ActionError(f'{where}.{key} can only be "{only}"')
    if kind == "type" and params.get("newline", "forbid") not in NEWLINES:
        raise ActionError(f"{where}.newline must be one of {', '.join(NEWLINES)}")
    if kind == "run" and "first" in params:
        first = params["first"]
        if not (isinstance(first, int) and first > 0) and not _PLACEHOLDER.fullmatch(str(first)):
            raise ActionError(f"{where}.first must be a line number or an argument")
    for need in {
        "type": ("text",),
        "press": ("keys",),
        "click": ("target",),
        "fill": ("field", "text"),
        "send": ("target", "placeholder", "region"),
        "run": ()
        if params.get("setup") or params.get("result") or params.get("output")
        else ("command",),
        "write_file": ("path", "text"),
        "edit_file": ("path", "old", "new"),
        "read": ("region", "into"),
        "scroll": ("region",),
    }.get(kind, ()):
        if need not in params:
            raise ActionError(f"{where}: a {kind} step needs {need}")
    expect = _check_condition(t["expect"], f"{where}.expect") if "expect" in t else None
    unless = _check_condition(t["unless"], f"{where}.unless") if "unless" in t else None
    for name in _placeholders([params, expect, unless]):
        if name not in names:
            raise ActionError(f"{where}: '{{{name}}}' is not an argument of this action")
    timeout, timeout_arg = t.get("timeout_s", TIMEOUT_S), ""
    if isinstance(timeout, str) and (m := _PLACEHOLDER.fullmatch(timeout)):
        if m.group(1) not in names:
            raise ActionError(f"{where}: '{timeout}' is not an argument of this action")
        timeout, timeout_arg = TIMEOUT_S, m.group(1)
    elif not isinstance(timeout, int | float) or timeout <= 0:
        raise ActionError(f"{where}.timeout_s must be a number of seconds")
    label = str(t.get("label", ""))
    return Step(kind, params, expect, float(timeout), label, steps, unless, timeout_arg)


def _sample(t: Mapping[str, Any]) -> dict[str, Any]:
    """A locator table as it checks when parsed: a text that is only an argument stands for
    one given; a number that is one (nth, which a call may leave out) is checked when the
    step runs."""
    return {
        k: "x" if _PLACEHOLDER.fullmatch(str(v)) else v
        for k, v in t.items()
        if not (k in ("nth", "icon") and _PLACEHOLDER.fullmatch(str(v)))
    }


def _given(t: Mapping[str, Any]) -> dict[str, Any]:
    """A filled locator without the optional arguments the call left out (an empty text, a
    0 for nth): `{ text = "{text}", near = "{near}" }` is a plain text target without near,
    and a list of near texts keeps those given."""
    t = {k: [x for x in v if x != ""] if isinstance(v, list) else v for k, v in t.items()}
    out = {k: v for k, v in t.items() if v not in ("", None, []) and not (k == "nth" and v == 0)}
    if isinstance(out.get("nth"), float):
        out["nth"] = int(out["nth"])
    return out


def _left_out(raw: Mapping[str, Any], filled: Mapping[str, Any]) -> str:
    """The argument a click's target names its text by, when the call left it out (empty):
    an optional target is no target, never the centre of the region the text was looked
    for in. "" when the target names something."""
    named = [k for k in ("text", "regex", "name") if k in raw]
    if named and all(filled.get(k) == "" and _PLACEHOLDER.fullmatch(str(raw[k])) for k in named):
        return ", ".join(f"'{raw[k]}'" for k in named)
    return ""


def _placeholders(v: Any) -> set[str]:
    if isinstance(v, str):
        return set(_PLACEHOLDER.findall(v))
    if isinstance(v, dict):
        return {n for x in v.values() for n in _placeholders(x)}
    if isinstance(v, list | tuple):
        return {n for x in v for n in _placeholders(x)}
    return set()


def parse(text: str, source: str = "actions", origin: str = "local") -> dict[str, Action]:
    """The actions in one file, by id (`teams.draft`). An apps.toml's app definitions and
    calibration are left to core.apps."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as e:
        raise ActionError(f"{source}: {e}") from e
    if data.get("format") != FORMAT:
        raise ActionError(f"{source}: needs `format = {FORMAT}` at the top")
    _only(data, ("format", "action", "app", "session", "calibration", "people", "chats"), source)
    out: dict[str, Action] = {}
    for app, acts in data.get("action", {}).items():
        if not isinstance(acts, dict):
            raise ActionError(f"{source}: action.{app} must be tables")
        for name, t in acts.items():
            where = f"{source}: action.{app}.{name}"
            if not re.fullmatch(r"[A-Za-z0-9_-]+", f"{app}{name}"):
                raise ActionError(f"{where}: names are letters, digits, - or _")
            if not isinstance(t, dict):
                raise ActionError(f"{where} must be a table")
            _only(t, ("summary", "args", "step", "newline"), where)
            args = {k: _arg(k, a, f"{where}.args.{k}") for k, a in t.get("args", {}).items()}
            steps = t.get("step", [])
            if not isinstance(steps, list) or not steps:
                raise ActionError(f"{where}: needs [[{where.split(': ')[1]}.step]]")
            parsed = tuple(_step(s, f"{where}.step[{i}]", set(args)) for i, s in enumerate(steps))
            newline = t.get("newline")
            if newline is not None and newline not in NEWLINES:
                raise ActionError(f"{where}.newline must be one of {', '.join(NEWLINES)}")
            out[f"{app}.{name}"] = Action(
                f"{app}.{name}",
                app,
                str(t.get("summary", "")),
                args,
                parsed,
                newline,
                origin,
            )
    return out


@cache
def builtin() -> dict[str, Action]:
    """The actions shipped in jharokha/apps/actions/."""
    root = resources.files("jharokha") / "apps" / "actions"
    out: dict[str, Action] = {}
    for f in sorted((f for f in root.iterdir() if f.name.endswith(".toml")), key=lambda f: f.name):
        out.update(parse(f.read_text(encoding="utf-8"), f"built-in actions/{f.name}", "built-in"))
    return out


def load(*texts: str) -> dict[str, Action]:
    """Built-ins, then each local file in order; a later action replaces one of its id."""
    out = dict(builtin())
    for i, t in enumerate(texts):
        out.update(parse(t, f"actions {i}"))
    return out


PICKER_BAND = (12, 110)  # px past the taskbar icon's centre where a window picker's titles sit
PICKER_REACH = 420  # px left and right of the icon a picker's titles reach
PICKER_FADE_S = 0.5  # s a taskbar window picker takes to open or close
READY_IN_FRONT_S = 1.0  # s an app found in front gets to show its ready cue


def picked(
    before: Snapshot, after: Snapshot, icon: tuple[int, int], pushed: bool = True
) -> list[Line]:
    """The window titles of the picker a taskbar click opened, left to right: lines in the
    band just past the bar (below a bar at the top, above one at the bottom), around the
    icon, that stand on a picker's card (_on_card), so that a name in a window's own text
    there is never clicked. The pointer resting on the icon keeps its picker open (neither
    Esc nor another click closes it), so titles already there before the click count like
    new ones. Empty when no picker shows. pushed: a card the screen's edge pushed off the
    icon's centre counts (_on_card)."""
    x, y = icon
    if after.frame is None:
        return []  # text alone cannot tell a picker from a window that came up there
    # A terminal's rows read cell by cell run a picker's titles into the row under them.
    lines = after.lines if after.raw is None else after.raw
    top = y < after.size[1] / 2
    lo, hi = (
        (y + PICKER_BAND[0], y + PICKER_BAND[1])
        if top
        else (y - PICKER_BAND[1], y - PICKER_BAND[0])
    )
    return sorted(
        (
            ln
            for whole in lines
            for ln in _titles(whole)
            if lo <= ln.box[1] + ln.box[3] // 2 <= hi
            and abs(ln.box[0] + ln.box[2] // 2 - x) <= PICKER_REACH
            and len(ln.text.strip()) >= 3
            and _on_card(after.frame, ln.box, x, pushed)
        ),
        key=lambda ln: ln.box[0],
    )


PICKER_FLAT = 5  # brightness levels across a card: its plain colour, the tile under the pointer
PICKER_TOP = 3  # line heights at most from a card's top edge down to its title
PICKER_TALL = (6, 30)  # line heights a card spans: a title over a window's thumbnail
PICKER_CENTRED = 6  # px a card may sit off the icon it belongs to
PICKER_EDGE = 8  # px from the screen's edge within which a card is pushed off centre


def _on_card(frame: Frame, box: Box, icon_x: int, pushed: bool = True) -> bool:
    """A title stands on a window picker's card: a plain rectangle whose top edge is a
    little above the title, centred on the icon (Windows centres it there unless the
    screen's edge pushes it in), tall enough for a thumbnail under the title. A window
    that came up at the icon's place instead, its tab titles or its lines, is no card,
    and a click there would land in that window. Brightness, not colour: the codec smears
    the app icon beside a title into the card's colour."""
    import numpy as np  # the server starts without it

    x0, y0, w, h = box
    width, height = frame.width, frame.height
    px = np.frombuffer(frame.bgra, np.uint8).reshape(height, width, 4)

    def lum(ys: int, xs: int | slice) -> Any:
        return px[ys, xs, :3].mean(axis=-1)

    pad, cx = y0 - max(3, h // 3), x0 + w // 2
    if pad <= 0 or not 0 <= cx < width or x0 < 0 or x0 + w > width:
        return False
    c = float(np.median(lum(pad, slice(x0, x0 + w))))

    def plain(v: Any) -> Any:
        return np.abs(v - c) <= PICKER_FLAT

    if not plain(lum(pad, cx)):
        return False
    top = pad
    while top > 0 and plain(lum(top - 1, cx)):
        top -= 1
    if y0 - top > PICKER_TOP * h:
        return False
    row = plain(lum(top + min(4, (y0 - top) // 2), slice(None)))  # below the round corners
    left = right = cx
    while left > 0 and row[left - 1]:
        left -= 1
    while right < width - 1 and row[right + 1]:
        right += 1
    mid = (left + right) / 2
    if not (
        abs(mid - icon_x) <= PICKER_CENTRED
        or (pushed and left <= PICKER_EDGE and icon_x < mid)
        or (pushed and right >= width - 1 - PICKER_EDGE and icon_x > mid)
    ):
        return False
    # Down both narrow side margins, any of a few pixels plain: a thumbnail fills the
    # middle, and an icon's or a thumbnail's smoothed edge reaches into a margin. Behind
    # a card as light as itself one side runs on past its foot; both together do not.
    sides = (slice(left + 2, left + 6), slice(right - 5, right - 1))

    def margin(yy: int) -> bool:
        return all(bool(plain(lum(yy, s)).any()) for s in sides)

    bottom = y0 + h // 2
    if not margin(bottom):
        return False
    while bottom < height - 1 and margin(bottom + 1):
        bottom += 1
    return PICKER_TALL[0] * h <= bottom - top <= PICKER_TALL[1] * h


TITLE_GAP = 24  # px between words that parts two picker titles OCR read as one line


def _titles(ln: Line) -> list[Line]:
    """A line cut where its words stand far apart: over a dark terminal OCR read two picker
    titles side by side as one line, whose centre lies between the two windows."""
    if len(ln.words) < 2:
        return [ln]
    parts: list[list[Word]] = [[ln.words[0]]]
    for w in ln.words[1:]:
        prev = parts[-1][-1].box
        if w.box[0] - (prev[0] + prev[2]) > TITLE_GAP:
            parts.append([w])
        else:
            parts[-1].append(w)
    if len(parts) == 1:
        return [ln]
    return [Line(" ".join(w.text for w in p), union([w.box for w in p]), tuple(p)) for p in parts]


def _titled(title: str, want: str) -> bool:
    """A picker title, cut with an ellipsis, names the window the user means."""
    t = re.sub(r"(\.\.\.|…)\s*$", "", title).strip().lower()
    w = want.strip().lower()
    return bool(t) and (w in t or w.startswith(t))


def open_picker(snap: Snapshot) -> tuple[str, list[Line]] | None:
    """A taskbar window picker open over the screen, as the taskbar spot it belongs to and
    its titles. While one is open the session's keyboard is the taskbar's: the app under it
    still reads as the one in front, but keys sent to it go nowhere it shows. Only a picker
    of two windows or more, side by side, counts (an app with one window comes forward
    instead), on a card centred on its icon: a lone line, or a status bar or a panel
    running to the screen's edge near an icon, is an app's own text. The Start button and
    the search box open panels, never a picker."""
    for name, spot in snap.spots.items():
        owner = name.removeprefix("session.taskbar.")
        if owner == name or owner in NOT_PICKERS or len(spot) < 2:
            continue
        titles = picked(snap, snap, (int(spot[0]), int(spot[1])), pushed=False)
        if len(titles) >= 2 and _one_row(titles):
            return owner, titles
    return None


NOT_PICKERS = frozenset({"start", "search"})


def _one_row(lines: list[Line]) -> bool:
    mids = [ln.box[1] + ln.box[3] / 2 for ln in lines]
    return max(mids) - min(mids) <= min(ln.box[3] for ln in lines)


def _tab_labels(lines: list[Line], strip: Strip) -> dict[int, Line]:
    """The label of each tab in a terminal's tab strip (core.front.Strip), by its index:
    the words on the strip's rows, each in the tab its centre falls in. OCR reads labels
    side by side as one line, and a tab's close button and the strip's other buttons as
    single letters, which are left out."""
    words: dict[int, list[Word]] = {}
    for ln in lines:
        for w in ln.words:
            cx, cy = _center(w.box)
            k = strip.at(cx)
            if k is not None and strip.top <= cy <= strip.bottom and len(w.text.strip()) > 1:
                words.setdefault(k, []).append(w)
    out = {}
    for k, ws in words.items():
        ws.sort(key=lambda w: w.box[0])
        out[k] = Line(" ".join(w.text for w in ws), union([w.box for w in ws]), tuple(ws))
    return out


def _center(b: Box) -> tuple[int, int]:
    return b[0] + b[2] // 2, b[1] + b[3] // 2


# What the runner needs from a session


@dataclass(frozen=True)
class Snapshot:
    """One reading of the screen: its lines, what app and view it is (and how surely),
    where that view's named regions (`teams.list`) and the session's (`session.taskbar`)
    are, how each of the view's regions reads as items, and the spots."""

    frame_id: int
    size: tuple[int, int]
    lines: list[Line]
    app: str | None
    view: str | None
    ready: bool | None = None
    regions: dict[str, Box] = field(default_factory=dict)
    spots: dict[str, Spot] = field(default_factory=dict)
    locked: bool = False
    confidence: float = 1.0
    info: dict[str, RegionInfo] = field(default_factory=dict)
    frame: Frame | None = None  # the pixels read, for a thread's bubbles
    lead: float | None = None  # core.identify.Identity.lead
    known: str | None = None  # the app learnt at the taskbar place in front (core.front.Places)
    # Windows OCR's lines when `lines` are reshaped (a terminal's rows read cell by cell):
    # text over the grid that is no row of it, a window picker's titles, is kept only here
    raw: list[Line] | None = None


class Executor(Protocol):
    """Input and reading, injected: the server's Source in a session, a fake in tests."""

    def read(self) -> Snapshot: ...
    def zoom(self, box: Box) -> list[Line]: ...  # the box read up close, client coordinates
    def click(self, x: int, y: int, button: str = "left", double: bool = False) -> None: ...
    def type(self, text: str) -> None: ...  # never holds a newline
    def press(self, keys: str) -> None: ...
    def scroll(self, x: int, y: int, ticks: int) -> None: ...
    # Until the screen holds still after input; within box only, when given.
    def settle(self, box: Box | None = None) -> object: ...  # core.screen.Settled, or None
    # Until the screen answers a click (at point) or keys and then holds still.
    def answer(self, point: tuple[int, int] | None = None) -> object: ...
    def wait(self, seconds: float) -> None: ...
    def now(self) -> float: ...


# Results


@dataclass
class StepReport:
    label: str
    kind: str
    ms: int
    note: str = ""


@dataclass
class Result:
    """What an action did. fields, items, lines and output hold untrusted screen text."""

    action: str
    ok: bool = True
    fields: dict[str, Any] = field(default_factory=dict)
    items: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    lines: dict[str, list[str]] = field(default_factory=dict)
    output: list[str] | None = None
    exit_code: int | None = None
    steps: list[StepReport] = field(default_factory=list)
    failed: dict[str, Any] | None = None  # step, reason, code, candidates (untrusted)
    plan: list[dict[str, Any]] | None = None
    dry_run: bool = False

    def to_dict(self, brief: bool = False) -> dict[str, Any]:
        """brief leaves out steps_done when the action succeeded: what it found is the
        answer, and how it got there costs a few dozen tokens a step."""
        out: dict[str, Any] = {"action": self.action, "ok": self.ok}
        for k in ("fields", "items", "lines", "output", "exit_code", "failed", "plan"):
            v = getattr(self, k)
            if v not in (None, {}, []):
                out[k] = v
        if self.dry_run:
            out["dry_run"] = True
        if brief and self.ok and not self.dry_run:
            return out
        out["steps_done"] = [
            {"step": s.label, "do": s.kind, "ms": s.ms} | ({"note": s.note} if s.note else {})
            for s in self.steps
        ]
        return out


class _Fail(Exception):
    """A step that failed. code, when given, names the failure for a caller to branch on
    (FAIL_CODES); the reason says it in words."""

    def __init__(self, reason: str, candidates: tuple[str, ...] = (), code: str = "") -> None:
        super().__init__(reason)
        self.reason, self.candidates, self.code = reason, candidates, code


class _Refuse(Exception):
    def __init__(self, kind: str, reason: str) -> None:
        super().__init__(reason)
        self.kind, self.reason = kind, reason


# Arguments and placeholders


def check_args(action: Action, args: Mapping[str, Any]) -> dict[str, Any]:
    """The arguments, validated and with defaults; ActionError naming what is wrong."""
    extra = sorted(set(args) - set(action.args))
    if extra:
        takes = ", ".join(action.args) or "no arguments"
        raise ActionError(f"{action.id} takes no argument {', '.join(extra)}; it takes {takes}")
    env: dict[str, Any] = {}
    for name, a in action.args.items():
        if name not in args:
            if a.required:
                raise ActionError(f"{action.id} needs {name}")
            env[name] = a.default
            continue
        v = args[name]
        if a.type == "number":
            if isinstance(v, bool) or not isinstance(v, int | float):
                raise ActionError(f"{name} must be a number")
            if a.max is not None and not 0 < v <= a.max:
                raise ActionError(f"{name} must be more than 0 and at most {a.max:g}")
        elif a.type == "list":
            if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
                raise ActionError(f"{name} must be a list of text")
        elif not isinstance(v, str):
            raise ActionError(f"{name} must be text")
        if a.type == "choice" and v not in a.choices:
            raise ActionError(f"{name} must be one of {', '.join(a.choices)}")
        for x in v if isinstance(v, list) else [v]:
            if a.max_len is not None and isinstance(x, str) and len(x) > a.max_len:
                raise ActionError(
                    f"{name} is longer than {a.max_len} characters: split it into parts of "
                    "at most that, and pass each in its own call"
                )
            if a.pattern and not re.fullmatch(a.pattern, str(x)):
                raise ActionError(f"{name} {str(x)[:60]!r} does not match {a.pattern}")
        env[name] = v
    return env


def fill(v: Any, env: Mapping[str, Any], regex: bool = False) -> Any:
    """v with {name} replaced from env: a value that is only a placeholder keeps the
    argument's type; inside a regex an argument matches literally."""
    if isinstance(v, str):
        whole = _PLACEHOLDER.fullmatch(v)
        if whole and not regex:
            return env[whole.group(1)]

        def sub(m: re.Match[str]) -> str:
            x = env[m.group(1)]
            s = ", ".join(x) if isinstance(x, list) else str(x)
            return re.escape(s) if regex else s

        return _PLACEHOLDER.sub(sub, v)
    if isinstance(v, dict):
        return {k: fill(x, env, regex or k == "regex") for k, x in v.items()}
    if isinstance(v, list):
        return [fill(x, env, regex) for x in v]
    return v


# The runner


class Runner:
    """Runs one action against an executor. allow is a `do` call's: 'irreversible' lets a
    step press a key the app's policy calls irreversible (Enter in Teams). policies are the
    apps' input policies (core.guard.Policy, from apps.Catalog.policies()), applied as the
    input tools apply them. people is the local people map (apps.Catalog.people): a `name`
    condition or locator given one of its ids finds that chat by any of its names."""

    def __init__(
        self,
        ex: Executor,
        allow: str | None = None,
        policies: Mapping[str, Policy] | None = None,
        people: People | None = None,
        marks: dict[str, str] | None = None,
    ) -> None:
        self.ex, self.allow = ex, allow
        self.policies = dict(policies or {})
        self.people = people or People()
        # The newest item a read with a mark returned, per list: the caller keeps it across
        # runs (the server, in memory only), so the next read returns what came after it.
        self.marks = marks if marks is not None else {}

    def run(self, action: Action, args: Mapping[str, Any], dry_run: bool = False) -> Result:
        res = Result(action.id, dry_run=dry_run)
        try:
            env = check_args(action, args)
        except ActionError as e:
            res.ok, res.failed = False, {"step": None, "reason": str(e), "code": "bad_argument"}
            return res
        policy = self.policies.get(action.app, Policy())
        hit = _sends(action, action.steps, env, "", policy)
        if hit and self.allow != guard.ALLOW_IRREVERSIBLE:
            label, why = hit
            detail = (
                f"step {label} {why}: it sends or submits, so nothing was sent. Only if the "
                "user asked for exactly this, call again with allow='irreversible'"
            )
            res.ok = False
            res.failed = {"step": label, "reason": detail, "code": "irreversible"}
            return res
        if dry_run:
            res.plan = _plan(action, action.steps, env, "")
            return res
        self.action, self.res = action, res
        self._last: str | None = None  # the last app recognised during this run
        self._close: dict[tuple[int, str], list[Line]] = {}  # rows read again, per frame
        self._lifted: dict[tuple[int, int], int] = {}  # wheel notches up, net, per point
        self._switched = False  # a focus step brought the app forward by its taskbar icon
        self._down: dict[tuple[int, int], int] = {}  # notches down, per point of a top-homed region
        self._aims: dict[str, tuple[int, int]] = {}  # the blank point a region is scrolled at
        try:
            self._steps(action.steps, env, "")
        except _Fail as e:
            res.ok = False
            res.failed = {"step": self._at, "reason": e.reason}
            if e.code:
                res.failed["code"] = e.code
            if e.candidates:
                res.failed["candidates"] = list(e.candidates)
        except _Refuse as e:
            res.ok = False
            res.failed = {"step": self._at, "reason": e.reason, "code": e.kind}
        except ScreenError as e:
            # The Source's own guards (input_leased, user_active) and errors (covered, ...)
            reason = str(e).removeprefix(f"{e.code}: ")
            if self.res.steps:
                reason += f" ({len(self.res.steps)} steps were done before; see steps_done)"
            res.ok = False
            res.failed = {"step": self._at, "reason": reason, "code": e.code}
        self._lower(res)
        self._raise(res)
        return res

    def _lower(self, res: Result) -> None:
        """A list scrolled up by the run (a thread read back to a start time) goes back to
        its newest end, whether the run finished or stopped half-way: a chat left scrolled
        up hides what comes in next from the user. Overshooting the end is harmless."""
        for (x, y), up in self._lifted.items():
            if up <= 0:
                continue
            try:
                # Undoing the run's own scroll needs the app to read as itself, not the 0.6
                # new input needs: an app read at 0.59 would be left scrolled far up.
                if (snap := self._look()).app != self.action.app:
                    self._guard(snap)
                self.ex.scroll(x, y, -2 * up)
                self.ex.settle()
                note = "scrolled back down to the newest end"
            except (_Refuse, _Fail, ScreenError) as e:
                why = e.reason if isinstance(e, _Refuse | _Fail) else str(e)
                note = f"left scrolled up {up} notches: scrolling back was refused ({why})"
                if res.failed is None:
                    res.fields["warning"] = note
            if res.failed is not None:
                res.failed["reason"] += f"; {note}"

    # Steps

    def _steps(self, steps: tuple[Step, ...], env: dict[str, Any], prefix: str) -> None:
        for i, s in enumerate(steps):
            label = f"{prefix}{i + 1}" + (f" {s.label}" if s.label else "")
            self._at = f"{label}:{s.kind}"
            t0 = self.ex.now()
            if s.unless:
                snap = self._look()
                cond = fill(s.unless, env)
                if self._check(cond, snap)[0]:
                    ms = int((self.ex.now() - t0) * 1000)
                    note = f"skipped: {_describe(cond)} holds"
                    self.res.steps.append(StepReport(f"{prefix}{i + 1}", s.kind, ms, note))
                    continue
            p = fill(s.params, env)
            if s.timeout_arg:
                s = replace(s, timeout_s=float(env[s.timeout_arg]))
            note = getattr(self, f"_{s.kind}")(s, p, env, f"{prefix}{i + 1}.")
            if s.expect:
                # An app that redraws a rich field on each key falls behind the keys sent: a
                # long text is still arriving seconds after the last key went.
                late = len(str(p.get("text", ""))) / ARRIVE_CPS if s.kind == "type" else 0
                self._until(fill(s.expect, env), max(s.timeout_s, late), "expected")
            ms = int((self.ex.now() - t0) * 1000)
            self.res.steps.append(StepReport(f"{prefix}{i + 1}", s.kind, ms, note or ""))

    def _focus(self, s: Step, p: dict[str, Any], env: dict[str, Any], _: str) -> str:
        app, view = p.get("app", self.action.app), p.get("view")
        snap = self._look(fast=True)
        if snap.locked:
            raise _Refuse("locked", "the session is locked; nothing was sent")
        # The taskbar place in front, once learnt, says which app it is; its text can read
        # as another app (a terminal printing a web page) or as none (an empty new tab).
        switched = _front(snap) != app and app != guard.ANY
        choice: Line | None = None  # the window picked by its title
        if switched and _front(full := self._look()) == app:
            # A click on the icon of the app in front minimises it: a glance that missed
            # the app is not enough to click.
            snap, switched = full, False
        if switched:
            if not p.get("switch"):
                self._guard(snap, app)  # refuses: wrong_app, as the input tools do
            spot = p.get("spot", f"taskbar.{app}")
            hit = locate(Locator(spot=spot), [], {}, snap.spots, (0, 0, *snap.size))
            if isinstance(hit, Miss):
                raise _Fail(
                    f"cannot switch to {app}: {hit.reason}. Add its taskbar icon as the spot "
                    f"taskbar.{app} in apps.toml, or bring the app forward yourself"
                )
            # An app with two windows or more answers its icon with a picker of their titles,
            # not a window, so a click alone never brings it forward.
            # A click that showed neither the app nor a picker is followed by one more.
            want = str(p.get("window") or "")
            before = after = snap
            # A picker left open (a call before named no window in it) is picked from: a
            # click on the icon would close it, and the next click open it again.
            titles = picked(snap, snap, hit.center)
            for _click in range(0 if titles else 2):
                self.ex.click(*hit.center)
                self.ex.settle()
                self.ex.wait(PICKER_FADE_S)  # a picker fades in after the click
                after = self._look(fast=True)
                if _front(after) == app or (titles := picked(before, after, hit.center)):
                    break
                # one that closed before it opened again is slower: looked at once more
                # before another click, which would close it
                self.ex.wait(PICKER_FADE_S)
                after = self._look(fast=True)
                if _front(after) == app or (titles := picked(before, after, hit.center)):
                    break
                before = after
            if _front(after) != app and titles:
                choice = next((t for t in titles if want and _titled(t.text, want)), None)
                # A window named so is the one meant; else the name may be one of a
                # terminal's tabs, looked for in whichever window opens.
                if want and choice is None and not p.get("tab"):
                    raise _Fail(
                        f"{app} has windows {[t.text for t in titles]}, none titled {want!r}; "
                        "its window picker is open: call again with one of them"
                    )
                pick = choice or titles[0]
                self.ex.click(*_center(pick.box))
                self.ex.settle()
                self.res.fields["window"] = pick.text
            snap = self._until({"app": app}, s.timeout_s, f"switching to {app}")
            self._switched = True
        self._guard(snap, app)
        if view and snap.view != view:
            raise _Fail(f"{app} shows its {snap.view} view, not {view}")
        note = f"switched to {app}" if switched else f"{app} in front"
        if snap.ready is False:
            # Its ready cue can be hidden for good (a draft over Teams' compose placeholder):
            # the wait gives a loading view its time, and the steps after check their own.
            # An app already in front and showing its view is rarely still loading: a hidden
            # cue there is mostly a draft, and waiting out the step's timeout for it would
            # be a loss on every call.
            wait = s.timeout_s if switched else min(s.timeout_s, READY_IN_FRONT_S)
            try:
                self._until({"ready": True}, wait, f"{app} {snap.view} to load")
            except _Fail:
                note += f", not shown ready after {wait:g} s"
        if (label := str(p.get("tab") or "")) and choice is None:
            note += f", {self._tab(label)}"
        return note

    def _tab(self, label: str) -> str:
        """The terminal tab labelled label selected: its label clicked in the tab strip
        unless it is selected already, then the strip's pixels checked to show it selected
        (a click near a tab's close button, or a label OCR placed wrong, picks another or
        none). The window's taskbar icon cannot tell its tabs apart, so without this an
        agent clicks a label by its point and the guard sees the tab change as someone
        else's."""
        from jharokha.core import front  # numpy, which the server starts without

        snap = self._look(fast=True)
        strip = front.strip(snap.frame) if snap.frame is not None else None
        if strip is None:
            raise _Fail(
                f"no terminal tab strip is seen to find the tab {label!r} in (a light theme, "
                "or something over the strip): read the screen and click the tab yourself",
                code="not_found",
            )
        labels = _tab_labels(snap.lines, strip)
        # OCR puts spaces into a label (`run -manually`) and drops them
        want = "".join(label.lower().split())
        shown = {i: "".join(t.text.lower().split()) for i, t in labels.items()}
        exact = [i for i, t in shown.items() if t == want]
        hits = exact or [i for i, t in shown.items() if _titled(t, want)]
        seen = tuple(labels[i].text for i in sorted(labels))
        if strip.selected in hits:
            self.res.fields["tab"] = labels[strip.selected].text
            return f"tab {label!r} selected"
        if not hits:
            raise _Fail(
                f"no terminal tab is labelled {label!r}; the tabs show {list(seen)}",
                seen,
                "not_found",
            )
        if len(hits) > 1:
            raise _Fail(
                f"several terminal tabs are labelled like {label!r}: {list(seen)}",
                seen,
                "ambiguous",
            )
        self._guard(snap)
        self.ex.click(*_center(labels[hits[0]].box))
        self.ex.settle()
        after = self._look(fast=True)
        now = front.strip(after.frame) if after.frame is not None else None
        if now is None or now.selected != hits[0]:
            raise _Fail(
                f"clicked the tab labelled {labels[hits[0]].text!r}, but the strip shows "
                f"{'no tab' if now is None else f'tab {now.selected}'} selected, not tab "
                f"{hits[0]} (counted from 0 at the left): read the screen before retrying",
                code="unknown",
            )
        self.res.fields["tab"] = labels[hits[0]].text
        return f"selected tab {label!r}"

    def _look(self, fast: bool = False) -> Snapshot:
        """The screen now; fast, Windows OCR's text alone where the executor can (finding
        a marker, checking the app in front), never for what a step returns."""
        glance = getattr(self.ex, "glance", None) if fast else None
        snap: Snapshot = glance() if glance else self.ex.read()
        if snap.app not in (None, GENERIC):
            self._last = snap.app
        return snap

    def _guard(self, snap: Snapshot, app: str | None = None) -> None:
        """Input goes only to the action's app (core.guard.check_front): in front, or
        unrecognised for a moment (typing over a browser's URL hides its strongest cue)
        while nothing else has been recognised since it was."""
        want = app or self.action.app
        if snap.locked:
            raise _Refuse("locked", "the session is locked; nothing was sent")
        if opened := open_picker(snap):
            owner, titles = opened
            raise _Refuse(
                "covered",
                f"the taskbar's window picker of {owner} ({[t.text for t in titles]}) is open "
                f"over the screen and holds the session's keyboard, though {_on(snap)}; "
                f"nothing was sent. Pick a window in it ({owner}.switch with window=) or close "
                "it (a click on a blank part of the app's window), then retry",
            )
        if want == guard.ANY or (snap.known is None and snap.app == GENERIC and self._last == want):
            return
        try:
            guard.check_front(
                want, snap.app, snap.view, snap.confidence, lead=snap.lead, known=snap.known
            )
        except guard.WrongApp as e:
            refusal = guard.refusal(e, snap.spots)
            if e.placed or snap.app not in (want, GENERIC, None):
                raise _Refuse(*refusal) from None
            # The app itself, or nothing, read with too little confidence: a view redrawing
            # after the step before (a chat opening). Wait for it to read as itself again.
            end = self.ex.now() + TIMEOUT_S
            while self.ex.now() < end:
                self.ex.settle()
                s = self._look()
                try:
                    guard.check_front(want, s.app, s.view, s.confidence, lead=s.lead, known=s.known)
                    return
                except guard.WrongApp as again:
                    if again.placed or s.app not in (want, GENERIC, None):
                        break
            raise _Refuse(*refusal) from None

    def _keys(self, snap: Snapshot, chords: list[str]) -> None:
        """core.guard.check_keys under the policy of the app in front: a key it calls
        irreversible needs a call that allows irreversible steps."""
        policy = self.policies.get(snap.known or snap.app or "", Policy())
        try:
            guard.check_keys(policy, chords, self.allow, f"{snap.app}.{snap.view}")
        except guard.Irreversible as e:
            raise _Refuse(*guard.refusal(e)) from None

    def _press_key(self, snap: Snapshot, keys: str) -> None:
        try:
            chord = guard.combo_key(keys)
        except ValueError as e:
            raise _Fail(str(e)) from None
        self._keys(snap, [chord])
        self.ex.press(keys)

    def _target(self, snap: Snapshot, t: dict[str, Any]) -> Hit:
        try:
            loc = locator(_given(t))
        except ValueError as e:
            raise _Fail(f"target: {e}", code="bad_argument") from None
        screen = (0, 0, *snap.size)
        regions, info = self._regions(snap), self._info(snap)
        spots = self._short(snap.spots)
        icons = self._icons(snap) if loc.icon is not None else []
        hit = locate(loc, snap.lines, regions, spots, screen, info, self.people, icons, snap.frame)
        if isinstance(hit, Miss):
            code = "ambiguous" if "ambiguous" in hit.reason else "not_found"
            raise _Fail(f"{loc.describe()}: {hit.reason}", hit.candidates, code)
        return hit

    def _icons(self, snap: Snapshot) -> list[Box]:
        """The screen's icons without text, in reading order (core.elements)."""
        if snap.frame is None:
            return []
        from jharokha.core.elements import detect  # numpy: the server starts without it

        return [e.box for e in detect(snap.frame, snap.lines) if e.kind == "icon"]

    def _short(self, named: Mapping[str, Any]) -> dict[str, Any]:
        """named, also by the short name of each of the action's own app's entries."""
        out = dict(named)
        for k, b in named.items():
            app, _, short = k.partition(".")
            if app == self.action.app:
                out.setdefault(short, b)
        return out

    def _regions(self, snap: Snapshot) -> dict[str, Box]:
        """Named regions, also by their short name for the action's own app."""
        return self._short(snap.regions)

    def _info(self, snap: Snapshot) -> dict[str, RegionInfo]:
        return self._short(snap.info)

    def _check(self, cond: Mapping[str, Any], snap: Snapshot) -> tuple[bool, str]:
        return _holds(cond, snap, self._regions(snap), self._info(snap), self.people)

    def _click(self, s: Step, p: dict[str, Any], env: dict[str, Any], _: str) -> str:
        if left := _left_out(s.params["target"], p["target"]):
            return f"skipped: {left} was left out"
        snap = self._look()
        hit = self._target(snap, p["target"])
        if not hit.how.startswith("spot"):
            self._guard(snap)
            self._label(snap, hit)
        self.ex.click(*hit.center, p.get("button", "left"), bool(p.get("double", False)))
        got = self.ex.answer(hit.center)
        if not p.get("check"):
            return hit.how
        # What was clicked, as read: the caller checks it is what it meant, without a look.
        after = self._look(fast=True)
        changed = after.frame_id != snap.frame_id
        self.res.fields["clicked"] = _line_at(snap.lines, hit) or hit.text
        self.res.fields["at"] = list(hit.center)
        self.res.fields["changed"] = changed
        if not changed:
            self._warn(
                "nothing on screen changed after the click: it may have done nothing (a "
                "label that is not the control, or a page still loading). Read the screen"
            )
        settled = f", {got.head()}" if isinstance(got, Settled) else ""
        return f"{hit.how}, {'the screen changed' if changed else 'nothing changed'}{settled}"

    def _label(self, snap: Snapshot, hit: Hit) -> None:
        """A click on a button whose label submits (the policy's irreversible_labels: Save,
        Delete, Send) is refused unless the call allows it, as Enter is: the line the hit
        sits on is read, since a near or nth target names no label itself."""
        policy = self.policies.get(snap.known or snap.app or "", Policy())
        shown = _line_at(snap.lines, hit) or hit.text
        word = policy.irreversible_label(shown) or policy.irreversible_label(hit.text)
        if word and self.allow != guard.ALLOW_IRREVERSIBLE:
            raise _Refuse(
                "irreversible",
                f"the click would press '{shown}' ({word!r} submits or deletes in "
                f"{snap.app}); nothing was clicked. Only if the user asked for exactly this, "
                "call again with allow='irreversible'",
            )

    def _type(self, s: Step, p: dict[str, Any], env: dict[str, Any], _: str) -> str:
        given = str(p["text"]).replace("\r\n", "\n").replace("\r", "\n")
        text = _plain(given) if p.get("plain") else given
        snap = self._look()
        self._guard(snap)
        newline = _newline(
            s, self.action, self.policies.get(snap.known or snap.app or "", Policy())
        )
        parts = text.split("\n")
        if len(parts) > 1 and newline == "forbid":
            raise _Refuse(
                "irreversible",
                "the text has a newline and this step may not type one (it could be Enter, "
                "which sends or runs); nothing was typed",
            )
        if len(parts) > 1:
            self._keys(snap, [guard.combo_key(newline)])
        field: Hit | None = None
        if "placeholder" in p:
            field = self._empty_field(snap, str(p["placeholder"]))
        elif "target" in p:
            hit = self._target(snap, p["target"])
            self.ex.click(*hit.center)
            self.ex.settle()
            snap = self._look()
            self._guard(snap)
        for i, part in enumerate(parts):
            if part and field is not None:
                head, part = _head(part)
                self.ex.type(head)
                self._landed(field, str(p["placeholder"]), len(head), s.timeout_s)
                field = None
            if part:
                self.ex.type(part)
            if i < len(parts) - 1:
                self.ex.press(newline)
        self.ex.answer()
        if "shows" in p:
            self._shows(str(p["shows"]), parts[-1], s.timeout_s)
        return f"{len(given)} characters" + (f", newlines as {newline}" if len(parts) > 1 else "")

    def _shows(self, region: str, text: str, timeout: float) -> None:
        """The text typed shows in region: its start or its end, as a field too short for it
        shows one of them. Keys typed while the caret is elsewhere go nowhere, and a key
        that submits the field afterwards would submit what it held before."""
        end = self.ex.now() + timeout
        while True:
            snap = self._look()
            regions = self._regions(snap)
            if region in regions and _typed(inside(snap.lines, regions[region]), text):
                return
            if self.ex.now() >= end:
                raise _Fail(
                    f"the text typed does not show in {region} after {timeout:g} s, so "
                    "nothing was submitted: the caret was not in the field. Where the keys "
                    "went is not known: read the screen",
                    code="not_landed",
                )
            self.ex.wait(POLL_S)

    def _fields(self, snap: Snapshot) -> list[Box]:
        """The screen's input fields from the pixels (core.elements)."""
        if snap.frame is None:
            return []
        from jharokha.core.elements import detect  # numpy: the server starts without it

        return [e.box for e in detect(snap.frame, snap.lines) if e.kind == "field"]

    def _fill(self, s: Step, p: dict[str, Any], env: dict[str, Any], _: str) -> str:
        """The field named by its label or what it shows, clicked, its text selected and
        typed over; the first characters must show in it before the rest is typed (a click
        that left the caret elsewhere sends the rest nowhere, or to the page's shortcuts),
        and the whole text is read back from it."""
        text, name = str(p["text"]), str(p["field"])
        if "\n" in text or "\r" in text:
            raise _Refuse(
                "irreversible",
                "the text has a newline, which a field may take as Enter (it submits a "
                "form); nothing was typed. Fill one line at a time",
            )
        snap = self._look()
        nth = int(p["nth"]) if p.get("nth") else None
        hit = field_for(name, snap.lines, self._fields(snap), nth)
        if isinstance(hit, Miss):
            code = "ambiguous" if "alike" in hit.reason else "not_found"
            raise _Fail(f"field {name!r}: {hit.reason}; nothing was typed", hit.candidates, code)
        self._guard(snap)
        self.ex.click(*hit.center)
        self.ex.settle()
        snap = self._look()
        self._guard(snap)
        self._press_key(snap, "ctrl+a")  # replaces what it holds: a field keeps old text
        head, rest = _head(text)
        self.ex.type(head)
        self._in_field(hit.box, head, s.timeout_s, landed=True)
        if rest:
            self.ex.type(rest)
        self.ex.settle()
        shows = self._in_field(hit.box, text, max(s.timeout_s, len(text) / ARRIVE_CPS))
        self.res.fields["field"] = hit.text
        self.res.fields["shows"] = shows
        return f"{hit.how} '{hit.text}', {len(text)} characters, read back from it"

    def _in_field(self, box: Box, text: str, timeout: float, landed: bool = False) -> str:
        """What the field at box shows once it shows text (its end, when the field is too
        narrow for all of it; dots, when it masks what it holds); a failure saying what it
        shows instead. landed: only the first characters were typed, and nothing more is."""
        x, y, w, h = box
        pad = max(4, h // 4)
        area = (x - pad, y - pad, w + 2 * pad, h + 2 * pad)
        end = self.ex.now() + timeout
        seen = ""
        while True:
            pool = inside(self._look().lines, area)
            seen = " ".join(ln.text for ln in pool)
            if _holds_text(seen, text):
                return seen
            if self.ex.now() >= end:
                break
            self.ex.wait(POLL_S)
        close = " ".join(ln.text for ln in self.ex.zoom(area))
        if _holds_text(close, text):
            return close
        if landed:
            raise _Fail(
                f"the first {len(text)} characters typed did not show in the field within "
                f"{timeout:g} s (it shows {seen or 'nothing'!r}), so nothing more was typed: "
                "the caret was not in it. Where those went is not known: read the screen",
                code="not_landed",
            )
        raise _Fail(
            f"the text was typed, but the field shows {close or seen or 'nothing'!r}, not it: "
            "read the screen before typing again",
            code="not_landed",
        )

    def _empty_field(self, snap: Snapshot, placeholder: str) -> Hit:
        """The empty field that shows placeholder, clicked: found by it on each call, since
        where the field sits changes with the layout around it."""
        try:
            hit = self._target(snap, {"text": placeholder})
        except _Fail as e:
            if e.code != "not_found":
                raise
            raise _Fail(
                f"'{placeholder}' is not on screen: the field already holds text, or is not "
                "shown; nothing was typed. Read the screen, then send or clear what the field "
                "holds before typing again",
                code="input_pending",
            ) from None
        self.ex.click(*hit.center)
        self.ex.settle()
        self._guard(self._look())
        return hit

    def _landed(self, field: Hit, placeholder: str, n: int, timeout: float) -> None:
        """The first n characters typed show where the field's placeholder was, and it is
        gone: the caret is in the field. A click beside a field's text leaves the caret
        elsewhere, and keys typed then go nowhere or into another control."""
        x, y, _, h = field.box
        end = self.ex.now() + timeout
        while True:
            snap = self._look()
            near = [
                ln
                for ln in snap.lines
                if y - h <= ln.box[1] <= y + 3 * h and abs(ln.box[0] - x) <= 3 * h
            ]
            if near and not find(near, placeholder):
                return
            if self.ex.now() >= end:
                raise _Fail(
                    f"the first {n} characters typed did not show where '{placeholder}' was "
                    f"within {timeout:g} s, so nothing more was typed: the caret was not in "
                    "the field. Where those went is not known: read the screen",
                    code="not_landed",
                )
            self.ex.wait(POLL_S)

    def _send(self, s: Step, p: dict[str, Any], env: dict[str, Any], _: str) -> str:
        """The send button clicked once the field holds text, judged by the field and the
        list it sends to, not by a change on screen: a send redraws little, and a click
        that redraws much may have sent nothing."""
        snap = self._look()
        self._guard(snap)
        placeholder, region = str(p["placeholder"]), str(p["region"])
        button = self._target(snap, p["target"])
        bar = [b for b in self._icons(snap) if abs(b[1] - button.box[1]) <= button.box[3] // 2]
        left = min([b[0] for b in bar] + [button.box[0]])
        rows = _rows_above(snap.lines, button.box, left, self._box(snap, region))
        if not rows or find(snap.lines, placeholder):
            raise _Fail(
                f"the field holds no text (it shows '{placeholder}', or nothing is above its "
                "send button): nothing was sent. Type the text first",
                code="empty",
            )
        last = _tail(" ".join(ln.text for ln in rows))
        self.ex.click(*button.center)
        self.ex.settle()
        end = self.ex.now() + s.timeout_s
        while True:
            snap = self._look()
            empty = find(snap.lines, placeholder)
            if empty:
                top = empty[0].box[1]
                above = [
                    ln for ln in inside(snap.lines, self._box(snap, region)) if ln.box[1] < top
                ]
                if _shown(above, last):
                    return f"sent: the field is empty and its last row shows in {region}"
            if self.ex.now() >= end:
                raise _Fail(
                    (
                        f"the send button was clicked, and its last row did not show in {region} "
                        f"within {s.timeout_s:g} s although the field is empty"
                        if empty
                        else "the send button was clicked, and the field still holds its text "
                        f"after {s.timeout_s:g} s"
                    )
                    + ": it may or may not have gone out. Read the list before sending again",
                    code="unknown",
                )
            self.ex.wait(POLL_S)

    def _press(self, s: Step, p: dict[str, Any], env: dict[str, Any], _: str) -> str:
        snap = self._look()
        self._guard(snap)
        self._press_key(snap, str(p["keys"]))
        self.ex.answer()
        return ""

    def _scroll(self, s: Step, p: dict[str, Any], env: dict[str, Any], _: str) -> str:
        ticks, most = int(p.get("ticks", 3)), int(p.get("max", 10))
        step, grow = ticks, abs(int(p.get("max_ticks", 0)))
        until = p.get("until")
        got: list[Any] = []
        gaps = 0  # screens not lined up with, or sharing no item with, the one before
        # A thread's screens joined by how far the pixels moved (core.stitch); other lists,
        # or a source without pixels, merged by their items' text.
        joined: stitch.Stitch | None = None
        moved: list[int | None] = []  # how far each screen's pixels moved from the one before
        last_seen: tuple[str, ...] | None = None
        n = still = last = 0  # last: the stride scrolled last
        waited = False
        why = f"{most} scrolls"
        as_lines = p.get("as") == "lines"
        texts: list[str] = []
        prev: list[str] = []
        for n in range(most + 1):
            snap = self._look()
            if p.get("collect") and as_lines:
                now = [" ".join(ln.text.split()) for ln in self._pool(snap, p)]
                new, shared = _new_lines(prev, now)
                texts += new
                gaps += bool(prev) and bool(now) and not shared
                prev = now
            elif p.get("collect") and self._stitches(snap, p):
                if joined is None:
                    box = self._box(snap, p["region"])
                    joined = stitch.Stitch(box, self._inner(snap, p), up=ticks > 0)
                moved.append(joined.add(snap.frame, self._pool(snap, p)))  # type: ignore[arg-type]
                gaps = joined.gaps
            elif p.get("collect"):
                its = self._items(snap, p)
                # Scrolling up (ticks > 0) reads further up: what is read now comes first.
                got, overlapped = _merge(its, got) if ticks > 0 else _merge(got, its)
                gaps += not overlapped
            if until and self._check(until, snap)[0]:
                why = f"{_describe(until)} held"
                if grow and not p.get("collect") and abs(last) > abs(ticks):
                    k = self._narrow(snap, p, until, last, abs(ticks))
                    why += f", {k} probes back down"
                break
            # end marks the list's end positively (a chat's first line): reached, nothing
            # further can hold until.
            if p.get("end") and self._check(p["end"], snap)[0]:
                why = "the list's end"
                break
            if p.get("limit") and self._enough(got, p):
                why = f"{p['limit']} items"
                break
            # Toward the newest end, which is all there: a scroll that moved less than the
            # one before and then one that moved nothing is that end, without the further
            # looks unchanged text needs.
            if ticks < 0 and _ran_out(moved):
                why = "the list stopped moving: its newest end"
                break
            # A list that loads more as it nears its end holds still while it loads (a Teams
            # thread fetching older messages), so a list that stops moving is no proof of its
            # end: with an until still to hold it is a failure, said as one, never an empty
            # success. "Unchanged" is the region's text read the same: a caret blinking
            # elsewhere changes the frame.
            seen = tuple(ln.text for ln in self._pool(snap, p))
            still = still + 1 if seen == last_seen else 0
            if still >= STILL_ENDS:
                # Only history loads late; the newest end of a list is all there.
                if until and ticks > 0:
                    if not waited:
                        # A chat whose every message is newer than `from` would fail here at
                        # its start; history that loads comes within a few seconds.
                        waited = True
                        self.ex.wait(LOAD_WAIT_S)
                        continue
                    why = "the list's start: nothing older came after a wait"
                    self._warn(
                        f"{_describe(until)} never held: the list stopped moving and nothing "
                        f"older loaded in {LOAD_WAIT_S:g} s, so it was taken as its start"
                    )
                    break
                why = "the list stopped moving: its newest end"
                break
            box = self._box(snap, p["region"])
            if still:
                self.ex.settle(box)  # give a list that is loading more a moment longer
            if n == most:
                if until:
                    self._partial(joined.items() if joined else got, p)
                    raise _Fail(f"scrolled {most} times and {_describe(until)} did not hold")
                break
            self._guard(snap)
            last_seen = seen
            at = self._aim(snap, box, p)
            self.ex.scroll(*at, step)
            self._moved(at, step, p)
            self.ex.settle(box)
            last = step
            # Doubling up to max_ticks: a start close to the newest end is found in a short
            # stride or two, one far back in a few long ones, and a stride never overshoots
            # by more than the way already come.
            step = max(-grow, min(grow, step * 2)) if grow else step
        if p.get("collect"):
            if as_lines:
                self.res.lines[p["collect"]] = texts
            else:
                got = joined.items() if joined else got
                self._store(p["collect"], self._mapped(got), p)
            self.res.fields["stopped"] = why
            if gaps:
                self.res.fields["gaps"] = gaps
                self.res.fields["warning"] = (
                    f"{gaps} times a screen could not be lined up with the one before it: "
                    "items between them may be missing (the list moved more than a screen)"
                )
        return f"{n} scrolls, stopped: {why}" + (f", {gaps} gaps" if gaps else "")

    def _narrow(
        self, snap: Snapshot, p: dict[str, Any], until: Any, stride: int, least: int
    ) -> int:
        """Back down after a doubling stride overshot: until held after it, not before it,
        so its edge lies within the stride. Half the stride down; then half that, on down
        while until holds or the screen has no time on it, up again when it does not hold,
        down to least; it ends where until held last. The reads that follow (a collect a
        screen at a time) then start within a screen of the edge, not up to a whole stride
        above it: a 150-notch stride can mean some 20 screens of messages older than asked
        for. Returns the probes made."""
        box = self._box(snap, p["region"])
        at = (box[0] + box[2] // 2, box[1] + box[3] // 2)
        sign = 1 if stride > 0 else -1
        back, probes = abs(stride) // 2, 0
        off, down = 0, True  # notches past the last place until held; where to probe next
        while back >= least:
            self._guard(snap)
            step = back if down else -back
            self._wheel(at, -sign * step, box)
            off += step
            probes += 1
            snap = self._look()
            if self._check(until, snap)[0]:
                off, down = 0, True
            else:
                # A screen with no time on it (inside a message taller than a screen) says
                # neither way: the search goes on down from it, but never stops on it.
                down = self._undated(snap, until)
            back //= 2
        if off:
            self._wheel(at, sign * off, box)
        return probes

    def _aim(self, snap: Snapshot, box: Box, p: dict[str, Any]) -> tuple[int, int]:
        """Where a scroll step turns the wheel: the region's centre; with aim = "blank" the
        blank point nearest it, on no text and no icon, so the pointer rests on no link or
        button while the wheel turns (a mail's body is full of both). Found once per
        region in a run, so every notch of it goes to the one point."""
        centre = (box[0] + box[2] // 2, box[1] + box[3] // 2)
        if p.get("aim") != "blank":
            return centre
        if (at := self._aims.get(p["region"])) is None:
            taken = [ln.box for ln in inside(snap.lines, box)] + self._icons(snap)
            at = self._aims[p["region"]] = _blank(box, taken) or centre
        return at

    def _moved(self, at: tuple[int, int], step: int, p: dict[str, Any]) -> None:
        """A scroll's notches kept to be undone when the run ends: up, for a list whose
        newest end is its bottom (_lower); down, for a region whose home is its top
        (_raise)."""
        if p.get("home") == "top":
            self._down[at] = self._down.get(at, 0) + max(0, -step)
        else:
            self._lifted[at] = self._lifted.get(at, 0) + step

    def _raise(self, res: Result) -> None:
        """A region a run scrolled down whose home is its top (an inbox's newest mail, a
        mail's first line) goes back up, done or not: a list left scrolled down hides what
        comes in next. Overshooting the top is harmless."""
        for (x, y), down in self._down.items():
            if down <= 0:
                continue
            try:
                if (snap := self._look()).app != self.action.app:
                    self._guard(snap)
                self.ex.scroll(x, y, 2 * down)
                self.ex.settle()
                note = "scrolled back up to the top"
            except (_Refuse, _Fail, ScreenError) as e:
                why = e.reason if isinstance(e, _Refuse | _Fail) else str(e)
                note = f"left scrolled down {down} notches: scrolling back was refused ({why})"
                if res.failed is None:
                    self._warn(note)
            if res.failed is not None:
                res.failed["reason"] += f"; {note}"

    def _enough(self, got: list[Any], p: dict[str, Any]) -> bool:
        """Whether a collecting scroll holds its limit of items, counted as it keeps them
        (since and upto applied)."""
        its = got
        for key, keep in (("since", listread.since), ("upto", listread.upto)):
            if p.get(key) and its and all(isinstance(i, listread.Item) for i in its):
                try:
                    its = keep(its, str(p[key]), datetime.now())
                except ValueError:
                    return False
        return len(its) >= int(p["limit"])

    def _head(self, snap: Snapshot, p: dict[str, Any]) -> str:
        """A message's header from the region (readers.head) into the result's fields."""
        got = readers.head(self._pool(snap, p), self._box(snap, p["region"]))
        self.res.fields[str(p["into"])] = got
        if "to" not in got:
            self._warn(
                f"no To row in {p['region']}: the message's header is not on screen (scrolled "
                "off, or no message open), so only what its top shows is given"
            )
        return ", ".join(got) or "nothing"

    def _wheel(self, at: tuple[int, int], ticks: int, box: Box) -> None:
        self.ex.scroll(*at, ticks)
        self._lifted[at] = self._lifted.get(at, 0) + ticks
        self.ex.settle(box)

    def _undated(self, snap: Snapshot, cond: Mapping[str, Any]) -> bool:
        """Whether a before or after condition's list shows no item with a time on snap, so
        that it can tell neither way there."""
        name = cond.get("region")
        if not ("before" in cond or "after" in cond) or not name:
            return False
        regions, info = self._regions(snap), self._info(snap).get(str(name))
        if name not in regions or info is None or info.reader != "list":
            return False
        box = regions[name]
        its = readers.items(
            info.reader, inside(snap.lines, box), box, info.kind, list(info.inner), snap.frame
        )
        return not listread.dated(its, datetime.now())

    def _partial(self, got: list[Any], p: dict[str, Any]) -> None:
        """What a collecting scroll read before it failed: a long read cut short still
        returns the part it has, with the failure saying where it stopped."""
        if p.get("collect"):
            self._store(p["collect"], self._mapped(got), p)

    def _box(self, snap: Snapshot, region: str) -> Box:
        regions = self._regions(snap)
        if region not in regions:
            raise _Fail(f"region '{region}' is not on screen ({_on(snap)})")
        return regions[region]

    def _pool(self, snap: Snapshot, p: dict[str, Any]) -> list[Line]:
        box = self._box(snap, p["region"])
        lines = self.ex.zoom(box) if p.get("zoom") else inside(snap.lines, box)
        if p.get("exclude"):
            gone = set(inside(lines, self._box(snap, p["exclude"])))
            lines = [ln for ln in lines if ln not in gone]
        return lines

    def _mapped(self, its: list[Any]) -> list[Any]:
        """A whole read's messages, or a whole collection's, as the people map has them."""
        return readers.mapped(its, self.people, datetime.now())

    def _items(self, snap: Snapshot, p: dict[str, Any]) -> list[Any]:
        """The region's items as its reader makes them (core.readers): what
        jharokha_read format=items gives for it."""
        box = self._box(snap, p["region"])
        info = self._info(snap).get(p["region"], RegionInfo())
        inner = self._inner(snap, p)
        return readers.items(info.reader, self._pool(snap, p), box, info.kind, inner, snap.frame)

    def _inner(self, snap: Snapshot, p: dict[str, Any]) -> list[Box]:
        """The regions nested in the step's region, and the one it excludes: left out."""
        inner = list(self._info(snap).get(p["region"], RegionInfo()).inner)
        if p.get("exclude"):
            inner.append(self._box(snap, p["exclude"]))
        return inner

    def _stitches(self, snap: Snapshot, p: dict[str, Any]) -> bool:
        """Whether the step's region is a thread whose screens are joined by their pixels."""
        info = self._info(snap).get(p["region"], RegionInfo())
        return snap.frame is not None and info.reader == "list" and info.kind == "messages"

    def _store(
        self, into: str, its: list[Any], p: dict[str, Any], shaky: set[int] | None = None
    ) -> None:
        """its as the result's items under into, filtered by the step's since and upto,
        renamed by its fields; those whose id is in shaky marked unsteady."""
        for key, keep in (("since", listread.since), ("upto", listread.upto)):
            if not p.get(key):
                continue
            if not all(isinstance(i, listread.Item) for i in its):
                raise _Fail(f"{key} needs a list region; {p['region']} is not one")
            try:
                its = keep(its, str(p[key]), datetime.now())
            except ValueError as e:
                raise _Fail(f"{key}: {e}") from None
        if p.get("limit"):
            its = its[: int(p["limit"])]
        rename = {v: k for k, v in (p.get("fields") or {}).items()}
        self.res.items[into] = [
            {rename.get(k, k): v for k, v in d.items()}
            | ({"unsteady": True} if shaky and id(it) in shaky else {})
            for it, d in zip(its, readers.plain(its), strict=True)
        ]

    def _wait(self, s: Step, p: dict[str, Any], env: dict[str, Any], _: str) -> str:
        what = p.get("for")
        if what == "settled":
            got = self.ex.settle()
            return got.head() if isinstance(got, Settled) else ""
        elif what == "ready":
            self._until({"ready": True}, s.timeout_s, "the view to load")
        elif p.get("until"):
            self._until(p["until"], s.timeout_s, "waited for")
        else:
            raise _Fail("wait needs for = ready | settled, or until")
        return ""

    def _read(self, s: Step, p: dict[str, Any], env: dict[str, Any], _: str) -> str:
        snap = self._look()
        if p.get("as") == "table":
            return self._table(snap, p)
        if p.get("as") == "head":
            return self._head(snap, p)
        if p.get("as", "lines") == "items":
            # Mapped before `last` cuts the read: the first kept may borrow a time from above.
            its = self._mapped(self._items(snap, p))
            # A second look a moment later, as jharokha_read takes: an item read differently
            # then was caught while the list drew or scrolled.
            self.ex.wait(AGREE_S)
            again = self._look()
            seen = {readers.key(i) for i in self._mapped(self._items(again, p))}
            shaky = (
                set()
                if again.frame_id == snap.frame_id
                else {id(i) for i in its if readers.key(i) not in seen}
            )
            after = self._after_mark(snap, p, its) if "mark" in p else None
            if after is not None:
                its = after
            elif p.get("last"):
                its = its[-int(p["last"]) :]
            self._store(p["into"], its, p, shaky)
            n = sum("unsteady" in d for d in self.res.items[p["into"]])
            return f"{len(self.res.items[p['into']])} items" + (f", {n} unsteady" if n else "")
        self.res.lines[p["into"]] = row_texts(self._pool(snap, p))
        return f"{len(self.res.lines[p['into']])} lines"

    def _table(self, snap: Snapshot, p: dict[str, Any]) -> str:
        """The region's table as header and rows, each cell as OCR read it. A number misread
        looks like any other number, so with verify every line with a digit or capitals in
        the table is read again by the second engine, and a cell either reading differs in
        is listed under unsure with both readings: flagged, never corrected."""
        box = self._box(snap, p["region"])
        pool = self._strips(snap, box) if p.get("zoom") else self._pool(snap, p)
        cells = list(enumerate(pool))
        start = str(p.get("start") or "")
        if start:
            top = find(pool, start)
            if not top:
                raise _Fail(
                    f"'{start}' is not in {p['region']}, so no table starts there",
                    tuple(row_texts(pool))[:5],
                    "not_found",
                )
            y = top[0].box[1] - top[0].box[3] // 2
            t = readers.table([(i, ln) for i, ln in cells if ln.box[1] >= y])
        else:
            t = readers.largest_table(cells)
        if t is None or not t.rows:
            raise _Fail(
                f"no table in {p['region']}: no rows of cells line up in columns"
                + ("" if start else "; give start, a text of its header row"),
                tuple(row_texts(pool))[:5],
                "not_found",
            )
        into = str(p["into"])
        self.res.fields[into] = {"header": list(t.header), "rows": [list(r) for r in t.rows]}
        note = f"{len(t.rows)} rows of {max(len(r) for r in t.rows)} columns"
        unsure = _missed(t)
        if unsure:
            self.res.fields["unsure"] = unsure
        verify = getattr(self.ex, "verify", None)
        if not p.get("verify"):
            return note
        if verify is None or snap.frame is None:
            self._warn("cells were not read a second time: no second engine here")
            return note
        which = [i for i in t.refs if suspect(pool[i])]
        alt: dict[int, str] = verify(snap.frame, pool, which[:VERIFY_MAX])
        for r, row in enumerate(t.cells):
            for c, refs in enumerate(row):
                other = [alt[i] for i in refs if i in alt and not agree(alt[i], pool[i].text)]
                if other:
                    col = t.header[c] if c < len(t.header) and t.header[c] else c + 1
                    unsure.append(
                        {"row": r + 1, "col": col, "read": t.rows[r][c], "second": " ".join(other)}
                    )
        if unsure:
            self.res.fields["unsure"] = unsure
        if len(which) > VERIFY_MAX:
            self._warn(f"only the first {VERIFY_MAX} of {len(which)} cells were read again")
        return note + f", {len(alt)} lines read again, {len(unsure)} cells unsure"

    def _strips(self, snap: Snapshot, box: Box) -> list[Line]:
        """box read up close in bands of at most a quarter of the screen, which a Source
        reads upscaled: at 1x Windows OCR drops a short number alone in a cell (`0`, `88`),
        and a line it never found cannot be read again. Bands overlap, and each line is
        kept from the band whose middle part holds its centre."""
        x, y, w, h = box
        sw, sh = snap.size
        tall = max(4 * STRIP_OVERLAP, sw * sh // (4 * max(1, w)) - 2)
        out: list[Line] = []
        top = y
        while True:
            band = min(tall, y + h - top)
            last = top + band >= y + h
            lo = top if top == y else top + STRIP_OVERLAP // 2
            hi = top + band if last else top + band - STRIP_OVERLAP // 2
            out += [
                ln for ln in self.ex.zoom((x, top, w, band)) if lo <= ln.box[1] + ln.box[3] / 2 < hi
            ]
            if last:
                return out
            top += band - STRIP_OVERLAP

    def _after_mark(self, snap: Snapshot, p: dict[str, Any], its: list[Any]) -> list[Any] | None:
        """The items after the one the last read with the same mark ended on, and the mark
        moved to the newest; None the first time (the step's `last` then applies). The mark
        names the list: a chat's name or people-map id, or, empty, the chat the header shows.
        An item is known again by its sender and text: the time a message borrows from the
        header above it goes when that header scrolls off."""
        name = str(p["mark"]).strip()
        if not name and "header" in self._regions(snap):
            rows = row_texts(self._pool(snap, {"region": "header"}))
            name = next((c for r in rows if (c := self.people.chat_in(r))), " ".join(rows))
        cid = self.people.chat_of(name) or self.people.chat(name) if name else ""
        key = f"{self.action.app}:{cid or _compact(name)}"
        seen = [_seen(i) for i in its]
        prev = self.marks.get(key)
        if seen:
            self.marks[key] = seen[-1]
        if prev is None:
            self.res.fields["new"] = "first check of this chat: the newest messages"
            return None
        if prev in seen:
            k = len(seen) - 1 - seen[::-1].index(prev)
            self.res.fields["new"] = f"{len(seen) - 1 - k} since the last check"
            return its[k + 1 :]
        self.res.fields["new"] = "all on screen: the last check's newest is not among them"
        self._warn(
            "the newest message of the last check is not on screen any more: more came "
            "than one screen shows; read from its time with teams.messages"
        )
        return its

    def _extract(self, s: Step, p: dict[str, Any], env: dict[str, Any], _: str) -> str:
        if "items" in p:
            got = self.res.items.get(p["items"], [])
            pick = p.get("pick", "last")
            into = p.get("into", p.get("field", pick))
            if pick == "count":
                self.res.fields[into] = len(got)
            elif got:
                one = got[0 if pick == "first" else -1]
                self.res.fields[into] = one.get(p.get("field", "text"))
            return ""
        snap = self._look()
        pool = self._pool(snap, p) if p.get("region") else snap.lines
        pat = re.compile(str(p["regex"]), re.IGNORECASE)
        for row in row_texts(pool):
            if m := pat.search(row):
                self.res.fields.update({k: v for k, v in m.groupdict().items() if v is not None})
                return ""
        if p.get("required", True):
            raise _Fail(f"nothing on screen matches {p['regex']!r}")
        return "no match"

    def _repeat(self, s: Step, p: dict[str, Any], env: dict[str, Any], prefix: str) -> str:
        if "each" in p:
            values = list(env[s.params["each"]])
        else:
            values = [None] * min(MAX_REPEAT, int(p.get("times", p.get("max", MAX_REPEAT))))
        var = s.params.get("as", "item")
        n = 0
        for n, v in enumerate(values, 1):
            inner = {**env, var: v} if "each" in p else env
            self._steps(s.steps, inner, f"{prefix}{n}.")
            if p.get("until"):
                snap = self._look()
                cond = fill(s.params["until"], inner)
                if self._check(cond, snap)[0]:
                    break
        return f"{n} times"

    def _shell_box(self, snap: Snapshot, p: dict[str, Any]) -> Box:
        region = p.get("region")
        regions = self._regions(snap)
        return regions[region] if region and region in regions else (0, 0, *snap.size)

    # The shell (core.shell): a tab prepared to show its state in its prompt

    def _rows(self, snap: Snapshot, p: dict[str, Any]) -> list[str]:
        """The shell's rows as text, a wrapped row joined to the one it continues on."""
        box = self._shell_box(snap, p)
        return sh.split(unwrapped(inside(snap.lines, box), box[0] + box[2]))

    def _run(self, s: Step, p: dict[str, Any], env: dict[str, Any], _: str) -> str:
        if p.get("setup"):
            return self._setup(s, p)
        if p.get("result"):
            return self._result(s, p)
        if p.get("output"):
            return self._output(s, p)
        self._prepare(s, p)
        command = str(p["command"])
        if "\n" in command or "\r" in command:
            raise _Fail("a command is one line; nothing was typed")
        base = int(p.get("first", 1)) - 1
        clear = bool(p.get("clear", True))
        return self._answer(self._command(s, p, command, base=base, clear=clear))

    def _result(self, s: Step, p: dict[str, Any]) -> str:
        """What the last command sent printed, as a run returns it: once the shell is idle
        at a state prompt, the command before that prompt has ended. Waited for up to the
        step's timeout while it runs (its own `cls` takes the prompt off the screen), at
        once when it has ended. For a run that timed out: its command goes on, and this is
        how its end is read, rather than a sleep and a guess. A long wait looks once a
        second after its first ten: a six-minute test run needs no ten looks a second."""
        start = self.ex.now()
        end = start + s.timeout_s
        while True:
            snap = self._look()
            rows = self._rows(snap, p)
            if q := sh.idle(rows):
                self.res.fields["prompt"] = q.n - 1
                self.res.fields["state"] = "finished"
                r = sh.reply(rows, q.n - 1, 0)
                return self._answer(self._paged(s, p, r, 0))
            if self.ex.now() >= end:
                ps = sh.prompts(rows)
                self.res.output = sh.reply(rows, ps[-1].n if ps else 0, 0).lines
                self.res.fields["finished"] = False
                code, why = self._running(snap, rows)
                self.res.fields["state"] = "running" if code == "still_running" else code
                raise _Fail(f"after {s.timeout_s:g} s: {why}", code=code)
            self.ex.wait(POLL_S if self.ex.now() - start < 10 else 1.0)

    def _running(self, snap: Snapshot, rows: list[str]) -> tuple[str, str]:
        """Why the shell in front is not idle at a state prompt, as a code: still_running
        (the terminal in front, no prompt below the command: it goes on), input_pending
        (text sits at the last prompt), or unknown (another app or a program is in front,
        so nothing can be told)."""
        if snap.app not in (self.action.app, GENERIC, None):
            return "unknown", (
                f"{snap.app} is in front, so whether the command ended cannot be read; "
                "nothing more was sent. Bring the terminal forward and call terminal.result"
            )
        if what := sh.not_a_shell(rows):
            return "unknown", (
                f"the terminal tab in front runs a program, not the shell ({what!r}): bring "
                "the prepared PowerShell tab forward and call terminal.result"
            )
        ps = sh.prompts(rows)
        if ps and (got := sh.typed(rows, ps[-1])) and ps[-1].row + 2 >= len(rows):
            return "input_pending", (
                f"the last command has ended, but the input holds {got[:80]!r}: someone "
                "typed into it; clear it (jharokha_act press escape) or read terminal.body"
            )
        return "still_running", (
            "the command is still running (no state prompt below it; output holds what it "
            "printed so far): call terminal.result again with a longer timeout_s, or press "
            "ctrl+c with jharokha_act to stop it"
        )

    def _answer(self, r: sh.Reply) -> str:
        """A command's reply as the result: its output, exit code, status and directory."""
        assert r.prompt is not None
        self.res.output = r.lines
        self.res.exit_code = r.prompt.code
        self.res.fields["ok"] = r.prompt.ok
        self.res.fields["lines"] = r.last
        self.res.fields["cwd"] = r.prompt.cwd
        unknown = getattr(self.ex, "unknown_cells", None)
        if unknown and (k := unknown()) > UNKNOWN_WARN:
            self._warn(
                f"{k} cells matched no learned glyph and were read by OCR, which garbles "
                "terminal text: run terminal.setup (again after a zoom, font or window "
                "size change) and read the output again"
            )
        return f"exit {r.prompt.code}"

    def _shell_only(self, rows: list[str]) -> None:
        """Refuses a tab whose rows show a full-screen program (Claude Code's TUI) instead
        of a shell: nothing typed there is a command."""
        if what := sh.not_a_shell(rows):
            raise _Fail(
                f"nothing was sent: the terminal tab in front runs a program, not a shell "
                f"({what!r} is on screen). Bring the PowerShell tab forward (terminal.switch "
                "with its tab label) and retry",
                code="not_a_shell",
            )

    def _prepare(self, s: Step, p: dict[str, Any]) -> None:
        """A run goes only into a tab that shows its state prompt: one this server
        prepared. A run that found none and prepared the tab in front by itself could take
        a tab running Claude Code and paste the setup line into it. A tab is prepared only
        by an explicit terminal.setup. In a prepared tab whose
        glyphs this executor does not know yet (a new process), setup is sent again: its
        cells otherwise go to the engine, which garbles lookalikes, so a line checked letter
        by letter fails on its own echo; repeating it is safe, the counter goes on."""
        rows = self._rows(self._look(), p)
        self._shell_only(rows)
        if not sh.prepared(rows):
            where = "brought forward" if self._switched else "in front"
            raise _Fail(
                f"nothing was sent: the terminal tab {where} shows no JK<n> state prompt, "
                "so it is not a tab jharokha prepared (another tab, the user's own shell, a "
                "program, or a command whose output fills the screen). Read terminal.body: "
                "a command still running ends with terminal.result; if this is the "
                "PowerShell tab to use, idle at its prompt, call terminal.setup there (only "
                "with the user's say-so if it is their own shell)",
                code="not_prepared",
            )
        known = getattr(self.ex, "glyphs", None)
        n = known() if known else None
        if n is not None and n < GLYPHS_MIN:
            self._setup(s, p)

    def _setup(self, s: Step, p: dict[str, Any]) -> str:
        """core.shell.SETUP sent and its first state prompt waited for, then the glyphs
        learned from the alphabet it printed. Only into a shell waiting at its prompt: not
        a program's screen (Claude Code's TUI takes the line as a prompt of its own), not a
        command still running. The line cannot be checked letter by letter before the font
        is known: it is sent once the screen holds still, and the state row is what tells
        it ran."""
        # A tab opened a moment ago shows PowerShell's banner a second or two before its
        # prompt: waited for, as a run waits for its idle prompt.
        end = self.ex.now() + TIMEOUT_S
        while True:
            snap = self._look()
            self._guard(snap)
            rows = self._rows(snap, p)
            self._shell_only(rows)
            if sh.idle(rows) is not None or sh.at_prompt(rows) or self.ex.now() >= end:
                break
            self.ex.wait(POLL_S)
        if sh.idle(rows) is None and not sh.at_prompt(rows):
            raise _Fail(
                "nothing was sent: the tab in front shows no shell prompt waiting at its "
                "bottom (a PowerShell `PS ...>` or a prepared `>`): a command may be running, "
                "or a program has the tab. Read terminal.body",
                code="no_prompt",
            )
        how = self._put_line(sh.SETUP)
        self.ex.settle()
        self.ex.press("enter")
        self.res.fields["input"] = how
        end = self.ex.now() + s.timeout_s
        while True:
            rows = self._rows(self._look(), p)
            # The line clears the screen as it runs: a state row with the typed line gone
            # is the new prompt, whether the glyphs are known yet or not.
            if sh.prepared(rows) and not any("function prompt" in r for r in rows):
                break
            if self.ex.now() >= end:
                raise _Fail(
                    f"the setup line brought no state prompt up within {s.timeout_s:g} s. "
                    "Read terminal.body: the shell may be busy, or not the one in front; if "
                    "it is idle, its keys did not arrive",
                    code="unknown",
                )
            self.ex.wait(POLL_S)
        self.res.fields["prepared"] = True
        n = self._learn()
        return f"prepared, {n} glyphs learned"

    def _learn(self) -> int:
        learner = getattr(self.ex, "learn_glyphs", None)
        n = learner() if learner else 0
        self.res.fields["glyphs"] = n
        if not n:
            self.res.fields["warning"] = (
                "the alphabet lines were not found on screen, so the font was not learned "
                "and terminal text is read by OCR; run terminal.setup"
            )
        return n

    def _command(
        self,
        s: Step,
        p: dict[str, Any],
        command: str,
        base: int = 0,
        clear: bool = True,
        raw: bool = False,
        typed: bool = False,
    ) -> sh.Reply:
        """command run in the prepared shell: sent as one line (wrapped for numbering
        unless raw), ended by the next state prompt, its start fetched by paging when it
        scrolled off the top. typed sends it key by key whatever its length: a paste would
        replace the clipboard a write_file holds."""
        prompt = self._ready(s, p)
        if raw:
            line = "cls; " + command if clear else command
        else:
            line = sh.wrapped(command, base, clear)
        self.res.fields["input"] = self._send_line(line, p, prompt, typed)
        return self._paged(s, p, self._reply(p, prompt.n, base, s.timeout_s), base)

    def _ready(self, s: Step, p: dict[str, Any]) -> sh.Prompt:
        """The idle prompt a line goes in after, or a failure that says nothing was sent."""
        try:
            return self._idle(s, p)
        except _Fail as e:
            raise _Fail(f"nothing was sent: {e.reason}", code=e.code) from None

    def _paged(self, s: Step, p: dict[str, Any], r: sh.Reply, base: int) -> sh.Reply:
        """r with the lines that scrolled off the top fetched again, a page at a time."""
        assert r.prompt is not None
        lines, n = r.lines, r.prompt.n
        pages = 0
        try:
            while r.first > base + 1 and pages < PAGE_MAX:
                # The start scrolled off: the lines before the first on screen, a screen at
                # a time, each page a command of its own under the next prompt number.
                fit = max(1, self._fit(p))
                first = max(base + 1, r.first - fit)
                pg = self._page(s, p, first, r.first - first, base, n)
                if pg.first >= r.first:
                    break  # nothing more came: what is read is what there is
                lines = pg.lines + lines
                r, n = replace(r, first=pg.first), n + 1
                pages += 1
        except _Fail as e:
            # The command has run: its status and what was read are the answer, never a
            # failure that reads as if nothing was sent (a caller would run it twice).
            self.res.fields["missing_lines"] = [base + 1, r.first - 1]
            self._warn(
                f"output lines {base + 1} to {r.first - 1} scrolled off the top and were not "
                f"fetched again ({e.reason}); the command itself ran: terminal.output "
                f"first={base + 1} fetches them"
            )
        if pages:
            self.res.fields["pages"] = pages + 1
        return replace(r, lines=lines)

    def _warn(self, text: str) -> None:
        """A warning added to the result's, never replacing one already there."""
        had = self.res.fields.get("warning")
        self.res.fields["warning"] = f"{had}; {text}" if had else text

    def _page(
        self, s: Step, p: dict[str, Any], first: int, count: int, base: int, n: int
    ) -> sh.Reply:
        self.res.fields["input"] = self._send_line(sh.page(first, count, base), p, self._idle(s, p))
        return self._reply(p, n, first - 1, s.timeout_s)

    def _output(self, s: Step, p: dict[str, Any]) -> str:
        """Lines of the last command's output, from the variable the `jk` filter kept them
        in (the shell's own buffer, not the screen's scrollback), a screenful per page
        however few rows the pane shows: count lines from line first on, fewer at the end.
        Without it, an agent pages long output by hand with `cls; $a[n..n+19]`, a call per
        screen. Nothing is run again; the variable is left as it was."""
        self._prepare(s, p)
        start, want = int(p.get("first", 1)), int(p.get("count", 100))
        at = start
        lines: list[str] = []
        total: int | None = None
        fit = max(1, self._fit(p) - 1)  # the total's own row
        tries = 0
        while len(lines) < want and (total is None or at <= total):
            k = min(fit, want - len(lines))
            prompt = self._ready(s, p)
            self.res.fields["input"] = self._send_line(sh.page_from(at, k), p, prompt)
            r = self._reply(p, prompt.n, at - 1, s.timeout_s)
            total = sh.total(self._rows(self._look(), p))
            if not r.lines:
                break
            if r.first > at:
                # The page overflowed the screen: fetch it again, smaller.
                tries += 1
                if tries > 3:
                    raise _Fail(f"lines from {at} on do not fit on screen, even {k} at a time")
                fit = max(1, k - (r.first - at) - 1)
                continue
            lines += r.lines[: want - len(lines)]
            at = r.first + len(r.lines)
        self.res.output = lines
        self.res.fields["first"] = start
        self.res.fields["last"] = start + len(lines) - 1 if lines else None
        self.res.fields["total"] = total
        self.res.fields["more"] = bool(total is not None and start + len(lines) <= total)
        if total is None:
            self._warn("the count of output lines was not read: page on by line number")
        return f"{len(lines)} lines of {total}"

    def _fit(self, p: dict[str, Any]) -> int:
        """Lines a page may hold: the rows the shell's box shows, less the prompt's two
        and a margin for lines that wrap."""
        snap = self._look()
        box = self._shell_box(snap, p)
        tops = sorted({ln.box[1] for ln in inside(snap.lines, box)})
        gaps = [b - a for a, b in zip(tops, tops[1:], strict=False) if b - a > 2]
        pitch = min(gaps) if gaps else ROW_PX
        return box[3] // pitch - 4

    def _idle(self, s: Step, p: dict[str, Any]) -> sh.Prompt:
        """The empty prompt at the bottom of the screen, waited for a few seconds (the
        shell drawing its prompt after the command before); a view scrolled up is brought
        down once. Fails when the input holds text (someone typed into the shell), a
        program has the tab (refused at once, never scrolled) or no prompt comes (a
        command still running)."""
        end = self.ex.now() + TIMEOUT_S
        bottomed = False
        while True:
            snap = self._look()
            rows = self._rows(snap, p)
            if p_ := sh.idle(rows):
                return p_
            self._shell_only(rows)
            if self.ex.now() >= end:
                ps = sh.prompts(rows)
                # Text after the last prompt with nothing under it, still there after the
                # wait, is typed by hand: a running command prints or finishes.
                if ps and (got := sh.typed(rows, ps[-1])) and ps[-1].row + 2 >= len(rows):
                    raise _Fail(
                        f"the shell's input already holds {got[:80]!r}: someone typed into "
                        "it; clear it (jharokha_act press escape) and retry",
                        code="input_pending",
                    )
                if not bottomed:
                    bottomed = True
                    self._guard(snap)
                    box = self._shell_box(snap, p)
                    self.ex.scroll(box[0] + box[2] // 2, box[1] + box[3] // 2, -BOTTOM_TICKS)
                    self.ex.settle(box)
                    end = self.ex.now() + TIMEOUT_S / 2
                    continue
                raise _Fail(
                    "no empty prompt at the bottom of the shell: a command may still be "
                    "running (terminal.result waits for its end and returns its output; "
                    "ctrl+c with jharokha_act stops it), or this is not the prepared tab",
                    code="no_prompt",
                )
            self.ex.wait(POLL_S)

    def _put_line(self, line: str) -> str:
        """line into the shell's input: typed when short, pasted when long (the session
        fetches the clipboard, a second or so), typed when the paste never arrives."""
        paste = getattr(self.ex, "paste", None)
        if paste is None or len(line) <= TYPE_MAX:
            self.ex.type(line)
            return "typed"
        try:
            paste(line)
            return "pasted"
        except ScreenError as e:
            if e.code != "paste_failed":
                raise
            self.ex.press("escape")  # whatever part of it came in
            self.ex.type(line)
            return "typed: " + str(e).removeprefix("paste_failed: ")

    def _sent(self, line: str, typed: bool) -> str:
        """line into the input, once more when the user's own key stopped it part-way: the
        part that went is cleared (Escape, sent once the user is idle again, as all input
        is), so no half line is left at the prompt. A second stop clears it again and
        refuses."""
        for attempt in (1, 2):
            try:
                if typed:
                    self.ex.type(line)
                    how = "typed"
                else:
                    how = self._put_line(line)
                return how + ("; again after the user's key" if attempt > 1 else "")
            except ScreenError as e:
                if e.code != "user_active" or not e.sent:
                    raise  # nothing of the line went: nothing to clear
                why = str(e).removeprefix("user_active: ")
                try:
                    self.ex.press("escape")
                except ScreenError as e2:
                    raise ScreenError(
                        "user_active",
                        f"{why} The {e.sent} characters sent are still in the shell's "
                        f"input: clearing them was refused ({e2.code}); press escape before "
                        "the next command",
                    ) from None
                if attempt == 2:
                    raise ScreenError(
                        "user_active",
                        f"{why} Stopped twice; what was sent is cleared (Escape) and nothing "
                        "was run",
                    ) from None
        raise AssertionError("unreachable")

    def _send_line(
        self, line: str, p: dict[str, Any], prompt: sh.Prompt, typed: bool = False
    ) -> str:
        """line into the input row after prompt, and Enter only once the row shows exactly
        it: a line is never run with a key dropped or half of it in. Sent again once when
        it does not; then Escape clears it and nothing is run."""
        snap = self._look(fast=True)
        self._guard(snap)
        self._keys(snap, ["enter"])
        how = self._sent(line, typed)
        for attempt in (1, 2):
            seen = self._arrived(line, p, prompt)
            if seen is None:
                break
            self.ex.press("escape")
            if attempt == 1:
                self.ex.type(line)
                how += "; typed again"
                continue
            raise _Fail(
                f"the shell's input showed {seen[:80]!r} where the sent line should be, "
                f"twice; Escape cleared it and nothing was run. {_why_not_shown(seen, line)}",
                code="echo_mismatch",
            )
        self.ex.press("enter")
        return how

    def _arrived(self, line: str, p: dict[str, Any], prompt: sh.Prompt) -> str | None:
        """None once the input row shows line; else what it showed when it stopped
        changing, or when the time a line of that length can take had passed."""
        end = self.ex.now() + ARRIVE_S + len(line) / ARRIVE_CPS
        last: str | None = None
        quiet = self.ex.now()
        while True:
            rows = self._rows(self._look(), p)
            at = next((q for q in sh.prompts(rows) if q.n == prompt.n), None)
            got = sh.typed(rows, at) if at else None
            if got is not None and sh.looks_like(got, line):
                return None
            now = self.ex.now()
            if got != last:
                last, quiet = got, now
            elif now - quiet >= STABLE_S and (got or now >= end):
                return got or ""
            if now >= end:
                return got or ""
            self.ex.wait(POLL_S)

    def _reply(self, p: dict[str, Any], n: int, base: int, timeout: float) -> sh.Reply:
        """What command n printed, polled until the state prompt n+1 is on screen. At the
        timeout the view is brought to its bottom once (a view scrolled up does not follow
        new output) and looked at again; then what was printed so far goes into the
        result with the failure, coded still_running or unknown."""
        start = self.ex.now()
        end = start + timeout
        bottomed = False
        while True:
            snap = self._look()
            box = self._shell_box(snap, p)
            rows = self._rows(snap, p)
            r = sh.reply(rows, n, base)
            if r.prompt is not None:
                return r
            if self.ex.now() >= end:
                if snap.app not in (self.action.app, GENERIC, None):
                    # The user may switch apps during a long command, which must not then
                    # fail wrong_app though it was typed and is running.
                    self.res.fields["finished"] = False
                    self.res.fields["state"] = "unknown"
                    raise _Fail(
                        f"no state prompt within {timeout:g} s, and {snap.app} is in front "
                        "now: the command was typed and may still be running behind it; "
                        "nothing more was sent. Bring the terminal forward when the user is "
                        "done and call terminal.result",
                        code="unknown",
                    )
                if not bottomed:
                    bottomed = True
                    self._guard(snap)
                    self.ex.scroll(box[0] + box[2] // 2, box[1] + box[3] // 2, -BOTTOM_TICKS)
                    self.ex.settle(box)
                    continue
                self.res.output = r.lines
                self.res.fields["finished"] = False
                code, why = self._running(snap, rows)
                self.res.fields["state"] = "running" if code == "still_running" else code
                raise _Fail(f"no state prompt within {timeout:g} s: {why}", code=code)
            self.ex.wait(POLL_S if self.ex.now() - start < 10 else 1.0)

    def _write_file(self, s: Step, p: dict[str, Any], env: dict[str, Any], _: str) -> str:
        """The text into this machine's clipboard, one command that writes the clipboard
        to the file and prints its SHA-256, checked against the text's. Nothing of the
        text is typed or shown."""
        text, path = str(p["text"]), str(p["path"])
        hold = getattr(self.ex, "clipboard", None)
        if hold is None:
            raise _Fail("this executor cannot hold the clipboard; nothing was sent")
        self._prepare(s, p)
        want = sh.sha256(text)
        restore = hold(text)
        try:
            r = self._command(s, p, sh.write_file(path), typed=True)
        finally:
            restore()
        assert r.prompt is not None
        if sh.no_folder(r.lines):
            raise _Fail(
                f"nothing was written: the folder {ntpath.dirname(path)!r} does not exist "
                "(relative to the shell's location). Create it with terminal.run "
                "(New-Item -ItemType Directory) or give another path",
                code="path_not_found",
            )
        check = sh.check_hash(r.lines, want)
        size = len(text.encode("utf-8"))
        self.res.fields.update({"sha256": want, "size": size, "hash_check": check})
        self.res.exit_code = r.prompt.code
        if check == "mismatch" or not r.prompt.ok:
            shown = r.lines[0][:80] if r.lines else "nothing"
            raise _Fail(
                f"the file's SHA-256 on the remote side is not {want}: the shell printed "
                f"{shown!r}. The clipboard did not reach the session as sent, or the path "
                "cannot be written"
            )
        return f"{size} bytes, hash {check}"

    def _edit_file(self, s: Step, p: dict[str, Any], env: dict[str, Any], _: str) -> str:
        """old replaced by new in the file at path, only where old occurs exactly once:
        both go through this machine's clipboard as plain JSON, and one typed command
        (core.shell.edit_once) checks they arrived, counts old, writes the file and prints
        its new SHA-256, so an agent need not type a replace helper of its own each time."""
        path, old, new = str(p["path"]), str(p["old"]), str(p["new"])
        hold = getattr(self.ex, "clipboard", None)
        if hold is None:
            raise _Fail("this executor cannot hold the clipboard; nothing was sent")
        self._prepare(s, p)
        restore = hold(sh.edit_payload(old, new))
        try:
            r = self._command(s, p, sh.edit_once(path, old, new), typed=True)
        finally:
            restore()
        assert r.prompt is not None
        self.res.exit_code = r.prompt.code
        self.res.output = r.lines
        kind, count, sha = sh.edit_result(r.lines)
        if kind == "no_file":
            raise _Fail(
                f"nothing was written: no file at {path!r} (a relative path is taken from the "
                f"shell's location, {r.prompt.cwd!r})",
                code="file_not_found",
            )
        if kind == "clip_bad":
            raise _Fail(
                "the clipboard did not reach the session as sent (old and new arrived with "
                "other lengths); nothing was written. Retry",
                code="clipboard_mismatch",
            )
        if kind == "unknown" or count is None:
            shown = r.lines[0][:120] if r.lines else "nothing"
            raise _Fail(
                f"the edit printed no count but {shown!r}: the file may not exist or not be "
                "readable; nothing was written",
                code="edit_failed",
            )
        self.res.fields["count"] = count
        if count != 1:
            why = (
                f"old occurs {count} times: give more of the text around it so it occurs once"
                if count
                else "old is not in the file (every space and line ending counts; read the "
                "lines with terminal.read_file and copy them exactly)"
            )
            raise _Fail(f"nothing was written: {why}", code="edit_count")
        if not r.prompt.ok:
            raise _Fail(
                f"the file could not be written: {' '.join(r.lines)[:160]!r}", code="edit_failed"
            )
        self.res.fields["sha256"] = sha
        if sha is None:
            self._warn("the new SHA-256 was not read off the screen; the edit was written")
        return f"replaced once, sha256 {sha}"

    # Conditions

    def _until(self, cond: dict[str, Any], timeout: float, what: str) -> Snapshot:
        end = self.ex.now() + timeout
        while True:
            snap = self._look()
            ok, why = self._check(cond, snap)
            if ok:
                return snap
            if self.ex.now() >= end:
                if "name" not in cond:
                    raise _Fail(f"{what} {_describe(cond)} within {timeout:g} s: {why}")
                # Another chat open is not this one: what it shows instead, to name it by.
                box = self._regions(snap).get(str(cond.get("region", "")))
                shown = row_texts(inside(snap.lines, box) if box else snap.lines)
                raise _Fail(
                    f"{what} {_describe(cond)} within {timeout:g} s: {why}; nothing was read",
                    tuple(shown)[:5],
                    "not_found",
                )
            self.ex.wait(POLL_S)


def _ran_out(moved: list[int | None]) -> bool:
    """Whether the last shifts of a stitched list say it reached its end: a short one, then
    none."""
    if len(moved) < 3:
        return False
    a, b, c = moved[-3:]
    return a is not None and b is not None and c == 0 and 0 < b < a


_NUMBER = re.compile(r"[-+]?[\d.,:/%]*\d[\d.,:/%]*")


BLANK_PAD = 12  # px a wheel point keeps from any text or icon, and from the region's edges
BLANK_GRID = 8  # px between the points tried


def _blank(box: Box, taken: list[Box]) -> tuple[int, int] | None:
    """The point of box nearest its centre that lies BLANK_PAD clear of every box taken
    (text, icons) and of box's edges (a scrollbar, a pane's border); None when there is
    none."""
    x, y, w, h = box
    cx, cy = x + w // 2, y + h // 2
    xs = range(x + BLANK_PAD, x + w - BLANK_PAD, BLANK_GRID)
    ys = range(y + BLANK_PAD, y + h - BLANK_PAD, BLANK_GRID)

    def clear(px: int, py: int) -> bool:
        return not any(
            b[0] - BLANK_PAD <= px < b[0] + b[2] + BLANK_PAD
            and b[1] - BLANK_PAD <= py < b[1] + b[3] + BLANK_PAD
            for b in taken
        )

    points = sorted(
        ((px, py) for px in xs for py in ys), key=lambda q: abs(q[0] - cx) + abs(q[1] - cy)
    )
    return next((q for q in points if clear(*q)), None)


def _missed(t: readers.Table) -> list[dict[str, Any]]:
    """Empty cells in a column of numbers, as unsure: OCR misses a lone short number (a
    `0`) more than any other text, and an empty cell there is more often that than a
    blank. Said, never filled in."""
    out = []
    for c in range(max((len(r) for r in t.rows), default=0)):
        col = [r[c] if c < len(r) else "" for r in t.rows]
        filled = [v for v in col if v]
        numbers = sum(bool(_NUMBER.fullmatch(v)) for v in filled)
        if numbers < 2 or numbers * 3 < len(filled) * 2:
            continue
        name = t.header[c] if c < len(t.header) and t.header[c] else c + 1
        out += [
            {"row": r + 1, "col": name, "read": "", "second": "empty in a column of numbers"}
            for r, v in enumerate(col)
            if not v
        ]
    return out


def _new_lines(before: list[str], now: list[str]) -> tuple[list[str], bool]:
    """The lines of now a screen before did not show, in their order, and whether the two
    shared any. Counted, not merely looked up: a page's repeated `Show value` stays as often
    as it is new; what does not move (a menu beside the text, a header) is shown by both
    and taken once."""
    left = Counter(_compact(t) for t in before)
    out, shared = [], False
    for t in now:
        k = _compact(t)
        if not k:
            continue
        if left[k] > 0:
            left[k] -= 1
            shared = True
        else:
            out.append(t)
    return out, shared


_MASKED = re.compile(r"[\s•●∙·*.]+")


def _holds_text(seen: str, text: str) -> bool:
    """Whether a field reading seen shows text: all of it, or its end when the field is too
    narrow (the caret, at the end, keeps the end in view), a letter or two misread; or only
    the dots a password field masks it with."""
    if not seen.strip():
        return False
    if _MASKED.fullmatch(seen):
        return True
    want, have = _compact(text), _compact(seen)
    if not want or not have:
        return False
    if want in have:
        return True
    tail = want[-len(have) :]
    return (len(have) >= min(len(want), 4) and want.endswith(have)) or _close(tail, have)


def _line_at(lines: list[Line], hit: Hit) -> str:
    """The text of the line a hit's centre is on: a whole button label (`Save changes`)
    where the hit is one word of it."""
    x, y = hit.center
    for ln in lines:
        b = ln.box
        if b[0] <= x < b[0] + b[2] and b[1] <= y < b[1] + b[3]:
            return " ".join(ln.text.split())
    return ""


def _why_not_shown(seen: str, line: str) -> str:
    """What a sent line that did not show as sent most likely means, by what showed."""
    if not seen:
        return (
            "Nothing arrived: read terminal.body; the shell may be busy, or something in the "
            "session holds its keyboard (a taskbar window picker or a menu left open over "
            "the terminal: close it)"
        )
    if len(seen) < len(line) and sh.looks_like(seen, line[: len(seen)]):
        return (
            f"Its first {len(seen)} of {len(line)} characters showed: the rest most likely "
            "wrapped onto a row below the terminal's region (jharokha_status warns "
            "calibration_stale), not lost keys"
        )
    return (
        "It showed otherwise than sent: a misread of the row or keys mixed with others. "
        "Read terminal.body before retrying"
    )


def _front(snap: Snapshot) -> str | None:
    """The app in front: the one learnt at the taskbar place in front, else the one the
    screen's text reads as."""
    return snap.known or snap.app


def _on(snap: Snapshot) -> str:
    if snap.locked:
        return "the session is locked"
    return f"{snap.app or 'nothing recognised'} {snap.view or ''} is in front".replace("  ", " ")


def _describe(cond: Mapping[str, Any]) -> str:
    return ", ".join(f"{k}={v!r}" for k, v in cond.items())


def _holds(
    cond: Mapping[str, Any],
    snap: Snapshot,
    regions: Mapping[str, Box],
    info: Mapping[str, RegionInfo] | None = None,
    people: People | None = None,
) -> tuple[bool, str]:
    if "app" in cond and _front(snap) != cond["app"]:
        return False, _on(snap)
    if "view" in cond and snap.view != cond["view"]:
        return False, _on(snap)
    if "ready" in cond and (snap.ready is not False) != bool(cond["ready"]):
        return False, f"{snap.app} {snap.view} is still loading"
    pool = snap.lines
    if "region" in cond:
        if cond["region"] not in regions:
            return False, f"region '{cond['region']}' is not on screen ({_on(snap)})"
        pool = inside(snap.lines, regions[cond["region"]])
    if "text" in cond:
        # Of typed text over several lines, a box that scrolls shows the last line at least,
        # and of a long one, wrapped over rows whose first may be scrolled away, its end.
        # An empty text (an optional argument left out) asks for nothing.
        last = [t for t in str(cond["text"]).splitlines() if t.strip()][-1:]
        if last and not _shown(pool, last[0]):
            return False, f"'{last[0]}' is not on screen"
    if "name" in cond and not name_on(pool, str(cond["name"]), people):
        return False, f"'{cond['name']}' is not the name shown"
    if "regex" in cond and not find(pool, str(cond["regex"]), regex=True):
        return False, "the regex matches nothing on screen"
    if "gone" in cond and find(pool, str(cond["gone"])):
        return False, f"'{cond['gone']}' is still on screen"
    for key, test, miss in (
        ("before", listread.before, "nothing on screen is that old yet"),
        ("after", listread.after, "nothing on screen is that recent yet"),
    ):
        if key not in cond:
            continue
        if not str(cond[key]).strip():
            # Left out: no time to reach, so a scroll goes on to its list's end or limit.
            return False, f"no time given for {key}"
        name = cond.get("region")
        reg = (info or {}).get(name) if name else None
        if reg is None or reg.reader != "list":
            return False, f"{key} needs a list region (one whose reader is list)"
        assert name is not None
        its = readers.items(reg.reader, pool, regions[name], reg.kind, list(reg.inner), snap.frame)
        try:
            if not test(its, str(cond[key]), datetime.now()):
                return False, miss
        except ValueError as e:
            return False, str(e)
    return True, ""


TAIL = 60  # characters of a long line's end looked for: under two rows of a compose box
WRAP_ROWS = 3


def _tail(s: str) -> str:
    """The last words of s, up to TAIL characters (one word at least)."""
    words = s.split()
    n = 1
    while n < len(words) and len(" ".join(words[-n - 1 :])) <= TAIL:
        n += 1
    return " ".join(words[-n:])


TAIL_MATCH = 0.85  # share of a line's end that must read alike: a misread letter or two


def _shown(pool: list[Line], line: str) -> bool:
    """Whether typed line shows: whole on a row, or its last words (_tail) on a row or over
    the rows it wrapped onto, compared without spaces or punctuation (OCR reads a final `?`
    as `.`) and allowing a letter or two misread."""
    tail = _tail(line)
    if find(pool, line) or find(_wrapped(pool), tail):
        return True
    want = _compact(tail)
    return bool(want) and any(
        want in (have := _compact(ln.text)) or _close(want, have) for ln in [*pool, *_wrapped(pool)]
    )


SHOWN = 24  # characters of a typed text's start or end looked for in its field


def _typed(pool: list[Line], text: str) -> bool:
    """Whether text typed into a one-row field shows there: its first or last SHOWN
    characters, compared as _shown compares."""
    want = _compact(text)
    if not want:
        return True
    have = [_compact(ln.text) for ln in pool]
    return any(w in h or _close(w, h) for w in {want[:SHOWN], want[-SHOWN:]} for h in have)


def _close(want: str, have: str) -> bool:
    """want in have but for a few characters, within a stretch about as long as want."""
    if len(want) < 8:
        return False
    blocks = [
        b
        for b in difflib.SequenceMatcher(None, want, have, autojunk=False).get_matching_blocks()
        if b.size
    ]
    if not blocks:
        return False
    span = blocks[-1].b + blocks[-1].size - blocks[0].b
    return sum(b.size for b in blocks) >= TAIL_MATCH * len(want) and span <= len(want) / TAIL_MATCH


def _rows_above(lines: list[Line], button: Box, bar: int, region: Box) -> list[Line]:
    """The rows of text a field holds, top to bottom, by where its send button is: just above
    the button's row and across the region, as the field grows up from that row, or on that
    row left of its toolbar (which starts at bar), as a field of one row holds a short text."""
    _, by, _, bh = button
    rx, _, rw, _ = region

    def held(b: Box) -> bool:
        if not rx <= b[0] < rx + rw or b[1] < by - 4 * bh:
            return False
        return b[1] + b[3] <= by + 2 or (b[1] < by + bh and b[0] + b[2] < bar - 2)

    return sorted((ln for ln in lines if held(ln.box)), key=lambda ln: (ln.box[1], ln.box[0]))


WORD_JOINER = "\u2060"
# A line an editor auto-formats as it is typed: a list item, a quote, a heading, a fence.
_MARKUP = re.compile(r"^(?=[ \t]*(?:[-*+>•#]|`{3}|\(?[0-9A-Za-z]{1,3}[.)](?:\s|$)))", re.M)


def _plain(text: str) -> str:
    """text that a rich field takes as typed: a line that starts like Markdown gets an
    invisible word joiner in front, so the editor's auto-format, which looks for the marker
    at the start of the line, never turns it into a list (where Enter adds an item and the
    lines after it take its format); a tab is spaces, since Tab moves the caret out of the
    field, onto its send button among others."""
    return _MARKUP.sub(WORD_JOINER, text.replace("\t", "    "))


def _head(line: str) -> tuple[str, str]:
    """line cut after the word that brings it to 4 characters or more, and the rest."""
    n = 0
    for m in re.finditer(r"\S+", line):
        n += len(m.group())
        if n >= 4:
            return line[: m.end()], line[m.end() :]
    return line, ""


def _wrapped(lines: list[Line]) -> list[Line]:
    """Each line joined with the rows wrapped under it, up to WRAP_ROWS: the next rows
    starting at its left edge, each within two heights below the one before."""
    rows = sorted(lines, key=lambda ln: ln.box[1])
    out = []
    for i, first in enumerate(rows):
        run = [first]
        for ln in rows[i + 1 :]:
            prev = run[-1]
            if len(run) == WRAP_ROWS or ln.box[1] - prev.box[1] > 2 * prev.box[3]:
                break
            if abs(ln.box[0] - first.box[0]) <= first.box[3] and ln.box[1] > prev.box[1]:
                run.append(ln)
        if len(run) > 1:
            x, y = first.box[0], first.box[1]
            right = max(ln.box[0] + ln.box[2] for ln in run)
            bottom = run[-1].box[1] + run[-1].box[3]
            words = tuple(w for ln in run for w in ln.words)
            out.append(Line(" ".join(ln.text for ln in run), (x, y, right - x, bottom - y), words))
    return out


_ELLIPSIS = re.compile(r"(?:\.{2,}|…)$")
_CUT_DOT = re.compile(r"(\w)\.(\s*,?\s*\+\d)")
# A group's count after its cut name; OCR may lose the count and keep its comma.
_COUNT = re.compile(r"^,?\s*\+(\d+)|^,")
_PLUS = re.compile(r"\+\s*(\d+)\s*$")
_NAMES = re.compile(r",|\s(?:and|&)\s", re.IGNORECASE)  # between a group's listed names
_MIN_CUT = 4  # characters a cut name must keep to start a listed one
NAME_RATIO = 0.85  # how alike a name and what a header shows of it must read


def name_on(lines: list[Line], want: str, people: People | None = None) -> bool:
    """Whether a row shows the name want as a header does: whole, or cut short at its end
    (`Ana Ald…`), with an avatar's initials or an icon OCR read as a stray glyph or two in
    front, a character or two misread, and accents ignored. An empty name is always shown.
    want an id of the people map is the chat it names, shown under any of that chat's names
    (core.people: cut in the middle, `Ana Ald…, +2`), and not a chat whose name only starts
    the same. A person's name is not shown by a group's header that lists them, nor a
    group's by a person's, nor by a header with another count after as many names; a group
    the list names by its members, or by some and a count, is shown by a header cut shorter
    (`Ana Al…, +2` for `Ana Alder and Ben Brook`, `Ana Al…, +4` for `Ana Alder, Ben, +3`)
    when every name it shows starts the list's names in order: such a header counts the
    rest, and not always as the list entry does."""
    if people and (cid := people.chat_of(want)):
        return any(people.chat_in(row) == cid for row in row_texts(lines))
    w = _compact(want)
    if not w:
        return True
    group = lists(want)
    count = m.group(1) if (m := _PLUS.search(want)) else None
    names = [_compact(n) for n in _NAMES.split(_PLUS.sub("", want))]
    names = [n for n in names if n]
    for row in row_texts(lines):
        # A header's tabs carry counts of their own (`Files +4`): a count alone does not
        # make a row a group's.
        listed = lists(row)
        if listed != group and not (group and re.search(r"\+\d", row)):
            continue
        if w in _compact(row):
            return True
        # OCR reads a group header's ellipsis as one dot too, losing the comma at times
        # (`Ana A., +2`, `Ana. +2`).
        row = _CUT_DOT.sub("\\1…\\2", row)
        # A group chat's count follows the cut name unspaced: `Ana Ald...,+2`. Not a dot:
        # `...` would split as `.. .` and lose its ellipsis.
        tokens = re.sub(r"(\.{2,}|…)(?=[^\s.])", r"\1 ", row).split()
        for j, tok in enumerate(tokens):
            cut = bool(_ELLIPSIS.search(tok))
            if not cut and j < len(tokens) - 1:
                continue  # a cut name ends at its ellipsis, a whole one anywhere
            # What follows a cut name says whose it is: a comma or a count a group's, which
            # a person's chat starting the same is not; another count, after as many names
            # as the list entry shows, another group. A header cut shorter than the entry
            # counts more of the rest.
            after = _COUNT.match(" ".join(tokens[j + 1 : j + 3]))
            shown = after.group(1) if after else None
            if cut and bool(after) != group:
                continue
            many = " ".join(tokens[: j + 1]).count(",") + 1 >= len(names)
            if cut and count and shown and shown != count and many:
                continue
            for i in range(j + 1):
                got = _compact(" ".join(tokens[i : j + 1]))
                if not got:
                    continue
                if difflib.SequenceMatcher(None, got, w, autojunk=False).ratio() >= NAME_RATIO:
                    return True
                if cut and len(got) >= max(4, len(w) // 2) and w.startswith(got):
                    return True
                if cut and group and _starts_list(" ".join(tokens[i : j + 1]), names):
                    return True
    return False


def _starts_list(shown: str, names: list[str]) -> bool:
    """Whether a group header cut short (`Ana Alder, Be…`) shows the first of names, the
    list's own, in order: the whole ones alike, the cut one the start of its name."""
    parts = [_compact(p) for p in shown.split(",")]
    if not parts or not all(parts) or len(parts) > len(names):
        return False
    *whole, last = parts
    for got, name in zip(whole, names, strict=False):
        if difflib.SequenceMatcher(None, got, name, autojunk=False).ratio() < NAME_RATIO:
            return False
    return len(last) >= _MIN_CUT and names[len(whole)].startswith(last)


def _seen(it: Any) -> str:
    d = it.as_dict() if hasattr(it, "as_dict") else dict(it)
    return _compact(f"{d.get('who') or d.get('sender') or ''} {readers.item_text(it)}")


def _compact(s: str) -> str:
    return re.sub(r"[\W_]+", "", unaccented(fold(_ELLIPSIS.sub("", s.strip())))).lower()


def _merge(older: list[Any], newer: list[Any]) -> tuple[list[Any], bool]:
    """Items read at two scroll positions as one list, each once, and whether the two
    reads shared an item: older is the read further up. listread.merged for a list's
    items; for other readers, by their text."""
    if all(isinstance(i, listread.Item) for i in [*older, *newer]):
        return listread.merged(older, newer)
    seen = {fold(readers.item_text(i)).replace(" ", "") for i in older}
    new = [i for i in newer if fold(readers.item_text(i)).replace(" ", "") not in seen]
    return older + new, not older or not newer or len(new) < len(newer)


def _newline(s: Step, action: Action, policy: Policy) -> str:
    """The key a typed newline is: the step's, the action's, the app's policy's (Shift+Enter
    in Teams), else none (forbid)."""
    return s.params.get("newline") or action.newline or policy.newline or "forbid"


def _sends(
    action: Action, steps: tuple[Step, ...], env: Mapping[str, Any], prefix: str, policy: Policy
) -> tuple[str, str] | None:
    """The first step that would send or submit, with why: a press of a key the app's
    policy calls irreversible (Enter in Teams), or typed text with a newline that is Enter
    or such a key. None when no step would."""
    for i, s in enumerate(steps):
        label = f"{prefix}{i + 1}:{s.kind}"
        try:
            p = fill(s.params, env)
        except KeyError:
            p = s.params  # a repeat variable, filled per pass
        if s.kind == "send":
            return label, "(it clicks the send button)"
        target = p.get("target") if s.kind == "click" else None
        if isinstance(target, dict) and isinstance(target.get("text"), str):
            if word := policy.irreversible_label(target["text"]):
                return label, f"(a click on '{target['text']}': {word!r} submits in {action.app})"
        try:
            if s.kind == "press" and policy.irreversible(str(p.get("keys", ""))):
                return label, f"({p['keys']} is irreversible in {action.app})"
            if s.kind == "type":
                text = str(p.get("text", ""))
                newline = _newline(s, action, policy)
                if ("\n" in text or "\r" in text) and newline != "forbid":
                    if newline == "enter" or policy.irreversible(newline):
                        return label, f"(a newline typed as {newline})"
        except ValueError:
            pass  # a key that is no key: refused when pressed
        if inner := _sends(action, s.steps, env, f"{prefix}{i + 1}.", policy):
            return inner
    return None


def _plan(
    action: Action, steps: tuple[Step, ...], env: Mapping[str, Any], prefix: str
) -> list[dict[str, Any]]:
    out = []
    for i, s in enumerate(steps):
        try:
            p = fill(s.params, env)
        except KeyError:
            p = dict(s.params)
        p.pop("step", None)
        if s.kind == "write_file":
            p["text"] = f"<{len(str(p.get('text', '')))} characters>"
        if s.kind == "edit_file":
            for k in ("old", "new"):
                p[k] = f"<{len(str(p.get(k, '')))} characters>"
        row: dict[str, Any] = {"step": f"{prefix}{i + 1}", "do": s.kind}
        row |= {k: v for k, v in p.items()}
        for k, cond in (("unless", s.unless), ("expect", s.expect)):
            if cond:
                try:
                    row[k] = fill(cond, env)
                except KeyError:
                    row[k] = cond
        if s.steps:
            row["steps"] = _plan(action, s.steps, env, f"{prefix}{i + 1}.")
        out.append(row)
    return out


def describe(action: Action) -> dict[str, Any]:
    """What an `apps`/`do` tool lists for an action: its arguments."""
    return {
        "action": action.id,
        "summary": action.summary,
        "args": {
            k: {"type": a.type, "required": a.required}
            | ({"doc": a.doc} if a.doc else {})
            | ({"choices": list(a.choices)} if a.choices else {})
            for k, a in action.args.items()
        },
    }
