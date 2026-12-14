"""Example songs: two freely licensed songs, ready to sing, from the project's GitHub release — so a new install can be
tried before it has prepared a song of its own. Each song folder carries its license (Creative Commons BY-NC /
BY-NC-SA): the songs are not under the project's MIT license."""
from __future__ import annotations

import shutil
import zipfile
from pathlib import Path, PurePosixPath

import httpx

from .i18n import _
from .pipeline.common import ssl_context

URL = "https://github.com/yuri-parfentcov/cat-raoke/releases/download/example-songs/example-songs.zip"
SONGS = ("Jonathan Coulton — Code Monkey", "Nine Inch Nails — Discipline")  # named on the button
SIZE_MB = 33
MAX_BYTES = 200 * 1024 * 1024   # the archive is ~32 MB; anything far bigger is not it
EXTS = {".txt", ".mp3", ".m4a", ".ogg", ".jpg", ".png", ".md"}   # a song's files + its LICENSE.md


class ExamplesError(Exception):
    """Shown to the user as is."""


def _members(zf: zipfile.ZipFile) -> dict[str, list[zipfile.ZipInfo]]:
    """The archive's song folders: only `<folder>/<file>` with a song's file types — nothing nested, no `..`,
    no drive letters, so nothing lands outside the songs folder."""
    out: dict[str, list[zipfile.ZipInfo]] = {}
    for info in zf.infolist():
        if info.is_dir():
            continue
        parts = PurePosixPath(info.filename).parts
        if len(parts) != 2 or any(p in (".", "..") or ":" in p or "\\" in p or p != p.strip() for p in parts):
            continue
        if PurePosixPath(parts[1]).suffix.lower() not in EXTS:
            continue
        out.setdefault(parts[0], []).append(info)
    return out


def download(url: str, dest: Path) -> None:
    try:
        with httpx.Client(follow_redirects=True, timeout=60, verify=ssl_context(),
                          headers={"User-Agent": "cat-raoke"}) as c, c.stream("GET", url) as r:
            r.raise_for_status()
            size = 0
            with dest.open("wb") as f:
                for chunk in r.iter_bytes(1 << 16):
                    size += len(chunk)
                    if size > MAX_BYTES:
                        raise ExamplesError(_("архив с примерами больше ожидаемого — скачивание прервано"))
                    f.write(chunk)
    except httpx.HTTPStatusError as e:   # its own text is two lines with a link to MDN: the code says enough
        raise ExamplesError(_("не удалось скачать песни-примеры: {error}",
                              error=f"HTTP {e.response.status_code}")) from e
    except httpx.HTTPError as e:         # no internet, a timeout
        raise ExamplesError(_("не удалось скачать песни-примеры: {error}", error=str(e) or type(e).__name__)) from e


def unpack(zpath: Path, songs_dir: Path, staging: Path) -> list[str]:
    """The archive's song folders into songs_dir (through staging: a folder appears whole or not at all).
    A folder that is already there is left as it is. Returns the names of the folders added."""
    try:
        zf = zipfile.ZipFile(zpath)
    except zipfile.BadZipFile as e:
        raise ExamplesError(_("скачанный архив с примерами повреждён")) from e
    added: list[str] = []
    with zf:
        for name, infos in sorted(_members(zf).items()):
            if (songs_dir / name).exists():
                continue
            staged = staging / name
            staged.mkdir(parents=True)
            for info in infos:
                with zf.open(info) as src, (staged / PurePosixPath(info.filename).name).open("wb") as dst:
                    shutil.copyfileobj(src, dst)
            shutil.move(str(staged), str(songs_dir / name))
            added.append(name)
    return added


def fetch(songs_dir: Path, work_dir: Path, url: str = URL) -> list[str]:
    """Download the archive and unpack its song folders into songs_dir. Returns the names of the folders added."""
    tmp = work_dir / "example-songs"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    try:
        download(url, tmp / "example-songs.zip")
        return unpack(tmp / "example-songs.zip", songs_dir, tmp / "out")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
