"""Playlists: pages and htmx partials (sidebar, detail, add-from-library, per-song popover, player next/prev)."""
from __future__ import annotations

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from ..i18n import _

router = APIRouter()


def _ctx():
    from .app import render, state

    return render, state


@router.get("/playlists", response_class=HTMLResponse)
def playlists_page(request: Request, pl: int | None = None):
    render, state = _ctx()
    lists = state.db.playlists()
    current = state.db.playlist(pl) if pl else (state.db.playlist(lists[0]["id"]) if lists else None)
    return render(request, "playlists.html", lists=lists, current=current,
                  items=state.db.playlist_items(current["id"]) if current else [])


@router.get("/playlists/list", response_class=HTMLResponse)
def playlists_list(request: Request, pl: int | None = None):
    render, state = _ctx()
    return render(request, "playlists_list.html", lists=state.db.playlists(), current_id=pl)


@router.post("/playlists", response_class=HTMLResponse)
def playlists_create(request: Request, name: str = Form("")):
    render, state = _ctx()
    pid = state.db.playlist_create(name or _("Новый плейлист"))
    resp = render(request, "playlists_list.html", lists=state.db.playlists(), current_id=pid)
    resp.headers["HX-Trigger"] = '{"playlist-open": %d}' % pid
    return resp


@router.get("/playlists/{pid}", response_class=HTMLResponse)
def playlist_detail(request: Request, pid: int):
    render, state = _ctx()
    p = state.db.playlist(pid)
    if not p:
        raise HTTPException(404)
    resp = render(request, "playlist_detail.html", current=p, items=state.db.playlist_items(pid))
    resp.headers["HX-Push-Url"] = f"/playlists?pl={pid}"
    return resp


@router.post("/playlists/{pid}/rename", response_class=HTMLResponse)
def playlist_rename(request: Request, pid: int, name: str = Form(...)):
    render, state = _ctx()
    state.db.playlist_rename(pid, name)
    resp = render(request, "playlist_detail.html", current=state.db.playlist(pid), items=state.db.playlist_items(pid))
    resp.headers["HX-Trigger"] = "playlists-changed"
    return resp


@router.post("/playlists/{pid}/delete", response_class=HTMLResponse)
def playlist_delete(request: Request, pid: int):
    render, state = _ctx()
    state.db.playlist_delete(pid)
    lists = state.db.playlists()
    current = state.db.playlist(lists[0]["id"]) if lists else None
    resp = render(request, "playlist_detail.html", current=current,
                  items=state.db.playlist_items(current["id"]) if current else [])
    resp.headers["HX-Trigger"] = "playlists-changed"
    return resp


@router.post("/playlists/{pid}/items", response_class=HTMLResponse)
def playlist_add(request: Request, pid: int, song_id: int = Form(...)):
    render, state = _ctx()
    if not state.db.playlist(pid) or not state.db.song(song_id):
        raise HTTPException(404)
    state.db.playlist_add(pid, song_id)
    resp = render(request, "playlist_detail.html", current=state.db.playlist(pid), items=state.db.playlist_items(pid))
    resp.headers["HX-Trigger"] = "playlists-changed"
    return resp


@router.post("/playlists/{pid}/items/{song_id}/delete", response_class=HTMLResponse)
def playlist_remove(request: Request, pid: int, song_id: int):
    render, state = _ctx()
    state.db.playlist_remove(pid, song_id)
    resp = render(request, "playlist_detail.html", current=state.db.playlist(pid), items=state.db.playlist_items(pid))
    resp.headers["HX-Trigger"] = "playlists-changed"
    return resp


@router.post("/playlists/{pid}/reorder")
def playlist_reorder(pid: int, order: str = Form("")):
    _, state = _ctx()
    ids = [int(x) for x in order.split(",") if x.strip().isdigit()]
    state.db.playlist_reorder(pid, ids)
    return Response(status_code=204)


@router.get("/playlists/{pid}/search", response_class=HTMLResponse)
def playlist_search(request: Request, pid: int, q: str = ""):
    render, state = _ctx()
    have = {r["id"] for r in state.db.playlist_items(pid)}
    songs = [s for s in state.db.songs(q, limit=40) if s["id"] not in have] if q.strip() else []
    return render(request, "playlist_add_results.html", current=state.db.playlist(pid), songs=songs, q=q)


@router.get("/playlists/menu/{song_id}", response_class=HTMLResponse)
def playlist_menu(request: Request, song_id: int):
    """Popover for a song: tick the playlists it is in."""
    render, state = _ctx()
    return render(request, "playlist_menu.html", song_id=song_id, lists=state.db.playlists(),
                  member=state.db.playlists_for_song(song_id))


@router.post("/playlists/{pid}/toggle", response_class=HTMLResponse)
def playlist_toggle(request: Request, pid: int, song_id: int = Form(...)):
    render, state = _ctx()
    if song_id in state.db.playlists_for_song(song_id) and False:
        pass
    if pid in state.db.playlists_for_song(song_id):
        state.db.playlist_remove(pid, song_id)
    else:
        state.db.playlist_add(pid, song_id)
    resp = render(request, "playlist_menu.html", song_id=song_id, lists=state.db.playlists(),
                  member=state.db.playlists_for_song(song_id))
    resp.headers["HX-Trigger"] = "playlists-changed"
    return resp


@router.post("/playlists/menu/{song_id}/new", response_class=HTMLResponse)
def playlist_menu_new(request: Request, song_id: int, name: str = Form("")):
    render, state = _ctx()
    pid = state.db.playlist_create(name or _("Новый плейлист"))
    state.db.playlist_add(pid, song_id)
    resp = render(request, "playlist_menu.html", song_id=song_id, lists=state.db.playlists(),
                  member=state.db.playlists_for_song(song_id))
    resp.headers["HX-Trigger"] = "playlists-changed"
    return resp


@router.get("/playlists/{pid}/next")
def playlist_next(pid: int, after: int = 0):
    _, state = _ctx()
    prev, nxt, idx, total = state.db.playlist_neighbours(pid, after)
    p = state.db.playlist(pid)
    return {"playlist": p["name"] if p else "", "index": idx, "total": total,
            "prev": {"id": prev["id"], "artist": prev["artist"], "title": prev["title"]} if prev else None,
            "next": {"id": nxt["id"], "artist": nxt["artist"], "title": nxt["title"]} if nxt else None}


@router.get("/playlists/{pid}/play")
def playlist_play(pid: int):
    _, state = _ctx()
    items = state.db.playlist_items(pid)
    if not items:
        return RedirectResponse(f"/playlists?pl={pid}", status_code=303)
    return RedirectResponse(f"/play/{items[0]['id']}?pl={pid}", status_code=303)
