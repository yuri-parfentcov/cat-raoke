"""The library «По исполнителям»: groups collapsed by default, open for a search / the 🚩 filter; the tile's last line."""
import re
from pathlib import Path

import pytest

from karaoke.db import Database


@pytest.fixture
def client(tmp_path: Path, monkeypatch):
    from fastapi.testclient import TestClient

    from karaoke.web import app as web

    db = Database(tmp_path / "k.db")
    monkeypatch.setattr(web.state, "db", db, raising=False)
    for artist, title in [("Savage", "Only You"), ("Savage", "Don't Cry Tonight"), ("Dido", "White Flag")]:
        folder = tmp_path / "songs" / f"{artist} - {title}"
        folder.mkdir(parents=True)
        db.upsert_song(artist=artist, title=title, folder=str(folder), base=f"{artist} - {title}")
    return TestClient(web.app), db


def groups(html):
    return re.findall(r'<details class="artist-group" data-key="([^"]*)"( open)?>', html)


def test_groups_collapsed_by_default(client):
    c, db = client
    html = c.get("/", params={"group": "1"}).text
    assert sorted(k for k, _ in groups(html)) == ["dido", "savage"]
    assert all(not o for _, o in groups(html))                        # all collapsed
    assert 'data-found="0"' in html and "libGroups(true)" in html and "libGroups(false)" in html
    assert html.count('class="gcovers"') == 2                         # mini covers in the collapsed rows
    assert "▶ Спеть все (2)" in html                                  # Savage: both songs in a row
    dido = db.q("SELECT id FROM songs WHERE artist='Dido'")[0]["id"]
    assert f'href="/play/{dido}" onclick="event.stopPropagation()" title="Петь: White Flag">▶ Спеть</a>' in html
    # grouping is remembered (cookie): the plain «Библиотека» link opens it the same way, still collapsed
    again = c.get("/").text
    assert len(groups(again)) == 2 and all(not o for _, o in groups(again))


def test_search_and_flag_filter_open_the_found_groups(client):
    c, db = client
    html = c.get("/", params={"group": "1", "q": "savage"}).text
    assert groups(html) == [("savage", " open")] and 'data-found="1"' in html
    sid = db.q("SELECT id FROM songs WHERE title='White Flag'")[0]["id"]
    db.set_redo_flag(sid, True)
    html = c.get("/", params={"group": "1", "flagged": "1"}).text
    assert groups(html) == [("dido", " open")]


def test_tile_stats_are_the_last_line(client):
    c, _ = client
    html = c.get("/", params={"group": "0"}).text
    tile = html[html.index('<a class="tile-link"'):]
    tile = tile[:tile.index('</a>')]
    assert tile.index('class="tags"') < tile.index('class="stat"')     # badges, then «ещё не пели» at the bottom
    assert "ещё не пели" in tile


def test_toolbar_rows_and_summary(client):
    """Toolbar: 1) search + add + rescan, 2) order, view switch, 🚩, expand/collapse (shown in the artist view);
    the summary under it has no second 🚩 counter and no buttons."""
    c, db = client
    html = c.get("/", params={"group": "0"}).text
    bar = html[html.index('<form id="libctl"'):html.index('<form id="librescan"')]
    top, view = bar[bar.index('class="libtop"'):bar.index('class="libview"')], bar[bar.index('class="libview"'):]
    assert 'id="libq"' in top and 'href="/add"' in top and 'form="librescan"' in top
    assert 'name="sort"' in view and 'class="seg"' in view and 'class="btn toggle flagtoggle' in view and "libGroups(true)" in view
    assert 'data-group="0"' in bar and 'data-v="0" aria-pressed="true"' in bar           # «Плитками» is on
    assert '<form id="librescan" method="post" action="/library/rescan" hidden></form>' in html
    assert c.get("/", params={"group": "1"}).text.count('data-group="1"') == 1         # the expand/collapse buttons show
    sid = db.q("SELECT id FROM songs WHERE title='White Flag'")[0]["id"]
    db.set_redo_flag(sid, True)
    part = c.get("/", params={"group": "1"}, headers={"HX-Request": "true"}).text     # what the toolbar swaps in
    stats = part[part.index('<div class="libstats">'):]
    stats = stats[:stats.index("</div>")]
    assert "<b>3</b> песни" in stats and "<b>2</b> исполнителя" in stats
    assert "переделк" not in stats and "<button" not in stats
    assert "libGroups(" not in part                                                     # those live in the toolbar now
    flagged = c.get("/", params={"flagged": "1"}, headers={"HX-Request": "true"}).text
    assert "🚩 Найдено: <b>1</b> песня" in flagged


def test_search_by_words_ignores_case_and_yo(tmp_path: Path):
    """SQLite LIKE ignores case only for Latin letters: «пугачева» used to find nothing. Every word of the
    query is looked for in artist + title, in any order; ё = е; a dash may be left out; romanized works too."""
    db = Database(tmp_path / "k.db")
    for artist, title in [("Алла Пугачёва", "Надо же"), ("Алла Пугачёва", "Арлекино"), ("КАР-МЭН", "Чао, бамбино"),
                          ("Кино", "Группа крови"), ("ВИА ГРА", "Цветок и нож"), ("Savage", "Only You")]:
        folder = tmp_path / "songs" / f"{artist} - {title}"
        folder.mkdir(parents=True)
        db.upsert_song(artist=artist, title=title, folder=str(folder), base=f"{artist} - {title}")

    def found(q):
        return sorted(f"{s['artist']} — {s['title']}" for s in db.songs_with_stats(q))

    assert found("пугачева") == found("ПУГАЧЁВА") == ["Алла Пугачёва — Арлекино", "Алла Пугачёва — Надо же"]
    assert found("пугачева надо") == found("надо пугачёва") == ["Алла Пугачёва — Надо же"]
    assert found("кармэн") == found("кар-мэн") == ["КАР-МЭН — Чао, бамбино"]
    assert found("kino") == found("кино") == ["Алла Пугачёва — Арлекино", "Кино — Группа крови"]  # not «цветоК И Нож»
    assert found("only you") == ["Savage — Only You"] and found("  ") == found("") and len(found("")) == 6
    assert found("пугачева savage") == []
    assert [s["title"] for s in db.songs("группа", limit=5)] == ["Группа крови"]           # the party / playlist search
