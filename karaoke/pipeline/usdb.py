"""Minimal USDB (usdb.animux.de) client: login, search, fetch notes, cover.

Endpoint logic mirrors usdb_syncer/usdb_scraper.py (list, detail, gettxt).
"""
from __future__ import annotations

import html
import re
from dataclasses import dataclass
from pathlib import Path

import httpx
from bs4 import BeautifulSoup

from .. import ultrastar
from .common import LogFn, PipelineError, ssl_context

BASE_URL = "https://usdb.animux.de/"
COVER_URL = BASE_URL + "data/cover/"
LOGIN_INVALID = "Login or Password invalid, please try again."
NOT_LOGGED_IN = "You are not logged in. Login to use this function."
DATASET_NOT_FOUND = "Datensatz nicht gefunden"
MAX_PER_PAGE = 100

SONG_LIST_ROW_REGEX = re.compile(
    r'<tr class="list_tr\d"\s+data-songid="(?P<song_id>\d+)"\s+'
    r'data-lastchange="(?P<lastchange>\d+)"[^>]*?>\s*'
    r'<td(?:.*?<source src="(?P<sample_url>.*?)".*?)?></td>'
    r'<td[^>]*?><img src="(?P<cover_url>.*?)".*?></td>'
    r"<td[^>]*?>(?P<artist>.*?)</td>\n"
    r"<td[^>]*?><a href=.*?>(?P<title>.*?)</td>\n"
    r"<td[^>]*?>(?P<genre>.*?)</td>\n"
    r"<td[^>]*?>(?P<year>.*?)</td>\n"
    r"<td[^>]*?>(?P<edition>.*?)</td>\n"
    r"<td[^>]*?>(?P<golden_notes>.*?)</td>\n"
    r"<td[^>]*?>(?P<language>.*?)</td>\n"
    r"<td[^>]*?>(?P<creator>.*?)</td>\n"
    r"<td[^>]*?>(?P<rating>.*?)</td>\n"
    r"<td[^>]*?>(?P<views>.*?)</td>",
    re.S,
)


@dataclass
class UsdbSong:
    song_id: int
    artist: str
    title: str
    language: str = ""
    edition: str = ""
    year: str = ""
    genre: str = ""
    golden_notes: bool = False
    rating: float = 0.0
    views: int = 0
    creator: str = ""
    cover_url: str = ""
    lastchange: int = 0

    def as_dict(self) -> dict:
        return self.__dict__.copy()


class UsdbLoginError(PipelineError):
    pass


_TRANSLIT = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "yo", "ж": "zh", "з": "z", "и": "i",
    "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t",
    "у": "u", "ф": "f", "х": "kh", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sch", "ъ": "", "ы": "y", "ь": "",
    "э": "e", "ю": "yu", "я": "ya",
}


def translit(s: str) -> str:
    """Russian → Latin (USDB lists many Russian songs romanized)."""
    out = []
    for ch in s:
        low = ch.lower()
        if low in _TRANSLIT:
            t = _TRANSLIT[low]
            out.append(t.capitalize() if ch.isupper() else t)
        else:
            out.append(ch)
    return "".join(out)


def has_cyrillic(s: str) -> bool:
    return any("Ѐ" <= ch <= "ӿ" for ch in s)


class UsdbClient:
    def __init__(self, user: str, password: str, log: LogFn | None = None):
        self.user = user
        self.password = password
        self.log = log or (lambda m: None)
        self.client = httpx.Client(base_url=BASE_URL, follow_redirects=True, timeout=30.0, verify=ssl_context(),
                                   headers={"User-Agent": "Mozilla/5.0 karaoke-prep"})
        self._logged_in = False

    # --- auth -------------------------------------------------------------
    def login(self) -> None:
        if not self.user or not self.password:
            raise UsdbLoginError("USDB login/password not configured (settings → USDB)")
        r = self.client.post("/", data={"user": self.user, "pass": self.password, "login": "Login"})
        r.raise_for_status()
        if LOGIN_INVALID in r.text:
            raise UsdbLoginError("USDB rejected the login/password")
        self._logged_in = True
        self.log("USDB: logged in")

    def _page(self, method: str, params: dict, data: dict | None = None) -> str:
        if not self._logged_in:
            self.login()
        r = self.client.request(method, "/index.php", params=params, data=data)
        r.raise_for_status()
        text = r.text
        if NOT_LOGGED_IN in html.unescape(text):
            self._logged_in = False
            self.login()
            r = self.client.request(method, "/index.php", params=params, data=data)
            r.raise_for_status()
            text = r.text
        if DATASET_NOT_FOUND in text:
            raise PipelineError("USDB: song not found")
        return text

    # --- search -------------------------------------------------------------
    def search(self, artist: str = "", title: str = "", limit: int = 30, order: str = "rating",
               descending: bool = True) -> list[UsdbSong]:
        payload = {"order": order, "ud": "desc" if descending else "asc", "limit": str(min(limit, MAX_PER_PAGE)),
                   "details": "1", "start": "0"}
        if artist:
            payload["interpret"] = artist
        if title:
            payload["title"] = title
        text = self._page("POST", {"link": "list"}, payload)
        return [self._row(m) for m in SONG_LIST_ROW_REGEX.finditer(text)][:limit]

    @staticmethod
    def _row(m: re.Match) -> UsdbSong:
        g = m.groupdict()
        clean = lambda s: html.unescape(re.sub(r"<[^>]+>", "", s or "")).strip()  # noqa: E731
        try:
            views = int(clean(g["views"]) or 0)
        except ValueError:
            views = 0
        cover = g.get("cover_url") or ""
        if cover and not cover.startswith("http"):
            cover = BASE_URL + cover.lstrip("/")
        return UsdbSong(
            song_id=int(g["song_id"]), artist=clean(g["artist"]), title=clean(g["title"]),
            language=clean(g["language"]), edition=clean(g["edition"]), year=clean(g["year"]),
            genre=clean(g["genre"]), golden_notes=clean(g["golden_notes"]).lower() in {"yes", "ja"},
            rating=(g["rating"] or "").count("/star.png") + 0.5 * (g["rating"] or "").count("/half_star.png"),
            views=views, creator=clean(g["creator"]), cover_url=cover, lastchange=int(g["lastchange"] or 0),
        )

    def find_best_match(self, artist: str, title: str) -> UsdbSong | None:
        """Search by artist+title, fall back to title only; pick the highest-rated plausible match."""
        variants = [(artist, title)]
        if has_cyrillic(artist + title):
            variants.append((translit(artist), translit(title)))
        norm = lambda s: re.sub(r"[^a-z0-9а-яё]+", "", translit(s).lower())  # noqa: E731
        best = None
        for a, t in variants:
            candidates = self.search(artist=a, title=t, limit=20) if a else []
            if not candidates:
                candidates = self.search(title=t, limit=20)
            nt, na = norm(t), norm(a)
            for c in candidates:
                if nt and nt not in norm(c.title) and norm(c.title) not in nt:
                    continue
                if na and na not in norm(c.artist) and norm(c.artist) not in na:
                    continue
                if best is None or (c.rating, c.views) > (best.rating, best.views):
                    best = c
            if best:
                break
        return best

    # --- fetch ----------------------------------------------------------------
    def get_txt(self, song_id: int) -> str:
        text = self._page("POST", {"link": "gettxt", "id": str(int(song_id))}, {"wd": "1"})
        soup = BeautifulSoup(text, "html.parser")
        ta = soup.find("textarea")
        if ta is None:
            raise PipelineError("USDB: notes textarea not found (login ok?)")
        return ta.get_text() or ""

    def get_song(self, song_id: int) -> ultrastar.Song:
        return ultrastar.parse(self.get_txt(song_id))

    def get_detail(self, song_id: int) -> dict[str, str]:
        text = self._page("GET", {"link": "detail", "id": str(int(song_id))})
        soup = BeautifulSoup(text, "html.parser")
        out: dict[str, str] = {}
        for tr in soup.find_all("tr"):
            tds = tr.find_all("td")
            if len(tds) == 2:
                out[tds[0].get_text(strip=True).rstrip(":").lower()] = tds[1].get_text(" ", strip=True)
        img = soup.find("img", src=re.compile(r"data/cover/"))
        if img and img.get("src"):
            src = img["src"]
            out["cover_url"] = src if src.startswith("http") else BASE_URL + src.lstrip("/")
        return out

    def download_cover(self, song_id: int, dest: Path) -> Path | None:
        for url in (f"{COVER_URL}{song_id}.jpg",):
            try:
                r = self.client.get(url)
                if r.status_code == 200 and r.content[:3] == b"\xff\xd8\xff":
                    dest.write_bytes(r.content)
                    return dest
            except httpx.HTTPError:
                pass
        return None

    def close(self) -> None:
        self.client.close()
