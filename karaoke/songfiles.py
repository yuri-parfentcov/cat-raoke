"""A library song on disk: registering folders found in the songs folder, renaming a song (folder, files,
#ARTIST / #TITLE in its .txt)."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from . import ultrastar
from .i18n import _

# headers that name a file next to the .txt
FILE_HEADERS = ("MP3", "AUDIO", "VOCALS", "INSTRUMENTAL", "COVER", "BACKGROUND", "VIDEO")


def register_new(db: Any, songs_dir: Path) -> int:
    """Add song folders that are on disk but not in the library (CLI-prepared, usdb_syncer, copied in by hand, the
    example songs). Returns how many were added."""
    known = {r["folder"] for r in db.q("SELECT folder FROM songs")}
    added = 0
    for folder in sorted(p for p in songs_dir.iterdir() if p.is_dir()):
        if str(folder) in known:
            continue
        txts = list(folder.glob("*.txt"))
        if not txts:
            continue
        try:
            song = ultrastar.load(txts[0])
        except Exception:  # noqa: BLE001
            continue
        if not song.notes:
            continue
        base = txts[0].stem
        cover = song.get("COVER")
        creator = song.get("CREATOR", "")
        db.upsert_song(
            artist=song.artist or "Unknown", title=song.title or base, folder=str(folder), base=base,
            notes_source="auto" if "UltraSinger" in creator else ("lyrics" if "lyrics aligned" in creator else "scan"),
            usdb_id=None, yt_id=None, source_kind="scan", source_ref=str(folder),
            duration=song.beat_to_ms(song.notes[-1].end) / 1000 if song.bpm else 0,
            note_count=len(song.notes), language=song.get("LANGUAGE"),
            has_cover=1 if cover and (folder / cover).exists() and cover == f"{base} [CO].jpg" else 0,
        )
        added += 1
    return added


class RenameError(Exception):
    """Shown to the user as is."""


def _long(p: Path) -> str:
    """Windows extended-length form: renames work even for a path over 260 characters (an old long-named song)."""
    s = os.path.abspath(p)
    return "\\\\?\\" + s if os.name == "nt" and not s.startswith("\\\\") else s


def _ours(name: str, base: str) -> bool:
    """`<base>.mp3`, `<base> [INSTR].mp3`, … — not a file that only happens to start with the same words."""
    rest = name[len(base):] if name.startswith(base) else None
    return rest is not None and (rest.startswith(".") or rest.startswith(" ["))


def clean_name(text: str) -> str:
    """One line, no runs of spaces (it goes into a #TITLE: header)."""
    return " ".join(text.split())


def rename_song(folder: Path, base: str, artist: str, title: str) -> tuple[Path, str]:
    """Give a song a new artist / title. The folder and files are renamed too: a redo builds the folder name
    from artist + title, and next to a folder with the old name it would make a second copy of the song.
    Returns (new folder, new base). On failure everything is put back and RenameError is raised."""
    artist, title = clean_name(artist), clean_name(title)
    if not artist or not title:
        raise RenameError(_("укажите и исполнителя, и название"))
    if not os.path.isfile(_long(folder / f"{base}.txt")):
        raise RenameError(_("файл песни не найден"))
    new_base = ultrastar.song_basename(artist, title)
    new_folder = folder.parent / new_base
    if new_folder != folder and os.path.exists(_long(new_folder)) \
            and not os.path.samefile(_long(new_folder), _long(folder)):
        raise RenameError(_("песня с таким названием уже есть: {name}", name=new_base))

    done: list[tuple[str, str]] = []

    def move(src: Path, dst: Path) -> None:
        os.rename(_long(src), _long(dst))
        done.append((_long(src), _long(dst)))

    try:
        if folder.name != new_base:  # a change of case only is a rename too (Windows ignores case)
            move(folder, new_folder)
        if new_base != base:
            for name in sorted(os.listdir(_long(new_folder))):
                if _ours(name, base):
                    move(new_folder / name, new_folder / (new_base + name[len(base):]))
        txt = new_folder / f"{new_base}.txt"
        song = ultrastar.load(txt)
        song.set("ARTIST", artist)
        song.set("TITLE", title)
        for key in FILE_HEADERS:
            val = song.get(key)
            if val and _ours(val, base):
                song.set(key, new_base + val[len(base):])
        ultrastar.save(song, txt)
    except Exception as e:
        for src, dst in reversed(done):
            try:
                os.rename(dst, src)
            except OSError:
                pass
        if isinstance(e, PermissionError):
            raise RenameError(_("файлы песни заняты — если она сейчас играет, закройте плеер и попробуйте ещё раз")) from e
        raise RenameError(_("не удалось переименовать: {error}", error=e)) from e
    return new_folder, new_base
