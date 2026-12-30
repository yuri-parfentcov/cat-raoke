"""Where Cat RaOke keeps its things.

From the source (a git checkout with `pip install -e`) everything lives in the project folder, as it always did:
settings.toml, data\\ (the database, models, the phone app), songs\\, inbox\\, work\\.

Installed (the package tools/build_store.py assembles; it leaves dist.json in the program folder), the program folder
is read-only and replaced by every update, so:
- settings, the database, work files and models go to the data folder, %LOCALAPPDATA%\\Cat RaOke;
- the songs and the inbox folder go to Music\\Cat RaOke: they outlive the program and are easy to find;
- ffmpeg, deno (yt-dlp's JavaScript for YouTube) and UltraSinger come with the program (tools\\ffmpeg, tools\\deno,
  tools\\UltraSinger with its runtime\\python.exe), and so do the default separation model and the phone app
  (data\\models, data\\app). Nothing executable is downloaded later (Store policy 10.2.2): only models, which are data.
CATRAOKE_HOME moves the data folder (tests, a portable copy)."""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent                 # the program folder
DIST_FILE = ROOT / "dist.json"                                 # written by tools/build_store.py
INSTALLED = DIST_FILE.is_file()

BUNDLED_FFMPEG = ROOT / "tools" / "ffmpeg"                     # ffmpeg.exe, ffprobe.exe
BUNDLED_DENO = ROOT / "tools" / "deno"                         # deno.exe
BUNDLED_ULTRASINGER = ROOT / "tools" / "UltraSinger"
BUNDLED_US_PYTHON = BUNDLED_ULTRASINGER / "runtime" / "python.exe"
BUNDLED_MODELS = ROOT / "data" / "models"                      # copied into the models folder on first use
BUNDLED_APP = ROOT / "data" / "app"                            # karaoke-mic.apk


def data_home() -> Path:
    env = os.environ.get("CATRAOKE_HOME")
    if env:
        return Path(env)
    if INSTALLED:
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "Cat RaOke"
    return ROOT


DATA = data_home()


def music_dir() -> Path:
    """The user's Music folder, wherever Windows keeps it (moved to another drive, OneDrive…)."""
    if sys.platform == "win32":
        try:
            import ctypes
            import uuid

            guid = (ctypes.c_byte * 16).from_buffer_copy(uuid.UUID("4BD8D571-6D19-48D3-BE97-422220080E43").bytes_le)
            out = ctypes.c_wchar_p()                                   # FOLDERID_Music ↑
            if ctypes.windll.shell32.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(out)) == 0:
                try:
                    return Path(out.value)
                finally:
                    ctypes.windll.ole32.CoTaskMemFree(out)
        except (OSError, AttributeError, ValueError):
            pass
    return Path.home() / "Music"


def setup_env(models: Path) -> None:
    """For this process and the ones it starts: yt-dlp, whisperx and audioread call ffmpeg by name, yt-dlp looks for
    deno — the bundled ones go first on PATH; installed, the Hugging Face and torch caches (Whisper, the alignment
    models) live in the models folder instead of the user's ~\\.cache, so they are listed in the settings and leave with
    the program, and numba (librosa) keeps its compiled cache in the data folder, not next to its read-only sources.
    From the source the caches stay where they are: other programs share them."""
    for tool, exe in ((BUNDLED_DENO, "deno.exe"), (BUNDLED_FFMPEG, "ffmpeg.exe")):
        if (tool / exe).is_file():
            parts = os.environ.get("PATH", "").split(os.pathsep)
            if str(tool) not in parts:
                os.environ["PATH"] = os.pathsep.join([str(tool), *parts])
    if INSTALLED:
        os.environ.setdefault("HF_HOME", str(models / "huggingface"))
        os.environ.setdefault("TORCH_HOME", str(models / "torch"))
        os.environ.setdefault("NUMBA_CACHE_DIR", str(DATA / "cache" / "numba"))


def ytdlp_remote_components() -> list[str]:
    """yt-dlp's YouTube challenge solver is JavaScript: from the source it may fetch a newer one from GitHub; installed
    it uses only the copy in the yt_dlp_ejs package (no downloaded code), updated with the program."""
    return [] if INSTALLED else ["ejs:github"]
