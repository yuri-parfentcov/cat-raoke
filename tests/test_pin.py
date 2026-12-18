"""The PIN for managing (karaoke/web/pin.py): guests choose and sing, the rest asks for the PIN once per device;
requests that change something must come from the karaoke's own pages."""
from pathlib import Path

import pytest
from starlette.websockets import WebSocketDisconnect

from karaoke import config
from karaoke.db import Database
from karaoke.web import pin

HTML = {"accept": "text/html"}


@pytest.fixture
def site(tmp_path: Path, monkeypatch):
    from fastapi.testclient import TestClient

    from karaoke.web import app as web

    settings = tmp_path / "settings.toml"
    settings.write_text(f'[paths]\ndb = "{(tmp_path / "k.db").as_posix()}"\n', encoding="utf-8")
    monkeypatch.setattr(config, "SETTINGS_FILE", settings)
    monkeypatch.setattr(pin, "_cache", None)
    db = Database(tmp_path / "k.db")
    monkeypatch.setattr(web.state, "db", db, raising=False)
    folder = tmp_path / "songs" / "Dido - White Flag"
    folder.mkdir(parents=True)
    sid = db.upsert_song(artist="Dido", title="White Flag", folder=str(folder), base="Dido - White Flag")

    def client():
        return TestClient(web.app, follow_redirects=False)

    def set_pin(code: str):
        s = config.load_settings()
        s.raw["server"]["pin_hash"] = pin.hash_pin(code)
        s.save()

    return client, set_pin, sid


def test_no_pin_everything_open(site):
    client, _set, _sid = site
    c = client()
    assert c.get("/", headers=HTML).status_code == 200
    assert c.get("/settings", headers=HTML).status_code == 200
    assert c.get("/pin?next=/jobs", headers=HTML).headers["location"] == "/jobs"   # nothing to enter


def test_guests_sing_host_pages_ask_for_the_pin(site):
    client, set_pin, sid = site
    set_pin("2468")
    c = client()
    for path in ("/party", f"/play/{sid}", "/app", "/warmup", "/p"):
        assert c.get(path, headers=HTML).status_code in (200, 302), path
    r = c.get("/settings?x=1", headers=HTML)
    assert r.status_code == 303 and r.headers["location"] == "/pin?next=/settings%3Fx%3D1"
    page = c.get("/pin?next=/settings", headers=HTML).text
    assert 'action="/pin"' in page and 'data-d="7"' in page and 'href="/party"' in page
    r = c.post(f"/songs/{sid}/flag", data={"on": "1"})                 # a script / fetch: JSON
    assert r.status_code == 401 and r.json()["pin"] is True
    r = c.get("/jobs", headers={"HX-Request": "true", "HX-Current-URL": "http://testserver/jobs?all=1"})
    assert r.status_code == 401 and r.headers["HX-Redirect"] == "/pin?next=/jobs"
    # the player hides the host's buttons from a guest
    play = c.get(f"/play/{sid}", headers=HTML).text
    assert f'href="/songs/{sid}" style="display:none"' in play and 'id="flagbtn" type="button" style="display:none"' in play


def test_right_pin_lets_the_device_in_and_a_new_pin_signs_it_out(site):
    client, set_pin, _sid = site
    set_pin("2468")
    c = client()
    r = c.post("/pin", data={"pin": "1111", "next": "/settings"})
    assert r.status_code == 200 and "Неверный PIN" in r.text and pin.COOKIE not in r.cookies
    r = c.post("/pin", data={"pin": "2468", "next": "/settings"})
    assert r.status_code == 303 and r.headers["location"] == "/settings" and pin.COOKIE in r.cookies
    assert c.get("/settings", headers=HTML).status_code == 200
    assert client().get("/settings", headers=HTML).status_code == 303     # another device: still the PIN
    set_pin("1357")                                                          # a new PIN: everyone signs in again
    assert c.get("/settings", headers=HTML).status_code == 303
    r = c.post("/pin", data={"pin": "2468", "next": "//evil.example/x"})
    assert "Неверный PIN" in r.text
    r = c.post("/pin", data={"pin": "1357", "next": "//evil.example/x"})
    assert r.headers["location"] == "/"                                      # only this site's paths


def test_too_many_wrong_pins_wait(site):
    client, set_pin, _sid = site
    set_pin("2468")
    c = client()
    for _ in range(pin.FREE_TRIES):
        c.post("/pin", data={"pin": "0000"})
    r = c.post("/pin", data={"pin": "2468", "next": "/settings"})
    assert r.status_code == 200 and "подождите" in r.text and pin.COOKIE not in r.cookies


def test_setting_and_removing_the_pin_in_settings(site):
    client, _set, _sid = site
    c = client()
    r = c.post("/settings/pin", data={"pin": "12", "pin2": "12"})
    assert "pin_err=" in r.headers["location"] and not pin.current_hash()
    r = c.post("/settings/pin", data={"pin": "4321", "pin2": "4322"})
    assert "pin_err=" in r.headers["location"] and not pin.current_hash()
    r = c.post("/settings/pin", data={"pin": "4321", "pin2": "4321"})
    assert r.headers["location"] == "/settings?pin=on#pin" and pin.current_hash().startswith("scrypt$")
    assert "4321" not in config.SETTINGS_FILE.read_text(encoding="utf-8")   # only the hash is kept
    assert c.get("/settings", headers=HTML).status_code == 200              # the device that set it stays in
    assert client().get("/settings", headers=HTML).status_code == 303
    assert 'badge ok">задан' in c.get("/settings?pin=on", headers=HTML).text
    r = c.post("/settings/pin", data={"remove": "1"})
    assert r.headers["location"] == "/settings?pin=off#pin" and pin.current_hash() == ""
    assert client().get("/settings", headers=HTML).status_code == 200


def test_requests_from_other_sites_are_refused(site):
    client, _set, sid = site
    c = client()                                                             # even without a PIN
    r = c.post(f"/songs/{sid}/delete", headers={"origin": "http://evil.example"})
    assert r.status_code == 403
    assert c.get("/", headers={**HTML, "origin": "http://evil.example"}).status_code == 200   # reading is fine
    with pytest.raises(WebSocketDisconnect) as e:
        with c.websocket_connect("/ws/stage", headers={"origin": "http://evil.example"}):
            pass
    assert e.value.code == 1008


def test_the_rules():
    assert pin.same_origin("http://karaoke.d", "karaoke.d") and pin.same_origin("http://karaoke.d:8080", "karaoke.d:8080")
    assert pin.same_origin("http://192.168.1.5", "192.168.1.5:80")
    assert not pin.same_origin("http://karaoke.d", "karaoke.d:8080") and not pin.same_origin("null", "karaoke.d")
    assert not pin.same_origin("http://evil.example", "karaoke.d")
    assert pin.this_computer("127.0.0.1", "127.0.0.1:8080") and pin.this_computer("::1", "localhost")
    assert not pin.this_computer("127.0.0.1", "evil.example")              # DNS rebinding: another Host
    assert not pin.this_computer("192.168.1.7", "localhost")
    assert pin.guest_ok("GET", "/play/12") and pin.guest_ok("HEAD", "/media/12/original")
    assert pin.guest_ok("WS", "/ws/phone") and pin.guest_ok("GET", "/гости")
    assert not pin.guest_ok("POST", "/songs/12/delete") and not pin.guest_ok("GET", "/settings")
    assert not pin.guest_ok("GET", "/play/12/../../settings")
    stored = pin.hash_pin("2468")
    assert pin.pin_matches("2468", stored) and not pin.pin_matches("2469", stored)
    assert not pin.pin_matches("2468", "garbage")


def test_guests_react_on_the_player_without_the_pin(site, monkeypatch):
    from karaoke.live import hub as H, routes as R

    client, set_pin, _sid = site
    set_pin("2468")
    hub, got = H.Hub(lambda song: None), []

    class Page:
        def put(self, msg):
            got.append(msg)

    monkeypatch.setattr(R, "HUB", hub)
    page = Page()
    hub.join_stage(page)
    hub.report({"song": 1, "pos": 0, "playing": True}, page)
    c = client()
    assert c.post("/party/react", data={"kind": "clap", "singer": " Вика "}).status_code == 204
    assert c.post("/party/react", data={"kind": "heart"}).status_code == 204
    assert [(m["kind"], m["name"], m["color"], m["sound"]) for m in got if m["type"] == "react"] == [
        ("clap", "Вика", None, True), ("heart", "Гость", None, True)]
    hub.close()


def test_guests_rate_the_song_without_the_pin(site, monkeypatch):
    from karaoke.live import hub as H, routes as R

    client, set_pin, _sid = site
    set_pin("2468")
    hub, got = H.Hub(lambda song: None), []

    class Page:
        def put(self, msg):
            got.append(msg)

    monkeypatch.setattr(R, "HUB", hub)
    c = client()
    assert c.get("/party/vote").json() == {"id": None, "last": None}       # asking makes the guest one who can vote
    page = Page()
    hub.join_stage(page)
    assert hub.vote_open(page, {"song": 1})
    v = c.get("/party/vote").json()
    assert v["id"] and v["mine"] == 0
    assert c.post("/party/vote", data={"id": v["id"], "stars": "4"}).status_code == 204
    assert c.post("/party/vote", data={"id": v["id"], "stars": "9"}).status_code == 409
    assert c.get("/party/vote").json()["mine"] == 4
    hub.vote_close(page)
    assert c.get("/party/vote").json()["last"]["avg"] == 4
    hub.close()
