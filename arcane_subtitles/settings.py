"""User settings for the subtitle overlay and the transcription engine.

Settings are stored as JSON in the user's config folder
(``%APPDATA%\\ArcaneMP-Voice-Subtitles\\settings.json`` on Windows).
Unknown keys are ignored and bad values fall back to defaults, so an old or
hand-edited file never stops the app from starting.
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, fields
from pathlib import Path

APP_DIR_NAME = "ArcaneMP-Voice-Subtitles"

# Model names accepted by faster-whisper's WhisperModel().
WHISPER_MODELS = (
    "tiny",
    "base",
    "small",
    "medium",
    "large-v3",
    "large-v3-turbo",
    "distil-large-v3",
)
WHISPER_DEVICES = ("auto", "cpu", "cuda")
# "auto" lets the engine pick int8 on CPU and float16 on GPU.
WHISPER_COMPUTE_TYPES = ("auto", "int8", "int8_float16", "float16", "float32")
# Compute types that CTranslate2 can run on a CPU.
CPU_COMPUTE_TYPES = ("auto", "int8", "float32")

AUDIO_SOURCES = ("game", "system")  # just Hogwarts Legacy, or everything playing

ANCHORS = ("bottom", "top")
ALIGNMENTS = ("center", "left", "right")


@dataclass
class Settings:
    # Overlay appearance
    font_family: str = "Source Sans 3"  # bundled; falls back to Segoe UI
    font_size: int = 28
    text_color: str = "#e8e3d7"
    speaker_color: str = "#c7b58b"  # used when color_per_speaker is off
    color_per_speaker: bool = True
    outline_width: int = 2
    background_opacity: float = 0.6  # 0 = no box behind text, 1 = solid

    # Overlay position
    screen_index: int = 0  # 0 = primary monitor
    anchor: str = "bottom"  # "bottom" or "top"
    alignment: str = "center"  # "center", "left" or "right"
    vertical_margin_pct: float = 12.0  # distance from the anchored edge, % of screen height
    max_width_pct: float = 60.0  # widest a line may get before wrapping, % of screen width

    # Subtitle timing
    line_duration_s: float = 5.0  # how long a finished line stays on screen
    max_lines: int = 4  # older lines are dropped when this many are shown
    max_rows_per_line: int = 3  # long lines lose their oldest words beyond this
    fade_ms: int = 400

    # Crowds
    merge_speakers: bool = True  # one line per speaker; new speech extends it
    show_crosstalk: bool = True  # tag lines where people talk over each other

    # Transcription engine (read by the audio/transcription side of the app)
    whisper_model: str = "small"
    whisper_device: str = "auto"  # "auto", "cpu" or "cuda" (NVIDIA GPU)
    whisper_compute_type: str = "auto"
    language: str = "en"  # "" = auto-detect

    # Listening
    listen_enabled: bool = True  # turn the game's voice chat into captions
    audio_source: str = "game"  # "game" (Hogwarts Legacy only) or "system"
    live_captions: bool = True  # show words while someone is still talking
    tell_voices_apart: bool = True  # Speaker 1, Speaker 2... with their own lines

    # Local feed that other processes can send subtitle lines to
    feed_port: int = 47615

    # Which version of the first-launch notice the user has accepted (0 = none)
    accepted_notice_version: int = 0

    # Captions above nametags, on servers running the voice-subtitles resource
    nametag_captions: bool = True

    # Experimental in-game mode (loads a DLL into the game). Off unless the user
    # turns it on and accepts its own risk notice.
    ingame_enabled: bool = False
    accepted_ingame_notice_version: int = 0
    ingame_offered: bool = False  # the in-game build asks once on first run

    def validated(self) -> "Settings":
        """Return a copy with every value clamped or reset into a valid range."""
        d = Settings()
        s = Settings(**asdict(self))
        s.font_size = _clamp_int(s.font_size, 10, 96, d.font_size)
        s.outline_width = _clamp_int(s.outline_width, 0, 8, d.outline_width)
        s.background_opacity = _clamp_float(s.background_opacity, 0.0, 1.0, d.background_opacity)
        s.screen_index = _clamp_int(s.screen_index, 0, 16, d.screen_index)
        s.vertical_margin_pct = _clamp_float(s.vertical_margin_pct, 0.0, 90.0, d.vertical_margin_pct)
        s.max_width_pct = _clamp_float(s.max_width_pct, 20.0, 100.0, d.max_width_pct)
        s.line_duration_s = _clamp_float(s.line_duration_s, 1.0, 60.0, d.line_duration_s)
        s.max_lines = _clamp_int(s.max_lines, 1, 10, d.max_lines)
        s.fade_ms = _clamp_int(s.fade_ms, 0, 3000, d.fade_ms)
        s.max_rows_per_line = _clamp_int(s.max_rows_per_line, 1, 10, d.max_rows_per_line)
        for name in ("color_per_speaker", "merge_speakers", "show_crosstalk",
                     "listen_enabled", "live_captions", "tell_voices_apart"):
            if not isinstance(getattr(s, name), bool):
                setattr(s, name, getattr(d, name))
        s.feed_port = _clamp_int(s.feed_port, 1024, 65535, d.feed_port)
        s.accepted_notice_version = _clamp_int(s.accepted_notice_version, 0, 1000, 0)
        s.accepted_ingame_notice_version = _clamp_int(s.accepted_ingame_notice_version, 0, 1000, 0)
        if not isinstance(s.nametag_captions, bool):
            s.nametag_captions = d.nametag_captions
        for name in ("ingame_enabled", "ingame_offered"):
            if not isinstance(getattr(s, name), bool):
                setattr(s, name, False)
        if s.audio_source not in AUDIO_SOURCES:
            s.audio_source = d.audio_source
        if s.anchor not in ANCHORS:
            s.anchor = d.anchor
        if s.alignment not in ALIGNMENTS:
            s.alignment = d.alignment
        if s.whisper_model not in WHISPER_MODELS:
            s.whisper_model = d.whisper_model
        if s.whisper_device not in WHISPER_DEVICES:
            s.whisper_device = d.whisper_device
        if s.whisper_compute_type not in WHISPER_COMPUTE_TYPES:
            s.whisper_compute_type = d.whisper_compute_type
        if s.whisper_device == "cpu" and s.whisper_compute_type not in CPU_COMPUTE_TYPES:
            s.whisper_compute_type = "int8"
        for name in ("font_family", "text_color", "speaker_color", "language"):
            if not isinstance(getattr(s, name), str):
                setattr(s, name, getattr(d, name))
        return s

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Settings":
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in data.items() if k in known}).validated()


def _clamp_int(value, lo, hi, default):
    try:
        return max(lo, min(hi, int(value)))
    except (TypeError, ValueError):
        return default


def _clamp_float(value, lo, hi, default):
    try:
        return max(lo, min(hi, float(value)))
    except (TypeError, ValueError):
        return default


def config_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
    return base / APP_DIR_NAME


def data_dir() -> Path:
    """Machine-local data: downloaded models and logs (%LOCALAPPDATA% on Windows)."""
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    return base / APP_DIR_NAME


def default_settings_path() -> Path:
    return config_dir() / "settings.json"


def load_settings(path: Path | None = None) -> Settings:
    path = path or default_settings_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return Settings()
    if not isinstance(data, dict):
        return Settings()
    return Settings.from_dict(data)


def save_settings(settings: Settings, path: Path | None = None) -> None:
    path = path or default_settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(settings.validated().to_dict(), indent=2), encoding="utf-8")
    os.replace(tmp, path)
