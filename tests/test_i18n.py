"""Interface languages (karaoke/i18n): picking the language, plural forms, pages and scripts in the pack's language,
and every pack complete against the code."""
import re
from pathlib import Path

import pytest

from karaoke import i18n
from karaoke.db import Database


@pytest.fixture
def client(tmp_path: Path, monkeypatch):
    from fastapi.testclient import TestClient

    from karaoke.web import app as web

    db = Database(tmp_path / "k.db")
    monkeypatch.setattr(web.state, "db", db, raising=False)
    monkeypatch.setattr(web, "_server_language", lambda: "auto")
    i18n.configure(lambda: web._server_language())
    folder = tmp_path / "songs" / "Dido - White Flag"
    folder.mkdir(parents=True)
    db.upsert_song(artist="Dido", title="White Flag", folder=str(folder), base="Dido - White Flag")
    return TestClient(web.app)


def page_lang(html: str) -> str:
    return re.search(r'<html lang="(\w+)"', html).group(1)


def test_negotiate_accept_language():
    assert i18n.negotiate(None) == "ru"                                    # scripts, tests: the source language
    assert i18n.negotiate("ru-RU,ru;q=0.9,en-US;q=0.8") == "ru"
    assert i18n.negotiate("en-GB,en;q=0.9") == "en"
    assert i18n.negotiate("de-DE,de;q=0.9,en;q=0.5,ru;q=0.7") == "ru"        # by q, not by order
    assert i18n.negotiate("de-DE,fr;q=0.8") == "en"                        # no pack → English
    assert i18n.pick(cookie="en", accept="ru") == "en"                     # the device's choice first
    assert i18n.pick(cookie=None, accept="en", default="ru") == "ru"       # then the server's default
    assert i18n.pick(cookie="xx", accept="en", default="auto") == "en"     # then the browser


def test_plural_forms_per_language():
    token = i18n._request.set({"code": "ru"})
    try:
        assert [i18n.plural(n, "песня", "песни", "песен") for n in (1, 2, 5, 11, 21, 112)] == \
            ["песня", "песни", "песен", "песен", "песня", "песен"]
        i18n._request.set({"code": "en"})
        assert [i18n.plural(n, "день", "дня", "дней") for n in (1, 2, 5, 21)] == ["day", "days", "days", "days"]
        assert i18n._("{n} нед. назад", n=3) == "3 wk ago"
        assert str(i18n._h("Найдено: {x}", x="<b>")) == "Найдено: &lt;b&gt;"  # not in a pack: Russian, value escaped
    finally:
        i18n._request.reset(token)


def test_page_language_from_browser_cookie_and_switch(client):
    assert page_lang(client.get("/settings").text) == "ru"
    en = client.get("/settings", headers={"Accept-Language": "en-US,en;q=0.9"}).text
    assert page_lang(en) == "en" and "Default interface language" in en and "Язык интерфейса" not in en
    assert page_lang(client.get("/settings", headers={"Accept-Language": "ru,en;q=0.5"}).text) == "ru"
    r = client.get("/lang/en?next=/jobs", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/jobs" and "lang=en" in r.headers["set-cookie"]
    assert client.get("/lang/en?next=//evil.example", follow_redirects=False).headers["location"] == "/"
    client.cookies.set("lang", "en")
    assert page_lang(client.get("/settings", headers={"Accept-Language": "ru"}).text) == "en"


def test_settings_name_the_developer(client):
    ru = client.get("/settings").text
    assert "Разработка и маркетинг: <b>Zen Republic Digital Agency</b>" in ru
    assert 'href="https://zenrepublic.agency"' in ru and 'href="mailto:info@zenrepublic.es"' in ru
    en = client.get("/settings", headers={"Accept-Language": "en"}).text
    assert "Development and marketing: <b>Zen Republic Digital Agency</b>" in en and ">About<" in en


def test_scripts_get_the_pack(client):
    html = client.get("/settings", headers={"Accept-Language": "en"}).text
    src = re.search(r'<script src="(/i18n/en\.js\?v=\w+)"', html).group(1)
    js = client.get(src)
    assert js.status_code == 200 and "javascript" in js.headers["content-type"]
    assert '"lang": "en"' in js.text and "window._ = function" in js.text and '"Тема": "Theme"' in js.text
    assert "immutable" in js.headers["cache-control"]
    assert client.get("/i18n/xx.js").status_code == 404


def test_server_default_language_is_saved(client, monkeypatch, tmp_path):
    from karaoke import config
    from karaoke.web import app as web

    monkeypatch.setattr(config, "SETTINGS_FILE", tmp_path / "settings.toml")
    r = client.post("/settings", data={"ui_language": "en"}, follow_redirects=False)
    assert r.status_code == 303
    assert config.load_settings().ui["language"] == "en"
    client.post("/settings", data={"ui_language": "klingon"})
    assert config.load_settings().ui["language"] == "auto"
    assert web  # the app module is the one the client serves


def test_every_pack_has_all_the_text_and_nothing_is_left_unwrapped():
    from karaoke.i18n.check import check

    problems: list[str] = []
    check(out=problems.append)
    real = [p for p in problems if "nothing uses" not in p]
    assert not real, f"{len(real)} problems (python -m karaoke.i18n):\n" + "\n".join(real[:40])


def test_phone_app_text_is_in_resources_for_both_languages():
    """Android: English in values/ (any phone language without its own), Russian in values-ru/ — the same strings with
    the same placeholders, and no text written into the code or the layout."""
    import xml.etree.ElementTree as ET

    main = Path(__file__).resolve().parents[1] / "android" / "app" / "src" / "main"

    def strings(folder: str) -> dict[str, str]:  # string-arrays as their items joined; untranslatable ones left out
        root = ET.parse(main / "res" / folder / "strings.xml").getroot()
        return {e.get("name"): " ".join(e.itertext()).strip() for e in root if e.get("translatable") != "false"}

    en, ru = strings("values"), strings("values-ru")
    assert set(en) - {"app_name"} == set(ru)
    for k in ru:
        assert re.findall(r"%\d\$[sd]", en[k]) == re.findall(r"%\d\$[sd]", ru[k]), k
        assert not re.search("[А-Яа-яЁё]", en[k]) and re.search("[А-Яа-яЁё]", ru[k]), k
    code = [*sorted((main / "res" / "layout").glob("*.xml")), *sorted((main / "java").rglob("*.kt"))]
    for f in code:
        for i, line in enumerate(f.read_text("utf-8").splitlines(), 1):
            text = re.sub(r"//.*|/\*.*?\*/|^\s*\*.*|<!--.*?-->", "", line)
            assert not re.search("[А-Яа-яЁё]", text), f"{f.name}:{i}: {line.strip()}"
