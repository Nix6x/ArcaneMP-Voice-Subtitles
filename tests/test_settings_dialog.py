from arcane_subtitles.settings import Settings
from arcane_subtitles.settings_dialog import SettingsDialog


def test_dialog_round_trips_settings(qapp):
    s = Settings(font_size=33, anchor="top", alignment="left", line_duration_s=7.5,
                 max_lines=4, whisper_model="large-v3-turbo", whisper_device="cuda",
                 whisper_compute_type="float16", language="de", audio_source="system",
                 live_captions=False, tell_voices_apart=False)
    d = SettingsDialog(s, cuda_devices=1)
    cur = d.current()
    for name in ("font_size", "anchor", "alignment", "line_duration_s", "max_lines",
                 "whisper_model", "whisper_device", "whisper_compute_type", "language",
                 "audio_source", "live_captions", "tell_voices_apart"):
        assert getattr(cur, name) == getattr(s, name), name


def test_live_preview_and_cancel_reverts(qapp):
    s = Settings()
    d = SettingsDialog(s, cuda_devices=0)
    seen = []
    d.previewChanged.connect(seen.append)
    d.font_size.setValue(50)
    assert seen[-1].font_size == 50
    d.reject()
    assert seen[-1] == s.validated()


def test_cpu_disables_float16(qapp):
    d = SettingsDialog(Settings(whisper_device="cuda", whisper_compute_type="float16"), cuda_devices=0)
    d.device.setCurrentIndex(d.device.findData("cpu"))
    assert d.current().whisper_compute_type == "int8"
    assert "No NVIDIA GPU" in d.gpu_status.text()


def test_ok_emits_saved(qapp):
    d = SettingsDialog(Settings(), cuda_devices=None)
    saved = []
    d.saved.connect(saved.append)
    d.duration.setValue(9)
    d.accept()
    assert saved[0].line_duration_s == 9
