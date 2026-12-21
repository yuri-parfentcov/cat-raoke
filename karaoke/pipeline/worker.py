"""Background worker: runs queued jobs one at a time; inbox watcher: imports dropped audio files."""
from __future__ import annotations

import json
import shutil
import threading
import time
import traceback
from pathlib import Path

from ..config import Settings, load_settings
from ..db import Database, now
from .common import Cancelled, kill_running, progress_percent
from .fetch import AUDIO_EXTS
from .prepare import SongRequest, cleanup_work, prepare

# step → (percent at step start, percent span) for mapping tqdm progress onto the overall bar
STEP_SPAN = {"acquire": (0, 20), "separate": (20, 30), "notes": (50, 35), "assemble": (85, 15)}


class Worker(threading.Thread):
    def __init__(self, db: Database, poll: float = 2.0):
        super().__init__(name="karaoke-worker", daemon=True)
        self.db = db
        self.poll = poll
        self.stop_event = threading.Event()
        self.current_job_id: int | None = None
        self.cancel_requested: int | None = None

    def cancel(self, job_id: int) -> bool:
        """Cancel the running job: kill its subprocess (UltraSinger/ffmpeg); in-process steps stop at the next check."""
        if self.current_job_id != job_id:
            return False
        self.cancel_requested = job_id
        kill_running(self.name)
        return True

    def _realign(self, job, settings: Settings, work: Path, log, progress) -> None:
        """«Заново по этому тексту»: the song (ref = its id) gets new timing for the job's lyrics from its own vocals."""
        from .common import PipelineError
        from .realign import realign

        s = self.db.song(int(job["ref"]))
        if s is None:
            raise PipelineError("song not found (deleted?)")
        res = realign(Path(s["folder"]), s["base"], s["artist"], s["title"], job["lyrics"] or "", job["language"] or "",
                      work, settings, log, progress)
        self.db.exec("UPDATE songs SET note_count=?, language=?, notes_source='lyrics', lyrics_fit=?, heard=?, "
                     "repeats=?, lyric_offset=0, updated_at=? WHERE id=?",
                     (res.note_count, res.language or s["language"] or "", res.fit, res.heard[:20000],
                      json.dumps(res.repeats) if res.repeats else "", now(), s["id"]))
        self.db.update_job(int(job["id"]), status="done", step="done", percent=100, finished_at=now(), song_id=s["id"])
        cleanup_work(work)

    def run(self) -> None:
        self.db.reset_running_jobs()
        while not self.stop_event.is_set():
            job = self.db.next_queued_job()
            if job is None:
                self.stop_event.wait(self.poll)
                continue
            self._run_job(job)

    def _run_job(self, job) -> None:
        job_id = int(job["id"])
        self.current_job_id = job_id
        settings = load_settings()  # re-read: settings may change between jobs
        work = settings.work_dir / f"job-{job_id}"
        self.db.update_job(job_id, status="running", started_at=now(), step="start", percent=0, error="")
        buf: list[str] = []
        last_flush = [time.time()]
        cur = {"step": "start", "last_detail": 0.0, "last_pct_logged": -1}

        def flush() -> None:
            if buf:
                self.db.append_job_log(job_id, "".join(buf))
                buf.clear()
            last_flush[0] = time.time()

        def log(msg: str) -> None:
            if self.cancel_requested == job_id:
                raise Cancelled("cancelled by user")
            msg = msg.split("\r")[-1].rstrip()  # keep only the last segment of tqdm-style lines
            if not msg:
                return
            pct = progress_percent(msg)
            if pct is not None:
                # tqdm bar: update the short status at most every 2 s, log only every 10 %
                now_t = time.time()
                if now_t - cur["last_detail"] > 2.0 or pct == 100:
                    cur["last_detail"] = now_t
                    fields = {"detail": msg[:120]}
                    span = STEP_SPAN.get(cur["step"])
                    if span and cur["step"] == "separate":
                        fields["percent"] = span[0] + span[1] * pct // 100
                    self.db.update_job(job_id, **fields)
                if pct // 10 == cur["last_pct_logged"] and pct != 100:
                    return
                cur["last_pct_logged"] = pct // 10
            buf.append(msg[:2000] + "\n")
            if time.time() - last_flush[0] > 1.0 or len(buf) > 50:
                flush()

        def progress(step: str, pct: int) -> None:
            cur["step"] = step
            cur["last_pct_logged"] = -1
            self.db.update_job(job_id, step=step, percent=pct, detail="")
            log(f"==> {step}")

        try:
            if job["kind"] == "realign":
                self._realign(job, settings, work, log, progress)
                flush()
                return
            req = SongRequest(kind=job["kind"], ref=job["ref"], artist=job["artist"] or "",
                              title=job["title"] or "", notes=job["notes_policy"] or "prefer_usdb",
                              usdb_id=job["usdb_id"], language=(job["language"] or "") if "language" in job.keys() else "",
                              lyrics=(job["lyrics"] or "") if "lyrics" in job.keys() else "",
                              extra=json.loads(job["meta"]) if "meta" in job.keys() and job["meta"] else {})
            res = prepare(req, settings, work, log=log, progress=progress)
            a = res.assembled
            song_id = self.db.upsert_song(
                artist=a.artist, title=a.title, folder=str(a.folder), base=a.base,
                notes_source=res.notes_source, usdb_id=res.usdb_id, yt_id=res.yt_id,
                source_kind=job["kind"], source_ref=job["ref"], duration=res.duration,
                note_count=res.note_count, language=res.language or "",
                has_cover=1 if (a.folder / f"{a.base} [CO].jpg").exists() else 0,
                needs_redo=0,  # rebuilt → the host's "переделать" mark is done
                lyrics_fit=res.lyrics_fit, heard=res.heard,
                repeats=json.dumps(res.repeats) if res.repeats else "",
            )
            flush()
            self.db.update_job(job_id, status="done", step="done", percent=100, finished_at=now(),
                               song_id=song_id, label=f"{a.artist} - {a.title}")
            cleanup_work(work)
            if job["kind"] == "file":
                _archive_inbox_file(settings, Path(job["ref"]))
        except Cancelled:
            buf.append("--- cancelled ---\n")
            flush()
            self.db.update_job(job_id, status="cancelled", finished_at=now(), detail="")
        except Exception as e:  # noqa: BLE001
            if self.cancel_requested == job_id:
                buf.append("--- cancelled ---\n")
                flush()
                self.db.update_job(job_id, status="cancelled", finished_at=now(), detail="")
            else:
                try:
                    log("ERROR " + "".join(traceback.format_exception(e)).strip())
                except Cancelled:
                    pass
                flush()
                self.db.update_job(job_id, status="failed", finished_at=now(), error=str(e)[:500])
        finally:
            self.current_job_id = None
            self.cancel_requested = None


def _archive_inbox_file(settings: Settings, path: Path) -> None:
    """Move a successfully imported inbox file to inbox/_done so it is not picked up again."""
    try:
        if path.exists() and path.parent.resolve() == settings.inbox_dir.resolve():
            done = settings.inbox_dir / "_done"
            done.mkdir(exist_ok=True)
            shutil.move(str(path), str(done / path.name))
    except OSError:
        pass


class InboxWatcher(threading.Thread):
    """Every `interval` seconds: audio files in inbox/ whose size stopped changing become 'file' jobs."""

    def __init__(self, db: Database, interval: float = 10.0):
        super().__init__(name="karaoke-inbox", daemon=True)
        self.db = db
        self.interval = interval
        self.stop_event = threading.Event()
        self._sizes: dict[Path, int] = {}

    def run(self) -> None:
        while not self.stop_event.is_set():
            try:
                self.scan()
            except Exception:  # noqa: BLE001
                traceback.print_exc()
            self.stop_event.wait(self.interval)

    def scan(self) -> None:
        settings = load_settings()
        inbox = settings.inbox_dir
        if not inbox.exists():
            return
        known = {r["ref"] for r in self.db.q("SELECT ref FROM jobs WHERE kind='file'")}
        for p in sorted(inbox.iterdir()):
            if not p.is_file() or p.suffix.lower() not in AUDIO_EXTS or p.name.startswith("."):
                continue
            size = p.stat().st_size
            if self._sizes.get(p) != size:
                self._sizes[p] = size  # still being written; check again next round
                continue
            if str(p) in known:
                continue
            self.db.add_job("file", str(p), label=p.stem)
            known.add(str(p))
