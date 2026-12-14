"""Songs added by a YouTube link: naming them after the catalogue, finding lyrics, checking the lyrics fit."""
from pathlib import Path

import pytest

from karaoke import ultrastar as us
from karaoke.pipeline import identify as ident
from karaoke.pipeline import lyrics as L


def row(artist, title, duration, rank=100000):
    return {"id": hash((artist, title, duration)) & 0xFFFFFF, "artist": {"name": artist}, "title": title,
            "duration": duration, "rank": rank, "album": {}}


# what Deezer answered on 2026-12-12 for the songs that had been left on auto notes
DEEZER = [
    row("Аида Ведищева", 'Лесной олень (Из к/ф "Ох уж эта Настя!")', 172, 70514),
    row("Аида Ведищева", "Лесной олень (Remastered 2025)", 170, 33299),
    row("Муслим Магомаев", "Луч солнца золотого. Серенада Трубадура (из м/ф «Бременские музыканты»)", 151, 110336),
    row("Муслим Магомаев", 'Колыбельная (Из м/ф "По следам Бременских музыкантов")', 82),
    row("Bad Boys Blue", "Come Back and Stay", 247, 326458),
    row("Bad Boys Blue", "Come Back And Stay", 456, 242104),
    row("Kevin McCoy", "Come Back and Stay", 252),
    row("детские песни", "Песенка красной шапочки", 137),
    row("Непоседы", "Песенка красной шапочки", 162),
    row("Alexey Rybnikov", 'Я тебе, конечно, верю (Из к/ф "Большое Космическое Путешествие")', 176, 219078),
]


@pytest.fixture
def deezer(monkeypatch):
    queries = []

    def fake_get(client, path, **params):
        queries.append(params["q"])
        words = ident._words(params["q"])
        return {"data": [x for x in DEEZER if words & ident._words(x["artist"]["name"] + " " + x["title"])]}
    monkeypatch.setattr(ident, "_get", fake_get)
    return queries


def test_split_video_title():
    assert ident.split_video_title("Советское телевидение. ГОСТЕЛЕРАДИОФОНД", 'Аида Ведищева "Лесной олень" (1971)') \
        == ("Аида Ведищева", "Лесной олень")
    assert ident.split_video_title("x", "Bad Boys Blue - Come Back And Stay 1987") == ("Bad Boys Blue", "Come Back And Stay")
    assert ident.split_video_title("Музыка на советском телевидении",
                                   'Песенка Красной Шапочки из х/ф "Про Красную Шапочку" (1977)') \
        == ("Музыка на советском телевидении", "Песенка Красной Шапочки")
    assert ident.split_video_title("Kino - Topic", "Группа крови (Official Video) [HD]") == ("Kino", "Группа крови")
    assert ident.split_video_title("x", "A World Without You (Michelle) 1988 - Bad Boys Blue")[1] == "Bad Boys Blue"
    # a long lead-in before the quotes is not an artist name: the channel stays the (guessed) artist
    a, t = ident.split_video_title("Karting", "Всем детям бывшей СССР посвящается «Я тебе, конечно, верю»")
    assert a == "Karting" and "Я тебе, конечно, верю" in t


@pytest.mark.parametrize("channel, video, duration, expect", [
    ("Советское телевидение. ГОСТЕЛЕРАДИОФОНД", 'Аида Ведищева "Лесной олень" (1971)', 170, ("Аида Ведищева", "Лесной олень")),
    ("ststt1", "М  Магомаев   Луч Солнца Золотого", 153, ("Муслим Магомаев", "Луч солнца золотого")),
    ("Bad Boys Blue", "Bad Boys Blue - Come Back And Stay 1987", 248, ("Bad Boys Blue", "Come Back and Stay")),
    # the catalogue only has compilations ("детские песни") — not a performer: the name is not changed
    ("Музыка на советском телевидении", 'Песенка Красной Шапочки из х/ф "Про Красную Шапочку" (1977)', 132, None),
    # the song's name is not in the video title at all (a line of it is)
    ("Karting-Gusteshov-про картинг", "Всем детям бывшей СССР посвящается «Я тебе, конечно, верю, разве могут быть "
                                      "сомненья»", 168, None),
])
def test_identify(deezer, channel, video, duration, expect):
    m = ident.identify(video, channel, duration)
    assert (m.artist, m.title) == expect if expect else m is None


def test_candidates_for_the_edit_form(deezer):
    cands = ident.candidates("Всем детям бывшей СССР посвящается «Я тебе, конечно, верю, разве могут быть сомненья»",
                             168, "Karting-Gusteshov-про картинг")
    assert "Я тебе конечно верю" in deezer  # the quoted line is searched too
    assert [(m.artist, m.title) for m in cands][:1] == [("Alexey Rybnikov", "Я тебе, конечно, верю")]
    assert not cands[0].confident and cands[0].delta == 8
    # a name typed into the search box; duplicates (re-releases) merged, the closest length kept
    cands = ident.candidates("bad boys blue come back and stay", 248)
    assert [(m.artist, m.duration) for m in cands if m.artist == "Bad Boys Blue"] == [("Bad Boys Blue", 247)]


HEARD = ("осенью в дождливый серый день проскакал по городу олень он летел над гулкой мостовой рыжий словно лист "
         "осенний золотой мы его по городу искали")
RIGHT = ("Осенью в дождливый серый день\nпроскакал по городу олень\nОн летел над гулкой мостовой,\n"
         "Рыжий, словно лист осенний, золотой")
WRONG = "Луч солнца золотого\nтьмы скрыла пелена\nИ между нами снова\nвдруг выросла стена"


def test_words_fit():
    assert L.words_fit(RIGHT, HEARD) >= L.FIT_OK
    assert L.words_fit(WRONG, HEARD) < L.FIT_BAD
    assert L.words_fit("Солнце светит\nсолнце светит ярко", HEARD) is None  # too little text to tell
    assert L.words_fit("君の名前を呼んでいる夜の街で一人きり", "君の名前を") is None


def test_find_lyrics_by_title_alone(monkeypatch):
    calls = []

    def fake_fetch(artist, title, duration, log, **kw):
        calls.append(artist)
        return L.Lyrics(L.parse_plain(RIGHT), "lrclib-plain") if not artist else None
    monkeypatch.setattr(L, "fetch_lyrics", fake_fetch)
    assert L.find_lyrics("Музыка на советском телевидении", "Песенка Красной Шапочки", 132, lambda m: None)
    assert calls == ["Музыка на советском телевидении", ""]
    calls.clear()
    assert L.find_lyrics("Канал", "Шапочка", 132, lambda m: None) is None and calls == ["Канал"]  # one word: too vague


def test_prepare_names_a_link_and_drops_foreign_lyrics(tmp_path: Path, monkeypatch):
    """A pasted link: the catalogue names the song; lyrics that are not what is sung give way to recognition."""
    from karaoke.config import Settings
    from karaoke.pipeline import prepare as P
    from karaoke.pipeline.fetch import Acquired
    from karaoke.pipeline.separate import Stems
    from karaoke.pipeline.transcribe import LyricsMismatch

    seen = {}
    wav = tmp_path / "a.wav"
    wav.write_bytes(b"")
    monkeypatch.setattr(P, "_usdb_client", lambda settings, log: None)
    monkeypatch.setattr(P, "download_youtube", lambda ref, dest, log: Acquired(
        wav=wav, original=wav, artist="ststt1", title="М Магомаев Луч Солнца Золотого", duration=153.0, yt_id="x",
        extra={"video_title": "М  Магомаев   Луч Солнца Золотого", "channel": "ststt1", "track": False}))
    monkeypatch.setattr(P, "identify", lambda video, channel, duration: ident.Match(
        "Муслим Магомаев", "Луч солнца золотого", "Луч солнца золотого. Серенада", 151, 2, True))
    monkeypatch.setattr(P, "normalize_loudness", lambda src, dst, lufs, log: src)
    monkeypatch.setattr(P, "separate", lambda *a, **k: Stems(wav, wav))

    def fake_find(artist, title, duration, log):
        seen["search"] = (artist, title)
        return L.Lyrics(L.parse_plain(WRONG), "lrclib-plain")
    monkeypatch.setattr(P, "find_lyrics", fake_find)

    def mismatch(*a, **k):
        raise LyricsMismatch("в вокале слышно лишь 9% слов найденного текста")
    monkeypatch.setattr(P, "notes_from_lyrics", mismatch)
    recognised = us.parse("#TITLE:x\n#ARTIST:y\n#BPM:300\n#GAP:0\n: 0 4 5 Луч \n: 4 4 5 солнца\nE\n")
    monkeypatch.setattr(P, "generate_notes", lambda *a, **k: recognised)

    def fake_assemble(song, acquired, stems, work, settings, log, notes_source, artist=None, title=None):
        seen["named"] = (acquired.artist, acquired.title)
        return P.Assembled(folder=tmp_path, txt=tmp_path / "x.txt", base="x", artist=acquired.artist, title=acquired.title)
    monkeypatch.setattr(P, "assemble", fake_assemble)

    logs = []
    res = P.prepare(P.SongRequest(kind="url", ref="https://youtu.be/x", notes="auto"), Settings(), tmp_path / "w",
                    log=logs.append)
    assert seen["search"] == seen["named"] == ("Муслим Магомаев", "Луч солнца золотого")
    assert res.notes_source == "auto" and res.lyrics_fit is None and "Луч" in res.heard
    assert any("9%" in m and "recognition" in m for m in logs)
    # a redo carries the library's names: the catalogue is not asked again
    monkeypatch.setattr(P, "identify", lambda *a: pytest.fail("identify called for a named request"))
    P.prepare(P.SongRequest(kind="url", ref="x", artist="A", title="T", notes="auto"), Settings(), tmp_path / "w2",
              log=logs.append)
    assert seen["search"] == ("A", "T")


def test_suggest_and_lyrics_check_routes(tmp_path: Path, monkeypatch):
    from fastapi.testclient import TestClient

    from karaoke.config import Settings
    from karaoke.db import Database
    from karaoke.web import app as web
    from test_songfiles import make_song

    settings = Settings()
    settings.raw["paths"]["songs"] = str(tmp_path / "songs")
    monkeypatch.setattr(web, "load_settings", lambda: settings)
    monkeypatch.setattr(web.state, "db", Database(tmp_path / "k.db"), raising=False)
    monkeypatch.setattr(web, "_lyrics_checks", {})
    db = web.state.db
    folder = make_song(tmp_path / "songs", "ststt1 - М Магомаев Луч Солнца Золотого", "ststt1", "М Магомаев Луч Солнца Золотого")
    sid = db.upsert_song(artist="ststt1", title="М Магомаев Луч Солнца Золотого", folder=str(folder),
                         base=folder.name, notes_source="auto", duration=153.0, heard=HEARD)
    monkeypatch.setattr(web.identify, "candidates", lambda text, duration, channel="": [
        ident.Match("Муслим Магомаев", "Луч солнца золотого", "Луч солнца золотого. Серенада", 151, 2, True)])
    texts = {"Луч солнца золотого": WRONG, "Лесной олень": RIGHT}
    monkeypatch.setattr(web, "find_lyrics", lambda a, t, d, log: L.Lyrics(L.parse_plain(texts[t]), "lrclib-synced")
                        if t in texts else None)
    client = TestClient(web.app)

    page = client.get(f"/songs/{sid}/suggest").text
    assert "Муслим Магомаев" in page and "похоже, это она" in page and 'data-title="Луч солнца золотого"' in page
    good = client.get(f"/songs/{sid}/lyrics-check", params={"artist": "Аида Ведищева", "title": "Лесной олень"}).text
    assert "✓ текст подходит" in good and "слышно в вокале" in good and "LRCLIB" in good
    bad = client.get(f"/songs/{sid}/lyrics-check", params={"artist": "Муслим Магомаев", "title": "Луч солнца золотого"}).text
    assert "другой песни" in bad and "будет отброшен" in bad
    none = client.get(f"/songs/{sid}/lyrics-check", params={"artist": "X", "title": "Нет такой"}).text
    assert "не найден" in none and "по распознаванию" in none

    # save the new name and rebuild: one redo job under the new name, keeping this recording
    r = client.post(f"/songs/{sid}/rename", data={"artist": "Муслим Магомаев", "title": "Луч солнца золотого",
                                                  "redo": "1"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/jobs"
    job = db.one("SELECT * FROM jobs")
    assert (job["artist"], job["title"], job["notes_policy"]) == ("Муслим Магомаев", "Луч солнца золотого", "auto")
    assert db.song(sid)["title"] == "Луч солнца золотого"
