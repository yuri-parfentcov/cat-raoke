"""CLI: `karaoke prepare ...`, `karaoke usdb-search ...`, `karaoke serve`, `karaoke control` (tray app), `karaoke open`,
`karaoke examples`."""
from __future__ import annotations

import argparse
import sys
import time
import uuid
from pathlib import Path

from .config import load_settings


def cmd_prepare(args: argparse.Namespace) -> int:
    from .pipeline.prepare import SongRequest, cleanup_work, prepare

    settings = load_settings()
    if args.usdb:
        req = SongRequest("usdb", str(args.usdb))
    elif args.url:
        req = SongRequest("url", args.url)
    elif args.file:
        req = SongRequest("file", str(Path(args.file).resolve()))
    else:
        print("give one of --usdb ID | --url URL | --file PATH", file=sys.stderr)
        return 2
    req.artist, req.title, req.notes = args.artist or "", args.title or "", args.notes
    req.usdb_id = args.match
    work = settings.work_dir / f"cli-{uuid.uuid4().hex[:8]}"
    t0 = time.time()
    steps: dict[str, float] = {}

    def progress(step: str, pct: int) -> None:
        steps[step] = time.time()
        print(f"==> {step} ({pct}%)", flush=True)

    res = prepare(req, settings, work, progress=progress)
    print(f"\nready: {res.assembled.folder}")
    print(f"notes: {res.notes_source} ({res.note_count}), usdb={res.usdb_id}, yt={res.yt_id}, "
          f"{res.duration:.0f}s, total {time.time() - t0:.0f}s")
    names = list(steps)
    for a, b in zip(names, names[1:]):
        print(f"  {a:9s} {steps[b] - steps[a]:6.0f}s")
    if not args.keep_work:
        cleanup_work(work)
    return 0


def cmd_usdb_search(args: argparse.Namespace) -> int:
    from .pipeline.usdb import UsdbClient

    settings = load_settings()
    c = UsdbClient(settings.usdb["user"], settings.usdb["password"], print)
    for s in c.search(artist=args.artist or "", title=args.title or "", limit=args.limit):
        print(f"{s.song_id:6d}  {s.rating:3.1f}* {s.views:6d}  {s.artist} - {s.title}  [{s.language}] {s.edition}")
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn

    settings = load_settings()
    host = args.host or settings.server.get("host", "0.0.0.0")
    port = args.port or int(settings.server.get("port", 8080))
    uvicorn.run("karaoke.web.app:app", host=host, port=port, reload=args.reload, log_level="info")
    return 0


def cmd_control(args: argparse.Namespace) -> int:
    """Tray app: icon next to the clock, the panel window (Qt), the web server as its child; its own local API on
    http://127.0.0.1:8090 (the shortcut shows the window through it, the server is restarted through it).
    Started at logon by the "Karaoke server" task."""
    from .control.tray import run

    return run(args.port, manage_server=not args.no_server, tray=not args.no_tray, open_now=args.open)


def cmd_examples(args: argparse.Namespace) -> int:
    """Download the two freely licensed example songs into the songs folder and add them to the library."""
    from . import examples, songfiles
    from .db import Database

    settings = load_settings()
    print(f"downloading {examples.URL} (~{examples.SIZE_MB} MB)", flush=True)
    try:
        names = examples.fetch(settings.songs_dir, settings.work_dir)
    except examples.ExamplesError as e:
        print(e, file=sys.stderr)
        return 1
    added = songfiles.register_new(Database(settings.db_path), settings.songs_dir)
    for n in names:
        print(f"  {settings.songs_dir / n}")
    print(f"added to the library: {added}" if names else "the example songs are already in the songs folder")
    return 0


def cmd_open(args: argparse.Namespace) -> int:
    """The «Караоке» shortcut: open the panel, starting karaoke first if it is not running."""
    from .control.tray import launch

    return launch()


def cmd_start(args: argparse.Namespace) -> int:
    """Karaoke in the background, no window (the installed program's startup task at sign-in)."""
    from .control.tray import background

    return background()


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(errors="replace")
    p = argparse.ArgumentParser(prog="karaoke")
    sub = p.add_subparsers(dest="cmd", required=True)

    sp = sub.add_parser("prepare", help="prepare one song into the songs folder")
    sp.add_argument("--usdb", type=int, help="USDB song id")
    sp.add_argument("--url", help="YouTube URL or id")
    sp.add_argument("--file", help="local audio file")
    sp.add_argument("--artist")
    sp.add_argument("--title")
    sp.add_argument("--notes", choices=["prefer_usdb", "auto", "usdb_only"], default="prefer_usdb")
    sp.add_argument("--match", type=int, help="use this USDB id for notes (url/file sources)")
    sp.add_argument("--keep-work", action="store_true")
    sp.set_defaults(func=cmd_prepare)

    su = sub.add_parser("usdb-search", help="search USDB")
    su.add_argument("--artist")
    su.add_argument("--title")
    su.add_argument("--limit", type=int, default=20)
    su.set_defaults(func=cmd_usdb_search)

    ss = sub.add_parser("serve", help="run the web UI")
    ss.add_argument("--host")
    ss.add_argument("--port", type=int)
    ss.add_argument("--reload", action="store_true")
    ss.set_defaults(func=cmd_serve)

    sc = sub.add_parser("control", help="control panel: start/stop the server, clients")
    sc.add_argument("--port", type=int)
    sc.add_argument("--no-server", action="store_true", help="do not start / supervise the web server")
    sc.add_argument("--no-tray", action="store_true", help="no tray icon (console run; leaves the server running on exit)")
    sc.add_argument("--open", action="store_true", help="open the panel window once started (--no-tray: the site)")
    sc.set_defaults(func=cmd_control)

    so = sub.add_parser("open", help="open the control panel, starting the tray app if needed (desktop shortcut)")
    so.set_defaults(func=cmd_open)

    st = sub.add_parser("start", help="start karaoke in the background, no window (installed: at sign-in)")
    st.set_defaults(func=cmd_start)

    se = sub.add_parser("examples", help="download two freely licensed example songs, ready to sing")
    se.set_defaults(func=cmd_examples)

    args = p.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
