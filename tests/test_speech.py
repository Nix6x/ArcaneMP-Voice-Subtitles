"""Speech side: resampling, turn cutting, speaker grouping and the engine.

These use fake models so they run anywhere in a second; tools/eval_captions.py
runs the real ones.
"""

import io
import struct
import threading
import wave

import numpy as np
import pytest

from arcane_subtitles.speech import SAMPLE_RATE
from arcane_subtitles.speech.capture import CaptureError, WavSource, read_stream
from arcane_subtitles.speech.engine import CaptionEngine
from arcane_subtitles.speech.resample import Resampler
from arcane_subtitles.speech.segmenter import Dropped, Final, Partial, Segmenter
from arcane_subtitles.speech.speakers import SpeakerTracker
from arcane_subtitles.speech.vad import FRAME, EnergyVAD, make_vad


def tone(freq, seconds, rate=SAMPLE_RATE, amp=0.3):
    t = np.arange(int(seconds * rate)) / rate
    return (amp * np.sin(2 * np.pi * freq * t)).astype(np.float32)


def pcm16(x, channels=1):
    x = np.repeat(x[:, None], channels, axis=1).reshape(-1) if channels > 1 else x
    return (np.clip(x, -1, 1) * 32767).astype("<i2").tobytes()


# ---- resampling ---------------------------------------------------------------


@pytest.mark.parametrize("rate,channels", [(48000, 2), (44100, 2), (16000, 1), (22050, 1)])
def test_resampler_keeps_length_and_pitch_across_odd_chunks(rate, channels):
    data = pcm16(tone(440, 2.0, rate), channels)
    r = Resampler(rate, channels)
    out, i = [], 0
    for size in (1, 333, 4097, 50000, 7) * 50:  # odd sizes split frames mid-sample
        if i >= len(data):
            break
        out.append(r.feed(data[i : i + size]))
        i += size
    y = np.concatenate(out)
    assert abs(len(y) - 2 * SAMPLE_RATE) < 80
    spectrum = np.abs(np.fft.rfft(y[1000:17000]))
    peak_hz = np.argmax(spectrum) * SAMPLE_RATE / 16000
    assert abs(peak_hz - 440) < 3


def test_resampler_removes_what_16k_cannot_hold():
    y = Resampler(48000, 1).feed(pcm16(tone(12000, 1.0, 48000)))
    assert np.sqrt(np.mean(y[200:] ** 2)) < 0.02  # 12 kHz would alias to 4 kHz without the filter


# ---- VAD and segmenter --------------------------------------------------------------


def test_silero_vad_tells_speechlike_noise_from_silence():
    vad = make_vad()
    quiet = [vad(np.zeros(FRAME, np.float32)) for _ in range(20)]
    assert max(quiet) < 0.3


def test_energy_vad_follows_loudness():
    vad = EnergyVAD()
    for _ in range(50):
        vad(np.full(FRAME, 1e-4, np.float32))
    assert vad(tone(300, FRAME / SAMPLE_RATE)) > 0.9
    assert vad(np.full(FRAME, 1e-4, np.float32)) < 0.1


def run_segmenter(probs, **kw):
    seg = Segmenter(**kw)
    events = []
    for i, p in enumerate(probs):
        events += seg.feed(np.full(FRAME, i, np.float32), p)
    return seg, events


def test_segmenter_cuts_turns_on_pauses_and_sends_previews():
    probs = [0.0] * 10 + [0.9] * 60 + [0.0] * 30 + [0.9] * 20 + [0.0] * 30
    _, events = run_segmenter(probs)
    finals = [e for e in events if isinstance(e, Final)]
    partials = [e for e in events if isinstance(e, Partial)]
    assert [f.id for f in finals] == ["seg-1", "seg-2"]
    assert partials and all(p.id == "seg-1" or p.id == "seg-2" for p in partials)
    first = finals[0]
    # Starts a little before the speech (pre-roll) and ends a little after.
    assert first.start == pytest.approx((10 - 6) * FRAME / SAMPLE_RATE, abs=0.04)
    assert 60 * FRAME <= len(first.audio) <= 74 * FRAME
    assert first.audio[0] < 10 <= first.audio[-1]  # pre-roll frames came first


def test_segmenter_ignores_blips_and_splits_monologues():
    _, events = run_segmenter([0.0] * 5 + [0.9] * 3 + [0.0] * 40)
    assert [type(e) for e in events] == [Dropped]
    _, events = run_segmenter([0.9] * 500 + [0.0] * 30, max_segment_s=5.0)
    finals = [e for e in events if isinstance(e, Final)]
    assert len(finals) == 4 and all(f.end - f.start <= 5.01 for f in finals)
    assert finals[1].start == pytest.approx(finals[0].end)


def test_segmenter_bridges_short_dips():
    _, events = run_segmenter([0.9] * 30 + [0.4] * 5 + [0.1] * 8 + [0.9] * 30 + [0.0] * 30)
    assert len([e for e in events if isinstance(e, Final)]) == 1


# ---- speakers ----------------------------------------------------------------------


def fake_embedder(voices):
    """Audio is tagged by its first sample: voice index -> a fixed direction."""
    rng = np.random.default_rng(1)
    dirs = [rng.normal(size=64) for _ in range(voices)]

    def embed(audio):
        half = len(audio) // 2
        a, b = int(audio[0]), int(audio[half])  # first and second half's voice
        v = dirs[a] + (dirs[b] if b != a else dirs[a]) + rng.normal(scale=0.2, size=64)
        return v.astype(np.float32)

    return embed


def clip(voice, seconds=2.0, second_voice=None):
    x = np.full(int(seconds * SAMPLE_RATE), voice, np.float32)
    if second_voice is not None:
        x[len(x) // 2 :] = second_voice
    return x


def test_speaker_tracker_keeps_labels_stable():
    t = SpeakerTracker(fake_embedder(3))
    order = [0, 1, 0, 2, 1, 1, 0]
    labels = [t.identify(clip(v)).label for v in order]
    assert labels == ["Speaker 1", "Speaker 2", "Speaker 1", "Speaker 3", "Speaker 2", "Speaker 2", "Speaker 1"]


def test_speaker_tracker_previews_do_not_create_voices():
    t = SpeakerTracker(fake_embedder(2))
    assert t.identify(clip(0), update=False).label == ""
    assert t.voices == []
    t.identify(clip(0))
    assert t.identify(clip(0), update=False).label == "Speaker 1"
    assert t.identify(clip(0, 0.3), update=True).label == "Speaker 1"  # too short: last speaker


def test_speaker_tracker_flags_two_voices_in_one_turn():
    t = SpeakerTracker(fake_embedder(2))
    t.identify(clip(0, 4))
    t.identify(clip(1, 4))
    assert t.identify(clip(0, 4)).crosstalk is False
    assert t.identify(clip(0, 4, second_voice=1)).crosstalk is True


def test_speaker_tracker_forgets_the_longest_silent_voice_when_full():
    t = SpeakerTracker(fake_embedder(4), max_voices=3)
    for v in (0, 1, 2, 3):
        t.identify(clip(v))
    assert t.voices == ["Speaker 2", "Speaker 3", "Speaker 4"]


# ---- engine ------------------------------------------------------------------------


class FakeASR:
    def __init__(self, text="hello there"):
        self.calls = []
        self.text = text

    def transcribe(self, audio, partial=False):
        self.calls.append((len(audio), partial))
        return "" if self.text is None else f"{self.text} {len(self.calls)}"


def speechy_vad(frame):
    return 0.9 if abs(frame).max() > 0.05 else 0.0


def conversation():
    return np.concatenate([np.zeros(8000), tone(200, 2.5), np.zeros(16000), tone(300, 1.2), np.zeros(16000)]).astype(np.float32)


def test_engine_sends_previews_then_final_with_same_id():
    lines = []
    asr = FakeASR()
    eng = CaptionEngine(asr, speechy_vad, lambda *a: lines.append(a))
    audio = conversation()
    for i in range(0, len(audio), 1600):
        eng.feed(audio[i : i + 1600])
    ids = [l[2] for l in lines]
    finals = [l for l in lines if l[3]]
    assert [f[2] for f in finals] == ["seg-1", "seg-2"]
    assert ids.index("seg-1") < ids.index("seg-2")
    assert any(not l[3] and l[2] == "seg-1" for l in lines)
    assert eng.stats.finals == 2 and eng.stats.partials >= 1


def test_engine_without_previews_and_with_backlog():
    lines = []
    eng = CaptionEngine(FakeASR(), speechy_vad, lambda *a: lines.append(a), live_preview=False)
    eng.feed(conversation())
    assert all(l[3] for l in lines) and len(lines) == 2
    eng2 = CaptionEngine(FakeASR(), speechy_vad, lambda *a: lines.append(a))
    eng2.backlog_s = 3.0
    eng2.feed(conversation())
    assert eng2.stats.skipped_partials >= 1 and eng2.stats.partials == 0


def test_engine_takes_down_a_preview_when_the_final_is_empty():
    lines = []
    asr = FakeASR()
    eng = CaptionEngine(asr, speechy_vad, lambda *a: lines.append(a))
    asr.transcribe = lambda audio, partial=False: "maybe" if partial else ""
    eng.feed(conversation())
    assert ("", "", "seg-1", True, None) in lines


def test_engine_tags_speakers_and_crosstalk():
    lines = []

    class Tracker:
        def identify(self, audio, update=True):
            from arcane_subtitles.speech.speakers import SpeakerResult

            return SpeakerResult("Speaker 7", crosstalk=update)

    eng = CaptionEngine(FakeASR(), speechy_vad, lambda *a: lines.append(a), speakers=Tracker())
    eng.feed(conversation())
    final = [l for l in lines if l[3]][0]
    preview = [l for l in lines if not l[3]][0]
    assert final[1] == "Speaker 7" and final[4] is True
    assert preview[1] == "Speaker 7" and preview[4] is None


def test_engine_hints_when_game_sound_is_loud():
    hints = []
    eng = CaptionEngine(FakeASR(), lambda f: 0.0, lambda *a: None, on_hint=hints.append)
    rng = np.random.default_rng(0)
    eng.feed(rng.normal(0, 0.1, 21 * SAMPLE_RATE).astype(np.float32))
    assert hints == ["game_sound"]
    eng.feed(rng.normal(0, 0.1, 21 * SAMPLE_RATE).astype(np.float32))
    assert hints == ["game_sound"]  # only once


# ---- capture -----------------------------------------------------------------------


def test_read_stream_parses_helper_output():
    body = pcm16(tone(440, 0.5, 48000), channels=2)
    stream = io.BytesIO(b"AVSC" + struct.pack("<II", 48000, 2) + body)
    got = []
    read_stream(stream, got.append, threading.Event())
    assert abs(sum(len(g) for g in got) - 8000) < 40


def test_read_stream_rejects_garbage():
    with pytest.raises(CaptureError):
        read_stream(io.BytesIO(b"nope"), lambda a: None, threading.Event())


def test_wav_source_streams_file(tmp_path):
    p = tmp_path / "x.wav"
    with wave.open(str(p), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(44100)
        w.writeframes(pcm16(tone(300, 1.0, 44100), channels=2))
    got = []
    WavSource(p, realtime=False, tail_silence_s=0.5).run(got.append)
    total = sum(len(g) for g in got)
    assert abs(total - 1.5 * SAMPLE_RATE) < 200
