"""Turning the game's voice chat into caption lines, all on this PC.

    capture   the game's sound, via a small WASAPI process-loopback helper
    resample  to 16 kHz mono
    vad       Silero voice activity detection, 32 ms at a time
    segmenter cuts speech into turns and asks for live previews
    speakers  tells voices apart (Speaker 1, Speaker 2, ...) and spots crosstalk
    asr       faster-whisper transcription on CPU or NVIDIA GPU
    engine    ties the above together without any GUI
    pipeline  runs the engine on worker threads for the Qt app

Nothing is recorded or sent anywhere: audio lives only in memory for the few
seconds it takes to transcribe it.
"""

SAMPLE_RATE = 16000
