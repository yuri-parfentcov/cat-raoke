"""Распевка (vocal warm-up): the page and the session log. Exercises, reference tones and pitch scoring run in
static/warmup.js; the server only renders context (when you last sang, history, songs to start with) and stores results."""
from __future__ import annotations

import json
import random
from datetime import datetime, timedelta

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import HTMLResponse

router = APIRouter()


def _ctx():
    from .app import render, state

    return render, state


def _days_since(ts: str | None) -> int | None:
    if not ts:
        return None
    try:
        return (datetime.now().date() - datetime.fromisoformat(ts).date()).days
    except ValueError:
        return None


HISTORY_PER_SINGER = 12
SONGS_PER_SINGER = 15
NAME_MAX = 40                                 # the app lets a phone be named anything; keep it sane


def _singer(v) -> str:
    """The singer's name as sent by the page: the phone's name, '' = this computer's microphone."""
    return " ".join(str(v).split())[:NAME_MAX] if isinstance(v, str) else ""


_NOTE_NAMES = ["C", "C♯", "D", "D♯", "E", "F", "F♯", "G", "G♯", "A", "A♯", "B"]


def _note(m: int | None) -> str:
    return f"{_NOTE_NAMES[m % 12]}{m // 12 - 1}" if m is not None else ""


@router.get("/warmup", response_class=HTMLResponse)
def warmup_page(request: Request):
    render, state = _ctx()
    # everyone's last warm-ups, 12 per singer; the page shows the one who sings now (others on a click)
    history, per = [], {}
    for r in state.db.warmups(1000):
        h = dict(r)
        h["singer"] = h.get("singer") or ""
        if per.get(h["singer"], 0) >= HISTORY_PER_SINGER:
            continue
        per[h["singer"]] = per.get(h["singer"], 0) + 1
        h["range"] = f"{_note(h['low'])}–{_note(h['high'])}" if h["low"] and h["high"] else ""
        history.append(h)
    # songs sung through a phone, 15 per singer (karaoke/web/scores.py)
    from .scores import RECORD_PART, SCORE_TUNED

    sung, per_s = [], {}
    for r in state.db.singer_scores(1000, min_part=RECORD_PART):
        h = dict(r)
        if per_s.get(h["singer"], 0) >= SONGS_PER_SINGER:
            continue
        per_s[h["singer"]] = per_s.get(h["singer"], 0) + 1
        sung.append(h)
    last_at = {}                              # singers: the most recently active first (warm-ups or songs)
    for h in history + sung:
        last_at[h["singer"]] = max(last_at.get(h["singer"], ""), h["started_at"])
    singers = sorted(last_at, key=lambda k: last_at[k], reverse=True)
    latest = {}                               # each singer's last warm-up, for the line at the top
    for h in history:
        latest.setdefault(h["singer"], h)
    last = state.db.last_played_at()
    songs = [dict(r) for r in state.db.songs_with_stats()]
    first = sorted((s for s in songs if s["plays"]), key=lambda s: (-s["plays"], s["artist"].lower()))[:8]
    if len(first) < 8:  # not much history yet: fill up with random songs
        rest = [s for s in songs if not s["plays"]]
        random.shuffle(rest)
        first += rest[: 8 - len(first)]
    return render(request, "warmup.html", last_sung=last, days_since=_days_since(last),
                  history=history, latest=latest, first_songs=first, sung=sung, score_tuned=SCORE_TUNED,
                  wu_data={"singers": singers, "profiles": state.db.warmup_profiles()})


def _num(data: dict, key: str, lo: float, hi: float) -> float | None:
    try:
        v = float(data.get(key))
    except (TypeError, ValueError):
        return None
    return v if lo <= v <= hi else None  # NaN fails both comparisons


@router.post("/warmup/log")
async def warmup_log(request: Request):
    _, state = _ctx()
    try:
        data = await request.json()
    except ValueError:
        raise HTTPException(400, "bad json")
    if not isinstance(data, dict):
        raise HTTPException(400, "bad json")
    secs = _num(data, "seconds", 0, 6 * 3600) or 0.0
    details = data.get("details") if isinstance(data.get("details"), list) else []
    if secs < 5 or not details:
        raise HTTPException(400, "empty warm-up")
    low, high = _num(data, "low", 20, 100), _num(data, "high", 20, 100)
    wid = state.db.warmup_add(
        started_at=(datetime.now() - timedelta(seconds=secs)).isoformat(timespec="seconds"),
        seconds=round(secs, 1),
        accuracy=_num(data, "accuracy", 0, 100),
        cents=_num(data, "cents", -1200, 1200),
        breath=_num(data, "breath", 0, 120),
        low=int(low) if low is not None else None,
        high=int(high) if high is not None else None,
        details=json.dumps(details, ensure_ascii=False)[:20000],
        singer=_singer(data.get("singer")),
    )
    return {"id": wid}


# settings that belong to the singer, not to the computer (the microphone, the source and the volume stay per computer)
_PROFILE_KEYS = {
    "low": lambda v: int(v) if isinstance(v, (int, float)) and 20 <= v <= 100 else None,
    "high": lambda v: int(v) if isinstance(v, (int, float)) and 20 <= v <= 100 else None,
    "mode": lambda v: v if v in ("call", "together") else None,
    "tol": lambda v: v if isinstance(v, (int, float)) and 5 <= v <= 100 else None,
    "tempo": lambda v: v if isinstance(v, (int, float)) and 0.5 <= v <= 2 else None,
    "ex": lambda v: {str(k)[:20]: bool(x) for k, x in list(v.items())[:30]} if isinstance(v, dict) else None,
}


@router.post("/warmup/profile")
async def warmup_profile(request: Request):
    """Save one singer's warm-up settings: {"singer": "...", "settings": {"low", "high", "mode", "tol", "tempo", "ex"}}."""
    _, state = _ctx()
    try:
        data = await request.json()
    except ValueError:
        raise HTTPException(400, "bad json")
    if not isinstance(data, dict) or not isinstance(data.get("settings"), dict):
        raise HTTPException(400, "bad json")
    clean = {k: f(data["settings"].get(k)) for k, f in _PROFILE_KEYS.items()}
    state.db.warmup_profile_set(_singer(data.get("singer")), clean)
    return {"ok": True}
