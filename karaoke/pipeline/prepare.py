"""Orchestrates one song: acquire → separate → notes → assemble. Used by the CLI and the web worker."""
from __future__ import annotations

import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from .. import ultrastar
from ..config import Settings
from ..i18n import N_, _
from .assemble import Assembled, assemble
from .catalog import rank_youtube
from .common import Cancelled, LogFn, PipelineError, ProgressFn, normalize_loudness, print_log
from .fetch import Acquired, download_file, download_youtube, import_local, youtube_id
from .separate import separate
from .identify import identify
from .lyrics import Lyrics, find_lyrics, parse_manual
from .transcribe import LyricsMismatch, clean_hallucinations, generate_notes, notes_from_lyrics
from .usdb import UsdbClient, UsdbSong

NOTE_POLICIES = ("prefer_usdb", "auto", "usdb_only", "keep")


@dataclass
class SongRequest:
    kind: str                 # "usdb" | "url" | "file"
    ref: str                  # usdb id | URL | file path
    artist: str = ""          # optional overrides
    title: str = ""
    notes: str = "prefer_usdb"  # prefer_usdb | auto | usdb_only
    usdb_id: int | None = None  # explicit USDB match for url/file sources
    language: str = ""          # Whisper language code for auto notes ("" = auto-detect / guess from script)
    lyrics: str = ""            # user-provided lyrics (plain or LRC) → aligned instead of transcribed
    extra: dict = field(default_factory=dict)


@dataclass
class PrepareResult:
    assembled: Assembled
    notes_source: str          # "usdb" | "auto"
    usdb_id: int | None
    yt_id: str | None
    duration: float
    note_count: int
    language: str
    lyrics_fit: float | None = None  # share of the lyric words heard in the vocals (notes_source "lyrics")
    heard: str = ""                  # Whisper transcript of the vocals: later name / lyrics checks compare to it
    repeats: list = field(default_factory=list)  # the same voice holding different lines (notes_source "lyrics")


def _usdb_client(settings: Settings, log: LogFn) -> UsdbClient | None:
    u, p = settings.usdb.get("user", ""), settings.usdb.get("password", "")
    if not u or not p:
        return None
    return UsdbClient(u, p, log)


def _acquire_for_usdb_song(song: ultrastar.Song, usdb_id: int, client: UsdbClient, work: Path,
                           log: LogFn, fallback: Acquired | None = None) -> Acquired:
    """Audio for a USDB txt must be the track its #GAP was made for → the YouTube id from the meta tag."""
    meta = song.video_meta()
    yt = meta.get("a") or meta.get("v")
    if not yt:
        yt = youtube_id(song.get("VIDEO")) or youtube_id(song.get("MP3"))
    if not yt:
        if fallback is not None:
            log("WARN USDB txt has no YouTube reference; using the provided audio (GAP may be off)")
            acquired = fallback
        else:
            raise PipelineError(f"USDB #{usdb_id} has no YouTube reference in its meta tag; "
                                f"add the song with an explicit URL/file instead")
    elif fallback is not None and fallback.yt_id == yt:
        acquired = fallback
    else:
        log(f"USDB #{usdb_id}: fetching the referenced YouTube audio {yt}")
        try:
            acquired = download_youtube(yt, work / "acquire_usdb", log)
        except Cancelled:
            raise
        except Exception as e:  # noqa: BLE001  (referenced upload deleted / region-blocked)
            if fallback is None:
                raise PipelineError(f"USDB #{usdb_id}: referenced YouTube video {yt} is unavailable ({e}); "
                                    f"add the song with an explicit URL/file instead") from e
            log(f"WARN USDB #{usdb_id}: referenced video {yt} unavailable; using the provided audio (GAP may be off)")
            acquired = fallback
        if fallback is not None and fallback.cover and not acquired.cover:
            acquired.cover = fallback.cover
    # cover: meta co= url → USDB cover → whatever we have
    cover_dir = work / "cover"
    cover_dir.mkdir(exist_ok=True)
    if meta.get("co"):
        url = meta["co"] if meta["co"].startswith("http") else "https://" + meta["co"]
        c = download_file(url, cover_dir / "usdb_meta_cover.jpg", log)
        if c:
            acquired.cover = c
    if not acquired.cover:
        acquired.cover = client.download_cover(usdb_id, cover_dir / "usdb_cover.jpg")
    acquired.artist = song.artist or acquired.artist
    acquired.title = song.title or acquired.title
    return acquired


def _identify(acquired: Acquired, log: LogFn) -> None:
    """A pasted YouTube link: name the song after the catalogue track it is (not the channel / the video title),
    so that USDB and the lyrics sites find it and the library shows the real artist."""
    video, channel = acquired.extra.get("video_title", ""), acquired.extra.get("channel", "")
    try:
        m = identify(video, channel, acquired.duration)
    except (httpx.HTTPError, ValueError) as e:
        log(f"catalogue lookup failed ({e}); names from the video: {acquired.artist} - {acquired.title}")
        return
    if m:
        log(f"catalogue: this is {m.artist} - {m.title} ({m.full_title}, {m.duration} s)")
        acquired.artist, acquired.title = m.artist, m.title
    else:
        log(f"not found in the catalogue; names from the video: {acquired.artist} - {acquired.title}")


USDB_DOWN = (httpx.TransportError, httpx.HTTPStatusError)   # refused / timeout / 5xx: usdb.animux.de goes down now and then
USDB_DOWN_MSG = N_("USDB (usdb.animux.de) сейчас недоступен ({e}). Повторите позже или выберите автоноты.")


def usdb_call(fn):
    """A USDB request whose notes were asked for explicitly: if USDB is down, say so plainly."""
    try:
        return fn()
    except USDB_DOWN as e:
        raise PipelineError(_(USDB_DOWN_MSG, e=e)) from e


def find_usdb_notes(client: UsdbClient | None, req: SongRequest, artist: str, title: str, log: LogFn) -> int | None:
    """USDB song id to take the notes from, or None → the notes are made here (lyrics alignment / recognition).
    USDB being unreachable only fails the job when USDB notes were required (a chosen USDB id or usdb_only)."""
    if client is None:
        log("USDB login not configured → auto notes")
        return None
    if req.usdb_id:
        return int(req.usdb_id)
    try:
        match: UsdbSong | None = client.find_best_match(artist, title)
    except USDB_DOWN as e:
        if req.notes == "usdb_only":
            raise PipelineError(_(USDB_DOWN_MSG, e=e)) from e
        log(f"USDB unreachable ({e}) → auto notes")
        return None
    if match:
        log(f"USDB match: #{match.song_id} {match.artist} - {match.title} (rating {match.rating}, {match.views} views)")
        return match.song_id
    log("no USDB match found")
    return None


def prepare(req: SongRequest, settings: Settings, work: Path, log: LogFn = print_log,
            progress: ProgressFn | None = None) -> PrepareResult:
    progress = progress or (lambda step, pct: None)
    work.mkdir(parents=True, exist_ok=True)
    if req.notes not in NOTE_POLICIES:
        raise PipelineError(f"unknown notes policy {req.notes}")

    # ---- 1. acquire --------------------------------------------------------
    progress("acquire", 0)
    song: ultrastar.Song | None = None
    usdb_id: int | None = None
    client = _usdb_client(settings, log)
    try:
        if req.kind == "usdb":
            if client is None:
                raise PipelineError("USDB login not configured")
            usdb_id = int(req.ref)
            song = usdb_call(lambda: client.get_song(usdb_id))
            log(f"USDB #{usdb_id}: {song.artist} - {song.title} ({len(song.notes)} notes)")
            acquired = _acquire_for_usdb_song(song, usdb_id, client, work, log)
        else:
            if req.kind == "search":
                # "Artist - Title" chosen from the catalogue: find the studio recording on YouTube
                artist, title = req.artist, req.title
                if not (artist and title) and " - " in req.ref:
                    artist, title = req.ref.split(" - ", 1)
                dur = req.extra.get("duration")
                log(f"searching YouTube for {artist} - {title} ({dur or '?'} s)")
                vids = rank_youtube(artist, title, int(dur) if dur else None, log)
                if not vids:
                    raise PipelineError(f"no suitable YouTube recording found for {artist} - {title}; "
                                        f"add it with an explicit link")
                acquired = None
                for i, vid in enumerate(vids[:4]):
                    try:
                        acquired = download_youtube(vid, work / "acquire", log)
                        break
                    except Cancelled:
                        raise
                    except Exception as e:  # noqa: BLE001  (deleted / region-blocked upload: try the next hit)
                        if i == min(len(vids), 4) - 1:
                            raise
                        log(f"{vid} failed ({e}); trying the next candidate")
                        shutil.rmtree(work / "acquire", ignore_errors=True)
                acquired.artist, acquired.title = artist, title
                if req.extra.get("cover"):
                    c = download_file(req.extra["cover"], work / "acquire" / "catalog_cover.jpg", log)
                    if c:
                        acquired.cover = c
            elif req.kind == "url":
                acquired = download_youtube(req.ref, work / "acquire", log)
                if not (req.artist or req.title or acquired.extra.get("track")):
                    _identify(acquired, log)
            elif req.kind == "file":
                acquired = import_local(Path(req.ref), work / "acquire", log)
            else:
                raise PipelineError(f"unknown source kind {req.kind}")
            kept = req.extra.get("keep_cover")  # redo of a library song: its cover beats a YouTube frame / none
            if kept and Path(kept).is_file():
                acquired.cover = Path(shutil.copy2(kept, work / "kept_cover.jpg"))
            if req.artist:
                acquired.artist = req.artist
            if req.title:
                acquired.title = req.title
            log(f"source: {acquired.artist} - {acquired.title} ({acquired.duration:.0f}s)")

            if req.notes == "keep":
                src = Path(req.ref)
                txts = sorted(src.parent.glob("*.txt")) if req.kind == "file" else []
                if not txts:
                    raise PipelineError("notes policy 'keep' needs an UltraStar .txt next to the audio file")
                song = ultrastar.load(txts[0])
                if not song.notes:
                    raise PipelineError(f"{txts[0].name} has no notes")
                log(f"keeping existing notes from {txts[0].name} ({len(song.notes)} notes)")
                acquired.artist = song.artist or acquired.artist
                acquired.title = song.title or acquired.title
                cover = song.get("COVER")
                if cover and (src.parent / cover).exists() and not acquired.cover:
                    acquired.cover = src.parent / cover
            elif req.notes != "auto":
                usdb_id = find_usdb_notes(client, req, acquired.artist, acquired.title, log)
                if usdb_id:
                    song = usdb_call(lambda: client.get_song(usdb_id))
                    acquired = _acquire_for_usdb_song(song, usdb_id, client, work, log, fallback=acquired)
                elif req.notes == "usdb_only":
                    raise PipelineError("no USDB match and notes policy is usdb_only")
    finally:
        if client:
            client.close()

    # ---- 2. separate -------------------------------------------------------
    progress("separate", 20)
    target = str(settings.pipeline.get("normalize_lufs", "-14")).strip().lower()
    if target not in {"", "off", "none"}:
        norm = normalize_loudness(acquired.wav, acquired.wav.with_name("source_norm.wav"), float(target), log)
        if norm != acquired.wav:
            # the song's main track is encoded from the same levelled audio → original / vocals / minus match
            acquired.wav = acquired.original = norm
    stems = separate(acquired.wav, work / "stems", settings.pipeline["separation_model"], log,
                     use_directml=bool(settings.pipeline.get("use_directml", False)))

    # ---- 3. notes ----------------------------------------------------------
    notes_source = ("keep" if req.notes == "keep" else "usdb") if song is not None else "auto"
    lyrics_fit: float | None = None
    heard = ""
    repeats: list = []
    if song is None:
        progress("notes", 50)
        lyrics: Lyrics | None = None
        if req.lyrics.strip():
            lyrics = parse_manual(req.lyrics)
            log(f"using the provided lyrics ({len(lyrics.lines)} lines, {lyrics.source})")
        elif settings.pipeline.get("use_lrclib", True):
            lyrics = find_lyrics(acquired.artist, acquired.title, acquired.duration, log)
        if lyrics and lyrics.lines:
            # Known lyrics beat any transcription, so a failed alignment (usually a transient out-of-memory in
            # the helper) is retried and then fails the job — falling back to Whisper would ship misheard words.
            # Unless the words are not what is sung: then they are another song's (a same-named one).
            for attempt in (1, 2):
                try:
                    song, lyrics_fit, heard, repeats = notes_from_lyrics(
                        stems.vocals, lyrics.lines, acquired.artist, acquired.title, work, settings, log,
                        language=req.language, check_fit=not lyrics.source.startswith("manual"))
                    notes_source = "lyrics"
                    break
                except Cancelled:
                    raise
                except LyricsMismatch as e:
                    log(f"WARN {e} → words by recognition")
                    break
                except PipelineError as e:
                    if attempt == 2:
                        raise PipelineError(_("не удалось выровнять найденный текст ({e}); часто это нехватка "
                                              "памяти — повторите задачу, разделение вокала переиспользуется", e=e)) from e
                    log(f"WARN lyrics alignment failed ({e}); retrying in 30 s")
                    time.sleep(30)
        if song is None:
            song = generate_notes(stems.vocals, acquired.artist, acquired.title, work, settings, log,
                                  language=req.language)
            removed = clean_hallucinations(song, log)
            if removed:
                log(f"removed {removed} hallucinated notes; {len(song.notes)} remain")
            if not song.notes:
                raise PipelineError("no notes left after cleaning — Whisper heard no singing")
            heard = song.lyrics()  # recognised words = what Whisper heard
        # UltraSinger guesses artist/title/year via MusicBrainz — often wrong; keep only timing-related headers
        keep = {"BPM", "GAP", "LANGUAGE"}
        song.headers = {k: v for k, v in song.headers.items() if k in keep}
        song.set("ARTIST", acquired.artist)
        song.set("TITLE", acquired.title)

    # ---- 4. assemble -------------------------------------------------------
    progress("assemble", 85)
    assembled = assemble(song, acquired, stems, work, settings, log, notes_source,
                         artist=req.artist or None, title=req.title or None)
    progress("done", 100)
    return PrepareResult(assembled=assembled, notes_source=notes_source, usdb_id=usdb_id,
                         yt_id=acquired.yt_id, duration=acquired.duration, note_count=len(song.notes),
                         language=song.get("LANGUAGE"), lyrics_fit=lyrics_fit if notes_source == "lyrics" else None,
                         heard=heard, repeats=repeats if notes_source == "lyrics" else [])


def cleanup_work(work: Path) -> None:
    shutil.rmtree(work, ignore_errors=True)
