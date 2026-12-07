"""Settings window. Overlay changes show live; OK saves, Cancel puts things back."""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont, QGuiApplication
from PySide6.QtWidgets import (
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFontComboBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSlider,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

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
        self.setFixedWidth(64)
        self.clicked.connect(self._pick)
        self.set_color(color)

    def color(self) -> str:
        return self._color

    def set_color(self, color: str) -> None:
        self._color = QColor(color).name()
        self.setStyleSheet(f"background-color: {self._color}; border: 1px solid #888; min-height: 20px;")

    def _pick(self) -> None:
        c = QColorDialog.getColor(QColor(self._color), self.window(), "Pick a colour")
        if c.isValid():
            self.set_color(c.name())
            self.colorChanged.emit(self._color)


def _slider(lo: int, hi: int, value: int) -> QSlider:
    s = QSlider(Qt.Horizontal)
    s.setRange(lo, hi)
    s.setValue(value)
    return s


class SettingsDialog(QDialog):
    """Emits ``previewChanged`` on every edit and ``saved`` when OK is pressed."""

    previewChanged = Signal(object)  # Settings
    saved = Signal(object)  # Settings

    def __init__(self, settings: Settings, parent: QWidget | None = None, cuda_devices: int | None = -1):
        super().__init__(parent)
        self.setWindowTitle("ArcaneMP Subtitles – Settings")
        self.setWindowFlag(Qt.WindowStaysOnTopHint)
        self.setMinimumWidth(460)
        self._original = settings.validated()
        self._building = True
        self._cuda = detect_cuda_devices() if cuda_devices == -1 else cuda_devices

        root = QVBoxLayout(self)
        root.addWidget(self._build_text_group())
        root.addWidget(self._build_position_group())
        root.addWidget(self._build_timing_group())
        root.addWidget(self._build_whisper_group())

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel | QDialogButtonBox.RestoreDefaults)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        buttons.button(QDialogButtonBox.RestoreDefaults).clicked.connect(lambda: self.load(Settings()))
        root.addWidget(buttons)

        self.load(self._original)
        self._building = False

    # ---- groups -----------------------------------------------------------

    def _build_text_group(self) -> QGroupBox:
        g = QGroupBox("Text")
        f = QFormLayout(g)
        self.font_family = QFontComboBox()
        self.font_size = QSpinBox()
        self.font_size.setRange(10, 96)
        self.font_size.setSuffix(" px")
        self.text_color = ColorButton("#ffffff")
        self.speaker_color = ColorButton("#ffd36b")
        self.outline_width = QSpinBox()
        self.outline_width.setRange(0, 8)
        self.outline_width.setSuffix(" px")
        self.bg_opacity = _slider(0, 100, 45)
        self.bg_opacity_label = QLabel()
        bg_row = QHBoxLayout()
        bg_row.addWidget(self.bg_opacity)
        bg_row.addWidget(self.bg_opacity_label)
        colors = QHBoxLayout()
        colors.addWidget(QLabel("Text"))
        colors.addWidget(self.text_color)
        colors.addSpacing(12)
        colors.addWidget(QLabel("Speaker name"))
        colors.addWidget(self.speaker_color)
        colors.addStretch()
        f.addRow("Font", self.font_family)
        f.addRow("Font size", self.font_size)
        f.addRow("Colours", colors)
        f.addRow("Outline", self.outline_width)
        f.addRow("Background box", bg_row)

        self.font_family.currentFontChanged.connect(self._changed)
        self.font_size.valueChanged.connect(self._changed)
        self.text_color.colorChanged.connect(self._changed)
        self.speaker_color.colorChanged.connect(self._changed)
        self.outline_width.valueChanged.connect(self._changed)
        self.bg_opacity.valueChanged.connect(self._changed)
        return g

    def _build_position_group(self) -> QGroupBox:
        g = QGroupBox("Position")
        f = QFormLayout(g)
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
        self.margin = _slider(0, 90, 12)
        self.margin_label = QLabel()
        m_row = QHBoxLayout()
        m_row.addWidget(self.margin)
        m_row.addWidget(self.margin_label)
        self.max_width = _slider(20, 100, 60)
        self.max_width_label = QLabel()
        w_row = QHBoxLayout()
        w_row.addWidget(self.max_width)
        w_row.addWidget(self.max_width_label)
        f.addRow("Monitor", self.screen)
        f.addRow("Anchor", self.anchor)
        f.addRow("Distance from edge", m_row)
        f.addRow("Alignment", self.alignment)
        f.addRow("Max line width", w_row)

        for w in (self.screen, self.anchor, self.alignment):
            w.currentIndexChanged.connect(self._changed)
        self.margin.valueChanged.connect(self._changed)
        self.max_width.valueChanged.connect(self._changed)
        return g

    def _build_timing_group(self) -> QGroupBox:
        g = QGroupBox("Timing")
        f = QFormLayout(g)
        self.duration = QDoubleSpinBox()
        self.duration.setRange(1.0, 60.0)
        self.duration.setSingleStep(0.5)
        self.duration.setSuffix(" s")
        self.max_lines = QSpinBox()
        self.max_lines.setRange(1, 10)
        self.fade = QSpinBox()
        self.fade.setRange(0, 3000)
        self.fade.setSingleStep(100)
        self.fade.setSuffix(" ms")
        f.addRow("Line stays on screen for", self.duration)
        f.addRow("Lines shown at once", self.max_lines)
        f.addRow("Fade out", self.fade)
        self.duration.valueChanged.connect(self._changed)
        self.max_lines.valueChanged.connect(self._changed)
        self.fade.valueChanged.connect(self._changed)
        return g

    def _build_whisper_group(self) -> QGroupBox:
        g = QGroupBox("Speech recognition (Whisper)")
        f = QFormLayout(g)
        self.model = QComboBox()
        for m in WHISPER_MODELS:
            self.model.addItem(m, m)
        self.model_hint = QLabel()
        self.model_hint.setWordWrap(True)
        self.model_hint.setStyleSheet("color: #666;")
        self.device = QComboBox()
        for key, label in DEVICE_LABELS.items():
            self.device.addItem(label, key)
        self.compute_type = QComboBox()
        for c in WHISPER_COMPUTE_TYPES:
            self.compute_type.addItem("Auto" if c == "auto" else c, c)
        self.language = QLineEdit()
        self.language.setPlaceholderText("blank = auto-detect")
        self.language.setMaxLength(8)
        self.gpu_status = QLabel()
        self.gpu_status.setWordWrap(True)
        self.gpu_status.setStyleSheet("color: #666;")
        f.addRow("Model", self.model)
        f.addRow("", self.model_hint)
        f.addRow("Run on", self.device)
        f.addRow("", self.gpu_status)
        f.addRow("Precision", self.compute_type)
        f.addRow("Language", self.language)

        self.model.currentIndexChanged.connect(self._changed)
        self.device.currentIndexChanged.connect(self._changed)
        self.compute_type.currentIndexChanged.connect(self._changed)
        self.language.textChanged.connect(self._changed)
        return g

    # ---- state ------------------------------------------------------------

    def load(self, s: Settings) -> None:
        building = self._building
        self._building = True
        self.font_family.setCurrentFont(QFont(s.font_family))
        self.font_size.setValue(s.font_size)
        self.text_color.set_color(s.text_color)
        self.speaker_color.set_color(s.speaker_color)
        self.outline_width.setValue(s.outline_width)
        self.bg_opacity.setValue(round(s.background_opacity * 100))
        self.screen.setCurrentIndex(max(0, self.screen.findData(s.screen_index)))
        self.anchor.setCurrentIndex(self.anchor.findData(s.anchor))
        self.alignment.setCurrentIndex(self.alignment.findData(s.alignment))
        self.margin.setValue(round(s.vertical_margin_pct))
        self.max_width.setValue(round(s.max_width_pct))
        self.duration.setValue(s.line_duration_s)
        self.max_lines.setValue(s.max_lines)
        self.fade.setValue(s.fade_ms)
        self.model.setCurrentIndex(self.model.findData(s.whisper_model))
        self.device.setCurrentIndex(self.device.findData(s.whisper_device))
        self.compute_type.setCurrentIndex(self.compute_type.findData(s.whisper_compute_type))
        self.language.setText(s.language)
        self._extra = {"feed_port": s.feed_port}
        self._building = building
        self._changed()

    def current(self) -> Settings:
        return replace(
            self._original,
            font_family=self.font_family.currentFont().family(),
            font_size=self.font_size.value(),
            text_color=self.text_color.color(),
            speaker_color=self.speaker_color.color(),
            outline_width=self.outline_width.value(),
            background_opacity=self.bg_opacity.value() / 100.0,
            screen_index=self.screen.currentData() or 0,
            anchor=self.anchor.currentData(),
            alignment=self.alignment.currentData(),
            vertical_margin_pct=float(self.margin.value()),
            max_width_pct=float(self.max_width.value()),
            line_duration_s=self.duration.value(),
            max_lines=self.max_lines.value(),
            fade_ms=self.fade.value(),
            whisper_model=self.model.currentData(),
            whisper_device=self.device.currentData(),
            whisper_compute_type=self.compute_type.currentData(),
            language=self.language.text().strip().lower(),
            **self._extra,
        ).validated()

    def _changed(self, *_):
        self.bg_opacity_label.setText(f"{self.bg_opacity.value()}%")
        self.margin_label.setText(f"{self.margin.value()}%")
        self.max_width_label.setText(f"{self.max_width.value()}%")
        self.model_hint.setText(MODEL_HINTS.get(self.model.currentData(), ""))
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
