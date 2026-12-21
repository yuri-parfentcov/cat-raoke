"""The song's text editor: words fixed like a document keep their notes, lines moved in time, the history behind
«Вернуть как было», the editor's pages and the «Заново по тексту» job (karaoke/lyrics_edit.py, web/editor.py,
pipeline/realign.py)."""
from pathlib import Path

import pytest

from karaoke import config, i18n, lyrics_edit as E, ultrastar as us
from karaoke.db import Database

SONG = """#TITLE:T
#ARTIST:A
#MP3:A - T.mp3
#VOCALS:A - T [VOC].mp3
#BPM:300
#GAP:1000
: 0 4 5 Ве
: 4 4 7 тер_
: 10 6 5 дует_
- 20
: 24 4 3 Ти
: 28 4 3 хо_
: 34 8 2 ночь
: 42 4 2 ~_
E
""".replace("_", " ")  # a word ends with a space (an editor would strip it at a line end)


def song() -> us.Song:
    return us.parse(SONG)


def words(s: us.Song) -> list[list[tuple[str, int, int]]]:
    return [[(w.text, w.notes[0].start, w.notes[-1].end) for w in line.words] for line in E.parse_lines(s)[0]]


def test_the_text_is_lines_of_words():
    assert E.editable_text(song()) == "Ветер дует\nТихо ночь"
    assert words(song()) == [[("Ветер", 0, 8), ("дует", 10, 16)], [("Тихо", 24, 32), ("ночь", 34, 46)]]


def test_the_same_text_changes_nothing():
    res = E.edit_words(song(), "Ветер дует\nТихо ночь")
    assert us.dumps(res.song) == us.dumps(song())
    assert (res.kept, res.changed, res.removed) == (4, 0, 0)


def test_punctuation_and_case_keep_the_notes():
    res = E.edit_words(song(), "ветер, дует!\nТихо ночь…")
    assert res.changed == 0
    assert [(n.start, n.length, n.pitch) for n in res.song.notes] == [(n.start, n.length, n.pitch) for n in song().notes]
    assert E.editable_text(res.song) == "ветер, дует!\nТихо ночь…"


def test_a_replaced_word_takes_the_old_ones_time_and_melody():
    res = E.edit_words(song(), "Ветер воет\nТихо ночь")
    assert (res.kept, res.changed, res.removed) == (3, 1, 0)
    got = words(res.song)
    assert got[0][0] == ("Ветер", 0, 8) and got[1] == [("Тихо", 24, 32), ("ночь", 34, 46)]
    assert got[0][1] == ("воет", 10, 16)
    new = [n for n in res.song.notes if 10 <= n.start < 16]
    assert [n.text for n in new] == ["во", "ет "] and {n.pitch for n in new} == {5}


def test_a_new_word_goes_into_the_pause_next_to_it():
    res = E.edit_words(song(), "Ветер дует сильно\nТихо ночь")
    got = words(res.song)
    assert got[0][:2] == [("Ветер", 0, 8), ("дует", 10, 16)] and got[1] == [("Тихо", 24, 32), ("ночь", 34, 46)]
    text, start, end = got[0][2]
    assert text == "сильно" and 16 <= start and end <= 24


def test_lines_follow_the_new_text_and_deleted_words_go():
    res = E.edit_words(song(), "Ветер\nдует Тихо ночь")
    assert res.kept == 4 and [len(ln) for ln in words(res.song)] == [1, 3]
    breaks = [b for b in res.song.body if isinstance(b, us.LineBreak)]
    assert len(breaks) == 1 and 8 <= breaks[0].start <= 10
    res = E.edit_words(song(), "Ветер\nТихо ночь")
    assert res.removed == 1 and "дует" not in us.dumps(res.song)
    with pytest.raises(ValueError):
        E.edit_words(song(), "  \n ")


def test_dashes_and_words_sung_on_one_note():
    s = us.parse("#BPM:300\n#GAP:0\n: 0 4 5 to el_\n: 6 2 5 —_\n: 10 4 5 mar_\nE\n".replace("_", " "))
    assert E.editable_text(s) == "to el — mar"
    assert us.dumps(E.edit_words(s, "to el — mar").song) == us.dumps(s)
    res = E.edit_words(s, "to el — mar —")            # a typed dash gets no note of its own
    assert len(res.song.notes) == 3 and E.editable_text(res.song) == "to el — mar —"
    res = E.edit_words(s, "to el amor — mar")           # «to el» is re-spread with the new word: still two words
    assert E.editable_text(res.song) == "to el amor — mar"
    assert E.syllabify("won’t,") == ["won’t,"] and E.syllabify("«Привет,»") == ["«При", "вет,»"]


def test_retime_moves_and_stretches_lines():
    s = song()
    spans = [{"start": x["start"], "end": x["end"]} for x in E.song_lines_ms(s)]
    assert spans == [{"start": 1000, "end": 1800}, {"start": 2200, "end": 3300}]
    spans[1] = {"start": 2700, "end": 3800}          # 10 beats later
    moved = E.retime(s, spans)
    assert words(moved) == [[("Ветер", 0, 8), ("дует", 10, 16)], [("Тихо", 34, 42), ("ночь", 44, 56)]]
    spans = [{"start": 1000, "end": 3000}, {"start": 2200, "end": 3300}]   # line 1 runs into line 2: it ends there
    clipped = E.retime(s, spans)
    first = E.parse_lines(clipped)[0][0].notes
    assert first[0].start == 0 and first[-1].end == 24
    assert words(clipped)[1] == [("Тихо", 24, 32), ("ночь", 34, 46)]
    with pytest.raises(ValueError):
        E.retime(s, spans[:1])
    # the song's timing correction (+ = lyrics earlier) is applied the way the player applies it
    assert E.song_lines_ms(s, 200)[0]["start"] == 800
    assert us.dumps(E.retime(s, [{"start": 800, "end": 1600}, {"start": 2000, "end": 3100}], 200)) == us.dumps(s)


def test_history_and_undo(tmp_path: Path):
    txt = tmp_path / "A - T.txt"
    txt.write_text(SONG, encoding="utf-8")
    before = us.dumps(us.load(txt))
    E.save(txt, E.edit_words(us.load(txt), "Ветер воет\nТихо ночь").song, "words")
    vs = E.versions(txt)
    assert len(vs) == 1 and vs[0]["kind"] == "words" and E.editable_text(us.load(txt)) == "Ветер воет\nТихо ночь"
    cur = us.load(txt)
    cur.set("TITLE", "T2")                            # renamed since: the name stays
    us.save(cur, txt)
    back = E.undo(txt)
    assert back["kind"] == "words" and E.versions(txt) == [] and E.undo(txt) is None
    restored = us.load(txt)
    assert restored.get("TITLE") == "T2" and E.editable_text(restored) == "Ветер дует\nТихо ночь"
    restored.set("TITLE", "T")
    assert us.dumps(restored) == before
    for k in range(E.HISTORY_KEEP + 5):
        E.backup(txt, "sync")
    assert len(E.versions(txt)) == E.HISTORY_KEEP


# --- the pages and the job ----------------------------------------------------------------------------------------

@pytest.fixture
def web(tmp_path: Path, monkeypatch):
    from fastapi.testclient import TestClient

    from karaoke.web import app as web

    monkeypatch.setattr(config, "SETTINGS_FILE", tmp_path / "settings.toml")
    db = Database(tmp_path / "k.db")
    monkeypatch.setattr(web.state, "db", db, raising=False)
    monkeypatch.setattr(web, "_server_language", lambda: "ru")
    i18n.configure(lambda: web._server_language())
    folder = tmp_path / "songs" / "A - T"
    folder.mkdir(parents=True)
    (folder / "A - T.txt").write_text(SONG, encoding="utf-8")
    sid = db.upsert_song(artist="A", title="T", folder=str(folder), base="A - T", note_count=7)
    yield TestClient(web.app), db, sid, folder / "A - T.txt"


def test_editor_pages(web):
    client, db, sid, txt = web
    page = client.get(f"/songs/{sid}/edit")
    assert page.status_code == 200 and "Ветер дует\nТихо ночь</textarea>" in page.text
    assert f'href="/songs/{sid}/edit"' in client.get(f"/songs/{sid}").text
    v = E.version(txt)

    r = client.post(f"/songs/{sid}/edit/words", data={"text": "Ветер воет\nТихо ночь", "v": v}, follow_redirects=False)
    assert r.status_code == 303 and "saved=1" in r.headers["location"] and "changed=1" in r.headers["location"]
    assert E.editable_text(us.load(txt)) == "Ветер воет\nТихо ночь" and len(E.versions(txt)) == 1
    assert db.song(sid)["note_count"] == 8                                  # «во-ет»: one note more
    page = client.get(r.headers["location"]).text
    assert "Вернуть как было до правки слов" in page and "новых или исправленных — 1" in page

    r = client.post(f"/songs/{sid}/edit/words", data={"text": "Другое", "v": v}, follow_redirects=False)
    assert "err=" in r.headers["location"] and E.editable_text(us.load(txt)) == "Ветер воет\nТихо ночь"  # changed since

    data = client.get(f"/songs/{sid}/edit/lines.json").json()
    assert [x["text"] for x in data["lines"]] == ["Ветер воет", "Тихо ночь"]
    lines = [{"start": x["start"], "end": x["end"]} for x in data["lines"]]
    lines[1] = {"start": lines[1]["start"] + 500, "end": lines[1]["end"] + 500}
    assert client.post(f"/songs/{sid}/edit/sync", json={"v": "old", "lines": lines}).status_code == 409
    r = client.post(f"/songs/{sid}/edit/sync", json={"v": data["v"], "lines": lines}).json()
    assert r["ok"] and r["undo"]["label"] == "↶ Вернуть как было до синхронизации" and len(E.versions(txt)) == 2
    assert E.song_lines_ms(us.load(txt))[1]["start"] == 2700

    r = client.post(f"/songs/{sid}/edit/undo", data={"tab": "sync"}, follow_redirects=False)
    assert "tab=sync" in r.headers["location"] and "undone=sync" in r.headers["location"]
    assert E.song_lines_ms(us.load(txt))[1]["start"] == 2200 and E.editable_text(us.load(txt)) == "Ветер воет\nТихо ночь"
    client.post(f"/songs/{sid}/edit/undo", data={"tab": "words"})
    assert us.dumps(us.load(txt)) == us.dumps(us.parse(SONG)) and db.song(sid)["note_count"] == 7

    r = client.post(f"/songs/{sid}/edit/realign", data={"text": "Ветер воет\nТихо ночь", "language": "ru"},
                    follow_redirects=False)
    job = db.job(int(r.headers["location"].rsplit("/", 1)[1]))
    assert (job["kind"], job["ref"], job["language"], job["status"]) == ("realign", str(sid), "ru", "queued")
    assert f'/jobs/{job["id"]}' in client.get(f"/songs/{sid}/edit?tab=realign").text   # «пересчёт уже идёт»
    assert "время по тексту" in client.get("/jobs").text


def test_realign_job(web, tmp_path: Path, monkeypatch):
    from karaoke.pipeline import realign as R
    from karaoke.pipeline.worker import Worker

    client, db, sid, txt = web
    s = us.load(txt)
    s.set("MEDLEYSTARTBEAT", "10")
    us.save(s, txt)
    (txt.parent / "A - T [VOC].mp3").write_bytes(b"x")
    got = {}

    def fake_align(wav, lines, artist, title, work, settings, log, language="", check_fit=True):
        got.update(lines=[ln["text"] for ln in lines], language=language, check_fit=check_fit)
        new = us.parse("#BPM:300\n#GAP:1500\n#LANGUAGE:Russian\n: 0 4 5 Ве\n: 4 4 5 тер \n: 8 4 5 воет \nE\n")
        return new, 0.9, "ветер воет", [[[116.7, 128.8, [9, 10]], [128.7, 140.8, [11, 12]], [165.3, 176.8, []]]]

    monkeypatch.setattr(R, "to_wav", lambda src, dst, log: dst)
    monkeypatch.setattr(R, "notes_from_lyrics", fake_align)
    s = config.load_settings()
    s.raw.setdefault("paths", {})["work"] = str(tmp_path / "work")
    s.save()
    job_id = db.add_job("realign", str(sid), artist="A", title="T", notes_policy="auto", language="", lyrics="Ветер воет")
    Worker(db)._run_job(db.job(job_id))

    job = db.job(job_id)
    assert job["status"] == "done" and job["song_id"] == sid, job["error"]
    assert got == {"lines": ["Ветер воет"], "language": "", "check_fit": False}
    out = us.load(txt)
    assert out.get("GAP") == "1500" and out.get("TITLE") == "T" and out.get("MEDLEYSTARTBEAT") == ""
    assert out.get("CREATOR") == "karaoke-prep (lyrics aligned)" and E.editable_text(out) == "Ветер воет"
    row = db.song(sid)
    assert (row["note_count"], row["notes_source"], row["lyrics_fit"], row["language"]) == (3, "lyrics", 0.9, "Russian")
    # the same voice holding different lines: the song page asks the host to listen there
    page = client.get(f"/songs/{sid}").text
    assert "в тексте не хватает повтора" in page
    assert "1:56–2:08 (строки 9–10) · 2:08–2:20 (строки 11–12) · 2:45–2:56 (строк нет)" in page
    r = client.post(f"/songs/{sid}/repeats/dismiss", follow_redirects=False)
    assert r.status_code == 303 and db.song(sid)["repeats"] == ""
    assert "в тексте не хватает повтора" not in client.get(f"/songs/{sid}").text
    assert [v["kind"] for v in E.versions(txt)] == ["realign"]
    assert not (tmp_path / "work" / f"job-{job_id}").exists()
