"""The Qt panel window / tray icon (offscreen), the addresses for the TV and phones, /api/show."""
import os
import socket
import time
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ.setdefault("QT_QPA_FONTDIR", r"C:\Windows\Fonts")

from karaoke.control import addresses as A  # noqa: E402


# --- addresses ---------------------------------------------------------------------------------------

def _nic(addr, family=socket.AF_INET):
    return SimpleNamespace(family=family, address=addr)


def test_lan_ips_skips_virtual_and_puts_default_route_first(monkeypatch):
    monkeypatch.setattr(A, "primary_ip", lambda: "192.168.1.36")
    monkeypatch.setattr(A.psutil, "net_if_addrs", lambda: {
        "vEthernet (WSL)": [_nic("172.20.0.1")],
        "Ethernet 2": [_nic("10.0.0.5"), _nic("fe80::1", socket.AF_INET6)],
        "WiFi": [_nic("192.168.1.36"), _nic("169.254.3.3")],
        "Loopback Pseudo-Interface 1": [_nic("127.0.0.1")],
        "Ethernet 3": [_nic("10.9.9.9")],
    })
    monkeypatch.setattr(A.psutil, "net_if_stats", lambda: {
        "WiFi": SimpleNamespace(isup=True), "Ethernet 2": SimpleNamespace(isup=True),
        "Ethernet 3": SimpleNamespace(isup=False)})
    assert A.lan_ips() == [("192.168.1.36", "WiFi"), ("10.0.0.5", "Ethernet 2")]


def test_addresses_name_check_and_fallback_to_ip():
    ips = [("192.168.1.36", "WiFi")]
    ok = A.Addresses(port=80, name_url="http://karaoke.d", ips=ips, name_ip="192.168.1.36", checked=True)
    assert ok.name_ok and ok.main == "http://karaoke.d" and ok.ip_url == "http://192.168.1.36"
    assert ok.guest_url == "http://192.168.1.36/party" and ok.name_note().startswith("✓")
    unknown = A.Addresses(port=80, name_url="http://karaoke.d", ips=ips, name_ip=None, checked=True)
    assert unknown.name_ok is False and unknown.main == "http://192.168.1.36" and "не находит" in unknown.name_note()
    other = A.Addresses(port=80, name_url="http://karaoke.d", ips=ips, name_ip="192.168.1.20", checked=True)
    assert other.name_ok is False and "192.168.1.20" in other.name_note()
    pending = A.Addresses(port=80, name_url="http://karaoke.d", ips=ips)
    assert pending.name_ok is None and pending.main == "http://karaoke.d"
    plain = A.Addresses(port=8080, ips=ips)
    assert plain.main == "http://192.168.1.36:8080" and plain.name_note() == ""
    assert A.public_name_url({"public_url": "karaoke.d/"}) == "http://karaoke.d"


# --- /api/show -------------------------------------------------------------------------------------------

def test_api_show_asks_the_window(monkeypatch):
    from fastapi.testclient import TestClient

    from karaoke.control.app import create_app, ctl

    calls = []
    monkeypatch.setattr(ctl, "gui", False)
    monkeypatch.setattr(ctl, "want_show", False)
    monkeypatch.setattr(ctl, "show_window", None)
    client = TestClient(create_app())
    assert client.post("/api/show").status_code == 404           # console run: nothing to show
    monkeypatch.setattr(ctl, "gui", True)
    assert client.post("/api/show").status_code == 200 and ctl.want_show   # window not built yet: remembered
    monkeypatch.setattr(ctl, "show_window", lambda: calls.append(1))
    assert client.post("/api/show").status_code == 200 and calls == [1]


def test_no_browser_page_only_the_api():
    """The old browser version of the panel is gone (the Qt window replaced it); the API stays."""
    from fastapi.testclient import TestClient

    from karaoke.control.app import create_app

    client = TestClient(create_app())
    for path in ("/", "/cstatic/panel.js", "/static/style.css", "/docs"):
        assert client.get(path).status_code == 404, path
    assert client.post("/api/show", headers={"origin": "http://evil.example"}).status_code == 403


# --- the window --------------------------------------------------------------------------------------------

class FakeSup:
    def __init__(self):
        self.calls = []

    def status(self):
        return {"state": "running", "want": True, "pid": 77, "uptime_s": 3700, "memory_mb": 50, "restarts": 0,
                "events": [{"t": time.time(), "text": "сервер запущен"}]}

    def start(self):
        self.calls.append("start")

    def stop(self):
        self.calls.append("stop")

    def restart(self):
        self.calls.append("restart")


def test_qt_panel_smoke(monkeypatch):
    pytest.importorskip("PySide6")
    from karaoke.control import qtui
    from karaoke.control.app import ctl

    sup = FakeSup()
    monkeypatch.setattr(ctl, "supervisor", sup)
    monkeypatch.setattr(ctl, "gui", True)
    monkeypatch.setattr(ctl, "port", 80)
    clients = {"available": True, "online": 1, "hour": 1, "tcp": 1, "list": [
        {"ip": "192.168.1.50", "device": "Android · Chrome", "icon": "📱", "page": "Гости", "singing": False,
         "age": 3, "online": True, "this_pc": False, "host": "tv"}]}
    monkeypatch.setattr(qtui, "clients_info", lambda up: clients)
    monkeypatch.setattr(qtui, "jobs_info", lambda: {"running": {"id": 1, "name": "A & B — Song", "step": "ноты",
                                                               "percent": 40}, "queued": 2})
    addr = A.Addresses(port=80, name_url="http://karaoke.d", ips=[("192.168.1.36", "WiFi")], name_ip="192.168.1.36",
                       checked=True)
    monkeypatch.setattr(qtui.addresses, "gather", lambda resolve=True, port=None, timeout=None: addr)
    monkeypatch.setattr(qtui, "promote_tray_icon", lambda: False)

    app = qtui.make_app()
    qtui._bridge = qtui._Bridge()
    gui = qtui.Gui(app, lambda: None, show=False)

    def pump_until(cond, sec=5.0):
        end = time.time() + sec
        while time.time() < end and not cond():
            app.processEvents()
            time.sleep(0.02)
        return cond()

    try:
        tab = gui.window.server_tab
        assert pump_until(lambda: tab.server.badge.text() == "работает")
        assert "PID" in tab.server.info.text() and "A &amp; B" in tab.server.job.text()
        assert gui.tray.icon.toolTip() == "Cat RaOke · сервер работает · онлайн 1"
        assert pump_until(lambda: tab.address.url.text() == "http://karaoke.d")
        assert tab.address.qr_url.text() == "http://192.168.1.36/party"
        assert tab.clients.tree.topLevelItem(0).text(1) == "192.168.1.50"
        about = tab.about.text()
        assert "Разработка и маркетинг: <b>Zen Republic Digital Agency</b>" in about and tab.about.openExternalLinks()
        assert 'href="https://zenrepublic.agency"' in about and 'href="mailto:info@zenrepublic.es"' in about
        gui.tray.refresh_menu()
        assert "&&" in gui.tray.a_job.text() and gui.tray.a_addr.text().startswith("Адрес для ТВ: http://karaoke.d")
        assert not gui.tray.a_start.isVisible() and gui.tray.a_stop.isVisible()

        ctl.show_window()                                                # what POST /api/show does
        assert pump_until(lambda: gui.window.isVisible())
        gui.window.close()                                               # the cross hides, the app stays
        assert not gui.window.isVisible() and not gui.quitting
    finally:
        gui.poller.stop.set()
        gui.tray.icon.hide()


def test_qt_follows_the_interface_language_live(monkeypatch, tmp_path):
    """One interface language (Настройки → Язык интерфейса): the tray app has no choice of its own and switches as soon
    as the settings change — the window and the menu are built anew."""
    pytest.importorskip("PySide6")
    from karaoke import config, i18n
    from karaoke.control import qtui, tray
    from karaoke.control.app import ctl

    monkeypatch.setattr(config, "SETTINGS_FILE", tmp_path / "settings.toml")

    def set_site_language(code):
        s = config.load_settings()
        s.ui["language"] = code
        s.save()

    set_site_language("ru")
    monkeypatch.setattr(ctl, "supervisor", FakeSup())
    monkeypatch.setattr(qtui, "clients_info", lambda up: {"available": True, "online": 0, "list": []})
    monkeypatch.setattr(qtui, "jobs_info", lambda: {"running": None, "queued": 0})
    monkeypatch.setattr(qtui.addresses, "gather", lambda resolve=True, port=None, timeout=None: A.Addresses(port=80))
    monkeypatch.setattr(qtui, "promote_tray_icon", lambda: False)
    before = i18n.lang()
    tray.set_language(config.load_settings())
    app = qtui.make_app()
    qtui._bridge = qtui._Bridge()
    gui = qtui.Gui(app, lambda: None, show=False)

    def pump_until(cond, sec=8.0):
        end = time.time() + sec
        while time.time() < end and not cond():
            app.processEvents()
            time.sleep(0.02)
        return cond()

    try:
        assert gui.window.windowTitle() == "Cat RaOke — панель" and gui.tray.a_panel.text() == "Открыть панель"
        set_site_language("en")
        assert pump_until(lambda: gui.window.windowTitle() == "Cat RaOke — panel")
        assert gui.tray.a_panel.text() == "Open the panel"
        assert gui.window.server_tab.about.text().startswith("Development and marketing: <b>Zen Republic")
        set_site_language("ru")
        assert pump_until(lambda: gui.window.windowTitle() == "Cat RaOke — панель")
        assert gui.tray.a_panel.text() == "Открыть панель"
    finally:
        gui.poller.stop.set()
        gui.tray.icon.hide()
        i18n.set_process_lang(before)
