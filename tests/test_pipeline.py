import re
import shutil
import subprocess
from pathlib import Path

import pytest

from karaoke import ultrastar as us
from karaoke.config import Settings
from karaoke.pipeline import usdb
from karaoke.pipeline.assemble import assemble
from karaoke.pipeline.fetch import Acquired, youtube_id
from karaoke.pipeline.separate import Stems

ROW_HTML = (
    '<tr class="list_tr1" data-songid="1234" data-lastchange="1700000000" onclick="x">\n'
    '<td><audio><source src="data/sample.mp3"></audio></td>'
    '<td><img src="data/cover/1234.jpg"></td>'
    "<td>Queen</td>\n"
    '<td><a href="?link=detail&id=1234">Bohemian Rhapsody</a></td>\n'
    "<td>Rock</td>\n<td>1975</td>\n<td>SingStar</td>\n<td>Yes</td>\n<td>English</td>\n<td>someone</td>\n"
    '<td><img src="images/star.png"><img src="images/star.png"><img src="images/half_star.png"></td>\n'
    "<td>4321</td></tr>"
)


def test_usdb_row_regex():
    m = usdb.SONG_LIST_ROW_REGEX.search(ROW_HTML)
    assert m, "row regex did not match"
    s = usdb.UsdbClient._row(m)
    assert (s.song_id, s.artist, s.title, s.language) == (1234, "Queen", "Bohemian Rhapsody", "English")
    assert s.golden_notes and s.rating == 2.5 and s.views == 4321
    assert s.cover_url == usdb.BASE_URL + "data/cover/1234.jpg"


def test_youtube_id():
    assert youtube_id("https://www.youtube.com/watch?v=jNQXAC9IVRw&t=1") == "jNQXAC9IVRw"
    assert youtube_id("https://youtu.be/jNQXAC9IVRw") == "jNQXAC9IVRw"
    assert youtube_id("jNQXAC9IVRw") == "jNQXAC9IVRw"
    assert youtube_id("not a url") is None


def test_meta_tag():
    assert us.parse_meta_tag("a=abc,v=def,co=https://x/y.jpg") == {"a": "abc", "v": "def", "co": "https://x/y.jpg"}
    assert us.parse_meta_tag("Artist - Title.mp4") == {}


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg required")
def test_assemble_builds_song_folder(tmp_path: Path):
    def wav(name: str) -> Path:
        p = tmp_path / name
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
                        "-ac", "2", "-ar", "44100", str(p)], check=True)
        return p

    src, voc, ins = wav("src.wav"), wav("voc.wav"), wav("ins.wav")
    settings = Settings()
    settings.raw["paths"]["songs"] = str(tmp_path / "songs")
    settings.raw["pipeline"]["guide_vocal_db"] = "-12"
    settings.ensure_dirs()
    song = us.parse("#TITLE:T\n#ARTIST:A\n#BPM:300\n#GAP:100\n#VIDEO:a=x\n#ENCODING:UTF8\n: 0 4 5 la\nE\n")
    acq = Acquired(wav=src, original=src, artist="Ignored", title="Ignored", cover=None, duration=1.0, yt_id="x")
    res = assemble(song, acq, Stems(voc, ins), tmp_path / "work", settings, lambda m: None, notes_source="usdb")
    assert res.folder.name == "A - T"
    names = {p.name for p in res.folder.iterdir()}
    assert names == {"A - T.txt", "A - T.mp3", "A - T [VOC].mp3", "A - T [INSTR].mp3"}
    out = us.load(res.txt)
    assert out.get("VERSION") == "1.1.0"
    assert out.get("AUDIO") == "A - T.mp3" and out.get("MP3") == "A - T.mp3"
    assert out.get("INSTRUMENTAL") == "A - T [INSTR].mp3" and out.get("VOCALS") == "A - T [VOC].mp3"
    assert "VIDEO" not in out.headers and "ENCODING" not in out.headers and "COVER" not in out.headers
    assert out.notes[0].text == "la"
    # re-assembling replaces the folder instead of duplicating it
    assemble(song, acq, Stems(voc, ins), tmp_path / "work", settings, lambda m: None, notes_source="usdb")
    assert len(list((tmp_path / "songs").iterdir())) == 1


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg required")
def test_import_local_wav(tmp_path: Path):
    """A .wav brought in («Добавить», inbox) was copied to source.wav and then converted onto itself: ffmpeg refused."""
    from karaoke.pipeline.fetch import import_local

    src = tmp_path / "Cat - Song.wav"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=1", str(src)],
                   check=True)
    got = import_local(src, tmp_path / "acquire", lambda _m: None)
    assert got.wav.name == "source.wav" and got.wav.stat().st_size > 0
    assert got.original != got.wav and (got.artist, got.title) == ("Cat", "Song")


def test_long_title_fits_windows_path(tmp_path: Path):
    artist = "Karting-Gusteshov-про картинг"
    title = "Всем детям бывшей СССР посвящается «Я тебе, конечно, верю, разве могут быть сомненья»"
    base = us.song_basename(artist, title)
    assert len(base) <= us.MAX_BASENAME and base.startswith("Karting-Gusteshov-про картинг - Всем детям")
    assert base == us.song_basename(artist, title)  # a redo lands in the same folder
    assert base != us.song_basename(artist, title + " (live)")  # ... and another song does not
    assert len(rf"D:\karaoke\songs\{base}\{base} [INSTR].flac") < 260
    assert us.song_basename("A", "T/?") == "A - T__"


def test_translit():
    assert usdb.translit("Руки Вверх!") == "Ruki Vverkh!"
    assert usdb.has_cyrillic("Кино") and not usdb.has_cyrillic("Kino")


def test_clean_hallucinations():
    from karaoke.pipeline.transcribe import clean_hallucinations

    song = us.parse("#TITLE:T\n#ARTIST:A\n#BPM:300\n#GAP:0\n"
                    ": 0 2 1 Суб~\n: 2 2 1 титры \n- 5\n: 6 2 1 Я \n: 8 2 1 пою\n- 11\n"
                    ": 12 2 1 Thanks \n: 14 2 1 for \n: 16 2 1 watching\nE\n")
    removed = clean_hallucinations(song)
    assert removed == 5
    assert [n.text for n in song.notes] == ["Я ", "пою"]
    assert not isinstance(song.body[0], us.LineBreak)
    assert us.dumps(song).count("- ") == 0


def test_clean_hallucinations_takes_continuations_and_split_words():
    from karaoke.pipeline.transcribe import clean_hallucinations

    song = us.parse("#TITLE:T\n#ARTIST:A\n#BPM:300\n#GAP:0\n"
                    ": 0 2 1 Суб\n: 2 2 1 ~\n: 4 2 1 тит\n: 6 2 1 ~ \n- 9\n: 10 2 1 ры\n: 12 2 1 ~\n- 15\n"
                    ": 16 2 1 Я \n: 18 2 1 пою\n: 20 2 1 ~\nE\n")
    clean_hallucinations(song)
    assert [n.text for n in song.notes] == ["Я ", "пою", "~"]
    assert isinstance(song.body[0], us.Note)


def test_lyrics_parsing():
    from karaoke.pipeline.lyrics import parse_lrc, parse_manual, parse_plain

    lrc = "[00:12.50]Первая строка\n[00:15.00][01:02.30]Припев\n[Chorus]\n\n[00:20.1]Третья"
    lines = parse_lrc(lrc)
    assert [(l["text"], l["start"]) for l in lines] == [("Первая строка", 12500), ("Припев", 15000), ("Третья", 20100), ("Припев", 62300)]
    assert lines[0]["end"] == 15000 and lines[-1]["end"] is None
    plain = parse_plain("Строка один\n\n[Verse 1]\nПрипев:\nСтрока два  ")
    assert [l["text"] for l in plain] == ["Строка один", "Припев:", "Строка два"]
    assert parse_manual(lrc).source == "manual-lrc" and parse_manual("just text").source == "manual"


def test_lyrics_candidate_matching():
    from karaoke.pipeline.lyrics import _extra_words

    assert _extra_words("София Ротару", "Аист на крыше (Remake)", "София Ротару", "Аист на крыше") == 0
    assert _extra_words("Земфира", "ХОЧЕШЬ?", "ХОЧЕШЬ?", "Земфира") == 0               # swapped fields
    assert _extra_words("Земфира", "Хочешь?", "zemfira", "Земфира — Хочешь? (Official Video)") == 0
    assert _extra_words("Линда", "Отпусти меня", "Linda", "Отпусти меня") == 0          # transliteration
    assert _extra_words("Линда", "Отпусти меня", "Валерия", "Отпусти меня") is None    # another artist
    assert _extra_words("Земфира", "Хочешь?", "Земфира", "Кто?") is None
    assert _extra_words("Алексей Глызин", "Доплыву до буйка", "Алексей Глызин", "Доплыву до буйка Live") == 1
    # lyric sites shorten titles: one missing word allowed in loose mode, never a short one
    assert _extra_words("Каролина", "Наш звёздный вечер", "karolina", "Звездный вечер") is None
    assert _extra_words("Каролина", "Наш звёздный вечер", "karolina", "Звездный вечер", loose=True) == 2
    assert _extra_words("ВИА ГРА", "Я не вернусь", "via gra", "Я вернусь", loose=True) is None


def test_expand_sections():
    from karaoke.pipeline.lyrics import expand_sections

    verses = [["Куплет 1:", "Первая строка", "Вторая строка"],
              ["Припев:", "Припевная раз", "Припевная два"],
              ["Третья строка"],
              ["Припев."],
              ["Четвёртая", "Припев: Инлайн начало", "Инлайн конец", "Припев 2 раза"]]
    assert expand_sections(verses) == [
        "Первая строка", "Вторая строка", "Припевная раз", "Припевная два", "Третья строка",
        "Припевная раз", "Припевная два", "Четвёртая", "Инлайн начало", "Инлайн конец",
        "Инлайн начало", "Инлайн конец", "Инлайн начало", "Инлайн конец"]


def test_usdb_down_falls_back_to_auto_notes():
    import httpx
    import pytest

    from karaoke.pipeline.common import PipelineError
    from karaoke.pipeline.prepare import SongRequest, find_usdb_notes, usdb_call

    class Down:
        def find_best_match(self, artist, title):
            raise httpx.ConnectError("[WinError 10061] No connection could be made")

    class Found:
        def find_best_match(self, artist, title):
            class M:
                song_id, artist, title, rating, views = 42, "A", "B", 5, 100
            return M()

    logs = []
    req = SongRequest(kind="url", ref="x", notes="prefer_usdb")
    assert find_usdb_notes(Down(), req, "A", "B", logs.append) is None          # job goes on with auto notes
    assert "USDB unreachable" in logs[-1]
    with pytest.raises(PipelineError, match="USDB .* недоступен"):
        find_usdb_notes(Down(), SongRequest(kind="url", ref="x", notes="usdb_only"), "A", "B", logs.append)
    assert find_usdb_notes(Down(), SongRequest(kind="url", ref="x", usdb_id=7), "A", "B", logs.append) == 7
    assert find_usdb_notes(Found(), req, "A", "B", logs.append) == 42
    assert find_usdb_notes(None, req, "A", "B", logs.append) is None
    with pytest.raises(PipelineError, match="недоступен"):
        usdb_call(lambda: (_ for _ in ()).throw(httpx.ReadTimeout("timed out")))
    assert usdb_call(lambda: 5) == 5


def test_lrc_of_another_length_is_passed_for_checking():
    """An LRC 10–30 s off the recording's length (often only a longer fade-out) keeps its timing, marked "check";
    closer — trusted as before; further off — words only."""
    from karaoke.pipeline.lyrics import _Candidate

    lrc = "[00:42.67]Сон растворился в темноте\n[00:45.06]Я опять иду к тебе\n[04:03.50]О Бамбино"
    for dur, source, check in [(240.0, "lrclib-synced", False), (226.0, "lrclib-synced-check", True),
                               (200.0, "lrclib-plain", False)]:
        lyr = _Candidate("lrclib", "1", "КАР-МЭН", "Чао, бамбино", dur, 0, synced=lrc).to_lyrics(236.6)
        assert lyr.source == source, dur
        assert all(bool(l.get("check")) == check for l in lyr.lines), dur
        assert lyr.synced == (source != "lrclib-plain")


def _lrc_song(n=20, first=40.0, step=3.0, check=True):
    return [{"text": f"строка {i}", "start": int((first + step * i) * 1000), "end": int((first + step * (i + 1)) * 1000),
             **({"check": True} if check else {})} for i in range(n)]


def test_lrc_fixes_chorus_lines_anchored_to_the_wrong_repeat():
    """«Чао, бамбино» (2026-12-13): the chorus repeats; Whisper tied a few of its lines to the next repetition and the
    rest got crammed. The LRC (2.7 s earlier in this recording, longer fade-out) puts them right."""
    import pytest

    from karaoke.pipeline.align_lyrics_helper import apply_lrc

    lines = _lrc_song()
    lrc = [(l["start"] / 1000 - 2.7, l["end"] / 1000 - 2.7) for l in lines]
    total = lrc[19][0] + 0.3                              # the LRC's last line is after this recording's end
    raw = [(s + 0.2, s + 2.0) for s, _ in lrc[:14]]       # 14 anchors agree (shift −2.7 ± 0.2)
    raw += [(s + 7.5, s + 9.0) for s, _ in lrc[14:17]]    # 3 tied to the next chorus repeat
    raw += [None, None, None]                             # 2 not heard, 1 past the end
    out, anchored = apply_lrc(lines, raw, total)
    assert out[0] == pytest.approx((lrc[0][0] + 0.2, lrc[0][1] + 0.2))        # every line: its LRC slot, shifted
    assert all(abs(out[k][0] - (lrc[k][0] + 0.2)) < 0.01 for k in range(14, 19))  # wrong / missing → LRC + the median shift
    assert out[19] is None and anchored == 19                                  # past the end: placed later


def test_lrc_of_another_length_needs_the_transcript_to_agree():
    from karaoke.pipeline.align_lyrics_helper import apply_lrc

    lines = _lrc_song()
    lrc = [(l["start"] / 1000 - 2.7, l["end"] / 1000 - 2.7) for l in lines]
    raw = [(s + 0.2, s + 2.0) for s, _ in lrc[:12]] + [(s + 9.0, s + 10.0) for s, _ in lrc[12:20]]   # 12/20 = 60 %
    out, _ = apply_lrc(lines, raw, 200.0)
    assert out == raw                                     # "check": 60 % is not enough → timing dropped
    out, _ = apply_lrc(_lrc_song(check=False), raw, 200.0)
    assert out[19] != raw[19]                             # an LRC of the same length: 60 % is enough, as before


def test_lrc_lines_follow_the_nearest_anchors_and_ignore_a_bad_end():
    """A take that drifts 1 s over the song: each LRC line moves with its nearest anchors. An anchor whose start
    agrees but whose end ran into the next line (a word tied to the next chorus repeat) does not stretch its line."""
    import pytest

    from karaoke.pipeline.align_lyrics_helper import apply_lrc

    lines = _lrc_song(n=30, check=False)
    lrc = [(l["start"] / 1000, l["end"] / 1000) for l in lines]
    drift = [-2.0 - k / 29 for k in range(30)]                                       # −2.0 … −3.0 s
    raw = [(s + d, s + d + 1.5) for (s, _), d in zip(lrc, drift)]
    raw[15] = (raw[15][0], raw[15][0] + 6.0)                                         # the end 3 s into the next lines
    out, _ = apply_lrc(lines, raw, 300.0)
    for k in (0, 15, 29):
        assert out[k][0] == pytest.approx(lrc[k][0] + drift[k], abs=0.15), k
    assert out[15][1] == pytest.approx(lrc[15][1] + drift[15], abs=0.15)              # ends where the next line starts


def _sung(text, t0, step=0.5):
    return [(w, t0 + i * step, t0 + i * step + 0.4) for i, w in enumerate(text.split())]


def _lost_chorus_song():
    """«Чао, бамбино» in miniature: the chorus is sung four times; in the 3rd one Whisper loops («brrrr…» over the
    passage, the word before it stretched over it too) and hears none of its words."""
    a, b, c, d, e = "ciao bambino", "sing senorina", "give me a chance", "farewell forget the dream", "my heart to you"
    chorus = [a, b, c, a, b, d, e]
    lyric = ["first verse words here", "second verse line again"] + chorus * 3 + chorus[:6] + [a, "i love you"]
    trans = _sung(lyric[0], 2) + _sung(lyric[1], 5)
    t = 20
    for line in chorus:
        trans += _sung(line, t)
        t += 2.5
    t = 40
    for line in [a, b, c, "everybody dance with me and you"]:   # the backing vocal heard instead of the lead
        trans += _sung(line, t)
        t += 2.5
    trans += [("you", 50.0, 61.0), ("brrrrrrrrrrrr", 61.0, 75.0)]
    t = 100                                                      # the 4th chorus after a break, half misheard
    for line in ["ciao bambina", "crying senora", "me a chance", "ciao bambina", "crying senora", d, a, "i love you"]:
        trans += _sung(line, t)
        t += 2.5
    voiced = [False] * 1300                                      # 0.1 s frames
    for _, s, e in trans:
        for f in range(int(s * 10), min(int(e * 10) + 1, int(s * 10) + 5)):
            voiced[f] = True
    for f in range(500, 760):                                    # the lost chorus is sung 50–76 s
        voiced[f] = True
    return [{"text": t} for t in lyric], trans, voiced


def test_whisper_loop_is_dropped_and_its_hole_found():
    from karaoke.pipeline.align_lyrics_helper import clean_transcript, hole_slots, transcript_holes

    lines, trans, voiced = _lost_chorus_song()
    clean = clean_transcript(trans)
    assert not any(w.startswith("brrr") for w, _, _ in clean)
    assert ("you", 50.0, 54.0) in clean                          # stretched over the hole → cut to WORD_MAX_S
    piled = [(w, 257.0 + 0.1 * i, 257.1 + 0.1 * i) for i, w in enumerate("you take my self control you take".split())]
    sung = _sung("i live among the creatures of the night", 260.0, 0.35)   # fast, but singable
    assert clean_transcript(piled + sung) == sung                # 7 words in 0.7 s: the word alignment piled them up
    holes = transcript_holes(clean, voiced)
    lost = [h for h in holes if h[0] <= 55.0 and h[1] >= 76.0]
    assert len(lost) == 1 and lost[0][2] >= 20.0                 # 21 s of singing without a word
    slots = hole_slots(holes, voiced)
    assert len(slots) >= 50 and all(54.0 <= t <= 100.0 for t in slots)


def test_lines_whisper_lost_are_not_tied_to_the_next_repeat():
    """Before: the lost chorus's lines took words of the heard half and of the stretched «you» (wrong times) and the
    rest were squeezed. Now they stay unanchored (placed later by their text) and the next repeat keeps its lines."""
    from karaoke.pipeline.align_lyrics_helper import anchor_lines, clean_transcript, hole_slots, transcript_holes

    lines, trans, voiced = _lost_chorus_song()
    old, _ = anchor_lines(lines, trans)
    assert old[22] is not None and old[22][0] == 50.0            # the bug: «my heart to you» on the stretched word
    clean = clean_transcript(trans)
    raw, _ = anchor_lines(lines, clean, hole_slots(transcript_holes(clean, voiced), voiced))
    assert raw[9][0] == 40.0 and raw[11][0] == 45.0              # the heard half of the 2nd chorus
    assert all(raw[k] is None for k in range(12, 23))            # the rest and the lost 3rd chorus: not heard
    assert raw[23][0] == 100.0 and raw[28][0] == 112.5 and raw[30][0] == 117.5   # the 4th chorus: its own lines


def _repeated_chorus(voice):
    """«Белая улыбка» in miniature: a chorus line written four times, Whisper heard three of them; `voice`: where else
    the vocal track has singing (0.1 s frames)."""
    c = "и мятный холодок во рту"
    lyric = ["дневная луна в небе", "я иду", c, c, c, c, "я провожаю день"]
    trans = _sung(lyric[0], 60) + _sung(c, 86.0) + _sung(c, 94.5) + _sung(c, 103.0) + _sung(lyric[6], 133.0)
    voiced = [False] * 1500
    for a, b in [(s, e) for _, s, e in trans] + [(72.0, 72.8)] + voice:   # «я иду» is sung, not heard
        for f in range(int(a * 10), int(b * 10)):
            voiced[f] = True
    return [{"text": t} for t in lyric], trans, voiced


def test_a_repeat_whisper_missed_is_found_by_the_pace_of_the_others():
    """Before: the three heard repeats went to the first three chorus lines, so the 4th one was put after them (onto
    the instrumental break) and the 1st one, sung before them, was missing. Repeats come at a steady pace: the
    missing one is where that pace puts it on voice."""
    import pytest

    from karaoke.pipeline.align_lyrics_helper import anchor_lines, clean_transcript, hole_slots, transcript_holes

    lines, trans, voiced = _repeated_chorus([(77.0, 79.5), (129.0, 132.0)])   # a breath before the next verse
    clean = clean_transcript(trans)
    slots = hole_slots(transcript_holes(clean, voiced), voiced)
    old, _ = anchor_lines(lines, clean, slots)
    assert old[2][0] == 86.0 and old[5] is None                  # the bug
    raw, _ = anchor_lines(lines, clean, slots, voiced)
    assert [raw[k][0] for k in (3, 4, 5)] == [86.0, 94.5, 103.0]
    assert raw[2] == pytest.approx((77.0, 79.5))                 # the voice 8.5 s before the 2nd: the missing 1st
    assert raw[1] is None and raw[6][0] == 133.0                 # «я иду» is still left to be placed by its text


def test_repeats_stay_when_the_pace_puts_the_missing_one_after_them():
    import pytest

    from karaoke.pipeline.align_lyrics_helper import anchor_lines, clean_transcript, hole_slots, transcript_holes

    lines, trans, voiced = _repeated_chorus([(111.5, 114.0)])
    clean = clean_transcript(trans)
    raw, _ = anchor_lines(lines, clean, hole_slots(transcript_holes(clean, voiced), voiced), voiced)
    assert [raw[k][0] for k in (2, 3, 4)] == [86.0, 94.5, 103.0]
    assert raw[5] == pytest.approx((111.5, 114.0))
    lines, trans, voiced = _repeated_chorus([])                  # no voice where it could be: the match stays
    clean = clean_transcript(trans)
    slots = hole_slots(transcript_holes(clean, voiced), voiced)
    assert anchor_lines(lines, clean, slots, voiced) == anchor_lines(lines, clean, slots)


def test_voice_is_what_the_detector_hears_not_what_is_loud():
    """A vocal track with the bass left in: as loud in the instrumental break as in the verse. Only the frames the
    voice detector hears a voice in count; without the detector, loudness as before."""
    import numpy as np

    from karaoke.pipeline.align_lyrics_helper import voiced_mask

    sr = 16000
    t = np.arange(sr * 10) / sr
    audio = (0.3 * np.sin(2 * np.pi * 55 * t)).astype(np.float32)   # 10 s of bass
    audio[sr * 8:] *= 0.01                                         # the last 2 s nearly silent
    vad = [0.0] * 100
    for k in range(20, 50):                                        # the voice: 2–5 s
        vad[k] = 0.9
    vad[85] = 0.9                                                  # «voice» in the near-silence: too quiet to count
    assert sum(voiced_mask(audio)) == 80                           # loudness: the whole bass part
    mask = voiced_mask(audio, vad=vad)
    assert [k for k, v in enumerate(mask) if v] == list(range(20, 50))
    assert voiced_mask(audio, [("la", 7.0, 7.2)], vad=vad)[70]       # a heard word is voice anyway


def test_unheard_lines_are_placed_by_aligning_their_text(monkeypatch):
    import pytest

    import karaoke.pipeline.align_lyrics_helper as H

    lines = [{"text": t} for t in ["la la", "uno dos", "tres cuatro", "cinco", "fin fin"]]
    raw = [(10.0, 12.0), None, None, None, (60.0, 62.0)]
    spread = [(10.0, 12.0), (12.0, 14.0), (14.0, 16.0), (16.0, 17.0), (60.0, 62.0)]
    calls = []

    def fake_ctc(text, t0, t1, audio, model_a, meta):
        calls.append((text, t0, t1))
        # "uno dos" sung at 30 s, "tres cuatro" not found (None), "cinco" at 40 s
        return ([(30.0 + 0.3 * i, 30.2 + 0.3 * i) for i in range(6)] + [None] * 10
                + [(40.0 + 0.3 * i, 40.2 + 0.3 * i) for i in range(5)])

    monkeypatch.setattr(H, "ctc_chars", fake_ctc)
    out, placed = H.place_runs(lines, raw, spread, None, None, None)
    assert calls == [("uno dos tres cuatro cinco", 12.0, 60.0)]  # one alignment over the whole gap
    assert placed == 3 and out[0] == raw[0] and out[4] == raw[4]
    assert out[1] == pytest.approx((30.0, 31.7)) and out[3] == pytest.approx((40.0, 41.4))
    assert out[1][1] <= out[2][0] < out[2][1] <= out[3][0]       # the one not found: between its neighbours

    def piled(text, t0, t1, audio, model_a, meta):  # «Hijo de la luna»: the whole run in about a second
        return [(30.0 + 0.055 * i, 30.03 + 0.055 * i) for i in range(21)]  # each line alone would pass

    monkeypatch.setattr(H, "ctc_chars", piled)
    out, placed = H.place_runs(lines, raw, spread, None, None, None)
    assert out == spread and placed == 0                         # not believed → the spread stays

    def broken(*a):
        raise RuntimeError("no model")

    monkeypatch.setattr(H, "ctc_chars", broken)
    out, placed = H.place_runs(lines, raw, spread, None, None, None)
    assert out == spread and placed == 0                         # alignment failed → the spread stays


def test_edge_lines_are_not_stretched_over_an_outro_or_intro():
    """«Калейдоскоп» 2026-12-19: the last line's words were piled up in the transcript (dropped), so the line was packed
    after the one before over voiced time at the rough pace — across a 22-second outro onto a sound at 211 s."""
    import pytest

    from karaoke.pipeline.align_lyrics_helper import fill_windows

    lines = [{"text": "засветят звёзды в отражении я"}, {"text": "пишу в подъезде я люблю тебя"}]
    voiced = [False] * 2200
    for a, b in [(1822, 1891), (2114, 2147)]:                      # the last chorus line, then a sound in the outro
        for f in range(a, b):
            voiced[f] = True
    out = fill_windows(lines, [(182.2, 184.0), None], 220.0, voiced, pad=False)
    assert out[1] == pytest.approx((184.0, 189.1))
    lines = [{"text": "блеск ядовитых фонарей"}, {"text": "следит за лицами людей"}]
    voiced = [False] * 1200
    for a, b in [(50, 60), (900, 940)]:                            # a sound in the intro, then the first line
        for f in range(a, b):
            voiced[f] = True
    out = fill_windows(lines, [None, (94.0, 97.0)], 120.0, voiced, pad=False)
    assert out[0] == pytest.approx((90.0, 94.0))


def test_whole_lyric_alignment_tokens():
    from karaoke.pipeline.align_lyrics_helper import ctc_tokens

    d = {"<pad>": 0, "|": 1, "е": 2, "л": 3, "к": 4, "а": 5, "'": 6, "i": 7, "m": 8}
    toks, owner = ctc_tokens([{"text": "Ёлка 2"}, {"text": "I’m"}], d, 0)
    assert toks == [2, 3, 4, 5, 1, 7, 6, 8]          # ё → е when the model has no ё; digits left out; ’ → '
    assert owner == [0, 0, 0, 0, -1, 1, 1, 1]


def test_whole_lyric_alignment_drops_stray_edge_letters():
    """USDB 2026-12-20: the first letter of «All the lights in Miami…» dragged 30 s back into the intro, the last of
    «Do harm» pushed into the instrumental break after it."""
    import pytest

    from karaoke.pipeline.align_lyrics_helper import line_core

    word = [(41.7 + 0.2 * i, 41.8 + 0.2 * i, 0.5) for i in range(12)]
    assert line_core([(11.0, 11.02, 0.1)] + word)[:2] == pytest.approx((41.7, 44.0))
    do_harm = [(89.4, 89.5, .6), (89.6, 89.8, .6), (90.0, 90.2, .5), (90.3, 90.5, .5), (90.6, 90.8, .5)]
    assert line_core(do_harm + [(114.0, 114.1, .05)])[:2] == pytest.approx((89.4, 90.8))
    assert line_core(do_harm[:2] + [(x[0] + 3, x[1] + 3, x[2]) for x in do_harm[2:]])[:2] == pytest.approx((89.4, 93.8))
    assert line_core([]) is None


def test_whole_lyric_spans_become_the_windows():
    import pytest

    from karaoke.pipeline.align_lyrics_helper import use_ctc_spans

    lines = [{"text": t} for t in ["dime luna de plata", "1 2 3", "hijo de la luna", "y las noches"]]
    windows = [(10.0, 13.0), (15.0, 18.0), (20.0, 23.0), (30.0, 33.0)]
    spans = [(9.5, 12.0, .5), None, (21.5, 24.0, .3), (36.0, 38.0, .2)]
    out, n = use_ctc_spans(lines, windows, spans, None, lrc=windows)
    # synced lyrics: a person timed the lines — a span far from its LRC time is not taken
    assert n == 2 and out[0] == (9.5, 12.0) and out[2] == (21.5, 24.0) and out[3] == (30.0, 33.0)
    assert out[1] == (15.0, 18.0)                         # no span: its own window, between the neighbours
    out, n = use_ctc_spans(lines[:3], [(10.0, 13.0), (11.0, 14.0), (20.0, 23.0)],
                           [(9.5, 12.0, .5), (13.5, 13.7, .5), (12.5, 15.0, .3)], None, lrc=[(10.0, 13.0)] * 3)
    assert n == 2 and out[1] == pytest.approx((12.0, 12.5))  # kept inside the gap the neighbours' spans leave


def test_whole_lyric_span_ends_at_a_long_silence():
    """«Калейдоскоп» 2026-12-21: the model hardly heard the last chorus line and spread its letters from 185.8 s over
    the 22-s outro to a stray sound at 213 s — its last syllable was sung there."""
    import pytest

    from karaoke.pipeline.align_lyrics_helper import cut_at_silence, use_ctc_spans

    voiced = [185.0 <= f / 10 < 189.6 or 211.0 <= f / 10 < 214.0 for f in range(2200)]
    assert cut_at_silence(185.8, 213.7, voiced) == pytest.approx(189.6)
    assert cut_at_silence(185.8, 192.0, voiced) == 192.0        # 2.4 s without voice before the span ends: kept
    assert cut_at_silence(186.0, 213.7, None) == 213.7
    quiet_start = [f / 10 >= 190.0 for f in range(2200)]       # a span starting in silence (its voice comes later)
    assert cut_at_silence(185.8, 195.0, quiet_start) == 195.0
    lines = [{"text": "Засветят звёзды, в отражении я"}, {"text": "Пишу в подъезде: я люблю тебя"}]
    out, n = use_ctc_spans(lines, [(182.0, 185.0), (185.0, 189.0)], [(182.5, 185.7, .2), (185.8, 213.7, .1)], voiced)
    assert n == 2 and out[1] == pytest.approx((185.8, 189.6))


def test_the_same_voice_under_different_lines_is_a_repeat_the_lyric_lacks():
    """«Калейдоскоп» 2026-12-21: the chorus is sung twice in a row (one take pasted again), the text had it once —
    the aligner stretched its 4 lines over the 8 sung ones, and nothing said so."""
    import numpy as np

    from karaoke.pipeline.align_lyrics_helper import unwritten_repeats

    sr = 16000
    rng = np.random.default_rng(7)
    take = [rng.standard_normal(int(2.5 * sr)).astype(np.float32) for _ in range(2)]   # the chorus's two lines
    other = rng.standard_normal(int(5.0 * sr)).astype(np.float32)                       # a verse
    gap = np.zeros(sr, dtype=np.float32)
    audio = np.concatenate([gap, take[0], take[1], gap, other, gap, take[0], take[1], gap])   # chorus at 1 s and 13 s
    voiced = [True] * (len(audio) * 10 // sr)

    def line(text, a, b):
        return {"text": text, "start": round(a * 1000), "end": round(b * 1000)}

    written_once = [line("Снег растает и тогда", 1.0, 3.5), line("Засветит солнце", 3.5, 6.0),
                    line("Метаясь между двух огней", 7.0, 9.5), line("Я забывала, что важней", 9.5, 12.0),
                    line("Зима рассудит кто злодей", 13.0, 15.5), line("Тебя", 15.5, 18.0)]
    found = unwritten_repeats(written_once, audio, voiced)
    assert len(found) == 1
    (a0, a1, here), (b0, b1, there) = found[0]
    assert (a0, a1, here) == (1.0, 6.0, [1, 2]) and (b0, b1, there) == (13.0, 18.0, [5, 6])

    written_twice = written_once[:4] + [line("Снег растает и тогда", 13.0, 15.5), line("Засветит солнце", 15.5, 18.0)]
    assert unwritten_repeats(written_twice, audio, voiced) == []   # the repeat is in the text: nothing to say
    assert unwritten_repeats(written_once, audio, [False] * len(voiced)) == []   # no voice there: not compared


def test_vocalise_lines_go_between_their_neighbours_over_the_voice():
    """«Hijo de la luna» 2026-12-20: the alignment model does not hear «Ah» in a sung «a-a-a-ah»; it put both «Ah»
    lines into the second before «Hijo de la luna», 4–5 s after they are sung."""
    import pytest

    from karaoke.pipeline.align_lyrics_helper import use_ctc_spans

    lines = [{"text": t} for t in ["qué pretendes hacer con un niño", "Ah", "Ah", "Hijo de la luna"]]
    spans = [(78.0, 82.8, .66), (87.3, 89.3, .03), (89.3, 90.0, .01), (90.2, 93.6, .68)]
    voiced = [78.0 <= f / 10 < 89.0 or f / 10 >= 90.2 for f in range(1000)]
    out, n = use_ctc_spans(lines, [(0.0, 1.0)] * 4, spans, voiced)
    assert n == 2 and out[0] == (78.0, 82.8) and out[3] == (90.2, 93.6)
    assert out[1] == pytest.approx((82.8, 85.9)) and out[2] == pytest.approx((85.9, 89.0))
    out, n = use_ctc_spans(lines, [(0.0, 1.0)] * 4, [spans[0], (84.0, 85.0, .5), spans[2], spans[3]], voiced)
    assert out[1] == (84.0, 85.0)                         # heard surely: its own span


def test_language_names_become_codes():
    from karaoke.pipeline.transcribe import lang_code

    assert [lang_code(v) for v in ("English", "Spanish", " ru ", "pt-BR", "", None, "Klingon", "auto")] == \
        ["en", "es", "ru", "pt", "", "", "", ""]
