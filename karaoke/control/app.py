"""The tray app's own HTTP API — http://127.0.0.1:8090, only on this computer; no pages (the panel is the Qt window,
qtui.py; its old browser version was removed).

Lives inside the tray app (karaoke/control/tray.py, `python -m karaoke control`), which owns the server supervisor
and puts it into `ctl` before this app starts serving. It is separate from the karaoke site on purpose: it must answer
while the site is stopped, crashed or restarting. POST /api/show brings the window up (the «Караоке» shortcut, a second
start); /api/server/{start|stop|restart} drives the server from outside; GET /api/state, /api/server/log."""
from __future__ import annotations

import json
import socket
import sqlite3
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import psutil
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import PlainTextResponse

from .. import i18n
from ..config import load_settings
from ..i18n import _
from .supervisor import ServerSupervisor



class Ctl:
    supervisor: ServerSupervisor | None = None
    _port = 80

    @property
    def port(self) -> int:
        """The web server's port: the one the supervisor sees it on (follows a port changed in the settings)."""
        return getattr(self.supervisor, "port", None) or self._port

    @port.setter
    def port(self, value: int) -> None:
        self._port = value
    db_path: Path
    hostnames: dict[str, str] = {}
    gui = False                         # the Qt window exists (tray mode)
    want_show = False                   # /api/show came before the window was ready
    show_window = None                  # set by qtui: thread-safe "show the panel window"
    dns = ThreadPoolExecutor(max_workers=2, thread_name_prefix="dns")


ctl = Ctl()


def create_app() -> FastAPI:
    app = FastAPI(title="Karaoke control", docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        # bound to 127.0.0.1 anyway; this also stops a page on another site from driving the server
        origin = request.headers.get("origin")
        if request.method != "GET" and origin and not origin.startswith(("http://localhost", "http://127.0.0.1")):
            return PlainTextResponse("forbidden", status_code=403)
        return await call_next(request)

    @app.post("/api/show")
    def show_window():
        if not ctl.gui:
            raise HTTPException(404, _("окна нет: приложение запущено без трея"))
        ctl.want_show = True
        if ctl.show_window is not None:
            ctl.show_window()
        return {"ok": True}

    # --- server ------------------------------------------------------------------------------
    @app.get("/api/state")
    def state():
        sup = ctl.supervisor
        server = sup.status() if sup else {"state": "unmanaged"}
        return {"server": server, "jobs": jobs_info(), "clients": clients_info(server.get("state") in ("running", "unmanaged")),
                "site": load_settings().public_base("localhost"), "now": time.time()}

    @app.post("/api/server/{action}")
    def server_action(action: str):
        sup = ctl.supervisor
        if sup is None:
            raise HTTPException(404, _("сервер не под управлением панели"))
        if action == "start":
            sup.start()
        elif action == "stop":
            sup.stop()
        elif action == "restart":
            sup.restart()
        else:
            raise HTTPException(404)
        return sup.status()

    @app.get("/api/server/log")
    def server_log(n: int = 80):
        work = load_settings().work_dir
        return {"err": tail(work / "serve.err.log", n), "events": tail(work / "serve.log", 20)}

    return app


# --- helpers -------------------------------------------------------------------------------------

def tail(path: Path, n: int) -> list[str]:
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - 64 * 1024))
            lines = f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return []
    return lines[-n:]


def jobs_info() -> dict:
    try:
        db = sqlite3.connect(f"file:{ctl.db_path}?mode=ro", uri=True, timeout=1)
        try:
            run = db.execute("SELECT id, artist, title, label, step, percent FROM jobs WHERE status='running' "
                             "ORDER BY id LIMIT 1").fetchone()
            queued = db.execute("SELECT COUNT(*) FROM jobs WHERE status='queued'").fetchone()[0]
        finally:
            db.close()
    except sqlite3.Error:
        return {"running": None, "queued": 0}
    STEP = {"start": _("запуск"), "acquire": _("загрузка"), "separate": _("разделение вокала"), "notes": _("ноты"),
            "assemble": _("сборка")}
    if run:
        name = " — ".join(x for x in (run[1], run[2]) if x) or run[3] or _("задача #{n}", n=run[0])
        run = {"id": run[0], "name": name, "step": STEP.get(run[4], run[4] or ""), "percent": run[5] or 0}
    return {"running": run, "queued": queued}


def local_ips() -> set[str]:
    ips = {"127.0.0.1", "::1"}
    try:
        for addrs in psutil.net_if_addrs().values():
            ips.update(a.address for a in addrs if a.family in (socket.AF_INET, socket.AF_INET6))
    except Exception:  # noqa: BLE001
        pass
    return ips


def hostname(ip: str) -> str:
    """Reverse DNS (the router knows the names of phones / TVs), resolved in the background, cached."""
    if ip in ctl.hostnames:
        return ctl.hostnames[ip]
    ctl.hostnames[ip] = ""

    def resolve():
        try:
            name = socket.gethostbyaddr(ip)[0]
            ctl.hostnames[ip] = "" if name == ip else name.split(".")[0] if name.endswith((".lan", ".local", ".home")) else name
        except OSError:
            pass

    ctl.dns.submit(resolve)
    return ""


def clients_info(server_up: bool) -> dict:
    out = {"available": False, "online": 0, "hour": 0, "tcp": 0, "list": []}
    try:
        conns = [c for c in psutil.net_connections("tcp")
                 if c.laddr and c.laddr.port == ctl.port and c.status == psutil.CONN_ESTABLISHED and c.raddr]
        out["tcp"] = len(conns)
    except Exception:  # noqa: BLE001
        pass
    if not server_up:
        return out
    try:
        # the devices' pages are worded by the server: in the panel's language (as a device's own choice would be)
        req = urllib.request.Request(f"http://127.0.0.1:{ctl.port}/api/clients",
                                     headers={"Cookie": f"{i18n.COOKIE}={i18n.lang()}"})
        with urllib.request.urlopen(req, timeout=1.5) as r:
            data = json.loads(r.read())
    except (OSError, ValueError):
        return out
    now, online_s = data["now"], data["online_s"]
    mine = local_ips()
    rows = []
    for c in data["clients"]:
        age = now - c["last"]
        if age > 3600:
            continue
        rows.append({**c, "age": round(age), "online": age <= online_s, "this_pc": c["ip"] in mine,
                     "host": "" if c["ip"] in mine else hostname(c["ip"])})
    out.update(available=True, list=rows, hour=len(rows), online=sum(r["online"] for r in rows))
    return out
