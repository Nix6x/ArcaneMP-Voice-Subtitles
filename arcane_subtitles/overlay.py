"""The transparent, click-through, always-on-top subtitle window."""

from __future__ import annotations

import sys
import time
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRect, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from . import theme
from .lines import SubtitleBuffer, SubtitleLine
from .settings import Settings

PREVIEW_LINES = (
    ("Speaker 1", "This is how subtitles will look over the game."),
    ("Speaker 2", "Each voice gets its own colour and keeps it."),
)

Row = list  # list of words


@dataclass
class _Block:
    line: SubtitleLine
    rows: list[Row]
    header: str  # speaker name, upper-cased when drawn ("" for none)
    tag: str  # "crosstalk" or ""
    color: QColor  # speaker colour
    width: float = 0.0
    height: float = 0.0


class OverlayWindow(QWidget):
    """Draws subtitle lines over whatever is on screen and ignores the mouse.

    Mouse clicks and key presses pass straight through to the game underneath.
    The game has to run in windowed or borderless windowed mode; exclusive
    fullscreen hides every other window, this one included.

    Each line is a dark panel with a hairline gold border. When a speaker is
    known, a small spaced-out caption with their name sits above the text, and
    a coloured bar on the left marks whose line it is (solid while they are
    still talking).
    """

    TICK_MS = 50
    PAD_X = 18  # padding inside each panel, at font size 28
    PAD_Y = 9
    HEADER_GAP = 3
    LINE_GAP = 8
    BAR_W = 3

    def __init__(self, settings: Settings, clock=time.monotonic):
        super().__init__(None)
        theme.load_fonts()
        self._clock = clock
        self.settings = settings.validated()
        self.buffer = SubtitleBuffer(
            self.settings.max_lines, self.settings.line_duration_s, clock, self.settings.merge_speakers
        )
        self._preview = False
        self._blocks: list[_Block] = []
        self._name_resolver = lambda speaker: ""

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

    def push(
        self, text: str, speaker: str = "", id: str | None = None, final: bool = True, crosstalk=None
    ) -> SubtitleLine | None:
        line = self.buffer.push(text, speaker=speaker, id=id, final=final, crosstalk=crosstalk)
        self._relayout()
        return line

    def set_name_resolver(self, resolver) -> None:
        """resolver(voice_label) -> player name or ''. Names replace "Speaker 2" in headers."""
        self._name_resolver = resolver
        self._relayout()

    def display_speaker(self, speaker: str) -> str:
        return (self._name_resolver(speaker) if speaker else "") or speaker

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
        self.buffer.set_limits(self.settings.max_lines, self.settings.line_duration_s, self.settings.merge_speakers)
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

    def _scale(self) -> float:
        return self.settings.font_size / 28.0

    def _font(self) -> QFont:
        if self.settings.font_family in (theme.BODY_FAMILY, theme.body_family()):
            return theme.body_font(self.settings.font_size, 600)
        f = QFont(self.settings.font_family)
        f.setPixelSize(self.settings.font_size)
        f.setWeight(QFont.DemiBold)
        return f

    def _header_font(self) -> QFont:
        size = max(11, round(self.settings.font_size * 0.5))
        return theme.label_font(size, spacing=size * 0.25, weight=700)

    def _screen_rect(self) -> QRect:
        screens = QGuiApplication.screens()
        if not screens:
            return QRect(0, 0, 1920, 1080)
        idx = self.settings.screen_index
        screen = screens[idx] if idx < len(screens) else QGuiApplication.primaryScreen()
        return screen.geometry()

    def _speaker_color(self, speaker: str) -> QColor:
        if self.settings.color_per_speaker and speaker:
            return theme.speaker_color(speaker)
        return QColor(self.settings.speaker_color)

    def _relayout(self) -> None:
        s = self.settings
        screen = self._screen_rect()
        k = self._scale()
        fm = QFontMetricsF(self._font())
        hfm = QFontMetricsF(self._header_font())
        pad_x, pad_y = self.PAD_X * k, self.PAD_Y * k
        max_text_w = screen.width() * s.max_width_pct / 100.0 - 2 * pad_x

        self._blocks = []
        for line in self.buffer.visible():
            rows = _wrap(line.display_text.split(" "), fm, max_text_w)
            if len(rows) > s.max_rows_per_line:
                # Keep the newest words; the oldest scroll off the top.
                rows = rows[-s.max_rows_per_line :]
                rows[0] = ["\u2026" + rows[0][0]] + rows[0][1:]
            tag = "crosstalk" if (s.show_crosstalk and line.crosstalk) else ""
            block = _Block(line, rows, self.display_speaker(line.speaker), tag, self._speaker_color(line.speaker))
            text_w = max((_row_width(r, fm) for r in rows), default=0)
            head_w = _header_width(block, hfm)
            block.width = max(text_w, head_w) + 2 * pad_x
            block.height = len(rows) * fm.height() + 2 * pad_y
            if block.header or block.tag:
                block.height += hfm.height() + self.HEADER_GAP * k
            self._blocks.append(block)

        content_h = sum(b.height for b in self._blocks) + max(0, len(self._blocks) - 1) * self.LINE_GAP * k
        h = max(1, int(content_h + 2 * s.outline_width + 4))

        margin = screen.height() * s.vertical_margin_pct / 100.0
        if s.anchor == "top":
            y = screen.top() + margin
        else:
            y = screen.bottom() + 1 - margin - h
        y = max(screen.top(), min(int(y), screen.bottom() + 1 - h))
        self.setGeometry(QRect(screen.left(), y, screen.width(), h))

        if self._blocks:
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
        k = self._scale()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setRenderHint(QPainter.TextAntialiasing)
        p.setCompositionMode(QPainter.CompositionMode_Source)
        p.fillRect(self.rect(), Qt.transparent)
        p.setCompositionMode(QPainter.CompositionMode_SourceOver)

        font, hfont = self._font(), self._header_font()
        fm, hfm = QFontMetricsF(font), QFontMetricsF(hfont)
        pad_x, pad_y = self.PAD_X * k, self.PAD_Y * k
        outline = QPen(QColor(0, 0, 0, 220), s.outline_width * 2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        text_color = QColor(s.text_color)
        width = self.width()
        margin_x = width * (100 - s.max_width_pct) / 200.0
        bar_w = max(2.0, self.BAR_W * k)

        y = 2.0 + s.outline_width
        for b in self._blocks:
            p.setOpacity(self._line_opacity(b.line))
            if s.alignment == "left":
                box_x = margin_x
            elif s.alignment == "right":
                box_x = width - margin_x - b.width
            else:
                box_x = (width - b.width) / 2
            box = QRectF(box_x, y, b.width, b.height)

            # Panel: deep navy with a hairline warm-gold border.
            if s.background_opacity > 0:
                bg = QColor(theme.NAVY)
                bg.setAlphaF(s.background_opacity)
                border = QColor(theme.GOLD)
                border.setAlphaF(min(1.0, 0.18 + 0.25 * s.background_opacity))
                p.setPen(QPen(border, 1))
                p.setBrush(bg)
                p.drawRect(box.adjusted(0.5, 0.5, -0.5, -0.5))
            # Speaker bar: solid while they are still talking, faded once done.
            if b.header:
                bar = QColor(b.color)
                bar.setAlphaF(1.0 if not b.line.final else 0.45)
                p.fillRect(QRectF(box_x, y, bar_w, b.height), bar)

            ty = y + pad_y
            if b.header or b.tag:
                _draw_header(p, b, hfont, hfm, box_x, ty, b.width, pad_x, s.alignment)
                ty += hfm.height() + self.HEADER_GAP * k

            for row in b.rows:
                row_w = _row_width(row, fm)
                if s.alignment == "left":
                    x = box_x + pad_x
                elif s.alignment == "right":
                    x = box_x + b.width - pad_x - row_w
                else:
                    x = box_x + (b.width - row_w) / 2
                path = QPainterPath()
                path.addText(QPointF(x, ty + fm.ascent()), font, " ".join(row))
                if s.outline_width > 0:
                    p.strokePath(path, outline)
                p.fillPath(path, text_color)
                ty += fm.height()
            y += b.height + self.LINE_GAP * k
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



def _header_parts(b: _Block) -> list[tuple[str, str]]:
    parts = []
    if b.header:
        parts.append(("name", b.header))
    if b.tag:
        if parts:
            parts.append(("sep", "\u00b7"))
        parts.append(("tag", b.tag))
    return parts


def _header_width(b: _Block, hfm: QFontMetricsF) -> float:
    parts = _header_parts(b)
    gap = hfm.horizontalAdvance(" ") * 2
    return sum(hfm.horizontalAdvance(t.upper()) for _, t in parts) + gap * max(0, len(parts) - 1)


def _draw_header(p: QPainter, b: _Block, hfont: QFont, hfm: QFontMetricsF, box_x, y, box_w, pad_x, align):
    w = _header_width(b, hfm)
    if align == "left":
        x = box_x + pad_x
    elif align == "right":
        x = box_x + box_w - pad_x - w
    else:
        x = box_x + (box_w - w) / 2
    gap = hfm.horizontalAdvance(" ") * 2
    p.setFont(hfont)
    for kind, text in _header_parts(b):
        p.setPen(b.color.lighter(135) if kind == "name" else QColor(theme.TEXT_SOFT))
        p.drawText(QPointF(x, y + hfm.ascent()), text)  # font capitalises it
        x += hfm.horizontalAdvance(text.upper()) + gap


def _wrap(words, fm: QFontMetricsF, max_w: float) -> list[Row]:
    """Greedy word wrap into rows no wider than max_w."""
    space_w = fm.horizontalAdvance(" ")
    rows, row, row_w = [], [], 0.0
    for word in words:
        if not word:
            continue
        w = fm.horizontalAdvance(word)
        needed = w if not row else row_w + space_w + w
        if row and needed > max_w:
            rows.append(row)
            row, needed = [], w
        row.append(word)
        row_w = needed
    if row:
        rows.append(row)
    return rows


def _row_width(row: Row, fm: QFontMetricsF) -> float:
    return fm.horizontalAdvance(" ".join(row))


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
