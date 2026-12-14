"""Known lyrics: online lookup (LRCLIB, NetEase) and parsing of LRC / plain text into lines (with optional timing)."""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Callable

import httpx

from .common import LogFn, ssl_context

LRCLIB = "https://lrclib.net/api"
NETEASE = "https://music.163.com/api"
LYRICSHARE = "https://lyricshare.net"
INLINE_LABEL = re.compile(r"^((?:припев|куплет\s*\d*|chorus|verse\s*\d*)\s*[:.–-])\s*(\S.*)$", re.I)
PLAIN_ONLY = {"lyricshare"}  # text-only sources: last resort, asked only when nothing else was found
# section labels on lyric sites: "Припев:", "Куплет 2:", "Припев 2 раза", "(Проигрыш)"
LABEL = re.compile(r"^\W*(?:припев|куплет|проигрыш|бридж|кода|вступление|chorus|verse|bridge|intro|outro)\b[^а-яёa-z]*"
                   r"(?:\d+\s*раза?|x\s*\d+|\d+\s*times?)?\W*$", re.I)
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) karaoke-prep"
DURATION_OK_S = 6       # recording with the same edit: its LRC timing can be trusted
DURATION_SYNC_MAX_S = 10  # further off → maybe a different edit: the timing is not trusted as it is…
DURATION_SYNC_CHECK_S = 30  # …but up to this it is passed on marked "check" (often only a longer intro or fade-out):
                            # the aligner keeps it only if the transcript confirms it; further off — words only
BRACKETS = re.compile(r"[\(\[][^\)\]]*[\)\]]")
FEAT = re.compile(r"\s(?:feat\.?|ft\.?|featuring)\s.*$", re.I)
WORD = re.compile(r"\w+")
NOISE = {"official", "video", "audio", "lyrics", "lyric", "hd", "4k", "clip", "klip", "mv", "remastered", "remaster",
         "the", "i", "a"}
TRANSLIT = str.maketrans({"а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e", "ж": "zh", "з": "z",
                          "и": "i", "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r",
                          "с": "s", "т": "t", "у": "u", "ф": "f", "х": "h", "ц": "ts", "ч": "ch", "ш": "sh",
                          "щ": "sch", "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
                          "і": "i", "ї": "yi", "є": "e", "ґ": "g"})
NETEASE_CREDIT = re.compile(r"^\s*(?:作词|作曲|编曲|制作人|监制|混音|录音|和声|吉他|贝斯|鼓|母带|出品|发行|词|曲|"
                            r"lyrics|composer|producer|arranger)\s*[:：]", re.I)
LRC_LINE = re.compile(r"^\s*((?:\[\d{1,2}:\d{2}(?:[.:]\d{1,3})?\]\s*)+)(.*)$")
LRC_TAG = re.compile(r"\[(\d{1,2}):(\d{2})(?:[.:](\d{1,3}))?\]")
SECTION = re.compile(r"^\s*[\[(](?:chorus|verse|bridge|intro|outro|pre-chorus|hook|припев|куплет|интро|бридж|аутро)"
                     r"[^\])]*[\])]\s*:?\s*$", re.I)


@dataclass
class Lyrics:
    lines: list[dict] = field(default_factory=list)  # {"text": str, "start": ms | None, "end": ms | None,
                                                      #  "check": True — timing to be confirmed by the aligner}
    source: str = ""                                  # {lrclib,netease}-{synced,synced-check,plain} | manual | manual-lrc

    @property
    def synced(self) -> bool:
        return bool(self.lines) and all(l.get("start") is not None for l in self.lines)

    def text(self) -> str:
        return "\n".join(l["text"] for l in self.lines)


def _clean(line: str) -> str:
    line = re.sub(r"\s+", " ", line).strip()
    return "" if SECTION.match(line) else line


def parse_lrc(text: str) -> list[dict]:
    rows: list[tuple[int, str]] = []
    for raw in text.splitlines():
        m = LRC_LINE.match(raw)
        if not m:
            continue
        body = _clean(m.group(2))
        if not body:
            continue
        for mm, ss, frac in LRC_TAG.findall(m.group(1)):
            ms = int(mm) * 60000 + int(ss) * 1000 + (int(frac.ljust(3, "0")[:3]) if frac else 0)
            rows.append((ms, body))
    rows.sort()
    lines = [{"text": t, "start": ms, "end": None} for ms, t in rows]
    for a, b in zip(lines, lines[1:]):
        a["end"] = b["start"]
    return lines


def parse_plain(text: str) -> list[dict]:
    return [{"text": t, "start": None, "end": None} for t in (_clean(l) for l in text.splitlines()) if t]


def parse_manual(text: str) -> Lyrics:
    """User-pasted text: LRC if it has timestamps, otherwise plain lines."""
    if LRC_TAG.search(text or ""):
        lines = parse_lrc(text)
        if lines:
            return Lyrics(lines, "manual-lrc")
    return Lyrics(parse_plain(text or ""), "manual")


# ---- do the lyrics fit the song? -----------------------------------------------
# Share of the lyrics' words that Whisper heard in the vocals. Calibrated on the library (2026-12-12): the right
# lyrics scored 53–94 %, lyrics of 40 other songs at most 22 % (median 1–10 %).
FIT_BAD = 0.25   # below: the text belongs to another song
FIT_OK = 0.45    # from here: it fits
FIT_WORD = re.compile(r"[^\W\d_]+")
CJK = re.compile(r"[぀-ヿ㐀-鿿가-힯]")


def _fit_words(text: str) -> set[str]:
    return {w.translate(TRANSLIT) for w in FIT_WORD.findall((text or "").lower().replace("ё", "е")) if len(w) >= 3}


def _close(a: str, b: str) -> bool:
    """The same word as Whisper may write it: another ending ("солнца" / "солнце"), a slip of a letter."""
    return a[:3] == b[:3] and SequenceMatcher(None, a, b).ratio() >= 0.75


def words_fit(lyrics: str, heard: str) -> float | None:
    """0..1: how many of the lyrics' words are heard in the vocals (Whisper transcript). None = cannot tell
    (too little text; Chinese / Japanese / Korean are not split into words)."""
    if CJK.search(lyrics or "") or CJK.search(heard or ""):
        return None
    want, got = _fit_words(lyrics), _fit_words(heard)
    if len(want) < 8 or len(got) < 5:
        return None
    return sum(1 for w in want if w in got or any(_close(w, h) for h in got)) / len(want)


# ---- online lookup ----------------------------------------------------------

def _tokens(s: str) -> set[str]:
    """Comparable words: lowercase, bracketed suffixes / feat. dropped, Cyrillic transliterated (Линда == Linda)."""
    s = (s or "").lower()
    stripped = FEAT.sub("", BRACKETS.sub(" ", s))
    words = WORD.findall(stripped) or WORD.findall(s)
    words = {w.translate(TRANSLIT) for w in words}
    return (words - NOISE) or words


def _has(word: str, bag: set[str]) -> bool:
    return word in bag or (len(word) > 3 and any(SequenceMatcher(None, word, x).ratio() >= 0.8 for x in bag))


def _extra_words(artist: str, title: str, c_artist: str, c_title: str, loose: bool = False) -> int | None:
    """None if the candidate is another song; otherwise how many words it has beyond the query (live, remix…).
    `loose`: one title word of 3+ letters may be missing when the artist matches fully — lyric sites shorten
    titles ("Наш звёздный вечер" → "Звездный вечер"); short words stay required ("Я не вернусь" ≠ "Я вернусь")."""
    want_title, want_artist = _tokens(title), _tokens(artist)
    bag = _tokens(c_artist) | _tokens(c_title)  # both fields: some entries have artist and title swapped
    missing = [w for w in want_title if not _has(w, bag)]
    if not want_title or missing and not (
            loose and len(missing) == 1 and len(missing[0]) >= 3 and len(want_title) >= 3
            and want_artist and all(_has(w, bag) for w in want_artist)):
        return None
    if want_artist and sum(_has(w, bag) for w in want_artist) * 2 < len(want_artist):
        return None
    return sum(not _has(w, want_title | want_artist) for w in _tokens(c_title)) + 2 * len(missing)


@dataclass
class _Candidate:
    source: str                 # lrclib | netease | lyricshare
    ref: str
    artist: str
    title: str
    duration: float | None
    extra: int                  # words beyond the query in the candidate title
    synced: str = ""
    plain: str = ""
    load: Callable[[], None] | None = None  # fetches synced/plain lazily (NetEase needs a request per track)

    def delta(self, duration: float | None) -> float | None:
        return abs(self.duration - duration) if duration and self.duration else None

    def quality(self) -> float:
        """Plain text of several versions: the most complete one, unless its lines are glued-together verses."""
        lines = [l for l in self.plain.splitlines() if l.strip()]
        if not lines:
            return 0.0
        size = sum(len(l) for l in lines)
        return size / 3 if sorted(len(l) for l in lines)[len(lines) // 2] > 60 else size

    def rank(self, duration: float | None) -> tuple:
        d = self.delta(duration)
        close = d is not None and d <= DURATION_OK_S
        synced_usable = bool(self.synced) and (d is None or d <= DURATION_SYNC_MAX_S)
        return (synced_usable and close, close, synced_usable, bool(self.synced or self.plain), -self.extra,
                -(d if d is not None else 999), self.source == "lrclib", self.quality())

    def to_lyrics(self, duration: float | None) -> Lyrics | None:
        d = self.delta(duration)
        if self.synced and (d is None or d <= DURATION_SYNC_CHECK_S):
            lines = parse_lrc(self.synced)
            if lines and (d is None or d <= DURATION_SYNC_MAX_S):
                return Lyrics(lines, f"{self.source}-synced")
            if lines:
                for line in lines:
                    line["check"] = True
                return Lyrics(lines, f"{self.source}-synced-check")
        text = self.plain or "\n".join(LRC_TAG.sub("", l) for l in self.synced.splitlines())
        lines = parse_plain(text)
        return Lyrics(lines, f"{self.source}-plain") if lines else None


def _lrclib_candidates(c: httpx.Client, artist: str, title: str, duration: float | None, log: LogFn) -> list[_Candidate]:
    short = FEAT.sub("", BRACKETS.sub(" ", title)).strip() or title
    rows: dict[int, dict] = {}

    def get(path: str, params: dict) -> None:
        for attempt in range(3):
            r = c.get(LRCLIB + path, params=params)
            if r.status_code == 503 and attempt < 2:  # "server is busy" happens under load; it clears quickly
                time.sleep(1.5 * (attempt + 1))
                continue
            if r.status_code == 200:
                data = r.json()
                for x in data if isinstance(data, list) else [data]:
                    if isinstance(x, dict) and x.get("id") is not None:
                        rows.setdefault(x["id"], x)
            return

    if duration and artist:
        get("/get", {"artist_name": artist, "track_name": title, "duration": int(round(duration))})
    for t in dict.fromkeys([title, short]):
        if artist:
            get("/search", {"artist_name": artist, "track_name": t})
        get("/search", {"q": f"{artist} {t}".strip()})
    out = []
    for x in rows.values():
        if not (x.get("syncedLyrics") or x.get("plainLyrics")):
            continue
        extra = _extra_words(artist, title, x.get("artistName") or "", x.get("trackName") or "")
        if extra is None:
            continue
        out.append(_Candidate("lrclib", f"#{x['id']}", x.get("artistName") or "", x.get("trackName") or "",
                              float(x["duration"]) if x.get("duration") else None, extra,
                              x.get("syncedLyrics") or "", x.get("plainLyrics") or ""))
    log(f"LRCLIB: {len(rows)} results, {len(out)} match {artist} - {title}")
    return out


def _netease_candidates(c: httpx.Client, artist: str, title: str, duration: float | None,
                        log: LogFn) -> list[_Candidate]:
    short = FEAT.sub("", BRACKETS.sub(" ", title)).strip() or title
    songs: dict[int, dict] = {}
    for q in dict.fromkeys([f"{artist} {title}".strip(), f"{artist} {short}".strip()]):
        r = c.post(NETEASE + "/search/get", data={"s": q, "type": 1, "limit": 20, "offset": 0})
        if r.status_code == 200:
            for s in (r.json().get("result") or {}).get("songs") or []:
                songs.setdefault(s["id"], s)
    out = []
    for s in songs.values():
        c_artist = " ".join(a.get("name") or "" for a in s.get("artists") or [])
        extra = _extra_words(artist, title, c_artist, s.get("name") or "")
        if extra is None:
            continue
        cand = _Candidate("netease", str(s["id"]), c_artist, s.get("name") or "",
                          (s.get("duration") or 0) / 1000 or None, extra)

        def load(cand: _Candidate = cand) -> None:
            r = c.get(NETEASE + "/song/lyric", params={"id": cand.ref, "lv": 1})
            lrc = ((r.json().get("lrc") or {}).get("lyric") or "") if r.status_code == 200 else ""
            lrc = "\n".join(l for l in lrc.splitlines() if not NETEASE_CREDIT.match(LRC_TAG.sub("", l)))
            if LRC_TAG.search(lrc):
                cand.synced = lrc
            else:
                cand.plain = lrc
        cand.load = load
        out.append(cand)
    log(f"NetEase: {len(songs)} results, {len(out)} match {artist} - {title}")
    return out


def expand_sections(verses: list[list[str]]) -> list[str]:
    """Lyric-site verses → sung lines: section labels dropped, a bare "Припев" repeats the chorus text written
    out earlier (sites print it once), "Припев 2 раза" repeats it twice."""
    out: list[str] = []
    chorus: list[str] = []
    pending = False  # a label with no lines of its own: the next verse is the chorus
    # a label inside a verse starts a new section; "Припев: Руки расправив…" = label + first chorus line
    sections: list[list[str]] = []
    for verse in verses:
        cur: list[str] = []
        for raw in verse:
            line = re.sub(r"\s+", " ", raw).strip()
            inline = INLINE_LABEL.match(line)
            if LABEL.match(line) or inline:
                if cur:
                    sections.append(cur)
                cur = [inline.group(1), inline.group(2)] if inline and not LABEL.match(line) else [line]
            elif line:
                cur.append(line)
        if cur:
            sections.append(cur)
    for verse in sections:
        lines = [l for l in (re.sub(r"\s+", " ", x).strip() for x in verse) if l]
        if not lines:
            continue
        label = LABEL.match(lines[0])
        if not label:
            if pending:
                chorus, pending = lines, False
            out += lines
            continue
        is_chorus = bool(re.match(r"^\W*(?:припев|chorus)", lines[0], re.I))
        m = re.search(r"(\d+)\s*(?:раза?|times?)|x\s*(\d+)", lines[0], re.I)
        times = max(1, min(4, int(m.group(1) or m.group(2)))) if m else 1
        rest = lines[1:]
        if is_chorus and rest:
            chorus = rest
            out += rest * times
        elif is_chorus and chorus:
            out += chorus * times
        elif is_chorus:
            pending = True
        else:
            out += rest
    return out


def _lyricshare_candidates(c: httpx.Client, artist: str, title: str, duration: float | None,
                           log: LogFn) -> list[_Candidate]:
    """lyricshare.net: plain text only (no timing), big Russian-language catalogue; links are /ru/<artist>/<song>.html."""
    from bs4 import BeautifulSoup

    r = c.get(LYRICSHARE + "/ru/search", params={"q": f"{artist} {title}".strip()})
    if r.status_code != 200:
        log(f"lyricshare: HTTP {r.status_code}")
        return []
    out: list[_Candidate] = []
    seen: set[str] = set()
    for a in BeautifulSoup(r.text, "html.parser").select('a[href^="/ru/"]'):
        href = a.get("href", "")
        m = re.fullmatch(r"/ru/([^/]+)/([^/]+)\.html", href)
        if not m or href in seen:
            continue
        seen.add(href)
        c_title = a.get_text(" ", strip=True)
        extra = _extra_words(artist, title, m.group(1).replace("-", " "), c_title, loose=True)  # artist: URL slug
        if extra is None:
            continue
        cand = _Candidate("lyricshare", href, m.group(1), c_title, None, extra)

        def load(cand: _Candidate = cand) -> None:
            page = BeautifulSoup(c.get(LYRICSHARE + cand.ref).text, "html.parser")
            link = page.select_one("a.artist-link")
            if link:
                cand.artist = link.get_text(" ", strip=True)
                if _extra_words(artist, title, cand.artist, cand.title, loose=True) is None:
                    return  # the slug looked right, the real artist name is someone else
            sheet = page.select_one("#lyricSheet")
            if not sheet:
                return
            for chord in sheet.select('[class*="chord"]'):
                chord.decompose()
            verses = [[ln.get_text(" ", strip=True) for ln in p.select(".line")] or p.get_text("\n").splitlines()
                      for p in sheet.select("p")]  # pages without .line spans break lines with <br>
            cand.plain = "\n".join(expand_sections(verses))
        cand.load = load
        out.append(cand)
    log(f"lyricshare: {len(seen)} results, {len(out)} match {artist} - {title}")
    return out


def fetch_lyrics(artist: str, title: str, duration: float | None, log: LogFn,
                 sources: tuple[str, ...] = ("lrclib", "netease", "lyricshare")) -> Lyrics | None:
    """Best known lyrics for the song: synced lyrics of the same edit (duration) preferred, then plain text.
    Sources are tried in order; later ones are only asked when the earlier gave nothing timing-accurate,
    text-only sites (lyricshare) only when nothing was found at all."""
    if not title:
        return None
    cands: list[_Candidate] = []
    providers = {"lrclib": _lrclib_candidates, "netease": _netease_candidates, "lyricshare": _lyricshare_candidates}
    with httpx.Client(timeout=15.0, follow_redirects=True, verify=ssl_context(),
                      headers={"User-Agent": UA, "Referer": "https://music.163.com/"}) as c:
        for name in sources:
            if name in PLAIN_ONLY and cands:
                break
            try:
                found = providers[name](c, artist, title, duration, log)
                # lazy sources: fetch the text for the most promising few only
                for cand in sorted((x for x in found if x.load), key=lambda x: x.rank(duration), reverse=True)[:4]:
                    cand.load()
                    cand.load = None
                    if cand.synced and (cand.delta(duration) or 0) <= DURATION_OK_S:
                        break
                cands += [x for x in found if x.synced or x.plain]
            except (httpx.HTTPError, ValueError) as e:
                log(f"{name}: unavailable ({e})")
                continue
            best = max(cands, key=lambda x: x.rank(duration), default=None)
            if best and best.rank(duration)[0]:
                break
    for cand in sorted(cands, key=lambda x: x.rank(duration), reverse=True):
        lyrics = cand.to_lyrics(duration)
        if lyrics:
            d = cand.delta(duration)
            log(f"lyrics: {lyrics.source} {cand.ref} {cand.artist} - {cand.title} ({len(lyrics.lines)} lines, "
                f"{cand.duration or '?'} s{f', Δ{d:.0f} s' if d is not None else ''})")
            return lyrics
    log("no lyrics found online")
    return None


def find_lyrics(artist: str, title: str, duration: float | None, log: LogFn) -> Lyrics | None:
    """fetch_lyrics; when nothing is listed under this artist, by the title alone (a fan channel as the "artist",
    a film song credited to the composer, a cover). A same-named other song is caught later by words_fit."""
    lyrics = fetch_lyrics(artist, title, duration, log)
    if lyrics is None and artist.strip() and len(_tokens(title)) >= 2:
        log("searching by the title alone")
        lyrics = fetch_lyrics("", title, duration, log)
    return lyrics
