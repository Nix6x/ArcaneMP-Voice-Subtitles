"""Where speech models live, and fetching the ones that aren't there yet.

* Whisper models are fetched by faster-whisper from Hugging Face the first
  time a size is used (Systran/faster-whisper-*, MIT licence).
* The speaker model (3D-Speaker CAM++ trained on VoxCeleb, Apache-2.0) is
  bundled with the Windows packages, or fetched once from the sherpa-onnx
  GitHub releases.
"""

from __future__ import annotations

import os
import sys
import urllib.request
from pathlib import Path

from ..settings import APP_DIR_NAME

SPEAKER_MODEL = "3dspeaker_speech_campplus_sv_en_voxceleb_16k.onnx"
SPEAKER_MODEL_URL = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/" + SPEAKER_MODEL
)

# Rough download sizes, for status messages.
WHISPER_SIZES_MB = {
    "tiny": 75, "base": 145, "small": 485, "medium": 1530,
    "large-v3": 3100, "large-v3-turbo": 1620, "distil-large-v3": 1510,
}


def models_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    return base / APP_DIR_NAME / "models"


def bundled_dirs() -> list[Path]:
    here = Path(__file__).resolve().parent.parent
    return [
        Path(getattr(sys, "_MEIPASS", here)) / "models",
        Path(sys.executable).resolve().parent / "models",
        here / "models",
    ]


def find_speaker_model() -> Path | None:
    override = os.environ.get("AVS_SPEAKER_MODEL")
    if override and Path(override).is_file():
        return Path(override)
    for d in bundled_dirs() + [models_dir()]:
        if (d / SPEAKER_MODEL).is_file():
            return d / SPEAKER_MODEL
    return None


def fetch_speaker_model(timeout: float = 60.0) -> Path:
    target = models_dir() / SPEAKER_MODEL
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_suffix(".part")
    with urllib.request.urlopen(SPEAKER_MODEL_URL, timeout=timeout) as r, open(tmp, "wb") as f:
        while chunk := r.read(1 << 16):
            f.write(chunk)
    os.replace(tmp, target)
    return target
