"""Vocal / instrumental separation via python-audio-separator (UVR models, CPU)."""
from __future__ import annotations

import contextlib
import logging
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

from .. import paths
from ..config import ROOT, load_settings
from .common import LogFn, PipelineError, run_cmd


def model_dir() -> Path:
    """The separation models' folder (Настройки → Модели). The models that come with the program are copied there
    first: audio-separator keeps its own files next to the models, so the folder has to be writable."""
    d = load_settings().models_dir
    d.mkdir(parents=True, exist_ok=True)
    if paths.BUNDLED_MODELS.is_dir() and paths.BUNDLED_MODELS.resolve() != d.resolve():
        for f in paths.BUNDLED_MODELS.iterdir():
            if f.is_file() and not (d / f.name).exists():
                part = d / (f.name + ".part")
                shutil.copyfile(f, part)
                part.replace(d / f.name)
    return d


@dataclass
class Stems:
    vocals: Path
    instrumental: Path


class _LogHandler(logging.Handler):
    def __init__(self, log: LogFn):
        super().__init__()
        self.log = log

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.log(record.getMessage())
        except Exception:  # noqa: BLE001
            pass


class _TqdmToLog:
    """File-like stderr replacement: forwards tqdm's \r-separated progress updates to `log`."""

    def __init__(self, log: LogFn, passthrough):
        self.log, self.passthrough, self.buf = log, passthrough, ""

    def write(self, s: str) -> int:
        self.buf += s
        while True:
            i = min((k for k in (self.buf.find("\n"), self.buf.find("\r")) if k >= 0), default=-1)
            if i < 0:
                break
            line, self.buf = self.buf[:i], self.buf[i + 1:]
            if line.strip():
                self.log(line)
        return len(s)

    def flush(self) -> None:
        if self.passthrough:
            self.passthrough.flush()

    def isatty(self) -> bool:
        return False


def _stamp(wav: Path, model: str) -> str:
    return f"{wav.name}:{wav.stat().st_size}:{model}"


def separate(wav: Path, out_dir: Path, model: str, log: LogFn, use_directml: bool = False) -> Stems:
    """Runs in a child process: torch / onnxruntime and the model take ~1 GB that a long-lived server process
    never gives back to Windows after the job (it grew to 1.5 GB). The child's memory is freed when it exits,
    and cancelling a job kills it like any other pipeline subprocess."""
    out_dir.mkdir(parents=True, exist_ok=True)
    marker = out_dir / "done.txt"
    cached = Stems(out_dir / "vocals.wav", out_dir / "instrumental.wav")
    if marker.exists() and marker.read_text() == _stamp(wav, model) and cached.vocals.exists()             and cached.instrumental.exists():
        log("separation: reusing stems from the previous attempt")
        return cached
    run_cmd([sys.executable, "-m", "karaoke.pipeline.separate", str(wav), str(out_dir), model,
             "1" if use_directml else "0"], log, cwd=ROOT)
    vocals = out_dir / "vocals.wav"
    instrumental = out_dir / "instrumental.wav"
    if not vocals.exists() or not instrumental.exists():
        # fall back to whatever names the model produced
        found = {p.name.lower(): p for p in out_dir.glob("*.wav")}
        vocals = next((p for n, p in found.items() if "vocal" in n and "instrumental" not in n), vocals)
        instrumental = next((p for n, p in found.items() if "instrumental" in n or "no_vocals" in n), instrumental)
    if not vocals.exists() or not instrumental.exists():
        raise PipelineError(f"separation produced no stems in {out_dir}")
    if vocals.name == "vocals.wav" and instrumental.name == "instrumental.wav":
        marker.write_text(_stamp(wav, model))
    return Stems(vocals=vocals, instrumental=instrumental)


def _separate_here(wav: Path, out_dir: Path, model: str, log: LogFn, use_directml: bool = False) -> None:
    """The actual separation (in the child process started by separate())."""
    from audio_separator.separator import Separator

    models = model_dir()
    log(f"separation: model={model} (first run downloads the model to {models})")
    sep = Separator(log_level=logging.INFO, model_file_dir=str(models), output_dir=str(out_dir),
                    output_format="WAV", use_directml=use_directml)
    sep.logger.handlers = [_LogHandler(log)]
    sep.logger.propagate = False
    sep.load_model(model_filename=model)
    with contextlib.redirect_stderr(_TqdmToLog(log, sys.stderr)):
        outputs = sep.separate(str(wav), custom_output_names={"Vocals": "vocals", "Instrumental": "instrumental"})
    log(f"separation outputs: {outputs}")


def download(model: str, log: LogFn) -> None:
    """Download a model ahead of the first song (Настройки → Модели → Скачать заранее), without loading it."""
    from audio_separator.separator import Separator

    models = model_dir()
    sep = Separator(log_level=logging.INFO, model_file_dir=str(models), output_dir=str(models))
    sep.logger.handlers = [_LogHandler(log)]
    sep.logger.propagate = False
    with contextlib.redirect_stderr(_TqdmToLog(log, sys.stderr)):
        sep.download_model_and_data(model)


if __name__ == "__main__":
    # python -m karaoke.pipeline.separate <wav> <out_dir> <model> <directml 0|1>  |  --download <model>
    from .common import print_log

    if sys.argv[1] == "--download":
        download(sys.argv[2], print_log)
    else:
        _separate_here(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], print_log, sys.argv[4] == "1")
