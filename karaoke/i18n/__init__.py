"""Interface languages: language packs and the current language.

The source language is Russian: interface text is written in Russian where it is used and wrapped in a call that looks
it up in the pack of the current language:
  Python, Jinja, JS   _("Библиотека"), _("Найдено: {n}", n=5) — in JS _("Найдено: {n}", {n: 5})
  Jinja, text + HTML  _h("Нажмите <b>Пересчёт</b>") — the text is trusted markup, its {values} are escaped
  plural forms        plural(n, "песня", "песни", "песен") — in Jinja {{ n|plural("песня", "песни", "песен") }}
  shown later         N_("готово") only marks text for the pack check (labels in a dict); _(label) translates it
A pack is the folder locales/<code>/: meta.json {"name": "English", "plural": "en", "date": "%b %d, %Y"} and any
number of other *.json files {"Библиотека": "Library", "песня|песни|песен": "song|songs", …}. Text a pack lacks (or
leaves "") is shown in Russian. Another language: copy locales/en to locales/<code>, translate the values, edit
meta.json; `python -m karaoke.i18n` lists what is missing or left in the code untranslated.

Which language a page is in: the device's choice (cookie "lang", set from the "Aa" panel), else the server's default
(settings → ui.language), else — "auto" — the browser's Accept-Language; a browser that asks only for languages
without a pack gets English, a request with no Accept-Language at all (scripts, tests) the source language.
"""
from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from contextvars import ContextVar
from dataclasses import dataclass, field
from http.cookies import SimpleCookie
from pathlib import Path

from markupsafe import Markup, escape

HERE = Path(__file__).parent
LOCALES = HERE / "locales"
SOURCE = "ru"    # the language the interface text is written in
FALLBACK = "en"  # for a browser that asks only for languages without a pack
COOKIE = "lang"

# index of the plural form for n; a pack names its rule in meta.json "plural"
PLURAL_RULES: dict[str, Callable[[int], int]] = {
    "ru": lambda n: 0 if n % 10 == 1 and n % 100 != 11 else 1 if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else 2,
    "pl": lambda n: 0 if n == 1 else 1 if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else 2,
    "en": lambda n: 0 if n == 1 else 1,  # also de, es, it, pt, nl, sv…
    "fr": lambda n: 0 if n in (0, 1) else 1,
    "none": lambda n: 0,  # ja, zh, ko
}


@dataclass
class Pack:
    code: str
    name: str                 # in its own language: "English", "Русский"
    plural: str = "en"
    date: str = "%d.%m.%Y"
    thousands: str = ","      # 7,450 — Russian: a space
    strings: dict[str, str] = field(default_factory=dict)


_cache: dict = {"checked": 0.0, "stamp": None, "packs": {}}


def _stamp() -> tuple:
    return tuple(sorted((str(p), p.stat().st_mtime_ns) for p in LOCALES.glob("*/*.json")))


def _load() -> dict[str, Pack]:
    out: dict[str, Pack] = {}
    for d in sorted(p for p in LOCALES.iterdir() if p.is_dir()):
        meta_file = d / "meta.json"
        if not meta_file.is_file():
            continue
        meta = json.loads(meta_file.read_text("utf-8"))
        strings: dict[str, str] = {}
        for f in sorted(d.glob("*.json")):
            if f.name != "meta.json":
                strings.update({k: v for k, v in json.loads(f.read_text("utf-8")).items() if v})
        out[d.name] = Pack(d.name, meta.get("name", d.name), meta.get("plural", "en"), meta.get("date", "%d.%m.%Y"),
                           meta.get("thousands", ","), strings)
    out.setdefault(SOURCE, Pack(SOURCE, "Русский", "ru", thousands=" "))
    return out


def packs() -> dict[str, Pack]:
    """Installed packs by code. An edited pack file is picked up within 2 s, without a restart."""
    now = time.monotonic()
    if now - _cache["checked"] > 2 or not _cache["packs"]:
        _cache["checked"] = now
        stamp = _stamp()
        if stamp != _cache["stamp"]:
            _cache["packs"], _cache["stamp"] = _load(), stamp
    return _cache["packs"]


def version() -> str:
    """Changes when any pack or the browser runtime changes (cache-busting for the JS dictionary)."""
    import hashlib

    packs()
    key = repr((_cache["stamp"], (HERE / "i18n.js").stat().st_mtime_ns))
    return hashlib.md5(key.encode()).hexdigest()[:10]


# --- the current language ---------------------------------------------------------------------------------------

_server_default: Callable[[], str] = lambda: "auto"  # noqa: E731
_process_lang = SOURCE
# per request: {"cookie": …, "accept": …} until resolved, then {"code": …}
_request: ContextVar[dict | None] = ContextVar("i18n_request", default=None)


def configure(default: Callable[[], str]) -> None:
    """The server's default language ("auto" or a pack code), asked for when a device has not chosen one."""
    global _server_default
    _server_default = default


def set_process_lang(code: str) -> None:
    """The language outside web requests (the tray app; worker threads)."""
    global _process_lang
    _process_lang = code if code in packs() else SOURCE


def negotiate(accept: str | None) -> str:
    """Best pack for an Accept-Language header ("ru-RU,ru;q=0.9,en;q=0.8")."""
    if not accept:
        return SOURCE
    avail = packs()
    tags = []
    for i, part in enumerate(accept.split(",")):
        tag, _sep, params = part.strip().partition(";")
        q = 1.0
        m = re.search(r"q=([0-9.]+)", params)
        if m:
            try:
                q = float(m.group(1))
            except ValueError:
                q = 0.0
        if tag and q > 0:
            tags.append((-q, i, tag.strip().lower()))
    for _q, _i, tag in sorted(tags):
        base = tag.split("-")[0]
        if base in avail:
            return base
    return FALLBACK if FALLBACK in avail else SOURCE


def pick(cookie: str | None = None, accept: str | None = None, default: str | None = None) -> str:
    """The language for a device: its own choice, else the server default, else its browser's."""
    avail = packs()
    if cookie in avail:
        return cookie
    default = _server_default() if default is None else default
    if default in avail:
        return default
    return negotiate(accept)


def lang() -> str:
    req = _request.get()
    if req is None:
        return _process_lang
    if "code" not in req:
        req["code"] = pick(req.get("cookie"), req.get("accept"))
    return req["code"]


def system_lang() -> str:
    """The pack for this computer's interface language (Windows display language), else English."""
    tag = ""
    try:
        import ctypes
        import locale

        tag = locale.windows_locale.get(ctypes.windll.kernel32.GetUserDefaultUILanguage(), "")
    except Exception:  # noqa: BLE001 — not Windows
        import locale

        tag = locale.getlocale()[0] or ""
    base = tag.split("_")[0].lower()
    avail = packs()
    return base if base in avail else (FALLBACK if FALLBACK in avail else SOURCE)


class LanguageMiddleware:
    """ASGI: remembers the request's cookie and Accept-Language; the language is worked out on the first _()."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] not in ("http", "websocket"):
            return await self.app(scope, receive, send)
        cookie = accept = None
        for k, v in scope.get("headers") or ():
            if k == b"cookie":
                c = SimpleCookie()
                try:
                    c.load(v.decode("latin-1"))
                except Exception:  # noqa: BLE001 — a malformed cookie header
                    continue
                if COOKIE in c:
                    cookie = c[COOKIE].value
            elif k == b"accept-language":
                accept = v.decode("latin-1")
        token = _request.set({"cookie": cookie, "accept": accept})
        try:
            await self.app(scope, receive, send)
        finally:
            _request.reset(token)


# --- translating ----------------------------------------------------------------------------------------------------

_PH = re.compile(r"\{(\w+)\}")


def _fmt(s: str, kw: dict) -> str:
    return _PH.sub(lambda m: str(kw[m.group(1)]) if m.group(1) in kw else m.group(0), s) if kw else s


def _lookup(text: str) -> str:
    code = lang()
    if code == SOURCE:
        return text
    p = packs().get(code)
    return p.strings.get(text, text) if p else text


def _(text: str, **kw) -> str:
    """Text in the current language; {name} placeholders filled from kw."""
    return _fmt(_lookup(text), kw)


def _h(text: str, **kw) -> Markup:
    """Like _() for text with HTML markup: the text (ours, from the code and packs) is trusted, kw values are escaped."""
    return Markup(_fmt(_lookup(text), {k: escape(v) for k, v in kw.items()}))


def N_(text: str) -> str:
    """Marks text translated later, where it is shown (_() on a label from a dict)."""
    return text


def plural(n, one: str, few: str, many: str) -> str:
    """The form of a word for n: Russian one/few/many (1 песня, 2 песни, 5 песен); a pack gives its language's forms
    as "песня|песни|песен" → "song|songs"."""
    try:
        n = abs(int(n or 0))
    except (TypeError, ValueError):
        n = 0
    code = lang()
    if code != SOURCE:
        p = packs().get(code)
        tr = p.strings.get(f"{one}|{few}|{many}") if p else None
        if tr:
            forms = tr.split("|")
            return forms[min(PLURAL_RULES.get(p.plural, PLURAL_RULES["en"])(n), len(forms) - 1)]
    return (one, few, many)[PLURAL_RULES["ru"](n)]


def number(n) -> str:
    """A whole number with the language's thousands separator: 7 450 / 7,450."""
    p = packs().get(lang())
    try:
        return f"{int(n or 0):,}".replace(",", p.thousands if p else ",")
    except (TypeError, ValueError):
        return str(n)


def date_format() -> str:
    p = packs().get(lang())
    return p.date if p else "%d.%m.%Y"


def js_dictionary(code: str) -> str:
    """window.I18N for the browser: the pack's strings, plural rule and the list of languages, + the runtime."""
    avail = packs()
    p = avail.get(code) or avail[SOURCE]
    data = {"lang": p.code, "plural": p.plural, "s": p.strings if p.code != SOURCE else {},
            "langs": [[c, x.name] for c, x in avail.items()]}
    return "window.I18N = " + json.dumps(data, ensure_ascii=False) + ";\n" + (HERE / "i18n.js").read_text("utf-8")
