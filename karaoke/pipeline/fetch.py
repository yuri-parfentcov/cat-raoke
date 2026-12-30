"""Acquire source audio: YouTube via yt-dlp, or a local file. Produces a 44.1k WAV + metadata + cover."""
from __future__ import annotations

import os
import re
import shutil
import sys
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from .. import paths
from .common import (LogFn, PipelineError, extract_embedded_cover, probe_tags, split_artist_title, ssl_context,
                     square_cover, to_wav)
from .identify import split_video_title

YT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
YT_URL_RE = re.compile(r"(?:v=|youtu\.be/|shorts/|embed/)([A-Za-z0-9_-]{11})")
AUDIO_EXTS = {".mp3", ".flac", ".m4a", ".wav", ".ogg", ".opus", ".aac", ".wma", ".mp4", ".mkv", ".webm"}


@dataclass
class Acquired:
    wav: Path                     # decoded 44.1 kHz stereo source
    original: Path                # the downloaded / imported file
    artist: str = ""
    title: str = ""
    cover: Path | None = None
    duration: float = 0.0
    yt_id: str | None = None
    extra: dict = field(default_factory=dict)


def youtube_id(s: str) -> str | None:
    s = s.strip()
    if YT_ID_RE.match(s):
        return s
    m = YT_URL_RE.search(s)
    return m.group(1) if m else None


def _venv_scripts_on_path() -> dict[str, str]:
    """yt-dlp needs a JS runtime (deno) for YouTube; the pip `deno` package lives in the venv Scripts dir."""
    scripts = Path(sys.executable).parent
    return {"PATH": str(scripts) + os.pathsep + os.environ.get("PATH", "")}


def download_youtube(url_or_id: str, dest: Path, log: LogFn) -> Acquired:
    import yt_dlp

    vid = youtube_id(url_or_id)
    url = f"https://www.youtube.com/watch?v={vid}" if vid else url_or_id
    dest.mkdir(parents=True, exist_ok=True)
    os.environ.update(_venv_scripts_on_path())

    class _Logger:
        def debug(self, msg):
            if msg.startswith("[download]") and "%" in msg:
                return
            log(msg)

        def info(self, msg):
            if "thumbnail" in msg.lower() and ("does not exist" in msg or "Downloading video thumbnail" in msg):
                return
            log(msg)

        def warning(self, msg):
            log("WARN " + msg)

        def error(self, msg):
            log("ERROR " + msg)

    opts = {
        "format": "bestaudio/best",
        "outtmpl": str(dest / "source.%(ext)s"),
        "noplaylist": True,
        "writethumbnail": True,
        "postprocessors": [{"key": "FFmpegThumbnailsConvertor", "format": "jpg", "when": "before_dl"}],
        "logger": _Logger(),
        "quiet": True,
        "no_warnings": False,
        "retries": 3,
        "remote_components": paths.ytdlp_remote_components(),
    }
    log(f"yt-dlp: {url}")
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
    if info is None:
        raise PipelineError("yt-dlp returned no info")
    original = next((p for p in dest.glob("source.*") if p.suffix not in {".jpg", ".webp", ".png", ".wav"}), None)
    if original is None:
        raise PipelineError("yt-dlp download not found")
    wav = to_wav(original, dest / "source.wav", log)

    uploader = (info.get("artist") or info.get("creator") or info.get("uploader") or "").split(",")[0].strip()
    if info.get("track"):  # YouTube Music metadata: the real names
        artist, title = uploader, str(info["track"]).strip()
    else:  # a video title: "Artist - Title", 'Artist "Title"', years, "из х/ф …" (prepare() asks the catalogue)
        artist, title = split_video_title(uploader, info.get("title") or "")

    cover = None
    thumb = dest / "source.jpg"
    if thumb.exists():
        cover = square_cover(thumb, dest / "cover.jpg", log)
    _, duration = probe_tags(wav)
    return Acquired(wav=wav, original=original, artist=artist, title=title, cover=cover,
                    duration=duration, yt_id=info.get("id"),
                    extra={"webpage_url": info.get("webpage_url"), "video_title": info.get("title") or "",
                           "channel": info.get("uploader") or "", "track": bool(info.get("track"))})


def import_local(path: Path, dest: Path, log: LogFn) -> Acquired:
    path = Path(path)
    if not path.exists():
        raise PipelineError(f"file not found: {path}")
    dest.mkdir(parents=True, exist_ok=True)
    suffix = path.suffix.lower()
    original = dest / (("original" if suffix == ".wav" else "source") + suffix)   # a .wav: not over source.wav
    shutil.copy2(path, original)
    log(f"imported {path.name}")
    tags, duration = probe_tags(original)
    artist = (tags.get("artist") or tags.get("album_artist") or "").strip()
    title = (tags.get("title") or "").strip()
    if not title:
        a, t = split_artist_title(path.stem)
        artist, title = artist or a, t
    wav = to_wav(original, dest / "source.wav", log)
    cover = extract_embedded_cover(original, dest / "cover.jpg", log)
    return Acquired(wav=wav, original=original, artist=artist, title=title, cover=cover, duration=duration,
                    extra={"tags": tags})


def download_file(url: str, dest: Path, log: LogFn, timeout: float = 30.0) -> Path | None:
    try:
        with httpx.Client(follow_redirects=True, timeout=timeout, verify=ssl_context(),
                          headers={"User-Agent": "Mozilla/5.0 karaoke-prep"}) as c:
            r = c.get(url)
            r.raise_for_status()
            dest.write_bytes(r.content)
            return dest
    except Exception as e:  # noqa: BLE001
        log(f"WARN download failed {url}: {e}")
        return None
