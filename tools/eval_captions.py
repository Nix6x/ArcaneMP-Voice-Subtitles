"""Runs the caption engine on a scripted 'crowd' built from WAV files and
prints the captions, who they were given to, and how long each one took.

    python tools/eval_captions.py --wavs a.wav b.wav c.wav [--whisper small] [--sherpa-whisper DIR]

The conversation: speaker A, a pause, speaker B, A again, then B and A talking
over each other. Each WAV should hold one person. Uses faster-whisper unless
--sherpa-whisper points at a sherpa-onnx Whisper model folder (handy where
Hugging Face can't be reached). Nothing here ships with the app.
"""

from __future__ import annotations

import argparse
import sys
import time
import wave
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from arcane_subtitles.speech import SAMPLE_RATE  # noqa: E402
from arcane_subtitles.speech.engine import CaptionEngine  # noqa: E402
from arcane_subtitles.speech.resample import Resampler  # noqa: E402
from arcane_subtitles.speech.speakers import SpeakerTracker, sherpa_embedder  # noqa: E402
from arcane_subtitles.speech.vad import make_vad  # noqa: E402


def load(path) -> np.ndarray:
    with wave.open(str(path)) as w:
        return Resampler(w.getframerate(), w.getnchannels()).feed(w.readframes(w.getnframes()))


def silence(s: float) -> np.ndarray:
    return np.zeros(int(s * SAMPLE_RATE), np.float32)


def crowd(a: np.ndarray, b: np.ndarray, noise_db: float | None) -> tuple[np.ndarray, list[tuple[str, float, float]]]:
    """A, B, A, then A and B overlapping. Returns mix and (who, start, end) truth."""
    parts, truth, t = [], [], 0.0

    def add(x, who):
        nonlocal t
        parts.append(x)
        if who:
            truth.append((who, t, t + len(x) / SAMPLE_RATE))
        t += len(x) / SAMPLE_RATE

    add(silence(1.0), "")
    add(a[: 6 * SAMPLE_RATE], "A")
    add(silence(1.2), "")
    add(b[: 7 * SAMPLE_RATE], "B")
    add(silence(0.9), "")
    add(a[: 4 * SAMPLE_RATE] * 0.9, "A")
    add(silence(1.0), "")
    # Crosstalk: B starts while A is still going.
    seg_a, seg_b = a[-4 * SAMPLE_RATE :], b[-5 * SAMPLE_RATE :]
    overlap = np.zeros(int(6.5 * SAMPLE_RATE), np.float32)
    overlap[: len(seg_a)] += seg_a
    overlap[int(1.5 * SAMPLE_RATE) : int(1.5 * SAMPLE_RATE) + len(seg_b)] += seg_b * 0.8
    add(overlap, "A+B")
    add(silence(1.5), "")
    mix = np.concatenate(parts)
    if noise_db is not None:
        rng = np.random.default_rng(0)
        mix = mix + rng.normal(0, 10 ** (noise_db / 20), len(mix)).astype(np.float32)
    return np.clip(mix, -1, 1), truth


class SherpaWhisper:
    def __init__(self, folder: Path):
        import sherpa_onnx

        enc = next(folder.glob("*encoder.int8.onnx"))
        dec = next(folder.glob("*decoder.int8.onnx"))
        tokens = next(folder.glob("*tokens.txt"))
        self._r = sherpa_onnx.OfflineRecognizer.from_whisper(
            encoder=str(enc), decoder=str(dec), tokens=str(tokens), num_threads=2, language="en")

    def transcribe(self, audio, partial=False):
        s = self._r.create_stream()
        s.accept_waveform(SAMPLE_RATE, audio)
        self._r.decode_stream(s)
        return s.result.text.strip()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--wavs", nargs=2, required=True, metavar=("A", "B"))
    ap.add_argument("--whisper", default="small")
    ap.add_argument("--device", default="auto")
    ap.add_argument("--sherpa-whisper", type=Path)
    ap.add_argument("--speaker-model", type=Path, required=True)
    ap.add_argument("--noise-db", type=float, help="add white noise at this level (dBFS), e.g. -40")
    ap.add_argument("--no-preview", action="store_true")
    args = ap.parse_args()

    if args.sherpa_whisper:
        asr = SherpaWhisper(args.sherpa_whisper)
        label = f"sherpa-onnx {args.sherpa_whisper.name}"
    else:
        from arcane_subtitles.speech.asr import WhisperEngine

        asr = WhisperEngine(args.whisper, args.device)
        info = asr.load()
        label = f"faster-whisper {info.model} {info.device}/{info.compute_type} {info.note}"
    mix, truth = crowd(load(args.wavs[0]), load(args.wavs[1]), args.noise_db)
    speakers = SpeakerTracker(sherpa_embedder(args.speaker_model))
    lines = []
    clock = {"t": 0.0}

    def on_line(text, speaker, id, final, crosstalk):
        lines.append((clock["t"], id, final, speaker, crosstalk, text))

    engine = CaptionEngine(asr, make_vad(), on_line, speakers=speakers, live_preview=not args.no_preview)
    t0 = time.perf_counter()
    step = SAMPLE_RATE // 10
    for i in range(0, len(mix), step):
        clock["t"] = (i + step) / SAMPLE_RATE
        engine.feed(mix[i : i + step])
    engine.flush()
    wall = time.perf_counter() - t0

    print(f"engine: {label}")
    print("truth:", ", ".join(f"{w} {s:.1f}-{e:.1f}s" for w, s, e in truth))
    for t, id, final, spk, ct, text in lines:
        kind = "FINAL" if final else "live "
        print(f"  @{t:5.1f}s {kind} {id:6} {spk or '-':10} {'[crosstalk] ' if ct else ''}{text}")
    audio_s = len(mix) / SAMPLE_RATE
    print(f"audio {audio_s:.1f}s processed in {wall:.1f}s (real-time factor {wall / audio_s:.2f})")
    print("stats:", engine.stats.summary(engine.segmenter.end_frames * 0.032))
    return 0


if __name__ == "__main__":
    sys.exit(main())
