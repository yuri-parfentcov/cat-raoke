"""Which song is behind a YouTube upload. The channel name is often not the artist ("Советское телевидение.
ГОСТЕЛЕРАДИОФОНД", "ststt1") and the video title carries years, quotes, "из х/ф …" — with such names neither
USDB nor the lyrics sites find the song. The catalogue (Deezer) gives the real artist / title: a track counts when
its title and artist are words of the video title and its length is close to the upload's."""
from __future__ import annotations

import re
from dataclasses import dataclass

import httpx

from .catalog import _get, strip_variant
from .common import ssl_context
from .lyrics import TRANSLIT, _has

BRACKET = re.compile(r"[\(\[][^\)\]]*[\)\]]")
YEAR = re.compile(r"(?<!\w)(?:19|20)\d\d(?!\w)")
# bracketed parts that are not part of the song's name
BRACKET_JUNK = re.compile(r"(?:19|20)\d\d|official|video|audio|lyric|\bhd\b|\bhq\b|4k|remaster|клип|текст|"
                          r"\blive\b|концерт|версия|version|[кхмт]/ф|фильм|\bиз\b|\bfrom\b|\bost\b", re.I)
FILM = re.compile(r"\s+(?:из|from)\s+(?:[кхмт]/ф|[кхмт]-ф|кинофильма|фильма|мультфильма|телефильма|мюзикла|"
                  r"оперы|сериала)\b.*$", re.I)  # 'Песенка Красной Шапочки из х/ф "Про Красную Шапочку"'
QUOTE_OPEN, QUOTES = "«\"“„", "«»\"“”„"
SEPARATORS = (" - ", " – ", " — ", " | ")
WORD = re.compile(r"\w+")
NOISE = {"official", "video", "audio", "lyrics", "lyric", "hd", "hq", "4k", "clip", "klip", "mv", "remastered",
         "remaster", "topic"}
DURATION_MAX_S = 30  # a longer / shorter take is another edit (extended mix, TV cut): not "this" recording


def _clean(title: str) -> str:
    """Video title without the parts that are not the song's name; quotes are kept (they mark the title)."""
    t = BRACKET.sub(lambda m: " " if BRACKET_JUNK.search(m.group(0)) else m.group(0), title or "")
    t = FILM.sub("", t)
    t = YEAR.sub(" ", t)  # "Come Back And Stay 1987"
    return re.sub(r"\s+", " ", t).strip(" -–—|.,")


def _unquote(s: str) -> str:
    return re.sub(r"\s+", " ", "".join(" " if c in QUOTES else c for c in s)).strip(" -–—|.,")


def split_video_title(uploader: str, title: str) -> tuple[str, str]:
    """(artist, title) read off a YouTube upload: "Artist - Title", 'Artist "Title"', else the channel is the
    artist (a guess: often it is a fan channel)."""
    t = _clean(title)
    for sep in SEPARATORS:
        if sep in t:
            a, b = t.split(sep, 1)
            if _unquote(a) and _unquote(b):
                return _unquote(a), _unquote(b)
    m = re.match(rf"^([^{QUOTES}]+?)\s*[{QUOTE_OPEN}]([^{QUOTES}]+)[{QUOTES}]\s*$", t)
    if m and len(m.group(1).split()) <= 4:  # 'Аида Ведищева "Лесной олень"'; a long lead-in is not a name
        return _unquote(m.group(1)), _unquote(m.group(2))
    artist = re.sub(r"\s*-\s*topic$", "", uploader or "", flags=re.I).strip()
    return artist, _unquote(t) or (title or "").strip()


def _words(s: str) -> set[str]:
    words = {w.translate(TRANSLIT) for w in WORD.findall((s or "").lower().replace("ё", "е"))}
    return {w for w in words if len(w) >= 2 and w not in NOISE and not YEAR.fullmatch(w)}


@dataclass
class Match:
    artist: str
    title: str             # the catalogue title, without "(из к/ф …)", "(Remastered)"; shortened to what the video says
    full_title: str        # as the catalogue has it
    duration: int
    delta: int | None      # seconds off the upload's length
    confident: bool        # sure enough to name the song automatically
    coverage: float = 0.0  # share of the video title's words this match explains
    rank: int = 0
    cover: str = ""


def _match(x: dict, said: set[str], title_words: set[str], duration: float | None) -> Match:
    artist = (x.get("artist") or {}).get("name", "")
    full = x.get("title", "")
    core = _unquote(BRACKET.sub(" ", strip_variant(full))) or full
    # the catalogue may hold more than the video says: "Луч солнца золотого. Серенада Трубадура"
    shorter = [core, re.split(r"\.\s|\s/\s", core)[0]]
    title = next((v for v in dict.fromkeys(shorter) if _words(v) and all(_has(w, said) for w in _words(v))), None)
    artist_ok = any(len(w) >= 3 and _has(w, said) for w in _words(artist))
    explained = _words(title or core) | _words(artist)
    coverage = sum(1 for w in title_words if _has(w, explained)) / len(title_words) if title_words else 0.0
    dur = int(x.get("duration") or 0)
    delta = int(abs(dur - duration)) if dur and duration else None
    confident = (title is not None and artist_ok and coverage >= 0.6
                 and (delta is None or delta <= DURATION_MAX_S))
    al = x.get("album") or {}
    return Match(artist=artist, title=title or core, full_title=full, duration=dur, delta=delta, confident=confident,
                 coverage=coverage, rank=int(x.get("rank") or 0),
                 cover=al.get("cover_big") or al.get("cover_medium") or "")


def candidates(text: str, duration: float | None, channel: str = "", limit: int = 8) -> list[Match]:
    """Catalogue tracks that may be the song: `text` is the video title (or a name typed by hand), `channel`
    the uploader (sometimes the artist). Best first; duplicates (re-releases, compilations) are merged."""
    cleaned = _unquote(_clean(text))
    said = _words(f"{text} {channel}")
    title_words = _words(cleaned)
    queries = [cleaned, f"{_unquote(channel)} {cleaned}" if channel else ""]
    for sep in SEPARATORS:  # the title part alone, in case the artist part is a channel name
        if sep in cleaned:
            queries.append(cleaned.split(sep, 1)[1])
    for quoted in re.findall(rf"[{QUOTE_OPEN}]([^{QUOTES}]+)[{QUOTES}]", text or ""):
        # 'Всем детям … «Я тебе, конечно, верю, разве могут быть сомненья»': a line of the song in quotes
        queries += [quoted, " ".join(WORD.findall(quoted)[:4])]
    rows: dict[int, dict] = {}
    with httpx.Client(timeout=15.0, headers={"User-Agent": "karaoke-prep"}, verify=ssl_context()) as c:
        for q in dict.fromkeys(q.strip() for q in queries if q.strip()):
            for x in _get(c, "/search", q=q, limit=25).get("data", []):
                rows.setdefault(int(x.get("id") or 0), x)
    best: dict[tuple, Match] = {}
    for x in rows.values():
        m = _match(x, said, title_words, duration)
        key = (" ".join(sorted(_words(m.artist))), " ".join(sorted(_words(m.title))))
        cur = best.get(key)
        if cur is None or (m.delta if m.delta is not None else 999, -m.rank) < \
                (cur.delta if cur.delta is not None else 999, -cur.rank):
            best[key] = m
    found = sorted(best.values(), key=lambda m: (m.confident, round(m.coverage, 1), m.delta is not None and m.delta <= 10,
                                                 -(m.delta if m.delta is not None else 999), m.rank), reverse=True)
    return found[:limit]


def identify(video_title: str, channel: str, duration: float | None) -> Match | None:
    """The catalogue track this upload is, when it is clear enough to name the song by it."""
    found = candidates(video_title, duration, channel, limit=1)
    return found[0] if found and found[0].confident else None
