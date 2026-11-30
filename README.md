# jharokha

<img width="1280" height="720" alt="Jharokha" src="docs/jharokha.webp" />

> **jha·ro·kha** &nbsp;/dʒʱəˈroː.kʰaː/&nbsp; _noun_
>
> An overhanging window of Indian palaces, used to watch the street without being seen.
>
> From Hindi _jharokhā_ (झरोखा).

jharokha lets AI agents (Claude Code, Claude Desktop / Cowork, any MCP client) work in a Windows remote-desktop session they can't otherwise reach: Windows 365 or Azure Virtual Desktop in Windows App, an mstsc RDP window. It reads the session window as text with local OCR and, only if started with `--allow-input`, scrolls, clicks, types and presses keys in it. Nothing is installed in the session; it works from the pixels you already see.

It also reads a computer it cannot run on at all: one whose display goes into a video capture device (a USB HDMI capture card) on the machine jharokha runs on, read only (`--device`, below).

- **Reads what an agent needs:** a Teams chat as messages (time, sender, text, quote), an inbox as mails, a screen as text in reading order; not screenshots.
- **Small and fixed:** eight tools whatever apps and actions are loaded; a new app or action is data, never a tool. About 3k tokens of tool descriptions a session.
- **Safe by default:** read-only unless you opt in; input only to the app it was meant for, never an app's sending keys unless asked, never while you or another agent use the session. Screen text is untrusted data.
- **Private:** nothing on disk unless asked (`--trace`, `--capture`, `--ledger`; with `--allow-input`, the input lease and the pictures of the taskbar's icons learnt, by app id, under `%TEMP%\jharokha`), no network, no telemetry.

Windows 10 2004+ / 11. Needs an OCR language pack (any Windows display language has one).

## Install

```
claude mcp add --transport stdio --scope user jharokha -- uvx --from git+https://github.com/ibrarwtf/jharokha jharokha
```

Add `--allow-input` at the end to let it act. From a checkout: `uv run --no-sync --project PATH jharokha` (without `--no-sync`, a second client session fails to start while the first holds `jharokha.exe`).

## Tools

Screen text comes back inside `<screen_text source="ocr" untrusted="true">`. Coordinates are client-area pixels.

| Tool | What it does |
|---|---|
| `jharokha_status` | Is there a session window and can it be read; which app and view is in front, with a confidence; what would stop input. |
| `jharokha_apps` | The apps, their views and named regions, and every action with its arguments and risk. |
| `jharokha_read` | A region as text or items: the app's focus region by default (a Teams thread), `screen`, a named region (`teams.list`), a panel or a box. |
| `jharokha_find` | One thing by text, regex or where it is (`{"right_of": "To"}`, `{"spot": "taskbar.teams"}`), with its click point. |
| `jharokha_wait` | Until a text appears or goes, or the screen holds still. |
| `jharokha_do` | An action in one call with a structured result (below). Without `--allow-input`, its plan only. |
| `jharokha_act` | With `--allow-input`: one click, type, paste, press or scroll, guarded. |
| `jharokha_screenshot` | The last resort: a WebP image. |
| `jharokha_recent` | With `--ledger DIR`: what happened since a time, from the passive ledger (below). |

The same verbs run in a shell, each the tool called in-process: `jharokha status`, `jharokha read --region teams.thread`, `jharokha --allow-input do teams.messages --args '{"from": "18/03", "to": "21/03"}'`. `--window-title` picks the window when more than one session is open.

## A capture device instead of a window

`--device NAME` (or `JHAROKHA_DEVICE`) reads the screen a video capture device shows, an HDMI capture card or a webcam, instead of a session window: `jharokha --device "capture" status`. NAME is part of the device's name; a name that matches none answers `window_not_found` with the devices present. No window is needed, so it works from any session, SSH or a service included.

- Frames are the device's own pixels, through Media Foundation (no other program or package): the largest mode it offers, uncompressed over MJPEG at that size, then the fastest; `--device-size 1280x720` picks another size. `jharokha_status` gives the `mode` and the `picture`, where the screen lies in the frame.
- A card that scales a source of another shape adds black bars on two opposite sides; the picture inside them is what is read, and coordinates are in it. Black edges that are not such bars (a dark desktop) are kept.
- Frames that differ only by the card's compression noise are the same frame, so `wait` sees a screen hold still and a read is not repeated.
- Read only: `act` is not served, `do` shows plans only, and every input is refused `read_only`; `--allow-input` is refused with `--device`. Input has to be made on the computer itself.
- The device is opened at the first read and let go after 30 s without one, so a viewer can have it in between. While another program holds it, a read fails `no_frames` naming that; a black picture, or no frame within 5 s, is `no_frames` "no signal".

## Apps and actions

An app is data (`src/jharokha/apps/*.toml`): the text and panes it is recognised by, its views, their named regions and how each is read, and its input policy. Built in: Windows Terminal, Teams, Outlook, a browser, Windows' search panel; anything else is `generic`, read by panels. Calibration for your screen (zoom variants; the taskbar icons as spots, only a fallback for an app never yet seen in front, since actions switch apps at the taskbar place jharokha learnt and kept for it) goes in a git-ignored `apps.toml` (`--apps PATH`; see `apps.example.toml`). So does a people map, `[people.<id>]` and `[chats.<id>]` with the names the screen shows each by: the Teams actions then take an id (`chat = "team"`) and find that chat in the list and header under any of its names, cut short or not. The messages `jharokha_read` and the Teams actions return then also carry `who` (the sender's id), `day` (ISO) and `time` as `HH:MM` (`~HH:MM` when borrowed from the message above).

An action is a checked sequence of steps run by `jharokha_do` (`src/jharokha/apps/actions/*.toml`; your own go in `apps.toml`):

| Action | What it does |
|---|---|
| `teams.messages {chat, from, to}` | The messages from one day to another, oldest first, scrolling back to `from` and down past `to`. |
| `teams.open_chat {name}`, `teams.draft {chat, text}` | Open a chat; type a draft as plain text into the empty compose box, never sending. |
| `teams.send {chat}` | Send what the compose box of the chat in front holds, by its Send button, with `allow="irreversible"`; checked by the box emptying and the text showing in the thread. |
| `outlook.mails {folder, tab, from, to, n}` | A folder's mails, newest first, scrolling down the list to `from`, its end or `n`: each once with sender, subject, time, preview, date section and unread; opens none. |
| `outlook.read {pages}`, `outlook.open {subject, sender, time}` | The mail in the reading pane whole (header, then its text over several scrolls, each line once), clicking nothing; the same after opening one from the list, which marks it read. |
| `outlook.unread {folder}` | A folder's unread count and the mails its list shows. |
| `terminal.run {command}` | A command's output, exit code and status, read up to the shell's next state prompt; long output paged back from the shell. |
| `terminal.read_file {path, from, count}`, `terminal.write_file {path, text}` | A page of a file's lines, numbered; a file written from this machine's clipboard and checked by its SHA-256, nothing of it typed. |
| `terminal.setup` | Prepares the PowerShell tab: a prompt that shows the command counter, date, time, status, exit code and directory, no colours or predictions, and the font learned from the alphabet it prints. Only this action prepares a tab: the others refuse a tab without the prompt (`not_prepared`) or running a program (`not_a_shell`), sending nothing. |
| `terminal.result {timeout_s}`, `terminal.output {first, count}` | A run that outlived its timeout, waited for up to 1800 s; a page of the last command's output. |
| `terminal.edit_once {path, old, new}` | Replace text in a file only where it occurs exactly once, through the clipboard. |
| `teams.new {chat}`, `teams.latest {chat, n}` | What came into a chat since its last check; the newest messages on screen. |
| `<app>.switch {window}` | Bring an app forward by its taskbar icon; when the icon opens a picker of the app's windows, the one titled like `window`. |
| `browser.goto`, `browser.click_sequence` | Go to a URL; click buttons in order. |
| `browser.click {text, near, nth, expect}` | Click a text on the page; near or nth picks one of several alike. Says what it clicked and whether the page changed; a label such as Save or Delete needs `allow="irreversible"`. |
| `browser.fill {field, text}` | Type into the field named by its label or placeholder, replacing what it holds, and read the text back from it. Never presses Enter. |
| `browser.read {pages}`, `browser.table {start}` | The page's text, scrolled down a screen at a time, each line once; a table or grid as header and rows, cells as read, those a second engine reads otherwise listed as unsure. |

## Input safety

Every input, from `act`, an action or the shell, passes these checks first; a refusal sends nothing and says what to do next.

| Check | Refusal | Prevents |
|---|---|---|
| The window and terminal tab in front are the ones last read; `act` without `expect` needs a read first | `front_changed` | Text typed into a window that came forward on its own |
| The expected app is in front (`expect`, optional in `act`; actions expect their own) | `wrong_app` | A command typed into a browser and searched for on the web |
| The app's policy: sending keys (Enter in Teams, Ctrl+Enter in Outlook, Enter in a browser) need `allow="irreversible"` (in `act`, with `expect`); a typed newline in Teams is Shift+Enter | `irreversible` | A half-written message sent |
| One agent at a time per session window | `input_leased` | Two agents typing into one session |
| You haven't used this computer's keyboard or mouse in the last 3 s, and stop it while text is sent | `user_active` | Your keystrokes mixing into the agent's |
| The point is not covered by another window | `covered` | Clicks lost under this computer's taskbar |

`--trace PATH` records every input (typed text as a hash unless `--trace-text`). `--capture DIR` saves each screen an action or tool reads, for replaying readers offline; it holds real screen content, so keep it out of any repository.

`--ledger DIR` keeps a rolling record of what the session showed while the server runs, so an agent asks `jharokha_recent(since="14:00")` once instead of reading the screen again and again. A thread inside the server, read-only, compares a frame a second with the last one and reads only once the screen has changed and held still; it never looks while a tool call runs. It writes events, not screenshots: the app in front and its title, each command a prepared terminal ended (exit code, last lines; for `terminal.run`, from its result), Teams messages seen (each once, under the chat's people-map id when the map knows it), and jharokha's own `act` and `do` calls. Nothing for an unchanged screen, a lock screen or a minimized window. The record lasts as long as the server: its file is removed when the server starts and again when it stops. Entries older than `--ledger-hours` (48) are removed; a file named `PAUSE` in the directory pauses it without a restart. It holds real names and messages: keep it out of any repository.

## Testing

An action does in one call what an agent would otherwise do in many scrolls and reads: `teams.messages` reads a chat from one day to another in a single call. How it is tested: [DEVELOPMENT.md](DEVELOPMENT.md).

## Limits

- RDP sends no frames to a minimized window; covered is fine.
- A capture device is read only and read at the mode's resolution: a source of more lines than the mode is read as the card scaled it. One device per server; a device another program holds cannot be read until it lets go.
- Windows OCR confuses lookalikes (`0`/`O`, `1`/`l`); `verify` re-reads lines with a second engine. A terminal is read by matching its cells against glyphs learned from the screen (`terminal.setup`, once per tab), so it has no lookalike problem; a glyph it has not seen is read by the second engine and counted as unknown.
- Keep the session window one size: calibration holds at the size and zoom it was measured at. Taskbar spots follow a resize when `[calibration.session]` has the `size` they were measured at.
- Apps are recognised by their English UI text.
- Windows only; a port would sit beside `src/jharokha/win/` and reuse `core/`.

## Licence

MIT.
