"""First-launch notice: what the tool is, what it does and doesn't do, and the
grey areas. Shown until the user presses "I understand", and from the tray menu."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from . import theme

NOTICE_VERSION = 1
INGAME_NOTICE_VERSION = 1

ABOUT = (
    "ArcaneMP Voice Subtitles is an unofficial, free, open-source accessibility tool for deaf "
    "and hard-of-hearing players. It is not made, endorsed or supported by the ArcaneMP team, "
    "MafiaHub, Warner Bros. Games, Avalanche Software or Portkey Games."
)
HOW = (
    "It listens to the sound Windows plays for Hogwarts Legacy and turns voice chat into text on "
    "your own computer. It does not inject into, hook or modify the game or ArcaneMP (unless you "
    "turn on the experimental in-game mode yourself), and it sends no audio or text anywhere."
)
PLEASE_KNOW = (
    "Other players have not agreed to be transcribed. Use captions only to follow the "
    "conversation. Do not record, save or share what others say.",
    "Captions are machine-generated and can be wrong. Do not rely on them for anything important.",
    "Companion tools sit in a grey area. ArcaneMP has no published rule on them, and a server's "
    "own rules may differ. If a server asks you not to use it, please respect that.",
    "You use this tool at your own risk.",
)


def _bullets(layout, title: str, items) -> None:
    head = QLabel(f"<span style='color:{theme.GOLD}; letter-spacing:2px;'>{title.upper()}</span>")
    head.setFont(theme.body_font(14))
    layout.addWidget(head)
    for text in items:
        row = QHBoxLayout()
        row.setSpacing(10)
        dot = QLabel("\u2022")
        dot.setStyleSheet(f"color: {theme.GOLD};")
        dot.setAlignment(Qt.AlignTop)
        lbl = QLabel(text)
        lbl.setWordWrap(True)
        lbl.setFont(theme.body_font(14))
        row.addWidget(dot)
        row.addWidget(lbl, 1)
        layout.addLayout(row)


class _WrapFixMixin:
    """Qt under-sizes word-wrapped labels in dialogs; size them for their real width once shown."""

    def showEvent(self, event):
        super().showEvent(event)
        for lbl in self.findChildren(QLabel):
            if lbl.wordWrap() and lbl.width() > 0:
                lbl.setMinimumHeight(lbl.heightForWidth(lbl.width()))
        self.adjustSize()


def _para(title: str, text: str) -> QLabel:
    lbl = QLabel(
        f"<span style='color:{theme.GOLD}; letter-spacing:2px;'>{title.upper()}</span><br>"
        f"<span style='color:{theme.TEXT};'>{text}</span>"
    )
    lbl.setWordWrap(True)
    lbl.setTextFormat(Qt.RichText)
    lbl.setFont(theme.body_font(14))
    return lbl


class NoticeDialog(_WrapFixMixin, QDialog):
    def __init__(self, parent=None, first_run: bool = True):
        super().__init__(parent)
        theme.load_fonts()
        self.setStyleSheet(theme.stylesheet())
        self.setFont(theme.body_font(14))
        self.setWindowTitle("ArcaneMP Voice Subtitles")
        self.setWindowFlag(Qt.WindowStaysOnTopHint)
        self.setFixedWidth(600)

        v = QVBoxLayout(self)
        v.setContentsMargins(32, 26, 32, 24)
        v.setSpacing(14)
        kicker = QLabel("Before you start")
        kicker.setObjectName("caption")
        kicker.setFont(theme.label_font(11, 3.4))
        title = QLabel("About this tool")
        title.setObjectName("title")
        title.setFont(theme.heading_font(28))
        v.addWidget(kicker)
        v.addWidget(title)
        rule = QLabel()
        rule.setObjectName("goldRule")
        rule.setFixedHeight(1)
        rule.setStyleSheet(f"background: {theme.GOLD_DIM};")
        v.addWidget(rule)
        v.addWidget(_para("What it is", ABOUT))
        v.addWidget(_para("How it works", HOW))
        _bullets(v, "Please know", PLEASE_KNOW)

        buttons = QHBoxLayout()
        buttons.addStretch()
        if first_run:
            quit_btn = QPushButton("Quit")
            quit_btn.setFont(theme.label_font(12, 3.0))
            quit_btn.clicked.connect(self.reject)
            buttons.addWidget(quit_btn)
        ok = QPushButton("I understand" if first_run else "Close")
        ok.setObjectName("primary")
        ok.setFont(theme.label_font(12, 3.0))
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        buttons.addWidget(ok)
        for b in self.findChildren(QPushButton):
            b.setCursor(Qt.PointingHandCursor)
        v.addLayout(buttons)


INGAME_RISKS = (
    "It loads a DLL into Hogwarts Legacy and hooks the game's DirectX 12 output. ArcaneMP "
    "already hooks the same thing for its own overlay, so the two can clash and crash the game.",
    "ArcaneMP checks its build and resources and runs its own protection (HermesGuard). A foreign "
    "DLL in the game process may look like tampering, and a server may kick or ban you for it.",
    "This mode has not been tested against ArcaneMP or every game update. Use it at your own risk, "
    "and only on servers that allow it.",
    "It never reads or changes game memory, never touches your input, and does not hide itself. "
    "Remove it any time from the tray menu, or close the game.",
    "If anything looks wrong, turn it off. The normal overlay works without touching the game.",
)


class IngameRiskDialog(_WrapFixMixin, QDialog):
    """Second, stronger warning shown before in-game mode can be turned on."""

    def __init__(self, parent=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QCheckBox

        theme.load_fonts()
        self.setStyleSheet(theme.stylesheet())
        self.setFont(theme.body_font(14))
        self.setWindowTitle("In-game mode")
        self.setWindowFlag(Qt.WindowStaysOnTopHint)
        self.setFixedWidth(620)

        v = QVBoxLayout(self)
        v.setContentsMargins(32, 26, 32, 24)
        v.setSpacing(14)
        kicker = QLabel("Experimental")
        kicker.setObjectName("caption")
        kicker.setFont(theme.label_font(11, 3.4))
        kicker.setStyleSheet("color: #b5675e;")
        title = QLabel("In-game captions")
        title.setObjectName("title")
        title.setFont(theme.heading_font(28))
        v.addWidget(kicker)
        v.addWidget(title)
        v.addWidget(_para("What changes", "Instead of a window on top of the game, captions are drawn "
                          "inside the game's own picture, so they also show in exclusive fullscreen."))
        _bullets(v, "Risks", INGAME_RISKS)

        self.confirm = QCheckBox("I understand the risks and want to try in-game mode")
        self.confirm.setFont(theme.body_font(14))
        v.addWidget(self.confirm)

        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = QPushButton("Keep it off")
        cancel.setFont(theme.label_font(12, 3.0))
        cancel.clicked.connect(self.reject)
        self.enable = QPushButton("Turn on")
        self.enable.setObjectName("primary")
        self.enable.setFont(theme.label_font(12, 3.0))
        self.enable.setEnabled(False)
        self.enable.clicked.connect(self.accept)
        self.confirm.toggled.connect(self.enable.setEnabled)
        buttons.addWidget(cancel)
        buttons.addWidget(self.enable)
        v.addLayout(buttons)
