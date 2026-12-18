"""PIN for managing the karaoke. Guests on the Wi-Fi choose and sing songs; everything else — the library, adding and
deleting songs, the editor, settings — asks for the PIN once per device (a cookie for a year). Off while no PIN is set
(Settings → PIN; settings.toml [server] pin_hash).

- This computer itself at http://localhost or http://127.0.0.1 needs no PIN: the tray app asks the server from there,
  and a forgotten PIN can be changed or removed there.
- With or without a PIN, a request that changes something must come from a page of the karaoke itself (its Origin is
  the address it was sent to): another site open in a browser on the same network cannot send the karaoke a form.
- A new PIN signs every device out (the cookie is a signature of the PIN's hash). Five wrong PINs from one address:
  it waits 30 s, then twice as long after each further miss (up to 15 min).
"""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import time
from http.cookies import SimpleCookie
from urllib.parse import quote, urlsplit

from fastapi import APIRouter, Form, Request
from fastapi.responses import JSONResponse, PlainTextResponse, RedirectResponse

from .. import config
from ..i18n import _

router = APIRouter()

COOKIE = "karaoke_pin"
COOKIE_AGE = 365 * 24 * 3600
PIN_RE = re.compile(r"\d{4,8}")
FREE_TRIES = 5
WAIT_S, WAIT_MAX_S = 30.0, 900.0

# what guests do without the PIN: (method, path); "WS" — a websocket
GUEST = [(m, re.compile(p)) for m, p in [
    ("GET", r"/party|/party/queue|/party/vote"),                               # choose a song, the queue, react,
    ("POST", r"/party/queue|/party/react|/party/vote"),                        # rate the song just sung
    ("GET", r"/play/\d+|/play/nav"), ("POST", r"/play/\d+/start|/plays/\d+"),  # sing in the browser
    ("GET", r"/songs/\d+/notes\.json"), ("POST", r"/songs/\d+/scores"),
    ("GET", r"/media/\d+/\w+|/cover/\d+|/playlists/\d+/next"),
    ("GET", r"/app|/app/karaoke-mic\.apk|/api/live|/api/live/join"),         # the phone app
    ("WS", r"/ws/phone|/ws/stage"),
    ("GET", r"/warmup"), ("POST", r"/warmup/log|/warmup/profile"),           # the warm-up
    ("GET", r"/race|/hunt|/planets|/turkeys"),                                  # the games
    ("POST", r"/api/hb"),
    ("GET", r"/health|/favicon\.ico|/i18n/[\w-]+\.js|/lang/[\w-]+|/static/.+"),
    ("GET", r"/pin"), ("POST", r"/pin|/pin/forget"),
]]
SAFE = {"GET", "HEAD", "OPTIONS"}
LOOPBACK_IPS = {"127.0.0.1", "::1", "::ffff:127.0.0.1"}
LOOPBACK_NAMES = {"127.0.0.1", "localhost", "::1"}


# --- the PIN and the device's cookie --------------------------------------------------------------------------------

_cache: tuple[float, str] | None = None


def current_hash() -> str:
    """The PIN's hash from settings.toml ("" — no PIN), read again when the file changes."""
    global _cache
    try:
        mtime = config.SETTINGS_FILE.stat().st_mtime
    except OSError:
        mtime = 0.0
    if _cache is None or _cache[0] != mtime:
        _cache = (mtime, str(config.load_settings().server.get("pin_hash") or ""))
    return _cache[1]


def hash_pin(pin: str) -> str:
    salt = secrets.token_bytes(16)
    h = hashlib.scrypt(pin.encode(), salt=salt, n=2 ** 14, r=8, p=1, dklen=32)
    return f"scrypt${salt.hex()}${h.hex()}"


def pin_matches(pin: str, stored: str) -> bool:
    try:
        kind, salt, want = stored.split("$")
        if kind != "scrypt":
            return False
        got = hashlib.scrypt(pin.encode(), salt=bytes.fromhex(salt), n=2 ** 14, r=8, p=1, dklen=32)
    except ValueError:
        return False
    return hmac.compare_digest(got.hex(), want)


_key: bytes | None = None


def key() -> bytes:
    """The server's secret for signing cookies: data/pin.key, made on first use."""
    global _key
    if _key is None:
        path = config.load_settings().db_path.parent / "pin.key"
        try:
            _key = bytes.fromhex(path.read_text(encoding="ascii").strip())
        except (OSError, ValueError):
            _key = secrets.token_bytes(32)
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(_key.hex(), encoding="ascii")
    return _key


def token(stored: str) -> str:
    return hmac.new(key(), stored.encode(), hashlib.sha256).hexdigest()


def remember_device(response, stored: str) -> None:
    response.set_cookie(COOKIE, token(stored), max_age=COOKIE_AGE, httponly=True, samesite="lax")


# --- who may do what --------------------------------------------------------------------------------------------------

def _host_name(host: str) -> str:
    try:
        return (urlsplit("//" + host).hostname or "").lower()
    except ValueError:
        return ""


def this_computer(client_ip: str, host: str) -> bool:
    """Asked from the server computer itself, at its loopback address (a DNS-rebinding page has another Host)."""
    return client_ip in LOOPBACK_IPS and _host_name(host) in LOOPBACK_NAMES


def same_origin(origin: str, host: str) -> bool:
    try:
        o = urlsplit(origin)
        if o.scheme not in ("http", "https") or not o.hostname:
            return False
        default = 443 if o.scheme == "https" else 80
        h = urlsplit("//" + host)
        return (o.hostname.lower(), o.port or default) == ((h.hostname or "").lower(), h.port or default)
    except ValueError:
        return False


def guest_ok(method: str, path: str) -> bool:
    method = "GET" if method == "HEAD" else method
    if any(m == method and p.fullmatch(path) for m, p in GUEST):
        return True
    if method == "GET":  # short paths guests type on a phone (/p, /гости → /party)
        from .app import ALIASES

        return ALIASES.get(path.rstrip("/").lower()) == "/party"
    return False


def can_manage(request: Request) -> bool:
    """For templates: show the host's buttons (edit, delete, 🚩) — not to a guest."""
    return bool(request.scope.get("karaoke_manage", True))


class PinMiddleware:
    """ASGI: the Origin check and the PIN, before any route (websockets included)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        headers: dict[str, str] = {}
        for k, v in scope.get("headers") or ():
            name = k.decode("latin-1").lower()
            headers[name] = (headers[name] + "; " if name in headers else "") + v.decode("latin-1")
        host = headers.get("host", "")
        ws = scope["type"] == "websocket"
        method = "WS" if ws else scope["method"].upper()
        origin = headers.get("origin")
        if origin and method not in SAFE and not same_origin(origin, host):
            if ws:
                return await send({"type": "websocket.close", "code": 1008})
            return await PlainTextResponse(_("Запрос пришёл не со страницы караоке — отклонён."),
                                           status_code=403)(scope, receive, send)
        stored = current_hash()
        manage = (not stored or this_computer((scope.get("client") or ("",))[0], host)
                  or _cookie_ok(headers.get("cookie"), stored))
        scope["karaoke_manage"] = manage
        if manage or guest_ok(method, scope["path"]):
            return await self.app(scope, receive, send)
        if ws:
            return await send({"type": "websocket.close", "code": 1008})
        if headers.get("hx-request") == "true":     # htmx: the whole page goes to the PIN, then back here
            back = urlsplit(headers.get("hx-current-url", "")).path or "/"
            resp = PlainTextResponse(_("Нужен PIN"), status_code=401, headers={"HX-Redirect": _pin_url(back)})
        elif method == "GET" and "text/html" in headers.get("accept", ""):
            qs = scope.get("query_string", b"").decode("latin-1")
            resp = RedirectResponse(_pin_url(scope["path"] + ("?" + qs if qs else "")), status_code=303)
        else:
            resp = JSONResponse({"error": _("Нужен PIN — введите его на странице караоке."), "pin": True},
                                status_code=401)
        return await resp(scope, receive, send)


def _cookie_ok(header: str | None, stored: str) -> bool:
    if not header:
        return False
    c = SimpleCookie()
    try:
        c.load(header)
    except Exception:  # noqa: BLE001 — a malformed cookie header
        return False
    return COOKIE in c and hmac.compare_digest(c[COOKIE].value, token(stored))


def _pin_url(next_path: str) -> str:
    return "/pin?next=" + quote(next_path, safe="/")


def _safe_next(nxt: str) -> str:
    """Only a path of this site (not //evil.example or http://…)."""
    return nxt if nxt.startswith("/") and not nxt.startswith("//") and "\\" not in nxt else "/"


# --- tries ------------------------------------------------------------------------------------------------------------

_misses: dict[str, tuple[int, float]] = {}   # client IP → (wrong PINs in a row, may try again at)


def wait_left(ip: str) -> int:
    until = _misses.get(ip, (0, 0.0))[1]
    return max(0, round(until - time.monotonic()))


def _missed(ip: str) -> None:
    n, _until = _misses.get(ip, (0, 0.0))
    n += 1
    until = time.monotonic() + (min(WAIT_MAX_S, WAIT_S * 2 ** (n - FREE_TRIES)) if n >= FREE_TRIES else 0.0)
    _misses[ip] = (n, until)


# --- pages ------------------------------------------------------------------------------------------------------------

def _render(request: Request, **ctx):
    from .app import render

    return render(request, "pin.html", **ctx)


@router.get("/pin")
def pin_page(request: Request, next: str = "/"):
    if not current_hash():
        return RedirectResponse(_safe_next(next), status_code=303)
    return _render(request, next=_safe_next(next), err="", wait=wait_left(_ip(request)))


@router.post("/pin")
def pin_enter(request: Request, pin: str = Form(""), next: str = Form("/")):
    stored, ip, nxt = current_hash(), _ip(request), _safe_next(next)
    if not stored:
        return RedirectResponse(nxt, status_code=303)
    wait = wait_left(ip)
    if wait:
        return _render(request, next=nxt, err="", wait=wait)
    if not pin_matches(pin.strip(), stored):
        _missed(ip)
        return _render(request, next=nxt, err=_("Неверный PIN."), wait=wait_left(ip))
    _misses.pop(ip, None)
    resp = RedirectResponse(nxt, status_code=303)
    remember_device(resp, stored)
    return resp


@router.post("/pin/forget")
def pin_forget():
    """«Выйти» on this device: the next host page asks for the PIN again."""
    resp = RedirectResponse("/party", status_code=303)
    resp.delete_cookie(COOKIE)
    return resp


@router.post("/settings/pin")
def pin_set(request: Request, pin: str = Form(""), pin2: str = Form(""), remove: str = Form("")):
    s = config.load_settings()
    if remove:
        s.raw["server"].pop("pin_hash", None)
        s.save()
        return RedirectResponse("/settings?pin=off#pin", status_code=303)
    pin, pin2 = pin.strip(), pin2.strip()
    if not PIN_RE.fullmatch(pin):
        return RedirectResponse("/settings?pin_err=" + quote(_("PIN — от 4 до 8 цифр.")) + "#pin", status_code=303)
    if pin != pin2:
        return RedirectResponse("/settings?pin_err=" + quote(_("PIN и повтор не совпадают.")) + "#pin",
                                status_code=303)
    stored = hash_pin(pin)
    s.raw["server"]["pin_hash"] = stored
    s.save()
    resp = RedirectResponse("/settings?pin=on#pin", status_code=303)
    remember_device(resp, stored)          # this device stays in; every other one signs in with the new PIN
    return resp


def _ip(request: Request) -> str:
    return request.client.host if request.client else "?"
