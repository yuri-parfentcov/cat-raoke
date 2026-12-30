"""Karaoke tray app: the microphone icon next to the clock (`python -m karaoke control`).

One process owns everything: the tray icon and the panel window (Qt, main thread — karaoke/control/qtui.py), the
app's own HTTP API on http://127.0.0.1:8090, no pages (a background thread; how a second start / the shortcut asks for the
window) and the web server supervisor (the karaoke server is its child). The icon's dot is the server state: green —
works, amber — starting, red — stopped. "Выход" stops the server: no icon = no karaoke; the «Cat RaOke» shortcut brings it
all back."""
from __future__ import annotations

import ctypes
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

from PIL import Image, ImageDraw

from .. import i18n, paths
from ..config import ROOT, Settings, load_settings
from ..i18n import N_, _

APP = "Cat RaOke"
PANEL_TITLE = N_("Cat RaOke — панель")  # title of the panel window (a second start finds it by this title): _(PANEL_TITLE)
TASK = "Karaoke server"            # scheduled task: serve_hidden.ps1 restarts this app if it crashes
ICON_FILE = Path(__file__).resolve().parent / "static" / "karaoke.ico"     # window + shortcuts (write_ico)
CAT_FILE = Path(__file__).resolve().parent / "static" / "cat-raoke.png"    # the brand cat (branding/make_assets.py)

DOTS = {"running": (60, 207, 122), "starting": (245, 185, 66), "restarting": (245, 185, 66),
        "stopped": (255, 92, 92), "unmanaged": (139, 144, 160)}
STATE_TEXT = {"running": N_("работает"), "starting": N_("запускается…"), "restarting": N_("перезапускается…"),
              "stopped": N_("остановлен"), "unmanaged": N_("запущен не из трея")}  # translated where shown


def tray_lang(settings: Settings) -> str:
    """The tray app's language (its menu, panel and messages): the default interface language (Настройки → Язык
    интерфейса по умолчанию); "auto" (each browser its own) — the language of this computer's Windows."""
    code = str(settings.ui.get("language", "auto"))
    return code if code in i18n.packs() else i18n.system_lang()


def set_language(settings: Settings) -> str:
    code = tray_lang(settings)
    i18n.set_process_lang(code)
    return code


# --- icon ------------------------------------------------------------------------------------

def make_icon(state: str | None = "running", size: int = 64) -> Image.Image:
    """The Cat RaOke cat singing; the dot in the corner is the server state (None = no dot: the window, shortcuts)."""
    S = 256
    im = Image.open(CAT_FILE).convert("RGBA").resize((S, S), Image.LANCZOS)
    if state:
        d = ImageDraw.Draw(im)
        d.ellipse((146, 146, 252, 252), fill=DOTS.get(state, DOTS["unmanaged"]), outline=(18, 20, 26), width=16)
    return im.resize((size, size), Image.LANCZOS)


def write_ico(path: Path = ICON_FILE) -> Path:
    make_icon(None, 256).save(path, format="ICO", sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (256, 256)])
    return path


# --- windows helpers ---------------------------------------------------------------------------

def port_busy(port: int) -> bool:
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", port))
        return False
    except OSError:
        return True
    finally:
        s.close()


def focus_window(prefix: str) -> bool:
    """Bring an already open panel window to the front instead of opening a second one."""
    if sys.platform != "win32":
        return False
    user32 = ctypes.windll.user32
    found = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def cb(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            n = user32.GetWindowTextLengthW(hwnd)
            if n:
                buf = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(hwnd, buf, n + 1)
                if buf.value.startswith(prefix):
                    found.append(hwnd)
                    return False
        return True

    user32.EnumWindows(cb, 0)
    if not found:
        return False
    user32.ShowWindow(found[0], 9)          # SW_RESTORE
    user32.SetForegroundWindow(found[0])
    return True


def open_panel(port: int) -> bool:
    """Ask the running app (its panel API on `port`) to show its window — the «Cat RaOke» shortcut, a second start."""
    if sys.platform == "win32":
        try:   # we were started by the user's click: pass the right to take the focus on to the running app
            ctypes.windll.user32.AllowSetForegroundWindow(-1)   # ASFW_ANY
        except Exception:  # noqa: BLE001
            pass
    try:
        req = urllib.request.Request(f"http://127.0.0.1:{port}/api/show", data=b"", method="POST")
        urllib.request.urlopen(req, timeout=3).close()
        return True
    except OSError:     # an older app without the window, or started with --no-tray
        return focus_window(_(PANEL_TITLE))


def promote_tray_icon() -> bool:
    """Windows 11 hides a new tray icon under «^». Pin ours next to the clock once — only if the user has never
    chosen (IsPromoted absent); dragging it back into «^» sets 0 and is respected."""
    if sys.platform != "win32":
        return False
    import winreg

    import psutil

    exe = psutil.Process().exe().lower()   # the real interpreter (the venv python.exe is only a launcher)
    done = False
    try:
        root = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Control Panel\NotifyIconSettings")
    except OSError:
        return False
    with root:
        for i in range(winreg.QueryInfoKey(root)[0]):
            try:
                name = winreg.EnumKey(root, i)
                with winreg.OpenKey(root, name, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE) as k:
                    path = str(_value(k, "ExecutablePath") or "").lower()
                    tip = str(_value(k, "InitialTooltip") or "")
                    if path == exe and tip.startswith(APP) and _value(k, "IsPromoted") is None:
                        winreg.SetValueEx(k, "IsPromoted", 0, winreg.REG_DWORD, 1)
                        done = True
            except OSError:
                continue
    return done


def _value(key, name: str):
    import winreg

    try:
        return winreg.QueryValueEx(key, name)[0]
    except OSError:
        return None


def start_task() -> bool:
    """Start the app through the scheduled task (so serve_hidden.ps1 restarts it after a crash)."""
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    try:
        r = subprocess.run(["schtasks", "/Run", "/TN", TASK], capture_output=True, creationflags=flags, timeout=15)
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


# --- what the tray shows ---------------------------------------------------------------------

class Texts:
    """Status lines of the tray menu and its tooltip; the GUI fills server / clients / jobs every 2 s."""

    def __init__(self) -> None:
        self.server: dict = {"state": "starting", "want": True}
        self.clients: dict = {"online": 0, "list": []}
        self.jobs: dict = {"running": None, "queued": 0}

    def server_line(self) -> str:
        s = self.server
        state = s.get("state")
        text = _("Сервер: {state}", state=_(STATE_TEXT[state]) if state in STATE_TEXT else s.get("state", "?"))
        up = s.get("uptime_s")
        if s.get("state") == "running" and up is not None:
            text += " (" + (_("{h} ч {m} мин", h=up // 3600, m=up % 3600 // 60) if up >= 3600
                            else _("{n} мин", n=up // 60)) + ")"
        return text

    def clients_line(self) -> str:
        n = self.clients.get("online", 0)
        singing = sum(1 for c in self.clients.get("list", []) if c.get("online") and c.get("singing"))
        return _("Онлайн: {n}, поют: {k}", n=n, k=singing) if singing else _("Онлайн: {n}", n=n)

    def job_line(self) -> str:
        r = self.jobs.get("running")
        if not r:
            return ""
        name = r["name"] if len(r["name"]) <= 40 else r["name"][:39] + "…"
        return _("Обработка: {name} — {pct} %", name=name, pct=r["percent"])

    def tooltip(self) -> str:
        state = self.server.get("state")
        parts = [APP, _("сервер {state}", state=_(STATE_TEXT[state]) if state in STATE_TEXT else "?")]
        if self.server.get("state") == "running":
            parts.append(_("онлайн {n}", n=self.clients.get("online", 0)))
        return " · ".join(parts)[:120]


# --- entry point -----------------------------------------------------------------------------

def run(port: int | None = None, manage_server: bool = True, tray: bool = True, open_now: bool = False) -> int:
    import uvicorn

    from .app import create_app, ctl
    from .supervisor import ServerSupervisor

    settings = load_settings()
    set_language(settings)
    port = port or int(settings.control.get("port", 8090))
    if port_busy(port):
        # already running (tray icon is there): the shortcut just opens its panel
        if open_now:
            open_panel(port)
        print(_("уже запущено"))
        return 0          # 0 also tells serve_hidden.ps1 not to restart us
    if sys.stdout is None:   # pythonw: no console
        log = open(settings.work_dir / "control.out.log", "a", encoding="utf-8", buffering=1)  # noqa: SIM115
        sys.stdout = sys.stderr = log

    ctl.port = int(settings.server.get("port", 8080))
    ctl.db_path = settings.db_path
    if manage_server:
        ctl.supervisor = ServerSupervisor(ROOT, ctl.port, settings.work_dir,
                                          port_source=lambda: int(load_settings().server.get("port", 8080)))
        ctl.supervisor.begin()
    ctl.gui = tray
    http = uvicorn.Server(uvicorn.Config(create_app(), host="127.0.0.1", port=port, log_level="warning"))
    http_thread = threading.Thread(target=http.run, name="panel-http", daemon=True)
    http_thread.start()
    if open_now and not tray:      # console run, no window to show: the karaoke site in the browser
        webbrowser.open(settings.public_base("localhost"))

    def quit_all() -> None:
        if ctl.supervisor:
            ctl.supervisor.stop()
            ctl.supervisor.shutdown()
        http.should_exit = True

    if tray:
        from .qtui import run_gui

        run_gui(quit_all, show=open_now)     # returns after "Выход"
    else:
        try:
            while http_thread.is_alive():
                http_thread.join(1.0)
        except KeyboardInterrupt:
            pass
        # without a tray this is a console/service run: leave the server running (a restart adopts it)
        if ctl.supervisor:
            ctl.supervisor.shutdown()
        http.should_exit = True
    http_thread.join(5)
    return 0


def launch(port: int | None = None) -> int:
    """The «Cat RaOke» shortcut: running → open the panel; not running → start it via the scheduled task (crash
    protection) or, without the task, right here; then open the panel. Installed (no task) this process stays as the
    tray app's guard (guard())."""
    settings = load_settings()
    set_language(settings)            # the panel window is looked for by its title, in this language
    port = port or int(settings.control.get("port", 8090))
    if port_busy(port):
        open_panel(port)
        return 0
    if paths.INSTALLED:
        return guard(open_now=True)
    if start_task():
        for _i in range(150):
            if port_busy(port):
                time.sleep(0.5)
                open_panel(port)
                return 0
            time.sleep(0.1)
    return run(port, open_now=True)


def background(port: int | None = None) -> int:
    """`karaoke start`: karaoke in the background, no window — what the installed program runs at sign-in (the Store
    package's startup task). Already running → nothing to do."""
    port = port or int(load_settings().control.get("port", 8090))
    return 0 if port_busy(port) else guard()


def guard(open_now: bool = False) -> int:
    """Installed, what serve_hidden.ps1 does for a source install: keep the tray app running — start it as a child and
    again 5 s after it crashes. «Выход» in its menu (exit code 0) or «already running» ends this too."""
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    log = load_settings().work_dir / "serve.log"
    while True:
        rc = subprocess.call([sys.executable, "-m", "karaoke", "control", *(["--open"] if open_now else [])],
                             cwd=str(ROOT), creationflags=flags)
        if rc == 0:
            return 0
        try:
            with log.open("a", encoding="utf-8") as f:
                f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] karaoke tray app exited with code {rc}; "
                        "restarting in 5 s\n")
        except OSError:
            pass
        open_now = False
        time.sleep(5)
