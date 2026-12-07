"""Telling voices apart in one mixed stream.

Each finished turn is turned into a speaker embedding (a 512-number voice
fingerprint, from the 3D-Speaker CAM++ model via sherpa-onnx), and grouped
online with the voices heard so far by cosine similarity: close enough to a
known voice and it's that speaker, otherwise it's a new one. Labels are
"Speaker 1", "Speaker 2", ... in order of first appearance and stay the same
for the session, so colours stay stable too.

Crosstalk: long turns are also split in half and each half is matched on its
own. If the halves sound like two different known voices, the caption holds
more than one person and is tagged as crosstalk.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable

import numpy as np

from . import SAMPLE_RATE

Embedder = Callable[[np.ndarray], "np.ndarray | None"]


def sherpa_embedder(model_path, threads: int = 1) -> Embedder:
    import sherpa_onnx

    config = sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(model_path), num_threads=threads, provider="cpu")
    if not config.validate():
        raise RuntimeError("speaker model config is invalid")
    extractor = sherpa_onnx.SpeakerEmbeddingExtractor(config)

    def embed(audio: np.ndarray) -> np.ndarray | None:
        stream = extractor.create_stream()
        stream.accept_waveform(SAMPLE_RATE, audio.astype(np.float32))
        stream.input_finished()
        if not extractor.is_ready(stream):
            return None
        return np.asarray(extractor.compute(stream), dtype=np.float32)

    return embed


def _unit(v: np.ndarray) -> np.ndarray:
    return v / (np.linalg.norm(v) + 1e-9)


@dataclass
class _Voice:
    label: str
    centroid: np.ndarray
    count: int = 1
    last_seen: float = field(default_factory=time.monotonic)


@dataclass
class SpeakerResult:
    label: str
    crosstalk: bool = False
    score: float = 0.0


class SpeakerTracker:
    def __init__(
        self,
        embed: Embedder,
        threshold: float = 0.40,
        max_voices: int = 12,
        min_audio_s: float = 1.0,
        split_s: float = 3.0,
        clock=time.monotonic,
    ):
        self._embed = embed
        self.threshold = threshold
        self.max_voices = max_voices
        self.min_samples = int(min_audio_s * SAMPLE_RATE)
        self.split_samples = int(split_s * SAMPLE_RATE)
        self._clock = clock
        self._voices: list[_Voice] = []
        self._next = 1
        self._last: _Voice | None = None

    @property
    def voices(self) -> list[str]:
        return [v.label for v in self._voices]

    def reset(self) -> None:
        self._voices.clear()
        self._next = 1
        self._last = None

    def _match(self, emb: np.ndarray) -> tuple[_Voice | None, float]:
        best, score = None, -1.0
        for v in self._voices:
            s = float(np.dot(emb, v.centroid))
            if s > score:
                best, score = v, s
        return best, score

    def _new_voice(self, emb: np.ndarray) -> _Voice:
        if len(self._voices) >= self.max_voices:
            # Forget whoever hasn't spoken for the longest.
            self._voices.remove(min(self._voices, key=lambda v: v.last_seen))
        v = _Voice(f"Speaker {self._next}", emb, last_seen=self._clock())
        self._next += 1
        self._voices.append(v)
        return v

    def _learn(self, v: _Voice, emb: np.ndarray) -> None:
        weight = min(v.count, 20)  # keep adapting slowly to the voice
        v.centroid = _unit(v.centroid * weight + emb)
        v.count += 1
        v.last_seen = self._clock()

    def identify(self, audio: np.ndarray, update: bool = True) -> SpeakerResult:
        """Who said this? ``update=False`` for live previews (don't learn from them)."""
        if len(audio) < self.min_samples:
            # Too short to fingerprint reliably: assume the last speaker if any.
            if self._last is not None:
                return SpeakerResult(self._last.label)
            if not update:
                return SpeakerResult("")
        emb = self._embed(audio)
        if emb is None:
            return SpeakerResult(self._last.label if self._last else "")
        emb = _unit(emb)
        voice, score = self._match(emb)
        if voice is None or score < self.threshold:
            if not update:
                return SpeakerResult(voice.label if voice and score >= self.threshold - 0.1 else "", score=score)
            voice = self._new_voice(emb)
            score = 1.0
        elif update:
            self._learn(voice, emb)
        if update:
            self._last = voice
        return SpeakerResult(voice.label, self._is_crosstalk(audio) if update else False, score)

    def _is_crosstalk(self, audio: np.ndarray) -> bool:
        if len(audio) < self.split_samples:
            return False
        half = len(audio) // 2
        labels = []
        for part in (audio[:half], audio[half:]):
            emb = self._embed(part)
            if emb is None:
                return False
            voice, score = self._match(_unit(emb))
            if voice is None or score < self.threshold:
                return False  # a weak match proves nothing either way
            labels.append(voice.label)
        # The two halves clearly sound like two different known people.
        return labels[0] != labels[1]
