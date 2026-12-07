import wave

import numpy as np

from arcane_subtitles.settings import Settings
from arcane_subtitles.speech.pipeline import SpeechPipeline, wait_for_state


class EchoASR:
    def transcribe(self, audio, partial=False):
        return f"{'live' if partial else 'said'} {len(audio) // 1600}"


def write_wav(path, seconds_on=1.5):
    rate = 16000
    t = np.arange(int(seconds_on * rate)) / rate
    x = np.concatenate([np.zeros(rate // 2), 0.4 * np.sin(2 * np.pi * 220 * t), np.zeros(rate)])
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((x * 32767).astype("<i2").tobytes())


def test_pipeline_turns_a_wav_into_lines(qapp, tmp_path, monkeypatch):
    # A loudness VAD so a pure tone counts as speech.
    from arcane_subtitles.speech import vad

    monkeypatch.setattr(vad, "make_vad", lambda: (lambda f: 0.9 if abs(f).max() > 0.05 else 0.0))
    p = tmp_path / "talk.wav"
    write_wav(p)
    pipe = SpeechPipeline(wav=str(p), engine_factory=lambda s: (EchoASR(), None, "fake"))
    lines, states = [], []
    pipe.lineReady.connect(lambda *a: lines.append(a))
    pipe.statusChanged.connect(lambda st, d: states.append((st, d)))
    pipe.start(Settings(live_captions=True))
    assert wait_for_state(pipe, ("listening",), 5)
    import time

    end = time.monotonic() + 8
    while time.monotonic() < end and not any(l[3] for l in lines):
        qapp.processEvents()
        time.sleep(0.02)
    pipe.stop()
    finals = [l for l in lines if l[3]]
    assert finals and finals[0][0].startswith("said") and finals[0][2] == "seg-1"
    assert any(not l[3] for l in lines)  # a live preview came first
    assert ("listening" in [st for st, _ in states]) and any("your PC" in d for _, d in states)
    assert pipe.state == "off"


def test_pipeline_reports_engine_failure(qapp, tmp_path):
    p = tmp_path / "talk.wav"
    write_wav(p, 0.2)

    def boom(_s):
        raise RuntimeError("no model here")

    pipe = SpeechPipeline(wav=str(p), engine_factory=boom)
    pipe.start(Settings())
    assert wait_for_state(pipe, ("error",), 5)
    assert "no model here" in pipe.detail
    pipe.stop()


def test_needs_restart_only_for_engine_options():
    pipe = SpeechPipeline()
    a = Settings()
    assert not pipe.needs_restart(a, Settings(font_size=40, live_captions=False))
    assert pipe.needs_restart(a, Settings(whisper_model="tiny"))
    assert pipe.needs_restart(a, Settings(audio_source="system"))
    assert pipe.needs_restart(a, Settings(tell_voices_apart=False))
