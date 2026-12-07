"""Companion app entry point: overlay + tray icon + settings + local feed."""

from __future__ import annotations

import argparse
import sys
from dataclasses import replace
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from .feed_receiver import FeedReceiver
from .nametags import NametagBridge
from .ingame import DLL_NAME, GAME_EXE, IngameBridge, InjectError, find_dll, find_game_pid, inject
from .overlay import OverlayWindow
from .settings import Settings, default_settings_path, load_settings, save_settings
from .settings_dialog import SettingsDialog
from . import logs, theme
from .notice import INGAME_NOTICE_VERSION, NOTICE_VERSION, IngameRiskDialog, NoticeDialog

DEMO_SCRIPT = [
    # (delay ms, speaker, text, id, final) - a small crowd talking over each other
    (400, "Speaker 1", "Anyone know where the", "d1", False),
    (500, "Speaker 1", "Anyone know where the Room of Requirement entrance is?", "d1", True),
    (1500, "Speaker 2", "Seventh floor, past the", "d2", False),
    (400, "Speaker 3", "Wait, is", "d3", False),
    (400, "Speaker 2", "Seventh floor, past the tapestry with the", "d2", False),
    (300, "Speaker 3", "Wait, is the duel still on tonight?", "d3", True),
    (500, "Speaker 2", "Seventh floor, past the tapestry with the dancing trolls.", "d2", True),
    (1800, "Speaker 1", "Thanks! Meet you there in five.", "d4", True),
    (1500, "Speaker 4", "Bring your broom, we're flying after.", "d5", True),
]


class App(QObject):
    settingsSaved = Signal(object)  # for the transcription engine to restart with new model options

    def __init__(self, settings_path: Path | None = None, listen_wav: str | None = None):
        super().__init__()
        self._listen_wav = listen_wav
        self.speech = None  # SpeechPipeline, created on start()
        self.settings_path = settings_path or default_settings_path()
        self.settings = load_settings(self.settings_path)
        self.overlay = OverlayWindow(self.settings)
        self.feed = FeedReceiver(self.settings.feed_port, self)
        self.feed.lineReceived.connect(self.on_line)
        self.nametags: NametagBridge | None = None
        self.feed.clearRequested.connect(self.overlay.clear)
        self._dialog: SettingsDialog | None = None
        self.bridge: IngameBridge | None = None
        self._user_show = True
        self.tray = self._build_tray()
        self._sync_ingame()

    def ensure_notice_accepted(self) -> bool:
        """Show the first-launch notice until the user accepts it. False = quit."""
        if self.settings.accepted_notice_version >= NOTICE_VERSION:
            return True
        if NoticeDialog(first_run=True).exec() != NoticeDialog.Accepted:
            return False
        self.settings.accepted_notice_version = NOTICE_VERSION
        save_settings(self.settings, self.settings_path)
        return True

    def offer_ingame_once(self) -> None:
        """In the in-game build (DLL bundled), ask once whether to turn the mode on."""
        if self.settings.ingame_offered or self.settings.ingame_enabled or find_dll() is None:
            return
        self.settings.ingame_offered = True
        if IngameRiskDialog().exec() == IngameRiskDialog.Accepted:
            self.settings.ingame_enabled = True
            self.settings.accepted_ingame_notice_version = INGAME_NOTICE_VERSION
        save_settings(self.settings, self.settings_path)
        self._sync_ingame()

    def on_line(self, text, speaker="", id=None, final=True, crosstalk=None) -> None:
        line = self.overlay.push(text, speaker, id, final, crosstalk)
        if self.nametags is not None:
            self.nametags.on_line(line)

    def _sync_nametags(self) -> None:
        """Start or stop the bridge to the voice-subtitles server resource."""
        if self.settings.nametag_captions and self.nametags is None:
            self.nametags = NametagBridge(self.overlay, parent=self)
            if not self.nametags.start():
                self.notify("Couldn't open the local port for nametag captions; is another copy running?")
            self.nametags.connectedChanged.connect(self._nametags_connected)
            self.nametags.namesChanged.connect(self.overlay._relayout)
            self.overlay.set_name_resolver(self.nametags.display_name)
        elif not self.settings.nametag_captions and self.nametags is not None:
            self.nametags.stop()
            self.nametags.deleteLater()
            self.nametags = None
            self.overlay.set_name_resolver(lambda speaker: "")

    def _nametags_connected(self, connected: bool) -> None:
        if connected:
            self.notify("This server supports captions above nametags. They'll show over whoever is talking.")
        if self.tray:
            self.tray.setToolTip(
                "ArcaneMP Voice Subtitles" + (" · nametag captions on" if connected else "")
            )

    # ---- listening -------------------------------------------------------

    def _sync_listening(self, old: Settings | None = None) -> None:
        """Start, stop or restart speech recognition to match the settings."""
        want = self.settings.listen_enabled or self._listen_wav is not None
        if not want:
            if self.speech is not None:
                self.speech.stop()
            return
        if self.speech is None:
            try:
                from .speech.pipeline import SpeechPipeline
            except ImportError as e:  # a build without the speech libraries
                self._speech_status("error", f"Speech recognition isn't installed ({e.name}).")
                return
            self.speech = SpeechPipeline(self, wav=self._listen_wav)
            self.speech.lineReady.connect(self.on_line)
            self.speech.statusChanged.connect(self._speech_status)
            self.speech.hint.connect(self._speech_hint)
        if old is None or self.speech.state == "off" or self.speech.needs_restart(old, self.settings):
            self.speech.start(self.settings)
        else:
            self.speech.apply_live(self.settings)

    def _set_listening(self, on: bool) -> None:
        if on == self.settings.listen_enabled:
            return
        old = self.settings
        self.settings = replace(old, listen_enabled=on)
        save_settings(self.settings, self.settings_path)
        self._sync_listening(old)

    _STATUS_PREFIX = {
        "off": "Captions: off",
        "loading": "Captions: starting",
        "downloading": "Captions: downloading",
        "waiting": "Captions: waiting for the game",
        "listening": "Captions: listening",
        "error": "Captions: problem",
    }

    def open_logs(self) -> None:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices

        logs.logs_dir().mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(logs.logs_dir())))

    def _check_stuck(self, state: str) -> None:
        if self.speech is not None and self.speech.state == state:
            logs.dump_stacks(f"still '{state}' after 2 minutes")
            self.notify("Captions are taking a long time to start. Details are in the log folder (tray menu).")

    def _speech_status(self, state: str, detail: str) -> None:
        if state == "loading":
            QTimer.singleShot(120_000, lambda: self._check_stuck("loading"))
        if self.tray:
            text = self._STATUS_PREFIX.get(state, state)
            if detail and state != "off":
                text += f" — {detail if len(detail) <= 70 else detail[:69] + '…'}"
            self._status_action.setText(text)
            self._status_action.setToolTip(detail)
            self.tray.setToolTip(f"ArcaneMP Voice Subtitles\n{detail}" if detail else "ArcaneMP Voice Subtitles")
        if state in ("error", "downloading") or (state == "listening" and self.speech and self.speech.engine_note):
            note = self.speech.engine_note if state == "listening" and self.speech else ""
            self.notify(note or detail)
        elif not self.tray:
            print(f"[{state}] {detail}", file=sys.stderr)

    def _speech_hint(self, kind: str) -> None:
        if kind == "game_sound":
            self.notify("Lots of game sound is getting in the way of voices. For better captions, turn on "
                        "Mute all game sound in ArcaneMP's Audio settings (voice chat keeps playing).")

    def stop(self) -> None:
        if self.speech is not None:
            self.speech.stop()

    def start(self) -> None:
        self._sync_listening()
        self._sync_nametags()
        self._update_visibility()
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
        self._status_action = QAction("Captions: off", menu)
        self._status_action.setEnabled(False)
        menu.addAction(self._status_action)
        self._listen_action = QAction("Listen to voice chat", menu, checkable=True,
                                      checked=self.settings.listen_enabled)
        self._listen_action.toggled.connect(self._set_listening)
        menu.addAction(self._listen_action)
        menu.addSeparator()
        self._show_action = QAction("Show subtitles", menu, checkable=True, checked=True)
        self._show_action.toggled.connect(self._set_user_show)
        menu.addAction(self._show_action)
        menu.addAction("Settings…", self.open_settings)
        menu.addAction("Clear subtitles", self.overlay.clear)
        menu.addAction("Show demo lines", self.run_demo)
        menu.addSeparator()
        self._ingame_sep = menu.addSeparator()
        self._load_action = menu.addAction("Load captions into the game (experimental)", self.load_into_game)
        self._unload_action = menu.addAction("Remove captions from the game", self.remove_from_game)
        menu.addSeparator()
        menu.addAction("Open log folder", self.open_logs)
        menu.addAction("About and warnings…", lambda: NoticeDialog(first_run=False).exec())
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

    # ---- visibility & in-game mode -----------------------------------------

    def _set_user_show(self, on: bool) -> None:
        self._user_show = on
        self._update_visibility()

    def _update_visibility(self) -> None:
        in_game = self.bridge is not None and self.bridge.status == "rendering"
        self.overlay.setVisible(self._dialog is not None or (self._user_show and not in_game))

    def _sync_ingame(self) -> None:
        """Create or drop the bridge and tray entries to match the setting."""
        enabled = self.settings.ingame_enabled
        if enabled and self.bridge is None:
            self.bridge = IngameBridge(self.overlay, self)
            self.bridge.statusChanged.connect(self._ingame_status)
        elif not enabled and self.bridge is not None:
            if self.bridge.status != "off":
                self.bridge.request_unload()
            self.bridge.deleteLater()
            self.bridge = None
        if self.tray:
            for a in (self._ingame_sep, self._load_action, self._unload_action):
                a.setVisible(enabled)
            self._unload_action.setEnabled(bool(self.bridge and self.bridge.status != "off"))
        self._update_visibility()

    def load_into_game(self) -> None:
        if not self.bridge:
            return
        if self.bridge.status != "off":
            self.notify("Captions are already loaded into the game.")
            return
        dll = find_dll()
        if dll is None:
            self.notify(f"Couldn't find {DLL_NAME}. Build it from the ingame folder or reinstall.")
            return
        pid = find_game_pid()
        if pid is None:
            self.notify(f"{GAME_EXE} isn't running. Start the game first.")
            return
        try:
            inject(pid, dll)
        except InjectError as e:
            self.notify(str(e))
            return
        self.notify("Loaded. Captions will move into the game once it draws its next frame.")

    def remove_from_game(self) -> None:
        if self.bridge and self.bridge.status != "off":
            self.bridge.request_unload()
            self.notify("Removing captions from the game. The normal overlay takes over.")

    def _ingame_status(self, status: str) -> None:
        messages = {
            "rendering": "Captions are now drawn inside the game.",
            "unsupported": "In-game mode couldn't hook this game's graphics. Using the normal overlay.",
        }
        if status in messages:
            self.notify(messages[status])
        if self.tray:
            self._unload_action.setEnabled(status != "off")
        self._update_visibility()

    # ---- settings ---------------------------------------------------------

    def open_settings(self) -> None:
        if self._dialog is not None:
            self._dialog.raise_()
            self._dialog.activateWindow()
            return
        dlg = SettingsDialog(self.settings)
        self._dialog = dlg
        self._update_visibility()
        self.overlay.set_preview(True)
        dlg.previewChanged.connect(self.overlay.apply_settings)
        dlg.saved.connect(self._save)
        dlg.finished.connect(self._settings_closed)
        dlg.show()

    def _settings_closed(self, _result: int) -> None:
        self.overlay.set_preview(False)
        self._dialog = None
        self._update_visibility()

    def _save(self, new: Settings) -> None:
        old = self.settings
        self.settings = new
        save_settings(new, self.settings_path)
        self.overlay.apply_settings(new)
        if new.feed_port != old.feed_port:
            self.feed.restart(new.feed_port)
        self._sync_ingame()
        self._sync_nametags()
        self._sync_listening(old)
        self.settingsSaved.emit(new)

    # ---- demo -------------------------------------------------------------

    def run_demo(self) -> None:
        t = 0
        for delay, speaker, text, line_id, final in DEMO_SCRIPT:
            t += delay
            QTimer.singleShot(t, lambda s=speaker, x=text, i=line_id, f=final: self.on_line(x, s, i, f))


def _make_icon() -> QIcon:
    pm = QPixmap(64, 64)
    pm.fill(QColor(0, 0, 0, 0))
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setBrush(QColor(theme.NAVY))
    p.setPen(QColor(theme.GOLD))
    p.drawRect(4, 12, 56, 40)
    f = QFont(theme.heading_family())
    f.setPixelSize(24)
    p.setFont(f)
    p.drawText(pm.rect(), 0x84, "CC")  # AlignCenter
    p.end()
    return QIcon(pm)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="ArcaneMP voice chat subtitle overlay")
    parser.add_argument("--demo", action="store_true", help="show some sample subtitles on start")
    parser.add_argument("--settings", action="store_true", help="open the settings window on start")
    parser.add_argument("--config", type=Path, help="settings file to use instead of the default")
    parser.add_argument("--listen-wav", metavar="FILE", help="caption a 16-bit WAV file instead of the game (testing)")
    args = parser.parse_args(argv)

    logs.setup()
    qt_app = QApplication(sys.argv[:1])
    qt_app.setApplicationName("ArcaneMP Voice Subtitles")
    qt_app.setQuitOnLastWindowClosed(False)  # closing settings shouldn't quit the overlay
    theme.load_fonts()
    qt_app.setStyleSheet(theme.stylesheet())  # tray menu and dialogs

    app = App(args.config, listen_wav=args.listen_wav)
    if not app.ensure_notice_accepted():
        return 0
    app.offer_ingame_once()
    app.start()
    if args.settings or app.tray is None and not args.demo:
        app.open_settings()
    if args.demo:
        app.run_demo()
    qt_app.aboutToQuit.connect(app.stop)
    return qt_app.exec()
