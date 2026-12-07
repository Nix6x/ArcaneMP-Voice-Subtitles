"""Cuts a stream of VAD-scored frames into speech turns.

Pure logic, no models: feed it 32 ms frames with their speech probability and
it returns events:

* ``Partial(id, audio)``: someone is still talking; transcribe what's there so
  far for a live preview. Sent about once a second.
* ``Final(id, audio, start, end)``: the turn ended (a short pause, or it got
  too long and was cut); transcribe it properly.
* ``Dropped(id)``: it was only a blip, forget it.

Times are seconds of audio since the stream began.
"""

from __future__ import annotations

import itertools
from collections import deque
from dataclasses import dataclass

import numpy as np

from . import SAMPLE_RATE
from .vad import FRAME

FRAME_S = FRAME / SAMPLE_RATE


@dataclass
class Partial:
    id: str
    audio: np.ndarray


@dataclass
class Final:
    id: str
    audio: np.ndarray
    start: float
    end: float


@dataclass
class Dropped:
    id: str


class Segmenter:
    def __init__(
        self,
        threshold: float = 0.5,
        release: float = 0.35,
        min_speech_s: float = 0.3,
        end_silence_s: float = 0.6,
        max_segment_s: float = 12.0,
        pad_s: float = 0.2,
        partial_every_s: float = 1.0,
        first_partial_s: float = 0.8,
    ):
        self.threshold, self.release = threshold, release
        self.min_frames = round(min_speech_s / FRAME_S)
        self.end_frames = round(end_silence_s / FRAME_S)
        self.max_frames = round(max_segment_s / FRAME_S)
        self.pad_frames = round(pad_s / FRAME_S)
        self.partial_frames = round(partial_every_s / FRAME_S)
        self.first_partial_frames = round(first_partial_s / FRAME_S)
        self._ids = itertools.count(1)
        self._preroll: deque[np.ndarray] = deque(maxlen=max(self.pad_frames, 1))
        self._frames_seen = 0
        self._reset_turn()

    @property
    def in_speech(self) -> bool:
        return self._id is not None

    @property
    def now(self) -> float:
        return self._frames_seen * FRAME_S

    def _reset_turn(self) -> None:
        self._id: str | None = None
        self._buf: list[np.ndarray] = []
        self._speech = 0
        self._silence = 0
        self._since_partial = 0
        self._partials = 0
        self._start = 0.0

    def feed(self, frame: np.ndarray, prob: float) -> list:
        self._frames_seen += 1
        events: list = []
        if self._id is None:
            if prob >= self.threshold:
                self._id = f"seg-{next(self._ids)}"
                self._buf = list(self._preroll) + [frame]
                self._start = self.now - len(self._buf) * FRAME_S
                self._speech = 1
                self._preroll.clear()
            else:
                self._preroll.append(frame)
            return events

        self._buf.append(frame)
        self._since_partial += 1
        if prob >= self.release:
            self._speech += 1
            self._silence = 0
        else:
            self._silence += 1

        if self._silence >= self.end_frames:
            events.append(self._finish(trim=self._silence - self.pad_frames))
        elif len(self._buf) >= self.max_frames:
            events.append(self._finish(trim=0, cut=True))
        else:
            due = self.first_partial_frames if self._partials == 0 else self.partial_frames
            if self._since_partial >= due and self._speech >= self.min_frames and self._silence < 3:
                self._since_partial = 0
                self._partials += 1
                events.append(Partial(self._id, np.concatenate(self._buf)))
        return events

    def flush(self) -> list:
        """End of stream: finish whatever is in progress."""
        return [self._finish(trim=max(self._silence - self.pad_frames, 0))] if self._id else []

    def _finish(self, trim: int, cut: bool = False):
        seg_id = self._id
        frames = self._buf[: len(self._buf) - trim] if trim > 0 else self._buf
        speech = self._speech
        start = self._start
        end = start + len(frames) * FRAME_S
        self._reset_turn()
        if cut:
            # Long monologue: keep listening as a new turn straight away.
            self._id = f"seg-{next(self._ids)}"
            self._start = end
        if speech < self.min_frames:
            return Dropped(seg_id)
        return Final(seg_id, np.concatenate(frames), start, end)
