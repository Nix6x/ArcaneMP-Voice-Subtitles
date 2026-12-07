"""Streaming conversion of interleaved int16 audio to 16 kHz mono float32."""

from __future__ import annotations

import numpy as np

from . import SAMPLE_RATE


def _lowpass(cutoff: float, taps: int = 63) -> np.ndarray:
    """Windowed-sinc low-pass filter; cutoff is a fraction of the input rate."""
    n = np.arange(taps) - (taps - 1) / 2
    h = 2 * cutoff * np.sinc(2 * cutoff * n) * np.blackman(taps)
    return (h / h.sum()).astype(np.float32)


class Resampler:
    """Feed it chunks of any size; it keeps filter and phase state between them."""

    def __init__(self, rate: int, channels: int, out_rate: int = SAMPLE_RATE):
        if rate <= 0 or channels <= 0:
            raise ValueError("bad audio format")
        self.rate, self.channels, self.out_rate = rate, channels, out_rate
        self._step = rate / out_rate
        self._filter = _lowpass(0.45 * out_rate / rate) if rate > out_rate else None
        self._history = np.zeros(0 if self._filter is None else len(self._filter) - 1, np.float32)
        self._pos = 0.0  # position of the next output sample, in input samples from the start of _tail
        self._tail = np.zeros(0, np.float32)
        self._partial = b""

    def feed(self, data: bytes) -> np.ndarray:
        data = self._partial + data
        frame = 2 * self.channels
        usable = len(data) - len(data) % frame
        self._partial = data[usable:]
        if not usable:
            return np.zeros(0, np.float32)
        x = np.frombuffer(data[:usable], dtype="<i2").astype(np.float32) / 32768.0
        if self.channels > 1:
            x = x.reshape(-1, self.channels).mean(axis=1)
        if self.rate == self.out_rate:
            return x
        if self._filter is not None:
            padded = np.concatenate([self._history, x])
            self._history = padded[len(padded) - len(self._history):] if len(self._history) else self._history
            x = np.convolve(padded, self._filter, mode="valid").astype(np.float32)
        # Linear interpolation at the output rate, carrying one sample over.
        x = np.concatenate([self._tail, x])
        if len(x) < 2:
            self._tail = x
            return np.zeros(0, np.float32)
        last = len(x) - 1
        positions = np.arange(self._pos, last, self._step)
        out = np.interp(positions, np.arange(len(x)), x).astype(np.float32)
        next_pos = self._pos + len(positions) * self._step
        keep_from = int(next_pos)
        self._tail = x[keep_from:]
        self._pos = next_pos - keep_from
        return out
