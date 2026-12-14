"""Cat RaOke: the brand's images exist and every surface uses them (site, tray app, phone app)."""
import json
import re
from pathlib import Path

import pytest
from PIL import Image

from karaoke.db import Database

ROOT = Path(__file__).resolve().parents[1]
BRAND = ROOT / "karaoke" / "web" / "static" / "brand"
RES = ROOT / "android" / "app" / "src" / "main" / "res"


@pytest.fixture
def client(tmp_path: Path, monkeypatch):
    from fastapi.testclient import TestClient

    from karaoke.web import app as web

    db = Database(tmp_path / "k.db")
    monkeypatch.setattr(web.state, "db", db, raising=False)
    folder = tmp_path / "songs" / "Savage - Only You"
    folder.mkdir(parents=True)
    sid = db.upsert_song(artist="Savage", title="Only You", folder=str(folder), base="Savage - Only You")
    return TestClient(web.app), sid


def test_brand_files():
    for s in (64, 128, 192, 512):
        im = Image.open(BRAND / f"icon-{s}.png")
        assert im.size == (s, s) and im.mode == "RGBA" and im.getpixel((0, 0))[3] == 0   # transparent corner
    assert Image.open(BRAND / "apple-touch-icon.png").mode == "RGB"                     # iOS wants no alpha
    assert {i["sizes"] for i in json.loads((BRAND / "site.webmanifest").read_text("utf-8"))["icons"]} == {"192x192", "512x512"}
    ico = Image.open(ROOT / "karaoke" / "control" / "static" / "karaoke.ico")
    assert (256, 256) in ico.info["sizes"] and (16, 16) in ico.info["sizes"]


def test_site_pages_use_the_brand(client):
    c, sid = client
    r = c.get("/favicon.ico")
    assert r.status_code == 200 and r.headers["content-type"] == "image/x-icon" and r.content[:4] == b"\0\0\1\0"
    lib = c.get("/").text
    assert "<title>Cat RaOke</title>" in lib or "— Cat RaOke</title>" in lib
    assert re.search(r'<a class="brand" href="/"[^>]*><img src="/static/brand/icon-128\.png\?v=\d+"', lib)
    for url in ("/", "/party", "/app", f"/play/{sid}", "/settings"):
        html = c.get(url).text
        assert 'href="/static/brand/favicon.ico?v=' in html and 'rel="manifest"' in html, url
        assert "Караоке</title>" not in html and "Караоке-микрофон" not in html, url
    assert "brand/logo-640.png" in c.get("/party").text and "brand/logo-640.png" in c.get("/app").text


def test_tray_icon_is_the_cat():
    from karaoke.control import tray as T

    assert T.APP == "Cat RaOke"
    plain, dotted = T.make_icon(None, 64), T.make_icon("running", 64)
    cat = Image.open(T.CAT_FILE).convert("RGBA").resize((64, 64), Image.LANCZOS)
    assert plain.tobytes() == cat.tobytes()                     # no dot: exactly the brand cat
    assert dotted.getpixel((52, 52))[:3] == T.DOTS["running"]   # the state dot over it


def test_phone_app_brand():
    strings = (RES / "values" / "strings.xml").read_text("utf-8")
    assert '<string name="app_name">Cat RaOke</string>' in strings
    adaptive = (RES / "drawable-anydpi-v26" / "ic_launcher.xml").read_text("utf-8")
    assert "@drawable/ic_launcher_fg" in adaptive and "@drawable/ic_launcher_mono" in adaptive
    for f in ("ic_launcher.png", "ic_launcher_fg.png", "ic_launcher_mono.png"):
        assert (RES / "drawable-xxxhdpi" / f).is_file(), f
    assert not (RES / "drawable" / "ic_launcher.xml").exists()     # the old microphone vector is gone
    assert Image.open(RES / "drawable-xxxhdpi" / "ic_launcher_fg.png").size == (432, 432)   # 108 dp at xxxhdpi
