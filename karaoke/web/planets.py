"""Планеты (the planets): a game for the TV. An artillery duel between planets in the screen's corners, seen from
above: each phone (the app's cannon screen) drives its cannon over its planet with a joystick, aims it by tilting and
fires by holding the button. The whole game runs in static/planets.js; the server only passes the phones' controls to
the page and the page's state to the phones (karaoke/live)."""
from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

router = APIRouter()


@router.get("/planets", response_class=HTMLResponse)
def planets_page(request: Request):
    from .app import render

    return render(request, "planets.html")
