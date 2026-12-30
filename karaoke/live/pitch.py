"""Pitch of a singing voice from a phone's microphone stream (16 kHz mono).

`PitchTracker`: YIN (de Cheveigné & Kawahara), the same detector the warm-up page runs in the browser, here
vectorised over a batch of frames: 10 ms hop, 64 ms window, 65–1000 Hz.

`Voice`: which of those frames are the singer. The phone also hears the music from the speakers, and music has
pitch too. Once the sync knows where in the song the phone is, the server knows how loud the music alone is at
that moment (the song's own track); a frame is sung when it is louder than that, by the music's loudness at the
phone learnt on the fly. Before that: louder than the recent quiet level. A median over the last 5 sung frames
removes single-frame octave jumps."""
from __future__ import annotations

from collections import deque

import numpy as np

RATE = 16000
HOP = 160                 # 10 ms
WIN = 1024                # 64 ms: YIN window W = 512 plus lags up to 1000/65 Hz
W = 512
F_MIN, F_MAX = 65.0, 1000.0
THRESH = 0.35             # first dip of the normalised difference under this = the period (a phone, a room, a
                          # real voice: 0.15 drops half of the sung frames; the music is kept out by `Voice`)
GATE_DB = -55.0           # absolute silence (≈ the warm-up page's gate)


def hz_to_midi(f: np.ndarray | float) -> np.ndarray | float:
    return 69.0 + 12.0 * np.log2(np.asarray(f) / 440.0)


def yin(frames: np.ndarray, rate: int = RATE) -> tuple[np.ndarray, np.ndarray]:
    """frames (B, WIN) → (f0 in Hz or NaN, aperiodicity 0..1: the normalised difference at the chosen lag)."""
    frames = np.asarray(frames, np.float64)
    b, n = frames.shape
    t_min = int(rate / F_MAX)
    t_max = min(n - W - 1, int(np.ceil(rate / F_MIN)))
    nfft = 1 << int(np.ceil(np.log2(n + W)))
    fx = np.fft.rfft(frames, nfft)
    fw = np.fft.rfft(frames[:, :W], nfft)
    corr = np.fft.irfft(fx * np.conj(fw), nfft)[:, :t_max + 1]              # Σ_j x_j x_{j+τ}, j < W
    sq = np.concatenate((np.zeros((b, 1)), np.cumsum(frames ** 2, axis=1)), axis=1)
    taus = np.arange(t_max + 1)
    e0 = sq[:, W:W + 1]                                                      # Σ x_j², j < W
    et = sq[:, taus + W] - sq[:, taus]                                       # Σ x_{j+τ}², j < W
    d = np.maximum(e0 + et - 2 * corr, 0.0)
    run = np.cumsum(d[:, 1:], axis=1)
    cm = np.ones_like(d)
    cm[:, 1:] = d[:, 1:] * taus[1:] / np.maximum(run, 1e-20)
    f0 = np.full(b, np.nan)
    ap = np.ones(b)
    for i in range(b):
        row = cm[i]
        under = np.flatnonzero(row[t_min:t_max] < THRESH)
        if not len(under):
            continue
        t = t_min + int(under[0])
        while t + 1 < t_max and row[t + 1] < row[t]:                           # down to the bottom of that dip
            t += 1
        a, c0, c = row[t - 1], row[t], row[t + 1]
        den = a + c - 2 * c0
        shift = float(np.clip((a - c) / (2 * den), -1, 1)) if den else 0.0
        f0[i] = rate / (t + shift)
        ap[i] = c0
    return f0, ap


LOW_BAND = (70.0, 400.0)      # the low share: this band's energy …
ALL_BAND = (70.0, 4000.0)     # … in this one
FLUTTER = (15.0, 60.0)        # the roughness: the loudness flapping this many times a second (lips, a raspberry);
                              # under a voice's pitch (≥ 70 Hz), above the syllables (≤ 8 Hz)


def timbre_of(frames: np.ndarray, rate: int = RATE) -> tuple[np.ndarray, np.ndarray]:
    """frames (B, WIN), zero mean → (low, rough) per frame. low: the share of the sound's energy below 400 Hz (a
    raspberry or a wind gust in the microphone: most of it; a voice's vowels: about half; a hiss: none). rough: how
    deep the loudness flaps 15–60 times a second over the 64 ms (lips flapping: 1.5–3.5; speech, a held note: under 1).
    Checked on the narrations of the demo video (speech through a phone-like low cut) against made-up raspberries:
    loud + low ≥ 0.35 + (no pitch or rough ≥ 1.2) holds at most 0.2 s in speech, 0.8 s and more in a raspberry."""
    win = np.hanning(W)
    sp = np.abs(np.fft.rfft(frames[:, :W] * win, axis=1)) ** 2
    f = np.fft.rfftfreq(W, 1.0 / rate)
    band = sp[:, (f >= ALL_BAND[0]) & (f <= ALL_BAND[1])].sum(axis=1)
    low = sp[:, (f >= LOW_BAND[0]) & (f <= LOW_BAND[1])].sum(axis=1) / np.maximum(band, 1e-12)
    step = rate // 1000                                                      # a 1 kHz envelope of the 64 ms
    n = frames.shape[1] // step
    env = np.abs(frames[:, :n * step]).reshape(len(frames), n, step).mean(axis=2)
    env = (env[:, :-3] + env[:, 1:-2] + env[:, 2:-1] + env[:, 3:]) / 4       # 4 ms smoothing: no voice pitch left
    m = env.mean(axis=1)
    es = np.abs(np.fft.rfft((env - m[:, None]) * np.hanning(env.shape[1]), axis=1))
    fe = np.fft.rfftfreq(env.shape[1], 1.0 / 1000)
    sel = (fe >= FLUTTER[0]) & (fe <= FLUTTER[1])
    rough = np.sqrt((es[:, sel] ** 2).sum(axis=1)) / np.maximum(m * env.shape[1] / 4, 1e-9)
    return low, rough


class PitchTracker:
    """Feed contiguous 16 kHz audio; get one frame per 10 ms: (sample index of the frame centre, MIDI of whatever is
    pitched there or None, level dBFS). Whether it is the singer is `Voice`'s call.

    feed(…, timbre=True) also sets `timbre`: for each of those frames (low, rough) — what the air hockey's boost
    listens for (a raspberry blown into the phone), see `timbre_of`."""

    def __init__(self, rate: int = RATE) -> None:
        self.rate = rate
        self.buf = np.zeros(0, np.float32)
        self.start = 0                    # stream index of buf[0]
        self.next = 0                     # stream index of the next frame's first sample
        self.timbre: list[tuple[float, float]] = []

    def reset(self, at: int) -> None:
        self.buf = np.zeros(0, np.float32)
        self.start = self.next = at

    def feed(self, x: np.ndarray, at: int, timbre: bool = False) -> list[tuple[int, float | None, float]]:
        """x starts at stream index `at`. A gap (lost or skipped audio) restarts the frame grid there."""
        if at != self.start + len(self.buf):
            self.reset(at)
        self.buf = np.concatenate((self.buf, np.asarray(x, np.float32)))
        k = np.arange(self.next, self.start + len(self.buf) - WIN + 1, HOP)
        self.timbre = []
        if not len(k):
            return []
        idx = (k - self.start)[:, None] + np.arange(WIN)[None, :]
        frames = self.buf[idx].astype(np.float64)
        frames -= frames.mean(axis=1, keepdims=True)
        rms = np.sqrt(np.mean(frames[:, :W] ** 2, axis=1))
        db = 20 * np.log10(rms + 1e-9)
        if timbre:
            lo, rough = timbre_of(frames, self.rate)
            self.timbre = [(float(a), float(b)) for a, b in zip(lo, rough)]
        f0, ap = yin(frames, self.rate)
        out = [(int(k[i]) + W // 2, float(hz_to_midi(f0[i])) if np.isfinite(f0[i]) else None, float(db[i]))
               for i in range(len(k))]
        self.next = int(k[-1]) + HOP
        drop = self.next - self.start
        if drop > 0:
            self.buf = self.buf[drop:]
            self.start = self.next
        return out


class Voice:
    """Frame by frame (in order): is it the singer, and their smoothed pitch.

    `ref_db` is the level of the music alone at that moment (the song's track where the sync puts the frame), or
    None before the sync. The phone hears that music `gain` dB louder or quieter (distance, volume, the phone's mic):
    a low percentile of (level − ref) over the last seconds, i.e. the moments nobody sings. Sung = louder than the
    music alone would be, by a margin that grows with how much that difference wanders by itself (a reverberant
    room smears the music: 3 dB in a dry room, up to 9). The reference level is held with a decay, as a room holds
    the sound, so a gap in the music is not mistaken for a voice. Checked on a real song (its vocal stem as the
    singer, 6–18 dB over the music, dry and reverberant rooms): ~70 % of the sung notes' frames found, music alone
    taken for a voice in ≤ 2 % of frames."""

    GAIN_FRAMES = 1000        # 10 s of frames for the music's level at the phone …
    GAIN_PCT = 10             # … its low percentile: the frames without the singer
    GAIN_MIN = 100            # frames needed before it is trusted
    MARGIN_DB = (3.0, 9.0)    # sung = this much over the music alone: 3 dB + the spread (p35 − p5), within limits
    REF_DECAY_DB = 1.5        # per 10 ms frame (≈ 0.4 s reverberation)
    REF_MIN_DB = -60.0        # quieter music than this: no reference to compare with
    QUIET_FRAMES = 600        # without the reference: the recent quiet level …
    QUIET_PCT = 15
    QUIET_MARGIN_DB = 8.0     # … and this much above it
    SMOOTH = 5

    def __init__(self) -> None:
        self.dbs: deque[float] = deque(maxlen=self.QUIET_FRAMES)
        self.diffs: deque[float] = deque(maxlen=self.GAIN_FRAMES)
        self.quiet: float | None = None
        self.gain: float | None = None
        self.margin = self.MARGIN_DB[0]
        self.hold = -120.0
        self.n = 0
        self.recent: deque[float | None] = deque(maxlen=self.SMOOTH)

    def push(self, midi: float | None, db: float, ref_db: float | None = None) -> float | None:
        self.n += 1
        self.dbs.append(db)
        if ref_db is None:
            self.hold = -120.0
        else:
            self.hold = max(ref_db, self.hold - self.REF_DECAY_DB)
            if self.hold > self.REF_MIN_DB:
                self.diffs.append(db - self.hold)
        if self.quiet is None or self.n % 10 == 0:                   # percentiles ten times a second are plenty
            self.quiet = float(np.percentile(self.dbs, self.QUIET_PCT))
            self.gain = None
            if len(self.diffs) >= self.GAIN_MIN:
                p5, self.gain, p35 = (float(v) for v in np.percentile(self.diffs, [5, self.GAIN_PCT, 35]))
                self.margin = float(np.clip(self.MARGIN_DB[0] + (p35 - p5), *self.MARGIN_DB))
        if ref_db is not None and self.hold > self.REF_MIN_DB and self.gain is not None:
            sung = db > self.hold + self.gain + self.margin
        else:
            sung = db > self.quiet + self.QUIET_MARGIN_DB
        m = midi if sung and db > GATE_DB else None
        self.recent.append(m)
        if m is not None:
            v = sorted(x for x in self.recent if x is not None)
            if len(v) >= 3:
                m = v[len(v) // 2]
        return m
