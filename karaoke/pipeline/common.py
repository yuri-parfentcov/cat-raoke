"""Shared helpers: logging callback, subprocess streaming, ffmpeg/ffprobe wrappers."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path

from .. import paths

LogFn = Callable[[str], None]
ProgressFn = Callable[[str, int], None]  # (step, percent 0-100)


class PipelineError(RuntimeError):
    pass


_ssl: list = []


def ssl_context():
    """One TLS context for every HTTP client: building it (loading the CA bundle) takes ~2 s on this machine,
    and httpx builds a new one per client — 8 lyrics checks in the ✎ form would wait 16 s for nothing."""
    if not _ssl:
        import ssl

        import certifi

        _ssl.append(ssl.create_default_context(cafile=certifi.where()))
    return _ssl[0]


class Cancelled(PipelineError):
    pass


# Subprocesses started by run_cmd, keyed by thread name → the worker can kill the current one on cancel.
RUNNING_PROCS: dict[str, subprocess.Popen] = {}


def kill_running(thread_name: str) -> bool:
    proc = RUNNING_PROCS.get(thread_name)
    if proc is None or proc.poll() is not None:
        return False
    try:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
        else:
            proc.kill()
    except OSError:
        return False
    return True


def print_log(msg: str) -> None:
    try:
        print(msg, flush=True)
    except UnicodeEncodeError:
        enc = sys.stdout.encoding or "utf-8"
        print(msg.encode(enc, errors="replace").decode(enc), flush=True)


def ffmpeg_bin(name: str = "ffmpeg") -> str:
    """The ffmpeg that comes with the program (installed), else the one on PATH."""
    bundled = paths.BUNDLED_FFMPEG / f"{name}.exe"
    if bundled.is_file():
        return str(bundled)
    exe = shutil.which(name)
    if not exe:
        raise PipelineError(f"{name} not found in PATH")
    return exe


def run_cmd(cmd: list[str], log: LogFn, cwd: Path | None = None, env: dict | None = None,
            check: bool = True) -> int:
    """Run a command, streaming combined stdout/stderr lines to `log`."""
    log("$ " + " ".join(_quote(c) for c in cmd))
    full_env = os.environ.copy()
    if env:
        full_env.update(env)
    full_env.setdefault("PYTHONIOENCODING", "utf-8")
    full_env.setdefault("PYTHONUTF8", "1")
    full_env.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    proc = subprocess.Popen(
        cmd, cwd=str(cwd) if cwd else None, env=full_env,
        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
        text=True, encoding="utf-8", errors="replace", bufsize=0,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0,
    )
    assert proc.stdout is not None
    import threading

    RUNNING_PROCS[threading.current_thread().name] = proc
    buf = ""
    while True:
        chunk = proc.stdout.read(256)
        if not chunk:
            break
        buf += chunk
        while True:
            i = min((k for k in (buf.find("\n"), buf.find("\r")) if k >= 0), default=-1)
            if i < 0:
                break
            line, buf = buf[:i], buf[i + 1:]
            if line.strip():
                log(line)
    if buf.strip():
        log(buf)
    rc = proc.wait()
    RUNNING_PROCS.pop(threading.current_thread().name, None)
    if check and rc != 0:
        raise PipelineError(f"command failed with exit code {rc}: {cmd[0]}")
    return rc


PROGRESS_RE = re.compile(r"(\d{1,3})%\|")


def progress_percent(line: str) -> int | None:
    """Percent from a tqdm-style line ('72%|███  | 47/65 ...'), else None."""
    m = PROGRESS_RE.search(line)
    return int(m.group(1)) if m else None


def _quote(s: str) -> str:
    return f'"{s}"' if " " in s else s


def ffprobe(path: Path) -> dict:
    out = subprocess.run(
        [ffmpeg_bin("ffprobe"), "-v", "quiet", "-print_format", "json", "-show_format", "-show_streams", str(path)],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if out.returncode != 0:
        raise PipelineError(f"ffprobe failed for {path}")
    return json.loads(out.stdout or "{}")


def probe_tags(path: Path) -> tuple[dict[str, str], float]:
    """Return (lowercased tags, duration seconds)."""
    info = ffprobe(path)
    fmt = info.get("format", {})
    tags = {k.lower(): v for k, v in (fmt.get("tags") or {}).items()}
    for st in info.get("streams", []):
        for k, v in (st.get("tags") or {}).items():
            tags.setdefault(k.lower(), v)
    try:
        duration = float(fmt.get("duration") or 0)
    except ValueError:
        duration = 0.0
    return tags, duration


def to_wav(src: Path, dst: Path, log: LogFn, sample_rate: int = 44100) -> Path:
    """Decode any audio/video file to 44.1 kHz stereo PCM WAV."""
    run_cmd([ffmpeg_bin(), "-y", "-v", "error", "-i", str(src), "-vn", "-ac", "2", "-ar", str(sample_rate),
             "-c:a", "pcm_s16le", str(dst)], log)
    return dst


def encode_audio(src: Path, dst: Path, log: LogFn, bitrate: str = "192k") -> Path:
    """Encode to mp3/m4a based on dst suffix."""
    codec = {"mp3": ["-c:a", "libmp3lame", "-b:a", bitrate],
             "m4a": ["-c:a", "aac", "-b:a", bitrate],
             "ogg": ["-c:a", "libvorbis", "-b:a", bitrate]}[dst.suffix.lstrip(".").lower()]
    run_cmd([ffmpeg_bin(), "-y", "-v", "error", "-i", str(src), "-vn", *codec, str(dst)], log)
    return dst


def measure_loudness(path: Path) -> tuple[float, float] | None:
    """(integrated loudness LUFS, true peak dBTP) via ffmpeg loudnorm analysis, or None if it can't be measured."""
    out = subprocess.run(
        [ffmpeg_bin(), "-hide_banner", "-nostats", "-i", str(path), "-vn",
         "-af", "loudnorm=I=-14:TP=-1:print_format=json", "-f", "null", "-"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0,
    )
    m = re.search(r"\{[^{}]*\"input_i\"[^{}]*\}", out.stderr or "")
    if not m:
        return None
    try:
        data = json.loads(m.group(0))
        lufs, peak = float(data["input_i"]), float(data["input_tp"])
    except (ValueError, KeyError):
        return None
    return (lufs, peak) if lufs > -70 else None  # -inf / -70 = silence


def normalize_loudness(src: Path, dst: Path, target_lufs: float, log: LogFn, max_peak_db: float = -1.0) -> Path:
    """One linear gain towards `target_lufs`, capped so the true peak stays under `max_peak_db` (no compression,
    the dynamics are untouched). Very quiet sources otherwise confuse the separation model: MDX-Net then puts
    almost everything into the vocal stem. Returns `src` unchanged when the level is already about right."""
    measured = measure_loudness(src)
    if measured is None:
        log("loudness: could not measure, left as is")
        return src
    lufs, peak = measured
    gain = min(target_lufs - lufs, max_peak_db - peak)
    log(f"loudness: {lufs:.1f} LUFS, true peak {peak:.1f} dBTP → gain {gain:+.1f} dB (target {target_lufs:g} LUFS)")
    if abs(gain) < 1.0:
        return src
    run_cmd([ffmpeg_bin(), "-y", "-v", "error", "-i", str(src), "-vn", "-af", f"volume={gain:.2f}dB",
             "-c:a", "pcm_s16le", str(dst)], log)
    return dst


def mix_guide(instrumental: Path, vocals: Path, dst: Path, vocals_db: float, log: LogFn) -> Path:
    """Instrumental + vocals attenuated by `vocals_db` (negative) → WAV."""
    run_cmd([ffmpeg_bin(), "-y", "-v", "error", "-i", str(instrumental), "-i", str(vocals),
             "-filter_complex", f"[1:a]volume={vocals_db}dB[v];[0:a][v]amix=inputs=2:duration=first:normalize=0[out]",
             "-map", "[out]", "-c:a", "pcm_s16le", str(dst)], log)
    return dst


def extract_embedded_cover(src: Path, dst: Path, log: LogFn) -> Path | None:
    """Pull embedded artwork (mp3 APIC / flac picture / m4a covr) to a JPEG; None if absent."""
    rc = run_cmd([ffmpeg_bin(), "-y", "-v", "error", "-i", str(src), "-an", "-map", "0:v:0", "-frames:v", "1",
                  "-update", "1", "-q:v", "3", str(dst)], log, check=False)
    return dst if rc == 0 and dst.exists() and dst.stat().st_size > 0 else None


def square_cover(src: Path, dst: Path, log: LogFn, size: int = 600) -> Path:
    """Center-crop to square and resize (YouTube thumbnails are 16:9)."""
    run_cmd([ffmpeg_bin(), "-y", "-v", "error", "-i", str(src),
             "-vf", f"crop='min(iw,ih)':'min(iw,ih)',scale={size}:{size}", "-frames:v", "1", "-update", "1",
             "-q:v", "3", str(dst)], log)
    return dst


def split_artist_title(stem: str) -> tuple[str, str]:
    if " - " in stem:
        a, t = stem.split(" - ", 1)
        return a.strip(), t.strip()
    return "", stem.strip()
