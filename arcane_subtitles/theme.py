"""Look and feel: dark navy panels, thin gold lines, serif headings and
spaced-out uppercase labels, to sit alongside the ArcaneMP launcher.

Fonts are bundled under ``fonts/`` (both SIL Open Font License):
Marcellus for headings, Source Sans 3 for body text.
"""

from __future__ import annotations

import zlib
from pathlib import Path

from PySide6.QtGui import QColor, QFont, QFontDatabase

FONT_DIR = Path(__file__).with_name("fonts")
ASSET_DIR = Path(__file__).with_name("assets")

# Palette, matched to the ArcaneMP client's own design tokens.
NAVY_DEEP = "#060a11"
NAVY = "#090e17"  # --base
NAVY_PANEL = "#0e1521"  # --base-lift
LINE = "#1d2736"  # --line
LINE_STRONG = "#2a3547"
GOLD = "#c7b58b"  # --gold
GOLD_BRIGHT = "#ddcca3"
GOLD_DIM = "#6b6149"  # roughly --line-warm on --base
TEXT = "#e8e3d7"  # --ink
TEXT_SOFT = "#a8a598"  # --ink-soft
TEXT_MUTED = "#6f7482"  # --ink-dim
TEXT_FAINT = "#4d5462"  # --ink-faint

HEADING_FAMILY = "Marcellus"
BODY_FAMILY = "Source Sans 3"
_FALLBACK_HEADING = "Georgia"
_FALLBACK_BODY = "Segoe UI"

# Colours handed out to speakers in a crowd: the four house colours first,
# then a few more in the same muted range for bigger crowds.
SPEAKER_PALETTE = (
    "#c7ac63",  # hufflepuff
    "#7e98bd",  # ravenclaw
    "#b5675e",  # gryffindor
    "#6e9e81",  # slytherin
    "#a693c4",
    "#c48a5e",
    "#7fb0aa",
    "#b98aa9",
)

_loaded: dict[str, str] = {}


def load_fonts() -> None:
    """Register the bundled fonts with Qt. Call once after QApplication exists."""
    if _loaded:
        return
    for file in sorted(FONT_DIR.glob("*.ttf")):
        fid = QFontDatabase.addApplicationFont(str(file))
        for fam in QFontDatabase.applicationFontFamilies(fid) if fid >= 0 else []:
            _loaded[fam] = str(file)


def heading_family() -> str:
    return HEADING_FAMILY if HEADING_FAMILY in QFontDatabase.families() else _FALLBACK_HEADING


def body_family() -> str:
    return BODY_FAMILY if BODY_FAMILY in QFontDatabase.families() else _FALLBACK_BODY


def body_font(pixel_size: int = 14, weight: int = 400) -> QFont:
    """Body text. The bundled Source Sans 3 is a variable font, so the weight is
    set on its "wght" axis; QFont.setWeight alone would leave it ExtraLight."""
    f = QFont(body_family())
    f.setPixelSize(pixel_size)
    f.setWeight(QFont.Weight(weight))
    if body_family() == BODY_FAMILY:
        f.setVariableAxis(QFont.Tag("wght"), float(weight))
    return f


def label_font(pixel_size: int = 11, spacing: float = 3.0, weight: int = 600) -> QFont:
    """The spaced-out uppercase caption style ("JOINING", "ADDRESS")."""
    f = body_font(pixel_size, weight)
    f.setLetterSpacing(QFont.AbsoluteSpacing, spacing)
    f.setCapitalization(QFont.AllUppercase)
    return f


def heading_font(pixel_size: int = 26) -> QFont:
    f = QFont(heading_family())
    f.setPixelSize(pixel_size)
    return f


def speaker_color(name: str) -> QColor:
    """A stable colour per speaker, so the same person keeps their colour.

    Labels like "Speaker 3" (from diarization) get palette slot 3, so the
    first four people in a crowd always get the four house colours."""
    key = name.strip().lower()
    tail = key.rsplit(" ", 1)[-1]
    if key.startswith("speaker") and tail.isdigit():
        idx = (int(tail) - 1) % len(SPEAKER_PALETTE)
    else:
        idx = zlib.crc32(key.encode("utf-8")) % len(SPEAKER_PALETTE)
    return QColor(SPEAKER_PALETTE[idx])


def _asset(name: str) -> str:
    return (ASSET_DIR / name).as_posix()


def stylesheet() -> str:
    return f"""
    QWidget {{
        background: {NAVY};
        color: {TEXT};
        selection-background-color: {GOLD_DIM};
        selection-color: {TEXT};
    }}
    QDialog {{ background: {NAVY}; border: 1px solid {LINE_STRONG}; }}
    QLabel {{ background: transparent; }}
    QLabel#hint {{ color: {TEXT_MUTED}; }}
    QLabel#caption {{ color: {TEXT_MUTED}; }}
    QLabel#sectionTitle {{ color: {GOLD}; padding-top: 6px; }}
    QLabel#title {{ color: {TEXT}; }}
    QLabel#value {{ color: {TEXT_MUTED}; min-width: 38px; }}
    QFrame#rule {{ background: {LINE}; max-height: 1px; min-height: 1px; border: none; }}
    QFrame#goldRule {{ background: {GOLD_DIM}; max-height: 1px; min-height: 1px; border: none; }}

    QComboBox, QSpinBox, QDoubleSpinBox, QLineEdit, QFontComboBox {{
        background: {NAVY_PANEL};
        border: 1px solid {LINE_STRONG};
        border-radius: 0;
        padding: 5px 8px;
        min-height: 20px;
        color: {TEXT};
    }}
    QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover, QLineEdit:hover {{ border-color: {GOLD_DIM}; }}
    QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QLineEdit:focus {{ border-color: {GOLD}; }}
    QLineEdit::placeholder {{ color: {TEXT_FAINT}; }}
    QComboBox::drop-down {{ border: none; width: 22px; }}
    QComboBox::down-arrow {{ image: url({_asset("chevron-down.svg")}); width: 10px; height: 6px; margin-right: 8px; }}
    QComboBox QAbstractItemView {{
        background: {NAVY_PANEL};
        border: 1px solid {GOLD_DIM};
        selection-background-color: {LINE_STRONG};
        selection-color: {GOLD_BRIGHT};
        outline: 0;
    }}
    QComboBox QAbstractItemView::item:disabled {{ color: {TEXT_FAINT}; }}
    QSpinBox::up-button, QDoubleSpinBox::up-button,
    QSpinBox::down-button, QDoubleSpinBox::down-button {{
        background: transparent; border: none; width: 18px;
    }}
    QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{ image: url({_asset("chevron-up.svg")}); width: 8px; height: 5px; }}
    QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{ image: url({_asset("chevron-down.svg")}); width: 8px; height: 5px; }}

    QSlider::groove:horizontal {{ height: 2px; background: {LINE_STRONG}; }}
    QSlider::sub-page:horizontal {{ background: {GOLD}; }}
    QSlider::handle:horizontal {{
        background: {NAVY}; border: 1px solid {GOLD};
        width: 12px; height: 12px; margin: -6px 0; border-radius: 6px;
    }}
    QSlider::handle:horizontal:hover {{ background: {GOLD}; }}

    QCheckBox {{ background: transparent; spacing: 8px; }}
    QCheckBox::indicator {{ width: 14px; height: 14px; border: 1px solid {GOLD_DIM}; background: {NAVY_PANEL}; }}
    QCheckBox::indicator:checked {{ background: {GOLD}; border-color: {GOLD}; image: url({_asset("check.svg")}); }}

    QPushButton {{
        background: transparent;
        border: 1px solid {GOLD_DIM};
        color: {TEXT};
        padding: 9px 22px;
    }}
    QPushButton:hover {{ border-color: {GOLD}; color: {GOLD_BRIGHT}; }}
    QPushButton:pressed {{ background: {NAVY_PANEL}; }}
    QPushButton#primary {{ border-color: {GOLD}; color: {GOLD_BRIGHT}; }}
    QPushButton#primary:hover {{ background: {GOLD}; color: {NAVY_DEEP}; }}
    QPushButton#quiet {{ border-color: {LINE_STRONG}; color: {TEXT_MUTED}; }}
    QPushButton#swatch {{ padding: 0; min-width: 44px; min-height: 22px; }}

    QScrollBar:vertical {{ background: {NAVY}; width: 8px; }}
    QScrollBar::handle:vertical {{ background: {LINE_STRONG}; min-height: 30px; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}

    QMenu {{
        background: {NAVY};
        border: 1px solid {GOLD_DIM};
        padding: 6px 0;
    }}
    QMenu::item {{ padding: 7px 26px 7px 18px; background: transparent; color: {TEXT}; }}
    QMenu::item:selected {{ background: {NAVY_PANEL}; color: {GOLD_BRIGHT}; }}
    QMenu::separator {{ height: 1px; background: {LINE}; margin: 6px 12px; }}
    QMenu::indicator {{ width: 10px; height: 10px; margin-left: 4px; border: 1px solid {GOLD_DIM}; }}
    QMenu::indicator:checked {{ background: {GOLD}; }}

    QToolTip {{ background: {NAVY_PANEL}; color: {TEXT}; border: 1px solid {GOLD_DIM}; padding: 4px; }}
    """
