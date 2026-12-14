"""Singing through a phone (karaoke/live): the player scores each phone in the browser and saves it here, by the
phone's name. Shown at the end of the song (personal records), on the song page (best per singer) and on the
warm-up page (each singer's history, next to their warm-ups)."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from .warmup import _singer

router = APIRouter()

# Voice detection version the scores were made with. Scores before SCORE_TUNED were made before the detection was
# tuned to real rooms (music partly taken for the voice): shown with a mark, as possibly too high.
SCORE_VER = 1
SCORE_TUNED = 2
# Records (personal best, the song page) count attempts that sang at least this share of the song's notes: the score
# is over the notes sung, so a short easy piece would beat the whole song. Shorter attempts stay in the history.
RECORD_PART = 0.5


def _state():
    from .app import state

    return state


def _num(v, lo: float, hi: float) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if lo <= x <= hi else None


@router.post("/songs/{song_id}/scores")
async def scores_save(song_id: int, request: Request):
    """{"play_id": n|null, "complete": bool, "singers": [{"key", "name", "score" 0..10000, "hit" %, "part" 0..1}]}
    → each singer's best at this song before this attempt (for "new record") and whether this attempt counts for
    records (sang at least RECORD_PART of the song). Sent again with the same key = update."""
    state = _state()
    if not state.db.song(song_id):
        raise HTTPException(404)
    try:
        data = await request.json()
    except ValueError:
        raise HTTPException(400, "bad json")
    if not isinstance(data, dict) or not isinstance(data.get("singers"), list):
        raise HTTPException(400, "bad json")
    play_id = data.get("play_id") if isinstance(data.get("play_id"), int) else None
    out = []
    for s in data["singers"][:8]:
        if not isinstance(s, dict) or not isinstance(s.get("key"), str) or not s["key"].strip():
            continue
        score, name = _num(s.get("score"), 0, 10000), _singer(s.get("name"))
        if score is None or not name:
            continue
        key = s["key"][:80]
        part = _num(s.get("part"), 0, 1)
        before = state.db.score_best(song_id, name, but_key=key, min_part=RECORD_PART)
        state.db.score_save(key, song_id, play_id, name, int(round(score)), _num(s.get("hit"), 0, 100),
                            part, bool(data.get("complete")), SCORE_VER)
        out.append({"key": key, "name": name, "best_before": before,
                    "counts": part is None or part >= RECORD_PART, "part": part})
    return {"singers": out}
