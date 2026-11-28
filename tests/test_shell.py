"""core/shell.py: the state prompt, the numbered output and the file write, on synthetic
rows as the glyph reader gives them (exact) and as OCR gives them (damaged)."""

from __future__ import annotations

import hashlib

from jharokha.core import shell as sh

STATE = "JK{n} 2030-10-23 18:17:42 {ok} {code} ..\\work\\some-project"


def state(n: int, ok: bool = True, code: int = 0) -> str:
    return STATE.format(n=n, ok=ok, code=code)


def test_setup_is_one_ascii_line_that_ends_with_the_alphabet():
    assert "\n" not in sh.SETUP and sh.SETUP.isascii()
    assert sh.SETUP.endswith("-join [char[]](33..79); -join [char[]](80..126)")
    assert "function prompt" in sh.SETUP and "function jk" in sh.SETUP
    assert "PredictionSource None" in sh.SETUP and "OutputRendering='PlainText'" in sh.SETUP
    assert "TERM" not in sh.SETUP  # git's pager says the terminal is not functional under TERM=dumb
    assert "core.pager=" in sh.SETUP
    # a string of several lines (a command ending in Out-String) is numbered line by line
    assert "-split '\\r?\\n'" in sh.SETUP
    assert "function prompt" in sh.UNDO and "\n" not in sh.UNDO


def test_the_prompt_resets_the_exit_code_and_cuts_the_directory():
    assert "$global:LASTEXITCODE=0" in sh.SETUP
    assert f"$d.Length -gt {sh.DIR_WIDTH}" in sh.SETUP and "'..'+" in sh.SETUP


def test_state_rows_are_parsed_exactly():
    rows = ["   1 hello", state(3, False, 2), "> "]
    (p,) = sh.prompts(rows)
    assert (p.n, p.date, p.time, p.ok, p.code, p.row) == (3, "2030-10-23", "18:17:42", False, 2, 1)
    assert p.cwd == "..\\work\\some-project"
    assert sh.prompts(["JK3 2030-10-23 18:17:42 True 0"])[0].cwd == ""  # a root with no dir
    assert sh.prompts(["JK 2030-10-23 18:17:42 True 0 x", "JKx", "  JK3"]) == []


def test_a_state_row_joined_to_a_full_output_line_is_split_off():
    full = "   2 " + "Ana Alder " * 9
    rows = sh.split(["   1 one", full + state(5), "> "])
    assert rows == ["   1 one", full, state(5), "> "]
    assert [p.n for p in sh.prompts(rows)] == [5] and sh.idle(rows) is not None
    assert sh.reply(rows, 4).lines[-1] == full[5:]
    assert sh.split([state(5), "  " + state(6)]) == [state(5), "  " + state(6)]  # nothing before


def test_a_prepared_tab_is_told_from_an_ocr_read_too():
    assert sh.prepared([state(1), ">"])
    # OCR before the glyphs are learned: the marker in either case, its first letter lost
    assert sh.prepared(["Jk111 2O26-1O-28 18:17:42 True O ..\\x"])
    assert sh.prepared(["K1 2O26-1O-28 18:17:42 True O ..\\x"])
    assert not sh.prepared(["JX1 2026-10-28 18:17:42 True 0 ..\\x"])
    assert not sh.prepared(["PS C:\\Users\\X>", "Dockerfile"])
    assert not sh.prepared([])


def test_idle_is_the_empty_prompt_at_the_bottom():
    assert sh.idle([state(1), "> "]) is not None
    assert sh.idle([state(1), ">"]) is not None
    assert sh.idle([state(1), "v"]) is not None  # `>` read by the engine, glyphs unknown
    assert sh.idle([state(1), "v gc x"]) is None
    assert sh.idle([state(1), "> gc Dockerfile"]) is None  # text typed
    assert sh.idle(["   1 out", state(2)]) is None  # input row not on screen yet
    assert sh.idle(["PS C:\\>"]) is None


def test_an_empty_prompt_mid_pane_is_idle_whatever_is_drawn_under_it():
    # A notification over the pane's lower part reads as rows under the input row; an
    # input wraps only once it fills its row, so they are no part of it.
    toast = ["Ana Alder, +2", "Ben Brook: the report", "Send a quick reply"]
    assert sh.idle(["   7 ## Prices", state(9), "> ", *toast]) is not None
    assert sh.typed([state(9), "> ", *toast], sh.prompts([state(9)])[0]) == ""
    # the caret alone on the input row, as the engine reads it before the glyphs are known
    for caret in ("1", "|", "\ufffd"):
        assert sh.idle([state(9), f"> {caret}"]) is not None, caret
        assert sh.idle([state(9), f"\u2265 {caret}"]) is not None, caret
    assert sh.idle([state(9), "> 12"]) is None
    # text typed in the input still makes it busy
    assert sh.idle([state(9), "> gc x", "y"]) is None


def test_typed_joins_the_input_rows_wraps():
    rows = [state(1), "> cls; . { git log --oneline } 2>&1 | Out-St", "ream | jk"]
    assert (
        sh.typed(rows, sh.prompts(rows)[0]) == "cls; . { git log --oneline } 2>&1 | Out-Stream | jk"
    )
    assert sh.typed([state(1)], sh.prompts([state(1)])[0]) is None


def test_reply_strips_numbers_and_ends_at_the_next_prompt():
    rows = ["   1 one", "   2 two words", "   3 ", state(2), "> "]
    r = sh.reply(rows, 1)
    assert r.lines == ["one", "two words", ""] and (r.first, r.last) == (1, 3)
    assert r.prompt is not None and r.prompt.n == 2 and r.prompt.ok
    assert sh.reply(["   1 one"], 1).prompt is None  # still running
    assert sh.reply(["   1 one"], 1).lines == ["one"]  # what it printed so far


def test_reply_ignores_the_echo_and_older_prompts_when_nothing_cleared():
    rows = [state(1), "> . { dir } 2>&1 | Out-String -Stream | jk", "   1 a.txt", state(2), "> "]
    r = sh.reply(rows, 1)
    assert r.lines == ["a.txt"] and r.prompt is not None and r.prompt.n == 2
    assert sh.reply(["   1 old", state(1), "> "], 1).prompt is None  # prompt 1 is not 2


def test_a_row_without_the_next_number_continues_the_line_before():
    rows = [
        "   1 a line the terminal cut at the edge",
        "ge of the pane",
        "   2 12 files changed",
        state(2),
        ">",
    ]
    r = sh.reply(rows, 1)
    assert r.lines == ["a line the terminal cut at the edgege of the pane", "12 files changed"]
    # A wrapped continuation that happens to start with a number is no line of its own.
    rows = ["   1 total", "42 bytes", "   2 next", state(2), ">"]
    assert sh.reply(rows, 1).lines == ["total42 bytes", "next"]


def test_an_empty_line_is_its_number_alone():
    # The reader trims a row's trailing spaces: an empty line shows as its number only.
    rows = ["   1 Ana Alder", "   2", "   3", "   4 Ben Brook", state(2), ">"]
    r = sh.reply(rows, 1)
    assert r.lines == ["Ana Alder", "", "", "Ben Brook"] and r.last == 4
    assert sh.reply(["   1", "   2 two", state(2), ">"], 1).lines == ["", "two"]
    # A number alone that is not the next one continues the line before, as any row.
    assert sh.reply(["   1 total", "   7", state(2), ">"], 1).lines == ["total   7"]
    # An empty line joined to a line that filled the row: its number in four columns.
    rows = ["   1 as wide as the screen   2", "   3 Ben Brook", state(2), ">"]
    assert sh.reply(rows, 1).lines == ["as wide as the screen", "", "Ben Brook"]
    rows = ["   1 sum 2", "   2 two", state(2), ">"]  # a number ending a line is text
    assert sh.reply(rows, 1).lines == ["sum 2", "two"]


def test_two_rows_the_reader_joined_are_split_at_the_next_number():
    rows = ["   1 exactly as wide as the screen   2 and the next", state(2), ">"]
    assert sh.reply(rows, 1).lines == ["exactly as wide as the screen", "and the next"]


def test_a_start_that_scrolled_off_shows_in_first():
    rows = ["  18 r18", "  19 r19", state(2), ">"]
    r = sh.reply(rows, 1)
    assert (r.first, r.last, r.lines) == (18, 19, ["r18", "r19"])
    assert sh.page(12, 6) == "cls; $__jk.GetRange(11, 6) | jk 11 -p"
    assert sh.page(12, 6, base=4) == "cls; $__jk.GetRange(7, 6) | jk 11 -p"


def test_numbering_from_a_base_for_a_file_page():
    rows = ["   5 five", "   6 six", state(2), ">"]
    r = sh.reply(rows, 1, base=4)
    assert (r.first, r.last, r.lines) == (5, 6, ["five", "six"])
    assert sh.reply([state(2), ">"], 1, base=4).first == 5  # nothing printed: no paging


def test_wrapped_lines_dot_source_and_number():
    assert sh.wrapped("git status") == "cls; . { git status } 2>&1 | Out-String -Stream | jk"
    assert sh.wrapped("dir", clear=False) == ". { dir } 2>&1 | Out-String -Stream | jk"
    assert sh.wrapped("gc x", base=4) == "cls; . { gc x } 2>&1 | Out-String -Stream | jk 4"


def test_write_file_reads_the_clipboard_and_prints_the_hash():
    cmd = sh.write_file("C:\\a\\it's.txt")
    assert cmd.startswith(
        "$d=Split-Path -LiteralPath 'C:\\a\\it''s.txt'; "
        "if($d -and -not(Test-Path -LiteralPath $d)){'nofolder'} else { "
    )
    assert (
        "Get-Clipboard -Raw | Set-Content -NoNewline -Encoding utf8 -LiteralPath 'C:\\a\\it''s.txt'"
        in cmd
    )
    assert cmd.endswith("(Get-FileHash -Algorithm SHA256 -LiteralPath 'C:\\a\\it''s.txt').Hash }")
    assert "\n" not in cmd
    assert sh.no_folder(["nofolder"]) and not sh.no_folder(["AB" * 32])
    text = "line one\nline two\n"
    assert sh.sha256(text) == hashlib.sha256(text.encode()).hexdigest()


def test_check_hash_exact_folded_and_mismatch():
    h = "ab" * 32
    assert sh.check_hash([h.upper()], h) == "exact"
    assert sh.check_hash(["AB" * 16 + " " + "ab" * 16], h) == "exact"  # a hash OCR split
    assert sh.check_hash([("a8" * 32)], h) == "folded"  # OCR's 8 for B
    assert sh.check_hash(["cd" * 32], h) == "mismatch" and sh.check_hash([], h) == "mismatch"


def test_looks_like_is_exact_for_the_glyph_reader_and_loose_for_ocr():
    line = "cls; . { gc Dockerfile } 2>&1 | Out-String -Stream | jk"
    assert sh.looks_like(line, line)
    assert sh.looks_like(
        "cls;.{gcDockerfile}2>&1|0ut-String-Stream|jk", line
    )  # spaces dropped, 0 for O
    assert not sh.looks_like(line[:-3], line)  # still arriving
    assert not sh.looks_like("", line)
    # Unreadable cells, no typed character: the scrollbar's thumb in the row, the cursor.
    u = "�"
    assert sh.looks_like(f"cls; . {{ gc Docker{u}file }} 2>&1 | Out-String -Stream | jk", line)
    assert sh.looks_like(line + u, line)
    assert sh.looks_like(f"cls; . {{ gc Docker{u}ile }} 2>&1 | Out-String -Stream | jk", line)
    assert not sh.looks_like(f"cls; . {{ gc Docker{u}e }} 2>&1 | Out-String -Stream | jk", line)
    assert not sh.looks_like(u * 3 + line, line)
    # a line over four rows: a hole after a blank cell at the end of each full row
    long = (
        "cls; . { Select-String -Path a\\b\\c.json -Pattern 'x|y' | Select-Object -First 30 } | jk"
    )
    shown = f"{long[:20]} {u}{long[20:40]} {u}{long[40:60]} {u}{long[60:]}{u}"
    assert sh.looks_like(shown, long)
    assert not sh.looks_like(shown.replace("First 30", "First 31"), long)


def test_typed_stops_at_the_next_state_row():
    """An Enter pressed by hand puts a new prompt under the one a run waits at; the run must
    not read that whole prompt as its own input."""
    rows = [state(49), "> ", state(50), "> cls; . {"]
    assert sh.typed(rows, sh.prompts(rows)[0]) == ""
    assert sh.typed(rows, sh.prompts(rows)[1]) == "cls; . {"


def test_a_prompt_waiting_at_the_bottom():
    assert sh.at_prompt(["PS C:\\Users\\X>", ""]) and sh.at_prompt([state(1), "> "])
    assert sh.at_prompt([state(1), "v"])
    assert sh.at_prompt(["Jk1 2O26-1O-28 18:17:42 True O ..\\x", "≥ 1"])  # caret read as 1
    assert not sh.at_prompt(["   collected 12 items", "tests/test_x.py ....."])
    assert not sh.at_prompt([])


def test_a_page_from_the_kept_lines_says_their_count():
    line = sh.page_from(21, 19)
    assert line == (
        'cls; "total=$($__jk.Count)"; $__jk | Select-Object -Skip 20 -First 19 | jk 20 -p'
    )
    assert sh.total(["total=137", "  21 x"]) == 137 and sh.total(["  21 total=3"]) is None


def test_edit_once_reads_plain_json_and_checks_what_arrived():
    cmd = sh.edit_once("C:\\a\\it's.py", "é\n", "x")
    # the path resolved from the shell's location, not .NET's process directory
    assert "$p=Convert-Path -LiteralPath 'C:\\a\\it''s.py' -EA 0" in cmd
    assert "Get-Clipboard -Raw|ConvertFrom-Json" in cmd and "if(-not $p){'nofile'}" in cmd
    assert "-ne 2 -or $j.new.Length -ne 1" in cmd  # lengths in UTF-16 units, as .NET counts
    assert sh.utf16_len("a😀") == 3
    assert "\n" not in cmd and cmd.isascii()
    assert sh.edit_payload("a\n", 'b"') == '{"old": "a\\n", "new": "b\\""}'
    h = "0B1F" * 16
    assert sh.edit_result(["count=1", f"sha256={h[:40]}", h[40:]]) == ("count", 1, h.lower())
    assert sh.edit_result(["count=2"]) == ("count", 2, None)
    assert sh.edit_result(["clip=bad"])[0] == "clip_bad"
    assert sh.edit_result(["nofile"])[0] == "no_file"
    assert sh.edit_result(["Exception: file not found"])[0] == "unknown"
