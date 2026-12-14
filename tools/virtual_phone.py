"""A virtual phone (and stage) against a running server: checks the whole phones-as-microphones path for real.

The stage "plays" a song (reports positions like the browser player). The phone "hears" it `--delay` s late (speakers,
TV, air) at `--music-db`, with the song's own vocal track as the singer singing along to what is heard, its clock
running `--drift-ppm` fast; it streams 16 kHz PCM in 40 ms messages and answers pings like the app will.

At the end: what the server measured (residual ≈ −delay), and how well the pitch it sent lines up with the song's
notes — the hit rate over a range of time shifts should peak at 0 ms when the sync is right.

    python tools/virtual_phone.py --url http://127.0.0.1:8097 --song 12 --start 40 --seconds 45 --delay 0.25

With --follow there is no simulated stage: the phone follows a real player page (whatever song it plays, read from
/api/live) and sings along, so the page's pitch line and scores can be checked.

    python tools/virtual_phone.py --url http://127.0.0.1:8097 --follow --seconds 60 --name Аня
"""
from __future__ import annotations

import argparse
import asyncio
import json
import struct
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import numpy as np
import websockets

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from karaoke.live.refaudio import decode  # noqa: E402

RATE = 16000


def fetch(url: str) -> bytes:
    with urllib.request.urlopen(url, timeout=60) as r:
        return r.read()


def load_track(base: str, song: int, kind: str) -> np.ndarray:
    data = fetch(f"{base}/media/{song}/{kind}")
    with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as f:
        f.write(data)
        p = Path(f.name)
    try:
        return decode(p)
    finally:
        p.unlink(missing_ok=True)


def at(x: np.ndarray, s: np.ndarray) -> np.ndarray:
    """x sampled at song seconds s (linear interpolation; outside = 0)."""
    i = s * RATE
    i0 = np.floor(i).astype(np.int64)
    f = (i - i0).astype(np.float32)
    ok = (i0 >= 0) & (i0 + 1 < len(x))
    out = np.zeros(len(s), np.float32)
    out[ok] = x[i0[ok]] * (1 - f[ok]) + x[i0[ok] + 1] * f[ok]
    return out


class Follow:
    """The real stage's playback, polled from /api/live: song time at a wall time, and the song's tracks."""

    def __init__(self, base: str, mix: float) -> None:
        self.base, self.mix = base, mix
        self.song: int | None = None
        self.playing = False
        self.anchor = (0.0, 0.0)               # (song seconds, wall time)
        self.music: np.ndarray | None = None
        self.voc: np.ndarray | None = None
        self.loaded: int | None = None
        self.mrms = self.vrms = 1.0

    async def poll(self) -> None:
        while True:
            try:
                w0 = time.monotonic()
                st = json.loads(await asyncio.to_thread(fetch, f"{self.base}/api/live"))
                w1 = time.monotonic()
                pb = st.get("playback")
                if pb:
                    self.song, self.playing = pb["song"], pb["playing"]
                    self.anchor = (pb["pos"] + pb["age_s"], 0.5 * (w0 + w1))
                    if self.song != self.loaded:
                        print(f"stage plays song {self.song}: loading its tracks …", flush=True)
                        inst = await asyncio.to_thread(load_track, self.base, self.song, "instrumental")
                        orig = await asyncio.to_thread(load_track, self.base, self.song, "original")
                        self.voc = await asyncio.to_thread(load_track, self.base, self.song, "vocals")
                        n = min(len(inst), len(orig))
                        self.music = inst[:n] * (1 - self.mix) + orig[:n] * self.mix
                        self.mrms = float(np.sqrt(np.mean(self.music ** 2))) + 1e-9
                        self.vrms = float(np.sqrt(np.mean(self.voc[self.voc != 0] ** 2))) + 1e-9
                        self.loaded = self.song
            except Exception as e:  # noqa: BLE001
                print("poll:", e, flush=True)
            await asyncio.sleep(0.3)

    def song_time(self, wall: np.ndarray) -> np.ndarray | None:
        if not self.playing or self.loaded != self.song or self.music is None:
            return None
        return self.anchor[0] + (wall - self.anchor[1])


async def follow(a: argparse.Namespace) -> int:
    base = a.url.rstrip("/")
    ws_base = "ws" + base[4:]
    fl = Follow(base, a.mix)
    pt = asyncio.create_task(fl.poll())
    rng = np.random.default_rng(2)
    w0 = time.monotonic()
    ppm = a.drift_ppm * 1e-6

    def k_now() -> float:
        return (time.monotonic() - w0) * RATE * (1 + ppm)

    async with websockets.connect(f"{ws_base}/ws/phone", max_size=None) as ws:
        await ws.send(json.dumps({"type": "hello", "proto": 1, "id": f"virtual-{a.name}", "name": a.name, "rate": RATE}))
        print("server:", await ws.recv(), flush=True)

        async def pongs() -> None:
            async for raw in ws:
                if isinstance(raw, str):
                    m = json.loads(raw)
                    if m["type"] == "ping":
                        await asyncio.sleep(rng.uniform(0.001, 0.02))
                        await ws.send(json.dumps({"type": "pong", "s": m["s"], "k": k_now()}))
                    elif m["type"] == "status" and a.verbose:
                        print("phone status:", m, flush=True)
        qt = asyncio.create_task(pongs())
        k, chunk = int(k_now()), int(0.04 * RATE)
        try:
            behind = 0.0
            while time.monotonic() - w0 < a.seconds:
                behind = max(behind, (k_now() - k) / RATE)
                while k + chunk <= k_now() - 0.02 * RATE:
                    wall = w0 + np.arange(k, k + chunk) / (RATE * (1 + ppm))
                    x = 10 ** (a.noise_db / 20) * rng.standard_normal(chunk).astype(np.float32)
                    st = fl.song_time(wall)
                    if st is not None and fl.music is not None and fl.voc is not None:
                        heard = st - a.delay
                        x += (at(fl.music, heard) * (10 ** (a.music_db / 20) / fl.mrms)
                              + at(fl.voc, heard - a.sing_late) * (10 ** (a.voice_db / 20) / fl.vrms))
                    pcm = np.clip(x * 32767, -32768, 32767).astype("<i2").tobytes()
                    await asyncio.sleep(rng.uniform(0.0, 0.015))
                    await ws.send(struct.pack("<q", k) + pcm)
                    k += chunk
                await asyncio.sleep(0.01)
            st = json.loads(await asyncio.to_thread(fetch, f"{base}/api/live"))
            me = next((p for p in st["phones"] if p["name"] == a.name), None)
            print("phone on the server:", json.dumps(me, ensure_ascii=False), flush=True)
            print(f"the phone fell behind real time by up to {behind * 1000:.0f} ms", flush=True)
        finally:
            qt.cancel()
            pt.cancel()
    return 0


async def run(a: argparse.Namespace) -> int:
    base = a.url.rstrip("/")
    ws_base = "ws" + base[4:]
    print("loading the song's tracks …", flush=True)
    inst = load_track(base, a.song, "instrumental")
    orig = load_track(base, a.song, "original")
    voc = load_track(base, a.song, "vocals")
    notes = json.loads(fetch(f"{base}/songs/{a.song}/notes.json"))
    music = (inst * (1 - a.mix) + orig[:len(inst)] * a.mix)[:len(inst)]
    music_gain = 10 ** (a.music_db / 20) / (np.sqrt(np.mean(music ** 2)) + 1e-9)
    voice_gain = 10 ** (a.voice_db / 20) / (np.sqrt(np.mean(voc[voc != 0] ** 2)) + 1e-9)
    rng = np.random.default_rng(1)
    pitch: list[list] = []
    phones_seen: list = []
    status: dict = {}

    t0 = time.monotonic()                      # the stage starts the song at --start now
    w0 = t0 - 0.5                              # the phone started capturing a little before
    ppm = a.drift_ppm * 1e-6

    def song_time(wall: float) -> float:
        return a.start + (wall - t0)

    def k_now() -> float:
        return (time.monotonic() - w0) * RATE * (1 + ppm)

    async def stage() -> None:
        async with websockets.connect(f"{ws_base}/ws/stage", max_size=None) as ws:
            async def report() -> None:
                while True:
                    await ws.send(json.dumps({"type": "playback", "song": a.song, "pos": song_time(time.monotonic()),
                                              "playing": True, "mix": a.mix, "out_lat": 0.0}))
                    await asyncio.sleep(2.0)
            rt = asyncio.create_task(report())
            try:
                async for raw in ws:
                    m = json.loads(raw)
                    if m["type"] == "pitch":
                        pitch.extend([[m["synced"]] + f for f in m["f"]])
                    elif m["type"] == "phones":
                        phones_seen.append(m["list"])
            finally:
                rt.cancel()

    async def phone() -> None:
        async with websockets.connect(f"{ws_base}/ws/phone", max_size=None) as ws:
            await ws.send(json.dumps({"type": "hello", "proto": 1, "id": "virtual-phone", "name": "Виртуальный",
                                      "rate": RATE}))
            print("server:", await ws.recv(), flush=True)

            async def pongs() -> None:
                async for raw in ws:
                    if isinstance(raw, str):
                        m = json.loads(raw)
                        if m["type"] == "ping":
                            await asyncio.sleep(rng.uniform(0.001, 0.02))      # Wi-Fi, one way
                            await ws.send(json.dumps({"type": "pong", "s": m["s"], "k": k_now()}))
                        elif m["type"] == "status" and a.verbose:
                            print("phone status:", m, flush=True)
            pt = asyncio.create_task(pongs())
            k = int(k_now())
            chunk = int(0.04 * RATE)
            try:
                while time.monotonic() - t0 < a.seconds:
                    # send what has been "captured" up to now minus the phone's own buffer (20 ms)
                    while k + chunk <= k_now() - 0.02 * RATE:
                        idx = np.arange(k, k + chunk)
                        wall = w0 + idx / (RATE * (1 + ppm))
                        s_heard = song_time(wall) - a.delay
                        x = at(music, s_heard) * music_gain + at(voc, s_heard) * voice_gain
                        x += 10 ** (a.noise_db / 20) * rng.standard_normal(chunk).astype(np.float32)
                        pcm = np.clip(x * 32767, -32768, 32767).astype("<i2").tobytes()
                        await asyncio.sleep(rng.uniform(0.0, 0.015))                 # Wi-Fi jitter
                        await ws.send(struct.pack("<q", k) + pcm)
                        k += chunk
                    await asyncio.sleep(0.01)
                status.update(json.loads(await asyncio.to_thread(fetch, f"{base}/api/live")))   # before hanging up
            finally:
                pt.cancel()

    st = asyncio.create_task(stage())
    await asyncio.sleep(0.3)
    await phone()
    await asyncio.sleep(0.5)
    st.cancel()

    ph = next((p for p in status["phones"] if p["name"] == "Виртуальный"), None)
    print("\nserver status:", json.dumps(status, ensure_ascii=False))
    print(f"\nframes received: {len(pitch)}, synced: {sum(1 for p in pitch if p[0])}")
    if ph:
        print(f"residual {ph['residual_ms']} ms (expected ≈ {-a.delay * 1000:.0f}), last q {ph['last_q']}, "
              f"measures {ph['measures']}")
    # line up with the notes: hit rate (same note name ±1 semitone) over a range of shifts
    nts = [(n["start"] / 1000, n["end"] / 1000, n["pitch"]) for ln in notes["lines"] for n in ln["notes"]
           if n["kind"] != "F"]
    synced = np.array([[p[1], p[2]] for p in pitch if p[0] and p[2] is not None], float)
    if not len(synced) or not nts:
        print("nothing to compare")
        return 1
    starts = np.array([n[0] for n in nts])
    ends = np.array([n[1] for n in nts])
    pitches = np.array([n[2] for n in nts], float)

    def hit_rate(shift: float) -> tuple[float, int]:
        t = synced[:, 0] + shift
        j = np.searchsorted(starts, t, side="right") - 1
        ok = (j >= 0) & (t < ends[np.clip(j, 0, None)])
        if not ok.any():
            return 0.0, 0
        d = (synced[ok, 1] - pitches[j[ok]]) % 12
        d = np.minimum(d, 12 - d)
        return float(np.mean(d <= 1.0)), int(ok.sum())

    shifts = np.arange(-0.4, 0.401, 0.02)
    rates = [hit_rate(s) for s in shifts]
    best = shifts[int(np.argmax([r[0] for r in rates]))]
    print(f"hit rate at 0 ms: {hit_rate(0.0)[0]:.2f} over {hit_rate(0.0)[1]} frames; best shift {best * 1000:+.0f} ms "
          f"({max(r[0] for r in rates):.2f})")
    print("  " + "  ".join(f"{s * 1000:+.0f}:{r[0]:.2f}" for s, r in zip(shifts[::4], rates[::4])))
    return 0


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--url", default="http://127.0.0.1:8097")
    p.add_argument("--song", type=int, help="song to play (not with --follow)")
    p.add_argument("--follow", action="store_true", help="follow a real player page instead of simulating the stage")
    p.add_argument("--name", default="Виртуальный", help="phone name shown on screen (--follow)")
    p.add_argument("--sing-late", type=float, default=0.0,
                   help="the singer is this many seconds late against what they hear (--follow; negative = early)")
    p.add_argument("--start", type=float, default=30.0, help="song second the stage starts at")
    p.add_argument("--seconds", type=float, default=40.0)
    p.add_argument("--delay", type=float, default=0.25, help="speakers + air: the phone hears the song this late")
    p.add_argument("--drift-ppm", type=float, default=80.0)
    p.add_argument("--music-db", type=float, default=-32.0, help="music level at the phone, dBFS rms")
    p.add_argument("--voice-db", type=float, default=-14.0, help="the singer's level at the phone, dBFS rms")
    p.add_argument("--noise-db", type=float, default=-60.0)
    p.add_argument("--mix", type=float, default=0.0, help="share of the original with vocals in what is played")
    p.add_argument("--verbose", action="store_true")
    a = p.parse_args()
    if not a.follow and a.song is None:
        p.error("--song is needed (or --follow)")
    return asyncio.run(follow(a) if a.follow else run(a))


if __name__ == "__main__":
    sys.exit(main())
