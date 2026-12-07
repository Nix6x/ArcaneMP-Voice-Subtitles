"""Companion app entry point: overlay + tray icon + settings + local feed."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from .feed_receiver import FeedReceiver
from .overlay import OverlayWindow
from .settings import Settings, default_settings_path, load_settings, save_settings
from .settings_dialog import SettingsDialog

DEMO_SCRIPT = [
    # (delay ms, speaker, text, id, final)
    (500, "Seren", "Anyone know where the", "d1", False),
    (500, "Seren", "Anyone know where the Room of Requirement entrance is?", "d1", True),
    (2200, "Tobias", "Seventh floor, past the", "d2", False),
    (600, "Tobias", "Seventh floor, past the tapestry with the dancing trolls.", "d2", True),
    (2500, "", "Meet you there in five minutes, bring your broom.", None, True),
    (3000, "Seren", "On my way!", None, True),
]


class App(QObject):
    settingsSaved = Signal(object)  # for the transcription engine to restart with new model options

    def __init__(self, settings_path: Path | None = None):
        super().__init__()
        self.settings_path = settings_path or default_settings_path()
        self.settings = load_settings(self.settings_path)
        self.overlay = OverlayWindow(self.settings)
        self.feed = FeedReceiver(self.settings.feed_port, self)
        self.feed.lineReceived.connect(self.overlay.push)
        self.feed.clearRequested.connect(self.overlay.clear)
        self._dialog: SettingsDialog | None = None
        self.tray = self._build_tray()

    def start(self) -> None:
        self.overlay.show()
        if not self.feed.start():
            self.notify(f"Couldn't listen on port {self.settings.feed_port}; is another copy running?")
        if self.tray:
            self.tray.show()

    # ---- tray -------------------------------------------------------------

    def _build_tray(self) -> QSystemTrayIcon | None:
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return None
        tray = QSystemTrayIcon(_make_icon(), self)
        tray.setToolTip("ArcaneMP Voice Subtitles")
        menu = QMenu()
        self._show_action = QAction("Show subtitles", menu, checkable=True, checked=True)
        self._show_action.toggled.connect(self.overlay.setVisible)
        menu.addAction(self._show_action)
        menu.addAction("Settings…", self.open_settings)
        menu.addAction("Clear subtitles", self.overlay.clear)
        menu.addAction("Show demo lines", self.run_demo)
        menu.addSeparator()
        menu.addAction("Quit", QApplication.quit)
        tray.setContextMenu(menu)
        tray.activated.connect(
            lambda reason: self.open_settings() if reason == QSystemTrayIcon.DoubleClick else None
        )
        self._menu = menu  # keep a reference
        return tray

    def notify(self, message: str) -> None:
        if self.tray:
            self.tray.showMessage("ArcaneMP Subtitles", message)
        else:
            print(message, file=sys.stderr)

    # ---- settings ---------------------------------------------------------

    def open_settings(self) -> None:
        if self._dialog is not None:
            self._dialog.raise_()
            self._dialog.activateWindow()
            return
        self.overlay.show()
        self.overlay.set_preview(True)
        dlg = SettingsDialog(self.settings)
        dlg.previewChanged.connect(self.overlay.apply_settings)
        dlg.saved.connect(self._save)
        dlg.finished.connect(self._settings_closed)
        self._dialog = dlg
        dlg.show()

    def _settings_closed(self, _result: int) -> None:
        self.overlay.set_preview(False)
        self.overlay.setVisible(self._show_action.isChecked() if self.tray else True)
        self._dialog = None

    def _save(self, new: Settings) -> None:
        old = self.settings
        self.settings = new
        save_settings(new, self.settings_path)
        self.overlay.apply_settings(new)
        if new.feed_port != old.feed_port:
            self.feed.restart(new.feed_port)
        self.settingsSaved.emit(new)

    # ---- demo -------------------------------------------------------------

    def run_demo(self) -> None:
        t = 0
        for delay, speaker, text, line_id, final in DEMO_SCRIPT:
            t += delay
            QTimer.singleShot(t, lambda s=speaker, x=text, i=line_id, f=final: self.overlay.push(x, s, i, f))


def _make_icon() -> QIcon:
    pm = QPixmap(64, 64)
    pm.fill(QColor(0, 0, 0, 0))
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor("#2b2140"))
    p.setPen(QColor("#ffd36b"))
    p.drawRoundedRect(4, 12, 56, 40, 10, 10)
    f = QFont()
    f.setPixelSize(22)
    f.setBold(True)
    p.setFont(f)
    p.drawText(pm.rect(), 0x84, "CC")  # AlignCenter
    p.end()
    return QIcon(pm)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ArcaneMP voice chat subtitle overlay")
    parser.add_argument("--demo", action="store_true", help="show some sample subtitles on start")
    parser.add_argument("--settings", action="store_true", help="open the settings window on start")
    parser.add_argument("--config", type=Path, help="settings file to use instead of the default")
    args = parser.parse_args(argv)

    qt_app = QApplication(sys.argv[:1])
    qt_app.setApplicationName("ArcaneMP Voice Subtitles")
    qt_app.setQuitOnLastWindowClosed(False)  # closing settings shouldn't quit the overlay

    app = App(args.config)
    app.start()
    if args.settings or app.tray is None and not args.demo:
        app.open_settings()
    if args.demo:
        app.run_demo()
    return qt_app.exec()
