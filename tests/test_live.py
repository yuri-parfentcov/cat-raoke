"""Phones as microphones: pitch, sync, protocol."""
import json
import struct
import time

import numpy as np
import pytest
from scipy.signal import lfilter, resample_poly

from karaoke.live import hub as H
from karaoke.live import pitch as P
from karaoke.live import routes as R
from karaoke.live import sync as S

RATE = 16000


def voice(f0, seconds, rate=RATE, vibrato=0.0, amp=0.3):
    t = np.arange(int(seconds * rate)) / rate
    ph = 2 * np.pi * np.cumsum(f0 * (1 + vibrato * np.sin(2 * np.pi * 5.5 * t))) / rate
    return amp * sum(np.sin(k * ph) / k for k in range(1, 6))


def music(rng, seconds, rate=RATE):
    """Broadband, changing, like a mix: filtered noise with a moving envelope and some chords."""
    n = int(seconds * rate)
    x = lfilter([1.0], [1.0, -0.9], rng.standard_normal(n))
    env = 0.5 + 0.5 * np.abs(np.sin(2 * np.pi * np.arange(n) / rate * 1.7))
    t = np.arange(n) / rate
    chords = sum(np.sin(2 * np.pi * f * t) for f in (196, 247, 294)) * 0.3
    x = x * env + chords
    return (0.2 * x / np.std(x)).astype(np.float32)


# --- pitch -------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("f0", [82.4, 110.0, 196.0, 261.6, 440.0, 698.5])
def test_yin_finds_the_pitch(f0):
    x = voice(f0, 0.2)
    frames = np.stack([x[i:i + P.WIN] for i in range(0, 1600, 160)])
    f, ap = P.yin(frames)
    assert np.all(np.abs(P.hz_to_midi(f) - P.hz_to_midi(f0)) < 0.1)


def test_tracker_hears_the_voice_not_the_music():
    rng = np.random.default_rng(1)
    bleed = 0.05 * music(rng, 4.0)                            # ≈ −30 dBFS of music around the phone
    x = bleed.copy()
    x[RATE:3 * RATE] += voice(220.0, 2.0, amp=0.4)            # sung 1..3 s
    tr, vo = P.PitchTracker(), P.Voice()                      # before the sync: no reference, the quiet-level gate
    out = []
    for i in range(0, len(x), 320):                           # 20 ms messages
        out += [(kc, vo.push(m, db), db) for kc, m, db in tr.feed(x[i:i + 320], i)]
    k = np.array([o[0] for o in out])
    sung = np.array([o[1] is not None for o in out])
    inside = (k > 1.15 * RATE) & (k < 2.85 * RATE)
    outside = (k > 0.3 * RATE) & (k < 0.9 * RATE) | (k > 3.2 * RATE)
    assert sung[inside].mean() > 0.95 and sung[outside].mean() < 0.05
    m = np.array([o[1] for o in out if o[1] is not None])
    assert np.median(np.abs(m - P.hz_to_midi(220.0))) < 0.2
    assert np.all(np.diff(k) == P.HOP)                        # one frame per 10 ms, stream positions


def test_voice_with_the_music_reference():
    """After the sync: the music's own level says how loud the music alone is at each moment. A long phrase stays
    sung (no creeping quiet level), the music alone is not taken for a voice, even where it gets loud."""
    rng = np.random.default_rng(3)
    mus = music(rng, 14.0)
    mus[6 * RATE:9 * RATE] *= 4.0                              # a loud passage (+12 dB), nobody sings
    x = 0.05 * mus
    x[RATE:5 * RATE] += voice(196.0, 4.0, amp=0.12)          # a 4 s phrase, only ~8 dB over the music
    x[10 * RATE:13 * RATE] += voice(247.0, 3.0, amp=0.12)
    ref = 0.3 * mus                                          # the server's copy: same music, its own scale
    tr, vo = P.PitchTracker(), P.Voice()
    out = []
    for i in range(0, len(x), 640):
        for kc, m, db in tr.feed(x[i:i + 640], i):
            seg = ref[max(0, kc - P.W // 2):kc + P.W // 2]
            out.append((kc, vo.push(m, db, float(10 * np.log10(np.mean(seg ** 2) + 1e-12)))))
    k = np.array([o[0] for o in out]) / RATE
    sung = np.array([o[1] is not None for o in out])
    assert sung[(k > 2.2) & (k < 4.9)].mean() > 0.9           # the whole phrase, after the first second's learning
    assert sung[(k > 10.2) & (k < 12.9)].mean() > 0.9
    assert sung[(k > 6.1) & (k < 8.9)].mean() < 0.03          # the loud music alone
    assert sung[(k > 5.6) & (k < 5.9) | (k > 13.5)].mean() < 0.03


def test_tracker_restarts_after_a_gap():
    tr = P.PitchTracker()
    a = tr.feed(voice(220, 0.5).astype(np.float32), 0)
    b = tr.feed(voice(220, 0.5).astype(np.float32), 20000)    # samples 8000..19999 never came
    assert a and b and b[0][0] >= 20000


# --- sync --------------------------------------------------------------------------------------------------------

def test_playback_follows_play_pause_seek():
    pb = S.Playback()
    pb.report(7, 10.0, True, t=100.0)
    pb.report(7, 12.0, False, t=102.0)                        # paused at 12
    pb.report(7, 40.0, True, out_lat=0.05, t=105.0)           # seeked to 40 and playing
    assert pb.at(99.0) is None
    assert pb.at(101.5)[1] == pytest.approx(11.5)
    assert pb.at(103.0) is None
    assert pb.at(106.0)[1] == pytest.approx(40.95)


def test_phone_clock_from_pongs():
    rng = np.random.default_rng(2)
    clk = S.PhoneClock()
    true_off = 1234.567                                       # server time of stream index 0
    for i in range(40):
        t_send = 2000.0 + i * 0.25
        up, down = rng.uniform(0.002, 0.03, 2)                # Wi-Fi jitter, both ways
        k_now = (t_send + up - true_off) * RATE
        clk.pong(k_now, t_send, t_send + up + down)
    assert clk.server_time(0) == pytest.approx(true_off, abs=0.004)


def simulate(delay, prior_err, seconds=20.0, drift_ppm=0.0, seed=3, mic_music_db=-26.0):
    """Song music `ref`; the phone hears it `delay` s late (plus a voice on top); the prior is off by prior_err.
    Returns the tracker after feeding a measurement every second."""
    rng = np.random.default_rng(seed)
    ref = music(rng, seconds + 4)
    d = int(delay * RATE)
    heard = np.concatenate((np.zeros(d, np.float32), ref))[:len(ref)]
    if drift_ppm:
        heard = resample_poly(heard, 1_000_000, int(1_000_000 * (1 + drift_ppm * 1e-6)))[:len(ref)]
    mic = heard * 10 ** (mic_music_db / 20) * 5
    # someone sings over most of it, much louder than the music
    for s in np.arange(1.0, seconds, 2.5):
        a = int(s * RATE)
        mic[a:a + int(1.8 * RATE)] += voice(rng.uniform(150, 400), 1.8, vibrato=0.01)[:len(mic) - a]
    mic += 0.002 * rng.standard_normal(len(mic))
    tr = S.SyncTracker()
    n = int(tr.WINDOW_S * RATE)
    for end in np.arange(4.0, seconds, 1.0):
        k1 = int(end * RATE)
        k0 = k1 - n
        prior_start = k0 / RATE + prior_err                    # where the coarse layers think x[0] is in the song
        tr.measure(mic[k0:k1], prior_start, ref)
    return tr


def test_sync_finds_the_unreported_delay():
    tr = simulate(delay=0.27, prior_err=0.0)
    assert tr.locked and tr.residual == pytest.approx(-0.27, abs=0.001)


def test_sync_survives_a_wrong_prior_and_drift():
    # the prior thinks the phone is 0.4 s further on than it is; the phone's clock runs 100 ppm fast
    tr = simulate(delay=0.15, prior_err=0.4, drift_ppm=100, seconds=25)
    assert tr.locked and tr.residual == pytest.approx(-0.55, abs=0.004)


def test_sync_does_not_lock_on_silence():
    rng = np.random.default_rng(4)
    ref = music(rng, 12)
    tr = S.SyncTracker()
    noise = 0.01 * rng.standard_normal(12 * RATE).astype(np.float32)       # the phone hears no music at all
    for end in range(4, 11):
        tr.measure(noise[(end - 3) * RATE:end * RATE], end - 3.0, ref)
    assert not tr.locked


def test_sync_follows_a_changed_delay():
    tr = simulate(delay=0.10, prior_err=0.0, seconds=14)
    assert tr.locked and tr.residual == pytest.approx(-0.10, abs=0.001)
    # other speakers now: 0.15 s more — past the narrow window, so it unlocks after a few misses and finds the new one
    rng = np.random.default_rng(3)
    ref = music(rng, 30)
    d = int(0.25 * RATE)
    mic = 0.25 * np.concatenate((np.zeros(d, np.float32), ref))[:len(ref)]
    for end in np.arange(4.0, 29.0, 1.0):
        k1 = int(end * RATE)
        tr.measure(mic[k1 - 3 * RATE:k1], (k1 - 3 * RATE) / RATE, ref)
    assert tr.locked and tr.residual == pytest.approx(-0.25, abs=0.002)


# --- protocol ----------------------------------------------------------------------------------------------------

@pytest.fixture
def client():
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    app = FastAPI()
    app.include_router(R.router)
    R.HUB = H.Hub(lambda song: None, lambda song: f"Song {song}")
    with TestClient(app) as c:
        yield c
    R.HUB.close()
    R.HUB = None


def hello(ws, cid="a", rate=RATE, name="Pixel", **more):
    ws.send_text(json.dumps({"type": "hello", "proto": 1, "id": cid, "name": name, "rate": rate, **more}))
    return json.loads(ws.receive_text())


def test_phone_joins_and_stage_sees_it(client):
    with client.websocket_connect("/ws/stage") as stage:
        assert json.loads(stage.receive_text()) == {"type": "phones", "list": [], "fans": 0}
        with client.websocket_connect("/ws/phone") as ph:
            w = hello(ph)
            assert w["type"] == "welcome" and w["slot"] == 1 and w["name"] == "Pixel"
            msg = json.loads(stage.receive_text())
            assert msg["type"] == "phones" and msg["list"][0]["slot"] == 1
            ping = json.loads(ph.receive_text())
            assert ping["type"] == "ping"
            ph.send_text(json.dumps({"type": "pong", "s": ping["s"], "k": 0}))
            ph.send_bytes(struct.pack("<q", 0) + (np.zeros(320, "<i2")).tobytes())
        stage.send_text(json.dumps({"type": "playback", "song": 5, "pos": 1.0, "playing": True}))
        stage.send_text("not json")                                       # ignored, the stage stays
        stage.send_text(json.dumps({"type": "playback", "song": 5, "pos": 1.5, "playing": True}))
    st = client.get("/api/live").json()
    # the stage may have closed already: a page that leaves while playing is carried on by a few ms
    assert st["playback"]["song"] == 5 and st["playback"]["pos"] == pytest.approx(1.5, abs=0.5)


def test_phone_with_wrong_rate_is_told_why(client):
    with client.websocket_connect("/ws/phone") as ph:
        msg = hello(ph, rate=44100)
        assert msg["type"] == "error" and "16000" in msg["error"]


def test_slots_are_kept_and_limited(client):
    socks = [client.websocket_connect("/ws/phone") for _ in range(5)]
    try:
        got = [hello(socks[i].__enter__(), cid=f"p{i}") for i in range(5)]
        assert [g.get("slot") for g in got[:4]] == [1, 2, 3, 4]
        assert got[4]["type"] == "error"
    finally:
        for s in socks:
            try:
                s.__exit__(None, None, None)
            except Exception:  # noqa: BLE001 — the refused one is already closed by the server
                pass
    # the phone that had slot 3 comes back and gets it again, even though slot 1 is free too
    with client.websocket_connect("/ws/phone") as ph:
        assert hello(ph, cid="p2")["slot"] == 3


def test_warmup_page_hears_a_phone_without_a_song(client):
    """The warm-up page listens to a phone: "voice" frames with the plain pitch, stamped with the server's clock."""
    with client.websocket_connect("/ws/stage") as stage:
        stage.receive_text()                                              # phones: []
        with client.websocket_connect("/ws/phone") as ph:
            assert hello(ph)["slot"] == 1
            stage.send_text(json.dumps({"type": "listen", "slot": 1}))
            ping = json.loads(ph.receive_text())
            ph.send_text(json.dumps({"type": "pong", "s": ping["s"], "k": 0}))
            tone = (0.3 * 32767 * np.sin(2 * np.pi * 220.0 * np.arange(RATE) / RATE)).astype("<i2")
            for k in range(0, RATE, 320):                                 # 1 s of A3, 20 ms a message
                ph.send_bytes(struct.pack("<q", k) + tone[k:k + 320].tobytes())
            frames, now = [], None
            for _ in range(40):
                msg = json.loads(stage.receive_text())
                if msg["type"] == "voice":
                    assert msg["slot"] == 1
                    frames += msg["f"]
                    now = msg["now"]
                    if len(frames) >= 60:
                        break
            assert len(frames) >= 60
            midi = [f[1] for f in frames if f[1] is not None]
            assert len(midi) > 0.8 * len(frames) and np.median(midi) == pytest.approx(57.0, abs=0.2)
            # stamped on the server's clock by the phone's stream: sample 0 ≈ the ping, then 10 ms a frame
            assert frames[0][0] == pytest.approx(ping["s"], abs=0.2) and now >= ping["s"]
            assert np.diff([f[0] for f in frames]) == pytest.approx(0.01, abs=0.002)
            assert R.HUB.voice_wanted(1)
            for _ in range(40):                                           # the phone is told the warm-up listens
                msg = json.loads(ph.receive_text())
                if msg["type"] == "status":
                    assert msg["warmup"] is True and msg["playing"] is False
                    break
            else:
                pytest.fail("no status")
            stage.send_text(json.dumps({"type": "listen", "off": True}))
            stage.send_text(json.dumps({"type": "listen", "slot": 1, "off": True}))
            for _ in range(20):                                           # the socket's messages are handled in order
                if not R.HUB.voice_wanted(1):
                    break
                stage.send_text(json.dumps({"type": "noop"}))
            assert not R.HUB.voice_wanted(1)


# --- the race (static/race.js): phones as steering wheels -------------------------------------------------------

def until(ws, kind, n=60):
    """The next message of this type (pings and status in between are skipped)."""
    for _ in range(n):
        msg = json.loads(ws.receive_text())
        if msg.get("type") == kind:
            return msg
    pytest.fail(f"no {kind}")


def test_race_state_is_cleaned():
    st = H.race_state({"phase": "nope", "note": 60.4, "next": "x", "laps": "x", "id": "p" * 99,
                       "players": {"1": {"lap": 2, "gas": 1.7, "cents": -12.4, "done": 1, "rpm": 1e6}, "9": {}, "x": {},
                                   "2": "y"}})
    assert st["phase"] == "lobby" and st["note"] == 60 and st["next"] is None and st["laps"] == 3
    assert len(st["id"]) == 40 and list(st["players"]) == [1] and st["n"] == 1
    assert st["players"][1] == {"lap": 2, "place": None, "gas": 1.0, "cents": -12, "done": True, "rpm": 9000}
    assert H.race_for(st, 1)["me"]["lap"] == 2 and H.race_for(st, 3)["me"] is None
    assert "players" not in H.race_for(st, 1)
    assert H.race_state({"laps": 0})["laps"] == 1 and H.race_state({"players": [1, 2]})["players"] == {}
    assert st["tone"] is None and H.race_state({"tone": [3, 60.4]})["tone"] == [3, 60]   # the phones play the note
    assert H.race_for(H.race_state({"tone": [3, 60]}), 1)["tone"] == [3, 60]
    for bad in ([3], [True, 60], ["3", 60], [3, 200], [-1, 60], {"id": 3}):
        assert H.race_state({"tone": bad})["tone"] is None


def test_race_page_and_phones(client):
    """The race page tells the phones the note and their line; the phones' wheels and start buttons come back to it;
    the page listens to every phone without the phones saying "warm-up"; closing it lets the phones go."""
    with client.websocket_connect("/ws/stage") as stage:
        until(stage, "phones")
        stage.send_text(json.dumps({"type": "listen", "slot": None, "for": "race"}))
        stage.send_text(json.dumps({"type": "race", "id": "pg1", "phase": "lobby", "note": 57, "laps": 3,
                                    "players": {"1": {"lap": 1, "place": 0, "gas": 0.5, "cents": 20}}}))
        with client.websocket_connect("/ws/phone") as ph:
            assert hello(ph)["slot"] == 1
            race = until(ph, "race")                                       # the race already on: told at once
            assert race["id"] == "pg1" and race["phase"] == "lobby" and race["note"] == 57
            assert race["me"] == {"lap": 1, "place": 0, "gas": 0.5, "cents": 20, "done": False, "rpm": None}
            ph.send_text(json.dumps({"type": "steer", "a": 3, "dir": -1}))
            assert until(stage, "steer") == {"type": "steer", "slot": 1, "a": 1.0, "dir": -1}
            ph.send_text(json.dumps({"type": "steer", "a": "left"}))       # nonsense is dropped, the socket stays
            ph.send_text(json.dumps({"type": "steer", "a": -0.25}))
            assert until(stage, "steer") == {"type": "steer", "slot": 1, "a": -0.25, "dir": 1}
            ph.send_text(json.dumps({"type": "race", "cmd": "explode"}))   # unknown commands are not passed on
            ph.send_text(json.dumps({"type": "race", "cmd": "start"}))
            assert until(stage, "race_cmd") == {"type": "race_cmd", "slot": 1, "cmd": "start"}
            stage.send_text(json.dumps({"type": "race", "id": "pg1", "phase": "run", "note": 62, "next": 55,
                                        "next_in": 3.04, "players": {"1": {"lap": 2, "place": 1}}}))
            race = until(ph, "race")
            assert race["phase"] == "run" and race["next"] == 55 and race["next_in"] == 3.0 and race["me"]["lap"] == 2
            assert R.HUB.voice_wanted(1) and not R.HUB.voice_wanted(1, "warmup")
            assert until(ph, "status")["warmup"] is False
            stage.send_text(json.dumps({"type": "race", "phase": "off"}))
            assert until(ph, "race") == {"type": "race", "phase": "off"}
            ph.send_text(json.dumps({"type": "steer", "a": 0.5}))          # no race page: goes nowhere
            stage.send_text(json.dumps({"type": "race", "id": "pg2", "phase": "lobby"}))
            assert until(ph, "race")["id"] == "pg2"
        with client.websocket_connect("/ws/phone") as ph:
            assert hello(ph, cid="b")["slot"] == 2
            assert until(ph, "race")["me"] is None                         # not in the page's list: watches
    # the page closed: nobody is told about a race any more
    assert R.HUB.race_stage is None and R.HUB.race_msg is None


def test_closing_the_race_page_releases_the_phones(client):
    with client.websocket_connect("/ws/phone") as ph:
        assert hello(ph)["slot"] == 1
        with client.websocket_connect("/ws/stage") as stage:
            until(stage, "phones")
            stage.send_text(json.dumps({"type": "race", "id": "pg", "phase": "lobby", "players": {}}))
            assert until(ph, "race")["me"] is None
        assert until(ph, "race") == {"type": "race", "phase": "off"}


def test_the_race_page_knows_which_phones_have_a_wheel(client):
    """An app before 1.5 says no version and has no wheel: the race page tells its owner to update it."""
    with client.websocket_connect("/ws/stage") as stage:
        until(stage, "phones")
        with client.websocket_connect("/ws/phone") as old, client.websocket_connect("/ws/phone") as new:
            assert hello(old, cid="old")["slot"] == 1
            assert hello(new, cid="new", app=10)["slot"] == 2
            for _i in range(10):
                lst = until(stage, "phones")["list"]
                if len(lst) == 2:
                    break
            assert [(p["slot"], p["wheel"], p["tone"]) for p in lst] == [(1, False, False), (2, True, True)]
        with client.websocket_connect("/ws/phone") as odd:
            assert hello(odd, cid="odd", app="6")["type"] == "welcome"          # nonsense: as if it said nothing
            assert [p["app"] for p in R.HUB.status()["phones"]] == [0]


def test_the_phones_own_note_is_not_taken_for_the_voice(client):
    """App 1.9 plays the race's note from its speaker and says where it falls in its stream: its own microphone hears it
    loud and clear, and that is not the singer — those frames (with a margin for the speaker and the room) are no voice."""
    with client.websocket_connect("/ws/stage") as stage:
        stage.receive_text()                                              # phones: []
        with client.websocket_connect("/ws/phone") as ph:
            assert hello(ph, app=10)["slot"] == 1
            stage.send_text(json.dumps({"type": "listen", "slot": None, "for": "race"}))
            ping = json.loads(ph.receive_text())
            ph.send_text(json.dumps({"type": "pong", "s": ping["s"], "k": 0}))
            ph.send_text(json.dumps({"type": "tone", "k": RATE, "n": RATE // 2}))   # 1.0 … 1.5 s
            ph.send_text(json.dumps({"type": "tone", "k": "x", "n": RATE}))        # nonsense: ignored
            sound = (0.3 * 32767 * np.sin(2 * np.pi * 220.0 * np.arange(3 * RATE) / RATE)).astype("<i2")
            for k in range(0, 3 * RATE, 320):
                ph.send_bytes(struct.pack("<q", k) + sound[k:k + 320].tobytes())
            frames = []
            for _ in range(80):
                msg = json.loads(stage.receive_text())
                if msg["type"] == "voice":
                    frames += msg["f"]
                    if len(frames) >= 280:
                        break
            m = [f[1] for f in frames]
            assert all(x == pytest.approx(57.0, abs=0.2) for x in m[20:90])     # the singer …
            assert all(x is None for x in m[100:190])                           # … the phone's note and its echo …
            assert all(x == pytest.approx(57.0, abs=0.2) for x in m[205:280])   # … the singer again
            assert len(R.HUB.phones["a"].tones) == 1


def test_the_engine_hum_is_not_taken_for_the_voice(client):
    """App 1.7 vibrates all through the race (the engine) and its own microphone hears the motor. While the engine runs,
    a voice must be clearly above the hum, measured as the quiet end of the levels: the motor alone is no note."""
    def tone(hz, amp, sec):
        return (amp * 32767 * np.sin(2 * np.pi * hz * np.arange(int(sec * RATE)) / RATE)).astype("<i2")

    with client.websocket_connect("/ws/stage") as stage:
        stage.receive_text()                                              # phones: []
        with client.websocket_connect("/ws/phone") as ph:
            assert hello(ph, app=8)["slot"] == 1
            stage.send_text(json.dumps({"type": "listen", "slot": None, "for": "race"}))
            ping = json.loads(ph.receive_text())
            ph.send_text(json.dumps({"type": "pong", "s": ping["s"], "k": 0}))
            hum = tone(174.6, 0.01, 3.0)                                  # ≈ −43 dB, F3: a motor near a note
            sound = hum.copy()
            sound[2 * RATE:] += tone(220.0, 0.3, 1.0)                     # then a voice (A3) over it
            k = 0
            for k in range(0, RATE // 2, 320):                            # 0.5 s, no engine yet
                ph.send_bytes(struct.pack("<q", k) + sound[k:k + 320].tobytes())
            ph.send_text(json.dumps({"type": "engine", "on": True}))
            for k in range(RATE // 2, 3 * RATE, 320):
                ph.send_bytes(struct.pack("<q", k) + sound[k:k + 320].tobytes())
            frames = []
            for _ in range(80):
                msg = json.loads(stage.receive_text())
                if msg["type"] == "voice":
                    frames += msg["f"]
                    if len(frames) >= 280:
                        break
            m = [f[1] for f in frames]
            assert np.median([x for x in m[:40] if x is not None]) == pytest.approx(53.0, abs=0.3)   # the hum: a note
            assert all(x is None for x in m[160:190])                    # the engine runs: the hum is no voice …
            voice = [x for x in m[210:280] if x is not None]
            assert len(voice) > 60 and np.median(voice) == pytest.approx(57.0, abs=0.2)   # … the singer is
            ph.send_text(json.dumps({"type": "engine", "on": False}))
            for _ in range(20):
                if R.HUB.status()["phones"] and not R.HUB.phones["a"].engine_until:
                    break
                ph.send_text(json.dumps({"type": "noop"}))
            assert R.HUB.phones["a"].engine_until == 0 and R.HUB.phones["a"].engine_floor is None


# --- the planets (static/planets.js): phones drive and aim cannons ----------------------------------------------

def test_planets_state_is_cleaned():
    st = H.planets_state({
        "phase": "x", "id": "p" * 99, "round": 2, "rounds": 0, "left": 1e9,
        "map": {"a": 1.7, "planets": [[0, 1, 0.37, 1, 0], [1.7, 0, 0.37, 9, 1], [1, "a", 1, 1, 1], "x"],
                "tanks": [[1, 0.2, 0.8, 100], [0, 1.5, 0.2, 55.4], [5, 0, 0, 1]], "rocks": [[0.9, 0.5, 0.042]] * 30},
        "players": {"1": {"hp": 70.6, "max": 100, "wins": 1, "rocks": 2, "reload": 1.234, "alive": 1,
                          "aim": {"az": -30.04, "el": 45, "power": 0.555, "path": [[0.2, 0.8], [0.3, "y"], [9, 9], [0.4, 0.7]]}},
                    "2": {"hp": 0, "aim": "nope"}, "9": {}, "x": {}}})
    assert st["phase"] == "lobby" and len(st["id"]) == 40 and st["rounds"] == 1 and st["left"] == 3600
    m = st["map"]
    assert m["a"] == 1.7 and len(m["planets"]) == 2 and m["planets"][1][3] == 4          # an owner past 4: clamped
    assert m["tanks"] == [[1, 0.2, 0.8, 100], [0, 1.5, 0.2, 55], [4, 0, 0, 1]] and len(m["rocks"]) == 24
    me = st["players"][1]
    assert me["hp"] == 71 and me["reload"] == 1.2 and me["alive"] is True and me["place"] is None
    assert me["aim"] == {"az": -30.0, "el": 45.0, "power": 0.56, "path": [[0.2, 0.8], [6.0, 3.0], [0.4, 0.7]]}   # clamped; bad: out
    assert st["players"][2]["aim"] is None and st["n"] == 2
    out = H.planets_for(st, 1)
    assert out["type"] == "planets" and out["me"]["hp"] == 71 and "players" not in out and out["map"] == m
    assert H.planets_for(st, 3)["me"] is None
    assert H.planets_state({"map": "x"})["map"] == {"a": 1.778, "planets": [], "tanks": [], "rocks": []}


def test_planets_page_and_phones(client):
    """The planets page tells the phones the map and their line; their joysticks, tilts, shots and start buttons come
    back to it; closing it releases them."""
    with client.websocket_connect("/ws/stage") as stage:
        until(stage, "phones")
        stage.send_text(json.dumps({"type": "planets", "id": "pg1", "phase": "lobby", "round": 0, "rounds": 3,
                                    "map": {"a": 1.8, "planets": [[0, 1, 0.37, 1, 0], [1.8, 0, 0.37, 0, 1]],
                                            "tanks": [[1, 0.15, 0.85, 100]], "rocks": []},
                                    "players": {"1": {"hp": 100, "max": 100, "wins": 0, "rocks": 2, "alive": True}}}))
        with client.websocket_connect("/ws/phone") as ph:
            assert hello(ph, app=21)["slot"] == 1
            st = until(ph, "planets")                                    # the game already on: told at once
            assert st["id"] == "pg1" and st["map"]["planets"][0] == [0, 1, 0.37, 1, 0] and st["me"]["hp"] == 100
            lst = until(stage, "phones")["list"]
            assert lst[0]["planets"] is True
            ph.send_text(json.dumps({"type": "tank", "j": [0.5, 2], "tilt": None, "charge": None}))
            assert until(stage, "tank") == {"type": "tank", "slot": 1, "j": [0.5, 1], "tilt": None, "charge": None,
                                            "rock": False}
            ph.send_text(json.dumps({"type": "tank", "j": None, "tilt": [10.04, -5], "charge": 0.4, "rock": True}))
            assert until(stage, "tank") == {"type": "tank", "slot": 1, "j": None, "tilt": [10.0, -5.0], "charge": 0.4,
                                            "rock": True}
            ph.send_text(json.dumps({"type": "fire", "tilt": [1, 2]}))   # no power: not a shot
            ph.send_text(json.dumps({"type": "fire", "tilt": [12, 20], "power": 0.7, "what": "rock"}))
            assert until(stage, "fire") == {"type": "fire", "slot": 1, "tilt": [12.0, 20.0], "power": 0.7, "what": "rock"}
            ph.send_text(json.dumps({"type": "fire", "tilt": [12, 20], "power": 3, "what": "nuke"}))
            assert until(stage, "fire")["what"] == "shell"
            ph.send_text(json.dumps({"type": "planets", "cmd": "explode"}))
            ph.send_text(json.dumps({"type": "planets", "cmd": "start"}))
            assert until(stage, "planets_cmd") == {"type": "planets_cmd", "slot": 1, "cmd": "start"}
            stage.send_text(json.dumps({"type": "planets", "id": "pg1", "phase": "run", "round": 1, "rounds": 3,
                                        "left": 170, "map": {}, "players": {}}))
            st = until(ph, "planets")
            assert st["phase"] == "run" and st["left"] == 170 and st["me"] is None       # not in this game: watches
            stage.send_text(json.dumps({"type": "planets", "phase": "off"}))
            assert until(ph, "planets") == {"type": "planets", "phase": "off"}
            ph.send_text(json.dumps({"type": "fire", "tilt": [0, 0], "power": 0.5}))      # no page: goes nowhere
            stage.send_text(json.dumps({"type": "planets", "id": "pg2", "phase": "lobby"}))
            assert until(ph, "planets")["id"] == "pg2"
    # the page closed: nobody is told about the game any more
    assert R.HUB.planets_stage is None and R.HUB.planets_msg is None


def test_an_old_app_has_no_cannon(client):
    with client.websocket_connect("/ws/stage") as stage:
        until(stage, "phones")
        with client.websocket_connect("/ws/phone") as ph:
            assert hello(ph, cid="old", app=20)["slot"] == 1
            for _i in range(10):
                lst = until(stage, "phones")["list"]
                if lst:
                    break
            assert lst[0]["planets"] is False and lst[0]["gun"] is True


class Box:
    """A stage's outbox that keeps what it is sent."""
    def __init__(self):
        self.got = []

    def put(self, msg):
        self.got.append(msg)

    def reacts(self):
        return [m for m in self.got if m["type"] == "react"]


def test_reactions_go_to_the_player_pages():
    """A guest's reaction reaches every player page (not a game's); one of them sounds the applause; a sender is held
    to 5 at once."""
    hub = H.Hub(lambda song: None)
    playing, paused, game = Box(), Box(), Box()
    for b in (playing, paused, game):
        hub.join_stage(b)
    assert not hub.react("phone:a", "heart", "Аня")                 # no player page yet: nobody to show it
    hub.report({"song": 5, "pos": 1.0, "playing": True}, playing)
    hub.report({"song": 5, "pos": 0.0, "playing": False}, paused)
    assert hub.react("phone:a", "clap", "Аня", "#ff5c8a")
    assert playing.reacts() == [{"type": "react", "kind": "clap", "name": "Аня", "color": "#ff5c8a", "sound": True}]
    assert [m["sound"] for m in paused.reacts()] == [False] and game.reacts() == []
    assert not hub.react("phone:a", "nuke", "Аня")
    assert sum(hub.react("guest:10.0.0.7", "heart", "Боря") for _ in range(10)) == 5    # a burst, the rest dropped
    assert hub.react("phone:a", "fire", "Аня")                       # another sender has its own allowance
    hub.leave_stage(playing)
    assert hub.react("phone:a", "clap", "Аня") and paused.reacts()[-1]["sound"] is True   # the one left sounds it
    hub.close()


def test_a_phone_reacts_on_the_player(client):
    with client.websocket_connect("/ws/stage") as stage:
        until(stage, "phones")
        stage.send_text(json.dumps({"type": "playback", "song": 3, "pos": 0, "playing": False}))
        for _i in range(100):                                        # the page counts as a player once it reports
            if R.HUB.player_stages:
                break
            time.sleep(0.01)
        with client.websocket_connect("/ws/phone") as ph:
            assert hello(ph, cid="r", name="Аня", app=22)["slot"] == 1
            ph.send_text(json.dumps({"type": "react", "kind": "laugh"}))
            assert until(stage, "react") == {"type": "react", "kind": "laugh", "name": "Аня", "color": H.COLORS[0],
                                             "sound": True}


def test_spectators_join_without_a_microphone():
    """A spectator takes no microphone's place: more of them than microphones, a stable number each, a limit."""
    hub = H.Hub(lambda song: None)
    for i in range(H.MAX_PHONES):
        assert isinstance(hub.join_phone(f"m{i}", "Певец", None), H.PhoneSession)
    assert isinstance(hub.join_phone("m9", "Ещё", None), str)            # the microphones are full…
    a = hub.join_fan("fa", "", None)
    b = hub.join_fan("fb", "Боря", None)
    assert isinstance(a, H.FanSession) and (a.num, a.key, a.name) == (1, "f1", "Зритель 1")   # … the audience is not
    assert (b.num, b.name) == (2, "Боря") and a.color != b.color
    assert hub.phones_msg()["fans"] == 2 and len(hub.phones_msg()["list"]) == H.MAX_PHONES
    hub.leave_fan(a)
    assert hub.join_fan("fa", "", None).num == 1                            # back: the same number
    for i in range(H.MAX_FANS - 2):
        assert isinstance(hub.join_fan(f"x{i}", "", None), H.FanSession)
    assert isinstance(hub.join_fan("late", "", None), str)                  # the screen has its limit too
    assert isinstance(hub.join_fan("fb", "Боря", None), H.FanSession)       # one already in comes back
    hub.close()


def test_spectators_hear_which_games_are_open():
    """A spectator's app (3.3+) is told which game pages are open — on joining, and when one opens or closes, not with
    every state — so it can take a player's place to play; an older app is not."""
    hub = H.Hub(lambda song: None)
    new, old, race, planets, turkeys = Box(), Box(), Box(), Box(), Box()
    hub.join_fan("fn", "", new, app=H.GAMES_APP)
    hub.join_fan("fo", "", old, app=H.GAMES_APP - 1)

    def games(box):
        return [m for m in box.got if m["type"] == "games"]

    def g(**kw):
        return {"type": "games", "race": None, "hunt": None, "planets": None, "turkeys": None, "hockey": None, **kw}

    assert games(new) == [g()]
    hub.race_update(race, {"id": "r1", "phase": "lobby"})
    hub.race_update(race, {"id": "r1", "phase": "run"})               # its state again: nothing new
    assert games(new)[1:] == [g(race="r1")]
    hub.planets_update(planets, {"phase": "lobby"})                   # no id: the game's name stands for it
    assert games(new)[-1] == g(race="r1", planets="planets")
    hub.race_end(race)
    assert games(new)[-1] == g(planets="planets")
    hub.turkeys_update(turkeys, {"id": "t1", "phase": "lobby"})
    assert games(new)[-1] == g(planets="planets", turkeys="t1")
    hub.leave_stage(turkeys)                                          # the page closed
    assert games(new)[-1] == g(planets="planets")
    late = Box()
    hub.join_fan("fl", "", late, app=H.GAMES_APP)                      # joins with a game open: told at once
    assert games(late) == [g(planets="planets")]
    assert games(old) == []
    hub.close()


def test_turkeys_state_is_cleaned():
    st = H.turkeys_state({"phase": "x", "id": "t" * 99,
                          "players": {"1": {"place": 9, "need": "fly", "note": 47.25, "zone": "own", "flock": 2,
                                            "strays": 1, "in": 0, "done": 0, "time": 61.27, "tune": "high",
                                            "jump": 50.25},
                                      "2": {"need": "jump", "zone": "loud", "note": "x", "tune": "sing"}, "7": {},
                                      "y": {}}})
    assert st["phase"] == "lobby" and len(st["id"]) == 40 and st["n"] == 2
    assert st["players"][1] == {"place": 4, "need": "wait", "note": 47.2, "tune": "high", "jump": 50.2, "zone": "own",
                                "flock": 2, "strays": 1, "in": 0, "done": False, "time": 61.3}
    assert st["players"][2]["need"] == "jump" and st["players"][2]["zone"] is None and st["players"][2]["note"] is None
    assert st["players"][2]["tune"] is None and st["players"][2]["jump"] is None
    out = H.turkeys_for(st, 2)
    assert out["type"] == "turkeys" and out["me"]["need"] == "jump" and "players" not in out
    assert H.turkeys_for(st, 3)["me"] is None


def test_turkeys_page_hears_the_phones_and_tells_them_their_line(client):
    """The turkey race listens to every phone's voice (the phones are not told it is a warm-up), tells each phone its
    flock's line, takes a phone's start button, and lets the phones go when it closes."""
    with client.websocket_connect("/ws/stage") as stage:
        until(stage, "phones")
        stage.send_text(json.dumps({"type": "listen", "slot": None, "for": "turkeys"}))
        stage.send_text(json.dumps({"type": "turkeys", "id": "tk1", "phase": "lobby",
                                    "players": {"1": {"need": "walk", "note": 50, "flock": 3}}}))
        with client.websocket_connect("/ws/phone") as ph:
            assert hello(ph, app=26)["slot"] == 1
            st = until(ph, "turkeys")                                    # the game already on: told at once
            assert st["id"] == "tk1" and st["me"]["need"] == "walk" and st["me"]["note"] == 50
            assert list(R.HUB.listeners.values()) == [(None, "turkeys")]
            assert R.HUB.voice_wanted(1) and not R.HUB.voice_wanted(1, "warmup")
            ph.send_text(json.dumps({"type": "turkeys", "cmd": "fly"}))
            ph.send_text(json.dumps({"type": "turkeys", "cmd": "start"}))
            assert until(stage, "turkeys_cmd") == {"type": "turkeys_cmd", "slot": 1, "cmd": "start"}
            ph.send_text(json.dumps({"type": "turkeys", "cmd": "tune"}))   # the 🎚 button: learn my voice afresh
            assert until(stage, "turkeys_cmd") == {"type": "turkeys_cmd", "slot": 1, "cmd": "tune"}
            stage.send_text(json.dumps({"type": "turkeys", "phase": "off"}))
            assert until(ph, "turkeys") == {"type": "turkeys", "phase": "off"}
    assert R.HUB.turkeys_stage is None and R.HUB.turkeys_msg is None and not R.HUB.listeners


def test_shaker_lighter_and_applause_go_to_the_player_pages():
    hub = H.Hub(lambda song: None)
    page, game = Box(), Box()
    hub.join_stage(page)
    hub.join_stage(game)
    hub.report({"song": 5, "pos": 1.0, "playing": True}, page)
    assert hub.fan("fan:a", "f1", "Аня", "#fff", {"type": "shake", "s": 7})
    assert hub.fan("fan:a", "f1", "Аня", "#fff", {"type": "light", "on": True, "a": -200})
    assert hub.fan("fan:a", "f1", "Аня", "#fff", {"type": "cheer", "e": 0.456})
    assert not hub.fan("fan:a", "f1", "Аня", "#fff", {"type": "cheer"})     # no strength: nothing
    assert not hub.fan("fan:a", "f1", "Аня", "#fff", {"type": "wave"})
    got = [m for m in page.got if m["type"] == "fan"]
    base = {"type": "fan", "id": "f1", "name": "Аня", "color": "#fff", "sound": True}
    assert got == [{**base, "what": "shake", "s": 1.0}, {**base, "what": "light", "on": True, "a": -90.0},
                   {**base, "what": "cheer", "e": 0.46}]
    assert not [m for m in game.got if m["type"] == "fan"]                  # not a player page
    sent = sum(hub.fan("phone:b", "p1", "Боря", None, {"type": "shake", "s": 0.5}) for _ in range(30))
    assert sent == H.LIMITS["shake"][0]                                     # a burst, the rest dropped…
    assert hub.fan("phone:b", "p1", "Боря", None, {"type": "light", "on": False})   # … an end always goes
    for _ in range(10):
        hub.fan("phone:b", "p1", "Боря", None, {"type": "cheer", "e": 1})
    assert hub.fan("phone:b", "p1", "Боря", None, {"type": "cheer", "e": 0})
    assert page.got[-1]["what"] == "cheer" and page.got[-1]["e"] == 0
    hub.close()


def test_a_spectator_phone_on_the_player(client):
    with client.websocket_connect("/ws/stage") as stage:
        until(stage, "phones")
        stage.send_text(json.dumps({"type": "playback", "song": 3, "pos": 0, "playing": True}))
        for _i in range(100):
            if R.HUB.player_stages:
                break
            time.sleep(0.01)
        with client.websocket_connect("/ws/phone") as ph:
            # a spectator's hello has no sample rate: it sends no sound
            ph.send_text(json.dumps({"type": "hello", "proto": 1, "id": "s1", "name": "", "app": 22, "fan": True}))
            w = json.loads(ph.receive_text())
            assert w == {"type": "welcome", "fan": True, "slot": 0, "num": 1, "color": H.FAN_COLORS[0],
                         "name": "Зритель 1"}
            assert until(stage, "phones")["fans"] == 1
            ph.send_text(json.dumps({"type": "react", "kind": "heart"}))
            assert until(stage, "react")["name"] == "Зритель 1"
            ph.send_text(json.dumps({"type": "name", "name": "Аня"}))
            ph.send_text(json.dumps({"type": "shake", "s": 0.8}))
            m = until(stage, "fan")
            assert (m["id"], m["name"], m["what"], m["s"]) == ("f1", "Аня", "shake", 0.8)
            assert R.HUB.status()["fans"] == [{"num": 1, "name": "Аня", "app": 22}]
        assert until(stage, "phones")["fans"] == 0


def test_the_room_rates_a_song():
    """The page opens a vote at a song's end: the phones (not the one that sang), the spectators and the /party pages
    give 1–5 stars, the page sees the tally and the result, so do the phones."""
    hub = H.Hub(lambda song: None, lambda song: f"Artist — Song {song}")
    page, other = Box(), Box()
    hub.join_stage(page)
    hub.join_stage(other)
    assert not hub.vote_open(page, {"song": 4, "singers": []})            # nobody to vote: the page goes on
    assert page.got[-1] == {"type": "vote", "phase": "skip"}
    singer, mic, old = Box(), Box(), Box()
    hub.join_phone("m1", "Маша", singer, app=H.VOTE_APP)
    hub.join_phone("m2", "Петя", mic, app=H.VOTE_APP)
    hub.join_phone("m3", "Старый", old, app=H.VOTE_APP - 1)               # an app that cannot vote: not asked
    fan = Box()
    hub.join_fan("f1", "Оля", fan, app=H.VOTE_APP)
    assert hub.vote_open(page, {"song": 4, "singers": [{"slot": 1, "name": "Маша"}, "junk", {"slot": 9}]})
    opened = page.got[-1]
    assert (opened["phase"], opened["voters"], opened["n"], opened["avg"]) == ("open", 2, 0, None)
    vid = opened["id"]
    assert [m for m in other.got if m["type"] == "vote"] == []             # another tab: not its vote
    assert [m for m in old.got if m["type"] == "vote"] == []
    sv, mv, fv = (next(m for m in b.got if m["type"] == "vote") for b in (singer, mic, fan))
    assert sv["sang"] is True and mv["sang"] is False and fv["sang"] is False
    assert fv["title"] == "Artist — Song 4" and fv["singers"] == ["Маша"] and fv["mine"] == 0
    assert not hub.vote_cast("phone:m1", 1, vid, 5)                         # the singer does not rate itself
    assert not hub.vote_cast("phone:m2", 2, "v0", 5)                        # not this vote
    assert not hub.vote_cast("phone:m2", 2, vid, 6) and not hub.vote_cast("phone:m2", 2, vid, True)
    assert hub.vote_cast("phone:m2", 2, vid, 3)
    assert hub.vote_cast("phone:m2", 2, vid, 4)                             # changed its mind: one vote
    assert hub.vote_cast("fan:f1", None, vid, 5)
    tally = page.got[-1]
    assert (tally["phase"], tally["n"], tally["avg"], tally["dist"], tally["voters"]) == ("tally", 2, 4.5, [0, 0, 0, 1, 1], 2)
    g = hub.vote_guest("10.0.0.7")                                          # a /party page: one more who can vote
    assert (g["id"], g["title"], g["mine"]) == (vid, "Artist — Song 4", 0)
    assert hub.vote_cast("guest:10.0.0.7", None, vid, 1)
    assert hub.vote_guest("10.0.0.7")["mine"] == 1 and page.got[-1]["voters"] == 3
    late = Box()
    hub.join_fan("f2", "", late, app=H.VOTE_APP)                            # joins during the vote: sees it
    assert next(m for m in late.got if m["type"] == "vote")["id"] == vid
    hub.vote_close(other)                                                   # not its vote: nothing
    assert hub.vote is not None
    hub.vote_close(page)
    assert page.got[-1] == {"type": "vote", "phase": "closed", "id": vid, "n": 3, "avg": 3.33, "dist": [1, 0, 0, 1, 1]}
    assert fan.got[-1] == singer.got[-1] == {"type": "vote", "phase": "closed", "id": vid, "n": 3, "avg": 3.33}
    assert not hub.vote_cast("fan:f1", None, vid, 2)                        # over
    assert hub.vote_guest("10.0.0.7") == {"id": None, "last": {"id": vid, "title": "Artist — Song 4", "n": 3, "avg": 3.33}}
    hub.close()


def test_a_vote_ends_with_its_page_or_the_next_one():
    hub = H.Hub(lambda song: None)
    a, b, fan = Box(), Box(), Box()
    hub.join_stage(a)
    hub.join_stage(b)
    hub.join_fan("f1", "", fan, app=H.VOTE_APP)
    assert hub.vote_open(a, {"song": 1})
    first = a.got[-1]["id"]
    assert hub.vote_open(b, {"song": 2})                                    # another page's song ended: one at a time
    assert a.got[-1]["phase"] == "closed" and a.got[-1]["id"] == first
    second = b.got[-1]["id"]
    assert second != first
    hub.leave_stage(b)                                                      # the page closed: the vote ends
    assert hub.vote is None and fan.got[-1] == {"type": "vote", "phase": "closed", "id": second, "n": 0, "avg": None}
    assert hub.vote_open(a, {"song": 3})
    hub.vote.until -= H.VOTE_S + H.VOTE_LATE + 1                            # its page never closed it
    assert hub.vote_guest("10.0.0.9")["id"] is None and hub.vote is None
    hub.close()


def test_phones_vote_over_the_socket(client):
    with client.websocket_connect("/ws/stage") as stage:
        until(stage, "phones")
        with client.websocket_connect("/ws/phone") as fan:
            fan.send_text(json.dumps({"type": "hello", "proto": 1, "id": "s1", "name": "Оля", "app": 23, "fan": True}))
            assert json.loads(fan.receive_text())["type"] == "welcome"
            stage.send_text(json.dumps({"type": "vote", "cmd": "open", "song": 7, "singers": []}))
            opened = until(stage, "vote")
            assert opened["phase"] == "open" and opened["voters"] == 1
            v = until(fan, "vote")
            assert (v["id"], v["title"], v["sang"]) == (opened["id"], "Song 7", False)
            fan.send_text(json.dumps({"type": "vote", "id": v["id"], "stars": 5}))
            t = until(stage, "vote")
            assert (t["phase"], t["n"], t["avg"]) == ("tally", 1, 5)
            stage.send_text(json.dumps({"type": "vote", "cmd": "close"}))
            assert until(stage, "vote")["phase"] == "closed"
            assert until(fan, "vote") == {"type": "vote", "phase": "closed", "id": v["id"], "n": 1, "avg": 5}


# --- the air hockey (static/hockey.js): phones as paddles, a raspberry as the boost --------------------------------

def raspberry(seconds, rng, f0=95.0):
    """Lips blown loose: a train of soft pops, jittery, with a breathy noise riding on them, through a phone's low cut."""
    n = int(seconds * RATE)
    x = np.zeros(n)
    t = 0.0
    while t < n:
        period = RATE / (f0 * (1 + 0.18 * rng.standard_normal()))
        i, w = int(t), max(4, int(period * 0.3))
        x[i:i + w] += np.hanning(w)[:n - i] * (0.6 + 0.4 * rng.random())
        t += max(period, 20)
    x += 0.35 * rng.standard_normal(n) * np.convolve(np.abs(x), np.ones(80) / 80, "same")
    a = np.exp(-2 * np.pi * 900 / RATE)
    x = lfilter([1 - a], [1, -a], x)
    c = np.exp(-2 * np.pi * 120 / RATE)
    x = lfilter([c, -c], [1, -c], x)
    return (0.3 * x / np.abs(x).max()).astype(np.float32)


def test_timbre_tells_a_raspberry_from_a_voice():
    """What hockey.js boosts on: a loud frame, mostly low (≥ 0.35 of it under 400 Hz) and not a clear note (no pitch,
    or its loudness flapping). A raspberry is that most of the time; a sung vowel, a hum, a hiss never."""
    rng = np.random.default_rng(1)
    c = np.exp(-2 * np.pi * 120 / RATE)

    def share(x):
        tr = P.PitchTracker()
        fr = tr.feed(np.asarray(x, np.float32), 0, timbre=True)
        assert len(tr.timbre) == len(fr) > 150
        loud = [(f, lr) for f, lr in zip(fr, tr.timbre) if f[2] > -40]
        return np.mean([lo >= 0.35 and (f[1] is None or rough >= 1.2) for f, (lo, rough) in loud])

    assert share(raspberry(2.0, rng)) > 0.6 and share(raspberry(2.0, rng, f0=140)) > 0.6
    assert share(voice(220, 2.0)) < 0.05 and share(voice(110, 2.0, vibrato=0.01)) < 0.05
    assert share(0.2 * np.sin(2 * np.pi * 100 * np.arange(2 * RATE) / RATE)) < 0.05          # a hum: low, but a note
    assert share(lfilter([c, -c], [1, -c], 0.1 * rng.standard_normal(2 * RATE))) < 0.05     # a hiss: not low
    tr = P.PitchTracker()
    tr.feed(voice(220, 0.5).astype(np.float32), 0, timbre=True)
    tr.feed(voice(220, 0.5).astype(np.float32), 8000)                 # not asked: none
    assert tr.timbre == []


def test_hockey_state_is_cleaned():
    st = H.hockey_state({"phase": "x", "id": "h" * 99, "lives": 0, "a": 9, "tilt": 45.4, "goal": 0.456,
                         "players": {"1": {"side": "left", "lives": 4.4, "goals": 2, "lost": 1, "place": 9, "alive": 0,
                                           "hold": 1.27, "own": 1, "puff": 0.567, "hits": 12},
                                     "2": {"side": "middle", "alive": False, "puff": "x"}, "7": {}, "y": {}}})
    assert st["phase"] == "lobby" and len(st["id"]) == 40 and st["lives"] == 1 and st["a"] == 4 and st["n"] == 2
    assert st["tilt"] == 45 and H.hockey_state({"tilt": 1000})["tilt"] == 90 and st["bot"] is False
    assert st["goal"] == 0.46 and H.hockey_state({})["goal"] == 0.3 and H.hockey_state({"goal": 5})["goal"] == 0.8
    with_bot = H.hockey_state({"bot": True, "players": {"1": {"side": "left"}}})    # a phone alone against the bot
    assert with_bot["bot"] is True and with_bot["n"] == 2 and list(with_bot["players"]) == [1]
    assert H.hockey_state({})["lives"] == 5 and H.hockey_state({})["a"] == 1.778 and H.hockey_state({})["tilt"] == 30
    assert st["players"][1] == {"side": "left", "lives": 4, "goals": 2, "lost": 1, "place": 4, "alive": True,
                                "hold": 1.3, "own": True, "puff": 0.57, "hits": 12}
    two = st["players"][2]
    assert two["side"] is None and two["alive"] is False and two["puff"] == 0 and two["hold"] is None
    out = H.hockey_for(st, 1)
    assert out["type"] == "hockey" and out["me"]["side"] == "left" and "players" not in out
    assert H.hockey_for(st, 3)["me"] is None


def test_a_game_runs_on_one_page():
    """Two screens with the same game open: the page opened last runs it (its first state takes the game over, the
    other is told and its states dropped: the phones never see the two take turns); "take" takes it back; the page
    that runs it closing frees the game for the other."""
    hub = H.Hub(lambda song: None)
    tv, pc = Box(), Box()
    for o in (tv, pc):
        hub.join_stage(o)
    hub.hockey_update(pc, {"id": "pc", "phase": "lobby"})            # a tab left open on the computer
    hub.hockey_update(tv, {"id": "tv", "phase": "lobby"})            # the screen opened now: takes over
    assert hub.hockey_stage is tv and hub.hockey_msg["id"] == "tv"
    assert {"type": "hockey_taken"} in pc.got and {"type": "hockey_taken"} not in tv.got
    for _ in range(3):                                                # the old one, before it hears it: dropped
        hub.hockey_update(pc, {"id": "pc", "phase": "lobby"})
        hub.hockey_update(tv, {"id": "tv", "phase": "run"})
    assert hub.hockey_stage is tv and hub.hockey_msg["id"] == "tv" and hub.hockey_msg["phase"] == "run"
    hub.hockey_end(pc)                                                # its "off": not its game
    assert hub.hockey_stage is tv
    tv.got.clear()
    hub.hockey_update(pc, {"id": "pc", "phase": "lobby", "take": True})   # "play here"
    assert hub.hockey_stage is pc and {"type": "hockey_taken"} in tv.got
    hub.leave_stage(pc)                                               # closed: the other may have it
    assert hub.hockey_stage is None
    hub.hockey_update(tv, {"id": "tv", "phase": "lobby"})
    assert hub.hockey_stage is tv
    hub.join_stage(pc)                                                # opened again
    hub.race_update(pc, {"id": "r1", "phase": "lobby"})               # each game for itself; the others the same
    hub.race_update(tv, {"id": "r2", "phase": "lobby"})
    hub.race_update(pc, {"id": "r1", "phase": "lobby"})
    assert hub.race_stage is tv and hub.hockey_stage is tv and {"type": "race_taken"} in pc.got


def test_hockey_page_and_phones(client):
    """The air hockey page tells the phones their side and line; their tilts, catch button and start come back to it;
    it hears every phone's voice with each frame's timbre; closing it releases the phones."""
    with client.websocket_connect("/ws/stage") as stage:
        until(stage, "phones")
        stage.send_text(json.dumps({"type": "listen", "slot": None, "for": "hockey"}))
        stage.send_text(json.dumps({"type": "hockey", "id": "hk1", "phase": "lobby", "lives": 5, "a": 1.9,
                                    "players": {"1": {"side": "left", "lives": 5}}}))
        with client.websocket_connect("/ws/phone") as ph:
            assert hello(ph, app=H.HOCKEY_APP)["slot"] == 1
            st = until(ph, "hockey")                                     # the game already on: told at once
            assert st["id"] == "hk1" and st["a"] == 1.9 and st["me"]["side"] == "left" and st["me"]["lives"] == 5
            assert until(stage, "phones")["list"][0]["hockey"] is True
            assert list(R.HUB.listeners.values()) == [(None, "hockey")]
            ph.send_text(json.dumps({"type": "paddle", "tilt": 12.345}))
            assert until(stage, "paddle") == {"type": "paddle", "slot": 1, "tilt": 12.3}
            ph.send_text(json.dumps({"type": "paddle", "tilt": 500}))
            assert until(stage, "paddle")["tilt"] == 90
            ph.send_text(json.dumps({"type": "grip", "on": True, "at": [0.5, -3]}))
            assert until(stage, "grip") == {"type": "grip", "slot": 1, "on": True, "at": [0.5, -1.0]}
            ph.send_text(json.dumps({"type": "grip", "on": "yes", "at": "x"}))
            assert until(stage, "grip") == {"type": "grip", "slot": 1, "on": False, "at": [0.0, 0.0]}
            ph.send_text(json.dumps({"type": "hockey", "cmd": "cheat"}))
            ph.send_text(json.dumps({"type": "hockey", "cmd": "start"}))
            assert until(stage, "hockey_cmd") == {"type": "hockey_cmd", "slot": 1, "cmd": "start"}
            # the voice: each frame with its low share and roughness
            ping = until(ph, "ping")
            ph.send_text(json.dumps({"type": "pong", "s": ping["s"], "k": 0}))
            x = (32767 * raspberry(1.0, np.random.default_rng(2))).astype("<i2")
            for k in range(0, RATE, 320):
                ph.send_bytes(struct.pack("<q", k) + x[k:k + 320].tobytes())
            frames = []
            while len(frames) < 50:
                frames += until(stage, "voice")["f"]
            assert all(len(f) == 5 and 0 <= f[3] <= 1 and f[4] >= 0 for f in frames)
            assert np.mean([f[3] >= 0.35 for f in frames if f[2] > -40]) > 0.5
            stage.send_text(json.dumps({"type": "hockey", "phase": "off"}))
            assert until(ph, "hockey") == {"type": "hockey", "phase": "off"}
            ph.send_text(json.dumps({"type": "paddle", "tilt": 3}))     # no page: goes nowhere
    assert R.HUB.hockey_stage is None and R.HUB.hockey_msg is None and not R.HUB.listeners


def test_an_old_app_has_no_paddle_and_a_race_hears_no_timbre(client):
    with client.websocket_connect("/ws/stage") as stage:
        until(stage, "phones")
        stage.send_text(json.dumps({"type": "listen", "slot": None, "for": "race"}))
        with client.websocket_connect("/ws/phone") as ph:
            hello(ph, app=H.HOCKEY_APP - 1)
            assert until(stage, "phones")["list"][0]["hockey"] is False
            ping = until(ph, "ping")
            ph.send_text(json.dumps({"type": "pong", "s": ping["s"], "k": 0}))
            tone = (0.3 * 32767 * np.sin(2 * np.pi * 220.0 * np.arange(RATE // 2) / RATE)).astype("<i2")
            for k in range(0, RATE // 2, 320):
                ph.send_bytes(struct.pack("<q", k) + tone[k:k + 320].tobytes())
            assert all(len(f) == 3 for f in until(stage, "voice")["f"])
