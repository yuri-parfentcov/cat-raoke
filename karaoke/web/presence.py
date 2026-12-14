"""Who is connected right now. An ASGI middleware remembers the last request of every client IP; pages send a
heartbeat (static/hb.js) every 25 s, so a phone sitting on the guest page or the TV playing a song stays "online".
The control panel reads the list from GET /api/clients (only from this computer)."""
from __future__ import annotations

import re
import threading
import time

from ..i18n import N_, _

ONLINE_S = 90            # a device counts as online this long after its last request / heartbeat
FORGET_S = 24 * 3600     # drop devices not seen for a day
LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost"}
_SKIP = ("/static/", "/health", "/api/clients", "/favicon")

# translated where shown (page_label)
PAGES = {"/": N_("Библиотека"), "/party": N_("Гости: выбор песни"), "/queue": N_("Очередь"),
         "/add": N_("Добавление песен"), "/jobs": N_("Задачи"), "/settings": N_("Настройки"),
         "/playlists": N_("Плейлисты"), "/favorites": N_("Любимые исполнители"), "/warmup": N_("Распевка")}


class Presence:
    def __init__(self) -> None:
        self.clients: dict[str, dict] = {}
        self.lock = threading.Lock()

    def touch(self, ip: str, ua: str = "", page: str | None = None, now: float | None = None) -> None:
        now = time.time() if now is None else now
        with self.lock:
            c = self.clients.get(ip)
            if c is None:
                if len(self.clients) > 300:
                    self._prune(now)
                c = self.clients[ip] = {"ip": ip, "first": now, "requests": 0, "page": "", "ua": ""}
            c["last"] = now
            c["requests"] += 1
            if ua:
                c["ua"] = ua[:300]
            if page:
                c["page"] = page[:300]

    def _prune(self, now: float) -> None:
        for ip in [ip for ip, c in self.clients.items() if now - c["last"] > FORGET_S]:
            del self.clients[ip]

    def snapshot(self, now: float | None = None) -> list[dict]:
        now = time.time() if now is None else now
        with self.lock:
            self._prune(now)
            return sorted((dict(c) for c in self.clients.values()), key=lambda c: -c["last"])


PRESENCE = Presence()


class PresenceMiddleware:
    """Pure ASGI (no BaseHTTPMiddleware: it would buffer the streamed audio responses)."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            path = scope.get("path", "")
            if not path.startswith(_SKIP):
                headers = dict(scope.get("headers") or [])
                ip = (scope.get("client") or ("?", 0))[0]
                page = None
                # a page the person is looking at (not htmx fragments, JSON or audio)
                if (scope.get("method") == "GET" and b"text/html" in headers.get(b"accept", b"")
                        and b"hx-request" not in headers):
                    page = path
                PRESENCE.touch(ip, headers.get(b"user-agent", b"").decode("latin-1"), page)
        await self.app(scope, receive, send)


def device_label(ua: str) -> tuple[str, str]:
    """User-Agent → (icon, 'Android · Chrome')."""
    u = ua.lower()
    if not u:
        return "❔", _("неизвестно")
    if u.startswith(("curl", "python", "httpx", "wget")):
        return "⚙", u.split("/")[0]
    icon = "💻"
    if "iphone" in u:
        os_, icon = "iPhone", "📱"
    elif "ipad" in u:
        os_, icon = "iPad", "📱"
    elif any(k in u for k in ("smart-tv", "smarttv", "tizen", "webos", "bravia", "android tv", "googletv")):
        os_, icon = _("Телевизор"), "📺"
    elif "android" in u:
        os_, icon = (_("Android-телефон") if "mobile" in u else _("Android-планшет")), "📱"
    elif "windows" in u:
        os_ = "Windows"
    elif "mac os x" in u or "macintosh" in u:
        os_ = "Mac"
    elif "linux" in u:
        os_ = "Linux"
    else:
        os_ = _("устройство")
    for key, name in (("yabrowser", _("Яндекс Браузер")), ("edg/", "Edge"), ("opr/", "Opera"), ("samsungbrowser", "Samsung Internet"),
                      ("miuibrowser", "MIUI"), ("firefox", "Firefox"), ("fxios", "Firefox"), ("crios", "Chrome"),
                      ("chrome", "Chrome"), ("safari", "Safari")):
        if key in u:
            return icon, f"{os_} · {name}"
    return icon, os_


_SONG_PAGE = re.compile(r"^/(play|songs)/(\d+)")


def page_label(path: str, titles: dict[int, str]) -> tuple[str, bool]:
    """Path → (human label, is singing). `titles` maps song id → 'Artist — Title'."""
    if not path:
        return "", False
    m = _SONG_PAGE.match(path)
    if m:
        title = titles.get(int(m.group(2)), _("песня #{n}", n=m.group(2)))
        return (_("поёт: {title}", title=title), True) if m.group(1) == "play" else (_("песня: {title}", title=title), False)
    base = "/" + path.strip("/").split("/")[0] if path != "/" else "/"
    return (_(PAGES[base]) if base in PAGES else path), False


def song_ids(clients: list[dict]) -> set[int]:
    return {int(m.group(2)) for c in clients if (m := _SONG_PAGE.match(c.get("page") or ""))}
