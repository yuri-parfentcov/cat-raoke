"""The server's address settings: the name (karaoke.d) with the port, checks of what is typed, both addresses (name and IP)
on the pages, restart through the tray for a new port, and the tray following the port the server really uses."""
import socket
import subprocess
import sys
import time
from pathlib import Path

import psutil
import pytest

from karaoke import config, i18n
from karaoke.config import server_name_url
from karaoke.control import addresses as A
from karaoke.db import Database

IP = "192.168.1.36"


def test_name_url_gets_the_server_port():
    assert server_name_url({"public_url": "karaoke.d", "port": 80}) == "http://karaoke.d"
    assert server_name_url({"public_url": "http://karaoke.d/", "port": 8080}) == "http://karaoke.d:8080"
    assert server_name_url({"public_url": "karaoke.d:9000", "port": 8080}) == "http://karaoke.d:9000"  # its own port
    assert server_name_url({"public_url": "https://k.example", "port": 8080}) == "https://k.example"  # a proxy
    assert server_name_url({"public_url": " ", "port": 8080}) == ""
    s = config.Settings({**config.DEFAULTS, "server": {"public_url": "", "port": 8080}})
    assert s.public_base(IP) == f"http://{IP}:8080"


def test_typed_name_is_cleaned_or_refused():
    assert A.clean_name("karaoke.d") == "http://karaoke.d"
    assert A.clean_name("  HTTP://Karaoke.D/ ") == "http://karaoke.d"
    assert A.clean_name("router.local:8080") == "http://router.local:8080"
    assert A.clean_name("https://k.example") == "https://k.example"
    assert A.clean_name("караоке.дом") == "http://караоке.дом"  # i18n-ok  (an international name)
    assert A.clean_name("") == ""
    for bad in ["a b", "http://x/path", "ftp://x", "x:99999", "-bad.d", "user@host"]:
        with pytest.raises(ValueError):
            A.clean_name(bad)


def test_port_checks(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "SETTINGS_FILE", tmp_path / "settings.toml")
    for bad in ["0", "abc", "70000", ""]:
        with pytest.raises(ValueError):
            A.check_port(bad)
    with pytest.raises(ValueError, match="8090"):
        A.check_port("8090", current=80)  # the tray's own API
    busy = socket.socket()
    busy.bind(("127.0.0.1", 0))
    busy.listen()
    port = busy.getsockname()[1]
    try:
        with pytest.raises(ValueError, match=str(port)):
            A.check_port(port, current=80)
        assert A.check_port(port, current=port) == port  # the server's own port now
    finally:
        busy.close()


# --- the web pages ------------------------------------------------------------------------------------------------

@pytest.fixture
def web(tmp_path: Path, monkeypatch):
    from fastapi.testclient import TestClient

    from karaoke.web import app as web

    monkeypatch.setattr(config, "SETTINGS_FILE", tmp_path / "settings.toml")
    s = config.load_settings()
    s.raw["server"].update(public_url="http://karaoke.d", port=8080)
    s.save()
    monkeypatch.setattr(web.state, "db", Database(tmp_path / "k.db"), raising=False)
    monkeypatch.setattr(web, "_server_language", lambda: "ru")
    i18n.configure(lambda: web._server_language())
    monkeypatch.setattr(A, "lan_ips", lambda: [(IP, "WiFi")])
    monkeypatch.setattr(A, "_resolve", lambda host: IP)
    monkeypatch.setattr(web, "tray_manages_server", lambda: False)
    web._addr_cache.clear()
    yield web, TestClient(web.app)
    web._addr_cache.clear()


def test_pages_show_the_name_and_the_ip(web):
    mod, client = web
    html = client.get("/queue").text
    assert "karaoke.d:8080/party" in html and f"{IP}:8080/party" in html
    assert mod.qr_data_uri(f"http://{IP}:8080/party") in html  # the QR leads to the IP (opens on any phone)
    join = client.get("/api/live/join").json()
    assert join["url"] == f"http://{IP}:8080/app" and join["alt"] == "http://karaoke.d:8080/app"
    status = client.get("/settings/addresses").text
    assert "karaoke.d:8080" in status and f"{IP}:8080" in status and "badge ok" in status


def test_settings_save_checks_the_name_and_port(web):
    _, client = web
    r = client.post("/settings", data={"public_url": "karaoke.home", "port": "8081"}, follow_redirects=False)
    assert r.status_code == 303 and "err" not in r.headers["location"]
    s = config.load_settings()
    assert (s.server["public_url"], s.server["port"]) == ("http://karaoke.home", 8081)
    r = client.post("/settings", data={"public_url": "a b", "port": "8090"}, follow_redirects=False)
    assert "err=" in r.headers["location"]
    s = config.load_settings()
    assert (s.server["public_url"], s.server["port"]) == ("http://karaoke.home", 8081)  # unchanged
    page = client.get(r.headers["location"]).text
    assert "Не сохранено" in page and "8090" in page
    client.post("/settings", data={"usdb_user": ""})  # a form without the address fields keeps them
    assert config.load_settings().server["public_url"] == "http://karaoke.home"
    client.post("/settings", data={"public_url": "", "port": "8081"})  # an empty name clears it
    assert config.load_settings().server["public_url"] == ""


def test_restart_for_a_new_port_goes_through_the_tray(web, monkeypatch):
    mod, client = web
    monkeypatch.setattr(mod, "running_port", lambda request: 80)  # settings say 8080
    status = client.get("/settings/addresses").text
    assert "8080" in status and "hx-post" not in status  # no tray: say how to restart by hand
    assert "warn" in client.post("/settings/restart").text
    calls = []
    monkeypatch.setattr(mod, "tray_manages_server", lambda: True)
    monkeypatch.setattr(mod, "_tray", lambda method, path, timeout=2.0: calls.append((method, path)) or {})
    assert 'hx-post="/settings/restart"' in client.get("/settings/addresses").text
    html = client.post("/settings/restart").text
    assert "var port = 8080" in html
    for _ in range(40):
        if calls:
            break
        time.sleep(0.05)
    assert calls == [("POST", "/api/server/restart")]


# --- the tray -----------------------------------------------------------------------------------------------------

def test_supervisor_takes_the_port_from_the_settings_and_from_the_process(tmp_path, monkeypatch):
    from karaoke.control.app import ctl
    from karaoke.control.supervisor import ServerSupervisor, kill_tree, listening_port

    sup = ServerSupervisor(tmp_path, 80, tmp_path, cmd=[sys.executable, "-c", "import time; time.sleep(30)"],
                           port_source=lambda: 4321)
    sup._spawn()
    try:
        assert sup.port == 4321 and sup.health_url == "http://127.0.0.1:4321/health"
        monkeypatch.setattr(ctl, "supervisor", sup)
        assert ctl.port == 4321
    finally:
        kill_tree(sup.proc)

    script = ("import socket, sys, time\ns = socket.socket(); s.bind(('127.0.0.1', 0)); s.listen()\n"
              "print(s.getsockname()[1], flush=True); time.sleep(30)")
    p = subprocess.Popen([sys.executable, "-c", script], stdout=subprocess.PIPE, text=True)
    try:
        port = int(p.stdout.readline())
        assert listening_port(psutil.Process(p.pid)) == port
    finally:
        p.kill()
        p.wait()
