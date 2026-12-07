"""The transparent, click-through, always-on-top subtitle window."""

from __future__ import annotations

import sys
import time

from PySide6.QtCore import QPointF, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from .lines import SubtitleBuffer, SubtitleLine
from .settings import Settings

PREVIEW_LINES = (
    ("Seren", "This is how subtitles will look over the game."),
    ("", "Drag the settings sliders to move them or change the size."),
)


class OverlayWindow(QWidget):
    """Draws subtitle lines over whatever is on screen and ignores the mouse.

    Mouse clicks and key presses pass straight through to the game underneath.
    The game has to run in windowed or borderless windowed mode; exclusive
    fullscreen hides every other window, this one included.
    """

    TICK_MS = 50
    PAD_X = 18  # padding inside the box behind each line, at font size 28
    PAD_Y = 6
    LINE_GAP = 6

    def __init__(self, settings: Settings, clock=time.monotonic):
        super().__init__(None)
        self._clock = clock
        self.settings = settings.validated()
        self.buffer = SubtitleBuffer(self.settings.max_lines, self.settings.line_duration_s, clock)
        self._preview = False
        self._layout: list[tuple[SubtitleLine, list[list[tuple[str, QColor]]]]] = []

        self.setWindowTitle("ArcaneMP Subtitles")
        self.setWindowFlags(
            Qt.FramelessWindowHint
            | Qt.WindowStaysOnTopHint
            | Qt.Tool  # no taskbar button
            | Qt.WindowTransparentForInput  # click-through
            | Qt.WindowDoesNotAcceptFocus
            | Qt.NoDropShadowWindowHint
        )
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setFocusPolicy(Qt.NoFocus)

        self._tick = QTimer(self)
        self._tick.setInterval(self.TICK_MS)
        self._tick.timeout.connect(self._on_tick)

        # Some games re-assert their own z-order; put ourselves back on top now and then.
        self._topmost = QTimer(self)
        self._topmost.setInterval(2000)
        self._topmost.timeout.connect(self._reassert_topmost)

        self.apply_settings(self.settings)

    # ---- public API -------------------------------------------------------

    def push(self, text: str, speaker: str = "", id: str | None = None, final: bool = True) -> None:
        self.buffer.push(text, speaker=speaker, id=id, final=final)
        self._relayout()

    def clear(self) -> None:
        self.buffer.clear()
        self._relayout()

    def set_preview(self, on: bool) -> None:
        """Show sample lines that stay up while the user adjusts settings."""
        self._preview = on
        for i, (speaker, text) in enumerate(PREVIEW_LINES):
            self.buffer.push(text if on else "", speaker=speaker, id=f"__preview{i}", final=False)
        self._relayout()

    def apply_settings(self, settings: Settings) -> None:
        self.settings = settings.validated()
        self.buffer.set_limits(self.settings.max_lines, self.settings.line_duration_s)
        self._relayout()

    def showEvent(self, event):
        super().showEvent(event)
        _make_click_through(self)
        self._reassert_topmost()
        self._topmost.start()

    def hideEvent(self, event):
        self._topmost.stop()
        super().hideEvent(event)

    # ---- layout -----------------------------------------------------------

    def _font(self) -> QFont:
        f = QFont(self.settings.font_family)
        f.setPixelSize(self.settings.font_size)
        f.setWeight(QFont.DemiBold)
        return f

    def _scale(self) -> float:
        return self.settings.font_size / 28.0

    def _screen_rect(self) -> QRect:
        screens = QGuiApplication.screens()
        if not screens:
            return QRect(0, 0, 1920, 1080)
        idx = self.settings.screen_index
        screen = screens[idx] if idx < len(screens) else QGuiApplication.primaryScreen()
        return screen.geometry()

    def _relayout(self) -> None:
        s = self.settings
        screen = self._screen_rect()
        fm = QFontMetricsF(self._font())
        max_text_w = screen.width() * s.max_width_pct / 100.0 - 2 * self.PAD_X * self._scale()
        text_color = QColor(s.text_color)
        speaker_color = QColor(s.speaker_color)

        self._layout = []
        for line in self.buffer.visible():
            tokens = []
            if line.speaker:
                tokens.append((f"{line.speaker}:", speaker_color))
            tokens += [(w, text_color) for w in line.text.split(" ") if w]
            self._layout.append((line, _wrap(tokens, fm, max_text_w)))

        rows = sum(len(rows) for _, rows in self._layout)
        line_h = fm.height()
        pad_y = self.PAD_Y * self._scale()
        content_h = rows * line_h + len(self._layout) * 2 * pad_y + max(0, len(self._layout) - 1) * self.LINE_GAP
        h = max(1, int(content_h + 2 * s.outline_width + 4))

        margin = screen.height() * s.vertical_margin_pct / 100.0
        if s.anchor == "top":
            y = screen.top() + margin
        else:
            y = screen.bottom() + 1 - margin - h
        y = max(screen.top(), min(int(y), screen.bottom() + 1 - h))
        self.setGeometry(QRect(screen.left(), y, screen.width(), h))

        if self.buffer.visible():
            if not self._tick.isActive():
                self._tick.start()
        else:
            self._tick.stop()
        self.update()

    # ---- painting ---------------------------------------------------------

    def _on_tick(self) -> None:
        if self.buffer.expire():
            self._relayout()
        elif self._fading():
            self.update()
        if not self.buffer.visible():
            self._tick.stop()

    def _fading(self) -> bool:
        now = self._clock()
        fade_s = self.settings.fade_ms / 1000.0
        for line in self.buffer.visible():
            end = line.expires_at(self.settings.line_duration_s)
            if end is not None and end - now < fade_s:
                return True
        return False

    def _line_opacity(self, line: SubtitleLine) -> float:
        end = line.expires_at(self.settings.line_duration_s)
        fade_s = self.settings.fade_ms / 1000.0
        if end is None or fade_s <= 0:
            return 1.0
        return max(0.0, min(1.0, (end - self._clock()) / fade_s))

    def paintEvent(self, event):
        s = self.settings
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        p.setCompositionMode(QPainter.CompositionMode_Source)
        p.fillRect(self.rect(), Qt.transparent)
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)

        font = self._font()
        fm = QFontMetricsF(font)
        line_h = fm.height()
        space_w = fm.horizontalAdvance(" ")
        pad_x = self.PAD_X * self._scale()
        pad_y = self.PAD_Y * self._scale()
        outline = QPen(QColor(0, 0, 0, 230), s.outline_width * 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        width = self.width()
        margin_x = width * (100 - s.max_width_pct) / 200.0

        y = 2.0 + s.outline_width
        for line, rows in self._layout:
            opacity = self._line_opacity(line)
            p.setOpacity(opacity)
            row_widths = [_row_width(r, fm, space_w) for r in rows]
            box_w = max(row_widths, default=0) + 2 * pad_x
            box_h = len(rows) * line_h + 2 * pad_y
            if s.alignment == "left":
                box_x = margin_x
            elif s.alignment == "right":
                box_x = width - margin_x - box_w
            else:
                box_x = (width - box_w) / 2
            if s.background_opacity > 0:
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(0, 0, 0, int(255 * s.background_opacity)))
                p.drawRoundedRect(QRectF(box_x, y, box_w, box_h), 8 * self._scale(), 8 * self._scale())

            ty = y + pad_y
            for row, row_w in zip(rows, row_widths):
                if s.alignment == "left":
                    x = box_x + pad_x
                elif s.alignment == "right":
                    x = box_x + box_w - pad_x - row_w
                else:
                    x = box_x + (box_w - row_w) / 2
                for word, color in row:
                    path = QPainterPath()
                    path.addText(QPointF(x, ty + fm.ascent()), font, word)
                    if s.outline_width > 0:
                        p.strokePath(path, outline)
                    p.fillPath(path, color)
                    x += fm.horizontalAdvance(word) + space_w
                ty += line_h
            y += box_h + self.LINE_GAP
        p.end()

    # ---- Windows specifics ------------------------------------------------

    def _reassert_topmost(self) -> None:
        if sys.platform != "win32" or not self.isVisible():
            return
        import ctypes
        from ctypes import wintypes

        HWND_TOPMOST = -1
        SWP_NOMOVE, SWP_NOSIZE, SWP_NOACTIVATE = 0x0002, 0x0001, 0x0010
        set_pos = ctypes.windll.user32.SetWindowPos
        set_pos.argtypes = [wintypes.HWND, wintypes.HWND] + [ctypes.c_int] * 4 + [wintypes.UINT]
        set_pos(
            int(self.winId()), HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE
        )


def _wrap(tokens, fm: QFontMetricsF, max_w: float):
    """Greedy word wrap of (word, color) tokens into rows no wider than max_w."""
    space_w = fm.horizontalAdvance(" ")
    rows, row, row_w = [], [], 0.0
    for word, color in tokens:
        w = fm.horizontalAdvance(word)
        needed = w if not row else row_w + space_w + w
        if row and needed > max_w:
            rows.append(row)
            row, row_w = [], 0.0
            needed = w
        row.append((word, color))
        row_w = needed
    if row:
        rows.append(row)
    return rows


def _row_width(row, fm: QFontMetricsF, space_w: float) -> float:
    return sum(fm.horizontalAdvance(w) for w, _ in row) + space_w * max(0, len(row) - 1)


def _make_click_through(widget: QWidget) -> None:
    """Belt and braces on Windows: Qt sets WS_EX_TRANSPARENT for
    WindowTransparentForInput, but set the extended styles directly as well so
    clicks always reach the game and the overlay never takes focus."""
    if sys.platform != "win32":
        return
    import ctypes

    GWL_EXSTYLE = -20
    WS_EX_LAYERED = 0x00080000
    WS_EX_TRANSPARENT = 0x00000020
    WS_EX_TOOLWINDOW = 0x00000080
    WS_EX_NOACTIVATE = 0x08000000
    WS_EX_TOPMOST = 0x00000008
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    get = getattr(user32, "GetWindowLongPtrW", user32.GetWindowLongW)
    set_ = getattr(user32, "SetWindowLongPtrW", user32.SetWindowLongW)
    get.argtypes = [wintypes.HWND, ctypes.c_int]
    get.restype = ctypes.c_ssize_t
    set_.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
    set_.restype = ctypes.c_ssize_t
    hwnd = int(widget.winId())
    style = get(hwnd, GWL_EXSTYLE)
    set_(
        hwnd,
        GWL_EXSTYLE,
        style | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_TOPMOST,
    )
