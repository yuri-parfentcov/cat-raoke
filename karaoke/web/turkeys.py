"""Индюшачьи бега (the turkey race): a game for the TV. The phones are plain microphones; the voice drives each
player's flock of turkeys — steps on one's own note, long strokes in the water, a higher note over the hay bales, a
lower one to call the strays back. The whole game runs in static/turkeys.js; the server only passes the phones' voices
to the page and the page's state to the phones (karaoke/live)."""
from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

router = APIRouter()


@router.get("/turkeys", response_class=HTMLResponse)
def turkeys_page(request: Request, t: int | None = None):
    from .app import render

    return render(request, "turkeys.html", seed=t if t is not None and 0 < t < 1_000_000 else None)
