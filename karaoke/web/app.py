"""FastAPI app: library, add, jobs, settings, browser player, party mode."""
from __future__ import annotations

import base64
import io
import json
import shutil
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Form, HTTPException, Request, UploadFile
from fastapi.exceptions import StarletteHTTPException
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from markupsafe import escape

from .. import DEVELOPER, examples, i18n, paths, songfiles, ultrastar
from .. import models as _models
from ..config import DATA_DIR, SEPARATION_MODELS, WHISPER_MODELS, Settings, load_settings
from ..control import addresses
from ..db import Database, now
from ..i18n import N_, _, _h, plural
from ..pipeline import catalog, identify
from ..pipeline.common import ssl_context
from ..pipeline.fetch import AUDIO_EXTS, youtube_id
from ..pipeline.lyrics import FIT_BAD, FIT_OK, find_lyrics, words_fit
from ..pipeline.transcribe import ultrasinger_available
from ..pipeline.usdb import UsdbClient, UsdbLoginError
from ..pipeline.worker import InboxWatcher, Worker
from . import presence
from . import pin as _pin   # the PIN for managing: guests choose and sing without it

HERE = Path(__file__).parent
templates = Jinja2Templates(directory=str(HERE / "templates"))


def ago(ts: str | None) -> str:
    """ISO timestamp → 'сегодня в 21:30' / 'вчера' / '3 дня назад' / '2 нед. назад' / '12.10.2026'."""
    from datetime import date, datetime

    if not ts:
        return ""
    try:
        d = datetime.fromisoformat(ts)
    except ValueError:
        return ts
    days = (date.today() - d.date()).days
    if days <= 0:
        return _("сегодня в {time}", time=d.strftime("%H:%M"))
    if days == 1:
        return _("вчера")
    if days < 7:
        return _("{n} {days} назад", n=days, days=plural(days, "день", "дня", "дней"))
    if days < 31:
        return _("{n} нед. назад", n=days // 7)
    return d.strftime(i18n.date_format())


def when(ts: str | None) -> str:
    """ISO timestamp → '28.11.2026 21:30' for tooltips."""
    from datetime import datetime

    try:
        return datetime.fromisoformat(ts).strftime(i18n.date_format() + " %H:%M") if ts else ""
    except ValueError:
        return ts or ""


templates.env.filters["plural"] = plural
templates.env.filters["ago"] = ago
templates.env.filters["when"] = when
templates.env.filters["num"] = i18n.number
templates.env.globals.update(_=_, _h=_h, lang=i18n.lang, langs=lambda: [(c, p.name) for c, p in i18n.packs().items()],
                             i18n_js=lambda: f"/i18n/{i18n.lang()}.js?v={i18n.version()}")


def asset(name: str) -> str:
    """/static/<name>?v=<mtime>: a changed script reaches browsers at once instead of after their cache guesses."""
    try:
        return f"/static/{name}?v={int((HERE / 'static' / name).stat().st_mtime)}"
    except OSError:
        return f"/static/{name}"


templates.env.globals["asset"] = asset
templates.env.globals["can_manage"] = _pin.can_manage   # the host's buttons are not shown to guests
templates.env.globals["examples_songs"] = examples.SONGS   # the empty library's "Download example songs"
templates.env.globals["examples_mb"] = examples.SIZE_MB
templates.env.globals["developer"] = DEVELOPER             # settings: «О программе»

# translated where shown (settings_page)
PLAYER_BACKGROUNDS = [("video", N_("YouTube-ролик: исходный или найденный клип (без звука)")), ("aurora", N_("Сияние")),
                      ("blobs", N_("Цветные пятна")), ("stars", N_("Звёзды")),
                      ("cmus", N_("Цветомузыка (мигает в такт музыке)")), ("none", N_("Чёрный фон"))]

# translated where shown (render)
STEP_LABELS = {"start": N_("запуск"), "acquire": N_("загрузка"), "separate": N_("разделение вокала"),
               "notes": N_("генерация нот"), "assemble": N_("сборка"), "done": N_("готово")}
STATUS_LABELS = {"queued": N_("в очереди"), "running": N_("выполняется"), "done": N_("готово"),
                 "failed": N_("ошибка"), "cancelled": N_("отменено")}


class State:
    db: Database
    worker: Worker
    inbox: InboxWatcher
    serving = False  # the lifespan ran: this process is the server (tests use the app without it)


state = State()


def _set_process_language(code: str) -> None:
    """Text made outside a request (the job errors of the worker thread) is in the server's default interface
    language; "auto" — the language of this computer's Windows."""
    i18n.set_process_lang(i18n.system_lang() if code == "auto" else code)


@asynccontextmanager
async def lifespan(app: FastAPI):
    import os

    settings = load_settings()
    _set_process_language(str(settings.ui.get("language", "auto")))
    state.serving = True
    state.db = Database(settings.db_path)
    state.worker = Worker(state.db)
    state.inbox = InboxWatcher(state.db)
    # a second instance for trying things out must not take jobs from the real one's queue
    jobs = os.environ.get("KARAOKE_NO_WORKER") != "1"
    if jobs:
        state.worker.start()
        state.inbox.start()
    # phones' raw audio is recorded into work/live_rec/ while work/live_rec/ON exists (tuning; karaoke/live/rec.py)
    _live_routes.HUB = Hub(_song_audio, _song_title, rec_dir=load_settings().work_dir / "live_rec")
    yield
    _live_routes.HUB.close()
    if jobs:
        state.worker.stop_event.set()
        state.inbox.stop_event.set()


app = FastAPI(title="Karaoke", lifespan=lifespan)
app.add_middleware(_pin.PinMiddleware)       # runs last of the three: knows the language, sees every request
app.add_middleware(presence.PresenceMiddleware)
app.add_middleware(i18n.LanguageMiddleware)  # the last added runs first: the language is known everywhere
app.include_router(_pin.router)
app.mount("/static", StaticFiles(directory=str(HERE / "static")), name="static")

from . import playlists as _playlists  # noqa: E402  (needs `app`/`render` to exist)

app.include_router(_playlists.router)

from . import warmup as _warmup  # noqa: E402

app.include_router(_warmup.router)

from . import race as _race  # noqa: E402  (the race game: phones as steering wheels, the voice as the gas)

app.include_router(_race.router)

from . import hunt as _hunt  # noqa: E402  (the hunt game: phones as guns)

app.include_router(_hunt.router)

from . import planets as _planets  # noqa: E402  (the planets game: phones drive and aim cannons)

app.include_router(_planets.router)

from . import turkeys as _turkeys  # noqa: E402  (the turkey race: the voice drives a flock of turkeys)

app.include_router(_turkeys.router)

from . import hockey as _hockey  # noqa: E402  (the air hockey: phones are paddles, a raspberry speeds the puck up)

app.include_router(_hockey.router)

from . import scores as _scores  # noqa: E402  (singing through a phone: scores per singer)

app.include_router(_scores.router)

from . import editor as _editor  # noqa: E402  (the song's text editor: words, sync, realign, undo)

app.include_router(_editor.router)

from ..live import routes as _live_routes  # noqa: E402  (phones as microphones)
from ..live.hub import Hub  # noqa: E402

app.include_router(_live_routes.router)

# short / misspelled paths guests are likely to type on a phone
ALIASES = {"/p": "/party", "/guest": "/party", "/guests": "/party", "/gosti": "/party", "/гости": "/party",  # i18n-ok
           "/parry": "/party", "/paty": "/party", "/partу": "/party", "/q": "/queue", "/lib": "/"}  # i18n-ok (Cyrillic у)


@app.exception_handler(StarletteHTTPException)
async def http_error(request: Request, exc: StarletteHTTPException):
    if exc.status_code == 404:
        target = ALIASES.get(request.url.path.rstrip("/").lower())
        if target:
            return RedirectResponse(target, status_code=302)
        if request.headers.get("HX-Request") != "true":
            title = escape(_("Нет такой страницы"))
            not_found = _h("Адрес <code>{path}</code> не найден.", path=request.url.path)
            guests, library = escape(_("Гости: выбрать песню")), escape(_("Библиотека (хост)"))
            html = (
                f"<!doctype html><html lang='{i18n.lang()}'><head><meta charset='utf-8'>"
                "<meta name='viewport' content='width=device-width, initial-scale=1'>"
                f"<title>{title}</title><link rel='stylesheet' href='/static/style.css'></head>"
                f"<body class='party'><main><h1>🎤 {title}</h1>"
                f"<p class='muted'>{not_found}</p>"
                f"<p><a class='btn primary' href='/party'>{guests}</a></p>"
                f"<p><a class='btn' href='/'>{library}</a></p></main></body></html>"
            )
            return HTMLResponse(html, status_code=404)
    return HTMLResponse(f"<h1>{exc.status_code}</h1><p>{exc.detail}</p>", status_code=exc.status_code)


@app.get("/favicon.ico", include_in_schema=False)
def favicon():
    return FileResponse(HERE / "static" / "brand" / "favicon.ico", media_type="image/x-icon")


# --- interface language (karaoke/i18n) ----------------------------------------------------------------------------

_ui_default = {"at": 0.0, "value": "auto"}


def _server_language() -> str:
    """settings → ui.language, re-read at most every 2 s (asked on every request that shows text)."""
    if time.monotonic() - _ui_default["at"] > 2:
        _ui_default.update(at=time.monotonic(), value=str(load_settings().ui.get("language", "auto")))
    return _ui_default["value"]


i18n.configure(_server_language)


@app.get("/lang/{code}")
def set_language(code: str, next: str = "/"):
    """This device's interface language (a cookie for 10 years); "auto" — the server's default / the browser's."""
    if not next.startswith("/") or next.startswith("//"):
        next = "/"
    resp = RedirectResponse(next, status_code=303)
    if code in i18n.packs():
        resp.set_cookie(i18n.COOKIE, code, max_age=10 * 365 * 86400, samesite="lax")
    else:
        resp.delete_cookie(i18n.COOKIE)
    return resp


@app.get("/i18n/{code}.js", include_in_schema=False)
def i18n_script(code: str):
    """The pack for the page's scripts (_() in JS); the URL carries the packs' version, so it is cached for good."""
    if code not in i18n.packs():
        raise HTTPException(404)
    return Response(i18n.js_dictionary(code), media_type="text/javascript; charset=utf-8",
                    headers={"Cache-Control": "public, max-age=31536000, immutable"})


# --- helpers ------------------------------------------------------------------

def running_port(request: Request) -> int:
    """The port this server really listens on (the settings' one may wait for a restart)."""
    server = request.scope.get("server")
    if server and server[0] != "testserver" and server[1]:
        return int(server[1])
    return int(load_settings().server.get("port", 8080))


_addr_cache: dict = {}


def site_addresses(request: Request) -> addresses.Addresses:
    """The name (if set) and this PC's IPs, at the running port; the adapters are re-read at most every 10 s."""
    port = running_port(request)
    hit = _addr_cache.get(port)
    if hit is None or time.monotonic() - hit[0] > 10:
        hit = _addr_cache[port] = (time.monotonic(), addresses.gather(resolve=False, port=port))
    return hit[1]


def lan_ip() -> str:
    a = addresses.primary_ip()
    return a or "127.0.0.1"


def address_links(request: Request, path: str = "") -> list[dict]:
    """Where guests open the karaoke: by name (karaoke.d) and by IP — both work, the IP also on phones whose «private
    DNS» skips the router's names. [{"kind": "name"|"ip", "url": …, "text": url without http://}]"""
    a = site_addresses(request)
    out = []
    if a.name_url:
        out.append({"kind": "name", "url": a.name_url + path})
    if a.ip_url:
        out.append({"kind": "ip", "url": a.ip_url + path})
    if not out:
        out.append({"kind": "ip", "url": addresses.url_for("localhost", a.port) + path})
    for x in out:
        x["text"] = addresses.short(x["url"])
    return out


def party_url(request: Request) -> str:
    """For QR codes: by IP (opens on any phone in the Wi-Fi)."""
    links = address_links(request, "/party")
    return ([x for x in links if x["kind"] == "ip"] or links)[0]["url"]


def qr_data_uri(text: str) -> str:
    import qrcode

    img = qrcode.make(text, box_size=6, border=2)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


def render(request: Request, name: str, **ctx) -> HTMLResponse:
    settings = load_settings()
    ctx.setdefault("settings", settings)
    ctx.setdefault("active_jobs", state.db.active_job_count())
    ctx.setdefault("queue_count", len(state.db.queue()))
    ctx.setdefault("party_url", party_url(request))
    ctx.setdefault("guest_links", address_links(request, "/party"))
    ctx.setdefault("STEP_LABELS", {k: _(v) for k, v in STEP_LABELS.items()})
    ctx.setdefault("STATUS_LABELS", {k: _(v) for k, v in STATUS_LABELS.items()})
    return templates.TemplateResponse(request, name, ctx)


def is_partial(request: Request) -> bool:
    return request.headers.get("HX-Request") == "true"


# --- library ------------------------------------------------------------------

LIB_SORTS = {  # translated where shown (library)
    "alpha": N_("По алфавиту"),
    "plays": N_("Чаще всего пели"),
    "plays_asc": N_("Реже всего пели"),
    "last": N_("Недавно пели"),
    "last_asc": N_("Давно не пели"),
    "new": N_("Новые — недавно добавленные"),
    "old": N_("Старые — давно добавленные"),
}
LIB_COOKIE = "lib_view"


def _sort_songs(songs: list[dict], sort: str) -> list[dict]:
    # stable sorts: alphabetical order stays as the tie-breaker (also with reverse=True)
    out = sorted(songs, key=lambda s: (s["artist"].lower(), s["title"].lower()))
    if sort in ("plays", "plays_asc"):
        out.sort(key=lambda s: (s["plays"], s["last_played"] or ""), reverse=sort == "plays")
    elif sort in ("last", "last_asc"):  # never sung = oldest: last in "недавно", first in "давно не пели"
        out.sort(key=lambda s: s["last_played"] or "", reverse=sort == "last")
    elif sort in ("new", "old"):
        out.sort(key=lambda s: (s["created_at"], s["id"]), reverse=sort == "new")
    return out


def _group_by_artist(songs: list[dict], sort: str) -> list[dict]:
    """Songs (already sorted) → artist groups; each keeps the song order, groups are ordered by the same sort."""
    from collections import Counter

    buckets: dict[str, list[dict]] = {}
    for s in songs:
        buckets.setdefault(catalog.norm_title(s["artist"]) or s["artist"].lower(), []).append(s)
    groups = []
    for key, lst in buckets.items():
        groups.append({
            "key": key,     # stable id of the group: the page remembers which ones were opened
            "artist": Counter(s["artist"] for s in lst).most_common(1)[0][0],
            "songs": lst,
            "plays": sum(s["plays"] for s in lst),
            "last_played": max((s["last_played"] or "" for s in lst), default="") or None,
            "added_min": min(s["created_at"] for s in lst),
            "added_max": max(s["created_at"] for s in lst),
            "seq": ",".join(str(s["id"]) for s in lst),
        })
    groups.sort(key=lambda g: g["artist"].lower())
    if sort in ("plays", "plays_asc"):
        groups.sort(key=lambda g: (g["plays"], g["last_played"] or ""), reverse=sort == "plays")
    elif sort in ("last", "last_asc"):
        groups.sort(key=lambda g: g["last_played"] or "", reverse=sort == "last")
    elif sort == "new":
        groups.sort(key=lambda g: g["added_max"], reverse=True)
    elif sort == "old":
        groups.sort(key=lambda g: g["added_min"])
    return groups


@app.get("/", response_class=HTMLResponse)
def library(request: Request, q: str = "", sort: str | None = None, group: str | None = None, flagged: str = ""):
    # sort / grouping are remembered in a cookie, so the "Библиотека" link opens the view you left
    # (the "only flagged" filter is not: a sticky filter would look like songs went missing)
    saved_sort, _sep, saved_group = request.cookies.get(LIB_COOKIE, "").partition("|")
    sort = sort if sort in LIB_SORTS else (saved_sort if saved_sort in LIB_SORTS else "alpha")
    grouped = group == "1" if group is not None else saved_group == "1"
    only_flagged = flagged == "1"
    songs = [dict(r) for r in state.db.songs_with_stats(q)]
    if only_flagged:
        songs = [s for s in songs if s["needs_redo"]]
    songs = _sort_songs(songs, sort)
    stats = {
        "songs": len(songs),
        "artists": len({catalog.norm_title(s["artist"]) for s in songs}),
        "plays": sum(s["plays"] for s in songs),
        "done": sum(s["plays_done"] for s in songs),
        "sung": sum(1 for s in songs if s["plays"]),
        "last": max((s["last_played"] or "" for s in songs), default="") or None,
        "flagged": sum(1 for s in songs if s["needs_redo"]),
    }
    tpl = "library_grid.html" if is_partial(request) else "library.html"
    resp = render(request, tpl, songs=songs, groups=_group_by_artist(songs, sort) if grouped else None,
                  q=q, sort=sort, group=grouped, only_flagged=only_flagged, flagged_total=state.db.flagged_count(),
                  sorts={k: _(v) for k, v in LIB_SORTS.items()}, stats=stats)
    resp.set_cookie(LIB_COOKIE, f"{sort}|{int(grouped)}", max_age=365 * 86400, samesite="lax")
    return resp


@app.post("/songs/{song_id}/flag")
def song_flag(request: Request, song_id: int, on: str = Form("1"), note: str | None = Form(None), fmt: str = Form("")):
    """🚩 "needs to be redone" mark. fmt=tile → the library tile button (+ counter, out of band),
    fmt=json → for the player, otherwise back to the song page."""
    if not state.db.song(song_id):
        raise HTTPException(404)
    state.db.set_redo_flag(song_id, on == "1", note)
    s = state.db.song(song_id)
    total = state.db.flagged_count()
    if fmt == "json":
        return {"flagged": bool(s["needs_redo"]), "note": s["redo_note"] or "", "total": total}
    if fmt == "tile":
        html = templates.get_template("flag_button.html").render(s=s)
        return HTMLResponse(html + f'<span id="flagcount" hx-swap-oob="true">{total}</span>')
    return RedirectResponse(f"/songs/{song_id}", status_code=303)


@app.post("/play/{song_id}/start")
def play_start(song_id: int):
    """The browser player pressed ▶ for the first time on this page: one launch."""
    if not state.db.song(song_id):
        raise HTTPException(404)
    return {"play_id": state.db.play_start(song_id)}


@app.post("/plays/{play_id}")
def play_progress(play_id: int, seconds: float = Form(0), completed: int = Form(0)):
    """How long that launch actually played and whether it was sung to the end (sent via sendBeacon)."""
    state.db.play_update(play_id, seconds, bool(completed))
    return Response(status_code=204)


@app.post("/library/rescan")
def library_rescan():
    """Register song folders that exist on disk but not in the DB (CLI-prepared, usdb_syncer, manual)."""
    added = songfiles.register_new(state.db, load_settings().songs_dir)
    return RedirectResponse(f"/?rescan={added}", status_code=303)


@app.post("/library/examples")
def library_examples(request: Request):
    """The empty library's "Download example songs": the two freely licensed songs from the project's release,
    unpacked into the songs folder and registered — the library opens with them."""
    settings = load_settings()
    try:
        examples.fetch(settings.songs_dir, settings.work_dir)
    except examples.ExamplesError as e:
        return render(request, "examples_box.html", examples_error=str(e))
    added = songfiles.register_new(state.db, settings.songs_dir)
    return Response(status_code=204, headers={"HX-Redirect": f"/?examples={added}"})


@app.get("/cover/{song_id}")
def cover(song_id: int):
    s = state.db.song(song_id)
    if not s or not s["has_cover"]:
        raise HTTPException(404)
    p = Path(s["folder"]) / f"{s['base']} [CO].jpg"
    if not p.exists():
        raise HTTPException(404)
    return FileResponse(p, headers={"Cache-Control": "public, max-age=86400"})


MEDIA_SUFFIX = {"original": "", "vocals": " [VOC]", "instrumental": " [INSTR]"}


def _media_path(s, kind: str) -> Path | None:
    folder = Path(s["folder"])
    candidates = [folder / f"{s['base']}{MEDIA_SUFFIX[kind]}.{ext}" for ext in ("mp3", "m4a", "ogg")]
    if kind == "original":
        txt = folder / f"{s['base']}.txt"
        if txt.exists():
            hdr = ultrastar.load(txt)
            candidates.insert(0, folder / (hdr.get("AUDIO") or hdr.get("MP3") or ""))
    return next((p for p in candidates if p.is_file()), None)


@app.get("/media/{song_id}/{kind}")
def media(song_id: int, kind: str):
    """Stream one of the song's audio files to the browser (preview player)."""
    s = state.db.song(song_id)
    if not s or kind not in MEDIA_SUFFIX:
        raise HTTPException(404)
    p = _media_path(s, kind)
    if p is None:
        raise HTTPException(404)
    return FileResponse(p, headers={"Cache-Control": "public, max-age=3600", "Accept-Ranges": "bytes"})


def _song_audio(song_id: int) -> dict | None:
    """For the phones' sync: the files the player plays (it mixes the original and the instrumental)."""
    s = state.db.song(song_id)
    if not s:
        return None
    return {"original": _media_path(s, "original"), "instrumental": _media_path(s, "instrumental")}


def _song_title(song_id: int) -> str | None:
    s = state.db.song(song_id)
    return f"{s['artist']} — {s['title']}" if s else None


@app.get("/songs/{song_id}/notes.json")
def song_notes(song_id: int, player: int | None = None):
    s = state.db.song(song_id)
    if not s:
        raise HTTPException(404)
    txt = Path(s["folder"]) / f"{s['base']}.txt"
    if not txt.exists():
        raise HTTPException(404)
    song = ultrastar.load(txt)
    return {"bpm": song.bpm, "gap": song.gap, "duet": song.is_duet, "lines": song.timed_lines(player)}


@app.post("/songs/{song_id}/offset")
def song_offset(song_id: int, offset: int = Form(0)):
    """Remember the lyric timing correction (ms, + = lyrics earlier) a person dialled in for this song."""
    if not state.db.song(song_id):
        raise HTTPException(404)
    state.db.exec("UPDATE songs SET lyric_offset=? WHERE id=?", (max(-5000, min(5000, offset)), song_id))
    return Response(status_code=204)


@app.post("/songs/{song_id}/offset/apply")
def song_offset_apply(song_id: int):
    """Bake the correction into the song file (#GAP): it survives a database reset and needs no per-song offset."""
    s = state.db.song(song_id)
    if not s:
        raise HTTPException(404)
    off = int(s["lyric_offset"] or 0)
    txt = Path(s["folder"]) / f"{s['base']}.txt"
    if off and txt.exists():
        song = ultrastar.load(txt)
        song.set("GAP", ultrastar.format_number(song.gap - off))  # + offset = lyrics earlier = smaller GAP
        ultrastar.save(song, txt)
        state.db.exec("UPDATE songs SET lyric_offset=0 WHERE id=?", (song_id,))
    return {"applied": off, "gap": ultrastar.load(txt).gap if txt.exists() else None}


@app.get("/play/nav")
def play_nav(song: int, pl: int | None = None, seq: str = "", label: str = ""):
    """Previous / next song around `song` inside a playlist (pl) or an explicit id sequence (seq=1,2,3)."""
    if pl:
        prev, nxt, idx, total = state.db.playlist_neighbours(pl, song)
        p = state.db.playlist(pl)
        lab = p["name"] if p else ""
    else:
        ids = [int(x) for x in seq.split(",") if x.strip().isdigit()]
        rows = {r["id"]: r for r in state.db.q(f"SELECT id, artist, title FROM songs WHERE id IN ({','.join('?' * len(ids)) or 'NULL'})", tuple(ids))}
        seq_rows = [rows[i] for i in ids if i in rows]
        pos = next((k for k, r in enumerate(seq_rows) if r["id"] == song), -1)
        prev = seq_rows[pos - 1] if pos > 0 else None
        nxt = seq_rows[pos + 1] if 0 <= pos < len(seq_rows) - 1 else None
        idx, total, lab = pos + 1, len(seq_rows), label or _("подборка")
    brief = lambda r: {"id": r["id"], "artist": r["artist"], "title": r["title"]} if r else None  # noqa: E731
    return {"label": lab, "index": idx, "total": total, "prev": brief(prev), "next": brief(nxt)}


@app.get("/play/{song_id}", response_class=HTMLResponse)
def play(request: Request, song_id: int, pl: int | None = None, seq: str = "", label: str = "", back: str = ""):
    """Browser karaoke player: synced lyrics + note bars, vocals/instrumental mix. No scoring.
    With ?pl=<playlist id> the player shows prev/next and moves on to the next song automatically.
    ?back=/path is where "←" leads once history.back() is no longer the page we came from (after auto-advance)."""
    s = state.db.song(song_id)
    if not s:
        raise HTTPException(404)
    plist = state.db.playlist(pl) if pl else None
    bg = load_settings().player.get("background", "video")
    if not (back.startswith("/") and not back.startswith("//")):
        back = "/favorites" if seq else "/"
    return templates.TemplateResponse(request, "play.html", {"song": s, "bg": bg, "video_id": _background_video(s),
                                                             "playlist": plist, "seq": seq, "seq_label": label or _("подборка"),
                                                             "back_url": back})


def _background_video(s) -> str:
    """YouTube id for the player background: the source upload, else a clip found once and remembered
    ("" = searched, nothing suitable). Songs made from files have no source upload."""
    if s["yt_id"]:
        return s["yt_id"]
    if s["video_id"] is not None:
        return s["video_id"]
    try:
        vid = catalog.pick_youtube(s["artist"], s["title"], int(s["duration"]) if s["duration"] else None,
                                   lambda m: None, music_video=True) or ""
    except Exception:  # noqa: BLE001  (network / yt-dlp trouble: try again next time)
        return ""
    state.db.exec("UPDATE songs SET video_id=? WHERE id=?", (vid, s["id"]))
    return vid


@app.get("/songs/{song_id}", response_class=HTMLResponse)
def song_detail(request: Request, song_id: int):
    s = state.db.song(song_id)
    if not s:
        raise HTTPException(404)
    return _song_page(request, s)


def _song_page(request: Request, s, status_code: int = 200, **extra) -> HTMLResponse:
    song_id = s["id"]
    txt = Path(s["folder"]) / f"{s['base']}.txt"
    lyrics = ultrastar.load(txt).lyrics() if txt.exists() else _("(файл не найден)")
    files = sorted(p.name for p in Path(s["folder"]).iterdir()) if Path(s["folder"]).exists() else []
    # lyrics pasted for an earlier build of this song: offered again so a redo does not lose them
    prev = state.db.one("SELECT lyrics FROM jobs WHERE song_id=? AND lyrics != '' ORDER BY id DESC LIMIT 1", (song_id,))
    resp = render(request, "song.html", song=s, lyrics=lyrics, files=files, play_stats=state.db.song_play_stats(song_id),
                  best_scores=state.db.song_best_scores(song_id, min_part=_scores.RECORD_PART),
                  score_tuned=_scores.SCORE_TUNED, record_part=_scores.RECORD_PART,
                  prev_lyrics=prev["lyrics"] if prev else "", fit_ok=FIT_OK, repeats=_repeat_findings(s), **extra)
    resp.status_code = status_code
    return resp


def _repeat_findings(s) -> list[list[dict]]:
    """The last alignment's stretches of the same voice holding different lines (a repeat the lyric may lack), for
    the song page: per finding [{"at": "1:57–2:09", "lines": "строки 9–10"}, …]."""
    try:
        groups = json.loads(s["repeats"] or "[]") if "repeats" in s.keys() else []
    except ValueError:
        return []

    def mmss(t: float) -> str:
        return f"{int(t // 60)}:{int(t % 60):02d}"

    def numbers(ns: list[int]) -> str:
        runs: list[list[int]] = []
        for n in sorted(ns):
            if runs and n == runs[-1][-1] + 1:
                runs[-1].append(n)
            else:
                runs.append([n])
        return ", ".join(f"{r[0]}–{r[-1]}" if len(r) > 1 else str(r[0]) for r in runs)

    out = []
    for group in groups:
        items = []
        for a, b, there in group:
            lines = (_("строки {n}", n=numbers(there)) if len(there) > 1 else _("строка {n}", n=there[0])) if there \
                else _("строк нет")
            items.append({"at": f"{mmss(a)}–{mmss(b)}", "lines": lines})
        out.append(items)
    return out


@app.post("/songs/{song_id}/repeats/dismiss")
def song_repeats_dismiss(song_id: int):
    """«Строки на месте»: the host listened to the stretches the repeat warning named, and the lines are right."""
    if not state.db.song(song_id):
        raise HTTPException(404)
    state.db.exec("UPDATE songs SET repeats='' WHERE id=?", (song_id,))
    return RedirectResponse(f"/songs/{song_id}", status_code=303)


@app.post("/songs/{song_id}/rename")
def song_rename(request: Request, song_id: int, artist: str = Form(""), title: str = Form(""), redo: str = Form("")):
    """✎ next to the song name: fix the artist / title (e.g. a YouTube channel name instead of the artist).
    redo=1: then rebuild the notes from the lyrics found under the new name (same recording)."""
    s = state.db.song(song_id)
    if not s:
        raise HTTPException(404)
    artist, title = songfiles.clean_name(artist)[:200], songfiles.clean_name(title)[:200]
    if (artist, title) == (s["artist"], s["title"]):
        if redo == "1":
            return song_redo(song_id, notes="auto", language="", lyrics="", source="current", url="", upload=None)
        return RedirectResponse(f"/songs/{song_id}", status_code=303)
    try:
        if not artist or not title:
            raise songfiles.RenameError(_("укажите и исполнителя, и название"))
        # a queued redo carries the old name (and maybe a path inside the folder): it would rebuild the old copy
        busy = state.db.one("SELECT id FROM jobs WHERE status IN ('queued','running') AND artist=? AND title=?",
                            (s["artist"], s["title"]))
        if busy:
            raise songfiles.RenameError(_("песня сейчас в очереди на переделку (задача #{n}) — "
                                          "переименуйте после того, как задача закончится", n=busy["id"]))
        new_folder = Path(s["folder"]).parent / ultrastar.song_basename(artist, title)
        other = state.db.one("SELECT id FROM songs WHERE folder=? AND id!=?", (str(new_folder), song_id))
        if other:
            raise songfiles.RenameError(_("песня с таким названием уже есть в библиотеке (#{n})", n=other["id"]))
        folder, base = songfiles.rename_song(Path(s["folder"]), s["base"], artist, title)
    except songfiles.RenameError as e:
        return _song_page(request, s, status_code=400, rename_err=str(e), rename_artist=artist, rename_title=title)
    # the background clip of a song without its own video was found by the old (maybe wrong) name: search again
    state.db.exec("UPDATE songs SET artist=?, title=?, folder=?, base=?, video_id=NULL, updated_at=? WHERE id=?",
                  (artist, title, str(folder), base, now(), song_id))
    if redo == "1":
        return song_redo(song_id, notes="auto", language="", lyrics="", source="current", url="", upload=None)
    return RedirectResponse(f"/songs/{song_id}", status_code=303)


@app.get("/songs/{song_id}/suggest", response_class=HTMLResponse)
def song_suggest(request: Request, song_id: int, q: str = ""):
    """The ✎ form's list: catalogue (Deezer) tracks this song may be — by its current name (for a YouTube link
    that is the channel + the video title) or by what was typed into the search box."""
    s = state.db.song(song_id)
    if not s:
        raise HTTPException(404)
    q = q.strip()
    error, cands = "", []
    try:
        cands = identify.candidates(q or s["title"], s["duration"] or None, "" if q else s["artist"])
    except Exception as e:  # noqa: BLE001  (network trouble)
        error = _("каталог недоступен: {e}", e=e)
    return templates.TemplateResponse(request, "song_suggest.html", {"song": s, "cands": cands, "q": q, "error": error})


_lyrics_checks: dict[tuple, tuple[float, dict]] = {}  # (song id, artist, title) → (time, result): lookups take seconds
# the list's rows ask all at once; 8 lookups side by side took 6–18 s each (1–5 s alone): three at a time, in the
# order the browser sends them (top rows first) — the likeliest variants are checked first
_check_slots = threading.BoundedSemaphore(3)


def _heard_reference(s) -> tuple[str, bool]:
    """What the found lyrics are compared with: the Whisper transcript of the vocals when there is one (stored at
    build time; for recognised songs it is the song's own text) — else the song's current lyrics."""
    if s["heard"]:
        return s["heard"], True
    txt = Path(s["folder"]) / f"{s['base']}.txt"
    text = ultrastar.load(txt).lyrics() if txt.exists() else ""
    return text, s["notes_source"] == "auto"


@app.get("/songs/{song_id}/lyrics-check", response_class=HTMLResponse)
def song_lyrics_check(request: Request, song_id: int, artist: str = "", title: str = ""):
    """Would a rebuild under this name find lyrics, and are they the words sung in this recording?
    The same search the pipeline does (find_lyrics), then the share of its words heard in the vocals."""
    s = state.db.song(song_id)
    if not s:
        raise HTTPException(404)
    artist, title = songfiles.clean_name(artist), songfiles.clean_name(title)
    key = (song_id, artist, title)
    hit = _lyrics_checks.get(key)
    if hit and time.time() - hit[0] < 1800:
        res = hit[1]
    else:
        res = {"found": False, "fit": None, "source": "", "synced": False, "lines": [], "error": "", "log": []}
        if title:
            try:
                with _check_slots:
                    lyr = find_lyrics(artist, title, s["duration"] or None, res["log"].append)
            except Exception as e:  # noqa: BLE001  (network trouble)
                lyr, res["error"] = None, str(e)
            # a site that did not answer: "not found" may be wrong — say so and do not remember it
            res["down"] = [m for m in res["log"] if ": unavailable" in m or ": HTTP " in m]
            if lyr and lyr.lines:
                ref, heard = _heard_reference(s)
                res.update(found=True, fit=words_fit(lyr.text(), ref), heard=heard, synced=lyr.synced,
                           source={"lrclib": "LRCLIB", "netease": "NetEase", "lyricshare": "lyricshare"}
                           .get(lyr.source.split("-")[0], lyr.source),
                           lines=[l["text"] for l in lyr.lines])
        if not res["error"] and not (res.get("down") and not res["found"]):
            _lyrics_checks[key] = (time.time(), res)
    fit = res["fit"]
    verdict = "" if fit is None else ("good" if fit >= FIT_OK else "mid" if fit >= FIT_BAD else "bad")
    return templates.TemplateResponse(request, "song_lyrics_check.html",
                                      {"song": s, "r": res, "verdict": verdict, "pct": f"{fit:.0%}" if fit is not None else ""})


def _catalog_duration(song_id: int) -> int | None:
    """Album-track length from the catalogue (Deezer) the song was first picked from — what the studio recording
    should last. Not the song's own duration: that is the (maybe wrong) recording being replaced."""
    import json

    row = state.db.one("SELECT meta FROM jobs WHERE song_id=? AND meta LIKE '%duration%' ORDER BY id LIMIT 1", (song_id,))
    try:
        return int(json.loads(row["meta"]).get("duration")) if row else None
    except (ValueError, TypeError, AttributeError):
        return None


@app.get("/songs/{song_id}/sources", response_class=HTMLResponse)
def song_sources(request: Request, song_id: int, q: str = ""):
    """Other YouTube recordings of the song to rebuild it from (the redo form's "другая запись")."""
    s = state.db.song(song_id)
    if not s:
        raise HTTPException(404)
    want = _catalog_duration(song_id)
    error, cands = "", []
    try:
        cands = catalog.youtube_candidates(s["artist"], s["title"], want, q, n=12)
    except Exception as e:  # noqa: BLE001  (network / yt-dlp trouble)
        error = _("поиск на YouTube не удался: {e}", e=e)
    return templates.TemplateResponse(request, "song_sources.html", {"song": s, "cands": cands, "want": want,
                                                                    "q": q.strip() or f"{s['artist']} {s['title']}",
                                                                    "error": error})


@app.post("/songs/{song_id}/delete")
def song_delete(song_id: int, files: str = Form("1")):
    s = state.db.song(song_id)
    if s:
        if files == "1":
            shutil.rmtree(s["folder"], ignore_errors=True)
        state.db.delete_song(song_id)
    return RedirectResponse("/", status_code=303)


@app.post("/songs/{song_id}/redo")
def song_redo(song_id: int, notes: str = Form("prefer_usdb"), language: str = Form(""), lyrics: str = Form(""),
              source: str = Form("current"), url: str = Form(""), upload: UploadFile | None = None):
    """Rebuild the song. source: "current" (same audio), "yt:<id>" (a recording picked from the search list),
    "url" (a pasted link) or "file" (an uploaded audio file). New audio needs new notes timing, so
    "keep the notes" turns into text alignment then."""
    import json

    s = state.db.song(song_id)
    if not s:
        raise HTTPException(404)
    cover = Path(s["folder"]) / f"{s['base']} [CO].jpg"
    meta = json.dumps({"keep_cover": str(cover)}) if cover.is_file() else ""
    new_src: tuple[str, str] | None = None
    if source.startswith("yt:"):
        vid = youtube_id(source[3:])
        if not vid:
            raise HTTPException(400, _("неверный id YouTube"))
        new_src = ("url", f"https://www.youtube.com/watch?v={vid}")
    elif source == "url":
        link = url.strip()
        if not link.lower().startswith(("http://", "https://")) and not youtube_id(link):
            raise HTTPException(400, _("вставьте ссылку на запись (YouTube или другой сайт)"))
        new_src = ("url", link if "://" in link else f"https://www.youtube.com/watch?v={youtube_id(link)}")
    elif source == "file":
        if upload is None or not upload.filename:
            raise HTTPException(400, _("выберите файл с записью"))
        name = ultrastar.safe_filename(Path(upload.filename).name)
        if Path(name).suffix.lower() not in AUDIO_EXTS:
            raise HTTPException(400, _("это не аудиофайл: {name}", name=name))
        settings = load_settings()
        settings.inbox_dir.mkdir(exist_ok=True)
        dest = settings.inbox_dir / name
        with dest.open("wb") as out:
            shutil.copyfileobj(upload.file, out)
        new_src = ("file", str(dest))
    if new_src:
        if notes == "keep":
            notes = "auto"
        state.db.add_job(new_src[0], new_src[1], artist=s["artist"], title=s["title"], notes_policy=notes,
                         language=language.strip(), lyrics=lyrics, usdb_id=s["usdb_id"] if notes != "auto" else None,
                         label=f"{s['artist']} - {s['title']}", meta=meta)
        return RedirectResponse("/jobs", status_code=303)
    kind, ref = s["source_kind"], s["source_ref"]
    if notes == "keep" or kind not in ("usdb", "url") or (kind == "file" and not Path(ref).exists()):
        # inbox file gone / folder was scanned → rebuild from the audio already in the song folder
        folder = Path(s["folder"])
        txt = folder / f"{s['base']}.txt"
        audio = folder / f"{s['base']}.mp3"
        if not audio.exists() and txt.exists():
            hdr = ultrastar.load(txt)
            audio = folder / (hdr.get("AUDIO") or hdr.get("MP3"))
        if not audio.exists():
            raise HTTPException(400, _("исходное аудио не найдено"))
        kind, ref = "file", str(audio)
    state.db.add_job(kind, ref, artist=s["artist"], title=s["title"], notes_policy=notes, language=language.strip(),
                     lyrics=lyrics, usdb_id=s["usdb_id"] if notes != "auto" else None,
                     label=f"{s['artist']} - {s['title']}", meta=meta)
    return RedirectResponse("/jobs", status_code=303)


# --- add ----------------------------------------------------------------------

@app.get("/add", response_class=HTMLResponse)
def add_page(request: Request, q: str = ""):
    settings = load_settings()
    return render(request, "add.html", usdb_ok=bool(settings.usdb.get("user")),
                  ultrasinger_ok=ultrasinger_available(settings), q=q)


@app.post("/add/url")
def add_url(urls: str = Form(...), artist: str = Form(""), title: str = Form(""), notes: str = Form("prefer_usdb"),
            language: str = Form(""), lyrics: str = Form("")):
    entries = [l.strip() for l in urls.splitlines() if l.strip()]
    for line in entries:
        vid = youtube_id(line)
        state.db.add_job("url", line, artist=artist, title=title, notes_policy=notes, language=language.strip(),
                         lyrics=lyrics if len(entries) == 1 else "",
                         label=f"{artist} - {title}" if artist and title else (vid or line))
    return RedirectResponse("/jobs", status_code=303)


@app.post("/add/file")
async def add_file(files: list[UploadFile], notes: str = Form("prefer_usdb"), language: str = Form(""),
                   lyrics: str = Form("")):
    settings = load_settings()
    settings.inbox_dir.mkdir(exist_ok=True)
    for f in files:
        if not f.filename:
            continue
        name = ultrastar.safe_filename(Path(f.filename).name)
        if Path(name).suffix.lower() not in AUDIO_EXTS:
            continue
        dest = settings.inbox_dir / name
        with dest.open("wb") as out:
            shutil.copyfileobj(f.file, out)
        state.db.add_job("file", str(dest), notes_policy=notes, label=Path(name).stem, language=language.strip(),
                         lyrics=lyrics if len([f for f in files if f.filename]) == 1 else "")
    return RedirectResponse("/jobs", status_code=303)


@app.get("/search", response_class=HTMLResponse)
def catalog_search(request: Request, q: str = "", artist_id: int | None = None):
    """Artist discography (Deezer) with USDB / library badges."""
    if not q.strip() and not artist_id:
        return HTMLResponse("")
    error = ""
    try:
        res = catalog.search(q, artist_id=artist_id)
    except Exception as e:  # noqa: BLE001
        return render(request, "search_results.html", res=catalog.SearchResult(q), error=_("каталог недоступен: {e}", e=e),
                      usdb_count=0)
    lib = {(catalog.norm_title(r["artist"]), catalog.norm_title(r["title"])) for r in state.db.q("SELECT artist, title FROM songs")}
    usdb_by_title: dict[str, int] = {}
    settings = load_settings()
    if res.artist and settings.usdb.get("user") and settings.usdb.get("password"):
        try:
            c = UsdbClient(settings.usdb["user"], settings.usdb["password"])
            wanted = {catalog.norm_title(res.artist.name), catalog.norm_title(usdb_translit(res.artist.name))}
            rows = c.search(artist=res.artist.name, limit=100)
            if not rows:
                rows = c.search(artist=usdb_translit(res.artist.name), limit=100)
            c.close()
            # USDB's artist filter is a substring match ("Линда" also finds "Linda Ronstadt") → keep the same artist only
            for s in rows:
                if catalog.norm_title(s.artist) in wanted or catalog.norm_title(usdb_translit(s.artist)) in wanted:
                    usdb_by_title.setdefault(catalog.norm_title(s.title), s.song_id)
                    usdb_by_title.setdefault(catalog.norm_title(usdb_translit(s.title)), s.song_id)
        except Exception as e:  # noqa: BLE001
            error = _("USDB недоступен: {e}", e=e)
    for t in res.top_tracks + res.artist_tracks + res.other_tracks:
        t.in_library = (catalog.norm_title(t.artist), t.key) in lib
        t.usdb_id = usdb_by_title.get(t.key) or usdb_by_title.get(catalog.norm_title(usdb_translit(t.title)))
    return render(request, "search_results.html", res=res, error=error, usdb_count=len(usdb_by_title),
                  fav_ids=state.db.favorite_ids())


def usdb_translit(name: str) -> str:
    from ..pipeline.usdb import translit

    return translit(name)


def queued_response(request: Request, job_id: int):
    """htmx callers get an inline 'queued' badge (the search stays on screen) plus the nav counter, out of band."""
    if not is_partial(request):
        return RedirectResponse("/jobs", status_code=303)
    n = state.db.active_job_count()
    tip, queued = escape(_("открыть задачу")), escape(_("в очереди"))
    html = (f'<a class="badge acc" href="/jobs/{job_id}" title="{tip}">✓ {queued}</a>'
            f'<span id="nav-jobs" hx-swap-oob="true"><span class="badge acc">{n}</span></span>')
    return HTMLResponse(html)


# --- favourite artists -------------------------------------------------------------

def _favorites_with_songs(q: str = "") -> list[dict]:
    songs = state.db.songs()
    by_artist: dict[str, list] = {}
    for s in songs:
        by_artist.setdefault(catalog.norm_title(s["artist"]), []).append(s)
    from ..pipeline.usdb import translit

    out = []
    qn = catalog.norm_title(q) if q else ""
    for f in state.db.favorites():
        if qn and qn not in catalog.norm_title(f["name"]) and qn not in catalog.norm_title(translit(f["name"])):
            continue
        keys = {catalog.norm_title(f["name"]), catalog.norm_title(translit(f["name"]))}
        mine = [s for k, lst in by_artist.items() if k in keys or any(k.startswith(x) or x.startswith(k) for x in keys if len(x) > 3) for s in lst]
        mine.sort(key=lambda s: s["title"].lower())
        out.append({"fav": f, "songs": mine, "seq": ",".join(str(s["id"]) for s in mine)})
    return out


@app.get("/favorites", response_class=HTMLResponse)
def favorites_page(request: Request, q: str = ""):
    tpl = "favorites_rows.html" if is_partial(request) else "favorites.html"
    return render(request, tpl, rows=_favorites_with_songs(q), q=q)


@app.get("/favorites/suggest", response_class=HTMLResponse)
def favorites_suggest(request: Request, artist: str = ""):
    """Quick artist lookup (Deezer) to add a favourite without going through the full catalogue search."""
    q = artist
    if not q.strip():
        return HTMLResponse("")
    import httpx

    try:
        with httpx.Client(timeout=10.0, verify=ssl_context()) as c:
            arts = c.get("https://api.deezer.com/search/artist", params={"q": q, "limit": 6}).json().get("data", [])
    except Exception as e:  # noqa: BLE001
        msg = _h("каталог недоступен: {e}", e=e)
        return HTMLResponse(f'<div class="muted" style="font-size:13px">{msg}</div>')
    fav_ids = state.db.favorite_ids()
    return render(request, "favorites_suggest.html", artists=arts, fav_ids=fav_ids)


@app.get("/favorites/strip", response_class=HTMLResponse)
def favorites_strip(request: Request):
    return render(request, "favorites_strip.html", favorites=state.db.favorites())


@app.post("/favorites", response_class=HTMLResponse)
def favorite_add(request: Request, deezer_id: int = Form(...), name: str = Form(...), picture: str = Form(""),
                 fans: int = Form(0)):
    state.db.favorite_add(deezer_id, name, picture, fans)
    resp = templates.TemplateResponse(request, "fav_button.html", {"deezer_id": deezer_id, "name": name, "picture": picture, "fans": fans, "is_fav": True})
    resp.headers["HX-Trigger"] = "favorites-changed"
    return resp


@app.post("/favorites/{deezer_id}/delete", response_class=HTMLResponse)
def favorite_remove(request: Request, deezer_id: int, name: str = Form(""), picture: str = Form(""), fans: int = Form(0)):
    state.db.favorite_remove(deezer_id)
    if name:
        resp = templates.TemplateResponse(request, "fav_button.html", {"deezer_id": deezer_id, "name": name, "picture": picture, "fans": fans, "is_fav": False})
    else:
        resp = HTMLResponse("")
    resp.headers["HX-Trigger"] = "favorites-changed"
    return resp


@app.post("/add/search")
def add_from_search(request: Request, artist: str = Form(...), title: str = Form(...), duration: str = Form(""),
                    cover: str = Form(""), usdb_id: str = Form(""), language: str = Form("")):
    import json

    if usdb_id.strip().isdigit():
        job_id = state.db.add_job("usdb", usdb_id.strip(), label=f"{artist} - {title}")
    else:
        meta = json.dumps({"duration": int(duration) if duration.strip().isdigit() else None, "cover": cover})
        job_id = state.db.add_job("search", f"{artist} - {title}", artist=artist, title=title, notes_policy="prefer_usdb",
                                  language=language.strip(), meta=meta, label=f"{artist} - {title}")
    return queued_response(request, job_id)


@app.post("/add/usdb")
def add_usdb(request: Request, ids: str = Form(...)):
    job_id = 0
    for tok in ids.replace(",", " ").split():
        if tok.isdigit():
            job_id = state.db.add_job("usdb", tok, label=f"USDB #{tok}")
    return queued_response(request, job_id)


@app.get("/usdb/search", response_class=HTMLResponse)
def usdb_search(request: Request, artist: str = "", title: str = ""):
    settings = load_settings()
    if not (artist or title):
        return HTMLResponse("")
    try:
        c = UsdbClient(settings.usdb.get("user", ""), settings.usdb.get("password", ""))
        results = c.search(artist=artist, title=title, limit=40)
        c.close()
        error = ""
    except UsdbLoginError as e:
        results, error = [], str(e)
    except Exception as e:  # noqa: BLE001
        results, error = [], f"USDB error: {e}"
    in_library = {r["usdb_id"] for r in state.db.q("SELECT usdb_id FROM songs WHERE usdb_id IS NOT NULL")}
    queued = {int(r["ref"]) for r in state.db.q("SELECT ref FROM jobs WHERE kind='usdb' AND status IN ('queued','running')")}
    return render(request, "usdb_results.html", results=results, error=error, in_library=in_library, queued=queued)


# --- jobs ---------------------------------------------------------------------

def _with_elapsed(rows):
    from datetime import datetime

    out = []
    for r in rows:
        d = dict(r)
        try:
            start = datetime.fromisoformat(d["started_at"]) if d.get("started_at") else None
            end = datetime.fromisoformat(d["finished_at"]) if d.get("finished_at") else datetime.now()
            d["elapsed"] = _("{n} мин", n=int((end - start).total_seconds() // 60)) if start else ""
        except (TypeError, ValueError):
            d["elapsed"] = ""
        out.append(d)
    return out


@app.get("/jobs", response_class=HTMLResponse)
def jobs(request: Request):
    tpl = "jobs_table.html" if is_partial(request) else "jobs.html"
    return render(request, tpl, jobs=_with_elapsed(state.db.jobs()))


@app.get("/jobs/{job_id}", response_class=HTMLResponse)
def job_detail(request: Request, job_id: int):
    j = state.db.job(job_id)
    if not j:
        raise HTTPException(404)
    tpl = "job_log.html" if is_partial(request) else "job.html"
    return render(request, tpl, job=_with_elapsed([j])[0])


@app.post("/jobs/{job_id}/retry")
def job_retry(job_id: int):
    j = state.db.job(job_id)
    if j and j["status"] in ("failed", "cancelled", "done"):
        state.db.update_job(job_id, status="queued", step="", percent=0, error="", log="", finished_at=None)
    return RedirectResponse("/jobs", status_code=303)


@app.post("/jobs/{job_id}/cancel")
def job_cancel(job_id: int):
    j = state.db.job(job_id)
    if j and j["status"] == "queued":
        state.db.update_job(job_id, status="cancelled")
    elif j and j["status"] == "running":
        state.worker.cancel(job_id)
    return RedirectResponse("/jobs", status_code=303)


@app.post("/jobs/{job_id}/language")
def job_language(job_id: int, language: str = Form(""), lyrics: str = Form("")):
    """Set the Whisper language / lyrics for a queued/failed job (then retry it)."""
    state.db.update_job(job_id, language=language.strip(), lyrics=lyrics)
    return RedirectResponse(f"/jobs/{job_id}", status_code=303)


@app.post("/jobs/{job_id}/delete")
def job_delete(job_id: int):
    state.db.delete_job(job_id)
    return RedirectResponse("/jobs", status_code=303)


@app.post("/jobs/clear")
def jobs_clear():
    state.db.exec("DELETE FROM jobs WHERE status IN ('done','failed','cancelled')")
    return RedirectResponse("/jobs", status_code=303)


# --- settings -----------------------------------------------------------------

@app.get("/settings", response_class=HTMLResponse)
def settings_page(request: Request, saved: int = 0, err: str = "", restarted: int = 0, pin: str = "",
                  pin_err: str = ""):
    settings = load_settings()
    return render(request, "settings.html", models=[(m, _(d)) for m, d in SEPARATION_MODELS],
                  whisper_models=WHISPER_MODELS, backgrounds=[(c, _(n)) for c, n in PLAYER_BACKGROUNDS],
                  saved=saved, err=err, restarted=restarted, running_port=running_port(request), root=DATA_DIR,
                  ultrasinger_ok=ultrasinger_available(settings), pin_set=bool(_pin.current_hash()), pin_done=pin,
                  pin_err=pin_err)


def _tray(method: str, path: str, timeout: float = 2.0) -> dict | None:
    """The tray app's local API (it runs this server as its child): None when it does not answer."""
    import json
    import urllib.request

    port = int(load_settings().control.get("port", 8090))
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method=method, data=b"" if method == "POST" else None)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read() or b"{}")
    except (OSError, ValueError):
        return None


def tray_manages_server() -> bool:
    st = _tray("GET", "/api/state", timeout=1.5)
    return bool(st) and (st.get("server") or {}).get("state") not in (None, "unmanaged")


def _size(n: int) -> str:
    if n >= 10**9:
        return _("{n} ГБ", n=f"{n / 10**9:.1f}")
    return _("{n} МБ", n=f"{n / 10**6:.0f}" if n >= 10**7 else f"{n / 10**6:.1f}")


def _models_view(request: Request, note: str = "", note_kind: str = "ok"):
    """Настройки → Модели: what the processing has downloaded, delete, download ahead (karaoke/models.py)."""
    s = load_settings()
    items = _models.listing(s)
    return templates.TemplateResponse(request, "settings_models.html", {
        "groups": [(k, _(label), [m for m in items if m.kind == k]) for k, label in _models.KINDS.items()],
        "total": sum(m.size for m in items if not m.bundled), "size": _size, "models_dir": s.models_dir, "hub": _models.hf_hub(),
        "torch": _models.torch_checkpoints(),
        "dl": _models.DOWNLOADER, "busy": state.db.active_job_count(), "note": note, "note_kind": note_kind,
        "language": str(s.pipeline.get("language") or i18n.lang()), "us_ok": ultrasinger_available(s)})


@app.get("/settings/models", response_class=HTMLResponse)
def settings_models(request: Request):
    return _models_view(request)


@app.post("/settings/models/delete", response_class=HTMLResponse)
def settings_models_delete(request: Request, key: str = Form(...)):
    if state.db.active_job_count() or _models.DOWNLOADER.running:
        return _models_view(request, _("Сейчас идёт обработка или загрузка — удалите модель, когда она закончится."),
                            "warn")
    m = _models.delete(load_settings(), key)
    return _models_view(request, _("Удалено: {name} ({size}).", name=_(m.label), size=_size(m.size)) if m
                        else _("Такой модели уже нет."), "ok" if m else "warn")


@app.post("/settings/models/download", response_class=HTMLResponse)
def settings_models_download(request: Request, language: str = Form("")):
    if state.db.active_job_count():
        return _models_view(request, _("Сейчас идёт обработка песен — скачайте модели, когда она закончится."), "warn")
    _models.DOWNLOADER.start(load_settings(), language)
    return _models_view(request)


@app.get("/settings/addresses", response_class=HTMLResponse)
def settings_addresses(request: Request):
    """The addresses the karaoke opens at now — the name checked here (up to 2.5 s) — and what a restart changes."""
    s = load_settings()
    running, want = running_port(request), int(s.server.get("port", 8080))
    a = addresses.gather(resolve=True, port=running, timeout=2.5)
    after = addresses.gather(resolve=False, port=want) if want != running else None
    return templates.TemplateResponse(request, "settings_addresses.html", {
        "a": a, "after": after, "running": running, "want": want, "short": addresses.short,
        "url_for": addresses.url_for, "tray": tray_manages_server() if after else False,
        "active_jobs": state.db.active_job_count()})


@app.post("/settings/restart", response_class=HTMLResponse)
def settings_restart(request: Request):
    """Restart the server through the tray app, so that a new port takes effect; the page then waits for the server
    on that port (same host name the browser uses) and goes there."""
    if not tray_manages_server():
        return HTMLResponse('<div class="note warn">' + escape(_(
            "Сервер запущен не из приложения в трее — перезапустите его сами (karaoke serve).")) + "</div>")
    port = int(load_settings().server.get("port", 8080))

    def later():
        time.sleep(0.5)  # this answer reaches the browser first: the restart ends this process
        _tray("POST", "/api/server/restart", timeout=30)

    threading.Thread(target=later, name="restart-for-port", daemon=True).start()
    return templates.TemplateResponse(request, "settings_restart.html", {"port": port})


@app.post("/settings")
async def settings_save(request: Request):
    form = await request.form()
    s = load_settings()
    s.raw["usdb"]["user"] = str(form.get("usdb_user", "")).strip()
    if str(form.get("usdb_password", "")):
        s.raw["usdb"]["password"] = str(form.get("usdb_password"))
    p = s.raw["pipeline"]
    p["separation_model"] = str(form.get("separation_model", p["separation_model"]))
    p["whisper_model"] = str(form.get("whisper_model", p["whisper_model"]))
    p["prefer_usdb"] = form.get("prefer_usdb") == "on"
    p["guide_vocal_db"] = str(form.get("guide_vocal_db", "off")).strip() or "off"
    p["language"] = str(form.get("language", "")).strip()
    p["use_lrclib"] = form.get("use_lrclib") == "on"
    p["audio_bitrate"] = str(form.get("audio_bitrate", "192k")).strip() or "192k"
    lufs = str(form.get("normalize_lufs", "-14")).strip().lower() or "off"
    try:
        p["normalize_lufs"] = "off" if lufs in {"off", "none"} else f"{max(-30.0, min(-6.0, float(lufs))):g}"
    except ValueError:
        pass
    s.player["background"] = str(form.get("player_background", "video"))
    ui_lang = str(form.get("ui_language", "auto"))
    s.ui["language"] = ui_lang if ui_lang in i18n.packs() else "auto"
    errors = []  # a wrong name or port is not saved (the rest is): the page says why
    if "public_url" in form:
        try:
            s.raw["server"]["public_url"] = addresses.clean_name(str(form.get("public_url", "")))
        except ValueError as e:
            errors.append(str(e))
    if "port" in form:
        try:
            s.raw["server"]["port"] = addresses.check_port(form.get("port"), current=running_port(request))
        except ValueError as e:
            errors.append(str(e))
    for key in ("songs", "inbox"):
        val = str(form.get(f"path_{key}", "")).strip()
        if val:
            s.raw["paths"][key] = val
    s.save()
    if state.serving:  # the worker's job errors follow the new default at once
        _set_process_language(s.ui["language"])
    _addr_cache.clear()
    if errors:
        from urllib.parse import quote

        return RedirectResponse("/settings?saved=1&err=" + quote(" · ".join(errors)), status_code=303)
    return RedirectResponse("/settings?saved=1", status_code=303)


# --- phones as microphones: where to get the app (the protocol is in karaoke/live) ----------

def _apk_path() -> Path:
    """data/app/karaoke-mic.apk next to the database (tools/build_app.py puts it there), else the one that comes with
    the installed program."""
    own = load_settings().db_path.parent / "app" / "karaoke-mic.apk"
    return own if own.exists() else paths.BUNDLED_APP / "karaoke-mic.apk"


def lan_base(request: Request) -> str:
    """http://<this computer's LAN IP>[:port]: what every phone in the Wi-Fi can open. The public_url name (karaoke.d)
    needs the router's DNS, which Android's "Private DNS" and Chrome's secure DNS skip."""
    links = address_links(request)
    return ([x for x in links if x["kind"] == "ip"] or links)[0]["url"]


@app.get("/app", response_class=HTMLResponse)
def phone_app(request: Request):
    apk = _apk_path()
    size = _("{n} МБ", n=f"{apk.stat().st_size / 1e6:.1f}") if apk.exists() else ""
    # the app gets the address this phone has just opened the page with: that one surely works for it
    host = request.headers.get("host", "")
    base = lan_base(request) if not host or host.split(":")[0] in ("localhost", "127.0.0.1", "[::1]") \
        else f"{request.url.scheme}://{host}"
    ip = lan_base(request)
    return templates.TemplateResponse(request, "app.html", {
        "apk": apk.exists(), "apk_size": size, "base": base, "base_short": base.split("://", 1)[-1],
        "ip_short": ip.split("://", 1)[-1] if ip != base else ""})


@app.get("/app/karaoke-mic.apk")
def phone_app_apk():
    apk = _apk_path()
    if not apk.exists():
        raise HTTPException(404)
    return FileResponse(apk, media_type="application/vnd.android.package-archive", filename="karaoke-mic.apk")


@app.get("/api/live/join")
def live_join(request: Request):
    """What the player's "connect a phone" screen shows: the page with the app, as a link and a QR code — by IP, so
    that it opens on any phone in the Wi-Fi (see lan_base); "alt" — the same by name, easier to type."""
    url = lan_base(request) + "/app"
    name = [x["url"] for x in address_links(request, "/app") if x["kind"] == "name"]
    return {"url": url, "qr": qr_data_uri(url), "alt": name[0] if name else ""}


# --- party mode (guests) ----------------------------------------------------------

@app.get("/party", response_class=HTMLResponse)
def party(request: Request, q: str = ""):
    songs = state.db.songs(q)
    tpl = "party_list.html" if is_partial(request) else "party.html"
    return render(request, tpl, songs=songs, q=q, queue=state.db.queue())


@app.post("/party/queue", response_class=HTMLResponse)
def party_queue_add(request: Request, song_id: int = Form(...), singer: str = Form("")):
    if not state.db.song(song_id):
        raise HTTPException(404)
    state.db.queue_add(song_id, singer or _("Гость"))
    return render(request, "party_queue.html", queue=state.db.queue())


@app.post("/party/react")
def party_react(request: Request, kind: str = Form(...), singer: str = Form("")):
    """A guest's reaction (a heart, applause, …) on the player's screen, as from a phone's microphone screen."""
    hub = _live_routes.HUB
    if hub is not None:
        who = request.client.host if request.client else "?"
        hub.react("guest:" + who, kind, singer.strip()[:40] or _("Гость"))
    return Response(status_code=204)


@app.get("/party/vote")
def party_vote_state(request: Request):
    """The room's rating of the song that just ended, for the guest's page (it asks every few seconds): the vote open
    (with this guest's stars) or the last result."""
    hub = _live_routes.HUB
    if hub is None:
        return {"id": None, "last": None}
    return hub.vote_guest(request.client.host if request.client else "?")


@app.post("/party/vote")
def party_vote(request: Request, id: str = Form(...), stars: int = Form(...)):
    """A guest's 1–5 stars (again: changes them)."""
    hub = _live_routes.HUB
    who = request.client.host if request.client else "?"
    ok = hub is not None and hub.vote_cast("guest:" + who, None, id, stars)
    return Response(status_code=204 if ok else 409)


@app.get("/party/queue", response_class=HTMLResponse)
def party_queue_view(request: Request):
    return render(request, "party_queue.html", queue=state.db.queue())


@app.get("/queue", response_class=HTMLResponse)
def host_queue(request: Request):
    tpl = "queue_table.html" if is_partial(request) else "queue.html"
    return render(request, tpl, queue=state.db.queue(), done=state.db.queue("done", 20),
                  qr=qr_data_uri(party_url(request)) if not is_partial(request) else None)


@app.post("/queue/{entry_id}/{action}")
def host_queue_action(entry_id: int, action: str):
    if action in ("done", "removed", "waiting"):
        state.db.queue_set(entry_id, action)
    return RedirectResponse("/queue", status_code=303)


@app.post("/queue/clear")
def host_queue_clear():
    state.db.queue_clear()
    return RedirectResponse("/queue", status_code=303)


@app.get("/health")
def health():
    return {"ok": True, "worker": state.worker.is_alive(), "current_job": state.worker.current_job_id}


# --- presence (control panel: who is connected) --------------------------------------

@app.post("/api/hb")
def heartbeat(request: Request, p: str = ""):
    """Pages ping every 25 s with their path, so an idle guest page or a playing song keeps the device online."""
    ip = request.client.host if request.client else "?"
    presence.PRESENCE.touch(ip, request.headers.get("user-agent", ""), p if p.startswith("/") else None)
    return Response(status_code=204)


@app.get("/api/clients")
def clients_api(request: Request):
    """Devices seen recently, for the tray app's panel window. Only from this computer."""
    if not request.client or request.client.host not in presence.LOCAL_HOSTS:
        raise HTTPException(403)
    snap = presence.PRESENCE.snapshot()
    ids = presence.song_ids(snap)
    titles = {}
    if ids:
        rows = state.db.q(f"SELECT id, artist, title FROM songs WHERE id IN ({','.join('?' * len(ids))})", tuple(ids))
        titles = {r["id"]: f"{r['artist']} — {r['title']}" for r in rows}
    out = []
    for c in snap:
        icon, device = presence.device_label(c["ua"])
        label, singing = presence.page_label(c["page"], titles)
        out.append({"ip": c["ip"], "icon": icon, "device": device, "page": label, "singing": singing,
                    "last": c["last"], "first": c["first"], "requests": c["requests"]})
    return {"online_s": presence.ONLINE_S, "now": time.time(), "clients": out}
