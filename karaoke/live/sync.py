"""Where in the song is the phone? Three layers, coarse to fine.

1. `Playback` — the stage (the browser player) reports song position, play/pause/seek, the vocal mix and its output
   latency; that gives the song time *heard* at any server time (coarse: the TV / Bluetooth speakers may add more
   than the browser admits).
2. `PhoneClock` — the phone answers pings with the index of the sample it is capturing right now; the pongs with the
   shortest round trip map stream index → server time.
3. `SyncTracker` — the phone hears the music: its audio is correlated (GCC-PHAT) with the very music the stage
   plays, around where layers 1+2 put it. The difference ("residual") is every delay nobody reported — speakers,
   the TV, Wi-Fi, the phone's buffers — and is tracked continuously; the phone's clock drift ends up in it too.

Song time of a phone sample k = prior(k) + residual."""
from __future__ import annotations

import threading
import time
from collections import deque
from dataclasses import dataclass

import numpy as np

RATE = 16000


# --- 1. the stage's playback ---------------------------------------------------------------------------------------

@dataclass
class Report:
    t: float          # server time it arrived
    song: int
    pos: float        # song seconds at that moment (the browser's clock)
    playing: bool
    mix: float        # share of the original (with vocals) in what is heard
    out_lat: float    # the browser's own idea of its output latency, s


class Playback:
    """Song time heard at a given server time, from the stage's reports (kept for a minute: phone audio is processed
    a little after it was captured, possibly across a seek)."""

    KEEP = 60.0

    def __init__(self) -> None:
        self.reports: deque[Report] = deque()
        self.lock = threading.Lock()          # the stage's socket writes, the phones' threads read

    def report(self, song: int, pos: float, playing: bool, mix: float = 0.0, out_lat: float = 0.0,
               t: float | None = None) -> None:
        t = time.monotonic() if t is None else t
        with self.lock:
            self.reports.append(Report(t, int(song), float(pos), bool(playing), float(mix),
                                       min(1.0, max(0.0, float(out_lat)))))
            while len(self.reports) > 1 and self.reports[1].t < t - self.KEEP:
                self.reports.popleft()

    def latest(self) -> Report | None:
        with self.lock:
            return self.reports[-1] if self.reports else None

    def at(self, t: float) -> tuple[Report, float] | None:
        """(the report in force, heard song time) at server time t; None when nothing was playing then."""
        rep = None
        with self.lock:
            for r in reversed(self.reports):
                if r.t <= t:
                    rep = r
                    break
        if rep is None or not rep.playing:
            return None
        return rep, rep.pos + (t - rep.t) - rep.out_lat


# --- 2. the phone's clock --------------------------------------------------------------------------------------------

class PhoneClock:
    """Stream index → server time. Pongs: "the sample I am capturing now is k", bracketed by the ping's send and the
    pong's arrival; the best (shortest round trip) of the last 20 s give the offset. Without pongs, the earliest
    arrival of audio frames is the fallback (it includes the phone's buffering)."""

    WINDOW = 20.0

    def __init__(self, rate: int = RATE) -> None:
        self.rate = rate
        self.pongs: deque[tuple[float, float, float]] = deque()    # (t_mid, rtt, t_mid − k/rate)
        self.arrivals: deque[tuple[float, float]] = deque()        # (t_arrival, t_arrival − k_end/rate)

    def pong(self, k_now: float, t_send: float, t_recv: float) -> None:
        mid = 0.5 * (t_send + t_recv)
        self.pongs.append((t_recv, t_recv - t_send, mid - k_now / self.rate))
        while self.pongs and self.pongs[0][0] < t_recv - self.WINDOW:
            self.pongs.popleft()

    def arrival(self, k_end: int, t: float) -> None:
        self.arrivals.append((t, t - k_end / self.rate))
        while self.arrivals and self.arrivals[0][0] < t - self.WINDOW:
            self.arrivals.popleft()

    def offset(self) -> float | None:
        if self.pongs:
            best = min(p[1] for p in self.pongs)
            good = [p[2] for p in self.pongs if p[1] <= best + 0.005]
            return float(np.median(good))
        if self.arrivals:
            return min(a[1] for a in self.arrivals)
        return None

    def server_time(self, k: float) -> float | None:
        off = self.offset()
        return None if off is None else off + k / self.rate


# --- 3. fine sync from the music the phone hears -------------------------------------------------------------------

def gcc_phat(x: np.ndarray, y: np.ndarray, lo: float = 150.0, hi: float = 4000.0,
             rate: int = RATE) -> tuple[float, float]:
    """Where x sits inside y (y is longer): lag in samples (sub-sample) and the peak's clarity (peak / median of the
    correlation over the search range). Only the band lo..hi counts (no rumble, no hiss)."""
    n = len(y) + len(x)
    nfft = 1 << int(np.ceil(np.log2(n)))
    g = np.fft.rfft(y, nfft) * np.conj(np.fft.rfft(x, nfft))
    f = np.fft.rfftfreq(nfft, 1 / rate)
    g = np.where((f >= lo) & (f <= hi), g / (np.abs(g) + 1e-12), 0)
    cc = np.fft.irfft(g, nfft)[:len(y) - len(x) + 1]
    a = np.abs(cc)
    k = int(a.argmax())
    q = float(a[k] / (np.median(a) + 1e-12))
    if 0 < k < len(a) - 1:
        p, c, nx = a[k - 1], a[k], a[k + 1]
        den = p + nx - 2 * c
        k = k + (float(np.clip((p - nx) / (2 * den), -0.5, 0.5)) if den else 0.0)
    return float(k), q


@dataclass
class Measure:
    t: float           # server time of the measurement
    residual: float    # s
    q: float
    ok: bool


class SyncTracker:
    """Keeps the residual (heard song time − prior). `measure()` is called every second or two with the last few
    seconds of the phone's audio."""

    WINDOW_S = 3.0
    SEARCH_WIDE = 1.0      # s around the prior until locked (Bluetooth speakers alone can add 0.3 s)
    SEARCH_LOCKED = 0.08   # s around prior + residual once locked
    Q_MIN = 12.0           # peak / median of the correlation: below this the music was not heard clearly
    AGREE = 0.015          # s: measurements this close count as the same answer
    KEEP = 9               # median over this many recent good measurements
    MISSES = 8             # this many unclear measurements in a row while locked → search wide again

    def __init__(self) -> None:
        self.misses = 0
        self.residual: float | None = None
        self.good: deque[float] = deque(maxlen=self.KEEP)
        self.rebel: list[float] = []        # consistent answers far from the current one (the setup changed)
        self.locked = False
        self.last: Measure | None = None
        self.count = 0

    def reset(self) -> None:
        self.__init__()

    def measure(self, x: np.ndarray, prior_start: float, ref: np.ndarray, t: float | None = None,
                rate: int = RATE) -> Measure | None:
        """x: the phone's audio; prior_start: song time the prior gives for x[0]; ref: the song's music at `rate`
        (what the stage plays). Returns what was measured (or None if the reference does not cover the window)."""
        t = time.monotonic() if t is None else t
        search = self.SEARCH_LOCKED if self.locked else self.SEARCH_WIDE
        centre = prior_start + (self.residual if self.locked and self.residual is not None else 0.0)
        a = int(round((centre - search) * rate))
        b = a + len(x) + int(round(2 * search * rate))
        if a < 0 or b > len(ref):
            return None
        y = ref[a:b]
        if float(np.sqrt(np.mean(y ** 2))) < 1e-4:          # the song is silent there: nothing to hear
            return None
        lag, q = gcc_phat(np.asarray(x, np.float64), np.asarray(y, np.float64), rate=rate)
        heard = (a + lag) / rate
        r = heard - prior_start
        ok = q >= self.Q_MIN
        m = Measure(t, r, q, ok)
        self.last = m
        self.count += 1
        if ok:
            self.misses = 0
            self._accept(r)
        else:
            # the music is playing but not found near the lock: the delay may have jumped past the narrow window
            self.misses += 1
            if self.locked and self.misses >= self.MISSES:
                self.locked = False
                self.good.clear()
        return m

    def _accept(self, r: float) -> None:
        if self.residual is None or not self.locked:
            self.good.append(r)
            v = sorted(self.good)
            med = v[len(v) // 2]
            near = [g for g in self.good if abs(g - med) <= self.AGREE]
            if len(near) >= 3:
                self.locked = True
                self.residual = float(np.median(near))
                self.good = deque(near, maxlen=self.KEEP)
            return
        if abs(r - self.residual) <= 3 * self.AGREE:
            self.good.append(r)
            self.residual = float(np.median(self.good))
            self.rebel = []
            return
        # far from the lock: one stray peak is ignored; three that agree with each other mean the delay really
        # changed (another output, the TV's sound mode, a reconnect) — follow them
        self.rebel.append(r)
        self.rebel = [x for x in self.rebel if abs(x - r) <= self.AGREE]
        if len(self.rebel) >= 3:
            self.good = deque(self.rebel, maxlen=self.KEEP)
            self.residual = float(np.median(self.rebel))
            self.rebel = []
