"""Keeps the karaoke web server (`python -m karaoke serve`) running as a child of the control panel.

Start / stop / restart from the panel; after a crash it is started again (5 s, then longer if it keeps crashing).
A server that is already running when the panel starts (the panel itself was restarted) is adopted, not duplicated.
On Windows the venv python.exe is a launcher that runs the real interpreter as its child, so a server is a process
tree: it is always stopped as a whole (like the old `Stop-Process` recipe)."""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
import urllib.request
from collections import deque
from collections.abc import Callable
from pathlib import Path

import psutil

from ..i18n import _

SERVE_ARGS = ["-m", "karaoke", "serve"]


def _is_serve(cmdline: list[str] | None) -> bool:
    c = [a.lower() for a in (cmdline or [])]
    return any(c[i:i + 3] == SERVE_ARGS for i in range(len(c)))


def _same_folder(a: str, b: Path) -> bool:
    return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))


def find_servers(root: Path | None = None) -> list[psutil.Process]:
    """Running `-m karaoke serve` process trees, as their top process (the venv launcher), oldest first; with root,
    only this program's — the ones started in its folder: the Store copy and a source checkout on one computer must
    not adopt (or stop as «a second copy») each other's server."""
    found = []
    for p in psutil.process_iter(["pid", "name", "cmdline", "create_time"]):
        try:
            if ((p.info["name"] or "").lower().startswith("python") and _is_serve(p.info["cmdline"])
                    and (root is None or _same_folder(p.cwd(), root))):
                found.append(p)
        except psutil.Error:
            continue
    pids = {p.pid for p in found}
    tops = []
    for p in found:
        try:
            if p.ppid() not in pids:
                tops.append(p)
        except psutil.Error:
            continue
    return sorted(tops, key=lambda p: p.info["create_time"])


def kill_tree(proc: psutil.Process, timeout: float = 5) -> None:
    try:
        procs = [proc] + proc.children(recursive=True)
    except psutil.Error:
        procs = [proc]
    for p in procs:
        try:
            p.kill()
        except psutil.Error:
            pass
    psutil.wait_procs(procs, timeout=timeout)


def tree_memory_mb(proc: psutil.Process) -> float:
    total = 0
    try:
        procs = [proc] + proc.children(recursive=True)
    except psutil.Error:
        return 0.0
    for p in procs:
        try:
            mi = p.memory_info()
            total += getattr(mi, "private", 0) or mi.rss
        except psutil.Error:
            pass
    return total / 2**20


def listening_port(proc: psutil.Process) -> int | None:
    """The TCP port a server process tree listens on (the venv launcher's child holds the socket)."""
    try:
        pids = {proc.pid, *(c.pid for c in proc.children(recursive=True))}
        for c in psutil.net_connections(kind="tcp"):
            if c.pid in pids and c.status == psutil.CONN_LISTEN and c.laddr:
                return c.laddr.port
    except psutil.Error:
        pass
    return None


class ServerSupervisor:
    def __init__(self, root: Path, port: int, log_dir: Path, cmd: list[str] | None = None,
                 health_path: str = "/health", port_source: Callable[[], int] | None = None) -> None:
        """`port_source`: the port from the settings, asked at every start (a changed port works after a restart);
        a server that does not answer is also looked up by the port it really listens on."""
        self.root, self.log_dir = root, log_dir
        self.cmd = cmd or [sys.executable, *SERVE_ARGS]
        self.health_path, self.port_source = health_path, port_source
        self._set_port(port)
        self.want = True
        self.proc: psutil.Process | None = None
        self.popen: subprocess.Popen | None = None
        self.started_at: float | None = None
        self.adopted = False
        self.healthy = False
        self.restarts = 0           # automatic restarts after a crash
        self.fails = 0              # crashes in a row (quick ones), for the back-off
        self.next_start = 0.0
        self.events: deque[tuple[float, str]] = deque(maxlen=40)
        self.lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_health = 0.0

    def _set_port(self, port: int) -> None:
        self.port = port
        self.health_url = f"http://127.0.0.1:{port}{self.health_path}"

    # --- public ---------------------------------------------------------------------
    def begin(self, adopt: bool = True) -> None:
        if adopt:
            servers = find_servers(self.root)
            if servers:
                self.proc, self.adopted = servers[0], True
                self.started_at = servers[0].info["create_time"]
                self._event(_("подхвачен уже работающий сервер (PID {pid})", pid=self.proc.pid))
                for extra in servers[1:]:  # a second copy would fight for port 80
                    self._event(_("лишняя копия сервера (PID {pid}) остановлена", pid=extra.pid))
                    kill_tree(extra)
        self._thread = threading.Thread(target=self._loop, name="server-supervisor", daemon=True)
        self._thread.start()

    def shutdown(self) -> None:
        """Panel exits: leave the server running (a restarted panel adopts it)."""
        self._stop.set()

    def start(self) -> None:
        with self.lock:
            self.want, self.fails, self.next_start = True, 0, 0.0
            if self.proc is None:
                self._spawn()

    def stop(self) -> None:
        with self.lock:
            self.want = False
            proc = self.proc
        if proc is not None:
            self._event(_("остановка сервера…"))
            kill_tree(proc)
        with self.lock:
            if self.proc is proc:
                self._clear()
            self._event(_("сервер остановлен"))
            self._serve_log("karaoke server stopped from the control panel")

    def restart(self) -> None:
        self.stop()
        self.start()

    def status(self) -> dict:
        with self.lock:
            proc, want = self.proc, self.want
            alive = proc is not None and self._alive()
            if alive:
                state = "running" if self.healthy else "starting"
            elif want:
                state = "restarting" if self.fails else "starting"
            else:
                state = "stopped"
            return {
                "state": state, "want": want, "pid": proc.pid if alive else None,
                "uptime_s": round(time.time() - self.started_at) if alive and self.started_at else None,
                "memory_mb": round(tree_memory_mb(proc)) if alive else None,
                "restarts": self.restarts, "adopted": self.adopted and alive,
                "next_start_in": max(0, round(self.next_start - time.time())) if want and not alive else None,
                "events": [{"t": t, "text": s} for t, s in list(self.events)[-12:]][::-1],
            }

    # --- internals ------------------------------------------------------------------
    def _event(self, text: str) -> None:
        self.events.append((time.time(), text))

    def _serve_log(self, text: str) -> None:
        try:
            self.log_dir.mkdir(parents=True, exist_ok=True)
            with open(self.log_dir / "serve.log", "a", encoding="utf-8") as f:
                f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {text}\n")
        except OSError:
            pass

    def _alive(self) -> bool:
        if self.popen is not None:
            return self.popen.poll() is None
        try:
            return self.proc is not None and self.proc.is_running() and self.proc.status() != psutil.STATUS_ZOMBIE
        except psutil.Error:
            return False

    def _clear(self) -> None:
        self.proc = self.popen = None
        self.started_at = None
        self.adopted = self.healthy = False

    def _spawn(self) -> None:
        if self.port_source is not None:
            try:
                self._set_port(int(self.port_source()))  # the server reads the same settings when it starts
            except Exception:  # noqa: BLE001 — unreadable settings: keep the last port
                pass
        self.log_dir.mkdir(parents=True, exist_ok=True)
        flags = 0
        if sys.platform == "win32":
            flags = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
        with open(self.log_dir / "serve.out.log", "ab") as out, open(self.log_dir / "serve.err.log", "ab") as err:
            self.popen = subprocess.Popen(self.cmd, cwd=str(self.root), stdin=subprocess.DEVNULL, stdout=out,
                                          stderr=err, creationflags=flags)
        self.proc = psutil.Process(self.popen.pid)
        self.started_at, self.adopted, self.healthy = time.time(), False, False
        self._event(_("сервер запускается (PID {pid})", pid=self.popen.pid))
        self._serve_log("karaoke server starting")

    def _exited(self) -> None:
        code = self.popen.poll() if self.popen is not None else None
        lived = time.time() - (self.started_at or time.time())
        self._clear()
        self._serve_log(f"karaoke server exited with code {code}")
        if not self.want:
            return
        self.fails = self.fails + 1 if lived < 30 else 1
        delay = min(60, 5 * self.fails)
        self.restarts += 1
        self.next_start = time.time() + delay
        self._event(_("сервер завершился (код {code}), перезапуск через {n} с", code=code, n=delay))

    def _check_health(self) -> None:
        try:
            with urllib.request.urlopen(self.health_url, timeout=2) as r:
                ok = r.status == 200
        except OSError:
            ok = False
        with self.lock:
            proc = self.proc
        if not ok and proc is not None:
            # adopted, or started by hand with another port, or the settings changed since: ask the process itself
            port = listening_port(proc)
            if port and port != self.port:
                self._set_port(port)
                self._event(_("сервер слушает порт {port}", port=port))
                self._last_health = 0.0
        with self.lock:
            if self.proc is not None:
                if ok and not self.healthy:
                    self._event(_("сервер отвечает"))
                self.healthy = ok

    def _loop(self) -> None:
        while not self._stop.wait(1.0):
            try:
                with self.lock:
                    if self.proc is not None and not self._alive():
                        self._exited()
                    if self.want and self.proc is None and time.time() >= self.next_start:
                        self._spawn()
                    running = self.proc is not None
                if running and time.time() - self._last_health >= 2:
                    self._last_health = time.time()
                    self._check_health()
            except Exception as e:  # noqa: BLE001 — the supervisor must never die
                self._event(_("ошибка супервизора: {e}", e=e))
