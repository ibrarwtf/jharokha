"""`jharokha` runs the MCP server on stdio. In a shell the same verbs as the tools:
`jharokha status|apps|read|find|wait|screenshot|do|recent`, with --allow-input `act`. Each
verb is the server's tool, called in-process, so a shell command is guarded and answers
exactly as the tool does."""

from __future__ import annotations

import argparse
import asyncio
import base64
import io
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

from jharokha import version
from jharokha.core import actions, apps
from jharokha.core.apps import Catalog
from jharokha.core.trace import Trace


def _source(args: argparse.Namespace):  # noqa: ANN202
    if sys.platform != "win32":
        sys.exit("not_windows: jharokha reads Windows remote-desktop windows and needs Windows.")
    if args.device:
        from jharokha.win.source import READ_ONLY, DeviceSource

        # A device has no input path: say so here, not "add --allow-input".
        if args.allow_input or args.cmd == "act":
            sys.exit(f"read_only: {READ_ONLY}; --allow-input and act do not apply to --device.")
        if args.window_title:
            sys.exit("bad_argument: --device and --window-title pick different screens; give one.")
        return DeviceSource(args.device, args.device_size)
    if args.device_size:
        sys.exit("bad_argument: --device-size goes with --device.")
    from jharokha.win.source import WindowsSource

    return WindowsSource()


def main() -> None:
    # Screen text is any text; the Windows console's code page cannot print all of it.
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(prog="jharokha", description=__doc__)
    p.add_argument("--version", action="version", version=f"jharokha {version()}")
    p.add_argument("--window-title", help="substring of the window title to pick")
    p.add_argument(
        "--device",
        default=os.environ.get("JHAROKHA_DEVICE") or None,
        help="read the screen a video capture device shows (an HDMI capture card), not a "
        "window: part of its name (default: $JHAROKHA_DEVICE); read only",
    )
    p.add_argument(
        "--device-size",
        type=_size,
        metavar="WxH",
        help="with --device, the mode's size to open (default: the largest it offers)",
    )
    p.add_argument(
        "--allow-input",
        action="store_true",
        help="also serve (or, in a shell, allow) act, and do that sends input",
    )
    p.add_argument(
        "--apps",
        help="app definitions and calibration (default: $JHAROKHA_APPS, else ./apps.toml)",
    )
    p.add_argument(
        "--trace",
        metavar="PATH",
        help="append a JSON line per input action (sent or refused) to PATH; off by default",
    )
    p.add_argument(
        "--trace-text",
        action="store_true",
        help="with --trace, record typed text itself (default: its length and SHA-256)",
    )
    p.add_argument(
        "--capture",
        metavar="DIR",
        type=Path,
        help="save each distinct frame read (PNG and its OCR as JSON) into DIR, to replay "
        "offline; it holds real names, keep it out of the repo; off by default",
    )
    p.add_argument(
        "--ledger",
        metavar="DIR",
        type=Path,
        help="keep a record of what the session showed in DIR while the server runs (focus, "
        "commands, messages, mails, jharokha's own jobs) for jharokha_recent; removed when "
        "the server starts and stops; a file PAUSE there pauses it; it holds real names, "
        "keep it out of the repo; off by default",
    )
    p.add_argument(
        "--ledger-hours",
        type=float,
        default=48.0,
        help="hours the ledger keeps an entry (default 48)",
    )
    sub = p.add_subparsers(dest="cmd")
    sub.add_parser("status")
    sub.add_parser("apps")
    r = sub.add_parser("read")
    r.add_argument("--region", type=_region, help="screen, a named region, P<n>, or x,y,w,h")
    r.add_argument("--format", choices=["auto", "lines", "items", "detailed", "panes"])
    r.add_argument("--since", help="'last', or a time for a list's items")
    r.add_argument("--verify", choices=["none", "flagged", "all"])
    r.add_argument("--limit", type=int, default=200, help="most lines or items to print")
    f = sub.add_parser("find")
    f.add_argument("query", nargs="?")
    f.add_argument("--region", type=_region)
    f.add_argument("--regex", action="store_true")
    f.add_argument("--all", action="store_true")
    f.add_argument("--locator", type=json.loads, help='JSON, e.g. {"right_of": "To"}')
    w = sub.add_parser("wait", help="until a text, a regex, a text gone, ready, else settled")
    w.add_argument("--text")
    w.add_argument("--regex")
    w.add_argument("--gone")
    w.add_argument("--ready", action="store_true")
    w.add_argument("--region", type=_region)
    w.add_argument("--timeout", type=float, default=10)
    s = sub.add_parser("screenshot", help="write a WebP image of the window or a region")
    s.add_argument("out", help="WebP file to write")
    s.add_argument("--region", type=_region)
    s.add_argument("--max-long-edge", type=int, default=1024)
    a = sub.add_parser("act", help="one input: click, type, paste, press, scroll, ...")
    a.add_argument(
        "op", choices=["click", "double_click", "right_click", "type", "paste", "press", "scroll"]
    )
    a.add_argument("target", nargs="?", help="X,Y, a text to find, or a JSON locator")
    a.add_argument("--text", help="for type and paste (or --stdin)")
    a.add_argument(
        "--stdin", action="store_true", help="read the text from stdin, less one final newline"
    )
    a.add_argument("--enter", action="store_true", help="end the text with a newline")
    a.add_argument("--keys", help="for press, e.g. ctrl+c")
    a.add_argument("--ticks", type=int, default=-3, help="for scroll; negative scrolls down")
    a.add_argument(
        "--expect",
        help="send nothing unless this app (or app.view) is in front; needed, since a shell "
        "command has no earlier look to check the window against",
    )
    a.add_argument("--until", help="afterwards, wait until this text is on screen")
    a.add_argument("--timeout", type=float, default=10, help="seconds for --until")
    a.add_argument(
        "--allow",
        choices=["irreversible"],
        help="send a key the app's policy calls irreversible (Enter in Teams); needs --expect",
    )
    a.add_argument("--quiet", action="store_true", help="do not read the screen afterwards")
    d = sub.add_parser("do", help="run an action (see `jharokha apps`)")
    d.add_argument("action")
    d.add_argument("--args", type=json.loads, default={}, help='JSON, e.g. {"folder": "Inbox"}')
    d.add_argument("--allow", choices=["irreversible"], help="let a step press a key that sends")
    d.add_argument("--dry-run", action="store_true")
    e = sub.add_parser("recent", help="what the ledger recorded (needs --ledger)")
    e.add_argument("--since", help="a clock time like 14:00, or minutes ago")
    e.add_argument("--app")
    e.add_argument("--text")
    args = p.parse_args()
    source = _source(args)
    try:
        _main(args, source)
    finally:
        if close := getattr(source, "close", None):
            close()


def _main(args: argparse.Namespace, source: Any) -> None:
    trace = Trace(args.trace, include_text=args.trace_text)
    # beside the input lease (win.guard.Lease): what --allow-input may keep on disk
    keep = Path(tempfile.gettempdir()) / "jharokha" if args.allow_input else None
    if args.cmd is None:
        from jharokha.server import build_server

        catalog = _catalog(args.apps)
        acts = _actions(args.apps)
        ledger = _ledger(args, watch=True)
        if ledger is not None:
            import atexit

            atexit.register(ledger.close)
        try:
            build_server(
                source,
                args.allow_input,
                catalog,
                trace,
                acts,
                args.window_title,
                args.capture,
                keep,
                ledger,
            ).run("stdio")
        finally:
            if ledger is not None:
                ledger.close()
        return
    if args.cmd == "recent" and args.ledger is None:
        sys.exit("bad_argument: recent reads the ledger: pass --ledger DIR.")
    if args.cmd == "act" and not args.allow_input:
        sys.exit(f"input_disabled: '{args.cmd}' sends real input; add --allow-input.")
    catalog = _catalog(args.apps)
    calls = _calls(args, catalog)
    from jharokha.server import build_server

    server = build_server(
        source,
        args.allow_input,
        catalog,
        trace,
        _actions(args.apps),
        args.window_title,
        args.capture,
        keep,
        _ledger(args, watch=False),
    )
    done, error = asyncio.run(_run(server, calls))
    for text, image in done:
        if args.cmd == "screenshot":
            Path(args.out).write_bytes(image)
            text = json.dumps({"out": args.out} | json.loads(text))
        print(text)
    if error:
        sys.exit(error)


def _ledger(args: argparse.Namespace, watch: bool) -> Any:
    """The ledger of --ledger; its watcher runs only in the server, never for one verb."""
    if args.ledger is None:
        return None
    from jharokha.core.ledger import Ledger

    return Ledger(args.ledger, args.ledger_hours, watch=watch)


def _size(v: str) -> tuple[int, int]:
    from jharokha.core.device import parse_size

    try:
        return parse_size(v)
    except ValueError as e:
        raise argparse.ArgumentTypeError(str(e)) from None


def _region(v: str) -> str | list[int]:
    parts = v.split(",")
    if len(parts) == 4:
        try:
            return [int(x) for x in parts]
        except ValueError:
            pass
    if len(parts) > 1:
        raise argparse.ArgumentTypeError(f"a region is x,y,w,h or a name, got {v!r}")
    return v


def _target(v: str | None) -> Any:
    if v is None:
        return None
    if v.startswith("{"):
        return json.loads(v)
    parts = v.split(",")
    if len(parts) == 2 and all(x.strip().lstrip("-").isdigit() for x in parts):
        return [int(x) for x in parts]
    return v


def _calls(args: argparse.Namespace, catalog: Catalog) -> list[tuple[str, dict[str, Any]]]:
    """The tool calls a shell command stands for."""

    def given(**kw: Any) -> dict[str, Any]:
        return {k: v for k, v in kw.items() if v not in (None, False)}

    cmd = args.cmd
    if cmd in ("status", "apps"):
        return [(f"jharokha_{cmd}", given())]
    if cmd == "read":
        return [
            (
                "jharokha_read",
                given(
                    region=args.region,
                    format=args.format,
                    since=args.since,
                    verify=args.verify,
                    limit=args.limit,
                ),
            )
        ]
    if cmd == "find":
        if not args.query and not args.locator:
            sys.exit("find: give a query or --locator")
        f = given(query=args.query, region=args.region, regex=args.regex, locator=args.locator)
        return [("jharokha_find", f | {"all": True} if not args.locator else f)]
    if cmd == "wait":
        w = given(text=args.text, regex=args.regex, gone=args.gone, ready=args.ready)
        return [("jharokha_wait", w | given(region=args.region, timeout_s=args.timeout))]
    if cmd == "screenshot":
        return [
            ("jharokha_screenshot", given(region=args.region, max_long_edge=args.max_long_edge))
        ]
    if cmd == "do":
        d = given(action=args.action, args=args.args, allow=args.allow, dry_run=args.dry_run)
        return [("jharokha_do", d)]
    if cmd == "recent":
        return [("jharokha_recent", given(since=args.since, app=args.app, text=args.text))]
    # act
    text = args.text
    if args.stdin:
        text = sys.stdin.read().removesuffix("\n")  # a heredoc ends in a newline of its own
    if text is not None and args.enter:
        text += "\n"
    until = {"text": args.until, "timeout_s": args.timeout} if args.until else None
    a = given(
        op=args.op,
        target=_target(args.target),
        text=text,
        keys=args.keys,
        expect=args.expect,
        until=until,
        allow=args.allow,
    )
    if args.op == "scroll":
        a["ticks"] = args.ticks
    if args.quiet:
        a["show"] = "none"
    return [("jharokha_act", a)]


async def _run(
    server: Any, calls: list[tuple[str, dict[str, Any]]]
) -> tuple[list[tuple[str, bytes]], str | None]:
    """Each call's text and its image, if it returned one, up to the first error's text."""
    from mcp import Client
    from mcp.types import ImageContent, TextContent

    out = []
    async with Client(server) as c:
        for name, args in calls:
            r = await c.call_tool(name, args)
            texts = [x.text for x in r.content if isinstance(x, TextContent)]
            if r.is_error:
                return out, "\n".join(texts)
            image = b"".join(
                base64.b64decode(x.data) for x in r.content if isinstance(x, ImageContent)
            )
            out.append(("\n".join(texts), image))
    return out, None


def _apps_path(flag: str | None) -> Path:
    return Path(flag or os.environ.get("JHAROKHA_APPS") or "apps.toml")


def _catalog(apps_flag: str | None) -> Catalog:
    """Built-in apps, then apps.toml, when there is one."""
    apath = _apps_path(apps_flag)
    try:
        return apps.load(apath if apath.exists() else None)
    except (OSError, apps.AppError) as e:
        sys.exit(f"apps: {e}")


def _actions(apps_flag: str | None) -> dict[str, actions.Action]:
    """Built-in actions, then those in apps.toml, then those in $JHAROKHA_ACTIONS."""
    apath = _apps_path(apps_flag)
    paths = [apath] if apath.exists() else []
    if extra := os.environ.get("JHAROKHA_ACTIONS"):
        paths.append(Path(extra))
    out = dict(actions.builtin())
    try:
        for p in paths:
            out.update(actions.parse(p.read_text(encoding="utf-8"), str(p)))
        return out
    except (OSError, actions.ActionError) as e:
        sys.exit(f"actions: {e}")


if __name__ == "__main__":
    main()
