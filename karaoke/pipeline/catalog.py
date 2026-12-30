"""Song discovery: artist discographies from Deezer's public API (no key), plus picking the right YouTube
recording for a chosen song by title and duration."""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field

import httpx

from .. import paths
from .common import LogFn, ssl_context

DEEZER = "https://api.deezer.com"
_cache: dict[str, tuple[float, object]] = {}
CACHE_TTL = 600.0


def _get(client: httpx.Client, path: str, **params) -> dict:
    key = path + "?" + "&".join(f"{k}={v}" for k, v in sorted(params.items()))
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < CACHE_TTL:
        return hit[1]  # type: ignore[return-value]
    r = client.get(DEEZER + path, params=params)
    r.raise_for_status()
    data = r.json()
    if isinstance(data, dict) and data.get("error"):
        data = {"data": []}
    _cache[key] = (time.time(), data)
    return data


def norm_title(t: str) -> str:
    """'Группа крови (Remastered 2019)' → 'группа крови'; used to dedupe versions and match catalogues."""
    t = re.sub(r"\s*[\(\[][^\)\]]*[\)\]]", "", t)
    t = re.sub(r"\s*-\s*(remaster|live|acoustic|версия|version|edit|mix|remix).*$", "", t, flags=re.I)
    return re.sub(r"[^\w]+", " ", t.lower().replace("ё", "е")).strip()


@dataclass
class Track:
    title: str
    artist: str
    duration: int
    album: str = ""
    year: str = ""
    cover: str = ""
    cover_big: str = ""
    preview: str = ""
    deezer_id: int = 0
    rank: int = 0
    usdb_id: int | None = None
    in_library: bool = False

    @property
    def key(self) -> str:
        return norm_title(self.title)


@dataclass
class Artist:
    id: int
    name: str
    picture: str = ""
    fans: int = 0


@dataclass
class Album:
    id: int
    title: str
    year: str = ""
    cover: str = ""
    kind: str = "album"          # album | single | ep | compilation
    tracks: list[Track] = field(default_factory=list)


@dataclass
class SearchResult:
    query: str
    artist: Artist | None = None
    top_tracks: list[Track] = field(default_factory=list)      # the artist's most popular songs
    albums: list[Album] = field(default_factory=list)          # discography grouped by album, by year
    other_tracks: list[Track] = field(default_factory=list)    # free-text hits by other artists
    related: list[Artist] = field(default_factory=list)        # similar artists (Deezer "related")
    total_tracks: int = 0

    @property
    def artist_tracks(self) -> list[Track]:
        return [t for a in self.albums for t in a.tracks]


def _track(x: dict) -> Track:
    al = x.get("album") or {}
    return Track(title=x.get("title", ""), artist=(x.get("artist") or {}).get("name", ""), duration=int(x.get("duration") or 0),
                 album=al.get("title", ""), year=(al.get("release_date") or "")[:4], cover=al.get("cover_small", ""),
                 cover_big=al.get("cover_big") or al.get("cover_medium", ""), preview=x.get("preview", ""),
                 deezer_id=int(x.get("id") or 0), rank=int(x.get("rank") or 0))


def _dedupe(tracks: list[Track]) -> list[Track]:
    best: dict[str, Track] = {}
    for t in tracks:
        k = t.key
        if not k:
            continue
        cur = best.get(k)
        # prefer the plain studio version: shorter parenthesised title, higher rank
        score = (-len(t.title), t.rank)
        if cur is None or score > (-len(cur.title), cur.rank):
            best[k] = t
    return list(best.values())


ALBUM_ORDER = {"album": 0, "ep": 1, "single": 2, "compilation": 3}
VARIANT_RE = re.compile(r"remaster|deluxe|edition|version|версия|\blive\b|концерт|acoustic|акустик|remix|ремикс|electric|"
                        r"anniversary|expanded|bonus|demo|instrumental|karaoke|минус|the best|greatest|hits|collection|"
                        r"сборник|unplugged|extended|radio edit|\bmix\b|rework|reissue|переиздание", re.I)


TAKE_RE = re.compile(r"\blive\b|концерт|remix|ремикс|acoustic|акустик|\bdemo\b|unplugged|instrumental|karaoke|минус|"
                     r"\bmix\b|rework|\bcover\b|кавер", re.I)


def is_variant(title: str) -> bool:
    """Re-releases and alternate takes (remastered, deluxe, live, electric version, remix…): not wanted."""
    return bool(VARIANT_RE.search(title))


def is_take(title: str) -> bool:
    """A different performance (live, remix, acoustic, demo…) rather than a re-release of the studio take."""
    return bool(TAKE_RE.search(title))


def strip_variant(title: str) -> str:
    """'Sкор-Пионы (Remastered)' → 'Sкор-Пионы' — for an album that exists only as a re-release."""
    t = re.sub(r"\s*[\(\[][^\)\]]*[\)\]]", lambda m: "" if is_variant(m.group(0)) else m.group(0), title)
    t = re.sub(r"\s*-\s*(remaster|deluxe|live|remix)[^-]*$", "", t, flags=re.I)
    return t.strip() or title


def search(query: str, artist_id: int | None = None) -> SearchResult:
    """Artist match → top songs + the discography grouped by album and year (all albums are walked; ~5–8 s
    the first time, then cached); plus free-text track hits by other artists ('I remember the song, not
    who sang it'). Songs repeated on later releases (compilations, live) are listed once, on their first album."""
    res = SearchResult(query=query.strip())
    if not res.query and not artist_id:
        return res
    with httpx.Client(timeout=15.0, headers={"User-Agent": "karaoke-prep"}, verify=ssl_context()) as c:
        artist: Artist | None = None
        if artist_id:
            a = _get(c, f"/artist/{artist_id}")
            if a.get("id"):
                artist = Artist(int(a["id"]), a.get("name", ""), a.get("picture_medium", ""), int(a.get("nb_fan") or 0))
        else:
            arts = _get(c, "/search/artist", q=res.query, limit=5).get("data", [])
            q = norm_title(res.query)
            cands = [a for a in arts if norm_title(a.get("name", "")) == q] or \
                    [a for a in arts if q and (q in norm_title(a.get("name", "")) or norm_title(a.get("name", "")) in q)]
            if cands:
                a = max(cands, key=lambda a: int(a.get("nb_fan") or 0))
                artist = Artist(int(a["id"]), a.get("name", ""), a.get("picture_medium", ""), int(a.get("nb_fan") or 0))
        free = [_track(x) for x in _get(c, "/search", q=res.query, limit=100).get("data", [])] if res.query else []
        if artist:
            res.artist = artist
            res.top_tracks = _dedupe([_track(x) for x in _get(c, f"/artist/{artist.id}/top", limit=12).get("data", [])])[:10]
            res.related = [Artist(int(a["id"]), a.get("name", ""), a.get("picture_small") or a.get("picture_medium", ""),
                                  int(a.get("nb_fan") or 0))
                           for a in _get(c, f"/artist/{artist.id}/related", limit=20).get("data", []) if a.get("id")]
            raw_albums = _get(c, f"/artist/{artist.id}/albums", limit=200).get("data", [])
            albums: list[Album] = []
            for al in raw_albums:
                albums.append(Album(id=int(al["id"]), title=al.get("title", ""), year=(al.get("release_date") or "")[:4],
                                    cover=al.get("cover_medium") or al.get("cover_small", ""),
                                    kind=(al.get("record_type") or "album").lower()))
            # re-releases (remastered / deluxe / live / remix…) are dropped outright — unless it is the only
            # edition Deezer has of that album, in which case it stays under its plain name
            plain_bases = {norm_title(a.title) for a in albums if not is_variant(a.title)}
            kept: list[Album] = []
            variant_bases: set[str] = set()
            for a in sorted(albums, key=lambda a: (is_variant(a.title), a.year or "9999")):
                if not is_variant(a.title):
                    kept.append(a)
                    continue
                cleaned = strip_variant(a.title)
                base = norm_title(cleaned)
                if base in plain_bases or base in variant_bases or is_variant(cleaned):
                    continue  # duplicate of a plain edition, or a remix/live album through and through
                variant_bases.add(base)
                a.title = cleaned
                a.kind = a.kind if a.kind != "album" else "album"
                setattr(a, "reissue", True)
                kept.append(a)
            # studio albums first (chronologically), then EPs, singles, compilations
            kept.sort(key=lambda a: (ALBUM_ORDER.get(a.kind, 9), a.year or "9999", a.title))
            seen: set[str] = set()
            for al in kept[:60]:
                al_info = {"title": al.title, "cover_small": al.cover, "cover_big": al.cover, "release_date": al.year}
                raw_tracks = _get(c, f"/album/{al.id}/tracks", limit=100).get("data", [])
                if raw_tracks and sum(1 for x in raw_tracks if is_take(x.get("title", ""))) * 2 > len(raw_tracks):
                    continue  # mostly live / remix / acoustic takes: a live album in disguise ("Жизнь (The Best)")
                for x in raw_tracks:
                    x.setdefault("album", al_info)
                    x.setdefault("artist", {"name": artist.name})
                    t = _track(x)
                    if is_take(t.title):
                        continue  # a live take / remix / demo of a song: skip
                    if is_variant(t.title):
                        t.title = strip_variant(t.title)  # keep the studio song, drop the "(Remastered)" tag
                    if not t.cover:
                        t.cover = al.cover
                    if not t.cover_big:
                        t.cover_big = al.cover
                    t.year = t.year or al.year
                    if not t.key or t.key in seen:
                        continue
                    seen.add(t.key)
                    al.tracks.append(t)
            res.albums = [a for a in kept if a.tracks]
            res.total_tracks = len(seen)
            # songs Deezer lists only under other artists' names (features) still show up in the free-text hits
            res.other_tracks = _dedupe([t for t in free if t.artist != artist.name and t.key not in seen
                                        and not is_variant(t.title)])[:15]
        else:
            res.other_tracks = _dedupe([t for t in free if not is_variant(t.title)])[:40]
    return res


# ---------------------------------------------------------------------------------------------
BAD_WORDS = ("karaoke", "караоке", "минус", "instrumental", "cover", "кавер", "remix", "ремикс", "live", "концерт",
             "reaction", "реакция", "lesson", "урок", "разбор", "slowed", "speed up", "8d", "nightcore", "tutorial")
GOOD_WORDS = ("official", "официальн", "audio", "аудио", "lyric", "topic")
# background video for the player: a music video, not a static "Audio"/"Topic" upload
VIDEO_GOOD_WORDS = ("official video", "official music video", "music video", "клип", "videoclip", "video clip")
VIDEO_BAD_WORDS = ("audio", "аудио", "topic", "lyric", "текст")


def pick_youtube(artist: str, title: str, duration: int | None, log: LogFn, music_video: bool = False) -> str | None:
    """Search YouTube (yt-dlp) and pick the upload that is most likely the studio recording
    (or, with music_video=True, the official clip — used as a muted background in the player)."""
    ranked = rank_youtube(artist, title, duration, log, music_video)
    return ranked[0] if ranked else None


def youtube_search(query: str, n: int = 8) -> list[dict]:
    """Flat yt-dlp search (no per-video requests): the raw entries, in YouTube's order."""
    import os
    import sys

    import yt_dlp

    os.environ["PATH"] = str(__import__("pathlib").Path(sys.executable).parent) + os.pathsep + os.environ.get("PATH", "")
    opts = {"quiet": True, "no_warnings": True, "extract_flat": True, "skip_download": True,
            "remote_components": paths.ytdlp_remote_components(), "logger": type("L", (), {"debug": lambda *_: None, "info": lambda *_: None,
                                                                          "warning": lambda *_: None, "error": lambda *_: None})()}
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(f"ytsearch{n}:{query}", download=False)
    return [e for e in (info or {}).get("entries", []) if e and e.get("id")]


def score_youtube(e: dict, artist: str, title: str, duration: int | None, music_video: bool = False) -> float:
    """How likely a search hit is the studio recording (or, with music_video, the official clip)."""
    want_t, want_a = norm_title(title), norm_title(artist)
    vt = (e.get("title") or "")
    up = (e.get("uploader") or e.get("channel") or "")
    nt = norm_title(vt)
    d = e.get("duration") or 0
    score = 0.0
    if want_t and want_t in nt:
        score += 40
    if want_a and (want_a in nt or want_a in norm_title(up)):
        score += 20
    if duration and d:
        diff = abs(d - duration)
        score += 30 if diff <= 3 else (20 if diff <= 8 else (5 if diff <= 20 else -30))
    low = (vt + " " + up).lower()
    score -= 25 * sum(1 for w in BAD_WORDS if w in low)
    if music_video:
        score += 10 * sum(1 for w in VIDEO_GOOD_WORDS if w in low)
        score -= 15 * sum(1 for w in VIDEO_BAD_WORDS if w in low)
    else:
        score += 8 * sum(1 for w in GOOD_WORDS if w in low)
    score += min(10, (e.get("view_count") or 0) / 1e6)
    return score


def youtube_candidates(artist: str, title: str, duration: int | None, query: str = "", n: int = 12) -> list[dict]:
    """Search hits for picking another recording by hand: every hit (also the doubtful ones), best first."""
    out = []
    for e in youtube_search(query.strip() or f"{artist} {title}", n):
        up = e.get("uploader") or e.get("channel") or ""
        low = ((e.get("title") or "") + " " + up).lower()
        out.append({"id": e["id"], "title": e.get("title") or "", "uploader": up,
                    "duration": int(e.get("duration") or 0), "views": int(e.get("view_count") or 0),
                    "score": score_youtube(e, artist, title, duration),
                    "bad": [w for w in BAD_WORDS if w in low],          # karaoke / cover / live … — not the record
                    "topic": up.endswith(" - Topic")})                  # YouTube Music upload from the label
    out.sort(key=lambda c: -c["score"])
    return out


def rank_youtube(artist: str, title: str, duration: int | None, log: LogFn, music_video: bool = False) -> list[str]:
    """Acceptable search hits (score >= 0), best first. Flat search results can include uploads that are
    deleted / blocked in this region, so callers that download should fall through to the next one."""
    entries = youtube_search(f"{artist} {title}{' клип' if music_video else ''}", 8)
    scored = []
    for e in entries:
        score = score_youtube(e, artist, title, duration, music_video)
        log(f"  candidate {e.get('id')}: {e.get('title') or ''!r} [{e.get('uploader') or e.get('channel') or ''}] "
            f"{e.get('duration') or 0}s → {score:.0f}")
        if score >= 0:
            scored.append((score, e))
    scored.sort(key=lambda se: -se[0])  # stable: equal scores keep search order
    if scored:
        best = scored[0][1]
        log(f"YouTube pick: {best.get('id')} {best.get('title')!r} ({best.get('duration')}s)")
    return [e["id"] for _, e in scored]
