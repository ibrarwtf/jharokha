"""Reading mail in a simulated Outlook: the list read down over scrolls (each mail once, its
section, its unread bar), the reading pane read whole over scrolls, and that none of the mail
actions can press a key that sends or click inside the reading pane. Invented mails only."""

from __future__ import annotations

from dataclasses import dataclass, field, replace

import pytest
from PIL import Image, ImageDraw

from jharokha.core import actions, listread, panes, readers
from jharokha.core.actions import Runner, Snapshot
from jharokha.core.guard import Policy
from jharokha.core.locate import Hit, Miss, RegionInfo, locate, locator
from jharokha.core.models import Box, Frame, Line

from .conftest import lines_for

SIZE = (900, 600)
LIST: Box = (0, 100, 420, 480)
READING: Box = (450, 60, 440, 520)
HEADER: Box = (0, 60, 420, 36)
MENU: Box = (0, 30, 40, 24)
FOLDERS: Box = (0, 60, 300, 520)
PX = 40  # px a wheel notch moves either pane
MAIL_H, SECTION_H = 90, 36
BAR = (15, 108, 189)

# The inbox from its top, newest first: sections and mails (sender, subject, time,
# preview, unread). Ana's two Build reports differ only by their time.
INBOX: list[tuple[str, ...] | str] = [
    "Today",
    ("Ana Alder", "Build report", "24/11/2030", "All green this morning", "u"),
    ("Ben Brook", "Lunch on Friday", "24/11/2030", "Who is in", "u"),
    "Yesterday",
    ("Mia Torres", "Release notes", "23/11/2030", "Draft attached", ""),
    ("Ana Alder", "Build report", "23/11/2030", "All green this morning", ""),
    "Last Week",
    ("Rhea Quill", "Desk move", "18/11/2030", "Boxes on Thursday", "u"),
    ("Ivo Kranz", "Printer on floor two", "17/11/2030", "Fixed again", ""),
    ("Tess Park", "Quarterly numbers", "16/11/2030", "Slides inside", ""),
    ("Ben Brook", "Badge renewal", "15/11/2030", "Bring your old one", "u"),
    ("Mia Torres", "Team photo", "14/11/2030", "Smile at nine", ""),
]


def _layout() -> tuple[list[tuple[str, int, int]], list[int], list[tuple[int, int]], int]:
    """The inbox drawn at scroll offset 0: lines (text, x, y), the y of each divider, the
    unread bars (top, height), the whole list's height."""
    lines, dividers, bars = [], [], []
    y = 0
    for e in INBOX:
        if isinstance(e, str):
            lines.append((e, 12, y + 12))
            y += SECTION_H
        else:
            sender, subject, time, preview, unread = e
            lines += [
                (sender, 40, y + 14),
                (subject, 40, y + 36),
                (time, LIST[2] - 10 - 7 * len(time), y + 36),
                (preview, 40, y + 58),
            ]
            if unread:
                bars.append((y, MAIL_H - 1))
            y += MAIL_H
        dividers.append(y - 1)
    return lines, dividers, bars, y


@dataclass
class Outlook:
    """An executor over a simulated Outlook: the inbox in the list, a mail in the reading
    pane, each scrolled by the wheel turned over it. Input is recorded with its point."""

    mail: list[tuple[str, int, int]] = field(default_factory=list)  # the reading pane, at 0
    pinned: int = 1  # lines at the top of the mail that stay put (its subject)
    off: int = 0
    mail_off: int = 0
    inputs: list[str] = field(default_factory=list)
    points: list[tuple[str, int, int]] = field(default_factory=list)
    fid: int = 0
    t: float = 0.0

    def read(self) -> Snapshot:
        self.fid += 1
        rows, dividers, bars, _ = _layout()
        x0, y0, w, h = LIST
        shown = [(t, x, y0 + y - self.off) for t, x, y in rows]
        lines = lines_for([s for s in shown if y0 <= s[2] and s[2] + 12 <= y0 + h])
        lines += lines_for([("Focused", 10, 70), ("Other", 80, 70)])
        rx, ry, rw, rh = READING
        top = [(t, x, y) for t, x, y in self.mail[: self.pinned]]
        body = [(t, x, y - self.mail_off) for t, x, y in self.mail[self.pinned :]]
        floor = max((y + 20 for _, _, y in top), default=ry)
        lines += lines_for(top + [b for b in body if floor <= b[2] and b[2] + 12 <= ry + rh])
        img = Image.new("RGBA", SIZE, (255, 255, 255))
        d = ImageDraw.Draw(img)
        for dy in dividers:
            if y0 <= y0 + dy - self.off < y0 + h:
                d.line((x0, y0 + dy - self.off, x0 + w, y0 + dy - self.off), fill=(220, 220, 220))
        for by, bh in bars:
            a, b = max(y0, y0 + by - self.off), min(y0 + h - 1, y0 + by + bh - self.off)
            if a < b:
                d.rectangle((x0 + 1, a, x0 + 5, b), fill=BAR)
        frame = Frame(*SIZE, img.tobytes("raw", "BGRA"), self.fid, 0.0)
        regions = {
            "outlook.list": LIST,
            "outlook.reading": READING,
            "outlook.header": HEADER,
            "outlook.menu": MENU,
            "outlook.folders": FOLDERS,
        }
        info = {"outlook.list": RegionInfo("list", "mails")}
        return Snapshot(
            self.fid, SIZE, lines, "outlook", "mail", True, regions, {}, info=info, frame=frame
        )

    def zoom(self, box: Box) -> list[Line]:
        return []

    def click(self, x: int, y: int, button: str = "left", double: bool = False) -> None:
        self.inputs.append("click")
        self.points.append(("click", x, y))
        if _inside((x, y), LIST) and self.mail:
            # The mail clicked opens in the reading pane, its subject at the top.
            hit = next(ln for ln in self.read().lines if _inside((x, y), ln.box))
            self.mail[0] = (hit.text, *self.mail[0][1:])

    def type(self, text: str) -> None:
        self.inputs.append(f"type {text}")

    def press(self, keys: str) -> None:
        self.inputs.append(f"press {keys}")

    def scroll(self, x: int, y: int, ticks: int) -> None:
        self.inputs.append(f"scroll {ticks}")
        self.points.append(("scroll", x, y))
        if _inside((x, y), LIST):
            most = _layout()[3] - LIST[3]
            self.off = max(0, min(most, self.off - ticks * PX))
        elif _inside((x, y), READING):
            last = max((y for _, _, y in self.mail), default=0)
            most = max(0, last + 40 - (READING[1] + READING[3]))
            self.mail_off = max(0, min(most, self.mail_off - ticks * PX))

    def settle(self, box=None) -> None:  # noqa: ANN001
        pass

    def answer(self, point=None) -> None:  # noqa: ANN001
        pass

    def wait(self, seconds: float) -> None:
        self.t += seconds

    def now(self) -> float:
        return self.t


def _inside(p: tuple[int, int], b: Box) -> bool:
    return b[0] <= p[0] < b[0] + b[2] and b[1] <= p[1] < b[1] + b[3]


POLICIES = {"outlook": Policy(irreversible_keys=frozenset({"ctrl+enter", "alt+s"}))}


def run(name: str, ex: Outlook, **args: object) -> actions.Result:
    return Runner(ex, policies=POLICIES).run(actions.builtin()[name], args)


# The list


def test_outlook_mails_reads_the_list_down_each_mail_once_with_its_section_and_mark():
    ex = Outlook()
    r = run("outlook.mails", ex)
    assert r.ok, r.failed
    got = [
        (m["sender"], m["subject"], m["time"], m.get("section"), m.get("unread"))
        for m in r.items["mails"]
    ]
    want = []
    section = ""
    for e in INBOX:
        if isinstance(e, str):
            section = e
        else:
            want.append((e[0], e[1], e[2], section, bool(e[4])))
    # Newest first, both of Ana's Build reports, every section carried past its header.
    assert got == want
    assert r.fields["count"] == len(want) and "gaps" not in r.fields
    assert all(m["preview"] for m in r.items["mails"])
    assert not any("cut" in m or "below" in m for m in r.items["mails"][:-1])
    # Read downwards only, then back up to the top; nothing clicked, Ctrl+1 the only key.
    scrolls = [int(i.split()[1]) for i in ex.inputs if i.startswith("scroll")]
    assert scrolls[0] > 0 and all(s < 0 for s in scrolls[1:-1]) and scrolls[-1] > 0
    assert ex.off == 0 and "click" not in ex.inputs
    assert [i for i in ex.inputs if i.startswith("press")] == ["press ctrl+1"]


def test_outlook_mails_stops_at_from_or_n():
    ex = Outlook()
    r = run("outlook.mails", ex, **{"from": "18/11/2030"})
    assert r.ok, r.failed
    assert [m["subject"] for m in r.items["mails"]][-1] == "Desk move"
    assert "held" in r.fields["stopped"] and ex.off == 0
    r = run("outlook.mails", Outlook(), n=3)
    assert [m["subject"] for m in r.items["mails"]] == [
        "Build report",
        "Lunch on Friday",
        "Release notes",
    ]
    assert r.fields["stopped"] == "3 items"
    r = run("outlook.mails", Outlook(), **{"from": "16/11/2030", "to": "23/11/2030"})
    assert {m["time"] for m in r.items["mails"]} == {
        "23/11/2030",
        "18/11/2030",
        "17/11/2030",
        "16/11/2030",
    }


def test_outlook_mails_clicks_the_tab_asked_for_and_none_otherwise():
    ex = Outlook()
    assert run("outlook.mails", ex, tab="Other", n=1).ok
    clicks = [(x, y) for k, x, y in ex.points if k == "click"]
    assert len(clicks) == 1 and _inside(clicks[0], HEADER) and clicks[0][0] > 80


def _mail(sender: str, subject: str, time: str, preview: str, at: int) -> list[Line]:
    return lines_for(
        [
            (sender, 40, at + 14),
            (subject, 40, at + 36),
            (time, 400 - 7 * len(time), at + 36),
            (preview, 40, at + 58),
        ]
    )


def test_merging_screens_overlapping_with_a_section_between_and_one_subject_twice():
    box = (0, 0, 420, 400)
    first = _mail("Ana Alder", "Build report", "24/11/2030", "All green", 0)
    first += lines_for([("Yesterday", 12, 102)])
    first += _mail("Mia Torres", "Release notes", "23/11/2030", "Draft attached", 126)
    first += lines_for([("Ana Alder", 40, 230), ("Build report", 40, 252)])  # cut by the bottom
    # A scroll on: Mia's mail at the top, Ana's second report whole below it.
    second = _mail("Mia Torres", "Release notes", "23/11/2030", "Draft attached", 10)
    second += _mail("Ana Alder", "Build report", "23/11/2030", "All green", 110)
    a = listread.items(first, box, "mails")
    b = listread.items(second, box, "mails")
    a[-1] = replace(a[-1], below=True)  # its cell ran to the bottom (no pixels given here)
    got, overlapped = listread.merged(a, b)
    assert overlapped
    assert [(m.title, m.time, m.section) for m in got] == [
        ("Ana Alder", "24/11/2030", ""),
        ("Mia Torres", "23/11/2030", "Yesterday"),
        ("Ana Alder", "23/11/2030", "Yesterday"),
    ]


def test_a_mail_cut_by_the_lists_edge_is_marked_and_not_kept_from_its_part():
    rows, dividers, _, _ = _layout()
    h = 320
    img = Image.new("RGBA", (420, h), (255, 255, 255))
    d = ImageDraw.Draw(img)
    off = 60  # the first section and the first mail's sender scrolled off the top
    for dy in dividers:
        if 0 <= dy - off < h:
            d.line((0, dy - off, 420, dy - off), fill=(220, 220, 220))
    frame = Frame(420, h, img.tobytes("raw", "BGRA"), 1, 0.0)
    shown = [(t, x, y - off) for t, x, y in rows if 0 <= y - off and y - off + 12 <= h]
    its = readers.items("list", lines_for(shown), (0, 0, 420, h), "mails", frame=frame)
    assert its[0].cut and not its[0].below and its[0].title == "Build report"
    assert its[-1].below and its[-1].title == "Ana Alder" and not its[-1].subtitle
    assert not any(i.cut or i.below for i in its[1:-1])


# The unread mark


def _cell(fill: tuple[int, int, int], left: list[tuple[int, int, tuple[int, int, int]]]) -> Frame:
    img = Image.new("RGBA", (60, 90), fill)
    d = ImageDraw.Draw(img)
    for x0, x1, colour in left:
        d.rectangle((x0, 0, x1, 89), fill=colour)
    return Frame(60, 90, img.tobytes("raw", "BGRA"), 1, 0.0)


def test_the_unread_mark_is_the_coloured_bar_at_the_left_edge():
    white, pale = (255, 255, 255), (207, 228, 250)
    strip = (0, 0, 30, 90)
    assert panes.left_bar(_cell(white, [(1, 5, BAR)]), strip) is True
    assert panes.left_bar(_cell(white, []), strip) is False
    # Selected: a 1 px border in the bar's colour and a pale fill of its hue is no bar.
    assert panes.left_bar(_cell(pale, [(1, 1, BAR)]), strip) is False
    # Selected and unread: the bar inside the border.
    assert panes.left_bar(_cell(pale, [(0, 0, BAR), (1, 5, BAR)]), strip) is True
    # Something coloured too wide for a bar (a picture reaching in): not told either way.
    assert panes.left_bar(_cell(white, [(2, 25, (200, 60, 40))]), strip) is None
    half = Image.new("RGBA", (60, 90), white)
    ImageDraw.Draw(half).rectangle((1, 0, 5, 40), fill=BAR)
    assert panes.left_bar(Frame(60, 90, half.tobytes("raw", "BGRA"), 1, 0.0), strip) is None


def test_an_unread_false_is_kept_in_a_concise_result_and_unknown_is_left_out():
    it = listread.Item("mail", (0, 0, 1, 1), (), title="Ana Alder", unread=False)
    assert readers.plain([it])[0]["unread"] is False
    assert "unread" not in readers.plain([listread.Item("mail", (0, 0, 1, 1), ())])[0]


# The reading pane

MAIL = [
    ("Quarterly numbers for the west office", 480, 80),  # pinned at the top
    ("Tess Park <tess@example.org>", 520, 130),
    ("To: Ana Alder", 520, 152),
    ("Mon 18/11/2030 09:12", 700, 152),
    ("Show content", 520, 200),
] + [(f"Paragraph {n} of the numbers", 480, 240 + 30 * n) for n in range(1, 31)]


def test_outlook_read_reads_the_whole_mail_each_line_once_and_goes_back_to_its_top():
    ex = Outlook(mail=list(MAIL))
    r = run("outlook.read", ex, pages=20)
    assert r.ok, r.failed
    assert r.fields["mail"] == {
        "subject": "Quarterly numbers for the west office",
        "from": "Tess Park <tess@example.org>",
        "to": "Ana Alder",
        "date": "Mon 18/11/2030 09:12",
    }
    body = r.lines["body"]
    paragraphs = [t for t in body if t.startswith("Paragraph")]
    assert paragraphs == [f"Paragraph {n} of the numbers" for n in range(1, 31)]
    assert body.count("Quarterly numbers for the west office") == 1
    assert ex.mail_off == 0 and "click" not in ex.inputs and r.fields["stopped"]
    # Every turn of the wheel at one point of the pane, on no text there.
    wheel = {(x, y) for k, x, y in ex.points if k == "scroll"}
    assert len(wheel) == 1
    (x, y) = wheel.pop()
    assert _inside((x, y), READING)
    assert not any(
        ln.box[0] - 4 <= x <= ln.box[0] + ln.box[2] + 4 and ln.box[1] - 4 <= y <= ln.box[1] + 16
        for ln in lines_for(MAIL)
    )


def test_outlook_open_picks_a_mail_by_sender_and_time_and_reads_it_whole():
    ex = Outlook(mail=list(MAIL))
    r = run("outlook.open", ex, subject="Build report", time="23/11/2030")
    assert r.ok, r.failed
    clicks = [(x, y) for k, x, y in ex.points if k == "click"]
    assert len(clicks) == 1 and _inside(clicks[0], LIST)
    # Ana's second report: the mail under Yesterday, below Mia's.
    assert clicks[0][1] > 100 + SECTION_H + 2 * MAIL_H + SECTION_H + MAIL_H
    assert r.fields["mail"]["subject"] == "Build report" and r.lines["body"]
    ex = Outlook(mail=list(MAIL))
    r = run("outlook.open", ex, subject="Build report")
    assert not r.ok and r.failed["code"] == "ambiguous"  # type: ignore[index]
    assert "click" not in ex.inputs


def test_near_several_texts_picks_the_match_nearest_all_of_them():
    lines = _mail("Ana Alder", "Build report", "Mon 10:05", "x", 0)
    lines += _mail("Ben Brook", "Build report", "Mon 10:05", "y", 90)
    lines += _mail("Ben Brook", "Build report", "Sun 18:40", "z", 180)
    box = (0, 0, 420, 300)

    def at(*near: str) -> Hit | Miss:
        t = {"text": "Build report", "region": "list", "near": list(near)}
        return locate(locator(t), lines, {"list": box}, {}, box)

    by_sender, by_both = at("Ben Brook"), at("Ben Brook", "Sun 18:40")
    assert isinstance(by_both, Hit) and by_both.center[1] == 180 + 36 + 6
    # Ben sent two: his name alone is a tie, and a tie is never picked.
    assert isinstance(by_sender, Miss) and "alike" in by_sender.reason
    assert isinstance(at("Ana Alder"), Hit) and at("Ana Alder").center[1] == 36 + 6  # type: ignore[union-attr]
    assert isinstance(at("Cy Doe"), Miss)


# Safety: what the mail actions can send


MAIL_ACTIONS = ("outlook.mails", "outlook.read", "outlook.open", "outlook.unread")


def _steps(steps: tuple[actions.Step, ...]) -> list[actions.Step]:
    return [x for s in steps for x in (s, *_steps(s.steps))]


@pytest.mark.parametrize("name", MAIL_ACTIONS)
def test_no_mail_action_can_press_a_sending_key_or_click_in_the_reading_pane(name: str):
    a = actions.builtin()[name]
    for s in _steps(a.steps):
        assert s.kind in ("focus", "press", "click", "scroll", "read", "extract"), s
        if s.kind == "press":
            assert s.params["keys"] == "ctrl+1"
        if s.kind == "click":
            assert s.params["target"].get("region") in ("menu", "folders", "header", "list")
        if s.kind == "scroll":
            assert s.params["region"] in ("list", "reading")
            assert s.params.get("aim") == "blank" or s.params["region"] != "reading"
    assert actions._sends(a, a.steps, {k: "x" for k in a.args}, "", POLICIES["outlook"]) is None


@pytest.mark.parametrize("name", ("outlook.read", "outlook.open", "outlook.mails"))
def test_a_mail_action_run_sends_no_click_inside_the_reading_pane(name: str):
    ex = Outlook(mail=list(MAIL))
    args: dict[str, object] = {"subject": "Release notes"} if name == "outlook.open" else {}
    assert run(name, ex, **args).ok
    assert not any(k == "click" and _inside((x, y), READING) for k, x, y in ex.points)
    assert not any(i.startswith("type") for i in ex.inputs)
