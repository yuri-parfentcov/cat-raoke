"""The turkey race's sounds (static/turkeys.js): real turkeys, cut from free recordings.

    .venv/Scripts/python.exe branding/make_turkeys_sounds.py

The recordings (public domain and CC0, see branding/turkeys/sounds/SOURCES.md) are fetched once into
branding/turkeys/sounds/. Each call is cut out, its silence trimmed, the rumble below 120 Hz removed, faded at both ends
and brought to one loudness, then written to karaoke/web/static/turkeys/snd/ as mp3: gobble_0 … gobble_7 (the
"gobble-gobble" of a confused flock), bump_0 … bump_2 (a gobble's first "gl-": startled against a bale), cluck_0 (a
hen's soft cluck: wandering off to peck).
Needs ffmpeg on PATH."""
from __future__ import annotations

import subprocess
import urllib.request
from pathlib import Path

import numpy as np
from scipy.signal import butter, sosfilt

HERE = Path(__file__).resolve().parent
SRC = HERE / "turkeys" / "sounds"
OUT = HERE.parent / "karaoke" / "web" / "static" / "turkeys" / "snd"
SR = 44100
RMS_DB = -17.0      # the loudness of a call's loud part
PEAK_DB = -1.0      # and no sample above this

# file in branding/turkeys/sounds, where it comes from
FILES = {
    "Gobbler.ogg": "https://upload.wikimedia.org/wikipedia/commons/1/11/Gobbler.ogg",
    "fs_874270.mp3": "https://cdn.freesound.org/previews/874/874270_15895934-hq.mp3",
    "fs_233123.mp3": "https://cdn.freesound.org/previews/233/233123_4056007-hq.mp3",
    "fs_233126.mp3": "https://cdn.freesound.org/previews/233/233126_4056007-hq.mp3",
    "fs_233120.mp3": "https://cdn.freesound.org/previews/233/233120_4056007-hq.mp3",
    "fs_233121.mp3": "https://cdn.freesound.org/previews/233/233121_4056007-hq.mp3",
    "fs_861244.mp3": "https://cdn.freesound.org/previews/861/861244_15895934-hq.mp3",
}
# the calls: name → (file, from s, to s)
CALLS = {
    "gobble_0": ("Gobbler.ogg", 0.0, 1.05),
    "gobble_1": ("Gobbler.ogg", 4.2, 5.3),
    "gobble_2": ("Gobbler.ogg", 8.6, 9.7),
    "gobble_3": ("fs_874270.mp3", 0.0, 1.36),
    "gobble_4": ("fs_233123.mp3", 0.0, 1.03),
    "gobble_5": ("fs_233126.mp3", 0.0, 0.99),
    "gobble_6": ("fs_233120.mp3", 0.0, 0.95),
    "gobble_7": ("fs_233121.mp3", 0.0, 0.91),
    "bump_0": ("fs_233123.mp3", 0.0, 0.2),
    "bump_1": ("Gobbler.ogg", 4.3, 4.55),
    "bump_2": ("fs_874270.mp3", 0.1, 0.33),
    "cluck_0": ("fs_861244.mp3", 0.0, 0.5),
}


def fetch(name: str) -> Path:
    path = SRC / name
    if not path.exists():
        SRC.mkdir(parents=True, exist_ok=True)
        req = urllib.request.Request(FILES[name], headers={"User-Agent": "Mozilla/5.0 (cat-raoke asset script)"})
        path.write_bytes(urllib.request.urlopen(req, timeout=60).read())
    return path


def load(path: Path) -> np.ndarray:
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
                         check=True, capture_output=True).stdout
    return np.frombuffer(raw, dtype=np.float32).astype(np.float64)


def db(x: np.ndarray) -> float:
    return 20 * np.log10(max(float(np.sqrt(np.mean(x ** 2))), 1e-9))


def shape(x: np.ndarray) -> np.ndarray:
    x = sosfilt(butter(2, 120, "highpass", fs=SR, output="sos"), x)
    hop = SR // 100                 # trim: 10 ms windows under the loudest by 30 dB before it, by 40 dB after it
    env = np.array([db(x[i:i + hop]) for i in range(0, len(x) - hop, hop)])
    first, last = np.nonzero(env > env.max() - 30)[0][0], np.nonzero(env > env.max() - 40)[0][-1]
    a, b = max(0, first * hop - SR * 15 // 1000), min(len(x), (last + 1) * hop + SR * 60 // 1000)
    x = x[a:b].copy()
    fi, fo = SR * 5 // 1000, min(SR * 50 // 1000, len(x) // 4)
    x[:fi] *= np.linspace(0, 1, fi)
    x[-fo:] *= np.linspace(1, 0, fo) ** 2
    loud = np.concatenate([x[i:i + hop] for i in range(0, len(x) - hop, hop) if db(x[i:i + hop]) > env.max() - 20])
    x *= 10 ** ((RMS_DB - db(loud)) / 20)
    peak = np.abs(x).max()
    if peak > 10 ** (PEAK_DB / 20):
        x *= 10 ** (PEAK_DB / 20) / peak
    return x


def save(x: np.ndarray, path: Path) -> None:
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "-",
                    "-c:a", "libmp3lame", "-b:a", "96k", str(path)], input=x.astype(np.float32).tobytes(), check=True)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    cache: dict[str, np.ndarray] = {}
    for name, (src, t0, t1) in CALLS.items():
        if src not in cache:
            cache[src] = load(fetch(src))
        x = shape(cache[src][int(t0 * SR):int(t1 * SR)])
        save(x, OUT / f"{name}.mp3")
        print(f"{name}: {len(x) / SR:.2f} s")


if __name__ == "__main__":
    main()
