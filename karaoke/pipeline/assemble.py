"""Build the final UltraStar song folder: audio files, cover, .txt with format-1.1.0 headers."""
from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

from .. import ultrastar
from ..config import Settings
from ..i18n import _
from .common import LogFn, PipelineError, encode_audio, mix_guide
from .fetch import Acquired
from .separate import Stems

DROP_HEADERS = {"ENCODING", "VIDEO", "BACKGROUND", "VIDEOGAP", "RELATIVE", "RESOLUTION", "NOTESGAP"}


@dataclass
class Assembled:
    folder: Path
    txt: Path
    base: str
    artist: str
    title: str


def assemble(song: ultrastar.Song, acquired: Acquired, stems: Stems, work: Path, settings: Settings,
             log: LogFn, notes_source: str, artist: str | None = None, title: str | None = None) -> Assembled:
    pipe = settings.pipeline
    fmt = pipe.get("audio_format", "mp3")
    bitrate = pipe.get("audio_bitrate", "192k")

    artist = (artist or song.artist or acquired.artist or "Unknown").strip()
    title = (title or song.title or acquired.title or "Untitled").strip()
    base = ultrastar.song_basename(artist, title)
    folder = settings.songs_dir / base
    tmp = work / "assemble"
    if tmp.exists():
        shutil.rmtree(tmp)
    tmp.mkdir(parents=True)

    original = tmp / f"{base}.{fmt}"
    vocals = tmp / f"{base} [VOC].{fmt}"
    instrumental = tmp / f"{base} [INSTR].{fmt}"
    cover = tmp / f"{base} [CO].jpg"

    log("encoding audio files")
    encode_audio(acquired.original, original, log, bitrate)
    encode_audio(stems.vocals, vocals, log, bitrate)
    guide = str(pipe.get("guide_vocal_db", "off")).strip().lower()
    if guide not in {"", "off", "none"}:
        mixed = mix_guide(stems.instrumental, stems.vocals, work / "guide_mix.wav", float(guide), log)
        encode_audio(mixed, instrumental, log, bitrate)
    else:
        encode_audio(stems.instrumental, instrumental, log, bitrate)
    if acquired.cover and acquired.cover.exists():
        shutil.copy2(acquired.cover, cover)

    out = ultrastar.Song(headers=dict(song.headers), body=list(song.body))
    for h in DROP_HEADERS:
        out.headers.pop(h, None)
    out.set("VERSION", "1.1.0")
    out.set("TITLE", title)
    out.set("ARTIST", artist)
    out.set("MP3", original.name)
    out.set("AUDIO", original.name)
    out.set("VOCALS", vocals.name)
    out.set("INSTRUMENTAL", instrumental.name)
    out.set("COVER", cover.name if cover.exists() else None)
    if notes_source == "auto":
        out.set("CREATOR", "UltraSinger (auto)")
    elif notes_source == "lyrics":
        out.set("CREATOR", "karaoke-prep (lyrics aligned)")
    # "keep": the original #CREATOR stays
    if not out.get("BPM") or not out.notes:
        raise ValueError("song has no BPM or no notes")
    ultrastar.save(out, tmp / f"{base}.txt")

    if folder.exists():
        log(f"replacing existing folder {folder.name}")
        shutil.rmtree(folder)
    shutil.move(str(tmp), str(folder))
    missing = [p.name for p in (original, vocals, instrumental) if not (folder / p.name).is_file()]
    if missing:  # e.g. a path over Windows' 260 characters: the song would be in the library but never play
        raise PipelineError(_("файлы песни не читаются (слишком длинный путь?): {files}", files=", ".join(missing)))
    log(f"song folder ready: {folder}")
    return Assembled(folder=folder, txt=folder / f"{base}.txt", base=base, artist=artist, title=title)
