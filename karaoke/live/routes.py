"""WebSocket endpoints (protocol in `karaoke/live/__init__.py`). The app sets `HUB` at startup."""
from __future__ import annotations

import asyncio
import json
import struct
import time

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from ..i18n import _
from .hub import PROTO, Hub, Outbox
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
    elif int(hello.get("rate") or 0) != RATE:
        err = _("нужна частота {rate} Гц", rate=RATE)
    if err:
        await ws.send_text(json.dumps({"type": "error", "error": err}, ensure_ascii=False))
        await ws.close(code=1008)
        return
    outbox = Outbox(asyncio.get_running_loop())
    s = hub.join_phone(str(hello["id"])[:80], str(hello.get("name") or "")[:40], outbox)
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
    except WebSocketDisconnect:
        pass
    finally:
        for t in tasks:
            t.cancel()
        hub.leave_phone(s)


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
                elif msg.get("type") == "listen":               # the warm-up page: a phone's voice frames
                    slot = msg.get("slot")
                    hub.listen(outbox, None if slot is None else int(slot), on=not msg.get("off"))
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
