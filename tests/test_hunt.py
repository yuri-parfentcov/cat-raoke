"""The hunt's gun (karaoke/live/hunt.py): the stickers found in a camera frame, the calibration from one frame and the
aim from the phone's turn. The frames are rendered: a TV with the four stickers seen by a virtual phone camera in a
room — turned, rolled, off to the side, blurred, noisy, JPEG-compressed like the phone's."""
from __future__ import annotations

import io
import math

import numpy as np
import pytest
from PIL import Image
from scipy import ndimage

from karaoke.live import hunt as G

TV_W, TV_H = 1.21, 0.68            # m: a 55" TV …
TV_C = np.array([0.0, 2.6, 1.0])   # … its centre: 2.6 m ahead (world: x right, y ahead, z up)
EYE = np.array([0.45, 0.0, 0.75])  # the player: off to the right and below the screen's middle
PX_W, PX_H = 960, 540              # the page's pixels (any size: the marks are fractions)


def layout(w=PX_W, h=PX_H):
    """The four stickers as the page draws them: {i: 4 corners of the black ring (0…1), from the sticker's top left
    clockwise}, and the TV picture."""
    img = np.zeros((h, w), np.float32)
    yy = np.linspace(0, 1, h)[:, None]
    img[:] = 150 + 60 * yy                                          # the sky
    img[int(h * 0.7):] = 85                                          # the grass
    for k, (bx, by, r) in enumerate([(0.3, 0.72, 0.08), (0.62, 0.7, 0.1), (0.85, 0.75, 0.06)]):   # dark bushes
        yy2, xx2 = np.ogrid[:h, :w]
        img[(xx2 / w - bx) ** 2 * (w / h) ** 2 + (yy2 / h - by) ** 2 < r * r] = 35 + 5 * k
    side = 0.17 * h
    cell = side / G.GRID
    pad = 0.03 * h
    marks = {}
    for i, (ax, ay) in enumerate([(0, 0), (1, 0), (1, 1), (0, 1)]):  # TL, TR, BR, BL
        x0 = pad + cell if ax == 0 else w - pad - cell - side
        y0 = pad + cell if ay == 0 else h - pad - cell - side
        img[int(y0 - cell):int(y0 + side + cell), int(x0 - cell):int(x0 + side + cell)] = 235   # the white margin
        for r, row in enumerate(G.sticker(i)):
            for c, v in enumerate(row):
                if v:
                    img[int(y0 + r * cell):int(y0 + (r + 1) * cell), int(x0 + c * cell):int(x0 + (c + 1) * cell)] = 25
        marks[i] = [[x0 / w, y0 / h], [(x0 + side) / w, y0 / h], [(x0 + side) / w, (y0 + side) / h],
                    [x0 / w, (y0 + side) / h]]
    return marks, img


def screen_point(sx, sy):
    return TV_C + np.array([(sx - 0.5) * TV_W, 0.0, (0.5 - sy) * TV_H])


def quat(r):
    """Rotation matrix → quaternion [w, x, y, z]."""
    t = np.trace(r)
    if t > 0:
        s = math.sqrt(t + 1) * 2
        return np.array([0.25 * s, (r[2, 1] - r[1, 2]) / s, (r[0, 2] - r[2, 0]) / s, (r[1, 0] - r[0, 1]) / s])
    i = int(np.argmax(np.diag(r)))
    j, k = (i + 1) % 3, (i + 2) % 3
    s = math.sqrt(1 + r[i, i] - r[j, j] - r[k, k]) * 2
    q = np.zeros(4)
    q[0] = (r[k, j] - r[j, k]) / s
    q[1 + i] = 0.25 * s
    q[1 + j] = (r[j, i] + r[i, j]) / s
    q[1 + k] = (r[k, i] + r[i, k]) / s
    return q


def axis_angle(axis, deg):
    a = np.asarray(axis, float) / np.linalg.norm(axis)
    t = math.radians(deg)
    k = np.array([[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]])
    return np.eye(3) + math.sin(t) * k + (1 - math.cos(t)) * k @ k


def pose(look, up, roll=0.0):
    """The phone turned so: the back camera (−z) along `look`, its top edge (+y) toward `up`, rolled about `look`."""
    z = -np.asarray(look, float) / np.linalg.norm(look)
    y = np.asarray(up, float) - np.dot(up, z) * z
    y /= np.linalg.norm(y)
    r = np.column_stack([np.cross(y, z), y, z])
    return axis_angle(look, roll) @ r


def gun_pose(target, roll=0.0):
    """Held like a gun: the top edge along `target`, the screen up-ish, rolled about the barrel."""
    y = np.asarray(target, float) / np.linalg.norm(target)
    z = np.array([0.0, 0.0, 1.0]) - y[2] * y
    z /= np.linalg.norm(z)
    r = np.column_stack([np.cross(y, z), y, z])
    return axis_angle(y, roll) @ r


def shoot_frame(r, cam, img, blur=1.2, noise=6.0, gain=1.0, hide=None, seed=0):
    """What the back camera sees with the phone at EYE turned by r: a JPEG, as the phone sends it."""
    us, vs = np.meshgrid(np.arange(cam.w, dtype=float), np.arange(cam.h, dtype=float))
    d = cam.directions(np.column_stack([us.ravel(), vs.ravel()])) @ r.T
    t = (TV_C[1] - EYE[1]) / np.where(d[:, 1] > 1e-6, d[:, 1], np.nan)
    p = EYE + t[:, None] * d
    sx = (p[:, 0] - (TV_C[0] - TV_W / 2)) / TV_W
    sy = ((TV_C[2] + TV_H / 2) - p[:, 2]) / TV_H
    h, w = img.shape
    val = ndimage.map_coordinates(img, [np.nan_to_num(sy) * h - 0.5, np.nan_to_num(sx) * w - 0.5], order=1)
    inside = (sx >= 0) & (sx <= 1) & (sy >= 0) & (sy <= 1)
    bezel = (sx > -0.03) & (sx < 1.03) & (sy > -0.05) & (sy < 1.05)
    out = np.where(inside, val * gain, np.where(bezel, 12.0, 95.0))
    if hide is not None:                                          # someone's head over a sticker
        hx, hy, hr = hide
        out = np.where((sx - hx) ** 2 + (sy - hy) ** 2 < hr * hr, 40.0, out)
    out = ndimage.gaussian_filter(out.reshape(cam.h, cam.w), blur)
    out += np.random.default_rng(seed).normal(0, noise, out.shape)
    buf = io.BytesIO()
    Image.fromarray(np.clip(out, 0, 255).astype(np.uint8)).save(buf, "JPEG", quality=75)
    return buf.getvalue()


def camera(rot=90, w=1280, h=960, f=1000.0):
    return G.Camera(w=w, h=h, fx=f, fy=f, cx=(w - 1) / 2, cy=(h - 1) / 2, rot=rot)


def test_the_stickers_differ_however_turned():
    cells = [np.array(G.sticker(i)) for i in range(4)]
    for c in cells:
        assert c.shape == (G.GRID, G.GRID) and c[0].all() and c[-1].all() and c[:, 0].all() and c[:, -1].all()
    inner = [c[1:-1, 1:-1] for c in cells]
    for i, a in enumerate(inner):
        for j, b in enumerate(inner):
            for r in range(4):
                if i == j and r == 0:
                    continue
                assert (np.rot90(b, r) != a).sum() >= 4                 # 1 misread cell is still read right


@pytest.mark.parametrize("rot,roll,seed", [(90, 0, 1), (90, 35, 2), (270, -20, 3), (90, 170, 4)])
def test_one_frame_calibrates_the_gun(rot, roll, seed):
    marks, img = layout()
    cam = camera(rot)
    look = screen_point(0.45, 0.55) - EYE + np.array([0.05, 0, -0.04])    # not quite at the middle
    r = pose(look, [0, 0, 1], roll)
    jpeg = shoot_frame(r, cam, img, seed=seed)
    found = G.detect(G.gray_of(jpeg))
    assert sorted(found) == [0, 1, 2, 3]
    gun, seen = G.calibrate(found, marks, cam, quat(r))
    assert gun is not None and seen == 4 and gun.err < 0.01
    # now held like a gun, aimed at points of the screen: the aim lands there
    for sx, sy, groll in [(0.5, 0.5, 0), (0.15, 0.8, 30), (0.9, 0.12, -50), (0.7, 0.4, 90)]:
        x, y = gun.aim(quat(gun_pose(screen_point(sx, sy) - EYE, groll)))
        assert abs(x - sx) < 0.012 and abs(y - sy) < 0.012, (sx, sy, x, y)
    assert gun.aim(quat(gun_pose([0, -1, 0.2]))) is None                 # turned away from the TV
    assert np.dot(gun.center, (TV_C - EYE) / np.linalg.norm(TV_C - EYE)) > 0.99


def test_a_hidden_sticker_or_a_dim_room_does_not_matter():
    marks, img = layout()
    cam = camera()
    r = pose(screen_point(0.5, 0.5) - EYE, [0, 0, 1], 10)
    jpeg = shoot_frame(r, cam, img, hide=(0.9, 0.85, 0.12), gain=0.55, noise=9, blur=1.6, seed=5)
    found = G.detect(G.gray_of(jpeg))
    assert sorted(found) == [0, 1, 3]
    gun, seen = G.calibrate(found, marks, cam, quat(r))
    assert gun is not None and seen == 3
    x, y = gun.aim(quat(gun_pose(screen_point(0.8, 0.8) - EYE)))
    assert abs(x - 0.8) < 0.015 and abs(y - 0.8) < 0.015


def test_too_little_to_go_on():
    marks, img = layout()
    cam = camera()
    # close up on one corner: one sticker is not enough
    r = pose(screen_point(0.08, 0.12) - EYE, [0, 0, 1])
    found = G.detect(G.gray_of(shoot_frame(r, camera(f=4000.0), img)))
    assert list(found) == [0]
    assert G.calibrate(found, marks, cam, quat(r)) == (None, 1)
    # the camera away from the TV: nothing
    r = pose([1, 0.2, 0], [0, 0, 1])
    assert G.detect(G.gray_of(shoot_frame(r, cam, img))) == {}
    # stickers where the page did not draw them: the corners do not fit, no calibration
    found = G.detect(G.gray_of(shoot_frame(pose(screen_point(0.5, 0.5) - EYE, [0, 0, 1]), cam, img)))
    wrong = {**marks, 2: [[x * 0.8, y * 0.8] for x, y in marks[2]]}
    assert len(found) == 4 and G.calibrate(found, wrong, cam, quat(pose(screen_point(0.5, 0.5) - EYE, [0, 0, 1])))[0]
    bad = {i: [[x, 1 - y] for x, y in m] for i, m in marks.items()}   # upside down: nothing fits
    assert G.calibrate(found, bad, cam, quat(pose(screen_point(0.5, 0.5) - EYE, [0, 0, 1])))[0] is None


def test_hunt_state_is_cleaned():
    from karaoke.live import hub as H

    marks, _img = layout()
    st = H.hunt_state({"phase": "x", "id": "p" * 99, "marks": {**{str(i): m for i, m in marks.items()}, "7": marks[0],
                                                                "1": [[0, 0]], "2": [[0, 0], [1, "a"], [1, 1], [0, 1]]},
                       "players": {"1": {"ammo": 5, "max": 3, "score": 1e9, "hits": 2}, "9": {}, "x": {}}})
    assert st["phase"] == "lobby" and len(st["id"]) == 40 and sorted(st["marks"]) == [0, 3] and st["n"] == 1
    assert st["players"][1] == {"ammo": 5, "max": 3, "score": 10_000_000, "place": None, "hits": 2}
    me = H.hunt_for(st, 1, True)
    assert me["me"]["ammo"] == 5 and me["cal"] is True and "marks" not in me and "players" not in me
    assert H.hunt_for(st, 2, False)["me"] is None
    assert H._quat([1, 0, 0, 0]) == [1, 0, 0, 0] and H._quat([0, 0, 0, 0]) is None and H._quat([1, 0, 0]) is None
    assert H._quat([True, 0, 0, 0]) is None


def test_the_gun_over_the_sockets():
    """A phone (app 2.0) reloads — its camera frame calibrates it — then its aim and shots reach the hunt page as
    points of the screen; a restarted sensor voids the calibration; a bad frame reloads nothing."""
    import base64
    import json

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from karaoke.live import hub as H
    from karaoke.live import routes as R

    def until(ws, kind, n=80):
        for _ in range(n):
            msg = json.loads(ws.receive_text())
            if msg.get("type") == kind:
                return msg
        pytest.fail(f"no {kind}")

    def cal_is(stage, want):     # the phones list says so (older lists may come first)
        for _ in range(20):
            if until(stage, "phones")["list"][0]["cal"] is want:
                return
        pytest.fail(f"cal never {want}")

    marks, img = layout()
    cam = camera()
    r = pose(screen_point(0.5, 0.5) - EYE, [0, 0, 1], 20)
    frame = {"type": "gun_frame", "jpeg": base64.b64encode(shoot_frame(r, cam, img)).decode(), "q": list(quat(r)),
             "cam": {"w": cam.w, "h": cam.h, "fx": cam.fx, "fy": cam.fy, "cx": cam.cx, "cy": cam.cy, "rot": 90}}
    app = FastAPI()
    app.include_router(R.router)
    R.HUB = H.Hub(lambda song: None, lambda song: None)
    try:
        with TestClient(app) as client, client.websocket_connect("/ws/stage") as stage:
            until(stage, "phones")
            stage.send_text(json.dumps({"type": "hunt", "id": "page", "phase": "lobby",
                                        "marks": {str(i): m for i, m in marks.items()},
                                        "players": {"1": {"ammo": 0, "max": 3, "score": 0}}}))
            with client.websocket_connect("/ws/phone") as ph:
                ph.send_text(json.dumps({"type": "hello", "proto": 1, "id": "a", "name": "Аня", "rate": 16000,
                                         "app": 11}))
                assert json.loads(ph.receive_text())["type"] == "welcome"
                h = until(ph, "hunt")
                assert h["cal"] is False and h["me"]["ammo"] == 0 and h["phase"] == "lobby"
                lst = until(stage, "phones")["list"]
                assert lst[0]["gun"] is True and lst[0]["cal"] is False
                ph.send_text(json.dumps({"type": "hunt", "cmd": "explode"}))   # unknown commands are not passed on
                ph.send_text(json.dumps({"type": "hunt", "cmd": "start"}))     # the start button (app 3.11)
                assert until(stage, "hunt_cmd") == {"type": "hunt_cmd", "slot": 1, "cmd": "start"}
                ph.send_text(json.dumps({"type": "aim", "q": list(quat(r))}))
                assert until(stage, "aim") == {"type": "aim", "slot": 1, "x": None, "y": None}   # not calibrated
                ph.send_text(json.dumps(frame))
                cal = until(ph, "gun_cal")
                assert cal["ok"] is True and cal["seen"] == 4 and len(cal["c"]) == 3
                assert until(stage, "gun_cal") == {"type": "gun_cal", "ok": True, "seen": 4, "slot": 1}
                assert until(stage, "phones")["list"][0]["cal"] is True
                stage.send_text(json.dumps({"type": "hunt", "id": "page", "phase": "run",
                                            "marks": {str(i): m for i, m in marks.items()},
                                            "players": {"1": {"ammo": 3, "max": 3, "score": 0}}}))
                assert until(ph, "hunt")["cal"] is True
                q = list(quat(gun_pose(screen_point(0.3, 0.6) - EYE, 40)))
                ph.send_text(json.dumps({"type": "aim", "q": q}))
                a = until(stage, "aim")
                assert a["slot"] == 1 and abs(a["x"] - 0.3) < 0.015 and abs(a["y"] - 0.6) < 0.015
                ph.send_text(json.dumps({"type": "shot", "q": q}))
                s = until(stage, "shot")
                assert abs(s["x"] - 0.3) < 0.015 and abs(s["y"] - 0.6) < 0.015
                moved = {str(i): [[x + 0.01, y] for x, y in m] for i, m in marks.items()}
                stage.send_text(json.dumps({"type": "hunt", "id": "page", "phase": "run", "marks": moved,
                                            "players": {"1": {"ammo": 2, "max": 3, "score": 0}}}))
                cal_is(stage, False)                                           # the crates moved: everyone reloads
                assert until(ph, "hunt")["cal"] is False
                ph.send_text(json.dumps(frame))
                assert until(ph, "gun_cal")["ok"] is True
                ph.send_text(json.dumps({"type": "aim", "q": [0, 0, "x", 1]}))          # nonsense: ignored
                ph.send_text(json.dumps({"type": "gun_reset"}))
                cal_is(stage, False)
                ph.send_text(json.dumps({**frame, "jpeg": "not base64!"}))
                assert until(ph, "gun_cal") == {"type": "gun_cal", "ok": False, "seen": 0}
                ph.send_text(json.dumps({**frame, "cam": {**frame["cam"], "rot": 45}}))
                assert until(ph, "gun_cal")["ok"] is False
                stage.send_text(json.dumps({"type": "hunt", "phase": "off"}))
                assert until(ph, "hunt") == {"type": "hunt", "phase": "off"}
    finally:
        R.HUB.close()
        R.HUB = None


def test_a_frame_too_large_is_refused():
    buf = io.BytesIO()
    Image.new("L", (3000, 10)).save(buf, "JPEG")
    with pytest.raises(ValueError):
        G.gray_of(buf.getvalue())
