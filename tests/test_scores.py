"""Singing through a phone: scores saved per singer (the phone's name), records, the song page and the history."""
import json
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
    folder = tmp_path / "songs" / "Savage - Only You"
    folder.mkdir(parents=True)
    sid = db.upsert_song(artist="Savage", title="Only You", folder=str(folder), base="Savage - Only You")
    return TestClient(web.app), db, sid


def send(c, sid, complete, *singers, play_id=None):
    r = c.post(f"/songs/{sid}/scores", json={"play_id": play_id, "complete": complete, "singers": list(singers)})
    assert r.status_code == 200
    return {s["name"]: (s["best_before"] if s["counts"] else ("short", s["best_before"])) for s in r.json()["singers"]}


def test_scores_records_and_updates(client):
    c, db, sid = client
    pid = db.play_start(sid)
    a = {"key": "p1.1.1", "name": " Риппер ", "score": 4200, "hit": 51.3, "part": 0.98}
    b = {"key": "p1.1.2", "name": "Маша", "score": 6100, "hit": 70, "part": 1}
    assert send(c, sid, True, a, b, play_id=pid) == {"Риппер": None, "Маша": None}     # first time for both
    # the page sends the same attempt again on leaving (not "to the end" this time): updated, still complete
    assert send(c, sid, False, {**a, "score": 4300}) == {"Риппер": None}
    rows = db.q("SELECT singer, score, complete, play_id, ver FROM scores ORDER BY id")
    assert [tuple(r) for r in rows] == [("Риппер", 4300, 1, pid, 1), ("Маша", 6100, 1, pid, 1)]
    # the next attempt: compared with the best before it
    assert send(c, sid, True, {**a, "key": "p1.2.1", "score": 5000}) == {"Риппер": 4300}
    # a third of the song: kept, but not for records — even when its score (over what was sung) is higher
    assert send(c, sid, False, {**a, "key": "p2.1.1", "score": 9100, "part": 0.3}) == {"Риппер": ("short", 5000)}
    assert send(c, sid, True, {**a, "key": "p3.1.1", "score": 5200}) == {"Риппер": 5000}       # 9100 is not the record
    best = [(r["singer"], r["score"], r["n"]) for r in db.song_best_scores(sid, min_part=0.5)]
    assert best == [("Маша", 6100, 1), ("Риппер", 5200, 4)]


def test_bad_scores_are_skipped(client):
    c, db, sid = client
    assert c.post(f"/songs/{sid + 1}/scores", json={"singers": []}).status_code == 404
    assert c.post(f"/songs/{sid}/scores", json={"singers": "x"}).status_code == 400
    got = send(c, sid, True, {"key": "k1", "name": "", "score": 10}, {"key": "k2", "name": "A", "score": 20000},
               {"name": "A", "score": 10}, {"key": "k3", "name": "A", "score": 10, "hit": 900, "part": -1})
    assert got == {"A": None}
    assert [tuple(r) for r in db.q("SELECT key, score, hit, part FROM scores")] == [("k3", 10, None, None)]


def test_song_page_and_singer_history(client):
    c, db, sid = client
    send(c, sid, True, {"key": "a", "name": "Риппер", "score": 7450, "hit": 80, "part": 1})
    send(c, sid, False, {"key": "b", "name": "Риппер", "score": 3100, "hit": 60, "part": 0.4})
    page = c.get(f"/songs/{sid}").text
    assert 'id="bestScores"' in page and "7 450" in page and "3 100" not in page and "до настройки" in page
    wu = c.get("/warmup").text
    rows = re.findall(r'<tr data-singer="Риппер" class="old">(.*?)</tr>', wu, re.S)
    assert len(rows) == 2 and "Savage — Only You" in rows[0]
    assert "3 100" in rows[0] and "не до конца" in rows[0] and "спето 40%" in rows[0]  # newest first; too short
    assert "🏆" in rows[1]
    data = json.loads(re.search(r'id="wuData">(.*?)</script>', wu, re.S).group(1))
    assert data["singers"] == ["Риппер"]                                                # in the person switcher
    db.delete_song(sid)
    assert db.q("SELECT COUNT(*) FROM scores")[0][0] == 0
