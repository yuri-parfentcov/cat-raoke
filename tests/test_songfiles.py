import os
from pathlib import Path

import pytest

from karaoke import songfiles
from karaoke import ultrastar as us

LONG = "\\\\?\\" if os.name == "nt" else ""
SUFFIXES = (".txt", ".mp3", " [VOC].mp3", " [INSTR].mp3", " [CO].jpg")


def make_song(songs: Path, base: str, artist: str = "A", title: str = "T") -> Path:
    """A library song folder as assemble() leaves it (created via \\\\?\\ so a too-long one can be made too)."""
    folder = songs / base
    os.makedirs(LONG + str(folder))
    for suf in SUFFIXES[1:]:
        with open(LONG + str(folder / (base + suf)), "wb") as f:
            f.write(b"x")
    txt = (f"#VERSION:1.1.0\n#TITLE:{title}\n#ARTIST:{artist}\n#MP3:{base}.mp3\n#AUDIO:{base}.mp3\n"
           f"#VOCALS:{base} [VOC].mp3\n#INSTRUMENTAL:{base} [INSTR].mp3\n#COVER:{base} [CO].jpg\n"
           "#BPM:300\n#GAP:0\n: 0 4 5 la\nE\n")
    with open(LONG + str(folder / f"{base}.txt"), "w", encoding="utf-8", newline="\n") as f:
        f.write(txt)
    return folder


def test_rename_moves_folder_files_and_headers(tmp_path: Path):
    folder = make_song(tmp_path, "A - T")
    (folder / "A - T2.mp3").write_bytes(b"y")  # not one of the song's files: stays as it is
    new_folder, base = songfiles.rename_song(folder, "A - T", "  Кино ", "Группа\nкрови")
    assert base == "Кино - Группа крови" and new_folder == tmp_path / base and not folder.exists()
    assert {p.name for p in new_folder.iterdir()} == {base + s for s in SUFFIXES} | {"A - T2.mp3"}
    song = us.load(new_folder / f"{base}.txt")
    assert (song.artist, song.title) == ("Кино", "Группа крови")
    for key in ("MP3", "AUDIO", "VOCALS", "INSTRUMENTAL", "COVER"):
        assert song.get(key).startswith(base) and (new_folder / song.get(key)).is_file()
    assert song.notes[0].text == "la"


def test_rename_case_only(tmp_path: Path):
    folder = make_song(tmp_path, "Kino - gruppa krovi")
    new_folder, base = songfiles.rename_song(folder, "Kino - gruppa krovi", "Kino", "Gruppa Krovi")
    assert [p.name for p in tmp_path.iterdir()] == ["Kino - Gruppa Krovi"]
    assert (new_folder / "Kino - Gruppa Krovi [INSTR].mp3").is_file()


def test_rename_refuses_existing_name_and_empty(tmp_path: Path):
    folder = make_song(tmp_path, "A - T")
    make_song(tmp_path, "B - U")
    with pytest.raises(songfiles.RenameError, match="уже есть"):
        songfiles.rename_song(folder, "A - T", "b", "u")  # Windows: "b - u" is the folder "B - U"
    with pytest.raises(songfiles.RenameError):
        songfiles.rename_song(folder, "A - T", " ", "T")
    assert {p.name for p in folder.iterdir()} == {"A - T" + s for s in SUFFIXES}


@pytest.mark.skipif(os.name != "nt", reason="Windows locks open files")
def test_rename_rolls_back_when_a_file_is_open(tmp_path: Path):
    folder = make_song(tmp_path, "A - T")
    with open(folder / "A - T [INSTR].mp3", "rb"):  # the player is streaming the minus
        with pytest.raises(songfiles.RenameError, match="заняты"):
            songfiles.rename_song(folder, "A - T", "B", "U")
    assert [p.name for p in tmp_path.iterdir()] == ["A - T"]
    assert {p.name for p in folder.iterdir()} == {"A - T" + s for s in SUFFIXES}
    assert us.load(folder / "A - T.txt").title == "T"


@pytest.mark.skipif(os.name != "nt", reason="the 260-character limit is Windows'")
def test_rename_fixes_a_too_long_path(tmp_path: Path):
    old = "Karting-Gusteshov-про картинг - Всем детям бывшей СССР посвящается «Я тебе, конечно, верю, разве могут быть сомненья»"
    folder = make_song(tmp_path, old)
    assert len(str(folder / f"{old} [INSTR].mp3")) > 260 and not (folder / f"{old} [INSTR].mp3").is_file()
    new_folder, base = songfiles.rename_song(folder, old, "Сектор Газа", "Я тебе, конечно, верю")
    assert (new_folder / f"{base} [INSTR].mp3").is_file() and (new_folder / f"{base}.txt").is_file()


def test_rename_route(tmp_path: Path, monkeypatch):
    from fastapi.testclient import TestClient

    from karaoke.config import Settings
    from karaoke.db import Database
    from karaoke.web import app as web

    settings = Settings()
    settings.raw["paths"]["songs"] = str(tmp_path / "songs")
    monkeypatch.setattr(web, "load_settings", lambda: settings)
    monkeypatch.setattr(web.state, "db", Database(tmp_path / "k.db"), raising=False)
    db = web.state.db
    folder = make_song(tmp_path / "songs", "Канал - Видео", "Канал", "Видео")
    sid = db.upsert_song(artist="Канал", title="Видео", folder=str(folder), base="Канал - Видео", video_id="clip")
    other = make_song(tmp_path / "songs", "Ария - Беспечный ангел", "Ария", "Беспечный ангел")
    db.upsert_song(artist="Ария", title="Беспечный ангел", folder=str(other), base="Ария - Беспечный ангел")
    client = TestClient(web.app)

    r = client.post(f"/songs/{sid}/rename", data={"artist": "Ария", "title": "Беспечный ангел"}, follow_redirects=False)
    assert r.status_code == 400 and "уже есть" in r.text and 'value="Беспечный ангел"' in r.text
    db.add_job("url", "https://x", artist="Канал", title="Видео")  # a redo in the queue
    r = client.post(f"/songs/{sid}/rename", data={"artist": "Ария", "title": "Ангел"}, follow_redirects=False)
    assert r.status_code == 400 and "в очереди" in r.text
    db.exec("UPDATE jobs SET status='done'")

    r = client.post(f"/songs/{sid}/rename", data={"artist": "Ария", "title": "Ангел"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == f"/songs/{sid}"
    s = db.song(sid)
    assert (s["artist"], s["title"], s["base"], s["video_id"]) == ("Ария", "Ангел", "Ария - Ангел", None)
    assert Path(s["folder"]) == tmp_path / "songs" / "Ария - Ангел" and not folder.exists()
    page = client.get(f"/songs/{sid}")
    assert page.status_code == 200 and "Ария — Ангел" in page.text and 'id="renameForm"' in page.text
