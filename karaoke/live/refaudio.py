"""The song's music as the phones hear it (for the fine sync): the original and the instrumental decoded once to
16 kHz mono and mixed in the stage's proportion. ~4 MB per minute per track; the last few songs stay in memory."""
from __future__ import annotations

import shutil
import subprocess
import sys
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Callable

import numpy as np

from ..i18n import _

RATE = 16000

# song id → {"original": Path, "instrumental": Path | None}
Resolver = Callable[[int], "dict[str, Path | None] | None"]


def decode(path: Path, rate: int = RATE) -> np.ndarray:
    exe = shutil.which("ffmpeg")
    if not exe:
        raise RuntimeError("ffmpeg not found")
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    out = subprocess.run([exe, "-v", "error", "-i", str(path), "-vn", "-ac", "1", "-ar", str(rate), "-f", "f32le", "-"],
                         capture_output=True, check=True, creationflags=flags).stdout
    return np.frombuffer(out, np.float32).copy()


class SongAudio:
    def __init__(self, original: np.ndarray, instrumental: np.ndarray | None) -> None:
        self.original = original
        self.instrumental = instrumental
        n = len(original) if instrumental is None else min(len(original), len(instrumental))
        self.length = n
        self._cache: tuple[float, np.ndarray] | None = None     # (mix, its mixdown): one tuple, safe across threads

    def ref(self, mix: float) -> np.ndarray:
        """What is heard: instrumental·(1 − mix) + original·mix (the original alone if there is no instrumental)."""
        if self.instrumental is None:
            return self.original
        mix = round(float(mix), 2)
        c = self._cache
        if c is None or c[0] != mix:
            c = (mix, (self.instrumental[:self.length] * (1 - mix) + self.original[:self.length] * mix).astype(np.float32))
            self._cache = c
        return c[1]

    def level_db(self, mix: float, t: float, n: int = 512, rate: int = RATE) -> float | None:
        """Level (dBFS) of what is heard over n samples centred on song second t; None outside the song."""
        y = self.ref(mix)
        a = int(round(t * rate)) - n // 2
        if a < 0 or a + n > len(y):
            return None
        seg = y[a:a + n]
        return float(10 * np.log10(float(np.dot(seg, seg)) / n + 1e-12))


class RefCache:
    """Decodes in the background when a song starts; `get()` is None until it is ready (or if it failed)."""

    KEEP = 3

    def __init__(self, resolve: Resolver) -> None:
        self.resolve = resolve
        self.lock = threading.Lock()
        self.songs: OrderedDict[int, SongAudio | None] = OrderedDict()
        self.loading: set[int] = set()
        self.errors: dict[int, tuple[str, float]] = {}

    def want(self, song: int) -> None:
        with self.lock:
            if song in self.songs:
                self.songs.move_to_end(song)
                return
            if song in self.loading:
                return
            failed = self.errors.get(song)
            if failed and time.monotonic() - failed[1] < 30:
                return
            self.loading.add(song)
        threading.Thread(target=self._load, args=(song,), name=f"live-ref-{song}", daemon=True).start()

    def get(self, song: int) -> SongAudio | None:
        with self.lock:
            return self.songs.get(song)

    def _load(self, song: int) -> None:
        audio, err = None, ""
        try:
            paths = self.resolve(song)
            if not paths or not paths.get("original"):
                err = _("нет звука песни")
            else:
                orig = decode(paths["original"])
                inst = decode(paths["instrumental"]) if paths.get("instrumental") else None
                audio = SongAudio(orig, inst)
        except Exception as e:  # noqa: BLE001
            err = str(e)
        with self.lock:
            self.loading.discard(song)
            if audio is None:
                self.errors[song] = (err, time.monotonic())     # tried again after a while, not on every report
                return
            self.errors.pop(song, None)
            self.songs[song] = audio
            while len(self.songs) > self.KEEP:
                self.songs.popitem(last=False)
