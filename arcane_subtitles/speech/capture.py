"""Getting the game's sound: runs ``arcane_capture.exe`` and reads its output.

The helper uses Windows process loopback (Windows 10 2004 or newer) to read
only what Hogwarts Legacy plays, which includes ArcaneMP's voice chat. It never
reads or writes the game's memory. "Everything you hear" mode captures the
default output device instead, for older Windows or other setups.

``WavSource`` plays a WAV file in real time instead, for testing.
"""

from __future__ import annotations

import struct
import subprocess
import sys
import threading
import time
import wave
from pathlib import Path
from typing import Callable

import numpy as np

from .resample import Resampler

HELPER = "arcane_capture.exe"

AudioCallback = Callable[[np.ndarray], None]


def find_helper() -> Path | None:
    here = Path(__file__).resolve().parent.parent
    candidates = [
        Path(getattr(sys, "_MEIPASS", here)) / HELPER,
        Path(sys.executable).resolve().parent / HELPER,
        here / "bin" / HELPER,
        here.parent / "native" / "capture" / "build" / "Release" / HELPER,
        here.parent / "native" / "capture" / "build" / HELPER,
    ]
    return next((c for c in candidates if c.is_file()), None)


class CaptureError(RuntimeError):
    pass


def read_stream(stream, on_audio: AudioCallback, stop: threading.Event, chunk_bytes: int = 6400,
                on_started=None) -> None:
    """Parse the helper's output: 'AVSC', rate, channels, then int16 frames."""
    header = _read_exact(stream, 12)
    if header is None or header[:4] != b"AVSC":
        raise CaptureError("audio helper sent no audio")
    rate, channels = struct.unpack("<II", header[4:])
    if on_started is not None:
        on_started(rate, channels)
    resampler = Resampler(rate, channels)
    while not stop.is_set():
        data = stream.read1(chunk_bytes) if hasattr(stream, "read1") else stream.read(chunk_bytes)
        if not data:
            return
        out = resampler.feed(data)
        if len(out):
            on_audio(out)


def _read_exact(stream, n: int) -> bytes | None:
    buf = b""
    while len(buf) < n:
        part = stream.read(n - len(buf))
        if not part:
            return None
        buf += part
    return buf


class HelperSource:
    """Captures one process (``pid``) or, with ``pid=None``, everything playing."""

    def __init__(self, pid: int | None, helper: Path | None = None):
        self.pid = pid
        self.helper = helper or find_helper()
        self._proc: subprocess.Popen | None = None
        self._stop = threading.Event()

    def run(self, on_audio: AudioCallback, on_started=None) -> None:
        """Blocks until the process ends, the helper fails, or stop() is called."""
        if self.helper is None:
            raise CaptureError(f"{HELPER} is missing from the app folder")
        args = [str(self.helper)] + (["--pid", str(self.pid)] if self.pid else ["--system"])
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self._proc = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE, creationflags=flags, bufsize=0)
        try:
            read_stream(self._proc.stdout, on_audio, self._stop, on_started=on_started)
        except CaptureError:
            err = self._stderr()
            raise CaptureError(err or "audio helper stopped") from None
        finally:
            self.stop()

    def _stderr(self) -> str:
        try:
            out = self._proc.stderr.read().decode("utf-8", "replace") if self._proc else ""
        except (OSError, ValueError):
            out = ""
        lines = [l for l in out.splitlines() if l.startswith("error:")]
        return lines[-1][6:].strip() if lines else ""

    def stop(self) -> None:
        self._stop.set()
        if self._proc and self._proc.poll() is None:
            self._proc.kill()
            try:
                self._proc.wait(2)
            except subprocess.TimeoutExpired:
                pass


class WavSource:
    """Streams a WAV file, in real time unless ``realtime=False``."""

    def __init__(self, path: str | Path, realtime: bool = True, tail_silence_s: float = 1.5):
        self.path, self.realtime, self.tail = Path(path), realtime, tail_silence_s
        self._stop = threading.Event()

    def run(self, on_audio: AudioCallback) -> None:
        with wave.open(str(self.path)) as w:
            if w.getsampwidth() != 2:
                raise CaptureError("only 16-bit WAV files are supported")
            rate, ch = w.getframerate(), w.getnchannels()
            res = Resampler(rate, ch)
            step = rate // 10  # 100 ms
            start = time.perf_counter()
            sent = 0
            while not self._stop.is_set():
                data = w.readframes(step)
                if not data:
                    break
                on_audio(res.feed(data))
                sent += len(data) // (2 * ch)
                if self.realtime:
                    delay = start + sent / rate - time.perf_counter()
                    if delay > 0:
                        time.sleep(delay)
        silence = np.zeros(int(self.tail * 16000), np.float32)
        for i in range(0, len(silence), 1600):
            if self._stop.is_set():
                return
            on_audio(silence[i : i + 1600])
            if self.realtime:
                time.sleep(0.1)

    def stop(self) -> None:
        self._stop.set()
