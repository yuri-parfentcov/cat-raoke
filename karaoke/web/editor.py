"""The song's text editor (song page → «✎ Редактировать текст»): three tabs over karaoke/lyrics_edit.py —
words (fix the text like a document), sync (move lines in time while the song plays), realign (new timing for a
whole pasted text from the song's own vocals: a job). Every change keeps the previous version: «Вернуть как было»."""
from __future__ import annotations

from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from .. import lyrics_edit, ultrastar
from ..i18n import N_, _

router = APIRouter()

TABS = ("words", "sync", "realign")
# what a kept version was put aside before (the «Вернуть как было» button says it); translated where shown
KIND_TEXT = {"words": N_("правки слов"), "sync": N_("синхронизации"), "realign": N_("пересчёта по тексту")}
VOCAL_LANGS = [("", N_("язык вокала: как у песни")), ("ru", N_("русский")), ("en", N_("английский")),
               ("es", N_("испанский")), ("de", N_("немецкий")), ("fr", N_("французский")), ("it", N_("итальянский")),
               ("pt", N_("португальский")), ("uk", N_("украинский")), ("pl", N_("польский")), ("ja", N_("японский")),
               ("ko", N_("корейский"))]


def _ctx():
    from .app import render, state, templates

    return render, state, templates


def _song(song_id: int):
    _render, state, _t = _ctx()
    s = state.db.song(song_id)
    if not s:
        raise HTTPException(404)
    txt = Path(s["folder"]) / f"{s['base']}.txt"
    if not txt.is_file():
        raise HTTPException(404, _("файл песни не найден"))
    return s, txt


def _after_change(song_id: int, txt: Path) -> None:
    """The library row follows the file (number of notes)."""
    _render, state, _t = _ctx()
    from ..db import now

    state.db.exec("UPDATE songs SET note_count=?, updated_at=? WHERE id=?",
                  (len(ultrastar.load(txt).notes), now(), song_id))


def _undo_info(txt: Path) -> dict | None:
    """The «Вернуть как было» button: what it undoes and when that version was put aside."""
    from .app import ago, when

    vs = lyrics_edit.versions(txt)
    if not vs:
        return None
    last = vs[0]
    what = _(KIND_TEXT[last["kind"]]) if last["kind"] in KIND_TEXT else last["kind"]
    return {"label": _("↶ Вернуть как было до {what}", what=what), "ago": ago(last["when"]), "when": when(last["when"]),
            "title": _("Прежних версий: {n}. Каждое нажатие возвращает на один шаг назад.", n=len(vs))}


def _back(song_id: int, tab: str, **params) -> RedirectResponse:
    q = "&".join(f"{k}={quote(str(v))}" for k, v in params.items() if v not in (None, ""))
    return RedirectResponse(f"/songs/{song_id}/edit?tab={tab}" + ("&" + q if q else ""), status_code=303)


@router.get("/songs/{song_id}/edit", response_class=HTMLResponse)
def edit_page(request: Request, song_id: int, tab: str = "words", saved: int = 0, kept: int = 0, changed: int = 0,
              removed: int = 0, undone: str = "", err: str = ""):
    render, state, _t = _ctx()
    s, txt = _song(song_id)
    song = ultrastar.load(txt)
    job = state.db.one("SELECT id, status FROM jobs WHERE kind='realign' AND ref=? AND status IN ('queued', 'running') "
                       "ORDER BY id DESC LIMIT 1", (str(song_id),))
    return render(request, "song_edit.html", song=s, tab=tab if tab in TABS else "words",
                  text=lyrics_edit.editable_text(song), v=lyrics_edit.version(txt), undo=_undo_info(txt),
                  kind_text={k: _(v) for k, v in KIND_TEXT.items()},
                  langs=[(c, _(n)) for c, n in VOCAL_LANGS], realign_job=job,
                  saved=saved, kept=kept, changed=changed, removed=removed, undone=undone, err=err)


@router.post("/songs/{song_id}/edit/words")
def edit_words(song_id: int, text: str = Form(""), v: str = Form("")):
    s, txt = _song(song_id)
    if v and v != lyrics_edit.version(txt):
        return _back(song_id, "words", err=_("песню изменили, пока открыт редактор — обновите страницу"))
    try:
        res = lyrics_edit.edit_words(ultrastar.load(txt), text)
    except ValueError as e:
        return _back(song_id, "words", err=str(e))
    if not res.changed and not res.removed and ultrastar.dumps(res.song) == txt.read_text("utf-8"):
        return _back(song_id, "words", saved=1)
    lyrics_edit.save(txt, res.song, "words")
    _after_change(song_id, txt)
    return _back(song_id, "words", saved=1, kept=res.kept, changed=res.changed, removed=res.removed)


@router.get("/songs/{song_id}/edit/lines.json")
def edit_lines(song_id: int):
    """The sync tab's data: lines with their words, in ms as the player shows them (the song's correction applied)."""
    s, txt = _song(song_id)
    offset = int(s["lyric_offset"] or 0)
    return {"v": lyrics_edit.version(txt), "offset": offset,
            "lines": lyrics_edit.song_lines_ms(ultrastar.load(txt), offset)}


@router.post("/songs/{song_id}/edit/sync")
async def edit_sync(request: Request, song_id: int):
    s, txt = _song(song_id)
    data = await request.json()
    if data.get("v") != lyrics_edit.version(txt):
        return JSONResponse({"error": _("песню изменили, пока открыт редактор — обновите страницу")}, status_code=409)
    try:
        spans = [{"start": float(x["start"]), "end": float(x["end"])} for x in data.get("lines", [])]
        song = lyrics_edit.retime(ultrastar.load(txt), spans, int(s["lyric_offset"] or 0))
    except (KeyError, TypeError, ValueError) as e:
        return JSONResponse({"error": str(e)}, status_code=400)
    lyrics_edit.save(txt, song, "sync")
    _after_change(song_id, txt)
    return {"ok": True, "v": lyrics_edit.version(txt), "undo": _undo_info(txt)}


@router.post("/songs/{song_id}/edit/realign")
def edit_realign(song_id: int, text: str = Form(""), language: str = Form("")):
    _render, state, _t = _ctx()
    s, _txt = _song(song_id)
    if not lyrics_edit.tokenize(text):
        return _back(song_id, "realign", err=_("текст пустой"))
    job_id = state.db.add_job("realign", str(song_id), artist=s["artist"], title=s["title"], notes_policy="auto",
                              label=f"{s['artist']} - {s['title']}", language=language.strip(), lyrics=text)
    return RedirectResponse(f"/jobs/{job_id}", status_code=303)


@router.post("/songs/{song_id}/edit/undo")
def edit_undo(song_id: int, tab: str = Form("words")):
    s, txt = _song(song_id)
    back = lyrics_edit.undo(txt)
    if back is None:
        return _back(song_id, tab, err=_("прежних версий нет"))
    _after_change(song_id, txt)
    return _back(song_id, tab if tab in TABS else "words", undone=back["kind"])
