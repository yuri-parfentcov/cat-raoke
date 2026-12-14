from karaoke import ultrastar as us

SAMPLE = """#TITLE:Test Song
#ARTIST:Some Artist
#MP3:Some Artist - Test Song.mp3
#BPM:300,5
#GAP:1234
#VIDEO:a=abc123,v=def456,co=https://x/y.jpg
#LANGUAGE:English
: 0 4 5 Hel
: 4 4 7 lo 
* 8 4 9 world
- 14
: 16 2 -3 again
E
"""


def test_roundtrip_absolute():
    song = us.parse(SAMPLE)
    assert song.title == "Test Song"
    assert song.artist == "Some Artist"
    assert song.bpm == 300.5
    assert song.gap == 1234
    notes = song.notes
    assert [n.text for n in notes] == ["Hel", "lo ", "world", "again"]
    assert notes[2].kind == "*"
    assert notes[3].pitch == -3
    assert song.video_meta() == {"a": "abc123", "v": "def456", "co": "https://x/y.jpg"}
    assert song.lyrics() == "Hello world\nagain"
    out = us.dumps(song)
    assert us.parse(out).body == song.body
    assert "#TITLE:Test Song" in out
    assert out.strip().endswith("E")
    # canonical order: TITLE before ARTIST before MP3
    assert out.index("#TITLE") < out.index("#ARTIST") < out.index("#MP3") < out.index("#BPM")


def test_relative_converted_to_absolute():
    text = """#TITLE:R
#ARTIST:A
#BPM:200
#GAP:0
#RELATIVE:YES
: 0 2 1 a
: 2 2 1 b
- 5 6
: 0 2 1 c
- 3 4
: 1 2 1 d
E
"""
    song = us.parse(text)
    assert "RELATIVE" not in song.headers
    starts = [n.start for n in song.notes]
    assert starts == [0, 2, 6, 11]
    breaks = [i for i in song.body if isinstance(i, us.LineBreak)]
    assert breaks[0].start == 5 and breaks[0].end == 6
    assert breaks[1].start == 9 and breaks[1].end == 10


def test_duet_markers_and_cp1252():
    text = "#TITLE:D\n#ARTIST:X\n#BPM:100\n#GAP:0\nP1\n: 0 1 1 caf\xe9\nP2\n: 2 1 1 b\nE\n"
    song = us.parse(us.decode_bytes(text.encode("cp1252")))
    assert song.is_duet
    assert song.notes[0].text == "caf\xe9"
    assert us.dumps(song).count("P1") == 1


def test_safe_filename():
    assert us.safe_filename('AC/DC - T.N.T: "x"?') == "AC_DC - T.N.T_ _x__"


def test_timed_lines_and_duet_filter():
    text = "#TITLE:D\n#ARTIST:X\n#BPM:150\n#GAP:1000\nP1\n: 0 4 1 a \n: 4 4 2 b\n- 10\nP2\n: 12 4 3 c\n- 18\nP3\n: 20 2 4 d\nE\n"
    song = us.parse(text)
    all_lines = song.timed_lines()
    assert [len(l["notes"]) for l in all_lines] == [2, 1, 1]
    assert all_lines[0]["start"] == 1000 and all_lines[0]["notes"][1]["end"] == 1000 + round(8 * 60000 / 600)
    p1 = song.timed_lines(player=1)
    assert [n["text"] for l in p1 for n in l["notes"]] == ["a ", "b", "d"]
    p2 = song.timed_lines(player=2)
    assert [n["text"] for l in p2 for n in l["notes"]] == ["c", "d"]
