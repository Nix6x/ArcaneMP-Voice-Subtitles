"""The caption engine: audio in, caption lines out. No GUI, no threads.

Feed it 16 kHz mono float32 audio in chunks of any size. It scores 32 ms
frames with the VAD, cuts turns with the segmenter, works out who spoke, runs
Whisper, and calls ``on_line(text, speaker, id, final, crosstalk)`` with the
same arguments the overlay's ``push`` takes.
"""

from __future__ import annotations

import time
from collections import deque
from dataclasses import dataclass, field
from typing import Callable, Protocol

import numpy as np

from . import SAMPLE_RATE
from .segmenter import Dropped, Final, Partial, Segmenter
from .speakers import SpeakerTracker
from .vad import FRAME


class Transcriber(Protocol):
    def transcribe(self, audio: np.ndarray, partial: bool = False) -> str: ...


LineCallback = Callable[[str, str, str, bool, "bool | None"], None]

# The "is game sound still on?" check: loud audio that isn't speech for most
# of the last 20 seconds.
_NOISE_WINDOW = round(20 * SAMPLE_RATE / FRAME)
_NOISE_RMS = 0.02  # about -34 dBFS


@dataclass
class Stats:
    finals: int = 0
    partials: int = 0
    skipped_partials: int = 0
    # Seconds from "the speaker stopped" (end of the turn's speech) to the
    # caption being final, split into the pause we wait for and our own work.
    processing_s: list[float] = field(default_factory=list)
    audio_s: float = 0.0

    def summary(self, end_silence_s: float) -> dict:
        p = sorted(self.processing_s) or [0.0]
        return {
            "finals": self.finals,
            "partials": self.partials,
            "skipped_partials": self.skipped_partials,
            "median_processing_ms": round(1000 * p[len(p) // 2]),
            "p90_processing_ms": round(1000 * p[min(len(p) - 1, int(len(p) * 0.9))]),
            "median_caption_delay_ms": round(1000 * (end_silence_s + p[len(p) // 2])),
        }


class CaptionEngine:
    def __init__(
        self,
        asr: Transcriber,
        vad: Callable[[np.ndarray], float],
        on_line: LineCallback,
        speakers: SpeakerTracker | None = None,
        segmenter: Segmenter | None = None,
        live_preview: bool = True,
        on_hint: Callable[[str], None] | None = None,
        clock=time.perf_counter,
    ):
        self.asr, self.vad, self.on_line = asr, vad, on_line
        self.speakers = speakers
        self.segmenter = segmenter or Segmenter()
        self.live_preview = live_preview
        self.on_hint = on_hint
        self._clock = clock
        self._pending = np.zeros(0, np.float32)
        self._shown: set[str] = set()  # segment ids with a preview on screen
        self._noise: deque[bool] = deque(maxlen=_NOISE_WINDOW)
        self._hinted = False
        self.backlog_s = 0.0  # set by the caller: audio waiting behind this chunk
        self.stats = Stats()

    def feed(self, audio: np.ndarray) -> None:
        self.stats.audio_s += len(audio) / SAMPLE_RATE
        x = np.concatenate([self._pending, audio.astype(np.float32, copy=False)])
        n = len(x) - len(x) % FRAME
        self._pending = x[n:]
        for i in range(0, n, FRAME):
            frame = x[i : i + FRAME]
            prob = self.vad(frame)
            self._watch_noise(frame, prob)
            for ev in self.segmenter.feed(frame, prob):
                self._handle(ev)

    def flush(self) -> None:
        for ev in self.segmenter.flush():
            self._handle(ev)

    # ---- events -----------------------------------------------------------

    def _handle(self, ev) -> None:
        if isinstance(ev, Partial):
            self._partial(ev)
        elif isinstance(ev, Final):
            self._final(ev)
        elif isinstance(ev, Dropped) and ev.id in self._shown:
            self._shown.discard(ev.id)
            self.on_line("", "", ev.id, True, None)

    def _partial(self, ev: Partial) -> None:
        if not self.live_preview:
            return
        if self.backlog_s > 0.5:
            # Falling behind: skip previews, finals matter more.
            self.stats.skipped_partials += 1
            return
        text = self.asr.transcribe(ev.audio, partial=True)
        if not text:
            return
        speaker = self.speakers.identify(ev.audio, update=False).label if self.speakers else ""
        self.stats.partials += 1
        self._shown.add(ev.id)
        self.on_line(text, speaker, ev.id, False, None)

    def _final(self, ev: Final) -> None:
        t0 = self._clock()
        text = self.asr.transcribe(ev.audio, partial=False)
        speaker, crosstalk = "", None
        if text and self.speakers is not None:
            result = self.speakers.identify(ev.audio, update=True)
            speaker = result.label
            crosstalk = True if result.crosstalk else None
        self.stats.processing_s.append(self._clock() - t0)
        if not text:
            if ev.id in self._shown:
                self._shown.discard(ev.id)
                self.on_line("", "", ev.id, True, None)  # take the preview down
            return
        self._shown.discard(ev.id)
        self.stats.finals += 1
        self.on_line(text, speaker, ev.id, True, crosstalk)

    def _watch_noise(self, frame: np.ndarray, prob: float) -> None:
        if self._hinted or self.on_hint is None:
            return
        loud = float(np.sqrt(np.mean(frame * frame))) > _NOISE_RMS
        self._noise.append(loud and prob < 0.2)
        if len(self._noise) == _NOISE_WINDOW and sum(self._noise) > 0.5 * _NOISE_WINDOW:
            self._hinted = True
            self.on_hint("game_sound")
