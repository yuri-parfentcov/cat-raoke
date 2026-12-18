"""Гонка (the race): a game for the TV. The phones are steering wheels (the app's race screen) and the voice is the
gas: a car goes while its singer holds the note on the screen. The whole game runs in static/race.js; the server
only passes the wheels and the voices to the page and the page's state to the phones (karaoke/live)."""
from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

router = APIRouter()


@router.get("/race", response_class=HTMLResponse)
def race_page(request: Request, t: int | None = None):
    from .app import render

    return render(request, "race.html", seed=t if t is not None and 0 < t < 1_000_000 else None)
