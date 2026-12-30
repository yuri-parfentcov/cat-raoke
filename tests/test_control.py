"""Control panel pieces: presence labels, server supervisor (with a dummy child), tray icon and texts."""
import sys
import time

from karaoke.control.supervisor import ServerSupervisor, _is_serve
from karaoke.web import presence as P


# --- presence ------------------------------------------------------------------------------------

def test_device_and_page_labels():
    android = "Mozilla/5.0 (Linux; Android 14; vivo) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Mobile Safari/537.36"
    assert P.device_label(android) == ("📱", "Android-телефон · Chrome")
    assert P.device_label("Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) Version/17.0 Mobile/15E148 Safari/604.1")[1] == "iPhone · Safari"
    assert P.device_label("Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0 Safari/537.36 Edg/131.0")[1] == "Windows · Edge"
    assert P.device_label("")[1] == "неизвестно"
    assert P.page_label("/play/5", {5: "A — B"}) == ("поёт: A — B", True)
    assert P.page_label("/songs/7", {}) == ("песня: песня #7", False)
    assert P.page_label("/party/search", {}) == ("Гости: выбор песни", False)
    assert P.song_ids([{"page": "/play/5"}, {"page": "/"}, {"page": "/songs/9"}]) == {5, 9}


def test_presence_touch_and_prune():
    pr = P.Presence()
    pr.touch("1.1.1.1", "ua", "/party", now=1000)
    pr.touch("1.1.1.1", "", None, now=1010)       # a fetch: keeps the page, updates the time
    pr.touch("2.2.2.2", "ua2", "/", now=1000 - P.FORGET_S - 5)
    snap = pr.snapshot(now=1020)
    assert [c["ip"] for c in snap] == ["1.1.1.1"]
    assert snap[0]["page"] == "/party" and snap[0]["last"] == 1010 and snap[0]["requests"] == 2


# --- supervisor ----------------------------------------------------------------------------------

def test_find_servers_only_adopts_this_programs_server(monkeypatch, tmp_path):
    from karaoke.control import supervisor

    mine, store = tmp_path / "karaoke", tmp_path / "dist" / "CatRaOke"

    class P:
        def __init__(self, pid, cwd, cmd=("python.exe", "-m", "karaoke", "serve"), ppid=1):
            self.pid, self._cwd, self._ppid = pid, str(cwd), ppid
            self.info = {"pid": pid, "name": "python.exe", "cmdline": list(cmd), "create_time": float(pid)}

        def cwd(self):
            return self._cwd

        def ppid(self):
            return self._ppid

    procs = [P(10, mine), P(11, mine, ppid=10), P(20, store), P(30, mine, cmd=("python.exe", "-m", "karaoke", "control"))]
    monkeypatch.setattr(supervisor.psutil, "process_iter", lambda attrs=None: iter(procs))
    assert [p.pid for p in supervisor.find_servers(mine)] == [10]          # the launcher, not its child
    assert [p.pid for p in supervisor.find_servers(store)] == [20]
    assert [p.pid for p in supervisor.find_servers()] == [10, 20]


def test_is_serve():
    assert _is_serve(["python.exe", "-m", "karaoke", "serve"])
    assert not _is_serve(["python.exe", "-m", "karaoke", "control"])
    assert not _is_serve(None)


def _wait(cond, timeout=10.0):
    end = time.time() + timeout
    while time.time() < end:
        if cond():
            return True
        time.sleep(0.1)
    return False


def test_supervisor_start_stop_and_crash_restart(tmp_path):
    flag = tmp_path / "crash"
    script = ("import time, pathlib, sys\n"
              f"p = pathlib.Path(r'{flag}')\n"
              "for _ in range(600):\n"
              "    if p.exists(): p.unlink(); sys.exit(3)\n"
              "    time.sleep(0.05)\n")
    sup = ServerSupervisor(tmp_path, port=1, log_dir=tmp_path, cmd=[sys.executable, "-c", script])
    sup.begin(adopt=False)
    try:
        assert _wait(lambda: sup.status()["pid"])
        first = sup.status()["pid"]
        assert sup.status()["state"] == "starting"          # alive, but nothing answers /health on port 1
        flag.touch()                                          # the "server" crashes
        assert _wait(lambda: sup.status()["state"] == "restarting")
        assert _wait(lambda: sup.status()["pid"] not in (None, first), timeout=15)
        assert sup.status()["restarts"] == 1
        sup.stop()
        st = sup.status()
        assert st["state"] == "stopped" and st["pid"] is None
        time.sleep(1.5)
        assert sup.status()["pid"] is None                   # stays stopped
        sup.start()
        assert _wait(lambda: sup.status()["pid"])
        assert "karaoke server starting" in (tmp_path / "serve.log").read_text(encoding="utf-8")
    finally:
        sup.stop()
        sup.shutdown()


# --- tray ------------------------------------------------------------------------------------------

def test_tray_icon_and_texts(monkeypatch):
    from karaoke.control import tray as T
    from karaoke.control.app import ctl

    im = T.make_icon("stopped", 32)
    assert im.size == (32, 32) and im.mode == "RGBA"
    assert im.getpixel((26, 26))[:3] == T.DOTS["stopped"]          # the state dot in the corner
    assert im.getpixel((2, 2))[3] == 0                              # transparent background
    monkeypatch.setattr(ctl, "supervisor", None)
    t = T.Texts()
    t.server = {"state": "running", "want": True, "uptime_s": 2 * 3600 + 5 * 60}
    t.clients = {"online": 3, "list": [{"online": True, "singing": True}, {"online": False, "singing": True}]}
    t.jobs = {"running": {"name": "А" * 60, "percent": 45}, "queued": 1}
    assert t.server_line() == "Сервер: работает (2 ч 5 мин)"
    assert t.clients_line() == "Онлайн: 3, поют: 1"
    assert t.job_line().endswith("… — 45 %") and len(t.job_line()) < 70
    assert t.tooltip() == "Cat RaOke · сервер работает · онлайн 3"
    t.server = {"state": "stopped", "want": False}
    assert t.server_line() == "Сервер: остановлен" and "онлайн" not in t.tooltip()


def test_port_busy():
    import socket

    from karaoke.control.tray import port_busy

    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    s.listen()
    try:
        assert port_busy(s.getsockname()[1])
    finally:
        s.close()
