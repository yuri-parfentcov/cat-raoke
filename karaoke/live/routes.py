"""WebSocket endpoints (protocol in `karaoke/live/__init__.py`). The app sets `HUB` at startup."""
from __future__ import annotations

import asyncio
import json
import struct
import time

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from ..i18n import _
from .hub import LISTEN_KINDS, PROTO, FanSession, Hub, Outbox
from .refaudio import RATE

router = APIRouter()
HUB: Hub | None = None
HDR = struct.Struct("<q")
HELLO_TIMEOUT = 10.0


def _hub() -> Hub:
    if HUB is None:
        raise RuntimeError("live hub not started")
    return HUB


async def _sender(ws: WebSocket, outbox: Outbox) -> None:
    while True:
        msg = await outbox.q.get()
        if msg.get("type") == "ping":
            msg = {"type": "ping", "s": time.monotonic()}      # stamped as it leaves: the queue wait is not network
        await ws.send_text(json.dumps(msg, ensure_ascii=False, separators=(",", ":")))


async def _pinger(outbox: Outbox) -> None:
    start = time.monotonic()
    while True:
        outbox.put({"type": "ping"})
        await asyncio.sleep(0.25 if time.monotonic() - start < 3 else 1.0)    # a quick start, then a steady pace


@router.websocket("/ws/phone")
async def ws_phone(ws: WebSocket) -> None:
    hub = _hub()
    await ws.accept()
    try:
        hello = json.loads(await asyncio.wait_for(ws.receive_text(), HELLO_TIMEOUT))
    except (asyncio.TimeoutError, ValueError, WebSocketDisconnect, KeyError):
        await ws.close(code=1002)
        return
    err = ""
    if hello.get("type") != "hello" or not str(hello.get("id") or "").strip():
        err = _("неверное приветствие")
    elif int(hello.get("proto") or 0) != PROTO:
        err = _("обновите приложение: другая версия протокола")
    elif hello.get("fan") is not True and int(hello.get("rate") or 0) != RATE:
        err = _("нужна частота {rate} Гц", rate=RATE)
    if err:
        await ws.send_text(json.dumps({"type": "error", "error": err}, ensure_ascii=False))
        await ws.close(code=1008)
        return
    outbox = Outbox(asyncio.get_running_loop())
    app = hello.get("app")
    app = app if isinstance(app, int) and not isinstance(app, bool) and 0 < app < 1_000_000 else 0
    if hello.get("fan") is True:                               # a spectator: no microphone, no slot
        await _fan(ws, hub, str(hello["id"])[:80], str(hello.get("name") or "")[:40], outbox, app)
        return
    s = hub.join_phone(str(hello["id"])[:80], str(hello.get("name") or "")[:40], outbox, app)
    if isinstance(s, str):
        await ws.send_text(json.dumps({"type": "error", "error": s}, ensure_ascii=False))
        await ws.close(code=1013)
        return
    await ws.send_text(json.dumps({"type": "welcome", "slot": s.slot, "color": s.color, "name": s.name},
                                  ensure_ascii=False))
    tasks = [asyncio.create_task(_sender(ws, outbox)), asyncio.create_task(_pinger(outbox))]
    try:
        while True:
            m = await ws.receive()
            if m["type"] == "websocket.disconnect":
                break
            data = m.get("bytes")
            if data is not None:
                if len(data) > HDR.size:
                    s.audio(HDR.unpack_from(data)[0], data[HDR.size:], time.monotonic())
                continue
            try:
                msg = json.loads(m.get("text") or "")
            except ValueError:
                continue
            kind = msg.get("type")
            if kind == "pong" and "s" in msg and "k" in msg:
                s.pong(float(msg["k"]), float(msg["s"]), time.monotonic())
            elif kind == "name":
                s.name = str(msg.get("name") or s.name)[:40]
                hub.phones_changed()
            elif kind == "engine":                               # the race: the phone's vibration runs or stopped
                s.engine(msg.get("on") is True, time.monotonic())
            elif kind == "tone":                                 # the race: the phone plays the note itself
                k, n = msg.get("k"), msg.get("n")
                if all(isinstance(v, int) and not isinstance(v, bool) for v in (k, n)) and 0 < n <= 5 * 16000:
                    s.tone(k, n)
            elif kind in ("steer", "race"):                    # the race: the wheel, the start button
                try:
                    hub.phone_race(s.slot, msg)
                except (ValueError, TypeError):
                    pass
            elif kind in ("aim", "shot"):                        # the hunt: where the gun points, a shot
                hub.phone_gun(s, msg)
            elif kind == "gun_frame" and not s.gun_busy:         # the hunt: a reload (the camera turned to the TV)
                s.gun_busy = True
                tasks.append(asyncio.create_task(_gun_frame(hub, s, msg, outbox)))
            elif kind == "gun_reset":
                hub.gun_reset(s)
            elif kind == "hunt":                                 # the hunt: the start button
                hub.phone_hunt(s.slot, msg)
            elif kind in ("tank", "fire", "planets"):          # the planets: the cannon's joystick, aim, shots
                hub.phone_planets(s.slot, msg)
            elif kind == "turkeys":                              # the turkey race: the start button
                hub.phone_turkeys(s.slot, msg)
            elif kind in ("paddle", "grip", "hockey"):          # the air hockey: the paddle, the catch, start
                hub.phone_hockey(s.slot, msg)
            elif kind == "react":                                # a heart, applause … on the player's screen
                hub.react("phone:" + s.cid, str(msg.get("kind")), s.name, s.color)
            elif kind in ("shake", "cheer", "light"):            # a shaker, applause by shaking, a lighter
                hub.fan("phone:" + s.cid, f"p{s.slot}", s.name, s.color, msg)
            elif kind == "vote":                                 # stars for the song that just ended
                hub.vote_cast("phone:" + s.cid, s.slot, msg.get("id"), msg.get("stars"))
    except WebSocketDisconnect:
        pass
    finally:
        for t in tasks:
            t.cancel()
        hub.leave_phone(s)


async def _fan(ws: WebSocket, hub: Hub, cid: str, name: str, outbox: Outbox, app: int) -> None:
    """A spectator's phone: reactions, a shaker, a lighter, applause by shaking — nothing else."""
    s = hub.join_fan(cid, name, outbox, app)
    if not isinstance(s, FanSession):
        await ws.send_text(json.dumps({"type": "error", "error": s}, ensure_ascii=False))
        await ws.close(code=1013)
        return
    await ws.send_text(json.dumps({"type": "welcome", "fan": True, "slot": 0, "num": s.num, "color": s.color,
                                   "name": s.name}, ensure_ascii=False))
    task = asyncio.create_task(_sender(ws, outbox))
    try:
        while True:
            m = await ws.receive()
            if m["type"] == "websocket.disconnect":
                break
            try:
                msg = json.loads(m.get("text") or "")
                kind = msg.get("type")
            except (ValueError, AttributeError):
                continue
            if kind == "react":
                hub.react("fan:" + cid, str(msg.get("kind")), s.name, s.color)
            elif kind in ("shake", "cheer", "light"):
                hub.fan("fan:" + cid, s.key, s.name, s.color, msg)
            elif kind == "vote":
                hub.vote_cast("fan:" + cid, None, msg.get("id"), msg.get("stars"))
            elif kind == "name":
                s.name = str(msg.get("name") or s.name)[:40]
    except WebSocketDisconnect:
        pass
    finally:
        task.cancel()
        hub.leave_fan(s)


async def _gun_frame(hub, s, msg: dict, outbox: Outbox) -> None:
    try:
        outbox.put(await asyncio.to_thread(hub.gun_frame, s, msg))
    finally:
        s.gun_busy = False


@router.websocket("/ws/stage")
async def ws_stage(ws: WebSocket) -> None:
    hub = _hub()
    await ws.accept()
    outbox = Outbox(asyncio.get_running_loop())
    hub.join_stage(outbox)
    task = asyncio.create_task(_sender(ws, outbox))
    try:
        while True:
            text = await ws.receive_text()
            try:
                msg = json.loads(text)
                if msg.get("type") == "playback" and msg.get("song") is not None:
                    hub.report(msg, outbox)
                elif msg.get("type") == "listen":               # the warm-up / race page: the phones' voice frames
                    slot = msg.get("slot")
                    hub.listen(outbox, None if slot is None else int(slot), on=not msg.get("off"),
                               kind=msg["for"] if msg.get("for") in LISTEN_KINDS else "warmup")
                elif msg.get("type") == "race":                 # the race page's state → the phones
                    if msg.get("phase") == "off":
                        hub.race_end(outbox)
                    else:
                        hub.race_update(outbox, msg)
                elif msg.get("type") == "hunt":                 # the hunt page's state → the phones
                    if msg.get("phase") == "off":
                        hub.hunt_end(outbox)
                    else:
                        hub.hunt_update(outbox, msg)
                elif msg.get("type") == "planets":              # the planets page's state → the phones
                    if msg.get("phase") == "off":
                        hub.planets_end(outbox)
                    else:
                        hub.planets_update(outbox, msg)
                elif msg.get("type") == "turkeys":              # the turkey race page's state → the phones
                    if msg.get("phase") == "off":
                        hub.turkeys_end(outbox)
                    else:
                        hub.turkeys_update(outbox, msg)
                elif msg.get("type") == "hockey":               # the air hockey page's state → the phones
                    if msg.get("phase") == "off":
                        hub.hockey_end(outbox)
                    else:
                        hub.hockey_update(outbox, msg)
                elif msg.get("type") == "vote":                 # the player page: the room rates the song that ended
                    if msg.get("cmd") == "open" and msg.get("song") is not None:
                        hub.vote_open(outbox, msg)
                    elif msg.get("cmd") == "close":
                        hub.vote_close(outbox)
            except (ValueError, TypeError, KeyError, AttributeError):
                continue                                         # one malformed message is not a reason to hang up
    except WebSocketDisconnect:
        pass
    finally:
        task.cancel()
        hub.leave_stage(outbox)


@router.get("/api/live")
def live_status() -> dict:
    """Phones, their sync and the stage's playback (for checking a setup)."""
    return _hub().status()
