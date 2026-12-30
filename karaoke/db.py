"""SQLite storage: songs (library), jobs (pipeline queue), party_queue (who sings next)."""
from __future__ import annotations

import json
import re
import sqlite3
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

from .i18n import _

SCHEMA = """
CREATE TABLE IF NOT EXISTS songs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    artist TEXT NOT NULL,
    title TEXT NOT NULL,
    folder TEXT NOT NULL UNIQUE,
    base TEXT NOT NULL,
    notes_source TEXT NOT NULL DEFAULT 'auto',
    usdb_id INTEGER,
    yt_id TEXT,
    source_kind TEXT,
    source_ref TEXT,
    duration REAL DEFAULT 0,
    note_count INTEGER DEFAULT 0,
    language TEXT DEFAULT '',
    has_cover INTEGER DEFAULT 0,
    lyric_offset INTEGER DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    ref TEXT NOT NULL,
    artist TEXT DEFAULT '',
    title TEXT DEFAULT '',
    notes_policy TEXT DEFAULT 'prefer_usdb',
    usdb_id INTEGER,
    status TEXT NOT NULL DEFAULT 'queued',
    step TEXT DEFAULT '',
    percent INTEGER DEFAULT 0,
    log TEXT DEFAULT '',
    detail TEXT DEFAULT '',
    language TEXT DEFAULT '',
    lyrics TEXT DEFAULT '',
    meta TEXT DEFAULT '',
    error TEXT DEFAULT '',
    song_id INTEGER,
    label TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT
);
CREATE TABLE IF NOT EXISTS fav_artists (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    deezer_id INTEGER NOT NULL UNIQUE,
    name TEXT NOT NULL,
    picture TEXT DEFAULT '',
    fans INTEGER DEFAULT 0,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS playlists (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS playlist_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    playlist_id INTEGER NOT NULL,
    song_id INTEGER NOT NULL,
    position INTEGER NOT NULL DEFAULT 0,
    UNIQUE(playlist_id, song_id)
);
CREATE TABLE IF NOT EXISTS party_queue (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    song_id INTEGER NOT NULL,
    singer TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'waiting',
    created_at TEXT NOT NULL,
    done_at TEXT
);
CREATE TABLE IF NOT EXISTS plays (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    song_id INTEGER NOT NULL,
    started_at TEXT NOT NULL,
    seconds REAL DEFAULT 0,
    completed INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_plays_song ON plays(song_id);
CREATE TABLE IF NOT EXISTS warmups (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT NOT NULL,
    seconds REAL DEFAULT 0,
    accuracy REAL,             -- % of sung time within tolerance; NULL = no microphone
    cents REAL,                -- average signed deviation: + sharp, - flat
    breath REAL,               -- best "sss" exhale, seconds
    low INTEGER,               -- range used (MIDI notes)
    high INTEGER,
    details TEXT DEFAULT ''    -- JSON: per-exercise results
    -- singer TEXT DEFAULT ''  (added by migration): the phone's name; '' = this computer's microphone
);
CREATE TABLE IF NOT EXISTS warmup_profiles (   -- warm-up settings per singer (range, mode, strictness, tempo, program)
    singer TEXT PRIMARY KEY,                    -- as in warmups.singer
    settings TEXT NOT NULL DEFAULT '{}',        -- JSON
    updated_at TEXT
);
CREATE TABLE IF NOT EXISTS scores (       -- singing through a phone (karaoke/live): one row per singer per attempt
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    key TEXT UNIQUE,                      -- the player page's id of this attempt and phone: a later send updates it
    song_id INTEGER NOT NULL,
    play_id INTEGER,                      -- plays.id of that launch (NULL if unknown)
    singer TEXT NOT NULL,                 -- the phone's name
    started_at TEXT NOT NULL,             -- when it was first saved
    score INTEGER NOT NULL,               -- 0..10000, as at the end of the song (left earlier: what was sung of it)
    hit REAL,                             -- % of the notes sung on pitch
    part REAL,                            -- share of the song's notes sung (joined later / left earlier = less)
    complete INTEGER DEFAULT 0,           -- the song played to the end
    ver INTEGER DEFAULT 1                 -- voice detection version (scores.py: SCORE_VER)
);
CREATE INDEX IF NOT EXISTS idx_scores_song ON scores(song_id);
CREATE INDEX IF NOT EXISTS idx_scores_singer ON scores(singer);
CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs(status);
CREATE INDEX IF NOT EXISTS idx_queue_status ON party_queue(status);
"""


def now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _fold(s: str, join: bool = False) -> str:
    """For search: case and ё/е do not matter, punctuation is a space; join=True first glues the parts of
    a word split by a dash, an apostrophe or a dot («КАР-МЭН» → «кармэн»)."""
    s = s.casefold().replace("ё", "е")
    if join:
        s = re.sub(r"(?<=\w)[-‐'’`.](?=\w)", "", s)
    return " ".join(re.sub(r"[^\w]+", " ", s).split())


def search_songs(rows: list, query: str) -> list:
    """Songs whose artist + title hold every word of the query, in any order and case: «пугачева надо» finds
    «Алла Пугачёва — Надо же». SQLite LIKE ignores case only for Latin letters, so the matching is done here.
    A word also matches with the dash left out («кармэн» → «КАР-МЭН») or romanized («agata» → «Агата Кристи»)."""
    words = _fold(query).split()
    if not words:
        return list(rows)
    from .pipeline.usdb import translit

    out = []
    for r in rows:
        text = f"{r['artist']} {r['title']}"
        hays = {_fold(text), _fold(text, join=True)}
        hays |= {translit(h) for h in hays}
        if all(any(w in h for h in hays) for w in words):
            out.append(r)
    return out


class Database:
    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.RLock()
        self.conn = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        with self._lock:
            self.conn.executescript(SCHEMA)
            cols = {r["name"] for r in self.conn.execute("PRAGMA table_info(jobs)")}
            for col in ("detail", "language", "lyrics", "meta"):
                if col not in cols:
                    self.conn.execute(f"ALTER TABLE jobs ADD COLUMN {col} TEXT DEFAULT ''")
            scols = {r["name"] for r in self.conn.execute("PRAGMA table_info(songs)")}
            if "lyric_offset" not in scols:
                self.conn.execute("ALTER TABLE songs ADD COLUMN lyric_offset INTEGER DEFAULT 0")
            if "video_id" not in scols:  # player background clip for songs whose audio did not come from YouTube
                self.conn.execute("ALTER TABLE songs ADD COLUMN video_id TEXT")
            if "needs_redo" not in scols:  # host's "переделать" mark (cleared when the song is rebuilt)
                self.conn.execute("ALTER TABLE songs ADD COLUMN needs_redo INTEGER DEFAULT 0")
                self.conn.execute("ALTER TABLE songs ADD COLUMN redo_note TEXT DEFAULT ''")
            if "lyrics_fit" not in scols:  # share of the known lyrics' words heard in the vocals (NULL = not checked)
                self.conn.execute("ALTER TABLE songs ADD COLUMN lyrics_fit REAL")
                self.conn.execute("ALTER TABLE songs ADD COLUMN heard TEXT DEFAULT ''")  # Whisper transcript
            if "repeats" not in scols:  # the last alignment's stretches of the same voice holding different lines (JSON)
                self.conn.execute("ALTER TABLE songs ADD COLUMN repeats TEXT DEFAULT ''")
            wcols = {r["name"] for r in self.conn.execute("PRAGMA table_info(warmups)")}
            if "singer" not in wcols:  # whose warm-up: the phone's name ('' = this computer's microphone)
                self.conn.execute("ALTER TABLE warmups ADD COLUMN singer TEXT DEFAULT ''")

    # --- low level ----------------------------------------------------------
    def q(self, sql: str, params: tuple | dict = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self.conn.execute(sql, params).fetchall()

    def one(self, sql: str, params: tuple | dict = ()) -> sqlite3.Row | None:
        with self._lock:
            return self.conn.execute(sql, params).fetchone()

    def exec(self, sql: str, params: tuple | dict = ()) -> int:
        with self._lock:
            cur = self.conn.execute(sql, params)
            return cur.lastrowid or cur.rowcount

    # --- songs --------------------------------------------------------------
    def upsert_song(self, **f: Any) -> int:
        f.setdefault("updated_at", now())
        existing = self.one("SELECT id FROM songs WHERE folder=?", (f["folder"],))
        if existing:
            sets = ", ".join(f"{k}=:{k}" for k in f)
            f["id"] = existing["id"]
            self.exec(f"UPDATE songs SET {sets} WHERE id=:id", f)
            return int(existing["id"])
        f.setdefault("created_at", now())
        cols = ", ".join(f)
        vals = ", ".join(f":{k}" for k in f)
        return self.exec(f"INSERT INTO songs ({cols}) VALUES ({vals})", f)

    def songs(self, query: str = "", limit: int = 2000) -> list[sqlite3.Row]:
        if query.strip():
            return search_songs(self.q("SELECT * FROM songs ORDER BY artist, title"), query)[:limit]
        return self.q("SELECT * FROM songs ORDER BY artist, title LIMIT ?", (limit,))

    def songs_with_stats(self, query: str = "") -> list[sqlite3.Row]:
        """Library rows plus browser-player stats: plays (launches), plays_done (sung to the end), last_played."""
        sql = ("SELECT s.*, COALESCE(p.n, 0) AS plays, COALESCE(p.done, 0) AS plays_done, p.last AS last_played "
               "FROM songs s LEFT JOIN (SELECT song_id, COUNT(*) AS n, SUM(completed) AS done, MAX(started_at) AS last "
               "FROM plays GROUP BY song_id) p ON p.song_id = s.id")
        return search_songs(self.q(sql), query)

    def song(self, song_id: int) -> sqlite3.Row | None:
        return self.one("SELECT * FROM songs WHERE id=?", (song_id,))

    def set_redo_flag(self, song_id: int, on: bool, note: str | None = None) -> None:
        """Mark / unmark a song as "needs to be redone"; note (what is wrong) is kept unless a new one is given."""
        if note is None:
            self.exec("UPDATE songs SET needs_redo=? WHERE id=?", (1 if on else 0, song_id))
        else:
            self.exec("UPDATE songs SET needs_redo=?, redo_note=? WHERE id=?", (1 if on else 0, note.strip()[:200], song_id))

    def flagged_count(self) -> int:
        row = self.one("SELECT COUNT(*) AS n FROM songs WHERE needs_redo=1")
        return int(row["n"]) if row else 0

    # --- plays (browser player launches) --------------------------------------------
    def play_start(self, song_id: int) -> int:
        return self.exec("INSERT INTO plays (song_id, started_at) VALUES (?,?)", (song_id, now()))

    def play_update(self, play_id: int, seconds: float, completed: bool) -> None:
        self.exec("UPDATE plays SET seconds=MAX(seconds, ?), completed=MAX(completed, ?) WHERE id=?",
                  (max(0.0, seconds), 1 if completed else 0, play_id))

    def song_play_stats(self, song_id: int) -> sqlite3.Row | None:
        return self.one("SELECT COUNT(*) AS plays, COALESCE(SUM(completed), 0) AS plays_done, MAX(started_at) AS last_played "
                        "FROM plays WHERE song_id=?", (song_id,))

    # --- scores: singing through a phone (/songs/{id}/scores) ------------------------
    # records count only attempts that sang at least min_part of the song's notes (a scored piece is not the song)
    def score_best(self, song_id: int, singer: str, but_key: str = "", min_part: float = 0.0) -> int | None:
        row = self.one("SELECT MAX(score) AS b FROM scores WHERE song_id=? AND singer=? AND key IS NOT ? "
                       "AND COALESCE(part, 1) >= ?", (song_id, singer, but_key, min_part))
        return row["b"] if row else None

    def score_save(self, key: str, song_id: int, play_id: int | None, singer: str, score: int, hit: float | None,
                   part: float | None, complete: bool, ver: int) -> None:
        """One singer's attempt; the same key again (the page sent it once more) updates it."""
        self.exec("INSERT INTO scores (key, song_id, play_id, singer, started_at, score, hit, part, complete, ver) "
                  "VALUES (?,?,?,?,?,?,?,?,?,?) ON CONFLICT(key) DO UPDATE SET score=excluded.score, hit=excluded.hit, "
                  "part=excluded.part, complete=MAX(complete, excluded.complete), ver=excluded.ver",
                  (key, song_id, play_id, singer, now(), score, hit, part, int(complete), ver))

    def song_best_scores(self, song_id: int, min_part: float = 0.0) -> list[sqlite3.Row]:
        """Each singer's best attempt at this song (and how many attempts), best first."""
        return self.q("SELECT s.*, (SELECT COUNT(*) FROM scores c WHERE c.song_id=s.song_id AND c.singer=s.singer) AS n "
                      "FROM scores s WHERE s.song_id=? AND s.id=(SELECT b.id FROM scores b WHERE b.song_id=s.song_id "
                      "AND b.singer=s.singer AND COALESCE(b.part, 1) >= ? ORDER BY b.score DESC, b.id ASC LIMIT 1) "
                      "ORDER BY s.score DESC", (song_id, min_part))

    def singer_scores(self, limit: int = 1000, min_part: float = 0.0) -> list[sqlite3.Row]:
        """Everyone's attempts with the song and the singer's best at it (NULL: none counts yet), newest first."""
        return self.q("SELECT s.*, g.artist, g.title, (SELECT MAX(b.score) FROM scores b WHERE b.song_id=s.song_id "
                      "AND b.singer=s.singer AND COALESCE(b.part, 1) >= ?) AS best, COALESCE(s.part, 1) >= ? AS counts "
                      "FROM scores s JOIN songs g ON g.id=s.song_id ORDER BY s.started_at DESC, s.id DESC LIMIT ?",
                      (min_part, min_part, limit))

    def last_played_at(self) -> str | None:
        row = self.one("SELECT MAX(started_at) AS t FROM plays")
        return row["t"] if row else None

    # --- warm-ups (/warmup) ---------------------------------------------------------
    WARMUP_COLS = ("started_at", "seconds", "accuracy", "cents", "breath", "low", "high", "details", "singer")

    def warmup_add(self, **f: Any) -> int:
        f = {k: v for k, v in f.items() if k in self.WARMUP_COLS}
        f.setdefault("started_at", now())
        return self.exec(f"INSERT INTO warmups ({', '.join(f)}) VALUES ({', '.join(':' + k for k in f)})", f)

    def warmups(self, limit: int = 12, singer: str | None = None) -> list[sqlite3.Row]:
        """Newest first; singer=None: everyone's."""
        if singer is None:
            return self.q("SELECT * FROM warmups ORDER BY started_at DESC, id DESC LIMIT ?", (limit,))
        return self.q("SELECT * FROM warmups WHERE COALESCE(singer, '')=? ORDER BY started_at DESC, id DESC LIMIT ?",
                      (singer, limit))

    def warmup_profiles(self) -> dict[str, dict]:
        out = {}
        for r in self.q("SELECT singer, settings FROM warmup_profiles"):
            try:
                out[r["singer"]] = json.loads(r["settings"] or "{}")
            except ValueError:
                pass
        return out

    def warmup_profile_set(self, singer: str, settings: dict) -> None:
        self.exec("INSERT INTO warmup_profiles (singer, settings, updated_at) VALUES (?, ?, ?) "
                  "ON CONFLICT(singer) DO UPDATE SET settings=excluded.settings, updated_at=excluded.updated_at",
                  (singer, json.dumps(settings, ensure_ascii=False), now()))

    def delete_song(self, song_id: int) -> None:
        self.exec("DELETE FROM plays WHERE song_id=?", (song_id,))
        self.exec("DELETE FROM scores WHERE song_id=?", (song_id,))
        self.exec("DELETE FROM party_queue WHERE song_id=?", (song_id,))
        self.exec("DELETE FROM songs WHERE id=?", (song_id,))

    # --- jobs ---------------------------------------------------------------
    def add_job(self, kind: str, ref: str, artist: str = "", title: str = "", notes_policy: str = "prefer_usdb",
                usdb_id: int | None = None, label: str = "", language: str = "", lyrics: str = "",
                meta: str = "") -> int:
        return self.exec(
            "INSERT INTO jobs (kind, ref, artist, title, notes_policy, usdb_id, label, language, lyrics, meta, created_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (kind, ref, artist, title, notes_policy, usdb_id, label or ref, language, lyrics, meta, now()))

    def next_queued_job(self) -> sqlite3.Row | None:
        return self.one("SELECT * FROM jobs WHERE status='queued' ORDER BY id LIMIT 1")

    def job(self, job_id: int) -> sqlite3.Row | None:
        return self.one("SELECT * FROM jobs WHERE id=?", (job_id,))

    def jobs(self, limit: int = 200) -> list[sqlite3.Row]:
        return self.q("SELECT id, kind, ref, artist, title, notes_policy, status, step, percent, detail, error, "
                      "song_id, label, language, created_at, started_at, finished_at FROM jobs "
                      "ORDER BY id DESC LIMIT ?", (limit,))

    def update_job(self, job_id: int, **f: Any) -> None:
        sets = ", ".join(f"{k}=:{k}" for k in f)
        f["id"] = job_id
        self.exec(f"UPDATE jobs SET {sets} WHERE id=:id", f)

    def append_job_log(self, job_id: int, text: str) -> None:
        self.exec("UPDATE jobs SET log = log || ? WHERE id=?", (text, job_id))

    def reset_running_jobs(self) -> None:
        """On startup: jobs left 'running' by a crashed process go back to the queue."""
        self.exec("UPDATE jobs SET status='queued', step='', percent=0, detail='', "
                  "log = log || '\n--- restarted after server restart ---\n' WHERE status='running'")

    def delete_job(self, job_id: int) -> None:
        self.exec("DELETE FROM jobs WHERE id=? AND status != 'running'", (job_id,))

    def active_job_count(self) -> int:
        row = self.one("SELECT COUNT(*) AS n FROM jobs WHERE status IN ('queued','running')")
        return int(row["n"]) if row else 0

    # --- party queue ----------------------------------------------------------
    def queue_add(self, song_id: int, singer: str) -> int:
        return self.exec("INSERT INTO party_queue (song_id, singer, created_at) VALUES (?,?,?)",
                         (song_id, singer.strip()[:40] or _("Гость"), now()))

    def queue(self, status: str = "waiting", limit: int = 100) -> list[sqlite3.Row]:
        return self.q("SELECT q.*, s.artist, s.title, s.has_cover FROM party_queue q JOIN songs s ON s.id=q.song_id "
                      "WHERE q.status=? ORDER BY q.id LIMIT ?", (status, limit))

    def queue_set(self, entry_id: int, status: str) -> None:
        self.exec("UPDATE party_queue SET status=?, done_at=? WHERE id=?",
                  (status, now() if status != "waiting" else None, entry_id))

    # --- playlists ------------------------------------------------------------------
    def playlists(self) -> list[sqlite3.Row]:
        return self.q("SELECT p.*, (SELECT COUNT(*) FROM playlist_items i WHERE i.playlist_id=p.id) AS n "
                      "FROM playlists p ORDER BY p.name COLLATE NOCASE")

    def playlist(self, pid: int) -> sqlite3.Row | None:
        return self.one("SELECT p.*, (SELECT COUNT(*) FROM playlist_items i WHERE i.playlist_id=p.id) AS n "
                        "FROM playlists p WHERE id=?", (pid,))

    def playlist_create(self, name: str) -> int:
        return self.exec("INSERT INTO playlists (name, created_at) VALUES (?,?)", (name.strip()[:80] or _("Плейлист"), now()))

    def playlist_rename(self, pid: int, name: str) -> None:
        self.exec("UPDATE playlists SET name=? WHERE id=?", (name.strip()[:80] or _("Плейлист"), pid))

    def playlist_delete(self, pid: int) -> None:
        self.exec("DELETE FROM playlist_items WHERE playlist_id=?", (pid,))
        self.exec("DELETE FROM playlists WHERE id=?", (pid,))

    def playlist_items(self, pid: int) -> list[sqlite3.Row]:
        return self.q("SELECT i.id AS item_id, i.position, s.* FROM playlist_items i JOIN songs s ON s.id=i.song_id "
                      "WHERE i.playlist_id=? ORDER BY i.position, i.id", (pid,))

    def playlist_add(self, pid: int, song_id: int) -> bool:
        if self.one("SELECT 1 FROM playlist_items WHERE playlist_id=? AND song_id=?", (pid, song_id)):
            return False
        pos = self.one("SELECT COALESCE(MAX(position), 0) + 1 AS p FROM playlist_items WHERE playlist_id=?", (pid,))["p"]
        self.exec("INSERT INTO playlist_items (playlist_id, song_id, position) VALUES (?,?,?)", (pid, song_id, pos))
        return True

    def playlist_remove(self, pid: int, song_id: int) -> None:
        self.exec("DELETE FROM playlist_items WHERE playlist_id=? AND song_id=?", (pid, song_id))

    def playlist_reorder(self, pid: int, song_ids: list[int]) -> None:
        for pos, sid in enumerate(song_ids, start=1):
            self.exec("UPDATE playlist_items SET position=? WHERE playlist_id=? AND song_id=?", (pos, pid, sid))

    def playlist_neighbours(self, pid: int, song_id: int) -> tuple[sqlite3.Row | None, sqlite3.Row | None, int, int]:
        """(previous, next, index (1-based), total) around a song inside a playlist."""
        items = self.playlist_items(pid)
        ids = [r["id"] for r in items]
        if song_id not in ids:
            return None, items[0] if items else None, 0, len(items)
        i = ids.index(song_id)
        return (items[i - 1] if i > 0 else None), (items[i + 1] if i + 1 < len(items) else None), i + 1, len(items)

    def playlists_for_song(self, song_id: int) -> set[int]:
        return {int(r["playlist_id"]) for r in self.q("SELECT playlist_id FROM playlist_items WHERE song_id=?", (song_id,))}

    # --- favourite artists ---------------------------------------------------------
    def favorites(self) -> list[sqlite3.Row]:
        return self.q("SELECT * FROM fav_artists ORDER BY name COLLATE NOCASE")

    def favorite_ids(self) -> set[int]:
        return {int(r["deezer_id"]) for r in self.q("SELECT deezer_id FROM fav_artists")}

    def favorite_add(self, deezer_id: int, name: str, picture: str = "", fans: int = 0) -> None:
        self.exec("INSERT OR IGNORE INTO fav_artists (deezer_id, name, picture, fans, created_at) VALUES (?,?,?,?,?)",
                  (deezer_id, name.strip()[:120], picture, fans, now()))

    def favorite_remove(self, deezer_id: int) -> None:
        self.exec("DELETE FROM fav_artists WHERE deezer_id=?", (deezer_id,))

    def queue_clear(self) -> None:
        self.exec("UPDATE party_queue SET status='removed', done_at=? WHERE status='waiting'", (now(),))


def row_to_dict(r: sqlite3.Row | None) -> dict | None:
    return dict(r) if r is not None else None
