"""Охота (the hunt): a game for the TV. The phones are guns (the app's gun screen): the server turns each phone's
orientation into a point of the screen (karaoke/live/hunt.py), the page (static/hunt.js) runs the game. The four ammo
crates in the screen's corners carry the stickers the phones' cameras calibrate by — a reload."""
from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from ..live.hunt import CODES, sticker

router = APIRouter()


@router.get("/hunt", response_class=HTMLResponse)
def hunt_page(request: Request):
    from .app import render

    return render(request, "hunt.html", stickers=[sticker(i) for i in range(len(CODES))])
