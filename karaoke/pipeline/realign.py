"""«Заново по этому тексту»: new timing for a song's words from its own separated vocals — the editor's third mode.
The same alignment as a rebuild with pasted lyrics (notes_from_lyrics), without downloading or separating again:
a minute or two instead of the whole pipeline. The previous .txt is kept in the song's history (undo)."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .. import lyrics_edit, ultrastar
from ..config import Settings
from ..i18n import _
from .common import LogFn, PipelineError, to_wav
from .lyrics import parse_manual
from .transcribe import lang_code, notes_from_lyrics

# headers that count beats or depend on the old timing: dropped when the timing is made anew
BEAT_HEADERS = ("MEDLEYSTARTBEAT", "MEDLEYENDBEAT", "PREVIEWSTART", "START", "END")


@dataclass
class Realigned:
    note_count: int
    language: str
    fit: float | None
    heard: str
    repeats: list  # the same voice holding different lines: a repeat the lyric may lack (notes_from_lyrics)


def realign(folder: Path, base: str, artist: str, title: str, lyrics: str, language: str, work: Path,
            settings: Settings, log: LogFn, progress) -> Realigned:
    txt = folder / f"{base}.txt"
    if not txt.is_file():
        raise PipelineError(_("файл песни не найден"))
    song = ultrastar.load(txt)
    vocals = folder / (song.get("VOCALS") or f"{base} [VOC].mp3")
    if not vocals.is_file():
        raise PipelineError(_("у песни нет отдельной дорожки вокала — используйте «Переделать»"))
    lines = parse_manual(lyrics).lines
    if not lines:
        raise PipelineError(_("текст пустой"))
    work.mkdir(parents=True, exist_ok=True)
    progress("notes", 10)
    log(f"vocals: {vocals.name}; {len(lines)} lyric lines")
    wav = to_wav(vocals, work / "vocals.wav", log)
    progress("notes", 30)
    new, fit, heard, repeats = notes_from_lyrics(wav, lines, artist, title, work, settings, log,
                                        language=language or song.get("LANGUAGE"), check_fit=False)
    progress("assemble", 90)
    out = ultrastar.Song(headers=dict(song.headers), body=new.body)
    for key in BEAT_HEADERS:
        out.set(key, None)
    out.set("BPM", new.get("BPM"))
    out.set("GAP", new.get("GAP"))
    if lang_code(song.get("LANGUAGE")) != lang_code(new.get("LANGUAGE")):  # «Spanish» stays as written if still so
        out.set("LANGUAGE", new.get("LANGUAGE") or song.get("LANGUAGE") or None)
    out.set("CREATOR", "karaoke-prep (lyrics aligned)")
    lyrics_edit.save(txt, out, "realign")
    log(f"saved {txt.name}: {len(out.notes)} notes (the previous version is in {lyrics_edit.HISTORY_DIR})")
    return Realigned(note_count=len(out.notes), language=out.get("LANGUAGE"), fit=fit, heard=heard, repeats=repeats)
