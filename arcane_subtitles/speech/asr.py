"""Speech to text with faster-whisper (MIT), on the CPU or an NVIDIA GPU.

Turns arrive already cut by the VAD, so Whisper's own VAD and long-form
machinery are switched off: one short clip in, one line of text out.
"""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass

import numpy as np

from . import SAMPLE_RATE

log = logging.getLogger(__name__)

# The packaged app has no console: keep the model download quiet.
os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")

# Things Whisper is known to "hear" in silence or noise. Dropped when they are
# the whole caption and the model wasn't sure there was speech.
_HALLUCINATIONS = {
    "you", "thank you", "thank you.", "thanks for watching", "thanks for watching!",
    "thank you for watching", "thank you for watching.", "bye", "bye.", "subtitles by the amara.org community",
    "please subscribe", ".", "...", "okay.", "so",
}
_NON_SPEECH = re.compile(r"^[\s\[\(♪*]*(music|applause|laughter|silence|inaudible|blank_audio|no speech)?[\s\]\)♪*.]*$", re.I)


@dataclass
class EngineInfo:
    model: str
    device: str  # what actually runs: "cpu" or "cuda"
    compute_type: str
    note: str = ""  # e.g. why the GPU wasn't used


def cuda_device_count() -> int:
    try:
        import ctranslate2

        return ctranslate2.get_cuda_device_count()
    except Exception:  # noqa: BLE001
        return 0


def resolve(device: str, compute_type: str) -> tuple[str, str]:
    if device == "auto":
        device = "cuda" if cuda_device_count() > 0 else "cpu"
    if compute_type == "auto":
        compute_type = "float16" if device == "cuda" else "int8"
    if device == "cpu" and compute_type not in ("int8", "float32"):
        compute_type = "int8"
    return device, compute_type


def clean(text: str) -> str:
    text = " ".join(text.split())
    if _NON_SPEECH.match(text):
        return ""
    return text


class WhisperEngine:
    def __init__(self, model: str = "small", device: str = "auto", compute_type: str = "auto",
                 language: str = "en", download_root: str | None = None, cpu_threads: int = 0):
        self.model_name = model
        self.want_device, self.want_compute = device, compute_type
        self.language = language or None
        self.download_root = download_root
        self.cpu_threads = cpu_threads or max(1, min(4, (os.cpu_count() or 4) // 2))
        self._model = None
        self.info: EngineInfo | None = None

    def is_downloaded(self) -> bool:
        try:
            from faster_whisper.utils import download_model

            download_model(self.model_name, local_files_only=True, cache_dir=self.download_root)
            return True
        except Exception:  # noqa: BLE001
            return False

    def load(self) -> EngineInfo:
        from faster_whisper import WhisperModel

        device, compute = resolve(self.want_device, self.want_compute)
        note = ""
        try:
            self._model = WhisperModel(self.model_name, device=device, compute_type=compute,
                                       cpu_threads=self.cpu_threads, download_root=self.download_root)
            self._warm_up()
        except Exception as e:  # noqa: BLE001
            if device != "cuda":
                raise
            # Usually missing CUDA 12 / cuDNN 9 runtime libraries.
            log.warning("GPU unavailable, using CPU: %s", e)
            note = f"GPU not usable ({_short(e)}), using the CPU"
            device, compute = "cpu", "int8"
            self._model = WhisperModel(self.model_name, device=device, compute_type=compute,
                                       cpu_threads=self.cpu_threads, download_root=self.download_root)
            self._warm_up()
        self.info = EngineInfo(self.model_name, device, compute, note)
        return self.info

    def _warm_up(self) -> None:
        # The first call loads kernels (and, on GPU, CUDA libraries): do it now.
        segments, _ = self._model.transcribe(np.zeros(SAMPLE_RATE, np.float32), language=self.language,
                                             beam_size=1, temperature=0.0, without_timestamps=True,
                                             condition_on_previous_text=False, max_new_tokens=4)
        list(segments)

    def transcribe(self, audio: np.ndarray, partial: bool = False) -> str:
        if self._model is None:
            raise RuntimeError("model not loaded")
        on_gpu = self.info is not None and self.info.device == "cuda"
        segments, _ = self._model.transcribe(
            audio.astype(np.float32),
            language=self.language,
            task="transcribe",
            beam_size=1 if partial or not on_gpu else 3,
            temperature=0.0 if partial else [0.0, 0.4],
            condition_on_previous_text=False,
            without_timestamps=True,
            vad_filter=False,
            no_speech_threshold=0.6,
            log_prob_threshold=-1.0,
            compression_ratio_threshold=2.4,
        )
        parts = []
        for seg in segments:
            text = seg.text.strip()
            if not text:
                continue
            unsure = seg.no_speech_prob > 0.5 or seg.avg_logprob < -1.0
            if text.lower().strip(" !") in _HALLUCINATIONS and (unsure or len(audio) < 2 * SAMPLE_RATE):
                continue
            if seg.no_speech_prob > 0.8 and seg.avg_logprob < -0.7:
                continue
            parts.append(text)
        return clean(" ".join(parts))


def _short(e: Exception) -> str:
    s = str(e).splitlines()[0] if str(e) else type(e).__name__
    return s[:80]
