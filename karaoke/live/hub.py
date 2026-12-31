"""Connected phones and stages. Each phone gets a worker thread (pitch + sync, ~2 % of a core); the sockets only
move bytes. Messages to a socket go through its `Outbox` so any thread can send."""
from __future__ import annotations

import asyncio
import queue
import threading
import time
from collections import deque
from pathlib import Path
from typing import Callable

import base64
import binascii

import numpy as np

from ..i18n import _
from . import hunt as gunlib
from .pitch import GATE_DB, W as PITCH_W, PitchTracker, Voice
from .rec import Recorder
from .refaudio import RATE, RefCache, Resolver
from .sync import Playback, PhoneClock, SyncTracker

PROTO = 1
MAX_PHONES = 4
WHEEL_APP = 6        # the phone app's versionCode that has the race wheel (1.5)
TONE_APP = 10        # … that plays the race's note itself (1.9)
GUN_APP = 11         # … that is the hunt's gun (2.0)
PLANETS_APP = 21     # … that drives and aims the planets game's cannon (3.0: the way by the roll, like a wheel; the knob's reach)
VOTE_APP = 23        # … that rates a song (3.2)
GAMES_APP = 25       # … whose spectators are told which games are open, to join one (3.4)
TURKEYS_APP = 26     # … that shows the turkey race's hints: which sound the flock needs now (3.5)
HOCKEY_APP = 29      # … that is the air hockey's paddle: tilt, the catch button with the hit point (3.8)
GAMES = ("race", "hunt", "planets", "turkeys", "hockey")   # the game pages, in the spectators' "games" message
# pages that hear every phone's voice for a game (the phones are not told "warmup"); the air hockey's frames carry the
# sound's timbre too (its boost listens for a raspberry)
LISTEN_KINDS = ("race", "turkeys", "hockey")
# the phone's own note: its microphone hears it, so those frames are no voice, from a little before the phone says it
# starts (the stream index it gave is when it asked) to a while after it ends (the speaker's delay, the room)
TONE_BEFORE = 0.05
TONE_AFTER = 0.45
# the race's engine: the phone vibrates all the time (app 1.7+), and its own microphone hears the motor. While it runs,
# a frame is a voice only ENGINE_MARGIN dB above the motor's hum: the low end of the recent frames' levels (a singer
# breathes between phrases, the motor never stops), measured over ENGINE_FRAMES frames.
ENGINE_MARGIN = 6.0
ENGINE_FRAMES = 600            # 6 s
ENGINE_LOW = 3                 # percentile of those levels: the hum
ENGINE_HOLD = 2.0              # s: the engine counts as running this long after the phone last said so
COLORS = ["#ff5c8a", "#4cc9f0", "#ffd166", "#7bd389"]
HIST_S = 8.0                 # phone audio kept for the sync window
SYNC_EVERY = 1.0             # s between sync measurements until locked …
SYNC_EVERY_LOCKED = 2.0      # … and after
SEND_EVERY = 0.1             # s: pitch batches to the stages
STATUS_EVERY = 1.0
RESERVE_S = 600              # a phone that dropped out keeps its slot (and colour) this long


def _r(midi: float | None) -> float | None:
    return None if midi is None else round(midi, 2)


RACE_PHASES = {"lobby", "count", "run", "done"}
RACE_CMDS = {"start"}
TURKEYS_PHASES = {"lobby", "count", "run", "done"}
TURKEYS_CMDS = {"start", "tune"}    # tune: learn this player's voice afresh (its note and jump)
# what a flock needs from its player's voice now (the phone shows it): bo-bo-bo on one's note, long strokes in the
# water, a higher note at a fence, a long lower note for the strays; keep talking on the grain; done; nothing yet
TURKEYS_NEEDS = {"walk", "swim", "jump", "gather", "keep", "done", "wait"}
TURKEYS_ZONES = {"own", "high", "low", "odd"}
TURKEYS_TUNES = {"own", "high"}   # tuning the voice: one's note, then the jump (null: tuned)
HUNT_PHASES = {"lobby", "count", "run", "done"}
HUNT_CMDS = {"start"}
FRAME_MAX = 3_000_000          # bytes of base64: a reload frame (a JPEG of ~1920×1440 grey is ~300 kB)
# guests' reactions on the player's screen (a phone's microphone screen, the /party page): "clap" starts an ovation
REACTS = ("heart", "clap", "fire", "laugh", "wow", "boo")
REACT_BURST = 5                # reactions a sender may send at once …
REACT_RATE = 2.5               # … and then this many a second (more is dropped: the screen is for everyone)
# spectators: phones without a microphone (no slot, no voice line) — many more than the microphones
MAX_FANS = 50
FAN_COLORS = ["#ff8fab", "#90e0ef", "#ffe066", "#b5e48c", "#c77dff", "#ffadad", "#9bf6ff", "#fdffb6", "#caffbf",
              "#ffc6ff"]
# what a guest's phone sends for the singer, and how much of it: (at once, then a second)
LIMITS = {"react": (REACT_BURST, REACT_RATE),
          "shake": (8, 12.0),          # a shaker's hits: a fast shake is ~8 a second
          "cheer": (4, 8.0),           # applause by shaking: how hard, ~5 a second
          "light": (6, 20.0),          # a lighter's sway, ~15 a second
          "vote": (4, 1.0)}            # stars for a song (changing one's mind a few times)
# the room's rating: when a song ends its player page opens a vote, the phones and the /party pages give 1–5 stars
VOTE_S = 20.0                  # s the vote is open (the page ends it sooner once everyone has voted)
VOTE_LATE = 10.0               # s past that a vote whose page never closed it is closed by the server
VOTE_SEEN = 15.0               # s: a /party page that asked this recently can vote (it asks every few seconds)
VOTE_KEEP = 60.0               # s the last result is there for the /party pages


def _num(v, lo: float, hi: float, digits: int | None = None) -> float | int | None:
    """A number from the page, clamped; anything else → None."""
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v:
        return None
    v = max(lo, min(hi, v))
    return int(round(v)) if digits is None else round(float(v), digits)


def race_state(msg: dict) -> dict:
    """The race page's state, cleaned (it is passed on to the phones): phase, the note to hold, the next one and when,
    and each racing phone's line by slot."""
    players = {}
    for k, p in (msg.get("players") or {}).items() if isinstance(msg.get("players"), dict) else ():
        slot = int(k) if str(k).isdigit() else 0
        if not 1 <= slot <= MAX_PHONES or not isinstance(p, dict):
            continue
        players[slot] = {"lap": _num(p.get("lap"), 0, 99), "place": _num(p.get("place"), 0, MAX_PHONES),
                         "gas": _num(p.get("gas"), 0, 1, 2), "cents": _num(p.get("cents"), -600, 600),
                         "done": bool(p.get("done")), "rpm": _num(p.get("rpm"), 0, 9000)}   # rpm: the engine's vibration
    phase = msg.get("phase") if msg.get("phase") in RACE_PHASES else "lobby"
    return {"id": str(msg.get("id") or "")[:40], "phase": phase, "note": _num(msg.get("note"), 0, 127),
            "next": _num(msg.get("next"), 0, 127), "next_in": _num(msg.get("next_in"), 0, 600, 1),
            "laps": _num(msg.get("laps"), 1, 99) or 3, "n": len(players), "players": players, "tone": _tone(msg.get("tone"))}


def _tone(v) -> list | None:
    """The note the phones play now: [request number, MIDI] (new number: play it), or None."""
    if not isinstance(v, list) or len(v) != 2 or any(isinstance(x, bool) or not isinstance(x, (int, float)) for x in v):
        return None
    if not 0 <= v[0] < 1e9 or not 0 <= v[1] <= 127:
        return None
    return [int(v[0]), int(round(v[1]))]


def race_for(state: dict, slot: int) -> dict:
    """What one phone gets: the common part and its own line ("me": null — not in this race, e.g. joined late)."""
    out = {k: v for k, v in state.items() if k != "players"}
    return {"type": "race", **out, "me": state["players"].get(slot)}


def hunt_state(msg: dict) -> dict:
    """The hunt page's state, cleaned: phase, where its stickers are (0…1 of the game's picture) and each gun's line."""
    players = {}
    for k, p in (msg.get("players") or {}).items() if isinstance(msg.get("players"), dict) else ():
        slot = int(k) if str(k).isdigit() else 0
        if not 1 <= slot <= MAX_PHONES or not isinstance(p, dict):
            continue
        players[slot] = {"ammo": _num(p.get("ammo"), 0, 99), "max": _num(p.get("max"), 1, 99),
                         "score": _num(p.get("score"), 0, 10_000_000), "place": _num(p.get("place"), 0, MAX_PHONES),
                         "hits": _num(p.get("hits"), 0, 9999)}
    marks = {}
    for k, m in (msg.get("marks") or {}).items() if isinstance(msg.get("marks"), dict) else ():
        i = int(k) if str(k).isdigit() else -1
        pts = [[_num(v, -0.2, 1.2, 5) for v in pt] if isinstance(pt, list) and len(pt) == 2 else [None]
               for pt in m] if isinstance(m, list) and len(m) == 4 else []
        if 0 <= i < len(gunlib.CODES) and pts and all(len(pt) == 2 and None not in pt for pt in pts):
            marks[i] = pts
    phase = msg.get("phase") if msg.get("phase") in HUNT_PHASES else "lobby"
    return {"id": str(msg.get("id") or "")[:40], "phase": phase, "n": len(players), "players": players,
            "marks": marks}


def hunt_for(state: dict, slot: int, cal: bool) -> dict:
    """What one phone gets: the common part, its own line ("me": null — not playing) and whether its gun is
    calibrated (the server knows that, not the page)."""
    out = {k: v for k, v in state.items() if k not in ("players", "marks")}
    return {"type": "hunt", **out, "me": state["players"].get(slot), "cal": cal}


PLANETS_PHASES = {"lobby", "count", "run", "break", "done"}
PLANETS_CMDS = {"start"}
HOCKEY_PHASES = {"lobby", "count", "run", "goal", "done"}
HOCKEY_CMDS = {"start"}
HOCKEY_SIDES = {"left", "right", "bottom", "top"}


def _rows(v, spec: list[tuple], most: int) -> list[list]:
    """Rows of numbers from the page (each cleaned by its column's (lo, hi, digits)); a bad row is left out."""
    out = []
    for row in v[:most] if isinstance(v, list) else ():
        if isinstance(row, list) and len(row) == len(spec):
            vals = [_num(x, *s) for x, s in zip(row, spec)]
            if None not in vals:
                out.append(vals)
    return out


def _pair(v, lo: float, hi: float, digits: int = 3) -> list | None:
    """Two numbers (a joystick, a tilt) or None."""
    vals = [_num(x, lo, hi, digits) for x in v] if isinstance(v, list) and len(v) == 2 else [None]
    return None if None in vals else vals


def planets_state(msg: dict) -> dict:
    """The planets page's state, cleaned: phase, round, the map (for the phones' screens: the field's width per its
    height, the planets, the cannons, the asteroids) and each cannon's line — with its aim as the page sees it."""
    players = {}
    for k, p in (msg.get("players") or {}).items() if isinstance(msg.get("players"), dict) else ():
        slot = int(k) if str(k).isdigit() else 0
        if not 1 <= slot <= MAX_PHONES or not isinstance(p, dict):
            continue
        aim = p.get("aim") if isinstance(p.get("aim"), dict) else None
        players[slot] = {"hp": _num(p.get("hp"), 0, 999), "max": _num(p.get("max"), 1, 999),
                         "wins": _num(p.get("wins"), 0, 99), "rocks": _num(p.get("rocks"), 0, 9),
                         "reload": _num(p.get("reload"), 0, 60, 1), "place": _num(p.get("place"), 0, MAX_PHONES),
                         "dmg": _num(p.get("dmg"), 0, 99_999), "alive": bool(p.get("alive")),
                         "aim": None if aim is None else {
                             "az": _num(aim.get("az"), -360, 360, 1), "el": _num(aim.get("el"), -90, 90, 1),
                             "power": _num(aim.get("power"), 0, 1, 2),
                             "path": _rows(aim.get("path"), [(-2, 6, 3), (-2, 3, 3)], 200)}}
    m = msg.get("map") if isinstance(msg.get("map"), dict) else {}
    a = _num(m.get("a"), 0.5, 4, 3) or 1.778
    world = {"a": a,
             # [x, y, radius, owner's slot (0: none), look 0..3] — x, y in the field's heights (0..a, 0..1, y down)
             "planets": _rows(m.get("planets"), [(-1, 5, 3), (-1, 2, 3), (0.01, 2, 3), (0, MAX_PHONES), (0, 9)], 4),
             # [slot (0: the practice target), x, y, hp]
             "tanks": _rows(m.get("tanks"), [(0, MAX_PHONES), (-1, 5, 3), (-1, 2, 3), (0, 999)], MAX_PHONES + 1),
             "rocks": _rows(m.get("rocks"), [(-2, 6, 3), (-2, 3, 3), (0, 1, 3)], 24)}   # [x, y, radius]
    phase = msg.get("phase") if msg.get("phase") in PLANETS_PHASES else "lobby"
    return {"id": str(msg.get("id") or "")[:40], "phase": phase, "round": _num(msg.get("round"), 0, 99),
            "rounds": _num(msg.get("rounds"), 1, 99) or 3, "left": _num(msg.get("left"), 0, 3600),
            "n": len(players), "players": players, "map": world}


def turkeys_state(msg: dict) -> dict:
    """The turkey race page's state, cleaned: phase and each player's line — place, what the flock needs now, the
    player's own note (MIDI, learnt from the voice) and where its jump starts, the tuning step, where the voice is
    against it now, the turkeys with the flock,
    wandering off and home (over the line)."""
    players = {}
    for k, p in (msg.get("players") or {}).items() if isinstance(msg.get("players"), dict) else ():
        slot = int(k) if str(k).isdigit() else 0
        if not 1 <= slot <= MAX_PHONES or not isinstance(p, dict):
            continue
        players[slot] = {"place": _num(p.get("place"), 0, MAX_PHONES),
                         "need": p.get("need") if p.get("need") in TURKEYS_NEEDS else "wait",
                         "note": _num(p.get("note"), 30, 100, 1),
                         "tune": p.get("tune") if p.get("tune") in TURKEYS_TUNES else None,
                         "jump": _num(p.get("jump"), 30, 110, 1),
                         "zone": p.get("zone") if p.get("zone") in TURKEYS_ZONES else None,
                         "flock": _num(p.get("flock"), 0, 9), "strays": _num(p.get("strays"), 0, 9),
                         "in": _num(p.get("in"), 0, 9), "done": bool(p.get("done")),
                         "time": _num(p.get("time"), 0, 3600, 1)}
    phase = msg.get("phase") if msg.get("phase") in TURKEYS_PHASES else "lobby"
    return {"id": str(msg.get("id") or "")[:40], "phase": phase, "n": len(players), "players": players}


def hockey_state(msg: dict) -> dict:
    """The air hockey page's state, cleaned: phase, the lives each player starts with, the tilt that takes a paddle to
    the end of its side (degrees), a goal's width (field heights), the arena's width per its height, whether the bot plays a side (a phone alone;
    it counts in n, the players, so the phones draw its goal)
    and each player's line — its side, lives left, goals scored and let in, the ball held (seconds it may still be
    held) or its own (its voice speeds it up), the voice's boost now, touches (the phone buzzes on each)."""
    players = {}
    for k, p in (msg.get("players") or {}).items() if isinstance(msg.get("players"), dict) else ():
        slot = int(k) if str(k).isdigit() else 0
        if not 1 <= slot <= MAX_PHONES or not isinstance(p, dict):
            continue
        players[slot] = {"side": p.get("side") if p.get("side") in HOCKEY_SIDES else None,
                         "lives": _num(p.get("lives"), 0, 99), "goals": _num(p.get("goals"), 0, 999),
                         "lost": _num(p.get("lost"), 0, 999), "place": _num(p.get("place"), 0, MAX_PHONES),
                         "alive": p.get("alive") is not False, "hold": _num(p.get("hold"), 0, 10, 1),
                         "own": bool(p.get("own")), "puff": _num(p.get("puff"), 0, 1, 2) or 0,
                         "hits": _num(p.get("hits"), 0, 999_999) or 0}
    phase = msg.get("phase") if msg.get("phase") in HOCKEY_PHASES else "lobby"
    return {"id": str(msg.get("id") or "")[:40], "phase": phase, "lives": _num(msg.get("lives"), 1, 99) or 5,
            "tilt": _num(msg.get("tilt"), 5, 90) or 30, "goal": _num(msg.get("goal"), 0.1, 0.8, 2) or 0.3,
            "a": _num(msg.get("a"), 0.5, 4, 3) or 1.778,
            "bot": msg.get("bot") is True, "n": len(players) + (msg.get("bot") is True), "players": players}


def hockey_for(state: dict, slot: int) -> dict:
    out = {k: v for k, v in state.items() if k != "players"}
    return {"type": "hockey", **out, "me": state["players"].get(slot)}


def turkeys_for(state: dict, slot: int) -> dict:
    out = {k: v for k, v in state.items() if k != "players"}
    return {"type": "turkeys", **out, "me": state["players"].get(slot)}


def planets_for(state: dict, slot: int) -> dict:
    """What one phone gets: the common part (the map too) and its own line ("me": null — not playing)."""
    out = {k: v for k, v in state.items() if k != "players"}
    return {"type": "planets", **out, "me": state["players"].get(slot)}


def _moved(a: dict, b: dict) -> bool:
    """The stickers are elsewhere on the screen now (the page's field changed size)."""
    return a.keys() != b.keys() or any(abs(p - q) > 0.003 for i in a for u, v in zip(a[i], b[i]) for p, q in zip(u, v))


def _quat(v) -> list[float] | None:
    """A phone's orientation: 4 numbers [w, x, y, z] of about unit length, or None."""
    if not isinstance(v, list) or len(v) != 4 or any(isinstance(x, bool) or not isinstance(x, (int, float)) for x in v):
        return None
    n = sum(x * x for x in v) ** 0.5
    return [x / n for x in v] if 0.5 < n < 2 else None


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


class FanSession:
    """A spectator's phone: no microphone, no slot — reactions, a shaker, a lighter, applause by shaking."""

    def __init__(self, cid: str, name: str, num: int, outbox: Outbox | None, app: int = 0) -> None:
        self.cid, self.num, self.outbox, self.app = cid, num, outbox, app
        self.name = name or _("Зритель {n}", n=num)
        self.color = FAN_COLORS[(num - 1) % len(FAN_COLORS)]

    @property
    def key(self) -> str:                  # who it is on the player page ("p1"…: a microphone)
        return f"f{self.num}"


class Vote:
    """The room rating the song that just ended: voter ("phone:…", "fan:…", "guest:<address>") → 1–5 stars."""

    def __init__(self, vid: str, song: int, title: str, singers: list[str], sang: set[int], stage: Outbox) -> None:
        self.id, self.song, self.title, self.stage = vid, song, title, stage
        self.singers = singers           # who sang into the phones, for the voters' screens
        self.sang = sang                 # their slots: a singer does not rate itself
        self.until = time.monotonic() + VOTE_S
        self.votes: dict[str, int] = {}

    def tally(self) -> dict:
        dist = [0] * 5
        for s in self.votes.values():
            dist[s - 1] += 1
        n = len(self.votes)
        return {"n": n, "avg": round(sum(self.votes.values()) / n, 2) if n else None, "dist": dist}

    def for_voter(self, key: str, slot: int | None = None) -> dict:
        """The vote as a phone shows it: sang — that phone sang it (it sees the result, it does not vote)."""
        return {"type": "vote", "phase": "open", "id": self.id, "title": self.title, "singers": self.singers,
                "left": round(max(0.0, self.until - time.monotonic()), 1), "sang": slot in self.sang,
                "mine": self.votes.get(key, 0)}


class PhoneSession:
    def __init__(self, hub: Hub, cid: str, name: str, slot: int, outbox: Outbox | None, app: int = 0) -> None:
        self.hub, self.cid, self.name, self.slot = hub, cid, name, slot
        self.app = app                            # the app's versionCode (0: an app too old to say)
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
        self.engine_until = 0.0                   # the race's engine (vibration) runs until then (monotonic)
        self.engine_dbs: deque[float] = deque(maxlen=ENGINE_FRAMES)   # frame levels while it runs
        self.engine_floor: float | None = None    # the motor's hum at the microphone (dB), once measured
        self.tones: deque[tuple[int, int]] = deque(maxlen=4)   # stream spans of the phone's own notes: no voice
        self.gun: gunlib.Gun | None = None        # the hunt: where its barrel points on the screen (from a reload)
        self.gun_busy = False                     # a reload frame is being looked at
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

    def engine(self, on: bool, t: float) -> None:
        """The race's engine: the phone vibrates (on), or stopped. Said on change and every second while on."""
        self.inq.put(("engine", bool(on), float(t)))

    def tone(self, k: int, n: int) -> None:
        """The phone plays the race's note from stream index k for n samples (its microphone hears it)."""
        self.inq.put(("tone", int(k), int(n)))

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
                elif item and item[0] == "engine":
                    self.engine_until = item[2] + ENGINE_HOLD if item[1] else 0.0
                    if not item[1]:
                        self.engine_dbs.clear()
                        self.engine_floor = None
                elif item and item[0] == "tone":
                    self.tones.append((item[1] - int(TONE_BEFORE * RATE), item[1] + item[2] + int(TONE_AFTER * RATE)))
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

        listened = self.hub.voice_wanted(self.slot)
        timbre = listened and self.hub.voice_wanted(self.slot, "hockey")
        frames = self.pitch.feed(x, k, timbre=timbre)
        if frames:
            self.level_db = max(f[2] for f in frames)
        engine = t < self.engine_until
        for i, (kc, raw, db) in enumerate(frames):
            ts = self.clock.server_time(kc)
            if raw is not None and any(a <= kc <= b for a, b in self.tones):
                raw = None                          # the phone's own note, not the singer
            if engine:
                self._engine_level(db)
            if listened and ts is not None:
                # the warm-up: no music to tell the voice from, so the plain pitch above silence (the page smooths it);
                # the race's engine running: above the motor's hum too
                gate = GATE_DB if not engine or self.engine_floor is None else max(GATE_DB, self.engine_floor + ENGINE_MARGIN)
                row = [round(ts, 3), None if raw is None or db <= gate else round(raw, 2), round(db, 1)]
                if timbre:                          # the air hockey: [.., low share, roughness] (pitch.timbre_of)
                    lo, rough = self.pitch.timbre[i]
                    row += [round(lo, 2), round(rough, 2)]
                self.vpending.append(row)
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

    def _engine_level(self, db: float) -> None:
        self.engine_dbs.append(db)
        n = len(self.engine_dbs)
        if n >= 100 and n % 20 == 0:          # after a second of it; then 5 times a second
            self.engine_floor = float(np.percentile(np.fromiter(self.engine_dbs, float), ENGINE_LOW))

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
                             "warmup": self.hub.voice_wanted(self.slot, "warmup")})
        self.hub.phones_changed(soft=True)

    def info(self) -> dict:
        m = self.sync.last
        return {"slot": self.slot, "name": self.name, "color": self.color, "connected": self.connected,
                "synced": bool(self.sync.locked), "level": round(self.level_db, 1),
                "app": self.app, "wheel": self.app >= WHEEL_APP, "tone": self.app >= TONE_APP,
                "gun": self.app >= GUN_APP, "cal": self.gun is not None, "planets": self.app >= PLANETS_APP,
                "hockey": self.app >= HOCKEY_APP,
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
        # stages that want the phones' voice frames: (slot or None = all, "warmup" | one of LISTEN_KINDS)
        self.listeners: dict[Outbox, tuple[int | None, str]] = {}
        self.race_stage: Outbox | None = None             # the race page (one: see _claim)
        self.race_msg: dict | None = None                 # its last state, for phones that join later
        self.hunt_stage: Outbox | None = None             # the hunt page, likewise
        self.hunt_msg: dict | None = None
        self.planets_stage: Outbox | None = None          # the planets page, likewise
        self.planets_msg: dict | None = None
        self.turkeys_stage: Outbox | None = None          # the turkey race page, likewise
        self.turkeys_msg: dict | None = None
        self.hockey_stage: Outbox | None = None           # the air hockey page, likewise
        self.hockey_msg: dict | None = None
        self._game_pages: dict[Outbox, set[str]] = {}     # a stage → the games it has sent a state of (see _claim)
        self.player_stages: dict[Outbox, float] = {}      # player pages (they report playback) → when they last did
        self._allowance: dict[tuple[str, str], tuple[float, float]] = {}   # (sender, kind) → (it may still send, when)
        self.fans: dict[str, FanSession] = {}             # spectators, by phone id
        self.fan_nums: dict[str, int] = {}                # phone id → its spectator number (and colour) for good
        self.vote: Vote | None = None                     # the room rating a song now
        self.vote_last: dict | None = None                # … the last result (for the /party pages)
        self.guests: dict[str, float] = {}                # /party pages ("guest:<address>") → when they last asked
        self._vote_seq = 0
        self._games_seen: tuple = (None,) * len(GAMES)     # the open games the spectators were last told of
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
    def join_phone(self, cid: str, name: str, outbox: Outbox | None, app: int = 0) -> PhoneSession | str:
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
                        return _("уже подключено {n} микрофона — отключите один или подключитесь зрителем", n=MAX_PHONES)
                    held = {v[0] for v in self.reserved.values()}
                    slot = next((s for s in free if s not in held), free[0])
            s = PhoneSession(self, cid, name or _("Микрофон {n}", n=slot), slot, outbox, app)
            s.sync.residual = residual                # a reconnect starts from the delay measured before
            self.phones[cid] = s
            race = self.race_msg
            hunt = self.hunt_msg
            planets = self.planets_msg
            turkeys = self.turkeys_msg
            hockey = self.hockey_msg
            vote = self.vote.for_voter("phone:" + cid, s.slot) if self.vote and app >= VOTE_APP else None
        if vote is not None and outbox is not None:      # the room is rating a song: this phone too
            outbox.put(vote)
        if planets is not None and outbox is not None:   # the planets game: a cannon
            outbox.put(planets_for(planets, s.slot))
        if race is not None and outbox is not None:   # a race is on the screen: this phone becomes a wheel too
            outbox.put(race_for(race, s.slot))        # (sent after "welcome": the queue starts after it)
        if hunt is not None and outbox is not None:   # a hunt: a gun
            outbox.put(hunt_for(hunt, s.slot, False))
        if turkeys is not None and outbox is not None:   # the turkey race: the hints
            outbox.put(turkeys_for(turkeys, s.slot))
        if hockey is not None and outbox is not None:    # the air hockey: a paddle
            outbox.put(hockey_for(hockey, s.slot))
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

    def listen(self, outbox: Outbox, slot: int | None, on: bool = True, kind: str = "warmup") -> None:
        """A stage asks for a phone's voice frames ("voice" messages; slot None = every phone), or stops asking.
        kind: "warmup" (the phone says the warm-up listens to it) or a game's (LISTEN_KINDS: all phones)."""
        with self.lock:
            if on:
                self.listeners[outbox] = (slot, kind)
            else:
                self.listeners.pop(outbox, None)

    def voice_wanted(self, slot: int, kind: str | None = None) -> bool:
        with self.lock:
            return any((s is None or s == slot) and (kind is None or k == kind) for s, k in self.listeners.values())

    def send_voice(self, slot: int, msg: dict) -> None:
        with self.lock:
            to = [o for o, (s, _k) in self.listeners.items() if s is None or s == slot]
        for o in to:
            o.put(msg)

    # --- which page runs a game: one ------------------------------------------------------------------------------
    def _claim(self, game: str, outbox: Outbox, msg: dict) -> tuple[bool, Outbox | None]:
        """One page runs a game. (Two open on two screens took turns, and every phone with them: the game's id and
        its state flipping four times a second — a phone buzzing at lives going up and down, its game screen opening
        again and again.) The page last opened has it: a page's first state of the game (just opened, or back after a
        lost link) or one with "take": true (its "play here" button) takes the game over, and the page that had it is
        told so ({"type": "<game>_taken"}, by _taken); any other page's state is dropped. Under the lock.
        → (this page runs the game, the page that had it till now)."""
        seen = self._game_pages.setdefault(outbox, set())
        first = game not in seen
        seen.add(game)
        owner = getattr(self, game + "_stage")
        if owner is None or owner is outbox:
            return True, None
        if first or msg.get("take") is True:
            return True, owner
        return False, None

    @staticmethod
    def _taken(game: str, was: Outbox | None) -> None:
        if was is not None:
            was.put({"type": game + "_taken"})

    # --- the race (static/race.js): the page runs the game; phones steer and see their note ----------------------
    def race_update(self, outbox: Outbox, msg: dict) -> None:
        """The race page's state: kept for phones that join later and passed to every phone with its own line."""
        state = race_state(msg)
        with self.lock:
            mine, was = self._claim("race", outbox, msg)
            if not mine:
                return
            self.race_stage, self.race_msg = outbox, state
            phones = list(self.phones.values())
        self._taken("race", was)
        for p in phones:
            if p.outbox is not None:
                p.outbox.put(race_for(state, p.slot))
        self.games_changed()

    def race_end(self, outbox: Outbox) -> None:
        """The race page closed (or said so): the phones leave the steering wheel."""
        with self.lock:
            if self.race_stage is not outbox:
                return
            self.race_stage, self.race_msg = None, None
            phones = list(self.phones.values())
        for p in phones:
            if p.outbox is not None:
                p.outbox.put({"type": "race", "phase": "off"})
        self.games_changed()

    def phone_race(self, slot: int, msg: dict) -> None:
        """A phone's wheel ("steer") or button ("race": start) → the race page."""
        with self.lock:
            to = self.race_stage
        if to is None:
            return
        if msg.get("type") == "steer":
            a = float(msg.get("a") or 0.0)
            a = max(-1.0, min(1.0, a)) if a == a else 0.0            # NaN → straight
            to.put({"type": "steer", "slot": slot, "a": round(a, 3), "dir": -1 if msg.get("dir") == -1 else 1})
        elif msg.get("cmd") in RACE_CMDS:
            to.put({"type": "race_cmd", "slot": slot, "cmd": msg["cmd"]})

    # --- the hunt (static/hunt.js): the page runs the game; phones are guns ------------------------------------------
    def hunt_update(self, outbox: Outbox, msg: dict) -> None:
        """The hunt page's state: kept (its stickers' places calibrate the guns) and passed to every phone."""
        state = hunt_state(msg)
        with self.lock:
            mine, was = self._claim("hunt", outbox, msg)
            if not mine:
                return
            old = self.hunt_msg["marks"] if self.hunt_msg else None
            self.hunt_stage, self.hunt_msg = outbox, state
            phones = list(self.phones.values())
        self._taken("hunt", was)
        if old is not None and _moved(old, state["marks"]) and any(p.gun is not None for p in phones):
            for p in phones:                                   # the crates moved (a full screen): all reload
                p.gun = None
            self.phones_changed()
        for p in phones:
            if p.outbox is not None:
                p.outbox.put(hunt_for(state, p.slot, p.gun is not None))
        self.games_changed()

    def hunt_end(self, outbox: Outbox) -> None:
        """The hunt page closed: the phones put the gun down."""
        with self.lock:
            if self.hunt_stage is not outbox:
                return
            self.hunt_stage, self.hunt_msg = None, None
            phones = list(self.phones.values())
        for p in phones:
            if p.outbox is not None:
                p.outbox.put({"type": "hunt", "phase": "off"})
        self.games_changed()

    def phone_hunt(self, slot: int, msg: dict) -> None:
        """A phone's start button ("hunt": start) → the hunt page."""
        with self.lock:
            to = self.hunt_stage
        if to is not None and msg.get("cmd") in HUNT_CMDS:
            to.put({"type": "hunt_cmd", "slot": slot, "cmd": msg["cmd"]})

    def phone_gun(self, s: PhoneSession, msg: dict) -> None:
        """A phone's aim (its orientation, many times a second) or shot → the hunt page, as a point of the screen."""
        with self.lock:
            to = self.hunt_stage
        q = _quat(msg.get("q"))
        if to is None or q is None:
            return
        gun = s.gun
        at = gun.aim(q) if gun is not None else None
        x, y = (round(at[0], 4), round(at[1], 4)) if at else (None, None)
        to.put({"type": "shot" if msg.get("type") == "shot" else "aim", "slot": s.slot, "x": x, "y": y})

    def gun_reset(self, s: PhoneSession) -> None:
        """The phone's sense of direction started over (its sensor restarted): its calibration no longer holds."""
        if s.gun is not None:
            s.gun = None
            self.phones_changed()

    def gun_frame(self, s: PhoneSession, msg: dict) -> dict:
        """A reload: a still frame of the phone's back camera turned to the TV, and how the phone was turned. The
        stickers in it calibrate the gun. Runs off the event loop (~50 ms). Returns what the phone is told."""
        with self.lock:
            to, state = self.hunt_stage, self.hunt_msg
        q, cam, data = _quat(msg.get("q")), msg.get("cam"), msg.get("jpeg")
        seen, gun = 0, None
        try:
            if q is None or not isinstance(cam, dict) or not isinstance(data, str) or len(data) > FRAME_MAX:
                raise ValueError("bad frame")
            c = {k: _num(cam.get(k), 1, 10_000, 3) for k in ("w", "h", "fx", "fy", "cx", "cy")}
            if None in c.values() or cam.get("rot") not in (0, 90, 180, 270):
                raise ValueError("bad camera")
            g = gunlib.gray_of(base64.b64decode(data, validate=True))
            found = gunlib.detect(g)
            seen = len(found)
            if state is not None:
                gun, seen = gunlib.calibrate(found, state["marks"], gunlib.Camera(rot=cam["rot"], **{
                    k: int(v) if k in ("w", "h") else v for k, v in c.items()}), q)
                seen = max(seen, len(found))
        except (ValueError, OSError, binascii.Error, np.linalg.LinAlgError) as e:   # a bad picture: not reloaded
            self.log(f"phone {s.slot}: reload frame: {e!r}")
        if gun is not None:
            s.gun = gun
            self.phones_changed()
        reply = {"type": "gun_cal", "ok": gun is not None, "seen": seen}
        if to is not None:
            to.put({**reply, "slot": s.slot})
        return {**reply, "c": gun.center} if gun is not None else reply

    # --- the planets (static/planets.js): the page runs the game; phones drive and aim the cannons --------------------
    def planets_update(self, outbox: Outbox, msg: dict) -> None:
        """The planets page's state: kept for phones that join later and passed to every phone with its own line."""
        state = planets_state(msg)
        with self.lock:
            mine, was = self._claim("planets", outbox, msg)
            if not mine:
                return
            self.planets_stage, self.planets_msg = outbox, state
            phones = list(self.phones.values())
        self._taken("planets", was)
        for p in phones:
            if p.outbox is not None:
                p.outbox.put(planets_for(state, p.slot))
        self.games_changed()

    def planets_end(self, outbox: Outbox) -> None:
        """The planets page closed: the phones leave the cannon."""
        with self.lock:
            if self.planets_stage is not outbox:
                return
            self.planets_stage, self.planets_msg = None, None
            phones = list(self.phones.values())
        for p in phones:
            if p.outbox is not None:
                p.outbox.put({"type": "planets", "phase": "off"})
        self.games_changed()

    # --- the turkey race (static/turkeys.js): the page runs the game; the phones are only microphones -------------
    def turkeys_update(self, outbox: Outbox, msg: dict) -> None:
        """The turkey race page's state: kept for phones that join later and passed to every phone with its line
        (app 3.5+ shows which sound the flock needs)."""
        state = turkeys_state(msg)
        with self.lock:
            mine, was = self._claim("turkeys", outbox, msg)
            if not mine:
                return
            self.turkeys_stage, self.turkeys_msg = outbox, state
            phones = list(self.phones.values())
        self._taken("turkeys", was)
        for p in phones:
            if p.outbox is not None:
                p.outbox.put(turkeys_for(state, p.slot))
        self.games_changed()

    def turkeys_end(self, outbox: Outbox) -> None:
        with self.lock:
            if self.turkeys_stage is not outbox:
                return
            self.turkeys_stage, self.turkeys_msg = None, None
            phones = list(self.phones.values())
        for p in phones:
            if p.outbox is not None:
                p.outbox.put({"type": "turkeys", "phase": "off"})
        self.games_changed()

    def phone_turkeys(self, slot: int, msg: dict) -> None:
        """A phone's start button → the turkey race page."""
        with self.lock:
            to = self.turkeys_stage
        if to is not None and msg.get("cmd") in TURKEYS_CMDS:
            to.put({"type": "turkeys_cmd", "slot": slot, "cmd": msg["cmd"]})

    # --- the air hockey (static/hockey.js): the page runs the game; the phones are paddles, the voice a boost ---------
    def hockey_update(self, outbox: Outbox, msg: dict) -> None:
        """The air hockey page's state: kept for phones that join later and passed to every phone with its line."""
        state = hockey_state(msg)
        with self.lock:
            mine, was = self._claim("hockey", outbox, msg)
            if not mine:
                return
            self.hockey_stage, self.hockey_msg = outbox, state
            phones = list(self.phones.values())
        self._taken("hockey", was)
        for p in phones:
            if p.outbox is not None:
                p.outbox.put(hockey_for(state, p.slot))
        self.games_changed()

    def hockey_end(self, outbox: Outbox) -> None:
        with self.lock:
            if self.hockey_stage is not outbox:
                return
            self.hockey_stage, self.hockey_msg = None, None
            phones = list(self.phones.values())
        for p in phones:
            if p.outbox is not None:
                p.outbox.put({"type": "hockey", "phase": "off"})
        self.games_changed()

    def phone_hockey(self, slot: int, msg: dict) -> None:
        """A phone's paddle → the air hockey page: its tilt ("paddle", many a second), the catch button ("grip": held
        or let go, and the point of the ball the hit goes into) or the start button ("hockey": cmd)."""
        with self.lock:
            to = self.hockey_stage
        if to is None:
            return
        kind = msg.get("type")
        if kind == "paddle":
            to.put({"type": "paddle", "slot": slot, "tilt": _num(msg.get("tilt"), -90, 90, 1)})
        elif kind == "grip":
            to.put({"type": "grip", "slot": slot, "on": msg.get("on") is True,
                    "at": _pair(msg.get("at"), -1, 1) or [0.0, 0.0]})
        elif kind == "hockey" and msg.get("cmd") in HOCKEY_CMDS:
            to.put({"type": "hockey_cmd", "slot": slot, "cmd": msg["cmd"]})

    # --- the spectators hear which games are open: a game takes a player's place, and the app joins as one ----------
    def _games_open(self) -> tuple:
        """The open game pages' ids (None: closed); under the lock."""
        msgs = {"race": self.race_msg, "hunt": self.hunt_msg, "planets": self.planets_msg, "turkeys": self.turkeys_msg,
                "hockey": self.hockey_msg}
        return tuple(msgs[name]["id"] or name if msgs[name] else None for name in GAMES)

    @staticmethod
    def _games_msg(open_: tuple) -> dict:
        return {"type": "games", **dict(zip(GAMES, open_))}

    def games_changed(self) -> None:
        """A game page opened or closed (its state comes many times a second: only a change goes out)."""
        with self.lock:
            now = self._games_open()
            if now == self._games_seen:
                return
            self._games_seen = now
            fans = [f.outbox for f in self.fans.values() if f.app >= GAMES_APP and f.outbox is not None]
        msg = self._games_msg(now)
        for o in fans:
            o.put(msg)

    def phone_planets(self, slot: int, msg: dict) -> None:
        """A phone's cannon → the planets page: the joystick or the tilt and the charge ("tank", many a second), a shot
        ("fire") or the start button ("planets": cmd)."""
        with self.lock:
            to = self.planets_stage
        if to is None:
            return
        kind = msg.get("type")
        if kind == "tank":
            to.put({"type": "tank", "slot": slot, "j": _pair(msg.get("j"), -1, 1), "tilt": _pair(msg.get("tilt"), -180, 180, 1),
                    "charge": _num(msg.get("charge"), 0, 1, 3), "rock": msg.get("rock") is True})
        elif kind == "fire":
            tilt, power = _pair(msg.get("tilt"), -180, 180, 1), _num(msg.get("power"), 0, 1, 3)
            if tilt is not None and power is not None:
                to.put({"type": "fire", "slot": slot, "tilt": tilt, "power": power,
                        "what": "rock" if msg.get("what") == "rock" else "shell"})
        elif kind == "planets" and msg.get("cmd") in PLANETS_CMDS:
            to.put({"type": "planets_cmd", "slot": slot, "cmd": msg["cmd"]})

    def leave_stage(self, outbox: Outbox) -> None:
        self.race_end(outbox)
        self.hunt_end(outbox)
        self.planets_end(outbox)
        self.turkeys_end(outbox)
        self.hockey_end(outbox)
        self.vote_close(outbox)
        with self.lock:
            self.listeners.pop(outbox, None)
            self._game_pages.pop(outbox, None)
            self.player_stages.pop(outbox, None)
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
                self.player_stages[stage] = time.monotonic()
                if playing:
                    self.active_stage = stage
                elif self.active_stage is not None and self.active_stage is not stage:
                    return
            have_phones = bool(self.phones)
        self.playback.report(song, float(msg.get("pos", 0)), playing, float(msg.get("mix", 0) or 0),
                             float(msg.get("out_lat", 0) or 0))
        if have_phones:
            self.refs.want(song)          # the song's music for the sync is decoded only when someone sings

    # --- spectators: phones without a microphone -------------------------------------------------------------------
    def join_fan(self, cid: str, name: str, outbox: Outbox | None, app: int = 0) -> FanSession | str:
        with self.lock:
            old = self.fans.pop(cid, None)
            if old is None and len(self.fans) >= MAX_FANS:
                return _("уже подключено {n} зрителей — больше экрану не показать", n=MAX_FANS)
            num = self.fan_nums.get(cid)
            if num is None:
                num = self.fan_nums[cid] = len(self.fan_nums) + 1
            s = FanSession(cid, name, num, outbox, app)
            self.fans[cid] = s
            vote = self.vote.for_voter("fan:" + cid) if self.vote and app >= VOTE_APP else None
            games = self._games_msg(self._games_open()) if app >= GAMES_APP else None
        if vote is not None and outbox is not None:
            outbox.put(vote)
        if games is not None and outbox is not None:     # (sent after "welcome": the queue starts after it)
            outbox.put(games)
        self.phones_changed()
        return s

    def leave_fan(self, s: FanSession) -> None:
        with self.lock:
            if self.fans.get(s.cid) is s:
                del self.fans[s.cid]
        self.phones_changed()

    # --- reactions: a guest's heart, applause, … on the player's screen -------------------------------------------
    def _allow(self, sender: str, kind: str, now: float) -> bool:
        """Under the lock: may this sender send one more of this kind (LIMITS: at once, then a second)?"""
        most, rate = LIMITS[kind]
        left, t = self._allowance.get((sender, kind), (most, now))
        left = min(most, left + (now - t) * rate)
        ok = left >= 1
        self._allowance[(sender, kind)] = (left - 1 if ok else left, now)
        if len(self._allowance) > 400:                 # forget those quiet long enough to be full again
            self._allowance = {k: v for k, v in self._allowance.items() if now - v[1] < 5.0}
        return ok

    def _players(self) -> tuple[dict, Outbox | None]:
        """Under the lock: the player pages, and the one that sounds (the one playing, else the last to report)."""
        pages = dict(self.player_stages)
        loud = self.active_stage if self.active_stage in pages else max(pages, key=pages.get, default=None)
        return pages, loud

    def react(self, sender: str, kind: str, name: str, color: str | None = None) -> bool:
        """A guest's reaction → every player page ("react"); the one that plays the music (else the last to report)
        also sounds it. sender: who it is for the rate limit (a phone's id, a guest's address). False: no player page
        is open, the kind is unknown or the sender is over its rate."""
        if kind not in REACTS:
            return False
        with self.lock:
            if not self._allow(sender, "react", time.monotonic()):
                return False
            pages, loud = self._players()
        for o in pages:
            o.put({"type": "react", "kind": kind, "name": name, "color": color, "sound": o is loud})
        return bool(pages)

    def fan(self, sender: str, who: str, name: str, color: str | None, msg: dict) -> bool:
        """A spectator's (or a microphone's) shaker hit, applause by shaking or lighter → the player pages ("fan").
        who: how the page knows that phone ("f3": a spectator, "p1": a microphone)."""
        kind = msg.get("type")
        if kind == "shake":
            out = {"what": "shake", "s": _num(msg.get("s"), 0, 1, 2) or 0}
        elif kind == "cheer":
            e = _num(msg.get("e"), 0, 1, 2)
            if e is None:
                return False
            out = {"what": "cheer", "e": e}
        elif kind == "light":
            on = msg.get("on") is True
            a = _num(msg.get("a"), -90, 90, 1)
            out = {"what": "light", "on": on and a is not None, "a": a if on else None}
        else:
            return False
        stop = (kind == "cheer" and out["e"] == 0) or (kind == "light" and not out["on"])   # an end always goes
        with self.lock:
            if not stop and not self._allow(sender, kind, time.monotonic()):
                return False
            pages, loud = self._players()
        for o in pages:
            o.put({"type": "fan", "id": who, "name": name, "color": color, **out, "sound": o is loud})
        return bool(pages)

    # --- the room's rating: 1–5 stars for the song that just ended ---------------------------------------------------
    def _voters(self, v: Vote) -> int:
        """Under the lock: who can vote — the spectators, the microphones that did not sing (an app that can), the
        /party pages that asked lately — or at least those who did."""
        now = time.monotonic()
        self.guests = {g: t for g, t in self.guests.items() if now - t < VOTE_SEEN}
        k = (sum(1 for f in self.fans.values() if f.app >= VOTE_APP) + len(self.guests) +
             sum(1 for p in self.phones.values() if p.app >= VOTE_APP and p.slot not in v.sang))
        return max(k, len(v.votes))

    def _voter_boxes(self, v: Vote) -> list[tuple[Outbox, str, int | None]]:
        """Under the lock: the outboxes of the phones whose app can vote, each with its voter key and slot."""
        return ([(p.outbox, "phone:" + p.cid, p.slot) for p in self.phones.values()
                 if p.outbox is not None and p.app >= VOTE_APP] +
                [(f.outbox, "fan:" + f.cid, None) for f in self.fans.values()
                 if f.outbox is not None and f.app >= VOTE_APP])

    def vote_open(self, stage: Outbox, msg: dict) -> bool:
        """A song ended on this player page: the room rates it. msg["singers"]: [{"slot", "name"}] who sang into the
        phones. Nobody can vote → the page is told "skip" (and goes on as without a vote)."""
        song = int(msg["song"])
        singers: list[str] = []
        sang: set[int] = set()
        for x in msg.get("singers") if isinstance(msg.get("singers"), list) else ():
            if not isinstance(x, dict):
                continue
            slot = _num(x.get("slot"), 0, MAX_PHONES)
            if slot:
                sang.add(slot)
            name = str(x.get("name") or "").strip()[:40]
            if name and len(singers) < MAX_PHONES:
                singers.append(name)
        title = self.title(song) or ""
        self.vote_close(None)                          # one at a time: an earlier one (another page's) ends
        with self.lock:
            self._vote_seq += 1
            v = Vote(f"v{self._vote_seq}", song, title, singers, sang, stage)
            k = self._voters(v)
            if k:
                self.vote = v
                boxes = self._voter_boxes(v)
        if not k:
            stage.put({"type": "vote", "phase": "skip"})
            return False
        stage.put({"type": "vote", "phase": "open", "id": v.id, "left": VOTE_S, "voters": k, **v.tally()})
        for o, key, slot in boxes:
            o.put(v.for_voter(key, slot))
        return True

    def vote_cast(self, voter: str, slot: int | None, vid, stars) -> bool:
        """A voter's stars (again: changes them). slot: a microphone's — its singer does not rate itself. False: not
        that vote open, a singer, not 1–5, too often."""
        if isinstance(stars, bool) or not isinstance(stars, int) or not 1 <= stars <= 5:
            return False
        now = time.monotonic()
        with self.lock:
            v = self.vote
            if v is None or v.id != vid or (slot is not None and slot in v.sang) or now > v.until + VOTE_LATE:
                return False
            if not self._allow(voter, "vote", now):
                return False
            v.votes[voter] = stars
            out = {"type": "vote", "phase": "tally", "id": v.id, "voters": self._voters(v), **v.tally()}
        v.stage.put(out)
        return True

    def vote_close(self, stage: Outbox | None) -> None:
        """The vote ends — its page ends it or leaves (stage None: whichever is open): the result to the page and to
        the phones."""
        with self.lock:
            v = self.vote
            if v is None or (stage is not None and v.stage is not stage):
                return
            self.vote = None
            t = v.tally()
            self.vote_last = {"id": v.id, "title": v.title, "n": t["n"], "avg": t["avg"], "at": time.monotonic()}
            boxes = self._voter_boxes(v)
        v.stage.put({"type": "vote", "phase": "closed", "id": v.id, **t})
        for o, _key, _slot in boxes:
            o.put({"type": "vote", "phase": "closed", "id": v.id, "n": t["n"], "avg": t["avg"]})

    def vote_guest(self, guest: str) -> dict:
        """A /party page asks (every few seconds; from now on it counts as one who can vote): the vote that is open
        (with its own stars, 0: none yet), else the last result for a while."""
        key = "guest:" + guest
        now = time.monotonic()
        with self.lock:
            self.guests[key] = now
            v = self.vote
            late = v is not None and now > v.until + VOTE_LATE
            if v is not None and not late:
                return {"id": v.id, "title": v.title, "singers": v.singers,
                        "left": round(max(0.0, v.until - now), 1), "mine": v.votes.get(key, 0)}
        if late:                                       # its page never closed it (it hangs, its timer is asleep)
            self.vote_close(None)
        with self.lock:
            last = self.vote_last if self.vote_last and now - self.vote_last["at"] < VOTE_KEEP else None
        return {"id": None, "last": None if last is None else {k: last[k] for k in ("id", "title", "n", "avg")}}

    def broadcast(self, msg: dict) -> None:
        with self.lock:
            stages = list(self.stages)
        for o in stages:
            o.put(msg)

    def phones_msg(self) -> dict:
        with self.lock:
            lst = sorted((p.info() for p in self.phones.values()), key=lambda d: d["slot"])
            fans = len(self.fans)
        keys = ("slot", "name", "color", "connected", "synced", "level", "wheel", "tone", "gun", "cal", "planets",
                "hockey")
        return {"type": "phones", "list": [{k: d[k] for k in keys} for d in lst], "fans": fans}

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
            fans = sorted(({"num": f.num, "name": f.name, "app": f.app} for f in self.fans.values()),
                          key=lambda d: d["num"])
            stages = len(self.stages)
        with self.refs.lock:
            refs = {**{s: "ready" for s in self.refs.songs}, **{s: "loading" for s in self.refs.loading},
                    **{s: "error: " + e[0] for s, e in self.refs.errors.items()}}
        return {"stages": stages, "phones": phones, "fans": fans, "refs": refs,
                "playback": None if rep is None else {"song": rep.song, "playing": rep.playing,
                                                       "pos": round(rep.pos, 2), "mix": rep.mix,
                                                       "age_s": round(time.monotonic() - rep.t, 2)}}

    def close(self) -> None:
        with self.lock:
            phones = list(self.phones.values())
            self.phones.clear()
        for p in phones:
            p.close()
