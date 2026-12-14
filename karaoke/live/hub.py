"""Connected phones and stages. Each phone gets a worker thread (pitch + sync, ~2 % of a core); the sockets only
move bytes. Messages to a socket go through its `Outbox` so any thread can send."""
from __future__ import annotations

import asyncio
import queue
import threading
import time
from pathlib import Path
from typing import Callable

import numpy as np

from ..i18n import _
from .pitch import GATE_DB, W as PITCH_W, PitchTracker, Voice
from .rec import Recorder
from .refaudio import RATE, RefCache, Resolver
from .sync import Playback, PhoneClock, SyncTracker

PROTO = 1
MAX_PHONES = 4
COLORS = ["#ff5c8a", "#4cc9f0", "#ffd166", "#7bd389"]
HIST_S = 8.0                 # phone audio kept for the sync window
SYNC_EVERY = 1.0             # s between sync measurements until locked …
SYNC_EVERY_LOCKED = 2.0      # … and after
SEND_EVERY = 0.1             # s: pitch batches to the stages
STATUS_EVERY = 1.0
RESERVE_S = 600              # a phone that dropped out keeps its slot (and colour) this long


def _r(midi: float | None) -> float | None:
    return None if midi is None else round(midi, 2)


class Outbox:
    """Messages for one socket, from any thread. Full → the oldest is dropped (a slow screen must not stall audio)."""

    def __init__(self, loop: asyncio.AbstractEventLoop, size: int = 400) -> None:
        self.loop = loop
        self.q: asyncio.Queue = asyncio.Queue(maxsize=size)

    def put(self, msg: dict) -> None:
        def _put() -> None:
            if self.q.full():
                try:
                    self.q.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            self.q.put_nowait(msg)
        try:
            self.loop.call_soon_threadsafe(_put)
        except RuntimeError:          # the loop is gone (shutting down)
            pass


class PhoneSession:
    def __init__(self, hub: Hub, cid: str, name: str, slot: int, outbox: Outbox | None) -> None:
        self.hub, self.cid, self.name, self.slot = hub, cid, name, slot
        self.color = COLORS[(slot - 1) % len(COLORS)]
        self.outbox = outbox
        self.clock = PhoneClock(RATE)
        self.sync = SyncTracker()
        self.pitch = PitchTracker(RATE)
        self.voice = Voice()
        self.hist = np.zeros(int(HIST_S * RATE), np.float32)
        self.hist_end: int | None = None          # stream index just after hist[-1]
        self.inq: queue.Queue = queue.Queue()
        self.connected = True
        self.level_db = -100.0
        self.last_audio = 0.0
        self.frames = 0
        self.pending: list[list] = []
        self.vpending: list[list] = []            # voice frames by server time, for listeners (the warm-up page)
        self.pending_song: int | None = None
        self.pending_synced = False
        self._next_sync = 0.0
        self._next_send = 0.0
        self._next_status = 0.0
        self.rec = Recorder.maybe(hub.rec_dir, slot, {"id": cid, "name": name})   # debug recording (rec.py)
        self.thread = threading.Thread(target=self._run, name=f"live-phone-{slot}", daemon=True)
        self.thread.start()

    # --- from the socket (event loop) -------------------------------------------------------------------------------
    def audio(self, k: int, pcm: bytes, t: float) -> None:
        x = np.frombuffer(pcm, "<i2").astype(np.float32) / 32768.0
        self.inq.put(("audio", int(k), x, t))

    def pong(self, k_now: float, t_send: float, t_recv: float) -> None:
        self.inq.put(("pong", float(k_now), float(t_send), float(t_recv)))

    def close(self) -> None:
        self.connected = False
        self.inq.put(None)

    # --- worker thread ----------------------------------------------------------------------------------------------
    def _run(self) -> None:
        while True:
            try:
                item = self.inq.get(timeout=0.5)
            except queue.Empty:
                item = ()
            if item is None:
                break
            try:
                if item and item[0] == "audio":
                    self._audio(*item[1:])
                elif item and item[0] == "pong":
                    self.clock.pong(*item[1:])
                self._tick()
            except Exception as e:  # noqa: BLE001 — one bad chunk must not kill the microphone
                self.hub.log(f"phone {self.slot}: {e!r}")
        if self.rec:
            self.rec.close()

    def _audio(self, k: int, x: np.ndarray, t: float) -> None:
        n = len(x)
        if not n:
            return
        if self.rec:
            self.rec.audio(k, x)
        self.clock.arrival(k + n, t)
        self.last_audio = t
        # keep the last HIST_S seconds, placed by stream index (a gap is silence)
        if self.hist_end is None or k + n <= self.hist_end - len(self.hist) or k > self.hist_end + len(self.hist):
            self.hist[:] = 0
            self.hist_end = k
        if k < self.hist_end:                       # overlap (a resend): keep only the new part
            x = x[self.hist_end - k:]
            k = self.hist_end
            n = len(x)
        if not n:
            return
        shift = (k - self.hist_end) + n
        if shift >= len(self.hist):
            self.hist[:] = 0
            self.hist[-n:] = x[-len(self.hist):] if n > len(self.hist) else x
        else:
            self.hist[:-shift] = self.hist[shift:]
            self.hist[-shift:] = 0
            self.hist[-n:] = x
        self.hist_end = k + n

        frames = self.pitch.feed(x, k)
        if frames:
            self.level_db = max(f[2] for f in frames)
        listened = self.hub.voice_wanted(self.slot)
        for kc, raw, db in frames:
            ts = self.clock.server_time(kc)
            if listened and ts is not None:
                # the warm-up: no music to tell the voice from, so the plain pitch above silence (the page smooths it)
                self.vpending.append([round(ts, 3), None if raw is None or db <= GATE_DB else round(raw, 2), round(db, 1)])
            pb = self.hub.playback.at(ts) if ts is not None else None
            if pb is None:
                midi = self.voice.push(raw, db)
                if self.rec:
                    self.rec.frame([kc, ts, None, None, None, None, round(db, 1), _r(raw), _r(midi), None])
                continue
            rep, prior = pb
            # the last measured delay stays in force while the lock is lost for a while (a quiet passage): the
            # setup rarely changes, and when it does the tracker follows within seconds
            synced = self.sync.residual is not None
            song_t = prior + (self.sync.residual if synced else 0.0)
            ref_db = None
            if synced:
                song = self.hub.refs.get(rep.song)
                if song is not None:
                    ref_db = song.level_db(rep.mix, song_t, PITCH_W)
            midi = self.voice.push(raw, db, ref_db)
            if self.rec:
                self.rec.frame([kc, round(ts, 4), rep.song, round(song_t, 4), synced, rep.mix, round(db, 1), _r(raw),
                                _r(midi), None if ref_db is None else round(ref_db, 1)])
            if self.pending and (self.pending_song != rep.song or self.pending_synced != synced):
                self._flush()
            self.pending_song, self.pending_synced = rep.song, synced
            self.pending.append([round(song_t, 3), None if midi is None else round(midi, 2), round(db, 1)])
            self.frames += 1

    def _tick(self) -> None:
        now = time.monotonic()
        if now >= self._next_send:
            self._flush()
            self._next_send = now + SEND_EVERY
        if now >= self._next_sync:
            self._measure()
            self._next_sync = now + (SYNC_EVERY_LOCKED if self.sync.locked else SYNC_EVERY)
        if now >= self._next_status:
            self._next_status = now + STATUS_EVERY
            self._status()
            if self.rec:
                self.rec.flush()

    def _flush(self) -> None:
        if self.pending:
            self.hub.broadcast({"type": "pitch", "slot": self.slot, "song": self.pending_song,
                                "synced": self.pending_synced, "f": self.pending})
            self.pending = []
        if self.vpending:
            # "now": the server clock at sending, so a page can place each frame on its own clock (now − age)
            self.hub.send_voice(self.slot, {"type": "voice", "slot": self.slot, "now": round(time.monotonic(), 3),
                                            "f": self.vpending})
            self.vpending = []

    def _measure(self) -> None:
        if self.hist_end is None:
            return
        n = int(SyncTracker.WINDOW_S * RATE)
        k0 = self.hist_end - n
        t0, t1 = self.clock.server_time(k0), self.clock.server_time(self.hist_end)
        if t0 is None:
            return
        a, b = self.hub.playback.at(t0), self.hub.playback.at(t1)
        if a is None or b is None or a[0] is not b[0] and abs((b[1] - a[1]) - (t1 - t0)) > 0.05:
            return                                   # not playing all along, or a seek inside the window
        rep, prior0 = a
        song = self.hub.refs.get(rep.song)
        if song is None:
            self.hub.refs.want(rep.song)
            return
        self.sync.measure(self.hist[-n:], prior0, song.ref(rep.mix))

    def _status(self) -> None:
        rep = self.hub.playback.latest()
        playing = bool(rep and rep.playing)
        if self.outbox is not None:
            self.outbox.put({"type": "status", "playing": playing,
                             "song": self.hub.title(rep.song) if rep else None,
                             "synced": bool(self.sync.locked), "level": round(self.level_db, 1),
                             "warmup": self.hub.voice_wanted(self.slot)})
        self.hub.phones_changed(soft=True)

    def info(self) -> dict:
        m = self.sync.last
        return {"slot": self.slot, "name": self.name, "color": self.color, "connected": self.connected,
                "synced": bool(self.sync.locked), "level": round(self.level_db, 1),
                "residual_ms": None if self.sync.residual is None else round(self.sync.residual * 1000, 1),
                "last_q": None if m is None else round(m.q, 1), "measures": self.sync.count,
                "frames": self.frames,
                "audio_age_s": None if not self.last_audio else round(time.monotonic() - self.last_audio, 2)}


class Hub:
    def __init__(self, resolve_audio: Resolver, resolve_title: Callable[[int], str | None] | None = None,
                 log: Callable[[str], None] | None = None, rec_dir: Path | None = None) -> None:
        self.lock = threading.Lock()
        self.rec_dir = rec_dir          # debug recordings of the phones (rec.py), while rec_dir/ON exists
        self.playback = Playback()
        self.refs = RefCache(resolve_audio)
        self.resolve_title = resolve_title
        self._titles: dict[int, str | None] = {}
        self.phones: dict[str, PhoneSession] = {}          # connected, by phone id
        self.reserved: dict[str, tuple[int, float, float | None]] = {}  # phone id → (slot, when it left, residual)
        self.stages: list[Outbox] = []
        self.active_stage: Outbox | None = None           # the one whose playback counts (several may be open)
        self.listeners: dict[Outbox, int | None] = {}     # stages that want a phone's voice frames (slot; None = all)
        self._log = log or (lambda m: None)
        self._last_phones = 0.0

    def log(self, msg: str) -> None:
        self._log(msg)

    def title(self, song: int) -> str | None:
        if song not in self._titles and self.resolve_title:
            try:
                self._titles[song] = self.resolve_title(song)
            except Exception:  # noqa: BLE001
                self._titles[song] = None
        return self._titles.get(song)

    # --- phones -----------------------------------------------------------------------------------------------------
    def join_phone(self, cid: str, name: str, outbox: Outbox | None) -> PhoneSession | str:
        now = time.monotonic()
        residual = None
        with self.lock:
            old = self.phones.pop(cid, None)
            if old is not None:                       # the same phone reconnected: replace, same slot
                old.close()
                slot, residual = old.slot, old.sync.residual
            else:
                self.reserved = {c: v for c, v in self.reserved.items() if now - v[1] < RESERVE_S}
                taken = {p.slot for p in self.phones.values()}
                mine = self.reserved.pop(cid, None)
                residual = mine[2] if mine else None
                if mine and mine[0] not in taken:
                    slot = mine[0]
                else:
                    free = [s for s in range(1, MAX_PHONES + 1) if s not in taken]
                    if not free:
                        return _("уже подключено {n} микрофона — отключите один", n=MAX_PHONES)
                    held = {v[0] for v in self.reserved.values()}
                    slot = next((s for s in free if s not in held), free[0])
            s = PhoneSession(self, cid, name or _("Микрофон {n}", n=slot), slot, outbox)
            s.sync.residual = residual                # a reconnect starts from the delay measured before
            self.phones[cid] = s
        rep = self.playback.latest()
        if rep is not None:
            self.refs.want(rep.song)                  # decode the song's music now, not at the first measurement
        self.phones_changed()
        return s

    def leave_phone(self, s: PhoneSession) -> None:
        with self.lock:
            if self.phones.get(s.cid) is s:
                del self.phones[s.cid]
                self.reserved[s.cid] = (s.slot, time.monotonic(), s.sync.residual)
        s.close()
        self.phones_changed()

    # --- stages -----------------------------------------------------------------------------------------------------
    def join_stage(self, outbox: Outbox) -> None:
        with self.lock:
            self.stages.append(outbox)
        outbox.put(self.phones_msg())

    def listen(self, outbox: Outbox, slot: int | None, on: bool = True) -> None:
        """A stage (the warm-up page) asks for one phone's voice frames ("voice" messages), or stops asking."""
        with self.lock:
            if on:
                self.listeners[outbox] = slot
            else:
                self.listeners.pop(outbox, None)

    def voice_wanted(self, slot: int) -> bool:
        with self.lock:
            return any(s is None or s == slot for s in self.listeners.values())

    def send_voice(self, slot: int, msg: dict) -> None:
        with self.lock:
            to = [o for o, s in self.listeners.items() if s is None or s == slot]
        for o in to:
            o.put(msg)

    def leave_stage(self, outbox: Outbox) -> None:
        with self.lock:
            self.listeners.pop(outbox, None)
            if outbox in self.stages:
                self.stages.remove(outbox)
            was_active = self.active_stage is outbox
            if was_active:
                self.active_stage = None
        rep = self.playback.latest()
        if was_active and rep is not None and rep.playing:   # the player page closed: the music stopped
            self.playback.report(rep.song, rep.pos + (time.monotonic() - rep.t), False, rep.mix, rep.out_lat)

    def report(self, msg: dict, stage: Outbox | None = None) -> None:
        """A stage's playback. With several player pages open, the one playing counts; a paused page that is not the
        active one is ignored (a forgotten tab must not stop the music for the phones)."""
        song = int(msg["song"])
        playing = bool(msg.get("playing"))
        with self.lock:
            if stage is not None:
                if playing:
                    self.active_stage = stage
                elif self.active_stage is not None and self.active_stage is not stage:
                    return
            have_phones = bool(self.phones)
        self.playback.report(song, float(msg.get("pos", 0)), playing, float(msg.get("mix", 0) or 0),
                             float(msg.get("out_lat", 0) or 0))
        if have_phones:
            self.refs.want(song)          # the song's music for the sync is decoded only when someone sings

    def broadcast(self, msg: dict) -> None:
        with self.lock:
            stages = list(self.stages)
        for o in stages:
            o.put(msg)

    def phones_msg(self) -> dict:
        with self.lock:
            lst = sorted((p.info() for p in self.phones.values()), key=lambda d: d["slot"])
        return {"type": "phones", "list": [{k: d[k] for k in ("slot", "name", "color", "connected", "synced", "level")}
                                           for d in lst]}

    def phones_changed(self, soft: bool = False) -> None:
        """soft: a periodic refresh (levels), at most twice a second whoever asks."""
        now = time.monotonic()
        if soft and now - self._last_phones < 0.5:
            return
        self._last_phones = now
        self.broadcast(self.phones_msg())

    def status(self) -> dict:
        rep = self.playback.latest()
        with self.lock:
            phones = sorted((p.info() for p in self.phones.values()), key=lambda d: d["slot"])
            stages = len(self.stages)
        with self.refs.lock:
            refs = {**{s: "ready" for s in self.refs.songs}, **{s: "loading" for s in self.refs.loading},
                    **{s: "error: " + e[0] for s, e in self.refs.errors.items()}}
        return {"stages": stages, "phones": phones, "refs": refs,
                "playback": None if rep is None else {"song": rep.song, "playing": rep.playing,
                                                       "pos": round(rep.pos, 2), "mix": rep.mix,
                                                       "age_s": round(time.monotonic() - rep.t, 2)}}

    def close(self) -> None:
        with self.lock:
            phones = list(self.phones.values())
            self.phones.clear()
        for p in phones:
            p.close()
