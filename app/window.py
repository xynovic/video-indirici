"""The window, the settings and the icon next to the clock."""

import os
import shutil
import subprocess
import threading
from pathlib import Path

from PySide6.QtCore import QObject, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QBrush, QColor, QGuiApplication, QIcon, QPainter, QPen, QPixmap, QPixmapCache, QPolygonF
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu, QMessageBox,
                               QProgressBar, QPushButton, QScrollArea, QSizePolicy, QSystemTrayIcon, QVBoxLayout, QWidget)

from . import autostart, core, engine_update, links, paths
from .core import DONE, ERROR, MERGING, PAUSED, QUEUED, RUNNING, STARTING, WAITING, Job

LIGHT = dict(bg="#f3f4f6", card="#ffffff", line="#d9dce1", text="#1c2024", soft="#5c6470", accent="#0a63c9", accent2="#084fa0", onaccent="#ffffff", bar="#e3e6ea", bad="#b3261e", good="#1a7f37")
DARK = dict(bg="#1b1d21", card="#26292e", line="#3a3e45", text="#eceef1", soft="#a4abb6", accent="#5aa2ff", accent2="#7db6ff", onaccent="#0d1520", bar="#3a3e45", bad="#ff8a80", good="#6fd08c")

STYLE = """
QWidget {{ font-family: 'Segoe UI'; font-size: 10pt; color: {text}; }}
QMainWindow, QDialog, #page, QScrollArea, #list {{ background: {bg}; border: none; }}
QFrame#card {{ background: {card}; border: 1px solid {line}; border-radius: 8px; }}
QLabel {{ background: transparent; }}
QLabel#soft {{ color: {soft}; }}
QLabel#title {{ font-weight: 600; }}
QLabel#bad {{ color: {bad}; }}
QLabel#good {{ color: {good}; }}
QLineEdit, QComboBox {{ background: {card}; border: 1px solid {line}; border-radius: 6px; padding: 6px 8px; min-height: 20px; }}
QLineEdit:focus, QComboBox:focus {{ border-color: {accent}; }}
QComboBox::drop-down {{ border: none; width: 26px; }}
QComboBox::down-arrow {{ image: url("{arrow}"); width: 12px; height: 12px; }}
QComboBox QAbstractItemView {{ background: {card}; color: {text}; selection-background-color: {accent}; selection-color: {onaccent}; }}
QPushButton {{ background: {card}; border: 1px solid {line}; border-radius: 6px; padding: 6px 14px; min-height: 20px; }}
QPushButton:hover, QPushButton:focus {{ border-color: {accent}; }}
QPushButton:disabled {{ color: {soft}; }}
QPushButton#main {{ background: {accent}; border-color: {accent}; color: {onaccent}; font-weight: 600; }}
QPushButton#main:hover {{ background: {accent2}; }}
QProgressBar {{ background: {bar}; border: none; border-radius: 3px; max-height: 6px; min-height: 6px; }}
QProgressBar::chunk {{ background: {accent}; border-radius: 3px; }}
QMenu {{ background: {card}; border: 1px solid {line}; }}
QMenu::item {{ padding: 6px 22px; }}
QMenu::item:selected {{ background: {accent}; color: {onaccent}; }}
"""


def make_icon() -> QIcon:
    icon = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        pix = QPixmap(size, size)
        pix.fill(Qt.GlobalColor.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.scale(size / 64, size / 64)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(QColor("#0a63c9")))
        p.drawRoundedRect(QRectF(2, 2, 60, 60), 14, 14)
        p.setBrush(QBrush(QColor("white")))
        p.drawRect(QRectF(27, 12, 10, 20))
        p.drawPolygon(QPolygonF([QPointF(15, 29), QPointF(49, 29), QPointF(32, 45)]))
        p.drawRoundedRect(QRectF(14, 49, 36, 5), 2, 2)
        p.end()
        icon.addPixmap(pix)
    return icon


def human_size(n: float) -> str:
    for unit in ("B", "KB", "MB"):
        if n < 1024:
            return f"{n:.0f} {unit}"
        n /= 1024
    return f"{n:.1f} GB".replace(".", ",")


def human_time(s: float) -> str:
    s = int(s)
    if s >= 3600:
        return f"{s // 3600} sa {s % 3600 // 60} dk"
    return f"{s // 60} dk {s % 60} sn" if s >= 60 else f"{s} sn"


def status_text(j: Job) -> str:
    if j.want == "pause":
        return "Durduruluyor…"
    if j.want == "cancel":
        return "İptal ediliyor…"
    percent = f"%{j.percent:.0f}"
    if j.state == RUNNING:
        parts = [percent]
        if j.size:
            parts.append(human_size(j.size))
        if j.speed:
            parts.append(human_size(j.speed) + "/sn")
        if j.eta is not None:
            parts.append(human_time(j.eta) + " kaldı")
        return "  ·  ".join(parts)
    return {
        QUEUED: "Sırada", STARTING: "Hazırlanıyor…", MERGING: "Dosya hazırlanıyor…",
        WAITING: f"{percent}  ·  Bağlantı bekleniyor, kaldığı yerden devam edecek",
        PAUSED: f"{percent}  ·  Durduruldu", DONE: f"Bitti  ·  {human_size(j.size)}", ERROR: j.error,
    }[j.state]


class Row(QFrame):
    """One download in the list."""

    def __init__(self, window: "Window", job: Job):
        super().__init__(objectName="card")
        self.w, self.job = window, job
        self.title = QLabel(objectName="title")
        self.title.setTextFormat(Qt.TextFormat.PlainText)  # titles come from the web
        self.title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.quality = QLabel(objectName="soft")
        self.bar = QProgressBar(textVisible=False, maximum=1000)
        self.status = QLabel()
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        self.status.setWordWrap(True)
        self.go = QPushButton(clicked=self.on_go)
        self.stop = QPushButton(clicked=self.on_stop)
        top = QHBoxLayout()
        top.addWidget(self.title, 1)
        top.addWidget(self.quality)
        bottom = QHBoxLayout()
        bottom.addWidget(self.status, 1)
        bottom.addWidget(self.go)
        bottom.addWidget(self.stop)
        box = QVBoxLayout(self)
        box.setContentsMargins(14, 10, 14, 10)
        box.addLayout(top)
        box.addWidget(self.bar)
        box.addLayout(bottom)
        self.update_job(job)

    def update_job(self, job: Job):
        self.job = job
        title = job.title or job.hint or job.url
        self.title.setToolTip(title)
        self.title.setText(self.title.fontMetrics().elidedText(title, Qt.TextElideMode.ElideRight, max(80, self.title.width())))
        self.quality.setText(core.QUALITIES.get(job.quality, ""))
        self.bar.setValue(int(job.percent * 10))
        self.bar.setVisible(job.state not in (DONE, ERROR))
        self.status.setText(status_text(job))
        name = {ERROR: "bad", DONE: "good"}.get(job.state, "soft")
        if self.status.objectName() != name:
            self.status.setObjectName(name)
            self.status.style().unpolish(self.status)
            self.status.style().polish(self.status)
        self.go.setText({PAUSED: "Devam Et", ERROR: "Tekrar Dene", DONE: "Klasörde Göster"}.get(job.state, "Durdur"))
        self.go.setEnabled(not job.want and job.state != MERGING)
        self.stop.setText("Listeden Kaldır" if job.state in (DONE, ERROR) else "İptal")
        self.stop.setEnabled(job.want != "cancel")

    def on_go(self):
        m = self.w.manager
        if self.job.state == DONE:
            show_in_folder(self.job.file, self.job.folder)
        elif self.job.state in (PAUSED, ERROR):
            m.resume(self.job.id)
        else:
            m.pause(self.job.id)
        self.w.refresh()

    def on_stop(self):
        self.w.manager.cancel(self.job.id)
        self.w.refresh()


def show_in_folder(file: str, folder: str):
    if Path(file).exists():
        subprocess.Popen(f'explorer /select,"{Path(file)}"')
    elif Path(folder).is_dir():
        os.startfile(folder)


class Bridge(QObject):
    """Carries calls from other threads to the window's thread."""

    added = Signal(str)
    show = Signal()
    updated = Signal(str)


class Window(QWidget):
    def __init__(self, manager, settings, data_dir: Path):
        super().__init__(objectName="page")
        self.manager, self.settings, self.data_dir = manager, settings, data_dir
        self.rows: dict[str, Row] = {}
        self.quitting = False
        self.last_states: dict[str, str] = {}
        self.setWindowTitle("Video İndirici")
        self.setWindowIcon(make_icon())
        self.resize(760, 560)
        self.setMinimumSize(560, 360)

        self.link = QLineEdit(placeholderText="Video linkini buraya yapıştır (YouTube, Instagram, TikTok, haber sitesi…)", clearButtonEnabled=True)
        self.link.returnPressed.connect(self.on_download)
        paste = QPushButton("Yapıştır", clicked=self.on_paste)
        self.quality = QComboBox()
        for key, name in core.QUALITIES.items():
            self.quality.addItem("Sadece ses (MP3)" if key == "mp3" else name, key)
        self.quality.setCurrentIndex(max(0, self.quality.findData(settings["quality"])))
        self.quality.currentIndexChanged.connect(lambda: settings.__setitem__("quality", self.quality.currentData()))
        self.folder = QPushButton(clicked=self.on_folder)
        self.folder.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.start = QPushButton("İndir", objectName="main", clicked=self.on_download)
        self.message = QLabel(objectName="bad")
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)
        self.message.hide()
        line1 = QHBoxLayout()
        line1.addWidget(self.link, 1)
        line1.addWidget(paste)
        line2 = QHBoxLayout()
        line2.addWidget(self.quality)
        line2.addWidget(self.folder, 1)
        line2.addWidget(self.start)
        card = QFrame(objectName="card")
        inner = QVBoxLayout(card)
        inner.setContentsMargins(14, 14, 14, 14)
        inner.setSpacing(10)
        inner.addLayout(line1)
        inner.addLayout(line2)
        inner.addWidget(self.message)

        self.heading = QLabel("İndirilenler", objectName="title")
        self.clear = QPushButton("Bitenleri Temizle", clicked=self.on_clear)
        options = QPushButton("Ayarlar", clicked=self.on_settings)
        head = QHBoxLayout()
        head.addWidget(self.heading, 1)
        head.addWidget(self.clear)
        head.addWidget(options)

        self.empty = QLabel("Henüz indirme yok.", objectName="soft", alignment=Qt.AlignmentFlag.AlignCenter)
        inside = QWidget(objectName="list")
        self.list = QVBoxLayout(inside)
        self.list.setContentsMargins(0, 0, 0, 0)
        self.list.setSpacing(8)
        self.list.addWidget(self.empty)
        self.list.addStretch(1)
        scroll = QScrollArea(widgetResizable=True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setWidget(inside)
        page = QVBoxLayout(self)
        page.setContentsMargins(16, 16, 16, 16)
        page.setSpacing(12)
        page.addWidget(card)
        page.addLayout(head)
        page.addWidget(scroll, 1)

        self.bridge = Bridge()
        self.bridge.show.connect(self.bring_up)
        self.bridge.added.connect(self.on_added_by_browser)
        self.make_tray()
        self.show_folder()
        self.apply_theme()
        QGuiApplication.styleHints().colorSchemeChanged.connect(self.apply_theme)
        self.timer = QTimer(self, interval=300, timeout=self.refresh)
        self.timer.start()
        self.refresh()

    def apply_theme(self, *_):
        dark = QGuiApplication.styleHints().colorScheme() == Qt.ColorScheme.Dark
        self.paint_with(DARK if dark else LIGHT)

    def paint_with(self, colors: dict):
        # Style sheets take the arrow of a drop-down list only from a file.
        arrow = self.data_dir / "ok.png"
        pix = QPixmap(24, 24)
        pix.fill(Qt.GlobalColor.transparent)
        p = QPainter(pix)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(colors["soft"]), 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.drawPolyline(QPolygonF([QPointF(5, 9), QPointF(12, 16), QPointF(19, 9)]))
        p.end()
        pix.save(str(arrow))
        QPixmapCache.clear()
        QApplication.instance().setStyleSheet(STYLE.format(arrow=arrow.as_posix(), **colors))

    # ---------- Tray ----------

    def make_tray(self):
        self.tray = QSystemTrayIcon(self.windowIcon(), self)
        self.menu = QMenu()
        show = QAction("Aç", self, triggered=self.bring_up)
        leave = QAction("Çıkış", self, triggered=self.leave)
        self.menu.addAction(show)
        self.menu.addSeparator()
        self.menu.addAction(leave)
        self.tray.setContextMenu(self.menu)
        self.tray.setToolTip("Video İndirici")
        self.tray.activated.connect(lambda why: self.bring_up() if why == QSystemTrayIcon.ActivationReason.Trigger else None)
        self.tray.messageClicked.connect(self.bring_up)
        self.tray.show()

    def bring_up(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def leave(self):
        self.quitting = True
        self.timer.stop()
        self.hide()
        self.tray.hide()
        QApplication.instance().quit()

    def closeEvent(self, event):
        if self.quitting or not QSystemTrayIcon.isSystemTrayAvailable():
            self.quitting = True
            QApplication.instance().quit()
            return
        event.ignore()
        self.hide()
        if not self.settings["tray_hint_shown"]:
            self.settings["tray_hint_shown"] = True
            self.tray.showMessage("Video İndirici açık kaldı", "İndirmeler sürüyor. Kapatmak için saatin yanındaki simgeye sağ tıkla, Çıkış'ı seç.")

    # ---------- Actions ----------

    def say(self, text: str):
        self.message.setText(text)
        self.message.setVisible(bool(text))

    def add(self, url: str, quality: str, **details) -> Job:
        folder = self.settings["folder"]
        try:
            Path(folder).mkdir(parents=True, exist_ok=True)
        except OSError:
            raise links.BadLink("İndirme klasörü bulunamadı, başka klasör seç.") from None
        return self.manager.add(url, quality, folder, **details)

    def on_download(self):
        try:
            self.add(self.link.text(), self.quality.currentData())
        except links.BadLink as ex:
            self.say(str(ex))
            return
        self.say("")
        self.link.clear()
        self.refresh()

    def on_paste(self):
        self.link.setText(QGuiApplication.clipboard().text().strip().split("\n")[0])
        self.link.setFocus()

    def on_folder(self):
        chosen = QFileDialog.getExistingDirectory(self, "İndirme klasörü", self.settings["folder"])
        if chosen:
            self.settings["folder"] = str(Path(chosen))
            self.show_folder()

    def show_folder(self):
        path = self.settings["folder"]
        self.folder.setToolTip(path)
        self.folder.setText("Klasör: " + path)

    def on_clear(self):
        for j in self.manager.snapshot():
            if j.state == DONE:
                self.manager.cancel(j.id)
        self.refresh()

    def from_browser(self, data: dict) -> str:
        """Called on the server's thread."""
        quality = data.get("quality")
        job = self.add(data.get("url"), quality if isinstance(quality, str) and quality in core.QUALITIES else self.settings["quality"], **links.details(data))
        self.bridge.added.emit(job.url)
        return "İndirme başladı (" + core.QUALITIES[job.quality] + ")"

    def on_added_by_browser(self, _url: str):
        self.refresh()

    def on_settings(self):
        SettingsWindow(self).exec()

    # ---------- Keeping the list up to date ----------

    def refresh(self):
        jobs = self.manager.snapshot()
        ids = {j.id for j in jobs}
        for gone in [i for i in self.rows if i not in ids]:
            row = self.rows.pop(gone)
            self.list.removeWidget(row)
            row.deleteLater()
        for j in jobs:
            if j.id in self.rows:
                self.rows[j.id].update_job(j)
            else:
                self.rows[j.id] = Row(self, j)
                self.list.insertWidget(0, self.rows[j.id])  # newest on top
            if self.last_states.get(j.id) not in (None, j.state) and j.state in (DONE, ERROR) and not self.isVisible():
                self.tray.showMessage("İndirme bitti" if j.state == DONE else "İndirilemedi", j.title or j.hint or j.url)
        self.last_states = {j.id: j.state for j in jobs}
        self.empty.setVisible(not jobs)
        self.clear.setEnabled(any(j.state == DONE for j in jobs))
        active = sum(j.state in core.ACTIVE for j in jobs)
        self.heading.setText(f"İndirilenler ({active} sürüyor)" if active else "İndirilenler")


class SettingsWindow(QDialog):
    def __init__(self, window: Window):
        super().__init__(window)
        self.w = window
        self.setWindowTitle("Ayarlar")
        self.setMinimumWidth(460)
        box = QVBoxLayout(self)
        box.setContentsMargins(18, 18, 18, 18)
        box.setSpacing(12)

        self.auto = QCheckBox("Windows açılınca otomatik başlasın", checked=autostart.is_on())
        self.auto.toggled.connect(self.on_auto)
        box.addWidget(self.auto)

        line = QHBoxLayout()
        line.addWidget(QLabel("Aynı anda en fazla indirme"), 1)
        self.count = QComboBox()
        self.count.addItems([str(n) for n in range(1, 9)])
        self.count.setCurrentText(str(window.settings["parallel"]))
        self.count.currentTextChanged.connect(lambda n: self.on_count(int(n)))
        line.addWidget(self.count)
        box.addLayout(line)

        box.addWidget(self.heading("Chrome eklentisi"))
        box.addWidget(self.note("1. Klasörü aç ve Chrome'da \"Paketlenmemiş öğe yükle\" ile bu klasörü seç.\n2. Kodu kopyala ve eklentinin ayar sayfasına yapıştır."))
        line = QHBoxLayout()
        line.addWidget(QPushButton("Eklenti Klasörünü Aç", clicked=self.on_extension))
        self.copy = QPushButton("Kodu Kopyala", clicked=self.on_copy)
        line.addWidget(self.copy)
        line.addStretch(1)
        box.addLayout(line)

        box.addWidget(self.heading("İndirme motoru (yt-dlp)"))
        self.info = self.note("Videolar inmemeye başlarsa motoru güncelle. Yeni sürüm pypi.org'dan iner.")
        box.addWidget(self.info)
        self.update_button = QPushButton("Güncelle", clicked=self.on_update)
        line = QHBoxLayout()
        line.addWidget(self.update_button)
        line.addStretch(1)
        box.addLayout(line)

        close = QPushButton("Kapat", objectName="main", clicked=self.accept)
        line = QHBoxLayout()
        line.addStretch(1)
        line.addWidget(close)
        box.addLayout(line)
        window.bridge.updated.connect(self.on_updated)

    @staticmethod
    def heading(text):
        return QLabel(text, objectName="title")

    @staticmethod
    def note(text):
        label = QLabel(text, objectName="soft")
        label.setWordWrap(True)
        return label

    def on_auto(self, on: bool):
        try:
            autostart.set_on(on)
        except OSError as ex:
            QMessageBox.warning(self, "Ayarlar", f"Değiştirilemedi: {ex}")

    def on_count(self, n: int):
        self.w.settings["parallel"] = n
        self.w.manager.set_parallel(n)

    def on_copy(self):
        QGuiApplication.clipboard().setText(self.w.settings["token"])
        self.copy.setText("Kopyalandı")

    def on_extension(self):
        os.startfile(export_extension(self.w.data_dir))

    def on_update(self):
        self.update_button.setEnabled(False)
        self.info.setText("Yeni sürüm aranıyor…")
        bridge, data = self.w.bridge, self.w.data_dir

        def work():
            try:
                text = engine_update.update(data)
            except Exception as ex:
                text = f"Güncellenemedi: {ex}"
            bridge.updated.emit(text)

        threading.Thread(target=work, daemon=True).start()

    def on_updated(self, text: str):
        self.info.setText(text)
        self.update_button.setEnabled(True)


def export_extension(data_dir: Path) -> Path:
    """Chrome needs the extension as a normal folder that stays in its place."""
    target = data_dir / "eklenti"
    shutil.copytree(paths.bundled("eklenti"), target, dirs_exist_ok=True)
    return target
