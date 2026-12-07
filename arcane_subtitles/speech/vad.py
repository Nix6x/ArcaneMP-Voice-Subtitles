"""Voice activity detection on 32 ms frames.

Uses the Silero VAD model (MIT) that ships inside faster-whisper, run through
onnxruntime with its recurrent state kept between frames, so each frame costs
well under a millisecond. If the model can't be loaded, a plain loudness gate
is used instead so captions still work, just less tidily.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

FRAME = 512  # samples at 16 kHz = 32 ms
_CONTEXT = 64


def silero_model_path() -> Path | None:
    try:
        import faster_whisper
    except ImportError:
        return None
    p = Path(faster_whisper.__file__).resolve().parent / "assets" / "silero_vad_v6.onnx"
    return p if p.is_file() else None


class SileroVAD:
    def __init__(self, path: Path):
        import onnxruntime

        opts = onnxruntime.SessionOptions()
        opts.inter_op_num_threads = 1
        opts.intra_op_num_threads = 1
        opts.log_severity_level = 4
        self._session = onnxruntime.InferenceSession(str(path), providers=["CPUExecutionProvider"], sess_options=opts)
        self.reset()

    def reset(self) -> None:
        self._h = np.zeros((1, 1, 128), np.float32)
        self._c = np.zeros((1, 1, 128), np.float32)
        self._context = np.zeros(_CONTEXT, np.float32)

    def __call__(self, frame: np.ndarray) -> float:
        x = np.concatenate([self._context, frame.astype(np.float32)])[None, :]
        self._context = frame[-_CONTEXT:].astype(np.float32)
        out, self._h, self._c = self._session.run(None, {"input": x, "h": self._h, "c": self._c})
        return float(np.asarray(out).reshape(-1)[0])


class EnergyVAD:
    """Fallback: speech probability from loudness relative to a noise floor."""

    def __init__(self):
        self.reset()

    def reset(self) -> None:
        self._floor = 1e-3

    def __call__(self, frame: np.ndarray) -> float:
        rms = float(np.sqrt(np.mean(frame.astype(np.float64) ** 2)) + 1e-9)
        # The floor drops quickly to quiet frames and creeps up slowly, so it
        # follows background noise but not speech.
        self._floor = 0.9 * self._floor + 0.1 * rms if rms < self._floor else self._floor * 1.002
        ratio = rms / max(self._floor, 1e-4)
        return float(np.clip((ratio - 2.0) / 4.0, 0.0, 1.0))


def make_vad():
    path = silero_model_path()
    if path is not None:
        try:
            return SileroVAD(path)
        except Exception:  # noqa: BLE001 - any onnxruntime problem: fall back
            pass
    return EnergyVAD()
