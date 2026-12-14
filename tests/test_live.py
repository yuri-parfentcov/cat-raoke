"""Phones as microphones: pitch, sync, protocol."""
import json
import struct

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


def hello(ws, cid="a", rate=RATE, name="Pixel"):
    ws.send_text(json.dumps({"type": "hello", "proto": 1, "id": cid, "name": name, "rate": rate}))
    return json.loads(ws.receive_text())


def test_phone_joins_and_stage_sees_it(client):
    with client.websocket_connect("/ws/stage") as stage:
        assert json.loads(stage.receive_text()) == {"type": "phones", "list": []}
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
    assert st["playback"]["song"] == 5 and st["playback"]["pos"] == 1.5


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
