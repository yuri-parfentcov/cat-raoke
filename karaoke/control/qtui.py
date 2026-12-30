"""The panel window and the tray icon (Qt) — `python -m karaoke control` runs this on its main thread.

The window: the address the TV and phones open (with a QR code for guests), the server (start / stop / restart, the
job being processed, events and log) and the connected devices. Closing the window only hides it; the tray icon stays.
«Выход» in the icon's menu stops everything.

Threads: Qt owns the main thread. Whatever can block — stopping the server, the clients list (an HTTP call to the
server), DNS — runs in background threads and hands its result back through ui_call()."""
from __future__ import annotations

import ctypes
import html
import io
import signal
import sys
import threading
import time
import traceback
import webbrowser
from concurrent.futures import ThreadPoolExecutor

from PySide6.QtCore import QObject, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QColor, QFont, QGuiApplication, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QFrame, QHBoxLayout, QHeaderView, QLabel, QMainWindow,
                               QMenu, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QScrollArea,
                               QSystemTrayIcon, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from .. import DEVELOPER, config, i18n
from ..config import load_settings
from ..i18n import N_, _
from . import addresses
from .app import clients_info, ctl, jobs_info, tail
from .tray import APP, ICON_FILE, PANEL_TITLE, Texts, make_icon, promote_tray_icon, set_language, tray_lang

BG, BG2, BG3, FG, MUTED = "#12141a", "#1b1e27", "#242835", "#e8eaf0", "#8b90a0"
ACCENT, ACCENT2, OK, WARN, ERR = "#ff4d8d", "#7c5cff", "#3ccf7a", "#f5b942", "#ff5c5c"
LINE, EDGE = "#2c3040", "#343a4c"

QSS = f"""
QWidget {{ color: {FG}; }}
QScrollArea, QScrollArea > QWidget > QWidget#page {{ background: {BG}; border: none; }}
QFrame#card {{ background: {BG2}; border: 1px solid {LINE}; border-radius: 12px; }}
QLabel#h2 {{ font-size: 13pt; font-weight: 700; }}
QLabel#big {{ font-size: 22pt; font-weight: 700; color: {ACCENT}; }}
QLabel#url {{ font-size: 24pt; font-weight: 700; color: {ACCENT}; }}
QLabel[muted="true"] {{ color: {MUTED}; }}
QLabel[tone="ok"] {{ color: {OK}; }}
QLabel[tone="warn"] {{ color: {WARN}; }}
QLabel[tone="err"] {{ color: {ERR}; }}
QLabel#badge {{ border-radius: 9px; padding: 2px 10px; background: {BG3}; color: {MUTED}; font-size: 9pt; }}
QLabel#badge[state="ok"] {{ background: #1e3a2a; color: {OK}; }}
QLabel#badge[state="warn"] {{ background: #3a3020; color: {WARN}; }}
QLabel#badge[state="err"] {{ background: #3a2020; color: {ERR}; }}
QLabel#note {{ border-radius: 8px; padding: 8px 10px; background: #3a3020; color: {WARN}; }}
QLabel#note[state="err"] {{ background: #3a2020; color: #ff8a8a; }}
QPushButton {{ background: {BG3}; border: 1px solid {EDGE}; border-radius: 8px; padding: 6px 14px; }}
QPushButton:hover {{ border-color: #4c5370; }}
QPushButton:pressed {{ background: #2c3142; }}
QPushButton:disabled {{ color: #5d6272; }}
QPushButton[small="true"] {{ padding: 3px 9px; }}
QPushButton[kind="primary"] {{ background: {ACCENT}; border-color: {ACCENT}; color: white; font-weight: 600; }}
QPushButton[kind="danger"] {{ color: #ff8a8a; border-color: #6a3036; }}
QPushButton[kind="link"] {{ background: transparent; border: none; color: {MUTED}; padding: 2px 0; text-align: left; }}
QPushButton[kind="link"]:hover {{ color: {FG}; }}
QPlainTextEdit {{ background: {BG}; border: 1px solid {EDGE}; border-radius: 6px; padding: 4px 8px; }}
QPlainTextEdit {{ font-family: Consolas, monospace; font-size: 8.5pt; color: #c9ccd6; }}
QProgressBar {{ background: {BG3}; border: none; border-radius: 4px; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 4px; }}
QTreeWidget {{ background: transparent; border: none; }}
QTreeWidget::item {{ padding: 4px 2px; }}
QHeaderView::section {{ background: transparent; color: {MUTED}; border: none; border-bottom: 1px solid {LINE};
                       padding: 4px; }}
QMenu {{ background: {BG2}; border: 1px solid {EDGE}; padding: 4px; }}
QMenu::item {{ padding: 6px 24px 6px 26px; border-radius: 4px; }}
QMenu::item:selected {{ background: {BG3}; }}
QMenu::item:disabled {{ color: {MUTED}; }}
QMenu::separator {{ height: 1px; background: {LINE}; margin: 4px 8px; }}
QToolTip {{ background: {BG2}; color: {FG}; border: 1px solid {EDGE}; padding: 4px; }}
QStatusBar {{ color: {MUTED}; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {EDGE}; border-radius: 4px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}
"""

# translated where shown (ServerCard.render)
STATE_BADGE = {"running": (N_("работает"), "ok"), "starting": (N_("запускается…"), "warn"),
               "restarting": (N_("перезапуск…"), "warn"), "stopped": (N_("остановлен"), "err"),
               "unmanaged": (N_("не из панели"), "")}


# --- threads ---------------------------------------------------------------------------------------

class _Bridge(QObject):
    call = Signal(object)

    def __init__(self) -> None:
        super().__init__()
        self.call.connect(self._run, Qt.ConnectionType.QueuedConnection)

    @Slot(object)
    def _run(self, fn) -> None:
        try:
            fn()
        except Exception:  # noqa: BLE001 — one broken update must not take the window down
            traceback.print_exc()


_bridge: _Bridge | None = None
BG_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix="ui-bg")


def ui_call(fn) -> None:
    """Run fn on the Qt thread (from any thread)."""
    if _bridge is not None:
        _bridge.call.emit(fn)


def bg(fn, done=None, fail=None, pool: ThreadPoolExecutor | None = None) -> None:
    """fn() in a background thread; done(result) / fail(error) back on the Qt thread."""
    def job():
        try:
            r = fn()
        except Exception as e:  # noqa: BLE001
            traceback.print_exc()
            if fail:
                ui_call(lambda err=e: fail(err))      # `e` itself is gone after the except block
            return
        if done:
            ui_call(lambda: done(r))
    (pool or BG_POOL).submit(job)


# --- small helpers -----------------------------------------------------------------------------------

def to_pixmap(img) -> QPixmap:
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    pm = QPixmap()
    pm.loadFromData(buf.getvalue(), "PNG")
    return pm


def qr_pixmap(text: str) -> QPixmap:
    import qrcode

    return to_pixmap(qrcode.make(text, box_size=8, border=2))


def dur(s) -> str:
    if s is None:
        return ""
    s = int(s)
    if s < 60:
        return _("{n} с", n=s)
    m = s // 60
    h, d = m // 60, m // 1440
    if d:
        return _("{d} д {h} ч", d=d, h=h % 24)
    if h:
        return _("{h} ч {m} мин", h=h, m=m % 60)
    return _("{n} мин", n=m)


def ago(s) -> str:
    return _("сейчас") if s < 10 else _("{t} назад", t=dur(s))


def amp(text: str) -> str:
    """Menu texts: a single & would turn into a keyboard shortcut."""
    return text.replace("&", "&&")


def restyle(w: QWidget, **props) -> None:
    changed = False
    for k, v in props.items():
        if w.property(k) != v:
            w.setProperty(k, v)
            changed = True
    if changed:
        w.style().unpolish(w)
        w.style().polish(w)


def label(text: str = "", *, muted: bool = False, wrap: bool = False, name: str | None = None,
          rich: bool = False, select: bool = False) -> QLabel:
    lb = QLabel(text)
    lb.setTextFormat(Qt.TextFormat.RichText if rich else Qt.TextFormat.PlainText)
    if muted:
        lb.setProperty("muted", True)
    if wrap:
        lb.setWordWrap(True)
    if name:
        lb.setObjectName(name)
    if select:
        lb.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        lb.setCursor(Qt.CursorShape.IBeamCursor)
    return lb


def button(text: str, slot=None, *, kind: str | None = None, small: bool = False, checkable: bool = False,
           tip: str | None = None) -> QPushButton:
    b = QPushButton(text)
    if kind:
        b.setProperty("kind", kind)
    if small:
        b.setProperty("small", True)
    b.setCheckable(checkable)
    if slot:
        b.clicked.connect(lambda *_: slot())
    if tip:
        b.setToolTip(tip)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b


def dark_title_bar(w: QWidget) -> None:
    """Windows 10/11: a dark title bar to match the window (DWMWA_USE_IMMERSIVE_DARK_MODE; 19 on older builds)."""
    if sys.platform != "win32" or QGuiApplication.platformName() != "windows":
        return
    try:
        on = ctypes.c_int(1)
        for attr in (20, 19):
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(int(w.winId())), attr, ctypes.byref(on),
                                                          ctypes.sizeof(on)) == 0:
                break
    except Exception:  # noqa: BLE001
        pass


def scrolled(w: QWidget) -> QScrollArea:
    w.setObjectName("page")
    s = QScrollArea()
    s.setWidget(w)
    s.setWidgetResizable(True)
    s.setFrameShape(QFrame.Shape.NoFrame)
    return s


class Card(QFrame):
    def __init__(self, title: str | None = None) -> None:
        super().__init__()
        self.setObjectName("card")
        self.box = QVBoxLayout(self)
        self.box.setContentsMargins(18, 14, 18, 16)
        self.box.setSpacing(10)
        self.head = QHBoxLayout()
        self.head.setSpacing(10)
        if title:
            self.head.addWidget(label(title, name="h2"))
        self.box.addLayout(self.head)


class Badge(QLabel):
    def __init__(self) -> None:
        super().__init__("…")
        self.setObjectName("badge")

    def set(self, text: str, state: str = "") -> None:
        if self.text() != text:
            self.setText(text)
        restyle(self, state=state)


# --- «Сервер и адрес» tab ----------------------------------------------------------------------------

class AddressCard(Card):
    def __init__(self, gui: Gui) -> None:
        super().__init__(_("Cat RaOke на телевизоре и телефонах"))
        self.gui = gui
        self.addr: addresses.Addresses | None = None
        self.qr_for = ""
        self.badge = Badge()
        self.head.addWidget(self.badge)
        self.head.addStretch(1)
        self.head.addWidget(button(_("⟳ Проверить"), gui.refresh_addresses, small=True,
                                   tip=_("Заново узнать адрес компьютера в сети и проверить имя")))

        row = QHBoxLayout()
        row.setSpacing(28)
        left = QVBoxLayout()
        left.setSpacing(6)
        left.addWidget(label(_("Наберите в браузере телевизора или телефона:"), muted=True))
        urlrow = QHBoxLayout()
        urlrow.setSpacing(8)
        self.url = label("…", name="url", select=True)
        urlrow.addWidget(self.url)
        urlrow.addSpacing(10)
        urlrow.addWidget(button(_("Копировать"), lambda: gui.copy(self.addr.main if self.addr else "")))
        urlrow.addWidget(button(_("Открыть здесь"), lambda: gui.open_url(self.addr.main if self.addr else "")))
        urlrow.addStretch(1)
        left.addLayout(urlrow)
        self.name_note = label(wrap=True)
        left.addWidget(self.name_note)
        altrow = QHBoxLayout()
        altrow.setSpacing(8)
        self.alt = label(rich=True, select=True)
        self.alt_copy = button(_("Копировать"), lambda: gui.copy(self.addr.ip_url if self.addr else ""), small=True)
        altrow.addWidget(self.alt)
        altrow.addWidget(self.alt_copy)
        altrow.addStretch(1)
        left.addLayout(altrow)
        self.others = label(muted=True, wrap=True, select=True)
        left.addWidget(self.others)
        self.down = label(name="note", wrap=True)
        self.down.setProperty("state", "err")
        self.down.hide()
        left.addWidget(self.down)
        left.addSpacing(4)
        left.addWidget(label(_("Телевизор и телефоны должны быть в той же домашней сети (Wi-Fi), что и этот компьютер. "
                               "На телевизоре откройте браузер и наберите адрес — дальше всё как на компьютере. "
                               "Гости выбирают песни с телефона: пусть наведут камеру на QR-код."), muted=True, wrap=True))
        left.addStretch(1)

        right = QVBoxLayout()
        right.setSpacing(4)
        self.qr = QLabel()
        self.qr.setFixedSize(168, 168)
        self.qr.setScaledContents(True)
        right.addWidget(self.qr, 0, Qt.AlignmentFlag.AlignHCenter)
        cap = label(_("Гостям: выбрать песню"))
        cap.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        right.addWidget(cap)
        self.qr_url = label(muted=True, select=True)
        self.qr_url.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        right.addWidget(self.qr_url)
        right.addStretch(1)
        row.addLayout(left, 1)
        row.addLayout(right)
        self.box.addLayout(row)

    def show_addresses(self, a: addresses.Addresses) -> None:
        self.addr = a
        if not a.ips and not a.name_url:
            self.url.setText(_("нет сети"))
        else:
            self.url.setText(a.main)
        note = a.name_note()
        self.name_note.setText(note)
        self.name_note.setVisible(bool(note))
        restyle(self.name_note, tone="ok" if a.name_ok else "warn" if a.name_ok is False else "", muted=a.name_ok is None)
        show_alt = bool(a.ip_url) and a.main != a.ip_url
        self.alt.setText(_("или по IP-адресу: <b>{url}</b>", url=html.escape(a.ip_url)) if show_alt else "")
        self.alt.setVisible(show_alt)
        self.alt_copy.setVisible(show_alt)
        extra = [f"{addresses.url_for(ip, a.port)} ({name})" if name else addresses.url_for(ip, a.port)
                 for ip, name in a.ips[1:]]
        self.others.setText(_("Другие сети этого компьютера: {list}", list=", ".join(extra)) if extra else "")
        self.others.setVisible(bool(extra))
        if not a.ips:
            self.others.setText(_("Компьютер не подключён к сети — с телевизора и телефонов караоке не откроется."))
            self.others.setVisible(True)
        if a.guest_url != self.qr_for:
            self.qr_for = a.guest_url
            self.qr.setPixmap(qr_pixmap(a.guest_url))
            self.qr_url.setText(a.guest_url)

    def show_server(self, state: str | None) -> None:
        if state in ("running", "unmanaged"):
            self.badge.set(_("сервер работает"), "ok")
        elif state in ("starting", "restarting"):
            self.badge.set(_("сервер запускается…"), "warn")
        else:
            self.badge.set(_("сервер остановлен"), "err")
        stopped = state == "stopped"
        self.down.setText(_("Сервер остановлен — по этому адресу сейчас ничего не откроется. Запустите его ниже."))
        self.down.setVisible(stopped)


class ServerCard(Card):
    def __init__(self, gui: Gui) -> None:
        super().__init__(_("Сервер караоке"))
        self.gui = gui
        self.busy = False
        self.badge = Badge()
        self.head.addWidget(self.badge)
        self.head.addStretch(1)
        self.info = label(muted=True, rich=True, wrap=True)
        self.box.addWidget(self.info)
        btns = QHBoxLayout()
        btns.setSpacing(8)
        self.acts: dict[str, QPushButton] = {}
        if ctl.supervisor is not None:
            for act, text, kind in (("start", _("▶ Запустить"), "primary"), ("restart", _("↻ Перезапустить"), None),
                                    ("stop", _("■ Остановить"), "danger")):
                b = button(text, lambda a=act: gui.server_action(a), kind=kind)
                b.hide()
                self.acts[act] = b
                btns.addWidget(b)
        else:
            btns.addWidget(label(_("Сервер запущен не из панели — управлять им отсюда нельзя."), muted=True, wrap=True))
        btns.addStretch(1)
        self.box.addLayout(btns)
        self.job = label(rich=True, wrap=True)
        self.box.addWidget(self.job)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(8)
        self.progress.setMaximumWidth(380)
        self.progress.hide()
        self.box.addWidget(self.progress)
        self.queued = label(muted=True)
        self.queued.hide()
        self.box.addWidget(self.queued)
        self.more = button("▸ " + _("События и журнал"), self.toggle_more, kind="link", checkable=True)
        self.box.addWidget(self.more, 0, Qt.AlignmentFlag.AlignLeft)
        self.events = label(rich=True, wrap=True)
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.log.setMinimumHeight(200)
        self.log.setMaximumHeight(280)
        for w in (self.events, self.log):
            w.hide()
            self.box.addWidget(w)

    def toggle_more(self) -> None:
        on = self.more.isChecked()
        self.more.setText(("▾ " if on else "▸ ") + _("События и журнал"))
        self.events.setVisible(on)
        self.log.setVisible(on)
        self.gui.poller.log_wanted = on
        if on:
            self.log.setPlainText("…")
            self.gui.poller.poke()

    def set_busy(self, busy: bool) -> None:
        self.busy = busy
        for b in self.acts.values():
            b.setEnabled(not busy)

    def render(self, s: dict, jobs: dict, log: list[str] | None) -> None:
        text, state = STATE_BADGE.get(s.get("state"), (s.get("state", "?"), ""))
        self.badge.set(_(text) if s.get("state") in STATE_BADGE else text, state)
        b = lambda v: f"<span style='color:{FG}'>{v}</span>"  # noqa: E731
        info = []
        if s.get("pid"):
            info.append("PID " + b(s["pid"]))
        if s.get("uptime_s") is not None:
            info.append(_("работает {t}", t=b(dur(s["uptime_s"]))))
        if s.get("memory_mb") is not None:
            info.append(_("память {mb}", mb=b(_("{n} МБ", n=s["memory_mb"]))))
        if s.get("restarts"):
            info.append(_("сам перезапускался: {n}", n=s["restarts"]))
        if s.get("next_start_in") is not None and s.get("state") == "restarting":
            info.append(_("запуск через {n} с", n=s["next_start_in"]))
        self.info.setText(" · ".join(info))
        self.info.setVisible(bool(info))
        want = bool(s.get("want"))
        for act, btn in self.acts.items():
            btn.setVisible(not want if act == "start" else want)
            btn.setEnabled(not self.busy)
        r = jobs.get("running")
        if r:
            self.job.setText(_("Обрабатывается: <b>{name}</b> — {step} {pct} %", name=html.escape(r["name"]),
                               step=html.escape(r["step"]), pct=r["percent"]))
            self.progress.setValue(int(r["percent"] or 0))
        else:
            self.job.setText(f"<span style='color:{MUTED}'>{html.escape(_('Сейчас ничего не обрабатывается.'))}</span>")
        self.progress.setVisible(bool(r))
        self.queued.setText(_("в очереди: {n}", n=jobs.get("queued", 0)))
        self.queued.setVisible(bool(jobs.get("queued")))
        if self.more.isChecked():
            ev = s.get("events") or []
            self.events.setText("<br>".join(
                f"<span style='color:{MUTED}'>{time.strftime('%H:%M:%S', time.localtime(e['t']))} —</span> "
                f"{html.escape(e['text'])}" for e in ev) or f"<span style='color:{MUTED}'>{html.escape(_('событий пока нет'))}</span>")
            if log is not None:
                text = "\n".join(log) or _("(журнал пуст)")
                if text != self.log.toPlainText():
                    bar = self.log.verticalScrollBar()
                    at_end = bar.value() >= bar.maximum() - 4
                    self.log.setPlainText(text)
                    if at_end:
                        bar.setValue(bar.maximum())


class ClientsCard(Card):
    def __init__(self) -> None:
        super().__init__(_("Подключения"))
        self.count = label("–", name="big")
        self.head.addWidget(self.count)
        self.head.addWidget(label(_("онлайн"), muted=True))
        self.head.addStretch(1)
        self.tree = QTreeWidget()
        self.tree.setColumnCount(4)
        self.tree.setHeaderLabels([_("Устройство"), "IP", _("Страница"), ""])
        self.tree.setRootIsDecorated(False)
        self.tree.setUniformRowHeights(True)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        self.tree.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.tree.setMinimumHeight(240)
        h = self.tree.header()
        h.setStretchLastSection(False)
        for col, mode in ((0, QHeaderView.ResizeMode.Stretch), (1, QHeaderView.ResizeMode.ResizeToContents),
                          (2, QHeaderView.ResizeMode.Stretch), (3, QHeaderView.ResizeMode.ResizeToContents)):
            h.setSectionResizeMode(col, mode)
        self.box.addWidget(self.tree)
        self.foot = label(muted=True)
        self.box.addWidget(self.foot)
        self.dots = {on: self._dot(OK if on else "#3a3f50") for on in (True, False)}
        self._last = None

    @staticmethod
    def _dot(color: str) -> QIcon:
        pm = QPixmap(12, 12)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(color))
        p.drawEllipse(2, 2, 8, 8)
        p.end()
        return QIcon(pm)

    def render(self, c: dict) -> None:
        self.count.setText(str(c.get("online", 0)) if c.get("available") else "–")
        rows = [(r.get("online"), r.get("icon", ""), r.get("device", ""), r.get("this_pc"), r.get("host", ""),
                 r.get("ip", ""), r.get("singing"), r.get("page") or "—", r.get("age", 0)) for r in c.get("list", [])]
        key = (c.get("available"), [(x[:8], x[8] // 10) for x in rows])
        if key != self._last:
            self._last = key
            self.tree.clear()
            muted = QColor(MUTED)
            for online, icon, device, this_pc, host, ip, singing, page, age in rows:
                who = _("этот компьютер") if this_pc else host
                it = QTreeWidgetItem([f"{icon} {device}" + (f" · {who}" if who else ""), ip,
                                      ("🎤 " if singing else "") + page, _("сейчас") if online and age < 30 else ago(age)])
                it.setIcon(0, self.dots[bool(online)])
                for col in range(4):
                    it.setToolTip(col, it.text(col))
                if not online:
                    for col in range(4):
                        it.setForeground(col, muted)
                elif singing:
                    it.setForeground(2, QColor(ACCENT))
                    f = it.font(2)
                    f.setBold(True)
                    it.setFont(2, f)
                it.setForeground(3, muted)
                it.setTextAlignment(3, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                self.tree.addTopLevelItem(it)
            if not rows:
                it = QTreeWidgetItem([_("За последний час никто не заходил.") if c.get("available")
                                      else _("Сервер не отвечает — список недоступен.")])
                it.setForeground(0, muted)
                self.tree.addTopLevelItem(it)
                it.setFirstColumnSpanned(True)
        self.foot.setText((_("за последний час: {n}", n=c.get("hour", 0)) + " · " if c.get("available") else "")
                          + _("открытых TCP-соединений: {n}", n=c.get("tcp", 0)))


def about_label() -> QLabel:
    """The window's last line: who develops Cat RaOke, with the site and the e-mail as links."""
    d = DEVELOPER
    link = f"color: {ACCENT2}; text-decoration: none;"
    lb = label(_("Разработка и маркетинг: <b>{name}</b>", name=html.escape(d["name"]))
               + f' · <a href="{d["site"]}" style="{link}">{html.escape(d["site"].split("//", 1)[-1])}</a>'
               + f' · <a href="mailto:{d["email"]}" style="{link}">{html.escape(d["email"])}</a>',
               muted=True, rich=True)
    lb.setOpenExternalLinks(True)
    lb.setAlignment(Qt.AlignmentFlag.AlignHCenter)
    return lb


class ServerTab(QWidget):
    def __init__(self, gui: Gui) -> None:
        super().__init__()
        v = QVBoxLayout(self)
        v.setContentsMargins(18, 16, 18, 18)
        v.setSpacing(16)
        self.address = AddressCard(gui)
        v.addWidget(self.address)
        row = QHBoxLayout()
        row.setSpacing(16)
        self.server = ServerCard(gui)
        self.clients = ClientsCard()
        row.addWidget(self.server, 10, Qt.AlignmentFlag.AlignTop)
        row.addWidget(self.clients, 13, Qt.AlignmentFlag.AlignTop)
        v.addLayout(row)
        v.addStretch(1)
        self.about = about_label()
        v.addWidget(self.about)

    def render(self, snap: dict) -> None:
        self.address.show_server(snap["server"].get("state"))
        self.server.render(snap["server"], snap["jobs"], snap.get("log"))
        self.clients.render(snap["clients"])


# --- window, tray, app ------------------------------------------------------------------------------------

class Panel(QMainWindow):
    def __init__(self, gui: Gui) -> None:
        super().__init__()
        self.gui = gui
        self.setWindowTitle(_(PANEL_TITLE))
        self.setWindowIcon(gui.app_icon)
        self.resize(1180, 900)
        self.setMinimumSize(880, 560)
        self.server_tab = ServerTab(gui)
        self.setCentralWidget(scrolled(self.server_tab))
        self.statusBar().setSizeGripEnabled(False)
        dark_title_bar(self)

    def render(self, snap: dict) -> None:
        self.server_tab.render(snap)

    def show_and_raise(self) -> None:
        if self.isMinimized():
            self.showNormal()
        else:
            self.show()
        self.raise_()
        self.activateWindow()
        if sys.platform == "win32":
            try:
                ctypes.windll.user32.SetForegroundWindow(int(self.winId()))
            except Exception:  # noqa: BLE001
                pass

    def closeEvent(self, e) -> None:  # noqa: N802 — the cross only hides the window; the tray icon stays
        e.ignore()
        self.hide()


class Tray(QObject):
    def __init__(self, gui: Gui) -> None:
        super().__init__()
        self.gui = gui
        self.state = None
        self.icon = QSystemTrayIcon(gui.state_icon("starting"))
        self.icon.setToolTip(APP)
        self.menu: QMenu | None = None
        self.build_menu()
        self.icon.activated.connect(self._activated)
        self.icon.show()

    def build_menu(self) -> None:
        """The menu in the current language (built anew when it changes)."""
        gui, old = self.gui, self.menu
        m = self.menu = QMenu()

        def info():
            a = m.addAction("")
            a.setEnabled(False)
            return a

        self.a_server, self.a_clients, self.a_job = info(), info(), info()
        self.a_addr = m.addAction("", lambda: gui.copy(gui.addr.main, tray=True))
        self.a_addr.setToolTip(_("Скопировать адрес"))
        m.addSeparator()
        self.a_panel = m.addAction(_("Открыть панель"), gui.show_window)
        m.setDefaultAction(self.a_panel)
        m.addAction(_("Открыть сайт"), gui.open_site)
        m.addSeparator()
        self.a_start = m.addAction(_("▶ Запустить сервер"), lambda: gui.server_action("start"))
        self.a_restart = m.addAction(_("↻ Перезапустить сервер"), lambda: gui.server_action("restart"))
        self.a_stop = m.addAction(_("■ Остановить сервер"), lambda: gui.server_action("stop"))
        m.addSeparator()
        m.addAction(_("Выход (остановить караоке)"), gui.exit)
        m.aboutToShow.connect(self.refresh_menu)
        self.icon.setContextMenu(m)
        self.refresh_menu()
        if old is not None:
            old.deleteLater()

    def _activated(self, reason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self.gui.show_window()

    def refresh_menu(self) -> None:
        t, sup = self.gui.texts, ctl.supervisor
        want = bool(t.server.get("want"))
        self.a_server.setText(amp(t.server_line()))
        self.a_clients.setText(amp(t.clients_line()))
        job = t.job_line()
        self.a_job.setText(amp(job))
        self.a_job.setVisible(bool(job))
        self.a_addr.setText(amp(_("Адрес для ТВ: {url}  — копировать", url=self.gui.addr.main)))
        self.a_start.setVisible(sup is not None and not want)
        self.a_restart.setVisible(sup is not None and want)
        self.a_stop.setVisible(sup is not None and want)

    def update(self, state: str | None, tooltip: str) -> None:
        if state != self.state:
            self.state = state
            self.icon.setIcon(self.gui.state_icon(state))
        if self.icon.toolTip() != tooltip:
            self.icon.setToolTip(tooltip)
        if self.menu.isVisible():
            self.refresh_menu()


class Poller(threading.Thread):
    """Server / jobs / clients status every 2 s (poke() for right now)."""

    def __init__(self, gui: Gui) -> None:
        super().__init__(name="ui-poll", daemon=True)
        self.gui = gui
        self.wake = threading.Event()
        self.stop = threading.Event()
        self.log_wanted = False
        self.work = load_settings().work_dir
        self._settings_mtime = self._mtime()

    @staticmethod
    def _mtime() -> float | None:
        try:
            return config.SETTINGS_FILE.stat().st_mtime
        except OSError:
            return None

    def language_changed(self) -> bool:
        """The settings file changed and the language it gives the app is not the one it speaks now."""
        m = self._mtime()
        if m == self._settings_mtime:
            return False
        self._settings_mtime = m
        return tray_lang(load_settings()) != i18n.lang()

    def poke(self) -> None:
        self.wake.set()

    def collect(self) -> dict:
        sup = ctl.supervisor
        server = sup.status() if sup else {"state": "unmanaged", "want": True}
        return {"server": server, "jobs": jobs_info(),
                "clients": clients_info(server.get("state") in ("running", "unmanaged")),
                "log": tail(self.work / "serve.err.log", 80) if self.log_wanted else None}

    def run(self) -> None:
        while not self.stop.is_set():
            try:
                snap = self.collect()
            except Exception:  # noqa: BLE001
                traceback.print_exc()
                snap = None
            if snap is not None and not self.stop.is_set():
                ui_call(lambda s=snap: self.gui.on_status(s))
            try:
                if self.language_changed():
                    ui_call(self.gui.apply_language)
            except Exception:  # noqa: BLE001 — a half-written settings file: next time
                traceback.print_exc()
            self.wake.wait(2.0)
            self.wake.clear()


class Gui(QObject):
    def __init__(self, app: QApplication, quit_all, show: bool) -> None:
        super().__init__()
        self.app, self.quit_all = app, quit_all
        self.texts = Texts()
        self.addr = addresses.Addresses(port=ctl.port)
        self.last_snap: dict | None = None
        self.quitting = False
        self._restarts = 0
        self._icons: dict[str | None, QIcon] = {}
        self.app_icon = QIcon(str(ICON_FILE)) if ICON_FILE.is_file() else QIcon(to_pixmap(make_icon(None, 256)))
        self.app.setWindowIcon(self.app_icon)
        self.poller = Poller(self)
        self.window = Panel(self)
        self.tray = Tray(self)
        ctl.show_window = lambda: ui_call(self.show_window)
        self.poller.start()
        self.refresh_addresses(resolve=False)          # the IP right away, the name check a moment later
        self.refresh_addresses()
        self._addr_timer = QTimer(self)
        self._addr_timer.timeout.connect(self.refresh_addresses)
        self._addr_timer.start(60_000)                  # the router may hand out a new IP
        QTimer.singleShot(3000, lambda: bg(promote_tray_icon))
        if show or ctl.want_show:
            self.show_window()

    # --- status -------------------------------------------------------------------------------------------
    def state_icon(self, state: str | None) -> QIcon:
        if state not in self._icons:
            self._icons[state] = QIcon(to_pixmap(make_icon(state, 64)))
        return self._icons[state]

    def on_status(self, snap: dict) -> None:
        if self.quitting:
            return
        t = self.texts
        t.server, t.jobs, t.clients = snap["server"], snap["jobs"], snap["clients"]
        restarts = t.server.get("restarts", 0)
        if restarts > self._restarts:
            self.notify(_("Сервер караоке упал и был перезапущен автоматически."))
        self._restarts = restarts
        self.tray.update(t.server.get("state"), t.tooltip())
        self.window.render(snap)
        self.last_snap = snap

    def refresh_addresses(self, resolve: bool = True) -> None:
        bg(lambda: addresses.gather(resolve=resolve, port=ctl.port), self._addresses)

    def _addresses(self, a: addresses.Addresses) -> None:
        if not a.checked and self.addr.checked and self.addr.name_url == a.name_url:
            a.name_ip, a.checked = self.addr.name_ip, True     # keep the last name check until the new one is in
        self.addr = a
        self.window.server_tab.address.show_addresses(a)

    # --- language -------------------------------------------------------------------------------------------
    def apply_language(self) -> None:
        """The interface language changed in the settings: the window and the menu are built anew in it."""
        before = i18n.lang()
        set_language(load_settings())
        self.poller._settings_mtime = self.poller._mtime()
        if i18n.lang() == before:
            return
        old = self.window
        visible, geometry = old.isVisible(), old.saveGeometry()
        self.poller.log_wanted = False
        self.window = Panel(self)
        self.window.restoreGeometry(geometry)
        if self.last_snap is not None:
            self.window.render(self.last_snap)
        self.window.server_tab.address.show_addresses(self.addr)
        if visible:
            self.window.show()
        old.hide()
        old.deleteLater()
        self.tray.build_menu()
        self.tray.update(self.texts.server.get("state"), self.texts.tooltip())

    # --- actions --------------------------------------------------------------------------------------------
    def show_window(self) -> None:
        ctl.want_show = False
        if not self.quitting:
            self.window.show_and_raise()

    def notify(self, text: str) -> None:
        self.tray.icon.showMessage(APP, text, QSystemTrayIcon.MessageIcon.Information, 6000)

    def copy(self, text: str, tray: bool = False) -> None:
        if not text:
            return
        QGuiApplication.clipboard().setText(text)
        if tray or not self.window.isVisible():
            self.notify(_("Адрес скопирован: {text}", text=text))
        else:
            self.window.statusBar().showMessage(_("Скопировано: {text}", text=text), 4000)

    def open_url(self, url: str) -> None:
        if url:
            bg(lambda: webbrowser.open(url))

    def open_site(self) -> None:
        self.open_url(load_settings().public_base("localhost"))

    def confirm_job(self, verb: str) -> bool:
        r = self.texts.jobs.get("running")
        if not r:
            return True
        box = QMessageBox(QMessageBox.Icon.Question, APP,
                          _("Сейчас обрабатывается «{name}» ({pct} %).\n\n"
                            "{verb}? Обработка начнётся заново, когда сервер снова запустится.",
                            name=r["name"], pct=r["percent"], verb=verb),
                          QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                          self.window if self.window.isVisible() else None)
        box.button(QMessageBox.StandardButton.Yes).setText(_("Да"))
        box.button(QMessageBox.StandardButton.No).setText(_("Нет"))
        box.setDefaultButton(QMessageBox.StandardButton.No)
        box.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint)
        return box.exec() == QMessageBox.StandardButton.Yes

    def server_action(self, act: str) -> None:
        sup = ctl.supervisor
        if sup is None:
            return
        if act in ("stop", "restart") and not self.confirm_job(
                _("Остановить сервер") if act == "stop" else _("Перезапустить сервер")):
            return
        card = self.window.server_tab.server
        card.set_busy(True)

        def finished(_r=None):
            card.set_busy(False)
            self.poller.poke()

        bg(getattr(sup, act), finished, lambda e: (finished(), self.notify(_("Не получилось: {e}", e=e))))
        self.poller.poke()

    def exit(self, ask: bool = True) -> None:
        if self.quitting or (ask and not self.confirm_job(_("Выйти и остановить сервер"))):
            return
        self.quitting = True
        self.poller.stop.set()
        self.window.hide()
        self.tray.icon.setToolTip(f"{APP} · {_('останавливается…')}")
        bg(self.quit_all, lambda _r: self._finish(), lambda _e: self._finish())

    def _finish(self) -> None:
        self.tray.icon.hide()
        self.app.quit()


def apply_theme(app: QApplication) -> None:
    app.setStyle("Fusion")
    pal = QPalette()
    for role, color in ((QPalette.ColorRole.Window, BG), (QPalette.ColorRole.WindowText, FG),
                        (QPalette.ColorRole.Base, BG), (QPalette.ColorRole.AlternateBase, BG2),
                        (QPalette.ColorRole.Text, FG), (QPalette.ColorRole.Button, BG3),
                        (QPalette.ColorRole.ButtonText, FG), (QPalette.ColorRole.Highlight, ACCENT2),
                        (QPalette.ColorRole.HighlightedText, "#ffffff"), (QPalette.ColorRole.ToolTipBase, BG2),
                        (QPalette.ColorRole.ToolTipText, FG), (QPalette.ColorRole.PlaceholderText, MUTED),
                        (QPalette.ColorRole.Link, ACCENT2)):
        pal.setColor(role, QColor(color))
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor("#5d6272"))
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, QColor("#5d6272"))
    pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.WindowText, QColor("#5d6272"))
    app.setPalette(pal)
    app.setFont(QFont("Segoe UI", 10))
    app.setStyleSheet(QSS)


def make_app() -> QApplication:
    if sys.platform == "win32":
        try:   # our own taskbar button and icon instead of python's
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Karaoke.Control")
        except Exception:  # noqa: BLE001
            pass
    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName(APP)
    app.setQuitOnLastWindowClosed(False)
    apply_theme(app)
    return app


def run_gui(quit_all, show: bool = False) -> int:
    """The tray icon and the panel window; returns after «Выход» (quit_all has stopped the server)."""
    global _bridge
    app = make_app()
    _bridge = _Bridge()
    gui = Gui(app, quit_all, show)
    # Ctrl+C in a console run: Python only sees signals between Qt events, so wake it twice a second
    signal.signal(signal.SIGINT, lambda *_: ui_call(lambda: gui.exit(ask=False)))
    tick = QTimer()
    tick.timeout.connect(lambda: None)
    tick.start(500)
    app.exec()
    gui.poller.stop.set()
    return 0
