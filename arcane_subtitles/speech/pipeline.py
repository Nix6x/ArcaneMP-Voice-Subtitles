"""Runs the caption engine for the Qt app on two worker threads.

* The capture thread waits for Hogwarts Legacy to start, runs the loopback
  helper for it, and queues 16 kHz audio. When the game closes it goes back to
  waiting.
* The speech thread loads the models (downloading them the first time), then
  turns queued audio into caption lines.

Lines and status changes come back to the GUI thread through Qt signals.
"""

from __future__ import annotations

import logging
import queue
import sys
import threading
import time

import numpy as np
from PySide6.QtCore import QObject, Signal

from ..ingame import GAME_EXE, find_game_pid
from ..settings import Settings
from . import SAMPLE_RATE, models
from .capture import CaptureError, HelperSource, WavSource, find_helper

log = logging.getLogger(__name__)

STATES = ("off", "loading", "downloading", "waiting", "listening", "error")


class SpeechPipeline(QObject):
    lineReady = Signal(str, str, str, bool, object)  # text, speaker, id, final, crosstalk
    statusChanged = Signal(str, str)  # state, human-readable detail
    hint = Signal(str)  # "game_sound": game audio drowning out voices

    def __init__(self, parent=None, wav: str | None = None, engine_factory=None):
        super().__init__(parent)
        self._wav = wav
        self._engine_factory = engine_factory  # for tests: settings -> (asr, speakers)
        self._threads: list[threading.Thread] = []
        self._stop = threading.Event()
        self._audio: queue.Queue = queue.Queue()
        self._queued = 0  # samples waiting in _audio
        self._lock = threading.Lock()
        self._source = None
        self.state, self.detail = "off", ""
        self.engine = None
        self.engine_note = ""
        self._fatal = False  # the speech engine couldn't start: keep showing why

    # ---- control (GUI thread) ----------------------------------------------

    def start(self, settings: Settings) -> None:
        self.stop()
        self._stop = threading.Event()
        self._audio = queue.Queue()
        self._queued = 0
        self._fatal = False
        if sys.platform != "win32" and not self._wav and self._engine_factory is None:
            self._set_state("error", "Capturing game audio needs Windows.")
            return
        s = Settings(**settings.to_dict())
        speech = threading.Thread(target=self._speech_main, args=(s, self._stop), name="avs-speech", daemon=True)
        capture = threading.Thread(target=self._capture_main, args=(s, self._stop), name="avs-capture", daemon=True)
        self._threads = [speech, capture]
        speech.start()
        capture.start()

    def stop(self) -> None:
        self._stop.set()
        src = self._source
        if src is not None:
            src.stop()
        for t in self._threads:
            t.join(timeout=3)
        self._threads = []
        self.engine = None
        self._set_state("off", "")

    def needs_restart(self, old: Settings, new: Settings) -> bool:
        keys = ("whisper_model", "whisper_device", "whisper_compute_type", "language",
                "audio_source", "tell_voices_apart", "listen_enabled")
        return any(getattr(old, k) != getattr(new, k) for k in keys)

    def apply_live(self, settings: Settings) -> None:
        """Options that can change without reloading anything."""
        if self.engine is not None:
            self.engine.live_preview = settings.live_captions

    # ---- threads ---------------------------------------------------------------

    def _set_state(self, state: str, detail: str) -> None:
        if (state, detail) != (self.state, self.detail):
            self.state, self.detail = state, detail
            try:
                self.statusChanged.emit(state, detail)
            except RuntimeError:  # the app is shutting down
                pass

    def _queue_audio(self, audio: np.ndarray) -> None:
        with self._lock:
            self._queued += len(audio)
        self._audio.put(audio)

    def _capture_main(self, s: Settings, stop: threading.Event) -> None:
        if self._wav:
            self._source = WavSource(self._wav)
            try:
                self._source.run(self._queue_audio)
            except Exception as e:  # noqa: BLE001
                self._set_state("error", f"Couldn't play {self._wav}: {e}")
            return
        if sys.platform != "win32":
            self._set_state("error", "Capturing game audio needs Windows.")
            return
        if find_helper() is None:
            self._set_state("error", "The audio capture helper (arcane_capture.exe) is missing.")
            return
        while not stop.is_set():
            pid = None
            if s.audio_source == "game":
                pid = find_game_pid()
                if pid is None:
                    if self.state not in ("loading", "downloading") and not self._fatal:
                        self._set_state("waiting", f"Waiting for {GAME_EXE} to start")
                    stop.wait(2.0)
                    continue
            self._source = HelperSource(pid)
            try:
                self._source.run(self._queue_audio)
            except CaptureError as e:
                if s.audio_source == "game" and find_game_pid() is None:
                    continue  # the game closed
                self._set_state("error", f"Couldn't capture audio: {e}")
                stop.wait(5.0)
            if s.audio_source == "system":
                stop.wait(1.0)

    def _build(self, s: Settings):
        if self._engine_factory is not None:
            return self._engine_factory(s)
        from .asr import WhisperEngine
        from .speakers import SpeakerTracker, sherpa_embedder

        asr = WhisperEngine(s.whisper_model, s.whisper_device, s.whisper_compute_type, s.language,
                            download_root=str(models.models_dir() / "whisper"))
        if not asr.is_downloaded():
            mb = models.WHISPER_SIZES_MB.get(s.whisper_model, 0)
            self._set_state("downloading", f"Downloading the {s.whisper_model} speech model (about {mb} MB, first time only)")
        else:
            self._set_state("loading", f"Loading the {s.whisper_model} speech model")
        info = asr.load()
        speakers = None
        if s.tell_voices_apart:
            try:
                path = models.find_speaker_model()
                if path is None:
                    self._set_state("downloading", "Downloading the voice model (30 MB, first time only)")
                    path = models.fetch_speaker_model()
                speakers = SpeakerTracker(sherpa_embedder(path))
            except Exception as e:  # noqa: BLE001
                log.warning("speaker separation off: %s", e)
                self.engine_note = "Couldn't load the voice model, so all speech shows as one speaker."
        self.engine_note = info.note or self.engine_note
        where = "GPU" if info.device == "cuda" else "CPU"
        return asr, speakers, f"{s.whisper_model} on {where}"

    def _speech_main(self, s: Settings, stop: threading.Event) -> None:
        from .engine import CaptionEngine
        from .vad import make_vad

        try:
            asr, speakers, label = self._build(s)
        except Exception as e:  # noqa: BLE001
            log.exception("speech engine failed to load")
            self._fatal = True
            self._set_state("error", f"Speech recognition couldn't start: {str(e).splitlines()[0][:120] if str(e) else type(e).__name__}")
            return
        def emit_line(*args):
            try:
                self.lineReady.emit(*args)
            except RuntimeError:  # the app is shutting down
                stop.set()

        engine = CaptionEngine(asr, make_vad(), emit_line, speakers=speakers,
                               live_preview=s.live_captions, on_hint=self.hint.emit)
        self.engine = engine
        what = GAME_EXE if s.audio_source == "game" and not self._wav else "your PC's sound"
        while not stop.is_set():
            try:
                chunk = self._audio.get(timeout=0.25)
            except queue.Empty:
                continue
            if self.state != "listening":
                self._set_state("listening", f"Listening to {what} · {label}")
            with self._lock:
                self._queued -= len(chunk)
                engine.backlog_s = self._queued / SAMPLE_RATE
            engine.feed(chunk)
        engine.flush()


def wait_for_state(pipeline: SpeechPipeline, states, timeout: float = 10.0) -> bool:
    """Test helper: spin the Qt event loop until the pipeline reaches a state."""
    from PySide6.QtCore import QCoreApplication

    end = time.monotonic() + timeout
    while time.monotonic() < end:
        QCoreApplication.processEvents()
        if pipeline.state in states:
            return True
        time.sleep(0.02)
    return False
