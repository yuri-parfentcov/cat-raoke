"""Addresses other devices in the home network (TV, phones) open the karaoke at — for the tray panel and the web pages.

Two kinds: the name from `[server] public_url` (e.g. http://karaoke.d — set up in the router, so it needs the router's
DNS) and this PC's IP address (always works inside the same network, but can change if the router hands out a new
one). Both work at the same time: the server listens on all of the PC's addresses ([server] host 0.0.0.0) and does not
look at the name a request came with. The name is checked by resolving it here: it should point at one of this PC's
addresses."""
from __future__ import annotations

import ipaddress
import re
import socket
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from dataclasses import dataclass, field
from urllib.parse import urlsplit

import psutil

from ..config import load_settings, server_name_url
from ..i18n import _

# adapters other devices of the home network cannot reach: VMs, WSL, VPN tunnels, Bluetooth PAN
VIRTUAL = re.compile(r"vethernet|virtualbox|vmware|hyper-v|wsl|loopback|pseudo|tailscale|zerotier|hamachi|wireguard|"
                     r"openvpn|bluetooth|docker|npcap|\btap\b|\btun\b", re.I)


def primary_ip() -> str | None:
    """The address of the adapter with the default route (no packet is sent)."""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
        finally:
            s.close()
    except OSError:
        return None
    return None if ip.startswith("127.") or ip == "0.0.0.0" else ip


def lan_ips() -> list[tuple[str, str]]:
    """(IPv4, adapter name) of this PC on real network adapters; the one with the default route first."""
    primary = primary_ip()
    out: list[tuple[str, str]] = []
    try:
        stats = psutil.net_if_stats()
        addrs = psutil.net_if_addrs()
    except Exception:  # noqa: BLE001
        stats, addrs = {}, {}
    for name, items in addrs.items():
        st = stats.get(name)
        if (st is not None and not st.isup) or VIRTUAL.search(name):
            continue
        for a in items:
            if a.family != socket.AF_INET:
                continue
            try:
                ip = ipaddress.ip_address(a.address)
            except ValueError:
                continue
            if ip.is_loopback or ip.is_link_local or ip.is_unspecified:
                continue
            out.append((a.address, name))
    if primary and all(ip != primary for ip, _ in out):
        out.insert(0, (primary, ""))
    out.sort(key=lambda x: x[0] != primary)          # stable: the default-route adapter first
    return out


def url_for(host: str, port: int) -> str:
    return f"http://{host}" + ("" if port == 80 else f":{port}")


@dataclass
class Addresses:
    port: int
    name_url: str = ""                                 # from public_url; "" = not set
    ips: list[tuple[str, str]] = field(default_factory=list)
    name_ip: str | None = None                         # what the name resolves to here (None = does not resolve)
    checked: bool = False                              # the name was looked up

    @property
    def ip_url(self) -> str:
        return url_for(self.ips[0][0], self.port) if self.ips else ""

    @property
    def main(self) -> str:
        """The address to show first: the name if it works (or was not checked yet), else the IP."""
        if self.name_url and self.name_ok is not False:
            return self.name_url
        return self.ip_url or self.name_url or url_for("localhost", self.port)

    @property
    def name_host(self) -> str:
        return (urlsplit(self.name_url).hostname or "") if self.name_url else ""

    @property
    def name_ok(self) -> bool | None:
        """True — the name points at this PC; False — it does not resolve or points elsewhere; None — not checked."""
        if not self.name_url or not self.checked:
            return None
        return self.name_ip is not None and (self.name_ip in {ip for ip, _ in self.ips} or self.name_ip.startswith("127."))

    @property
    def guest_url(self) -> str:
        """For the QR code on phones: the IP works on any phone in the network (a name needs the router's DNS, and
        phones with «private DNS» skip it)."""
        return (self.ip_url or self.main) + "/party"

    def name_note(self) -> str:
        if not self.name_url:
            return ""
        if not self.checked:
            return _("проверяю имя…")
        if self.name_ok:
            return _("✓ имя работает: {host} → {ip}", host=self.name_host, ip=self.name_ip)
        if self.name_ip is None:
            return _("⚠ этот компьютер не находит {host} — открывайте по IP (или проверьте запись в роутере)",
                     host=self.name_host)
        mine = self.ips[0][0] if self.ips else "?"
        return _("⚠ {host} указывает на {ip}, а у этого компьютера {mine} — "
                 "поправьте запись в роутере или открывайте по IP", host=self.name_host, ip=self.name_ip, mine=mine)


def public_name_url(server: dict) -> str:
    return server_name_url(server)


def short(url: str) -> str:
    """http://karaoke.d:8080/party → karaoke.d:8080/party (for showing; links keep the scheme)."""
    return url.split("://", 1)[-1]


_dns = ThreadPoolExecutor(max_workers=2, thread_name_prefix="name-check")


def _resolve(host: str) -> str | None:
    try:
        return socket.gethostbyname(host)
    except (OSError, UnicodeError):
        return None


def gather(resolve: bool = True, port: int | None = None, timeout: float | None = None) -> Addresses:
    """Current addresses. `port`: the one the server really listens on (default: the settings'); `resolve` looks the
    name up — that can take seconds when the DNS does not know it: after `timeout` it counts as not found."""
    s = load_settings()
    port = int(port or s.server.get("port", 8080))
    a = Addresses(port=port, name_url=server_name_url({**s.server, "port": port}), ips=lan_ips())
    if a.name_url and resolve:
        future = _dns.submit(_resolve, a.name_host)
        try:
            a.name_ip = future.result(timeout=timeout)
        except FutureTimeout:
            a.name_ip = None
        a.checked = True
    return a


# --- the settings form -------------------------------------------------------------------------------------------

NAME_PART = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$", re.I)


def clean_name(text: str) -> str:
    """What was typed in «Имя в домашней сети» → the stored public_url ("karaoke.d" → "http://karaoke.d"; a port or
    https only if typed); "" clears it. ValueError with the reason (in the request's language) when it is no address."""
    t = (text or "").strip().rstrip("/")
    if not t:
        return ""
    url = t if "://" in t else "http://" + t
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        raise ValueError(_("в адресе неверный порт: {value}", value=t)) from None
    host = parts.hostname or ""
    if parts.scheme not in ("http", "https"):
        raise ValueError(_("адрес должен начинаться с http:// или https:// (или просто имя): {value}", value=t))
    if parts.path not in ("", "/") or parts.query or parts.fragment or parts.username:
        raise ValueError(_("укажите только имя (и порт), без пути: {value}", value=t))
    try:
        ascii_host = host.encode("idna").decode("ascii")
    except UnicodeError:
        ascii_host = ""
    if not ascii_host or not all(NAME_PART.match(p) for p in ascii_host.split(".")):
        raise ValueError(_("это не имя компьютера в сети: {value}", value=t))
    return f"{parts.scheme}://{host}" + (f":{port}" if port else "")


def check_port(value, current: int | None = None) -> int:
    """A port typed in the settings → int; ValueError with the reason when it is no port or another program has it
    (the one the server listens on now is free for it)."""
    try:
        port = int(str(value).strip())
    except ValueError:
        raise ValueError(_("порт — это число от 1 до 65535: {value}", value=value)) from None
    if not 1 <= port <= 65535:
        raise ValueError(_("порт — это число от 1 до 65535: {value}", value=value))
    if port == int(load_settings().control.get("port", 8090)):
        raise ValueError(_("порт {port} нужен приложению в трее — выберите другой", port=port))
    if port != current and not port_free(port):
        raise ValueError(_("порт {port} занят другой программой — выберите другой", port=port))
    return port


def port_free(port: int) -> bool:
    """Nothing listens on the port, on any address (Windows lets 0.0.0.0 be bound next to a program on 127.0.0.1 — the
    tray's own API — so the listening sockets are looked at too), and a test socket can bind it as the server will."""
    try:
        if any(c.status == psutil.CONN_LISTEN and c.laddr and c.laddr.port == port
               for c in psutil.net_connections(kind="tcp")):
            return False
    except psutil.Error:
        pass
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("0.0.0.0", port))
        return True
    except OSError:
        return False
    finally:
        s.close()
