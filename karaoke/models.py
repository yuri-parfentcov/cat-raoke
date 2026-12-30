"""The models the processing downloads (Настройки → Модели): which are on disk and how big, delete one, download the
usual ones ahead of the first song.

- separation (audio-separator): files in the models folder (settings: paths.models), a model with its config / parts;
- Whisper (faster-whisper, run with UltraSinger's Python): the Hugging Face cache, models--Systran--faster-whisper-<size>;
- alignment, one model per language (whisperx): the Hugging Face cache (models--*--wav2vec2-*) and torch's
  hub/checkpoints (wav2vec2_*.pt / .pth: English, French, German, Spanish, Italian).
Installed, both caches are in the models folder (paths.setup_env). From the source they are the user's ~\\.cache,
shared with other programs: only these patterns are listed and deleted there, nothing else in them is touched."""
from __future__ import annotations

import os
import re
import shutil
import sys
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path

from . import paths
from .config import ROOT, SEPARATION_MODELS, Settings
from .i18n import N_, _

MODEL_FILES = (".onnx", ".ckpt", ".pth")          # one per separation model; .yaml / .th are configs and parts
KINDS = {"separation": N_("Разделение голоса"), "whisper": N_("Распознавание слов (Whisper)"),
         "align": N_("Выравнивание текста по голосу — своя модель для каждого языка")}   # translated where shown
HELPER = Path(__file__).with_name("pipeline") / "model_download_helper.py"


@dataclass
class Model:
    kind: str               # separation | whisper | align
    name: str               # the file (separation) or the Hugging Face repo / torch checkpoint
    label: str
    files: list[Path]       # what is deleted
    size: int
    in_use: bool = False
    bundled: bool = False   # comes with the program, not copied into the models folder yet: nothing to delete

    @property
    def key(self) -> str:
        return f"{self.kind}:{self.name}"


def hf_hub() -> Path:
    if os.environ.get("HF_HUB_CACHE"):
        return Path(os.environ["HF_HUB_CACHE"])
    return Path(os.environ.get("HF_HOME") or Path.home() / ".cache" / "huggingface") / "hub"


def torch_checkpoints() -> Path:
    return Path(os.environ.get("TORCH_HOME") or Path.home() / ".cache" / "torch") / "hub" / "checkpoints"


def size_of(path: Path) -> int:
    """Bytes in a file or a folder (symlinks not followed: the Hugging Face cache links snapshots to its blobs)."""
    try:
        if path.is_symlink():
            return 0
        if path.is_file():
            return path.stat().st_size
        total = 0
        for root, _dirs, names in os.walk(path):
            for n in names:
                f = Path(root) / n
                if not f.is_symlink():
                    total += f.stat().st_size
        return total
    except OSError:
        return 0


def _separation(settings: Settings) -> list[Model]:
    d = settings.models_dir
    files = [f for f in d.iterdir() if f.is_file()] if d.is_dir() else []
    labels = dict(SEPARATION_MODELS)
    current = settings.pipeline.get("separation_model", "")
    out = []
    for f in files:
        parts = [f]
        if f.suffix.lower() in MODEL_FILES:
            parts += [g for g in files if g.suffix.lower() == ".yaml" and g.stem == f.stem]   # a roformer's config
        elif f.suffix.lower() == ".yaml" and not any(g.stem == f.stem and g.suffix.lower() in MODEL_FILES
                                                     for g in files):
            # Demucs: the yaml names its parts by their signatures (f7e0c4bc…) — the .th files that start with them
            try:
                sigs = set(re.findall(r"\b[0-9a-f]{8}\b", f.read_text(encoding="utf-8", errors="replace")))
            except OSError:
                sigs = set()
            parts += [g for g in files if g.suffix.lower() == ".th" and g.name[:8] in sigs]
        else:
            continue
        out.append(Model("separation", f.name, labels.get(f.name, f.name), parts, sum(size_of(p) for p in parts),
                         f.name == current))
    have = {m.name for m in out}
    bundle = paths.BUNDLED_MODELS
    if paths.INSTALLED and bundle.is_dir() and bundle.resolve() != d.resolve():   # the program's own: copied at first use
        for f in bundle.iterdir():
            if f.is_file() and f.suffix.lower() in MODEL_FILES and f.name not in have:
                out.append(Model("separation", f.name, labels.get(f.name, f.name), [], size_of(f), f.name == current,
                                 bundled=True))
    return sorted(out, key=lambda m: (not m.in_use, m.name.lower()))


def _hf_repo(folder: Path) -> str:
    """models--Systran--faster-whisper-small → Systran/faster-whisper-small"""
    return folder.name.removeprefix("models--").replace("--", "/")


def _whisper(settings: Settings) -> list[Model]:
    hub, out = hf_hub(), []
    size_now = str(settings.pipeline.get("whisper_model", "small"))
    for f in sorted(hub.glob("models--*--faster-whisper-*")) if hub.is_dir() else []:
        repo = _hf_repo(f)
        size = repo.split("faster-whisper-", 1)[1]
        out.append(Model("whisper", repo, f"Whisper {size}", [f], size_of(f), size == size_now))
    return out


def _align() -> list[Model]:
    hub, ckpt, out = hf_hub(), torch_checkpoints(), []
    for f in sorted(hub.glob("models--*wav2vec2*")) if hub.is_dir() else []:
        repo = _hf_repo(f)
        out.append(Model("align", repo, repo, [f], size_of(f)))
    for f in sorted(ckpt.glob("wav2vec2_*.pt*")) if ckpt.is_dir() else []:
        out.append(Model("align", f.name, f.name, [f], size_of(f)))
    return out


def listing(settings: Settings) -> list[Model]:
    return _separation(settings) + _whisper(settings) + _align()


def delete(settings: Settings, key: str) -> Model | None:
    """Delete one listed model (looked up by its key: nothing outside the listing can be named)."""
    m = next((m for m in listing(settings) if m.key == key), None)
    if m is None or m.bundled:
        return None
    for p in m.files:
        if p.is_dir() and not p.is_symlink():
            shutil.rmtree(p, ignore_errors=True)
        else:
            p.unlink(missing_ok=True)
    return m


# --- download ahead ----------------------------------------------------------------------------

class Downloader:
    """One download at a time, in a background thread of the server: the separation model of the settings, the Whisper
    model and, given a language, its alignment model — each by the program that uses it (the separation in this
    environment, Whisper and alignment with UltraSinger's Python), into the caches it will look in."""

    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.thread: threading.Thread | None = None
        self.step = ""
        self.error = ""
        self.done_at = 0.0
        self.lines: deque[str] = deque(maxlen=200)

    @property
    def running(self) -> bool:
        return self.thread is not None and self.thread.is_alive()

    def start(self, settings: Settings, language: str = "") -> bool:
        with self.lock:
            if self.running:
                return False
            self.error, self.done_at = "", 0.0
            self.lines.clear()
            self.thread = threading.Thread(target=self._run, args=(settings, language.strip().lower()),
                                           name="models-download", daemon=True)
            self.thread.start()
            return True

    def _log(self, line: str) -> None:
        self.lines.append(line)

    def _run(self, settings: Settings, language: str) -> None:
        from .pipeline.common import run_cmd
        from .pipeline.transcribe import ultrasinger_available

        model = str(settings.pipeline.get("separation_model", ""))
        steps = [(N_("модель разделения голоса"), [sys.executable, "-m", "karaoke.pipeline.separate", "--download",
                                                    model], ROOT)]
        if ultrasinger_available(settings):
            py, cwd = str(settings.ultrasinger_python), settings.ultrasinger_dir
            steps.append((N_("Whisper"), [py, str(HELPER), "whisper", str(settings.pipeline.get("whisper_model",
                                                                                                  "small"))], cwd))
            if language:
                steps.append((N_("модель выравнивания"), [py, str(HELPER), "align", language], cwd))
        log_file = settings.work_dir / "models-download.log"
        try:
            with log_file.open("a", encoding="utf-8") as f:
                def log(line: str) -> None:
                    self._log(line)
                    f.write(line + "\n")
                    f.flush()

                for label, cmd, cwd in steps:
                    self.step = label
                    run_cmd(cmd, log, cwd=cwd)
        except Exception as e:  # noqa: BLE001 — shown in the settings
            self.error = str(e)
        finally:
            self.step = ""
            self.done_at = time.time()

    def last_line(self) -> str:
        return self.lines[-1] if self.lines else ""

    def step_label(self) -> str:
        return _(self.step) if self.step else ""


DOWNLOADER = Downloader()
