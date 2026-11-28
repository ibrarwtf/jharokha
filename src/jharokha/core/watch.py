"""What changed on the screen: where the pixels differ between two frames, and a diff of
text lines between two reads, so an agent can ask what changed since its last read instead
of reading the whole screen again. (A background watcher that logged every change lived
here up to 0.20; no scenario used it, and `wait` and `read(since="last")` cover it.)"""

from __future__ import annotations

import difflib

from PIL import ImageChops

from jharokha.core.models import Box, Frame, Line
from jharokha.core.text import clean, wrap_untrusted

_MAX_CHANGED_AREA = 100  # px^2: a text caret, not a character


MOVED_PX = 4  # a line this close to where the same text was has not moved


def fresh(old: list[Line], new: list[Line]) -> list[Line]:
    """Lines of new that old did not have: no old line with the same text in about the
    same place. A line that moved (a terminal scrolled) is fresh, as is one whose text
    changed; one that sat there all along is not."""
    seen: dict[str, list[tuple[int, int]]] = {}
    for ln in old:
        seen.setdefault(ln.text, []).append((ln.box[0], ln.box[1]))
    return [
        ln
        for ln in new
        if not any(
            abs(ln.box[0] - x) <= MOVED_PX and abs(ln.box[1] - y) <= MOVED_PX
            for x, y in seen.get(ln.text, ())
        )
    ]


def diff_lines(old: list[Line], new: list[Line]) -> tuple[list[Line], list[Line]]:
    """Lines in new that were not in old, and the reverse, by text in reading order."""
    sm = difflib.SequenceMatcher(None, [ln.text for ln in old], [ln.text for ln in new])
    added: list[Line] = []
    removed: list[Line] = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag in ("replace", "delete"):
            removed.extend(old[i1:i2])
        if tag in ("replace", "insert"):
            added.extend(new[j1:j2])
    return added, removed


def format_diff(old: list[Line], new: list[Line]) -> str:
    """The lines that changed between two reads: added ones with their ref in the new read
    (`+ L<n> [x,y] text`, so a click can target them) and removed ones (`- [x,y] text`)."""
    sm = difflib.SequenceMatcher(None, [ln.text for ln in old], [ln.text for ln in new])
    out = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag in ("replace", "delete"):
            out.extend(f"- [{ln.box[0]},{ln.box[1]}] {clean(ln.text)}" for ln in old[i1:i2])
        if tag in ("replace", "insert"):
            out.extend(
                f"+ L{j} [{new[j].box[0]},{new[j].box[1]}] {clean(new[j].text)}"
                for j in range(j1, j2)
            )
    return wrap_untrusted("\n".join(out) or "(no text changed)")


ROW_PX = 6  # lines this close vertically sit on one row


def _reread(a: str, b: str) -> bool:
    """The same text read twice: equal but for case, spaces and punctuation, or with one
    character cut at an edge. A changed digit or word is a change ("3 unread", "4 unread")."""
    if a == b:
        return True
    short, long = sorted((a, b), key=len)
    return len(long) - len(short) == 1 and (long.startswith(short) or long.endswith(short))


def _rows(lines: list[tuple[int, Line]]) -> dict[int, list[tuple[int, Line]]]:
    rows: dict[int, list[tuple[int, Line]]] = {}
    for i, ln in lines:
        key = next((y for y in rows if abs(y - ln.box[1]) <= ROW_PX), ln.box[1])
        rows.setdefault(key, []).append((i, ln))
    return rows


def _joined(row: list[tuple[int, Line]]) -> str:
    text = "".join(ln.text for _, ln in sorted(row, key=lambda t: t[1].box[0]))
    return "".join(c for c in text.lower() if c.isalnum())


def changes(old: list[Line], new: list[Line]) -> tuple[list[tuple[int, Line]], list[Line]]:
    """diff_lines without re-reads: the added lines (with their index in new) and the removed
    ones, minus each row whose text before and after is the same read twice. The same pixels
    read twice can give "Name.. +2" then "Name." and "+2", or lose a first letter, and an
    input's reply full of those hides what the input did."""
    sm = difflib.SequenceMatcher(None, [ln.text for ln in old], [ln.text for ln in new])
    added: list[tuple[int, Line]] = []
    removed: list[tuple[int, Line]] = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag in ("replace", "delete"):
            removed.extend((i, old[i]) for i in range(i1, i2))
        if tag in ("replace", "insert"):
            added.extend((j, new[j]) for j in range(j1, j2))
    arows, rrows = _rows(added), _rows(removed)
    same: set[int] = set()
    for ay, arow in arows.items():
        for ry, rrow in rrows.items():
            if abs(ay - ry) > ROW_PX:
                continue
            a, r = _joined(arow), _joined(rrow)
            if _reread(a, r):
                same.update(id(ln) for _, ln in arow + rrow)
    return (
        [(j, ln) for j, ln in added if id(ln) not in same],
        [ln for _, ln in removed if id(ln) not in same],
    )


def format_changes(added: list[tuple[int, Line]], removed: list[Line]) -> str:
    """changes() as format_diff shows a diff: `- [x,y] text`, then `+ L<n> [x,y] text`."""
    out = [f"- [{ln.box[0]},{ln.box[1]}] {clean(ln.text)}" for ln in removed]
    out += [f"+ L{j} [{ln.box[0]},{ln.box[1]}] {clean(ln.text)}" for j, ln in added]
    return wrap_untrusted("\n".join(out) or "(no text changed)")


def changed_bbox(old: Frame | None, new: Frame, box: Box | None = None) -> Box | None:
    """Where the pixels differ (inside box, when given), or None when the frames are the
    same for our purposes."""
    if old is None or (old.width, old.height) != (new.width, new.height):
        return (0, 0, new.width, new.height)
    if old.bgra == new.bgra:
        return None
    a, b, x, y = old.image(), new.image(), 0, 0
    if box is not None:
        x, y = max(0, box[0]), max(0, box[1])
        crop = (x, y, min(new.width, box[0] + box[2]), min(new.height, box[1] + box[3]))
        if crop[2] <= x or crop[3] <= y:
            return None
        a, b = a.crop(crop), b.crop(crop)
    bb = ImageChops.difference(a, b).getbbox(alpha_only=False)
    if bb is None or (bb[2] - bb[0]) * (bb[3] - bb[1]) <= _MAX_CHANGED_AREA:
        return None
    return (bb[0] + x, bb[1] + y, bb[2] - bb[0], bb[3] - bb[1])
