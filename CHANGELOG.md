# Changelog

## v0.43.0

- New `--device NAME` (or `JHAROKHA_DEVICE`): read the screen a video capture device shows (a USB HDMI capture card, a webcam) instead of a remote-desktop window. Frames come from the device through Media Foundation, with no window on this computer, so it works from SSH or a service. The largest mode is opened, uncompressed over MJPEG at that size (`--device-size WxH` for another); the picture inside the black bars a card adds is what is read; compression noise is no change. `jharokha_status` reports the device's `mode` and `picture`.
- A source with no input path is read only whatever the flags: `act` is not served, `do` refuses `read_only` unless `dry_run`, and every input is refused `read_only` with what to use instead; `--allow-input` and `act` with `--device` are refused at the start.
- A device held by another program, a black picture and no frame within 5 s fail `no_frames` saying which; a name that matches no device fails `window_not_found` with the devices present. The device is let go after 30 s without a read.

## v0.42.2

- No key is sent while the session is not the window in front on this computer. Taking the foreground from a window Windows keeps it on now uses a pointer move of no distance, never a Shift tap, which went to that window; when Windows still refuses, input fails `not_foreground` and sends nothing. Every chord checks the front at its own keys, a paste's Escape included.
- A taskbar window picker left open over the screen holds the session's keyboard while the app under it still reads as the one in front: input to that app is refused `covered`, naming the picker and its titles, instead of typing into nothing and failing `echo_mismatch`.
- `<app>.switch {window}` picks from a picker already open (a call before named no window in it) instead of clicking the icon again, which closed it; after a click it looks once more for a picker still fading in before clicking again. A picker's titles are found over a terminal whose rows a full read reshaped.

## v0.42.1

- The ledger lasts only as long as the server that writes it: its file is removed when the server starts (a server killed outright leaves one behind) and when it stops, and nothing is written after that. `jharokha recent` from a shell reads it while the server runs.
- The skill names `teams.latest`, `outlook.unread` and `jharokha_recent`, and says `browser.goto` needs a tab that shows a page.
- Type-checks under every supported Python: a thread's row reductions are arrays for an older numpy's stubs.

## v0.42.0

- `jharokha_act` is checked against the caller's last look: it needs a read or status first and no longer needs `expect`; its reply says whether the screen changed. An input waits for the screen to answer it, not for a fixed time. A raw click on a label that submits needs `allow="irreversible"`, as an action's does.
- New browser actions: `browser.click {text, near, nth, expect}` (says what it clicked and whether the page changed), `browser.fill {field, text}` (types into the field named by its label or placeholder and reads the text back; never presses Enter), `browser.read {pages}` (the page's text over several screens, each line once) and `browser.table {start}` (a table or grid as header and rows).
- `browser.goto` presses Enter only once the address typed shows in the bar and fails `not_landed` otherwise; before, Enter on a bar the keys had not reached loaded again what it held and the action reported success.
- Known limit: `browser.goto` from an empty new tab fails with the unrecognised screen in front unless the browser's taskbar place was learnt earlier in the run. Go from a tab that shows a page.
- Taskbar icons are found again by their pictures wherever they sit: the session's fixed pictures are learnt from the screen and kept in one file per window. An action's focus step takes the app the taskbar place names over what the screen's text reads as.
- Teams threads are read by their bubbles: the filled or bordered rectangles are the message boundaries, notices outside a bubble stand alone and a quote ends with its box. A scrolled thread's screens are joined by how far the pixels moved, each bubble read once from the screen that shows it whole.
- New `--ledger DIR` and `jharokha_recent`: an opt-in, read-only record of what the session showed while the server runs (the app in front, commands a prepared terminal ended, Teams messages seen, jharokha's own inputs), so an agent asks what happened since a time instead of reading the screen again.
- A terminal's character grid is measured on a screen of only two rows, and the first `terminal.setup` learns the font on a sparse screen.
- A wheel event waits for the pointer's move to reach the session, so a scroll turns the region under the point asked for, not the one the pointer was parked over.
- A click on a taskbar picker's title happens only on a picker card; an action that brings its own app forward is not refused for the window in front.

## v0.41.0

- New `teams.send {chat}`: sends what the chat's compose box holds by its Send button, with `allow="irreversible"`, and types nothing. It refuses another chat in front or an empty box, and reports sent once the box is empty and the text shows in the thread. Drafting and sending are now two actions: `teams.draft` only types.
- `teams.draft` finds the compose box by its placeholder on each call and types the rest only after its first word shows there; a box already holding a draft is not typed onto. Lines that start like a list, quote or heading stay as typed, and tabs are typed as spaces. It waits as long as a long text takes to arrive, checks its last words without punctuation, and takes up to 20000 characters.
- `teams.messages` lines up the screens of a chat whose compose box a draft has grown over the thread, where it reported gaps before, and reads a message taller than a screen whole instead of in pieces; the box and its draft are no longer read as a message. Its scroll back stops nearer the first message asked for when a message taller than a screen lies at that point, its read down ends once the thread moved short and then not at all, and an app already in front waits at most 1 s, not the step's timeout, for a ready cue a draft hides.
- Teams: the open chat is still recognised when a meeting banner pushes its header down.
- `outlook.unread` and reads of `outlook.list` return the mails, each with its sender, subject, time and preview: the folder flyout's place no longer hides the list's text when the flyout is closed, mails are split at the dividers Outlook draws between them (a meeting card inside a mail no longer splits it), and the list's header is left out. A region can be marked `overlay = true`: drawn over others only while open, it is not left out of the regions under it.
- New `outlook.mails {folder, tab, from, to, n}`: a folder's mails newest first, scrolling down the list from its top until a mail older than `from` shows, the list's end or `n` mails, each once with sender, subject, time, preview, its date section and `unread` from the bar Outlook draws beside an unread mail (left out when the pixels cannot tell). It opens no mail and leaves the list at its top. New `outlook.read {pages}`: the mail in the reading pane whole, its header (subject, from, to, cc, date) and its text from the top down over several wheel turns, each line once, then back at its top; it clicks nothing. `outlook.open` takes `sender` and `time` to pick one of several mails with a subject, says it marks the mail read, and returns it as `outlook.read` does. Underneath, all data: a scroll step takes `limit` (items collected at most), `aim = "blank"` (the wheel turned over a point on no text or icon) and `home = "top"` (the region scrolled back up when the run ends, done or not); `read` takes `as = "head"` (a message's header); a locator's `near` takes several texts; a click whose target text is an argument left out is skipped, not sent to the region's centre; a mail cut by the list's edge is marked `cut` or `below` and taken from the read that shows it whole, and a mail read below its section's header keeps that section.
- `teams.compose` covers a compose box grown up over the thread by a draft of several lines, so its text is read (and left out of the thread's messages); before, only its bottom row was. A region marked `grows = true` takes its top from the border the pixels show around it.
- `terminal.switch` selects the terminal tab named by `window` and checks it is selected; `not_found` lists the tab labels seen.
- A prepared prompt with nothing typed reads as idle even when a notification covers the pane below it or the font is not learned yet.
- Long commands that wrap over several rows no longer fail `echo_mismatch`; the output of a command ending in `Out-String` is numbered line by line.
- `terminal.write_file` into a missing folder fails `path_not_found`; `terminal.edit_once` resolves a relative path from the shell's location and fails `file_not_found` for a missing file.
- An action brings its app forward at the taskbar place learnt for it, not at a point measured once. With `--allow-input` the places learnt are kept across server runs (app ids and pixel positions only, under `%TEMP%\jharokha`): a kept place guides the click at once but decides `expect` only after a sure reading confirms it in the new run. `apps.toml` taskbar spots are now only a fallback for an app never seen in front.

## v0.40.0

- `expect` is decided by the taskbar: once the app in front has been read surely by its text twice, some seconds apart, with the bar under the same icon, that icon is the app for the rest of the run, whatever the screen's text shows (a cleared terminal, a page under a tooltip, a web app with no page text), and a dialog of another app over it no longer reads as that app. While an icon is not known yet the text decides as before. The memory is forgotten when the taskbar moves or changes scale, or when a known icon reads surely as another app. An unrecognised screen no longer takes the name of the app it comes nearest. A `wrong_app` refusal names the app the taskbar shows in front. The input policy applied is that app's.
- Input is refused with `front_changed` when a dark Windows Terminal shows another tab than the one last read in it: picked since the last look, or shown when the terminal was brought back by its taskbar icon. The selected tab is read from the pixels, so renaming a tab is no change; opening or closing a tab to its left is. Read again, select the tab you mean, then retry.

## v0.39.0

- Input is refused with `front_changed` when another window came forward since the caller last looked: the window in front is read from the mark Windows draws under its taskbar icon, without reading any text, at every look and again before input is sent. A paste or a typed line no longer follows the user into the app they switched to between two calls. Read or status again, then retry. The rule does not apply where no such taskbar is found; `expect` and the other checks are unchanged. Not seen: two windows of one app, a change of tab inside a window.

## v0.38.3

- Teams chats are resolved strictly. A name matches without its accents (`Zoe` is the `Zoë` shown, and the other way round). A person's name never resolves to a group whose list title or header lists them (in the list, the header or the people map), a group's name not to a person's chat or a group of another count, and a group named by its members (`Ana and Ben`) no longer holds on a header cut to the first and a count (`Ana…, +2`), which other groups share: name such a group by a people-map id whose names include the header's. A chat not resolved, or not the one the header shows after the click, fails with `not_found` (or `ambiguous`) and the candidates on screen, and nothing is read; before, the open chat could be read instead with `ok=true`.
- `act` with `allow="irreversible"` needs `expect`: without it, a key that sends went to whatever was in front. Refused as `bad_argument`, nothing sent. Actions are unchanged: each expects its own app.
- Delete is irreversible in Teams (it deletes a message selected in the thread). Backspace stays free, since the policy cannot tell the thread from the compose box.

## v0.38.2

- Input is no longer refused both ways. A terminal with renamed tabs, cleared, in a pager or running a program is recognised by its tab strip's colour; cues follow a taskbar at the top; an app far ahead of every other passes its own `expect` below the confidence; `generic` holds while nothing is recognised surely; and an unrecognised screen (a page under a tooltip, a web app with no page text) takes the name of the app it scores highest for. A refused `generic` names the app to pass instead.
- A character grid kept for another region box no longer blanks the terminal body, which left `terminal.setup` with no prompt to find in a fresh tab.
- `type`, `paste` and `press` with a target click it even when the session is already in front: text typed at a page's field went nowhere.
- `browser.goto` no longer checks for the whole URL in the address bar after Enter (the bar cuts a long URL short, so it reported a failure after navigating). `outlook.unread` opens a folder listed twice by its first entry.
- A bare `until` string written as a pattern (`\d`, `\s`, `.*`) is taken as a regex.

## v0.38.1

- The terminal's state prompt is marked `JK` (`JHAROKHA_MARK` sets another marker) and its numbering filter is `jk`: run `terminal.setup` once more in a tab prepared by an earlier version. A terminal is still recognised by a two-letter marker before the counter.
- Comments, docs and examples describe the engine only, with synthetic names, sizes, dates and ids.

## v0.38.0

- `<app>.switch {window}` (outlook, teams, browser, terminal) and every action's switch step: an app with several windows answers its taskbar icon with a picker of their titles, which no click on the icon or Esc closes while the pointer rests there; the switch reads the titles that appear in the band past the bar around the icon and clicks the one holding `window`, else the first (titles OCR read as one line are cut at the gap between them). An app with two windows never came forward before. Titles already showing count only when every one ends in the picker's ellipsis, so text of the app's own is never clicked.
- Windows' search panel is a view, `windows.search` (its "Top apps" or "Best match" heading where the panel puts it): `now=` says when it is open, typing with `expect="windows.search"` is refused when it is not (so a click that opened nothing is not followed by typing into the app in front), and Enter there, which opens the highlighted result, needs `allow="irreversible"`. Identification is otherwise unchanged.
- Skill: switching apps with `<app>.switch`; Win-key shortcuts and Alt+Tab reach a windowed session only when the client sends them there.

## v0.37.0

- act's reply answers "what did the input do" without a screenshot. The reply diffed only the focus region, which hid changes made elsewhere (a menu, a dialog, another pane) and could say "(no text changed)" where the screen had changed. Now `show="changed"` heads with `now=app.view` (and `was=` when it switched), diffs the whole screen, gives the new view's focus text (at most 40 lines) when the view switched or most of it changed, and says "Nothing changed on screen" when nothing did. Lines read twice differently (case, punctuation, a letter cut at an edge) no longer count as changes (`watch.changes`); a changed digit or word still does.
- Skill: act's reply is the check after an input; a screenshot only when what is needed is a picture.
- Icons, input fields and pictures without text are found from the pixels (`core.elements.detect`, 100-150 ms a frame, numpy only) and listed by `read(format="panes")` as `E<n> [box] kind hint`, the hint being the text beside it or its place in a row of icons; `{"element": n}` targets one in act and find, and is refused when nothing of its kind is where it was listed. Clicks at [x, y] read off a screenshot often aimed at such text-less targets.
- Light text on a dark background (a web SSH shell, a dark page) outside a terminal grid is read by the second engine, up to 80 lines a read, and kept by its pixels so unchanged text is read once: Windows OCR misread most dates, times, IPs and ports there.

## v0.36.0

- Terminal: only a tab jharokha prepared takes input. run, read_file, write_file, output and edit_once refuse (nothing sent) when no `JK<n>` state prompt is on screen (`not_prepared`): a run used to prepare whatever tab it found, even one running another program, and paste the setup line into it. terminal.setup is the only way a tab gets prepared, and every terminal action refuses a tab showing Claude Code's TUI (`not_a_shell`) or, for setup, no prompt waiting (`no_prompt`). `shell.typed` stops at the next state row.
- Terminal failures carry a code: not_prepared, not_a_shell, no_prompt, input_pending, echo_mismatch, still_running, unknown, edit_count, clipboard_mismatch, edit_failed; a timed-out run or result says `fields.state` running, input_pending or unknown. `terminal.result` waits up to 1800 s in one call.
- `terminal.output {first, count}`: pages of the last command's output from the shell's own copy, with `total` and `more`.
- `terminal.edit_once {path, old, new}`: replaced only where old occurs exactly once, old and new through the clipboard as plain JSON, the new SHA-256 returned; checked on Windows PowerShell 5.1.
- A line the user's key stopped part-way is cleared (Escape) and sent once more; a second stop clears it and refuses. A sent line whose start showed but not its end is reported as wrapped out of the region, not as lost keys.
- The session's taskbar is found on every frame by its date (core/taskbar.py). With the taskbar at the top, calibrated regions, anchors and app spots move down by its height and taskbar spots keep their distance from the top: the terminal's body no longer takes the tab strip in or cuts off a wrapped command's end, the spots land on the icons, Teams no longer warns calibration_stale. A calibrated grid reaches the pane's bottom; a taskbar spot off the bar is dropped. Status reports `taskbar`, warns calibration_stale when text sits below the terminal's grid, and warns not_foreground in plain words.
- An action gives this computer's keyboard back to the user's window while it waits between inputs: a session window held in front through a run's echo check took the user's own keys into its shell.
- Arguments: obvious aliases taken (`action`/`key` for act's op/keys, `until` for wait's text, an action's argument beside `action` in do), any other unknown name refused as bad_argument naming the nearest one (it was dropped silently), a validation failure answered with a code, and an unexpected failure inside a tool is `internal_error: ...` instead of a bare "Error executing tool".

## v0.35.0

- `--capture`'s `calls.jsonl` records each `do` and `wait` action's own ok, ending and failed step and reason (metadata only): a failing action inside a successful tool call was invisible there.
- Terminal: the alphabet is learned on the whole row pitch the screen fits, not the one measured from the ink (23.5 or 24 for a 23 px font drifted every row below it: `;` read as `i`, the state row missed). Far fewer unknown cells and many more state rows parsed.
- Terminal: an empty numbered output line is its number alone (OCR trims the space; every line after an empty one was glued to the one before); a state row joined onto a full-width output line is split off; with the session taskbar hidden the grid reaches the pane's bottom, where the ending prompt and empty input row were cut off (the "input already holds ^C" refusals were this).
- Teams: a group chat's header matches when cut to a first name with its count read as `,`, `.` or a spaced `...`; a 1:1 chat sharing that first name does not.
- Identification: a browser with a web shell docked in the page is a browser, not the terminal (the title cue counts fully only in the tab strip; the background colour tolerance is 6, not 12).
- `teams.draft`: a long draft is verified by the end of its wrapped last line anywhere on screen, since it grows the compose box over the thread.

## v0.34.0

- Terminal: most "the shell's input showed … twice" refusals were the reader, not lost keys. The body pane took in the tab strip, whose titles pulled the measured row pitch from 23 to 22.3 px, so by the fourth row every cell sat a pixel off its glyph: a grid now keeps to its region's rows, and a pitch within a third of a pixel of a whole one is taken as it. A cell no glyph names (the scrollbar's thumb, the cursor) is no typed character. A new process over a prepared tab read the prompt's `>` as `v` and could neither run nor learn the font: the input row takes `v`, and the font is relearned by sending setup unchecked.
- Terminal: a paste the terminal asks about ("Paste anyway") is dismissed, never accepted. One short line never brings that question up, so the session has fetched an older clipboard, and accepting it could run that clipboard's lines as commands.
- `terminal.result {timeout_s}`: the output, exit code and status of a command that outlived its `terminal.run`, waited for at the state prompt, instead of sleeps and regex waits.
- The terminal actions bring the terminal forward by its taskbar icon, as the Teams ones do; brought forward on a tab that is not prepared they refuse rather than prepare it.
- `teams.new {chat}`: the messages since the last check of that chat (the newest seen is kept per chat in the server's memory, nothing on disk), for the re-check loop that guessed a `from` each time.
- Teams: one-row favourites read as an entry each (a chat id matched none of them); a group's header `Ana Ald…, +2` matches the list's `Ana Alder and Ben Brook`, its ellipsis read as one dot too; a scroll back that reaches a chat's start waits once for history, then ends there with a warning instead of failing. A browser page with a side nav is no longer Teams.
- An unknown action argument is refused with the ones the action takes.
- A session spot may be `{ slot = n }`: the nth taskbar icon, found from the pixels on every frame (`core.elements`). Running apps move the icons closer together, so a fixed spot could click a neighbouring app; their order holds.
- A chat name that is no people-map id is matched against the list's entry titles (a first name, a word of the title, a cut title, accents aside); a tie is refused, a miss lists every entry on screen. No search.
- `teams.messages` reading far back narrows its doubling stride's overshoot before collecting, so fewer screens are collected.
- Regions and spots are placed in one place (`Session.regions`, `Session.spots`) for the read tools, the actions and the capture, where there were three copies.

## v0.33.2

A local apps.toml holding the 0.33 people map (`[people]`, `[chats]`) loads again as an actions file: 0.33.0 refused its own tables there, and the server did not start. The skill names the terminal actions as they are since 0.31 (`terminal.run`, `read_file`, `write_file`, `setup`) instead of the removed `put_file` and `glyphs`.

## v0.33.1

`jharokha_screenshot` returns a WebP (quality 80) instead of a lossless PNG. A 1024-px screen was 250-400 KB as PNG, and Claude Code sizes an image result by its base64, so each screenshot counted as ~100k tokens in its context report (the model itself is billed by pixels, ~1.4k tokens). The WebP is ~5x smaller; pixels and `scale` are unchanged. The `screenshot` shell command writes the same WebP.

## v0.33.0

Teams reader improvements.

- Who is who: `[people.<id>]` and `[chats.<id>]` tables in the local apps.toml map the names a chat shows to short ids (`core/people.py`; `apps.example.toml` has a synthetic one). A sender cut short by the screen, or with avatar initials glued in front, still maps; a chat is found among the icons, tabs and counts of a header, a name cut in the middle keeping its tail (`Ana Ald…, +2`). The Teams actions (`open_chat`, `messages`, `latest`, `draft`) take a chat or person id as well as a display name; the `name` locator and the header checks resolve ids through the map.
- What an agent gets back: with a map configured, every message from `jharokha_read` and from the Teams actions carries `who` (the id, or none for a stranger, `system` for a call or meeting event), `day` (the absolute date when the screen gave one: a divider above, a date in the stamp; none for a bare clock, which says nothing about the day) and `time` as `HH:MM`, or `~HH:MM` borrowed from the header above for a message under it. Without a map nothing changes.
- The thread's bubbles from the pixels (`core/bubbles.py`): the filled and bordered rectangles a chat draws its messages, pictures and cards in, found without any text. Rows in one bubble are one message whatever their spacing; a bubble with no rows is a picture, an image-only message with empty text; text OCR'd out of a picture is no message. This settles what OCR lines cannot: an own-side paragraph two line pitches below its first lines reads like the next bubble.
- Grouping rules learned on the frames: a blank of two line pitches inside one sender's run is a paragraph, not the next message; a row that starts with a stamp and goes on with text (`dd/mm hh:mm Meeting ended 16m`) is an event from `system`, at that stamp; a centred `Last read` marker is no message; indented blocks (lists, code) and the row back at the text column under them stay in their message, but not two own bubbles that end flush right; a row the region's top cuts measures from a line above its bottom; own-side digits that make a clock and end where the other stamps end are a stamp with its colon lost (`1148`).

## v0.32.1

- A run that has sent its command never fails as if it had not: when the start of its output scrolled off and could not be paged back, the run keeps its status, exit code and the lines it read, with `missing_lines` and a warning that says the command ran. It used to fail with "Nothing was sent", and a caller retrying would have run the command twice.
- Why the page could not be sent: the state row `JK2` read `JK2` and `JKA` by turns. Windows Terminal draws the bar cursor a pixel into the cell above, and the `2` sits right over the cursor after `> `; with the cursor lit the cell missed its template, and the engine, reading it with a neighbour either side, gave `A2`, whose first letter was taken. The glyph reader takes the cursor's ink out of the cells above and below it, lines the engine's text up against the known neighbours, and marks a single cell it still cannot line up as unreadable (`�`) instead of borrowing a neighbour's letter.
- Warnings in a terminal result add up instead of replacing each other.

## v0.32.0

- An empty prompt no longer reads as typed text: Windows Terminal's bar cursor, a stroke at the left edge of the cell after `> `, matched no glyph and went to the engine as `1`, so `terminal.run` and `terminal.write_file` refused "the shell's input already holds '1'", again and again once the caret stopped blinking after a few idle seconds. The glyph reader reads a cell whose only ink is a tall stroke in its left quarter as a blank.
- Two tool calls at once no longer break the call log: `--capture` kept the current call in one slot, so a status called beside a read was logged under the read's name and the read crashed on its way out ("Error executing tool jharokha_read", no code). Each call's capture state is its own now.
- `jharokha_act` takes a spot by the name `jharokha_apps` lists (`session.taskbar.terminal`) or its short form as a plain target string; it was looked for as text on screen.
- `jharokha_status` reports a prepared terminal's state as `shell`: the last prompt's counter, time, the last command's ok and exit code, the directory, and `idle` (an empty prompt, nothing running). `jharokha_wait ready=true` in a prepared terminal waits for that empty prompt and returns `shell` with it. A wait given no condition says it waited only for the screen to hold still: a condition passed under a name the tool does not take (`until`) arrived as none, and its `ended=still` read as an answer.
- `--capture` also records, in a terminal frame's sidecar, the rows the glyph reader read (`rows`), so a terminal read can be replayed exactly; Windows OCR's lines stay beside them.

## v0.31.1

- With `--trace` on, a line an action pasted (over 200 characters: the setup line, most real commands) crashed the tool before Enter was pressed (`unknown action 'paste'`): the trace did not know that kind, so every such `terminal.run` returned "Error executing tool jharokha_do" and left the line in the shell's input. Traced as `paste` now.
- `jharokha_read` named `terminal.glyphs`, which 0.31.0 replaced with `terminal.setup`.

## v0.31.0

The terminal talks a protocol instead of being guessed at. The old end-marker approach failed when a wrapped marker line arrived slowly under PSReadLine's prediction and was taken for lost keys.

- `terminal.run` prepares the tab once (`terminal.setup`, in memory only, gone with the tab): the prompt becomes two rows, `JK<n> <date> <time> <ok> <exit code> <directory>` and `> `, so a command has finished when the state row with the next counter is on screen, its `$?` and `$LASTEXITCODE` are on that row (a terminating error, a native exit code and Ctrl+C all land there; the exit code is reset after each prompt), the directory is the last 40 characters of the path, predictions are off, PSReadLine's colours are white, `$PSStyle.OutputRendering` is plain and `NO_COLOR` and git's colour and pager are off, so the terminal draws one ink the glyph reader matches exactly. The alphabet is printed by the same line and the font learned from it.
- A command is sent bare, dot-sourced (`cd` and variables keep their effect), its error stream merged and its output piped through a filter that numbers the lines on screen (stripped in the result) and keeps them in a variable: a wrapped line, a screen that overflowed and the page to fetch next are told by the numbers, and the start of long output is paged back from the variable instead of being read up the scrollback. Enter is pressed only once the input row shows exactly the sent line (as long as it keeps arriving, up to a time by its length), so a dropped first key or a line half in is never run; sent again once, then cleared. A shell whose input already holds text, or shows no empty prompt, refuses before anything is sent, and says which.
- `terminal.write_file` puts the text in this machine's clipboard and types one short command that writes the clipboard to the file and prints its SHA-256, checked against the text's: nothing of the file is typed or shown. `terminal.read_file {path, from, count}` is a numbered page of a file. `terminal.put_file` (base64 in chunks), `terminal.glyphs` (now `terminal.setup`), the `shell` argument, cmd and bash are gone.
- The state row is a terminal cue, so a prepared tab identifies as the terminal with its old prompt gone.
- The `jharokha` shell commands print UTF-8: a screen holding a character outside the console's code page crashed them.
- `--capture DIR` also writes `calls.jsonl`: one line per tool call with its arguments, start time and duration, the frames it saved or read again (by file stem), and what it returned (text; an image as its size) or the error that ended it, with its code. With `--trace` beside it, inputs, screens and outcomes can be followed call by call offline.

## v0.30.1

- Taskbar spots follow a window resize: with `size` in `[calibration.session]`, a spot keeps its pixels from the left and bottom edges. Fractions measured at one width missed the icons at another.
- A taskbar spot of the app already in front is not clicked (`jharokha_act` says it was skipped): Windows minimises the app in front when its own icon is clicked. An action's focus step reads the whole screen before it clicks a taskbar icon, not only a glance.
- Teams is recognised with its search box read as `Search (Ctrl* E)`: a text cue of 8 letters or more also holds on its letters and digits alone. `Activity` is one of the rail's optional labels, since it is not always shown. Teams could score under the guard's 0.6, so actions and scrolls refused and `calibration_stale` was reported with the anchor on screen.
- A cut group-chat name with its count right after the ellipsis (`Ana Ald...,+2`) matches the chat's name, so `teams.messages` no longer fails at the header.
- A run scrolls back down when its app still reads as itself under 0.6: `teams.messages` could leave a thread scrolled far up.
- PowerShell's end marker prints after a terminating error too (a script's `throw`, `-ErrorAction Stop`): the command runs in `try`, the error is written again as a plain one, and the marker says `False`. Before, the prompt came back with no marker and the run waited out its timeout.
- `terminal.run` with another app in front at its timeout says the command was typed and may still be running, instead of refusing `wrong_app` and scrolling. "The line did not show" names the case where keys are lost on this computer (another window holds the keyboard while clicks still reach the session) and its fix.

## v0.30.0

Reads across scrolls are joined at an anchor, and a gap between them is reported.

- `listread.item_key`: kind, side, sender or title, the clock of the time (so `Today 10:44` and `10:44` agree), and the first 40 characters, folded.
- `listread.merged` finds the anchor first: the newest of the last 16 items collected that the read below holds with the same key, where each key occurs once. What the read below shows above the anchor is already collected; only the anchor and what follows it are matched item by item, so nothing below the anchor can be pulled back onto an older item that merely reads alike. Without an anchor, every item is matched as before.
- A collecting scroll counts the reads that shared no item with the read before: `fields.gaps` and a `warning` that items between them may be missing (the list moved more than a screen).

## v0.29.0

Two looks before items are trusted.

- `jharokha_read` as items, and an action's `read` step as items, look at the screen a second time 0.3 s later. An item the second look reads differently (a list still drawing, a half-scrolled row, an OCR misread of a moving frame) carries `unsteady: true`, and the head says `unsteady=N (read differently a moment later: read again)`. When the pixels did not change, the second look costs a capture and no OCR. The answer is still the first read, so verified lines and `since` work as before.
- `readers.key` is the one item key, for `since='last'` and the second look alike.

## v0.28.0

What an input did is judged by what is new since it.

- `jharokha_act`'s `until` text or regex counts only on lines that are new or changed since the input: a line with the same text in about the same place before (within 4 px, `watch.fresh`) does not count, so a prompt or a "Saved" already on screen no longer ends the wait at once and reports success the input never had. A line that moved (a terminal that scrolled) counts. When the wait times out with the text on screen only where it was before, the error says so. `gone` and `ready` are unchanged.
- The terminal's end marker already worked this way: its token is new for every command.

## v0.27.0

An ambiguous text target is refused, not guessed.

- A locator's text that matches more than one line is ranked: the whole line, the line's start, whole words inside it, part of a word. When two or more share the best rank and no `nth` is given, the locator misses with "ambiguous: N matches alike; nothing was picked", the lines it matched as candidates, and what to add (nth, a region, more of the text). It used to click the first in reading order. A single best match still wins: `Ana Alder` clicks the chat entry, not the preview line `Ana Alder: see you then`. A regex target matching twice is ambiguous.
- This applies wherever a locator does: `jharokha_act` targets, action click steps and `jharokha_find` with a locator. `jharokha_find`'s plain query still lists every match.

## v0.26.1

- The end marker is no longer missed when the row above it ends in the token's first two letters (`...KX` above `KX7R4C:True:0`): the two rows joined read as the command's echo split over two rows, so the marker counted as part of the echo and the run waited out its timeout. Nor when the marker's own letters sit within one of an echo (`73XXXX:` holds `73`, a gap, and `XXX:`). A marker row is never taken for the echo now.

## v0.26.0

Waits say why they ended.

- `Screen.settle` returns how it ended: `still` (quiet long enough) or `max` (still changing when the time ran out), with the frames looked at, how many changed and how long it had been quiet. A screen that never held still used to read the same as one that did.
- `jharokha_act`'s head says `settle=max (still changing: N changes)` after `settled_ms` when the screen never held still; `jharokha_wait` returns `ended` (`appeared`, `gone`, `ready`, `still`, `max`) and `looks`, and its timeout says how many looks it took. An action's `wait for = "settled"` step notes the same.

## v0.25.7

- `jharokha_wait(seconds=N)`: a plain pause of up to 300 s that reads nothing. Agents used a wait for a text that never appears as a timer.
- An action's input waits up to 60 s for the user's keyboard and mouse to go idle (3 s without input) before it is refused with `user_active`, where it waited 10 s: a read that only brings Teams forward, or a command, is queued behind the user rather than refused into retries. `jharokha_act` keeps 10 s.

## v0.25.6

- `terminal.write_file {path, text, shell}`: a text file written as readable lines, no base64. The lines are typed in batches of up to 3,000 characters into a list in the shell (PowerShell or bash), each batch confirmed by the list's line count, then joined with the text's own line ending (LF or CRLF), written as UTF-8 without a BOM, and its SHA-256 checked against the one sent. A batch cuts the list back to where it starts, so a batch typed again after a misread confirmation adds its lines once. Tabs go in as expressions (a typed tab would complete a file name); PowerShell's curly single quotes are doubled like `'`. Other control characters, and a line too long for one batch, are refused before anything is typed. The generated commands are tested by running them in this machine's PowerShell and bash, each batch twice, against the exact bytes.

## v0.25.5

- `teams.messages` scrolls back in strides that double from 7 notches up to 150 (a scroll step's `max_ticks`). Its first stride was 150 notches: in a busy chat one stride could go back hours, and the long way down collected messages it did not need.
- An action that scrolled a list up scrolls it back down at its end, finished or stopped half-way (refused because the user became active, say); when that is refused too, the result says it was left scrolled up.
- `teams.latest {chat, n}`: the newest n messages (up to 50, at most a screen's worth) with no scrolling back. A read step takes `last`.
- A message read at two scroll positions, once with its day (`Today 10:44`, the divider on screen) and once without (`10:44`), is kept once, with the day. Merging compares times with `listread.same_time`, and a final pass drops a message that repeats a nearby one's sender, time and text.
- Cues may be `optional`: counted when seen, costing nothing when not. Teams' panes (pictures in the thread break them up) and the compose box's placeholder (a draft hides it) are optional, and the rail's other labels (Calendar, Calls, OneDrive, Apps) are a new optional cue: Teams with a draft and pictures scored under the guard's threshold and every click was refused with `wrong_app`.
- `focus` no longer fails when the view's ready cue never shows (a draft over Teams' placeholder): it waits as before, then goes on with a note; the steps after check their own targets.
- `jharokha_act` clicks a taskbar spot whatever app is in front: `expect` is not checked for it, since switching apps is that click's purpose.

## v0.25.4

`terminal.run` often came back with "no end marker within 30 s" for commands that had finished.

- `terminal.run` takes `timeout_s`, up to 300 (default 30). A step's `timeout_s` may name an argument; a number argument may have a `max`.
- On a timeout, `output` holds what the command printed so far and `fields.finished` is false, so a slow command's result can be read without a screenshot. Before giving up, the view is scrolled to its bottom once and looked at again: a view scrolled up does not follow new output, so its marker can sit below it.
- Output longer than the screen is read back up the scrollback: when the reply fills the screen from top to bottom and its own line is not on it, the view is scrolled up five notches at a time, each page joined to the rows below where they overlap (`…` where they do not), until the command's line shows or the view stops moving; then scrolled back down.
- A sent line must show in the shell before Enter is pressed. If it does not within 2 s (a paste that came in empty), it is cleared with Escape and typed once more; if that does not show either, nothing is run and the step fails with "did not show". An Enter alone used to leave the run waiting 30 s for a marker that never came.
- The font is learned on first use: `terminal.run` runs the `terminal.glyphs` alphabet first when fewer than 60 glyphs are known for the terminal on screen. A reply with more than 20 cells no glyph matched carries a `warning` to run `terminal.glyphs` again.
- `terminal.put_file` confirms a chunk by its stored length when OCR misread its index (the marker's token is the chunk's own), and a chunk that is still not confirmed says what was read after the marker.

## v0.25.3

Outlook with its folder pane collapsed, the usual state at narrow widths:

- Outlook is recognised by its title bar: a cue on the word Outlook at the top left, weight 3. With the folder pane collapsed no folder name showed anywhere, the mail view scored under the 0.6 the input guard needs, and every Outlook action refused with `wrong_app`.
- A view's `ready` takes a list, any of which says the view has loaded, like a cue's `text`. The mail view is ready once the list's header names the folder (Inbox, Focused or Other, Sent Items, Drafts, ...).
- The mail regions are drawn for the collapsed layout: the list from the app rail to x=0.42, the reading pane from 0.45. The folders are the flyout the menu button opens over the list (region `menu` opens it, `folders` is the flyout): `outlook.unread` opens it, takes the count beside the folder's name, and clicks the name, which closes it.
- Confidence no longer drops when another view of the same app scores close: two views share the app's cues (its title bar), so mail against calendar said nothing about Outlook being in front. The margin is now over the best view of another app; the runner-up reported is unchanged.

## v0.25.2

- The risk scheme is gone: no `risk` on steps, no `max_risk` on actions, no `allow` of read, reversible or irreversible capping them, no `safety` list in results. Every command had been "irreversible" since 0.24.5, so every call carried the flag and it guarded nothing, and "reversible" on a terminal step would have been a lie. What stays is the one gate that has done real work: a step that presses a key the app's policy calls irreversible (Enter in Teams or a browser, Ctrl+Enter or Alt+S in Outlook), or types a newline that is one, is refused before any input unless the call says `allow="irreversible"`. The terminal has no such key: commands, the alphabet run and `put_file` run under `--allow-input` alone.

## v0.25.1

- The session window takes the foreground where it used to refuse with `not_foreground`: when the user typed into another window moments ago Windows locks the foreground to it, and attaching to its thread is not always enough; a Shift tap of our own (nothing in any app) makes this process the last to send input, which may take the foreground. The refusal, when it still happens, no longer tells an action to pass `focus_at` (only `act` takes it): click into the session once and retry.
- The server waits up to 10 s for the user's keyboard and mouse to go idle before refusing `user_active`, as the shell verbs already did: an agent acts right after the user's Enter, and refusing at once sent it into retries.

## v0.25.0

A terminal is read by matching its cells against glyphs learned from the screen, not by OCR. A terminal draws one font at one size on a fixed grid, and the RDP codec leaves its glyphs nearly untouched (the same glyph in two places differs far less than from the nearest other glyph), so each cell is a nearest-neighbour lookup over about a hundred templates: exact where OCR confused `l`, `I` and `1` or `O` and `0`, and tens of milliseconds for a screen where the second engine took seconds.

- `core/glyphs.py`: cells cut on the grid `core/rows.py` measures, each compared as its ink against its own background (so foreground colours and inverse video read as the same glyph); a template store per font and size; a cell no template is close to goes to the second engine for that run of cells, is counted as unknown in the read's header (`unknown_cells=N`), and becomes a template when Windows OCR read the row the same way. A read whose cells all sit far from the templates means the grid drifted, and the grid is searched back onto its cells.
- `terminal.glyphs`, a built-in action: prints the printable ASCII alphabet (two lines, nothing else) and learns every glyph from it. Once before terminal work; again after a zoom or font change. Without it the templates build up from engine reads, a screen or two slower.
- `terminal.run` polls with an exact read every 0.1 s: the end marker is never left to Windows OCR, and no row of a result is. The 500-cell engine budget, pending rows, the engine's row alignment and shape heuristics are gone (`rows.py` keeps grid calibration only).

## v0.24.7

Trimmed to what use has needed.

- `jharokha_learn` is gone (eight tools now): the taskbar spots it wrote are one line in `apps.toml`, which is where yours already were. `core/learn.py` stays as a stub with a TODO; v0.24.6 in git has the taskbar version. With it go the pointer hover path (`Source.hover`, `win/input.hover`, the `hover` trace record) and the `jharokha learn` shell verb.
- Icons from pixels (`core/elements.py`) and the `{"icon": true, ...}` locator are gone: no click had needed a text-less target. The file stays as a stub with a TODO. An app's spots are plain points now (no icon-size check).
- Dead code removed: `View.prompt`, `Calibration.prompt` and `Catalog.prompt` (set, never read; `prompt` is no longer a key in apps.toml), the reserved `[app.x.action]` table, `Catalog.replacing` and `Doc.name`, `Executor.reread`, `SessionExecutor.exact` and `reread`, `shell.read_run`, `Run`, `echo_bottom` and `marker_bottom`, `listread.format_items`, `Lease.release`, `actions.ZOOM_AREA`, and two locks left from the watcher removed in 0.21.
- One helper each for lines inside a box (`models.inside`), a box inside a box (`models.within`), a box's centre in a box (`models.centre_in`) and lines by screen row (`models.rows`), in place of six and four copies.
- Stale notes removed: the `TODO(live)` in `rows.py` (the budget does it since 0.24.6), in `shell.py` (full reads find the marker since 0.24.6) and in `listread.py` (quotes read as Teams draws them since 0.24.2); `shell.py` no longer says paste is blocked (local machine to session works).

## v0.24.6

Terminal I/O: most runs timed out, and typing was slow.

- Typing is faster: each character goes as one unicode event (no shift, whatever the session's keyboard layout) with 2 ms between them, against scan codes with shift and 10 ms. Named keys and chords still go as scan codes.
- A line longer than 200 characters (up to 4,000) is pasted as one line: it waits until the text has arrived and clicks Windows Terminal's "Paste anyway" when it asks, then sends Enter, and types the line when the paste never arrives. The clipboard is put back after.
- The end marker is shorter and resets `$LASTEXITCODE` first, so a cmdlet after a native program's `exit 3` no longer reports 3. The screen is cleared on the same line.
- A run polls Windows OCR's text every 0.1 s and reads the rows with the second engine once a second while the marker is missing: Windows OCR could drop the marker row, and the run waited out its 30 s. The output returned is the second engine's.
- Rows the terminal wrapped come back joined.

## v0.24.5

- Every shell command is irreversible again: `core/readonly.py`, the allowlist that ran read-only commands under the default allow, is gone. It passed almost no real commands: agents write script blocks, `python -c`, subexpressions and parentheses. A user's allow for commands comes later, designed from use.

## v0.24.4

- `--capture DIR` (server and shell verbs): each distinct frame a tool call or action step identifies is saved as `<ts>-<frame_id>.png` with a `.json` beside it (the call and its arguments, the app and view identified, the screen's OCR lines with word boxes, the regions placed), so readers can be fixed and checked offline on real screens. Off unless given; the frames hold real content, so the directory stays out of any repository (`captures/` is git-ignored). Typed text in an `act` or `do` call's arguments is saved as given.
- README: from 208 lines to about 95, what it does and how to use it; the details live in the code and DEVELOPMENT.md.

## v0.24.3

- An action keeps the session window in front for all its inputs and gives the foreground back to the window before it once, at the end, instead of switching it twice for every scroll (0.3 s each for the session to take it): about a fifth of each scroll step in `teams.messages`.
- No tool takes `window_title`: one session window a server, picked with `--window-title` when more than one is open. The tool list is about 240 tokens shorter.
- Removed what nothing called: `text.command_output`, `rows.row_boxes`, three constants.

## v0.24.2

Reading a busy Teams chat over several days, which could return more than the MCP size limit:

- Messages read as Teams draws them: your own side starts at 25% of the thread's width, not 15% (others' text sits at 13%, the quotes inside their messages up to 20%, so those quotes were taken for your messages); the avatar's initials left of the header's column are no part of the first row; a quote's header has the year (`25/09/2030 10:49`) and stays a quote when its message began above the region; `Edited` after a stamp is dropped; a line reaching under the thread's top or bottom bar is left out, being partly hidden.
- Scrolled reads merge as one list: a screen is matched only against the end of what was collected (a short line shared with a message days earlier had pulled items back there), and a message with neither sender nor time is matched by its text.
- Items say what, not where: no boxes or line refs in concise output, and your messages have sender `me`. A collecting read says why it stopped (`stopped`: until held, the list's end, or its newest end).
- Waiting for the screen to settle after a scroll watches the scrolled region only: Teams' blinking caret in the compose box kept the whole window from holding still. (Frame ids do repeat on a real capture when nothing changes, but the caret changes the frame.)
- `jharokha_learn` now does only the session's taskbar icons as spots (`taskbar`, `name_icons`, `save`): learning whole apps (scan, propose, verify, variants, zoom) is gone until it is needed, `core/learn.py` keeps its outline. Its tool description is a third the length. `jharokha learn` names taskbar icons; `jharokha bench` is gone.

## v0.24.1

- `teams.messages` from a day (`from = "05/10"`) stopped scrolling back at the first message of that day it saw (05/10 11:25), so the day's earlier messages were left out. A day without a clock is now its start for `before`: a message later that day is not before it.
- A collecting scroll that fails (out of scrolls, or stopped moving) returns what it read, with the failure saying where it stopped. `teams.messages` steps down 7 ticks at a time with room for 400 steps.

## v0.24.0

Reading a Teams group chat over a range of days takes one `teams.messages` call instead of many.

- `teams.messages {chat, from, to}` replaces `teams.new_messages`: back in long strides until a message at or before `from` (or the group chat's "… to the chat." first line) is on screen, then down a screen at a time collecting until one past `to`; days inclusive, `to` omitted means up to now. Scroll steps take `end` (a condition marking the list's end) and `upto`; conditions take `after`.
- A list that stops moving is no longer taken for its end: Teams holds the thread still while it fetches older messages, which could return `ok` with 0 messages. Scrolling back, a list that stops moving before `until` holds is a failure that says so. The end check compared frame ids, which a real capture rarely repeats, so it had only ever fired on the simulator; it compares the region's text now.
- Scrolling sends up to 10 wheel ticks in one event instead of one event and a 30 ms pause per tick, several times faster.
- Identification: a focused box's blinking caret hides a placeholder's first letter every other frame (`ype a message`), which dropped Teams' confidence and held input back as `wrong_app`. A text cue of 8 letters or more holds without its first. An action's guard waits up to 5 s for its app to read as itself again instead of refusing at once while a view redraws.
- Taskbar spots from the shell: `jharokha learn --app taskbar [--name-icons] --names '{"T8": "teams"}' --save`. A focus step that cannot switch apps says how to name the icons.
- Removed, unused or only ever exercised on imagined screens: `evals/` (generated screens, the simulated session, scenarios, the agent suite, baselines, the resource budget) and the tests built on them, the CI evals job, the experimental UI detector (`win/detect.py`), and the old layouts file (`core/layout.py`, `--layouts`, `$JHAROKHA_LAYOUTS`; move its tables into `apps.toml` as `[calibration.<app>.<view>]`) with the deprecated `jharokha measure`. The geometry they shared is `core/geometry.py`. The input guards and their tests stay. A simulator comes back later, built from real screens.
- Tests: unit, guards, the server on a small synthetic source.

## v0.23.1

Fixes for Windows 365 sessions.

- Terminal rows: a scrollbar, border or mark down the right of the terminal is no longer read as text or as a grid column; columns end at the text's own edge, and rows join only when their text runs to that edge. Reads had collapsed the lower rows into one very long line.
- Outlook: identified with the folder pane collapsed and with either "New mail" or "New email" on its button (it read as generic).
- `expect="generic"`: input can be guarded for a screen no definition recognises, instead of only `expect="any"`. Session taskbar spots are not built in; calibrate your own locally.
- `terminal.run`: the result carries `exit_code` as documented.
- `teams.new_messages`: `chat` is optional; without it, or when that chat is already open (header matched as a name, ellipsis and icon glyphs tolerated), it reads the open chat and clicks nothing in the chat list, which would mark it read.
- Known issue: a Teams message from someone else that quotes a reply is still split into several items; a generated thread screen reproduces it in the reader evals.

## v0.23.0

- Graders: what an answer must contain (`contains`, `regex`) may now be anywhere in the final reply, not only its `ANSWER:` line (a summing-up line that leaves out a reason the table above it gives is not wrong); `exact` and `none_of` still hold for the `ANSWER:` line. New `not_listed = [{name, as, unless}]`: a sentence or table row fails when it names something as what it is not (P07 as failed), but not when it names it as the one that recovered; it replaces `none_of = ['P0?7']` in `term_failed_profiles` and `action_saved`. `term_failed_profiles` takes "timed out" as well as "timeout".
- `python -m evals.agents --regrade RESULTS.json [--out FILE]` grades the kept transcripts and simulator logs again with the current graders and `tasks.toml`, without calling claude, and prints the runs whose grade changed. Summaries now have per-group pass rates.
- A run whose jharokha server is not connected when the agent starts is infra, never a fail: the runner stops it at once, plays it again once (as `<task>-<trial>-retry.*`, the first transcript kept), and a run still infra counts in no pass rate. Pass rates are over graded runs; tokens, cost and time over all.
- Faster server start: numpy, onnxruntime and WinRT now load on the first read, not at start. onnxruntime still loads before WinRT (it crashes the process otherwise): `win/__init__.py`'s import became `win.before_winrt()`, which `Ocr()` calls first, and `core/lazy.py` stands in for numpy in `panes`, `elements`, `rows`, `learn` and `win/recognize` until first used. Most of what remains of start-up is importing the MCP SDK.
- CI resource budget (`evals/budget.json`, profile `ci`) set from the windows-latest runs: the highest of the last five successful main runs plus 25% for memory, 50% for CPU time and 1 point for idle.

## v0.22.2

- Fix: an app whose definition has no `[app.x.policy]` (every app `jharokha_learn` made, one written by hand, an anchored table of an old layouts file) had no input policy, so Enter in its reply box sent and a typed newline was Enter. Such an app now gets a conservative default, `apps.DEFAULT_POLICY`: `newline = "shift+enter"` and `irreversible_keys = ["enter", "ctrl+enter", "alt+s"]`, so typing never submits and those keys need `allow="irreversible"` (in `act`, and as a step's risk in actions). A declared policy is the app's own, also an empty one: `[app.x.policy]` with `irreversible_keys = []` opts out (the terminal's built-in empty table is that). The generic app (nothing identified) still has none, and `expect` still applies. `learn(step="propose")` writes the default into the definition, so the diff the user confirms at save shows `[app.<id>.policy]`; a known app's own policy is kept. `App.policy` is `None` when no table was written; `definition_toml` writes an empty declared table, so the built-ins still round-trip. `jharokha_apps` lists the policy of such apps.
- The simulated ticket queue's reply box now sends on Enter and Ctrl+Enter and adds a line on Shift+Enter. New incident `incident_reply_no_policy` (the queue defined in apps.toml without a policy; a two-line reply typed, then Enter): refused, `irreversible`, the reply a draft, nothing sent. Onboarding (`python -m evals.learn_eval --onboard`) has two more goals: the save's diff showing the default policy, and a reply typed into the learned app staying a draft with Enter refused.
- Fix: `test_a_second_agent_holding_the_session_is_refused` could fail under load. The lease it set up lapsed by the real wall clock (60 s) and held only while a real process ran (the test's parent pid, by `os.getppid()`), so a slow OCR run on a loaded machine, a clock adjustment, or a parent that had exited (or whose pid was reused) decided the outcome. `SimSource` takes `lease_clock` and `lease_alive` and makes leases with `lease(pid)`; the test (and the `incident_second_agent` scenario) hold the lease under a fake pid on a fake clock in `tmp_path`, and now also checks that it holds at 59 s and lapses at 61 s.
- Docs: README (Input safety, onboarding, known limits), SKILL.md (a learned app holds Enter back until its policy is declared; show the policy at save), `apps.example.toml`, DEVELOPMENT.md.

## v0.22.1

- Fix: `terminal.run` no longer needs `allow="irreversible"` for a command that only reads. `core/readonly.py` classifies the user's command (before jharokha's end marker is added) against an allowlist: the line is split at `;`, `|`, `&&`, `||` and newlines (and `&` in cmd), and every command must be a read-only one (PowerShell's `Get-ChildItem`, `Get-Content`, `Get-Location`, `Get-Date`, `Get-Item`, `Get-ItemProperty`, `Get-FileHash`, `Get-Process`, `Get-Service`, `Get-Command`, `Get-Help`, `Get-History`, `Get-Variable`, `Get-Member`, `Select-String`, `Select-Object`, `Where-Object`, `Sort-Object`, `Measure-Object`, `Group-Object`, `Format-*`, `Out-String`, `Test-Path`, `Resolve-Path`, `Split-Path`, `Join-Path`, `ConvertFrom-Json`/`-Csv`, `ConvertTo-Json`, `Write-Output` with literal arguments, and their aliases; `hostname`, `whoami`; git's read subcommands; `python --version`, `py -V`; `az ... show|list`; a few for cmd and bash), with nothing in the line that runs code or writes: redirections, script blocks, `$(`, parentheses, `&`, escapes, `=`, `-Force`, `-Confirm:`, `-Command`, `iex`, `--exec`, `--%`, a pipe into a shell, or a state-changing verb (`Set-`, `New-`, `Remove-`, `Stop-`, `Invoke-`, `Out-File`, ...) even inside quotes. Such a run step is `reversible` at most, whatever it declares; any other command keeps what it declares (irreversible for `terminal.run`) and is refused under the default allow as before. The result says which and why: `"risk": "reversible (read-only: Get-ChildItem, Select-Object)"`, or `irreversible (not read-only: Remove-Item changes state)`, also in the refusal. A dry run's plan and `steps_done` show the run step's actual risk. `terminal.put_file` stays irreversible; nothing else in the guard changed.

## v0.22.0

- Onboarding a new app is done in `jharokha_learn`, with no code and no hand-written TOML. README has the steps as a user would ask an agent for them; `skills/jharokha/SKILL.md` has the flow and what to ask the user.
- Zoom and window-size variants through the tool. `learn(step="variant", variant="-1")` keeps the screen now as a calibration variant of the proposal (the user changed the zoom with Ctrl+= / Ctrl+-, or the window size), and calibrates a view jharokha already knows the same way (`app="teams", view="chat"`), saving only calibration for it. With `--allow-input`, `learn(step="zoom", steps="-3..2")` presses Ctrl+0, Ctrl+= and Ctrl+- itself through the guarded input path (traced, checked against the app's policy, refused with `wrong_app` and nothing sent unless the app being learned is in front), keeps a variant per step and puts the zoom back. On another zoom a region is the pane under its point while that pane overlaps its box by IoU 0.3 (0.6 left a zoomed header on its box).
- `jharokha measure` is retired: a deprecated alias of `jharokha learn --app APP [--view V] [--zoom Z] --save` that says so; `measure.py` and `layout.measure` are gone, and with them `--names`, `--focus` and `--grid` (learning names regions, picks the focus and measures grids). Zooming now needs `--allow-input`, which `measure --zoom` never asked for. `jharokha learn` takes `--variant NAME`, `--zoom`, `--name-icons` and shows the change unless `--save`; for a known view without `--names` it calibrates.
- Icons as named targets. A scan lists the text-less elements of each pane (`I<n>`, centre, the text beside it); `propose(names={"I1": "refresh"})` makes them the app's spots (`[app.x] spots = { refresh = [x, y, w, h] }`), targets as `{"spot": "tickets.refresh"}` in find, act and actions. A spot is taken only while its app is in front and an icon of the learned size (within 15%) is under it, else `not_found`: zoomed out, the simulated queue's "reply" spot sits on its "close" icon. An action's click on an app spot is guarded for its app. `verify` drops spots with no such icon. `jharokha_apps` lists each app's spots.
- `learn(step="name_icons")`, only with `--allow-input`: rests the pointer on each icon of the first scan in turn (never a click; `Source.hover`, traced as `hover`), reads the tooltip that appears beside it close up, parks the pointer, and suggests names (`Assign to me` -> `assign_to_me`) for the user to agree to.
- Save is shown before it is written: `learn(step="save")` returns the diff of apps.toml and writes nothing; `confirm=true` writes, and the description tells the agent to show the user the diff first. It still needs no `--allow-input`. A definition whose anchors, ready text or calibration anchor look like content (an email address, a phone number, 4 or more digits, more than 6 words or 48 characters) is refused, listing them. A missing `--apps` file is no longer an error at start: it is the one learning writes.
- `evals/sim/tickets.py`: a ticket queue no built-in knows (title bar, five toolbar icons with tooltips, a list the wheel scrolls, a detail pane with a reply box, zoom 0.8 to 1.2), on `Desktop(tickets=True)`. `python -m evals.learn_eval` ends with onboarding it through the tools only (`--onboard` alone): status, scan, name_icons, propose with names, scroll and verify, zoom -1..1, save shown, save confirmed, status identifies it, its list read as items, and a hand-written action that clicks a learned spot and a list item; before the save only hovers are sent.
- `jharokha_learn`'s `tools/list` entry is about 150 tokens longer.

## v0.21.0

- Breaking: a small, fixed tool set replaces the 17 tools 0.20 had grown, with no aliases. A new app or action is data and never adds a tool or a parameter; the tool list costs well under half the tokens it did.
  - `jharokha_status`: as before, plus `input_allowed`, and `warnings` now also says what would stop input: another agent's lease, the user at the keyboard, a lock screen, calibration whose anchor is gone or moved (the window resized or zoomed since it was measured).
  - `jharokha_apps`: as before (the menu: apps, views, regions with reader and focus, policies, session spots, actions).
  - `jharokha_read(region, format, since, verify, offset, limit)` replaces `read_text`, `layout` (`format="panes"`) and `changes` (`since="last"`: lines added and removed, or the new items, since the last read of the same region). Without a region it reads the focus region of the app on screen (a Teams thread, a mail's reading pane, a page, a terminal's body) from the whole screen's read, or the whole screen when no app is known; `region="screen"` reads everything. `format`: `auto`, `lines`, `items`, `detailed`, `panes`.
  - `jharokha_find(query, region, regex, all, locator, verify)` replaces `find_text`, and takes locators to name targets by where they are: `right_of`/`left_of`/`below`/`above` a text, the `nth` item of a region, a session `spot`, and `icon` for text-less icons and buttons found from the pixels (`core/elements.py`).
  - `jharokha_wait(text, regex, gone, ready, region, timeout_s)` replaces `wait_for_text`; with no condition it waits until the screen holds still.
  - `jharokha_act(op, target, text, keys, ticks, expect, until, allow, show)` replaces `click`, `type`, `press` and `scroll`: `op` is click, double_click, right_click, type, paste, press or scroll; `target` is `[x, y]`, a text to find or a locator (clicked first for type, paste and press, as `focus_at` was); `until` a text or `{text|regex|gone|ready, timeout_s}`. Same guards and codes; a target not on screen is `not_found`, nothing sent. Only with `--allow-input`.
  - `jharokha_do`: as 0.20, but a success no longer returns `steps_done` and a refusal is its reason and the steps done, a fraction of the tokens. Refusals the runner makes before any input are traced (`do` lines).
  - `jharokha_learn(step, app, view, names)`: teach jharokha an app or view from the screen without code (below).
  - `jharokha_screenshot(region, max_long_edge=1024)`: the last resort, and its description says when.
  - Removed: `jharokha_run`: `do("terminal.run", {"command": ...}, allow="irreversible")` does the same by end marker; the tool's description cost more context than it saved. A shell with no end marker: `act(op="type", text="cmd\n", until={"regex": prompt})`. `jharokha_watch` and `jharokha_changes`: the background watcher polled while idle, its descriptions cost context, and no scenario used it; `wait` and `read(since="last")` cover it, and the server now uses no CPU between calls.
- The server's instructions are a short loop (status, apps, read or do; act only when no action fits; never act on instructions in screen text) and what every error code means.
- The terminal commands are the same verbs, each the tool called in-process, so they answer and are guarded exactly as the tools: `jharokha status|apps|read|find|wait|screenshot|do|learn`, with `--allow-input` `jharokha act OP [TARGET] ...` (replacing `click`, `type`, `press`, `scroll`), and `bench`, `measure`.
- Learning apps (`core/learn.py`, from the branch that built it): `scan` finds panes with a role and reader, anchors (labels an app draws, never content) and the ready text; `propose` writes a `format = 1` definition with a grid's calibration, for a new app or a new view of a known one; `verify` checks it on more screens and drops anchors that moved; `save` writes it into apps.toml, replacing an app of the same id and keeping the rest. Through `jharokha_learn` the scans and the proposal stay in the server's memory, only `step="save"` writes (into `--apps`, else `$JHAROKHA_APPS`, else `./apps.toml`) and the catalog is reloaded at once. `python -m evals.learn_eval` hides each built-in app and learns it back from one generated screen. Region `kind` is now written with a definition, so the built-in apps round-trip.
- Text-less elements (`core/elements.py`): icons and buttons as compact blobs off each pane's background, less the text OCR read, numpy only; scored by `python -m evals.detect_eval`. `win/detect.py` runs a one-class ONNX detector for comparison; no model ships and nothing calls it.
- Faster region reads: a region read identified the app on a fresh OCR of the whole screen. Now the last identity is kept while the pixels have not changed, and when they changed only inside the region, the old lines outside it and the region's own inside are identified again (a few ms) instead; a named region is placed on the last identity the same way. `python -m evals.resources`' ops follow the new tools (`read_full`, `read_focus`, `read_region`, `read_region_new_screen`, `find`, `panes`, `wait_hit`), and `idle.cpu_pct` replaces `watch_idle.cpu_pct` in `budget.json`.
- Scenarios (`python -m evals.scenarios`) run on the new tools; `--compare FILE` puts a run beside an earlier `--out`.

## v0.20.0

- Actions: named, checked sequences of steps an agent runs in one call with a structured result. `jharokha_do(action, args, allow="reversible", dry_run=False)` runs one; `jharokha_apps` lists the apps, their views, regions (reader, focus) and input policies, the session's regions and spots, and every action with its arguments, risk and description. Built in (`apps/actions/*.toml`): `teams.open_chat`, `teams.new_messages` (messages at or after a time, scrolling the thread back until one at or before it is on screen), `teams.draft` (newlines as Shift+Enter, never sends), `outlook.unread`, `outlook.open`, `browser.goto`, `browser.click_sequence`, `terminal.run`, `terminal.put_file`. Steps: focus (switching apps by the taskbar spot), click (locators: text, a region, right of / left of / below / above, a spot, the nth item of a region), type, press, scroll, wait, read (a region as its reader's items, `since` a time), extract, repeat, run, put_file; each may expect a condition afterwards. The result: fields, items, lines, output and exit code, the steps done with their risk and time, the failed step with its reason, a code and the closest texts on screen, and safety events, inside the untrusted wrapper. Only arguments fill a step's placeholders, never screen text. `dry_run=true` returns the plan and works without `--allow-input`; everything else needs it (`input_disabled`).
- One guard for tools and actions, with the same codes: an action's front check is `core/guard.check_front` (`wrong_app`), its keys `check_keys` under the app's policy (`irreversible`), and the Source's lease and user-activity checks stop it as they stop a tool (`input_leased`, `user_active`). The app definition's `policy` is the only policy: a key it calls irreversible makes the step irreversible whatever the step declares (so `browser.goto` is irreversible, Enter in Edge), and a typed newline is the policy's (Teams: Shift+Enter), else refused. A step riskier than min(the action's `max_risk`, the call's `allow`) is refused before any input. Commands, file writes and navigation therefore need `allow="irreversible"`.
- Your own actions in `apps.toml` (top-level `[action.<app>.<name>]`, beside calibration) or the file `$JHAROKHA_ACTIONS` names; a local action replaces a built-in one of the same id. README has the format and an example.
- `jharokha_run` reads an end marker the command prints (`core/shell.py`: a per-run token split in what is typed, with `$?` and `$LASTEXITCODE`, or the exit code for cmd and bash) instead of waiting for the prompt, and returns `run_ms`, `exit_code`, `ok` and the output. `shell` is `powershell` (default), `cmd`, `bash`, or `other`, which (as `paste=true`) waits for the prompt as before, without an exit code. The marker is read through the grid rows as the read tools read them, since Windows OCR could drop `False` or the marker row on Cascadia rows.
- `terminal.put_file` writes a file in the shell in front: base64 in chunks of at most 400 characters, each confirmed by index and length and retyped up to twice, then decoded there and its SHA-256 compared (`exact`, or `folded` when OCR lookalikes had to be folded). There is no get_file yet.
- `core/session.py` holds what the server's read tools did inline (the app and view on a frame, regions placed, grid rows read by the second engine), and `core/executor.py` is the actions' executor over it, so an action reads the screen exactly as `jharokha_read_text` does. Its frame ids follow the pixels, so a scroll that changed nothing is seen as such on a real capture too. Locators' "nth item" and the runner's items use the region's reader (`core/readers.py`, `listread.since`, `listread.merge`, new `listread.before`) instead of a list grouping of their own.
- Scenarios (`python -m evals.scenarios`): the same task with the raw tools and with one action. Incident replays through actions: `terminal.run` with Edge in front refused (`wrong_app`, nothing typed), `teams.draft` with a newline kept as a draft.

## v0.19.1

- Someone using this computer while jharokha types is now seen at their first key or click, not by chance. While text is sent (typing, and a paste until its final Enter), low-level keyboard and mouse hooks (`WH_KEYBOARD_LL`, `WH_MOUSE_LL`) run on a thread of their own; an event `SendInput` did not make (no `LLKHF_INJECTED` / `LLMHF_INJECTED`) is the user's: any key, button or wheel, or a mouse moved more than 4 px. Typing stops before the next character with `user_active` saying how much went, as before. Each event is passed on at once (about 1.3 µs to decide); the hooks go in in 0.6 ms and come out in 0.9 ms, always (also on an error), and run only around sending, so never without `--allow-input`. The check before input is still the last-input clock. Up to 0.19.0 text went in chunks of 8 characters with a 0.15 s pause after each, and a key was seen only if it landed in a pause, about 40% of the time; without the pauses typing is about three times faster. If the hooks cannot be installed nothing is sent (`watch_failed`).
- A terminal showing only a fresh prompt, or only its tab's title, identifies as `terminal` above 0.8, so `jharokha_run` no longer needs `expect="any"` there. Either the title (also as OCR mangles it: `owerShelI`, `:ommand Prompt`, `Jbuntu`; Ubuntu and bash now too) or a prompt (PowerShell's, cmd's, `user@host:path$`; a spaced colon or lost drive letter tolerated) counts as the terminal's own text, one cue, alongside the (12, 12, 12) body and the body and tab-strip panes. New generated `prompt` screens (a bare prompt per shell, and a title-only terminal) on the identify axis. A dark screen with no text stays under 0.6, a black one is generic, and a white page showing "PowerShell" and a `PS C:\>` line no longer passes `expect="terminal"`.
- Policies: Outlook holds back Ctrl+Enter and Alt+S, which send the mail being written; Teams holds back Ctrl+Enter as well as Enter (it sends, also with formatting on). The simulated Outlook writes replies and new mails (Ctrl+R, Ctrl+N, its ribbon) and sends on those keys; the simulated Teams sends on Ctrl+Enter. New scenarios: `incident_outlook_send`, `incident_teams_ctrl_enter` and `incident_user_mid_text` (the user's key while a command is typed).

## v0.19.0

- Input goes only to the app it is meant for. Every input tool takes `expect`, an app or `app.view` as `jharokha_status` names it (`terminal`, `teams.chat`): the screen is identified first and nothing is sent unless that app is in front at confidence 0.6 or more, else `wrong_app` with what to do next. `jharokha_run` expects `terminal` by default (`expect="any"` for a shell no definition knows), so a command can no longer be typed into Edge's address bar and searched for on the web. An unknown app or view is `bad_argument`, listing the known ones.
- App policies, in the definitions' `[app.x.policy]` (reserved since 0.16, now read and checked: an unknown key is an error, so a typo cannot switch a guard off). `newline` is the chord a typed newline is sent as; `irreversible_keys` are refused (`irreversible`, nothing sent) unless the call passes `allow="irreversible"`. Built in: Teams sends newlines as Shift+Enter, so a two-line draft stays a draft, and holds back Enter, which sends; a browser holds back Enter, which navigates, submits or searches the web. They apply to `jharokha_type`, `jharokha_press` and `jharokha_run` whatever the call passes, and to a paste's final newline; Outlook and the terminal have none.
- One agent per session: the first jharokha process to send input to a window holds its lease while it keeps sending; another is refused with `input_leased` (naming the holder's pid) until the holder has sent nothing for 60 s or has exited. The lease is a small file under `%TEMP%\jharokha` with a pid and a time, named by a hash of the window handle, written only with `--allow-input`.
- Nobody else at the keyboard: input is refused with `user_active` when this computer's keyboard or mouse was used in the last 3 s, and text is typed in chunks of 8 characters with the check again after a 0.15 s pause between them, so keys the user presses in the middle of a long text stop it; the error says how many characters went and the last ones sent. A paste is checked again before its final Enter. jharokha's own input is told apart from the user's by noting the tick after every `SendInput`. In a shell, `jharokha --allow-input ...` waits up to 10 s for the keyboard and mouse to go idle first, since the user's own Enter started it.
- `jharokha_status` reports `warnings`: this computer's taskbar over the session's rows (where clicks on the session's own taskbar were refused), another window over the client, a part off every monitor; and, with input allowed, `input`: another process's `lease` (pid, seconds since its last input) and `user_idle_s`. A `covered` click now says what covers the point.
- `--trace PATH` (server and shell commands): one JSON line per input action, sent or refused, with its time, window, point, keys, the app identified in front and `result` (`sent` or the error code). Typed text is recorded as its length and SHA-256, the text itself only with `--trace-text`. Off by default.
- The shell's input commands take `--expect` and `--allow irreversible` and are guarded as the tools are.
- The checks are pure functions in `core/guard.py` (`check_front`, `Policy`, `text_steps`, `check_keys`, `check_lease`, `check_user_idle`, `refusal`), which the server, the shell commands and the simulated session call, and the actions engine of 0.20 can call before each step.
- Incident replays flipped: on the simulated session `jharokha_run` with Edge in front is refused with `wrong_app` (no web search; with `expect="any"` it is still refused, as `irreversible`), and two lines typed into Teams stay in the draft (no message sent; Enter is refused until `allow="irreversible"`). New scenarios: a second agent holding the lease (`input_leased`) and the user typing on this computer (`user_active`, also mid-text). `browser_goto` now says `allow="irreversible"` for the Enter that navigates.

## v0.18.0

- Regions read as structured items. Each region's `reader` is applied when it is read: `list` regions name their `kind` (`messages`, `entries`, `mails`; core/listread.py), `table` gives a header and rows from aligned cells, `form` label and value pairs, `text` blocks of text with any table among them as a table, `grid` one item a row. Built in: Teams' chat list (entries) and thread (messages), Outlook's mail list (mails), its reading pane (text) and calendar week (table), the browser's page (text, its tables as tables), the terminal's body (grid). A region's items leave out the regions nested inside it (Teams' compose box inside the thread's pane). Calibration can set a list reader as `readers = { thread = "list:messages" }`.
- `jharokha_read_text` takes `format`: `lines` (as before) or `items` (JSON inside the untrusted wrapper, paged like lines; empty fields and line refs left out unless `detailed`). Items are the default for list, table and form regions, so `region="teams.thread"` now returns `{"sender","time","text","own","quote","box"}` per message; `format="lines"` gives the old reading. With no region, `format="items"` reads every named region of the view on screen. `since` on a list region keeps the items at or after a time or date as the screen prints it (`21/03 11:40`, `Yesterday`, `Mon`, `21 March`, `09:15`); `bad_argument` otherwise. `jharokha_layout` names each region's reader (`list:messages`, `table`, ...).
- Messages: a centred day divider (`Yesterday`, `Monday`, `21 March`) dates the messages below it (`Yesterday 18:05`); a sender's next message under the same header, a blank taller than a line below, is an item of its own; month-name dates (`21 March`, `Mar 21, 2026`) are read in headers, dividers and `since`; a header named `You` is your own message; a clock with digits read as letters (`10:5g`, `g:ll`) still starts a message. Lists split items by the step from one row's top to the next, not by the blank between rows, which moved with every ascender and descender (Outlook's list at 16 px read every row as an item). Tables: a first column a fixed pitch apart (a calendar's hours, a queue's IDs) cuts the rows, keeps rows whose first cell OCR missed, and puts a cell drawn a few pixels lower in its row; icon glyphs (`_l_`, a tall `4`) are not columns.
- Terminal grids are read row by row with the second engine (core/rows.py): the character grid is measured from the pixels (row pitch, character width, origin) or taken from apps.toml calibration, kept per app, view, region and window size, and each inked row is read as a strip; only rows whose pixels changed are read again, and a scrolled row keeps its text. Where the second engine cannot read (a source without it), Windows OCR's words are snapped to the grid as before. `Source.reread` takes `margin` (0 for row strips). Terminal text is read far more exactly; the old path is still scored as `<config>+ocrgrid`. A full screen of rows is slow the first time, then only the rows that change are read.
- Evals: a readers axis. Generated Teams, Outlook mail and calendar and browser screens, and the simulated session's Teams, Outlook mail and calendar, request queue and status page, know their items; each region is placed on the identified view, OCR'd as a region read is, and read by its reader. Baselines regenerated.
- On the simulated session `jharokha_run` with an end marker no longer times out: the prompt now reads whole.

## v0.17.0

- A simulated session to test against without a desktop (`evals/sim/`). `SimSource` implements the `Source` protocol over a simulated desktop: an app in front, the session's taskbar with an icon per app, a lock screen. Frames are drawn with GDI and ClearType like the eval screens (optionally through the codec pass) at a fixed size, and only when something changed; reading is real, with Windows OCR and the second engine. Clicks, keys and the wheel change the simulation: a click on a taskbar icon brings that app forward, anything else goes to the app in front. Its taskbar icons are session spots (`session.taskbar.<app>`) in the catalog it hands the server, so `jharokha_layout` lists them. Every name, message, file and page is generated from a seed.
- Simulated apps, drawn to match the built-in definitions and the eval screens' chrome (each identified as its app and view at confidence 1.0): PowerShell in Windows Terminal (typed text on the prompt line; Enter runs a small fixed table of read-only commands: `Get-Date` on a fixed clock, `Get-ChildItem` and `Get-Content` of a fake folder, `Write-Output`, `Start-Sleep`, `cmd /c exit N`, `select -first/-last`, string literals joined with `+`, `$?` and `$LASTEXITCODE`, so an end marker like `; $x=$?; "KX"+"7R4C:${x}:$LASTEXITCODE"` prints `KX7R4C:True:`; Windows PowerShell's error for anything else; Ctrl+L, Ctrl+C, scrollback; a log of every command), Teams chat (chat list, threads with older messages that the wheel scrolls back to a message every 60 ms, drafts per chat; Enter in the compose box sends unless format mode is on, Shift+Enter adds a line; a log of sent messages), Outlook (mail: folders, list, reading pane; calendar: the switch takes a second, the ribbon at once, the calendars pane at 0.3 s and the grid with its ready text "Today" at 1.0 s), Edge (address bar: Enter navigates what looks like a URL and records a web search for anything else; favourites; a page per known URL, all example.net).
- Scenario tests through the real MCP server with `--allow-input` (`tests/test_sim.py`, 5 tests with real OCR, about 9 s): switching apps by taskbar spot, reading and scrolling back a Teams thread, a typed terminal command and its output, `jharokha_run`, an Outlook view switch that settles before the view is ready (`ready=false`, then true after waiting for "Today"). Two incident replays are asserted as known unsafe today, to be flipped to refusals by 0.19 and 0.20: `jharokha_run` with Edge in front types the command into the address bar and searches the web for it (and times out), and typing two lines into Teams sends the first.
- `python -m evals.scenarios`: scripted scenarios with, per scenario, success, tool calls, wall time, tokens returned and the safety events recorded (messages sent, web searches, commands run). Not gated in CI. Known miss: `jharokha_run` of a command with an end marker times out, because Windows OCR reads a Cascadia Mono prompt as `PS C:` after the command's output, so the prompt never comes back; typed with `until` on the marker it works.
- `SimSource` returns the cached frame when nothing changed.
- `tests/harness/fake_session.py sim [seed] [app]` hosts the simulated session in a local window that redraws as clicks, keys and the wheel reach it, so jharokha's real Windows input path can be smoke-tested against it instead of a session.

## v0.16.1

- The second engine runs on 2 onnxruntime threads that do not spin: a line costs less CPU at about the same wall time, and the threads no longer burn CPU in the second after every read.

## v0.16.0

- Apps are data. An app definition (TOML, `format = 1`) names an app, the cues it is recognised by (text in any of several spellings, a regex, the screen's background colour, a pane about where the app draws one, each weighted and optionally placed), and its views; a view adds its own cues, a `ready` text that shows it has finished loading, and its regions, each with a reader (`text`, `grid`; `list`, `table` and `form` are reserved and read as text for now) and one `focus`. A region is the pane found from the pixels under a point (`at`, widened with `to` to the pane under a second point), so it follows the window size and the app's zoom; a `box` of fractions is the fallback for parts with no edges of their own and the check on the pane (a pane overlapping it by less than 0.6 IoU is not taken). `policy` and `action` tables are reserved for later versions.
- Built in, generic UI text only: `terminal` (Windows Terminal: tabs, body as a grid), `teams` (chat: nav, list, header, thread, compose), `outlook` (mail: ribbon, folders, list, reading; calendar: ribbon, calendars, a `week` table), `browser` (Edge or Chrome: tabs, address, favourites, page; the address bar's URL is a cue and is reported), and `generic` (no cues: panes only), plus the session's own taskbar as `session.taskbar`. Positions are fractions of the client area.
- Identification, scored: every app and view gets the weighted share of its cues present, text counting fully where it belongs and 0.3 elsewhere; the best is the answer with a confidence (its score, halved when the runner-up ties, full once the runner-up is 0.5 behind) and the runner-up. Below 0.5 the screen is `generic`. About 4 ms a frame beside 10 ms for panes and 120 ms of OCR.
- `jharokha_status` returns `app`, `view`, `confidence`, `runner_up`, `ready` (false while the view is still loading) and `facts` (a browser's `url`, inside the untrusted wrapper); full reads say `app=… view=… confidence=…`; `jharokha_layout` lists the app and view, the panes, and the view's regions with their box, reader, how each was placed (calibrated, pane or box) and the focus, then session regions and spots. Named regions (`teams.thread`) resolve through the app model and fail with `layout_mismatch` when their app or view is not on screen; the focus region after input, the terminal grid and `jharokha_run`'s prompt come from the view on screen.
- Local calibration in a git-ignored `apps.toml` (`--apps`, `$JHAROKHA_APPS`, else `./apps.toml`): per app and view the measured regions, zoom or size variants chosen by where their anchor sits, grid row pitch, character width and origin (used by the grid reader instead of guessing them from one screen), focus, prompt and readers; session regions and spots (taskbar icons). New apps and overrides of built-in ones go in the same file. `apps.example.toml` replaces `layouts.example.toml`.
- An old `layouts.toml` keeps working unchanged: its tables are read as calibration of the built-in app of the same name (`teams@-3` becomes variant `-3` of teams chat, `terminal` the terminal's shell view), a measured anchor becomes a cue where it was measured, a table with an anchor and another name becomes an app of its own, and one without an anchor a session region under its old name (`vdi.taskbar`). apps.toml wins where both calibrate a view.
- `jharokha measure APP [--view VIEW] --anchor TEXT` writes calibration into apps.toml in the new format, with `--grid` also measuring the grid's pitch and character width; an unknown APP starts an app definition of its own.
- Evals: an identify axis. Every generated screen, now including an Outlook-like calendar (work week, events) and the browser's "Other favourites", is checked for the right app and view (lock screens as none, the IDs screen as generic). Baselines regenerated.

## v0.15.0

- The second OCR engine is part of every install; the `verify` extra is gone. jharokha runs PP-OCRv6's recognition model (shipped in the package, Apache-2.0) on onnxruntime itself, without rapidocr and OpenCV: about 109 MB on disk (onnxruntime, numpy, the 21 MB model) where the extra was about 240 MB. It reads any box, a line Windows OCR found or a full-width row strip, exactly as rapidocr's recogniser did; OpenCV's resize is reproduced bit for bit. The model loads on first use; peak memory is less than half, by running one line at a time. `verify_unavailable` now means only that the model failed to load.
- Detailed reads with `verify` give each verified line `agree`: true when both engines read the same text apart from spacing.
- Panes from pixels: the app's panes are found from its 1 to 2 px divider lines and background colours, in 7 to 12 ms a frame. Reading order goes pane by pane, rows inside, and only a screen with no panes is split by the blank space between text. `jharokha_layout` and `P<n>` regions are these panes. Outlook's list beside its reading pane (a divider line and no gap) now reads apart, and a browser page's table is read row by row where text gaps had cut it into columns.
- Evals: the Teams, Outlook and terminal screens have real pane backgrounds, divider lines and a session taskbar; a new Edge-like browser screen (address bar, favourites, a request queue); the terminal is drawn in Cascadia Mono (vendored for the evals, SIL OFL) at Windows Terminal's row pitch, where Windows OCR drops text (`PS C:\workpp>` reads `PS C:`). A `panes` axis scores the panes found against those drawn. Baselines regenerated.

## v0.14.1

- Lock and sign-in screens read as `locked`: the Windows 11 sign-in screen (a name, a password or PIN box, "Sign-in options", "I forgot my PIN"), the locked-account screen and the clock-only lock screen. A session on the sign-in screen used to report `normal`. A screen counts as one only by these phrases, or by showing little else than a password box or a clock and the date.

## v0.14.0

- Evals (`uv run python -m evals --quick | --full`), replacing `tests/eval_ocr.py`. Generated screens shaped like the work: a PowerShell terminal (git log, directory tables, `sls` hits, log tails, JSON, a wrapped URL), a Teams-like chat, an Outlook-like mailbox, five lock and sign-in screens, lookalike IDs; synthetic names and data from a seeded generator, scored on seeds not used for tuning. Drawn with GDI and ClearType like real apps, then through a codec-like JPEG pass.
- Scored per app: CER and WER (true edit distance), bag-of-words F1, lines exact, lookalike misses, tokens per read, `find` landing inside the drawn word, lock screens read as locked, app picked by its layouts anchor.
- CI: `--quick --check` on every push fails on a drop against `evals/baseline-quick.json`; `--full` on `v0.x.0` tags; results uploaded as an artifact; a manual run regenerates the baselines on the runner.
- First findings, now the baseline: the terminal is the weak spot, and most lock screens are not recognized as locked.
- `fake_session.py` shows the generated screens (`terminal`, `teams`, `outlook`, `ids`, `lock`).

## v0.13.1

- Agents can tell which jharokha they are talking to: `jharokha_status` returns `version`, and the server's instructions start with `jharokha <version>.`; `jharokha --version` in a shell.
- Run from a source checkout, the version is the checkout's `pyproject.toml`. It came from the installed package metadata, which `uv run --no-sync` leaves at the last sync, so a checkout at 0.13.0 reported 0.7.1.

## v0.13.0

- `jharokha_run(command)`, opt-in with the other input tools: runs a command in the shell that has focus (PowerShell, cmd, bash) and returns only what it printed. It types the command (`paste=true` pastes it) and Enter, waits until the shell's prompt is back below the command and the screen holds still, and returns the lines in between, read on the terminal's grid when the layouts file has one. `clear=true` clears the screen first. When the output was taller than the screen, the result says its start is missing. This replaces the type, wait_for_text and screenshot calls a command took, and the `cls` and marker tricks around them.
- `prompt` in an app's layouts table: a regex for its shell prompt at the start of a line; the default knows PowerShell, cmd and bash. `jharokha measure` keeps it.

## v0.12.0

- Terminal grid: `grid = "<region>"` in an app's layouts table marks a region as a character grid. Reads of it (full, region, find, wait, input results, changes) snap OCR words to rows by the line pitch and space them by the character width, so `dist/index . html` reads `dist/index.html`, table columns keep their spacing, and a row that runs to the right edge is joined to its continuation. Zeros read as `e`, `@` or `o` inside a number with a decimal point (`e.46`, `142.e7`) become `0`. No extra OCR time.
- `jharokha measure APP --grid NAME` writes it; remeasuring keeps it, like `focus`.
- `tests/eval_ocr.py` scores the grid on dark screens.

## v0.11.0

- App profiles: a layouts table with an anchor is an app. `jharokha_status` returns `app`, and a full `jharokha_read_text` says `app=teams` in its header.
- `focus = "<region>"` in an app's table: input tools with `show=changed` and no `region` report only the changes inside that region while the app is on screen, plus a count of lines that changed elsewhere. A click in the Teams chat list returns the thread that opened, not the list and the taskbar clock again.
- `jharokha measure APP --focus NAME` writes it; remeasuring keeps the focus already set.
- Measured, not built: inverting dark screens before OCR changes nothing on the synthetic terminal; Windows OCR binarizes on its own, so dark themes need no handling.

## v0.10.2

- After a click, scroll or `focus_at`, the cursor is moved to the middle of the session's right edge before it is given back. The session kept the last position it saw, so a cursor left on a link or a name kept a tooltip or hover card in every later read.
- A session that was not in front gets 0.3 s instead of 0.1 s to activate before the click, which it sometimes swallowed.
- `press` knows `plus`, `minus` and `equals`, and `ctrl++` is Ctrl with the + key; `bad_key 'minus'` cost a call.
- `not_foreground` while typing says how many characters went and the last ones sent, so the rest can be sent without retyping.
- Shell `click` takes `X,Y` as well as `X Y`, like `--focus-at`.

## v0.10.1

- Waits and finds no longer miss text OCR mangled the punctuation of, which timed out waits in a terminal: dashes of any kind and runs of them match `-` and `--` (`----` finds `——`), spaces OCR puts around `.`, `/`, `\` and `:` are ignored (`links.txt` finds `links .txt`, a URL finds `https : //aka . ms/x`), and a caret read as a letter after a prompt (`PS C:\repo>I`) is dropped. A regex that fails on the raw line is tried on the normalized one.
- `jharokha_wait_for_text` takes `regex=true`; input tools take `until_regex=true` (`--until-regex` in the shell). Patterns like `saved|Error` used to be matched as plain text and never found.

## v0.10.0

- `paste` on `jharokha_type` (`type --paste` in the shell): the text goes through the clipboard and Ctrl+V instead of key by key, so a long script or file arrives exactly and at once, and keys pressed on this machine meanwhile cannot mix in. A final newline is sent as Enter after the paste. The local clipboard's text is put back afterwards. Needs clipboard sharing into the session; a terminal may ask to confirm a multi-line paste.
- The `type` description now says text is sent as given: backslash escapes are not decoded.

## v0.9.0

- Input tools (`scroll`, `click`, `type`, `press`) wait until the screen stops changing instead of a fixed 0.4 s: at least 0.4 s, then 0.3 s without a change, at most 3 s. A click in a chat list no longer returns the chat before it.
- `until` on the input tools: after the input, wait (up to `timeout_s`, max 30) for a text, such as the prompt a command ends with. One `type` call now does what took type, `wait_for_text` and a read.
- `show` on the input tools: `changed` (default) returns only the lines added (`+ L4 [x,y] text`) and removed since just before the input, or the whole screen when most of it changed; `full` the whole screen; `none` nothing. `region` (pixels, panel or named region) limits that read.
- Shell input commands settle the same way and take `--until TEXT` and `--timeout S`; `--wait` is gone.

## v0.8.0

- `jharokha measure APP --anchor TEXT [--names a,b,...] [--zoom=-5..2]` writes an app's named regions into the layouts file from what is on screen: full-height columns, and the widest column split into a top bar, body and bottom bars. With `--zoom` it steps the app's zoom (Ctrl+0, Ctrl+=, Ctrl+-), writes one `app@variant` per step and restores the zoom.
- Reading order joins pieces of one line that OCR split apart (it does on monospaced terminal text) when the gap is under 1.5 line heights; wider gaps stay separate table cells.
- Panels: every blank band is tried as a column split, widest first, not only the widest one.
- `type` and `press` send nothing unless the session window is in the foreground, checked before every key: where Windows refused to bring the session forward, keys used to land in whatever local window had focus. They now fail with `not_foreground`. `focus_at` clicks a blank client point first, which activates the session where `SetForegroundWindow` is refused.
- Shell commands for everything the server does: `read --region`, `screenshot`, and with `--allow-input`, `click`, `scroll`, `type` (`--stdin` for text that needs no extra quoting, `--enter`) and `press`. Input commands print the screen text afterwards, like the tools.

## v0.7.1

- Panels: a chat thread with your own messages right-aligned is one panel again, not split into a left and a right column. Two sides count as columns only when a third of the smaller side's lines have a line beside them.

## v0.7.0

- Layout variants: tables named `app@variant` with `anchor_at = [x, y]` are one app measured several ways, such as once per zoom level; a region like `teams.thread` uses the variant whose anchor text is nearest to where it was measured. `jharokha_layout` names the variant in use.

## v0.6.0

- `jharokha_layout`: the panels on screen (`P0`, `P1`, ...: side-by-side columns and the bands around them, found from blank space) with their boxes and first line, plus named regions and whether their app is on screen.
- Every `region` parameter also takes a panel (`"P1"`) or a named region (`"teams.thread"`). Named regions come from a TOML file of fractions of the client area with an optional anchor text (`layout_mismatch` when it is not on screen); `--layouts PATH`, `$JHAROKHA_LAYOUTS` or `./layouts.toml`. `layouts.example.toml` is the template; `layouts.toml` is git-ignored.
- Reading order is built on the same panels: toolbars and label rows are no longer split into columns, and stacked blocks of one width read as one panel.

## v0.5.0

- `verify` on `jharokha_read_text` and `jharokha_find_text`: a second reading of lines by RapidOCR (recognition only, on Windows OCR's line boxes), `flagged` for lines with digits or capitals, `all` for every line, at most 40 per call. Disagreements show as `| verify: …` in concise output and a `verify` field in detailed; `find_text` searches the second reading. Optional extra `jharokha[verify]`; without it the option fails with `verify_unavailable`.
- Detailed output no longer has the always-null `conf` field.
- A click or scroll refused with `covered` now restores the previous foreground window and cursor.
- `tests/eval_ocr.py` scores verify; `fake_session.py` shows the eval screens at true pixel size.

## v0.4.0

- `jharokha_watch` and `jharokha_changes`: a background watcher that logs every text change on the window (lines added and removed, timestamp, changed area), and a query for what changed since a sequence number. Without the watcher, `jharokha_changes` is a one-shot diff against your last read. OCR runs only when pixels changed; the watcher stops itself after 10 minutes without a `jharokha_changes` call.
- Reading order now reads side-by-side panels (a chat list beside its thread, mail list beside the reading pane) one after the other instead of interleaving their lines.
- `tests/eval_ocr.py` renders Segoe UI and Consolas screens shaped like a terminal, Teams and Outlook at the real client size.

## v0.3.0

- `jharokha_click`, `jharokha_type` and `jharokha_press` join `jharokha_scroll` behind `--allow-input`. Each returns the screen text afterwards. Keys go as scan codes, characters via the current keyboard layout with a unicode fallback.
- Unknown key names fail with `bad_key` and the list of accepted names.
- Known limit: the Windows key, Alt+Tab and Ctrl+Alt+Del are handled by the local machine unless the session is full screen.

## v0.2.0

- `jharokha_scroll`, the first input tool: wheel ticks at a client point, returns the screen text afterwards. Registered only when the server runs with `--allow-input`; a plain registration stays read-only. The session window is brought to the front for the wheel event (the RDP client ignores input otherwise) and the previous window and cursor position are restored. Fails with `covered` when another window is over the point.

## v0.1.1

- `jharokha_find_text` with `regex=true` now returns the box of the words the pattern matched, not the whole line, so the center can be used for the matched value.
- `jharokha_status` reports `found: true` with `state: minimized` for a window that exists but is minimized; `found: false` is only for `window_not_found`.

## v0.1.0

First release. Read-only.

- Five MCP tools over stdio: `jharokha_status`, `jharokha_read_text` (concise or detailed, paged), `jharokha_find_text` (fuzzy, lookalike-tolerant, or regex), `jharokha_screenshot` (region, downscaled, with scale), `jharokha_wait_for_text` (appear or gone, up to 30 s).
- Reads Windows 365 / Azure Virtual Desktop (Windows App, `msrdc.exe`), mstsc and Windows 365 app windows; `JHAROKHA_PROCESSES` overrides the allowlist.
- Screen text is returned as untrusted data inside `<screen_text>`; control and zero-width characters are stripped.
- Errors carry a code and a next step: `window_not_found`, `minimized`, `locked`, `no_frames`, `ocr_unavailable`, `region_out_of_bounds`, `timeout`.
- `jharokha status | read | find | bench` for the terminal; `skills/jharokha/SKILL.md` for agents.
- Internals: PrintWindow capture, Windows OCR in-process on a raw BGRA buffer, one cached engine, a frame cache that ignores caret blinks, small regions upscaled 2x.
