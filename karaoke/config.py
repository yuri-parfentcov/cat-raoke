"""Settings: settings.toml overlaid on defaults; relative paths are resolved against the data folder (paths.py: the
project folder when run from the source, %LOCALAPPDATA%\\Cat RaOke when installed)."""
from __future__ import annotations

import copy
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import tomli_w

from . import paths
from .i18n import N_

ROOT = paths.ROOT            # the program folder
DATA_DIR = paths.DATA        # settings, database, work files, models (the same folder when run from the source)
SETTINGS_FILE = DATA_DIR / "settings.toml"

DEFAULTS: dict[str, Any] = {
    "paths": {
        "songs": "songs",
        "inbox": "inbox",
        "work": "work",
        "db": "data/karaoke.db",
        "models": "data/models",   # separation models; installed also the Whisper / alignment caches (paths.setup_env)
        "ultrasinger_dir": "tools/UltraSinger",
        "ultrasinger_python": "tools/UltraSinger/.venv/Scripts/python.exe",
    },
    "usdb": {"user": "", "password": ""},
    "pipeline": {
        "separation_model": "UVR-MDX-NET-Inst_HQ_4.onnx",
        "whisper_model": "small",
        "prefer_usdb": True,
        "guide_vocal_db": "off",
        "audio_format": "mp3",
        "audio_bitrate": "192k",
        "language": "",
        "use_lrclib": True,
        "normalize_lufs": "-14",  # loudness target for the source before separation; "off" disables
    },
    "server": {"host": "0.0.0.0", "port": 8080, "public_url": ""},
    "player": {"background": "video"},  # video | aurora | blobs | stars | cmus | none (browser karaoke page)
    "ui": {"language": "auto"},  # interface language: a pack code (karaoke/i18n/locales) or "auto" — the browser's
    "control": {"port": 8090},  # the tray app's local API http://127.0.0.1:<port>: shortcut → window, server restart
}

if paths.INSTALLED:   # the program folder is read-only: songs where music lives, the rest in the data folder
    _LIBRARY = paths.music_dir() / "Cat RaOke"
    DEFAULTS["paths"].update(songs=str(_LIBRARY / "Songs"), inbox=str(_LIBRARY / "Inbox"), db="karaoke.db",
                             models="models")

SEPARATION_MODELS = [  # the labels are translated where shown (web/app.py settings_page)
    ("UVR-MDX-NET-Inst_HQ_4.onnx", N_("MDX-Net Inst HQ 4 — быстро на CPU, хороший минус")),
    ("UVR-MDX-NET-Voc_FT.onnx", N_("MDX-Net Voc FT — быстро, упор на вокал")),
    ("htdemucs_ft.yaml", N_("Demucs htdemucs_ft — средняя скорость")),
    ("model_bs_roformer_ep_317_sdr_12.9755.ckpt", N_("BS-Roformer — лучшее качество, очень медленно на CPU")),
]
WHISPER_MODELS = ["tiny", "base", "small", "medium", "large-v3"]


def server_name_url(server: dict) -> str:
    """The address by name from [server] public_url ("karaoke.d", "http://karaoke.d", "karaoke.d:8080"):
    http://karaoke.d[:port] — the server's port is added unless the address has its own or is https (a proxy in front
    of the server); "" when no name is set."""
    url = str(server.get("public_url", "")).strip().rstrip("/")
    if not url:
        return ""
    if "://" not in url:
        url = "http://" + url
    try:
        parts = urlsplit(url)
        own_port = parts.port
    except ValueError:
        return url
    port = int(server.get("port") or 80)  # no port known: the name as it is
    if parts.scheme == "http" and own_port is None and port != 80 and parts.hostname:
        return f"http://{parts.hostname}:{port}"
    return url


def _merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


@dataclass
class Settings:
    raw: dict[str, Any] = field(default_factory=lambda: copy.deepcopy(DEFAULTS))

    # --- paths -------------------------------------------------------------
    def path(self, key: str) -> Path:
        p = Path(self.raw["paths"][key])
        return p if p.is_absolute() else DATA_DIR / p

    @property
    def songs_dir(self) -> Path:
        return self.path("songs")

    @property
    def inbox_dir(self) -> Path:
        return self.path("inbox")

    @property
    def work_dir(self) -> Path:
        return self.path("work")

    @property
    def db_path(self) -> Path:
        return self.path("db")

    @property
    def models_dir(self) -> Path:
        return self.path("models")

    # installed, UltraSinger comes with the program, whose folder changes with every update: never from the settings
    @property
    def ultrasinger_dir(self) -> Path:
        return paths.BUNDLED_ULTRASINGER if paths.INSTALLED else ROOT / self.raw["paths"]["ultrasinger_dir"]

    @property
    def ultrasinger_python(self) -> Path:
        return paths.BUNDLED_US_PYTHON if paths.INSTALLED else ROOT / self.raw["paths"]["ultrasinger_python"]

    # --- sections ------------------------------------------------------------
    @property
    def usdb(self) -> dict[str, Any]:
        return self.raw["usdb"]

    @property
    def pipeline(self) -> dict[str, Any]:
        return self.raw["pipeline"]

    @property
    def server(self) -> dict[str, Any]:
        return self.raw["server"]

    @property
    def player(self) -> dict[str, Any]:
        return self.raw.setdefault("player", {"background": "video"})

    @property
    def ui(self) -> dict[str, Any]:
        return self.raw.setdefault("ui", {"language": "auto"})

    @property
    def control(self) -> dict[str, Any]:
        return self.raw.setdefault("control", {"port": 8090})

    def public_base(self, fallback_host: str) -> str:
        """Base URL guests use: the name (server_name_url: http://karaoke.d[:port]) or http://<fallback_host>[:port]."""
        url = server_name_url(self.server)
        if url:
            return url
        port = int(self.server.get("port", 8080))
        return f"http://{fallback_host}" + ("" if port == 80 else f":{port}")

    def ensure_dirs(self) -> None:
        for key in ("songs", "inbox", "work"):
            self.path(key).mkdir(parents=True, exist_ok=True)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)

    def save(self) -> None:
        SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
        with SETTINGS_FILE.open("wb") as f:
            tomli_w.dump(self.raw, f)


def load_settings() -> Settings:
    raw = copy.deepcopy(DEFAULTS)
    if SETTINGS_FILE.exists():
        with SETTINGS_FILE.open("rb") as f:
            raw = _merge(raw, tomllib.load(f))
    s = Settings(raw)
    s.ensure_dirs()
    paths.setup_env(s.models_dir)
    return s
