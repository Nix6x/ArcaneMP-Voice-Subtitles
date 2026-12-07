"""Settings window. Overlay changes show live; Save keeps them, Cancel puts things back."""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFontComboBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from . import theme
from .notice import INGAME_NOTICE_VERSION
from .settings import ALIGNMENTS, ANCHORS, WHISPER_COMPUTE_TYPES, WHISPER_MODELS, Settings

# Rough guide shown under the model picker. Sizes are faster-whisper int8/fp16
# ballparks, not promises.
MODEL_HINTS = {
    "tiny": "Fastest, least accurate. Fine on any CPU. ~75 MB.",
    "base": "Very fast, a bit more accurate. Good CPU choice. ~150 MB.",
    "small": "Good balance. Real-time on most modern CPUs. ~500 MB.",
    "medium": "More accurate, slow on CPU. GPU recommended. ~1.5 GB.",
    "large-v3": "Most accurate, needs a GPU with about 4 GB+ VRAM. ~3 GB.",
    "large-v3-turbo": "Near large-v3 accuracy, much faster. GPU recommended. ~1.6 GB.",
    "distil-large-v3": "Fast distilled large model, English only. GPU recommended. ~1.5 GB.",
}

DEVICE_LABELS = {
    "auto": "Auto (GPU if available)",
    "cpu": "CPU",
    "cuda": "GPU (NVIDIA CUDA)",
}


def detect_cuda_devices() -> int | None:
    """Number of CUDA GPUs CTranslate2 can see, or None if it isn't installed."""
    try:
        import ctranslate2  # type: ignore
    except Exception:
        return None
    try:
        return int(ctranslate2.get_cuda_device_count())
    except Exception:
        return 0


class ColorButton(QPushButton):
    colorChanged = Signal(str)

    def __init__(self, color: str, parent=None):
        super().__init__(parent)
        self.setObjectName("swatch")
        self.setCursor(Qt.PointingHandCursor)
        self.clicked.connect(self._pick)
        self.set_color(color)

    def color(self) -> str:
        return self._color

    def set_color(self, color: str) -> None:
        self._color = QColor(color).name()
        self.setStyleSheet(f"QPushButton#swatch {{ background: {self._color}; }}")

    def _pick(self) -> None:
        c = QColorDialog.getColor(QColor(self._color), self.window(), "Pick a colour")
        if c.isValid():
            self.set_color(c.name())
            self.colorChanged.emit(self._color)


def _slider(lo: int, hi: int) -> QSlider:
    s = QSlider(Qt.Horizontal)
    s.setRange(lo, hi)
    s.setCursor(Qt.PointingHandCursor)
    return s


def _rule(gold: bool = False) -> QFrame:
    f = QFrame()
    f.setObjectName("goldRule" if gold else "rule")
    return f


def _caption(text: str) -> QLabel:
    lbl = QLabel(text)
    lbl.setObjectName("caption")
    lbl.setFont(theme.label_font(11, 2.6))
    return lbl


def _hint(text: str = "") -> QLabel:
    lbl = QLabel(text)
    lbl.setObjectName("hint")
    lbl.setFont(theme.body_font(12))
    lbl.setWordWrap(True)
    return lbl


class _Section(QWidget):
    """A titled block: spaced gold caption, hairline, then a form."""

    def __init__(self, title: str):
        super().__init__()
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(8)
        head = QLabel(title)
        head.setObjectName("sectionTitle")
        head.setFont(theme.label_font(12, 3.2))
        v.addWidget(head)
        v.addWidget(_rule())
        self.form = QFormLayout()
        self.form.setLabelAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        self.form.setHorizontalSpacing(16)
        self.form.setVerticalSpacing(10)
        v.addLayout(self.form)

    def row(self, label: str, field) -> None:
        self.form.addRow(_caption(label) if label else QLabel(""), field)


def _with_value(slider: QSlider) -> tuple[QHBoxLayout, QLabel]:
    row = QHBoxLayout()
    value = QLabel()
    value.setObjectName("value")
    value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
    row.addWidget(slider, 1)
    row.addWidget(value)
    return row, value


class SettingsDialog(QDialog):
    """Emits ``previewChanged`` on every edit and ``saved`` when Save is pressed."""

    previewChanged = Signal(object)  # Settings
    saved = Signal(object)  # Settings

    def __init__(self, settings: Settings, parent: QWidget | None = None, cuda_devices: int | None = -1):
        super().__init__(parent)
        theme.load_fonts()
        self.setStyleSheet(theme.stylesheet())
        self.setFont(theme.body_font(14))
        self.setWindowTitle("ArcaneMP Voice Subtitles – Settings")
        self.setWindowFlag(Qt.WindowStaysOnTopHint)
        self._original = settings.validated()
        self._building = True
        self._cuda = detect_cuda_devices() if cuda_devices == -1 else cuda_devices

        root = QVBoxLayout(self)
        root.setContentsMargins(32, 26, 32, 24)
        root.setSpacing(18)

        # Header, in the launcher's "small spaced caption over a big serif title" style.
        kicker = QLabel("ArcaneMP · Voice subtitles")
        kicker.setObjectName("caption")
        kicker.setFont(theme.label_font(11, 3.4))
        title = QLabel("Subtitle Settings")
        title.setObjectName("title")
        title.setFont(theme.heading_font(30))
        sub = _hint("Changes show live over the game. Save keeps them, Cancel puts things back.")
        head = QVBoxLayout()
        head.setSpacing(2)
        head.addWidget(kicker)
        head.addWidget(title)
        head.addSpacing(4)
        head.addWidget(sub)
        root.addLayout(head)
        root.addWidget(_rule(gold=True))

        cols = QHBoxLayout()
        cols.setSpacing(36)
        left, right = QVBoxLayout(), QVBoxLayout()
        left.setSpacing(22)
        right.setSpacing(22)
        left.addWidget(self._build_text_section())
        left.addWidget(self._build_position_section())
        left.addWidget(self._build_mode_section())
        left.addStretch()
        right.addWidget(self._build_timing_section())
        right.addWidget(self._build_whisper_section())
        right.addStretch()
        cols.addLayout(left, 1)
        cols.addLayout(right, 1)
        root.addLayout(cols)

        root.addWidget(_rule())
        buttons = QHBoxLayout()
        self.defaults_btn = QPushButton("Restore defaults")
        self.defaults_btn.setObjectName("quiet")
        self.cancel_btn = QPushButton("Cancel")
        self.save_btn = QPushButton("Save")
        self.save_btn.setObjectName("primary")
        self.save_btn.setDefault(True)
        for b in (self.defaults_btn, self.cancel_btn, self.save_btn):
            b.setFont(theme.label_font(12, 3.0))
            b.setCursor(Qt.PointingHandCursor)
        buttons.addWidget(self.defaults_btn)
        buttons.addStretch()
        buttons.addWidget(self.cancel_btn)
        buttons.addWidget(self.save_btn)
        root.addLayout(buttons)

        self.defaults_btn.clicked.connect(lambda: self.load(Settings()))
        self.cancel_btn.clicked.connect(self.reject)
        self.save_btn.clicked.connect(self.accept)

        # Style sheets reset fonts on some widgets; give inputs the body font explicitly.
        for kind in (QComboBox, QSpinBox, QDoubleSpinBox, QLineEdit, QCheckBox):
            for w in self.findChildren(kind):
                w.setFont(theme.body_font(14))

        self.load(self._original)
        self._building = False
        self.setMinimumWidth(860)
        # Wrapped hint text makes Qt underestimate the height; use the full hint.
        self.resize(860, self.layout().totalHeightForWidth(860))

    # ---- sections ---------------------------------------------------------

    def _build_text_section(self) -> QWidget:
        sec = _Section("Text")
        self.font_family = QFontComboBox()
        self.font_size = QSpinBox()
        self.font_size.setRange(10, 96)
        self.font_size.setSuffix(" px")
        self.text_color = ColorButton(theme.TEXT)
        self.speaker_color = ColorButton(theme.GOLD)
        self.color_per_speaker = QCheckBox("A colour per speaker")
        self.outline_width = QSpinBox()
        self.outline_width.setRange(0, 8)
        self.outline_width.setSuffix(" px")
        self.bg_opacity = _slider(0, 100)
        bg_row, self.bg_opacity_label = _with_value(self.bg_opacity)

        colors = QHBoxLayout()
        colors.addWidget(_caption("Words"))
        colors.addWidget(self.text_color)
        colors.addSpacing(14)
        colors.addWidget(_caption("Names"))
        colors.addWidget(self.speaker_color)
        colors.addStretch()
        sec.row("Font", self.font_family)
        sec.row("Size", self.font_size)
        sec.row("Colours", colors)
        sec.row("", self.color_per_speaker)
        sec.row("Outline", self.outline_width)
        sec.row("Panel", bg_row)

        self.font_family.currentFontChanged.connect(self._changed)
        self.font_size.valueChanged.connect(self._changed)
        self.text_color.colorChanged.connect(self._changed)
        self.speaker_color.colorChanged.connect(self._changed)
        self.color_per_speaker.toggled.connect(self._changed)
        self.outline_width.valueChanged.connect(self._changed)
        self.bg_opacity.valueChanged.connect(self._changed)
        return sec

    def _build_position_section(self) -> QWidget:
        sec = _Section("Position")
        self.screen = QComboBox()
        for i, sc in enumerate(QGuiApplication.screens()):
            geo = sc.geometry()
            label = f"{i + 1}: {sc.name()} ({geo.width()}×{geo.height()})"
            if sc == QGuiApplication.primaryScreen():
                label += " – primary"
            self.screen.addItem(label, i)
        self.anchor = QComboBox()
        for a in ANCHORS:
            self.anchor.addItem(a.capitalize() + " of screen", a)
        self.alignment = QComboBox()
        for a in ALIGNMENTS:
            self.alignment.addItem(a.capitalize(), a)
        self.margin = _slider(0, 90)
        m_row, self.margin_label = _with_value(self.margin)
        self.max_width = _slider(20, 100)
        w_row, self.max_width_label = _with_value(self.max_width)
        sec.row("Monitor", self.screen)
        sec.row("Anchor", self.anchor)
        sec.row("From edge", m_row)
        sec.row("Align", self.alignment)
        sec.row("Max width", w_row)

        for w in (self.screen, self.anchor, self.alignment):
            w.currentIndexChanged.connect(self._changed)
        self.margin.valueChanged.connect(self._changed)
        self.max_width.valueChanged.connect(self._changed)
        return sec

    def _build_timing_section(self) -> QWidget:
        sec = _Section("Timing & crowds")
        self.duration = QDoubleSpinBox()
        self.duration.setRange(1.0, 60.0)
        self.duration.setSingleStep(0.5)
        self.duration.setSuffix(" s")
        self.max_lines = QSpinBox()
        self.max_lines.setRange(1, 10)
        self.max_lines.setSuffix(" at once")
        self.max_rows = QSpinBox()
        self.max_rows.setRange(1, 10)
        self.max_rows.setSuffix(" rows max")
        self.fade = QSpinBox()
        self.fade.setRange(0, 3000)
        self.fade.setSingleStep(100)
        self.fade.setSuffix(" ms")
        self.merge_speakers = QCheckBox("One line per speaker")
        self.merge_speakers.setToolTip("When someone keeps talking, their new words extend their own line.")
        self.show_crosstalk = QCheckBox("Tag crosstalk")
        self.show_crosstalk.setToolTip("Mark lines where people are talking over each other.")
        checks = QHBoxLayout()
        checks.addWidget(self.merge_speakers)
        checks.addSpacing(10)
        checks.addWidget(self.show_crosstalk)
        checks.addStretch()
        sec.row("Stays for", self.duration)
        sec.row("Fade out", self.fade)
        sec.row("Speakers", self.max_lines)
        sec.row("Each line", self.max_rows)
        sec.row("", checks)
        self.duration.valueChanged.connect(self._changed)
        self.max_lines.valueChanged.connect(self._changed)
        self.max_rows.valueChanged.connect(self._changed)
        self.fade.valueChanged.connect(self._changed)
        self.merge_speakers.toggled.connect(self._changed)
        self.show_crosstalk.toggled.connect(self._changed)
        return sec

    def _build_whisper_section(self) -> QWidget:
        sec = _Section("Listening")
        self.audio_source = QComboBox()
        self.audio_source.addItem("Hogwarts Legacy only", "game")
        self.audio_source.addItem("Everything you hear", "system")
        self.live_captions = QCheckBox("Show words while people talk")
        self.tell_voices_apart = QCheckBox("Tell voices apart")
        tip = _hint("Tip: turn on Mute all game sound in ArcaneMP. Voice chat keeps playing.")
        sec.row("Listen to", self.audio_source)
        sec.row("", self.live_captions)
        sec.row("", self.tell_voices_apart)
        sec.row("", tip)
        self.audio_source.currentIndexChanged.connect(self._changed)
        self.live_captions.toggled.connect(self._changed)
        self.tell_voices_apart.toggled.connect(self._changed)

        self.model = QComboBox()
        for m in WHISPER_MODELS:
            self.model.addItem(m, m)
        self.model_hint = _hint()
        self.device = QComboBox()
        for key, label in DEVICE_LABELS.items():
            self.device.addItem(label, key)
        self.compute_type = QComboBox()
        for c in WHISPER_COMPUTE_TYPES:
            self.compute_type.addItem("Auto" if c == "auto" else c, c)
        self.language = QLineEdit()
        self.language.setPlaceholderText("blank = auto-detect")
        self.language.setMaxLength(8)
        self.gpu_status = _hint()
        sec.row("Whisper model", self.model)
        sec.row("", self.model_hint)
        sec.row("Run on", self.device)
        sec.row("", self.gpu_status)
        sec.row("Precision", self.compute_type)
        sec.row("Language", self.language)

        self.model.currentIndexChanged.connect(self._changed)
        self.device.currentIndexChanged.connect(self._changed)
        self.compute_type.currentIndexChanged.connect(self._changed)
        self.language.textChanged.connect(self._changed)
        return sec

    def _build_mode_section(self) -> QWidget:
        sec = _Section("In the game")
        self.nametag_captions = QCheckBox("Captions above the speaker's nametag")
        self.nametag_captions.toggled.connect(self._changed)
        sec.row("", self.nametag_captions)
        sec.row("", _hint("Works on servers that run the voice-subtitles resource. Uses ArcaneMP's own "
                          "scripting, so nothing is injected. Elsewhere it does nothing."))
        from .ingame import find_dll

        self.ingame = QCheckBox("Allow loading captions into the game (experimental)")
        self.ingame.toggled.connect(self._ingame_toggled)
        sec.row("", self.ingame)
        if find_dll() is None:
            self.ingame.setEnabled(False)
            sec.row("", _hint("This is the overlay-only build. Get the in-game build to use this mode."))
        else:
            sec.row("", _hint("Off: captions float above the game (safe, recommended). On: adds a tray option "
                              "that draws captions inside the game instead. Read the risks first."))
        return sec

    def _ingame_toggled(self, on: bool) -> None:
        if on and not self._building and self._accepted_ingame < INGAME_NOTICE_VERSION:
            from .notice import IngameRiskDialog  # noqa: PLC0415

            if IngameRiskDialog(self).exec() == QDialog.Accepted:
                self._accepted_ingame = INGAME_NOTICE_VERSION
            else:
                self.ingame.blockSignals(True)
                self.ingame.setChecked(False)
                self.ingame.blockSignals(False)
        self._changed()

    # ---- state ------------------------------------------------------------

    def load(self, s: Settings) -> None:
        building = self._building
        self._building = True
        self.font_family.setCurrentFont(QFont(theme.body_family() if s.font_family == theme.BODY_FAMILY else s.font_family))
        self.font_size.setValue(s.font_size)
        self.text_color.set_color(s.text_color)
        self.speaker_color.set_color(s.speaker_color)
        self.color_per_speaker.setChecked(s.color_per_speaker)
        self.outline_width.setValue(s.outline_width)
        self.bg_opacity.setValue(round(s.background_opacity * 100))
        self.screen.setCurrentIndex(max(0, self.screen.findData(s.screen_index)))
        self.anchor.setCurrentIndex(self.anchor.findData(s.anchor))
        self.alignment.setCurrentIndex(self.alignment.findData(s.alignment))
        self.margin.setValue(round(s.vertical_margin_pct))
        self.max_width.setValue(round(s.max_width_pct))
        self.duration.setValue(s.line_duration_s)
        self.max_lines.setValue(s.max_lines)
        self.max_rows.setValue(s.max_rows_per_line)
        self.fade.setValue(s.fade_ms)
        self.merge_speakers.setChecked(s.merge_speakers)
        self.show_crosstalk.setChecked(s.show_crosstalk)
        self.model.setCurrentIndex(self.model.findData(s.whisper_model))
        self.device.setCurrentIndex(self.device.findData(s.whisper_device))
        self.compute_type.setCurrentIndex(self.compute_type.findData(s.whisper_compute_type))
        self.language.setText(s.language)
        self.audio_source.setCurrentIndex(self.audio_source.findData(s.audio_source))
        self.live_captions.setChecked(s.live_captions)
        self.tell_voices_apart.setChecked(s.tell_voices_apart)
        self.ingame.setChecked(s.ingame_enabled)
        self.nametag_captions.setChecked(s.nametag_captions)
        self._accepted_ingame = s.accepted_ingame_notice_version
        self._extra = {"feed_port": s.feed_port}
        self._building = building
        self._changed()

    def current(self) -> Settings:
        family = self.font_family.currentFont().family()
        if family in (theme.BODY_FAMILY, theme.body_family()) and self._original.font_family == theme.BODY_FAMILY:
            family = theme.BODY_FAMILY  # keep the portable name when the bundled font is in use
        return replace(
            self._original,
            font_family=family,
            font_size=self.font_size.value(),
            text_color=self.text_color.color(),
            speaker_color=self.speaker_color.color(),
            color_per_speaker=self.color_per_speaker.isChecked(),
            outline_width=self.outline_width.value(),
            background_opacity=self.bg_opacity.value() / 100.0,
            screen_index=self.screen.currentData() or 0,
            anchor=self.anchor.currentData(),
            alignment=self.alignment.currentData(),
            vertical_margin_pct=float(self.margin.value()),
            max_width_pct=float(self.max_width.value()),
            line_duration_s=self.duration.value(),
            max_lines=self.max_lines.value(),
            max_rows_per_line=self.max_rows.value(),
            fade_ms=self.fade.value(),
            merge_speakers=self.merge_speakers.isChecked(),
            show_crosstalk=self.show_crosstalk.isChecked(),
            whisper_model=self.model.currentData(),
            whisper_device=self.device.currentData(),
            whisper_compute_type=self.compute_type.currentData(),
            language=self.language.text().strip().lower(),
            audio_source=self.audio_source.currentData(),
            live_captions=self.live_captions.isChecked(),
            tell_voices_apart=self.tell_voices_apart.isChecked(),
            ingame_enabled=self.ingame.isChecked(),
            nametag_captions=self.nametag_captions.isChecked(),
            accepted_ingame_notice_version=self._accepted_ingame,
            **self._extra,
        ).validated()

    def _changed(self, *_):
        self.bg_opacity_label.setText(f"{self.bg_opacity.value()}%")
        self.margin_label.setText(f"{self.margin.value()}%")
        self.max_width_label.setText(f"{self.max_width.value()}%")
        self.model_hint.setText(MODEL_HINTS.get(self.model.currentData(), ""))
        self.speaker_color.setEnabled(not self.color_per_speaker.isChecked())
        self._update_gpu_status()
        if not self._building:
            self.previewChanged.emit(self.current())

    def _update_gpu_status(self) -> None:
        device = self.device.currentData()
        # float16 needs a GPU; grey out the GPU-only precisions when CPU is picked.
        model = self.compute_type.model()
        for i in range(self.compute_type.count()):
            gpu_only = self.compute_type.itemData(i) in ("float16", "int8_float16")
            model.item(i).setEnabled(not (device == "cpu" and gpu_only))
        if device == "cpu" and self.compute_type.currentData() in ("float16", "int8_float16"):
            self.compute_type.setCurrentIndex(self.compute_type.findData("int8"))

        if self._cuda is None:
            text = "GPU check unavailable until the speech engine is installed."
        elif self._cuda > 0:
            text = f"NVIDIA GPU found ({self._cuda})."
        else:
            text = "No NVIDIA GPU found, so Whisper will run on the CPU."
        if device == "cuda" and self._cuda == 0:
            text += " GPU mode will fail; pick CPU or Auto."
        self.gpu_status.setText(text)

    def accept(self) -> None:
        self.saved.emit(self.current())
        super().accept()

    def reject(self) -> None:
        self.previewChanged.emit(self._original)
        super().reject()
