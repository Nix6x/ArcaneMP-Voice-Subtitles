import json

from arcane_subtitles.settings import Settings, load_settings, save_settings


def test_round_trip(tmp_path):
    path = tmp_path / "s.json"
    s = Settings(font_size=40, anchor="top", whisper_model="medium", whisper_device="cuda")
    save_settings(s, path)
    assert load_settings(path) == s


def test_missing_or_corrupt_file_gives_defaults(tmp_path):
    assert load_settings(tmp_path / "nope.json") == Settings()
    bad = tmp_path / "bad.json"
    bad.write_text("{not json")
    assert load_settings(bad) == Settings()
    bad.write_text("[1, 2]")
    assert load_settings(bad) == Settings()


def test_bad_values_are_clamped_or_reset(tmp_path):
    path = tmp_path / "s.json"
    path.write_text(json.dumps({
        "font_size": 500,
        "line_duration_s": "abc",
        "anchor": "middle",
        "whisper_model": "huge",
        "background_opacity": -3,
        "unknown_key": 1,
    }))
    s = load_settings(path)
    assert s.font_size == 96
    assert s.line_duration_s == Settings().line_duration_s
    assert s.anchor == "bottom"
    assert s.whisper_model == "small"
    assert s.background_opacity == 0.0


def test_cpu_cannot_use_float16():
    s = Settings(whisper_device="cpu", whisper_compute_type="float16").validated()
    assert s.whisper_compute_type == "int8"
    s = Settings(whisper_device="cuda", whisper_compute_type="float16").validated()
    assert s.whisper_compute_type == "float16"


def test_listening_options_validate():
    s = Settings.from_dict({"audio_source": "mic", "live_captions": "yes", "tell_voices_apart": False,
                            "listen_enabled": 0})
    assert s.audio_source == "game"
    assert s.live_captions is True  # bad value -> default
    assert s.tell_voices_apart is False
    assert s.listen_enabled is True
    assert Settings.from_dict({"audio_source": "system"}).audio_source == "system"
