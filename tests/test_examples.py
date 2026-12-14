"""Example songs (karaoke/examples.py): the archive goes only into song folders, the empty library offers them,
the button adds them to the library or says what went wrong."""
import copy
import zipfile
from pathlib import Path

import pytest

from karaoke import examples
from karaoke.config import DEFAULTS, Settings
from karaoke.db import Database

TXT = "#TITLE:Code Monkey\n#ARTIST:Jonathan Coulton\n#MP3:Jonathan Coulton - Code Monkey.mp3\n" \
      "#BPM:300\n#GAP:1000\n: 0 4 5 Code\n: 4 4 5 Mon\n: 8 4 5 key\nE\n"
SONG = "Jonathan Coulton - Code Monkey"


def make_zip(path: Path, members: dict[str, str]) -> Path:
    with zipfile.ZipFile(path, "w") as z:
        for name, text in members.items():
            z.writestr(name, text)
    return path


def test_unpack_takes_only_song_folders(tmp_path):
    songs = tmp_path / "songs"
    songs.mkdir()
    z = make_zip(tmp_path / "e.zip", {
        f"{SONG}/{SONG}.txt": TXT, f"{SONG}/{SONG}.mp3": "mp3", f"{SONG}/LICENSE.md": "CC BY-NC 3.0",
        "../evil.txt": "x", "/abs/evil.txt": "x", "C:/evil.txt": "x", f"{SONG}/sub/evil.txt": "x",
        f"{SONG}/run.exe": "x", "top.txt": "x", f"{SONG}/../../evil.txt": "x",
    })
    assert examples.unpack(z, songs, tmp_path / "staging") == [SONG]
    assert sorted(p.name for p in (songs / SONG).iterdir()) == ["Jonathan Coulton - Code Monkey.mp3",
                                                                "Jonathan Coulton - Code Monkey.txt", "LICENSE.md"]
    assert [p.name for p in songs.iterdir()] == [SONG]
    assert not list(tmp_path.rglob("evil.txt")) and not list(tmp_path.rglob("run.exe"))


def test_unpack_keeps_a_folder_that_is_there(tmp_path):
    songs = tmp_path / "songs"
    (songs / SONG).mkdir(parents=True)
    (songs / SONG / "mine.txt").write_text("my edit")
    z = make_zip(tmp_path / "e.zip", {f"{SONG}/{SONG}.txt": TXT})
    assert examples.unpack(z, songs, tmp_path / "staging") == []
    assert [p.name for p in (songs / SONG).iterdir()] == ["mine.txt"]


def test_unpack_bad_archive(tmp_path):
    (tmp_path / "e.zip").write_bytes(b"<html>not a zip</html>")
    with pytest.raises(examples.ExamplesError):
        examples.unpack(tmp_path / "e.zip", tmp_path, tmp_path / "staging")


@pytest.fixture
def client(tmp_path: Path, monkeypatch):
    from fastapi.testclient import TestClient

    from karaoke.web import app as web

    raw = copy.deepcopy(DEFAULTS)
    raw["paths"].update(songs=str(tmp_path / "songs"), work=str(tmp_path / "work"), inbox=str(tmp_path / "inbox"),
                        db=str(tmp_path / "k.db"))
    settings = Settings(raw)
    settings.ensure_dirs()
    monkeypatch.setattr(web, "load_settings", lambda: settings)
    db = Database(tmp_path / "k.db")
    monkeypatch.setattr(web.state, "db", db, raising=False)
    return TestClient(web.app), db, settings


def test_empty_library_offers_the_examples(client):
    c, db, _ = client
    html = c.get("/").text
    assert 'id="examples"' in html and 'hx-post="/library/examples"' in html
    assert "Jonathan Coulton — Code Monkey" in html and "LICENSE.md" in html
    assert 'id="examples"' not in c.get("/", params={"q": "zzz"}).text     # a search with no hits: not offered
    db.upsert_song(artist="A", title="B", folder="x", base="A - B")
    assert 'id="examples"' not in c.get("/").text                         # a library with songs: not offered


def test_button_adds_the_songs(client, monkeypatch, tmp_path):
    c, db, settings = client
    monkeypatch.setattr(examples, "download", lambda url, dest: make_zip(dest, {
        f"{SONG}/{SONG}.txt": TXT, f"{SONG}/{SONG}.mp3": "mp3", f"{SONG}/LICENSE.md": "CC BY-NC 3.0"}))
    r = c.post("/library/examples", headers={"HX-Request": "true"})
    assert r.status_code == 204 and r.headers["HX-Redirect"] == "/?examples=1"
    rows = db.q("SELECT artist, title, notes_source FROM songs")
    assert [tuple(x) for x in rows] == [("Jonathan Coulton", "Code Monkey", "scan")]
    assert not (settings.work_dir / "example-songs").exists()             # the download is not left behind
    assert "Песни-примеры добавлены: 1" in c.get("/", params={"examples": "1"}).text


def test_button_says_what_went_wrong(client, monkeypatch):
    c, db, _ = client

    def fail(url, dest):
        raise examples.ExamplesError("не удалось скачать песни-примеры: нет сети")

    monkeypatch.setattr(examples, "download", fail)
    html = c.post("/library/examples", headers={"HX-Request": "true"}).text
    assert "нет сети" in html and 'hx-post="/library/examples"' in html     # the box again, with a retry button
    assert not db.q("SELECT id FROM songs")


def _mock_client(monkeypatch, response):
    import httpx

    real = httpx.Client
    monkeypatch.setattr(examples.httpx, "Client", lambda **kw: real(
        transport=httpx.MockTransport(lambda request: response), **{k: v for k, v in kw.items() if k != "verify"}))


def test_download_error_is_short(tmp_path, monkeypatch):
    import httpx

    _mock_client(monkeypatch, httpx.Response(404))
    with pytest.raises(examples.ExamplesError, match=r"^не удалось скачать песни-примеры: HTTP 404$"):
        examples.download("https://example.invalid/e.zip", tmp_path / "e.zip")


def test_download_stops_at_the_size_cap(tmp_path, monkeypatch):
    import httpx

    monkeypatch.setattr(examples, "MAX_BYTES", 1000)
    _mock_client(monkeypatch, httpx.Response(200, content=b"x" * 5000))
    with pytest.raises(examples.ExamplesError, match="больше ожидаемого"):
        examples.download("https://example.invalid/e.zip", tmp_path / "e.zip")
