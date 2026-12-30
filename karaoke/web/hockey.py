"""Аэрохоккей (the air hockey): a game for the TV. Up to four paddles guard goals on the sides of a rectangle; each
phone (the app's paddle screen) moves its paddle along its side by tilting, catches the puck with its round button
and picks the point of the puck the shot goes into (its spin); a raspberry blown into the phone speeds up the puck
its player sent. The whole game runs in static/hockey.js; the server only passes the phones' controls and voices to
the page and the page's state to the phones (karaoke/live)."""
from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

router = APIRouter()


@router.get("/hockey", response_class=HTMLResponse)
def hockey_page(request: Request):
    from .app import render

    return render(request, "hockey.html")
