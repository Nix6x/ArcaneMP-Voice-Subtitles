import socket
import sys
import time

import pytest

from arcane_subtitles import ingame
from arcane_subtitles.lines import SubtitleBuffer
from arcane_subtitles.settings import Settings


def test_encode_state_format(clock):
    buf = SubtitleBuffer(clock=clock)
    buf.push("Seventh floor", speaker="Speaker 2", id="a", final=False)
    buf.push("weird\x1fchars\nhere", speaker="", id="b")
    data = ingame.encode_state(Settings(anchor="top", alignment="left"), buf, lambda l: 1.0, lambda sp: "#7e98bd")
    recs = data.decode().split("\n")
    assert recs[0] == "V\x1f1"
    s = recs[1].split("\x1f")
    assert s[0] == "S" and s[2] == "top" and s[6] == "left" and len(s) == 10
    l1 = recs[2].split("\x1f")
    assert l1 == ["L", "#7e98bd", "", "1", "1.00", "Speaker 2", "Seventh floor"]
    l2 = recs[3].split("\x1f")
    assert len(l2) == 7 and l2[6] == "weird chars here"


@pytest.mark.skipif(sys.platform == "win32", reason="checks the non-Windows fallback")
def test_find_game_pid_is_none_off_windows():
    assert ingame.find_game_pid() is None


@pytest.mark.skipif(sys.platform == "win32", reason="checks the non-Windows fallback")
def test_inject_refuses_off_windows(tmp_path):
    with pytest.raises(ingame.InjectError):
        ingame.inject(1234, tmp_path / "x.dll")


def _pump(qapp, cond, secs=2.0):
    end = time.time() + secs
    while not cond() and time.time() < end:
        qapp.processEvents()
        time.sleep(0.01)
    return cond()


def test_bridge_hands_off_to_dll_and_back(qapp, tmp_path, monkeypatch):
    """A fake DLL: listens for state, sends heartbeats. The passive overlay hides
    while the DLL says it's rendering, and comes back when the heartbeat stops."""
    from arcane_subtitles.app import App
    from arcane_subtitles.settings import save_settings

    path = tmp_path / "s.json"
    save_settings(Settings(ingame_enabled=True, accepted_ingame_notice_version=1, accepted_notice_version=1), path)
    app = App(path)
    app.start()
    assert app.bridge is not None
    assert app.overlay.isVisible()

    dll_rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    dll_rx.bind(("127.0.0.1", ingame.STATE_PORT))
    dll_rx.settimeout(0.05)
    beat = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        beat.sendto(b"arcane-ingame 1 rendering", ("127.0.0.1", ingame.HEARTBEAT_PORT))
        assert _pump(qapp, lambda: app.bridge.status == "rendering")
        assert not app.overlay.isVisible()

        app.overlay.push("Hello from the crowd", "Speaker 1")
        got = []

        def received():
            try:
                got.append(dll_rx.recv(20000))
            except socket.timeout:
                pass
            return any(b"Hello from the crowd" in g for g in got)

        assert _pump(qapp, received)

        app.remove_from_game()
        assert _pump(qapp, lambda: (received() or True) and any(g == b"U" for g in got))

        # Heartbeat stops: passive overlay comes back.
        monkeypatch.setattr(ingame.IngameBridge, "HEARTBEAT_TIMEOUT_S", 0.1)
        assert _pump(qapp, lambda: app.bridge.status == "off")
        assert app.overlay.isVisible()
    finally:
        dll_rx.close()
        beat.close()
        app.bridge._rx.close()


def test_turning_on_needs_risk_acceptance(qapp, monkeypatch, tmp_path):
    from arcane_subtitles import notice
    from arcane_subtitles.settings_dialog import SettingsDialog

    monkeypatch.setattr(ingame, "find_dll", lambda: tmp_path / "fake.dll")
    monkeypatch.setattr(notice.IngameRiskDialog, "exec", lambda self: notice.IngameRiskDialog.Rejected)
    d = SettingsDialog(Settings(), cuda_devices=None)
    d.ingame.setChecked(True)
    assert not d.ingame.isChecked()
    assert not d.current().ingame_enabled

    monkeypatch.setattr(notice.IngameRiskDialog, "exec", lambda self: notice.IngameRiskDialog.Accepted)
    d.ingame.setChecked(True)
    cur = d.current()
    assert cur.ingame_enabled and cur.accepted_ingame_notice_version == notice.INGAME_NOTICE_VERSION


def test_risk_dialog_needs_checkbox(qapp):
    from arcane_subtitles.notice import IngameRiskDialog

    d = IngameRiskDialog()
    assert not d.enable.isEnabled()
    d.confirm.setChecked(True)
    assert d.enable.isEnabled()


def test_overlay_only_build_disables_option(qapp, monkeypatch):
    from arcane_subtitles.settings_dialog import SettingsDialog

    monkeypatch.setattr(ingame, "find_dll", lambda: None)
    d = SettingsDialog(Settings(), cuda_devices=None)
    assert not d.ingame.isEnabled()


def test_ingame_build_offers_once(qapp, monkeypatch, tmp_path):
    from arcane_subtitles import app as app_mod
    from arcane_subtitles.settings import load_settings

    monkeypatch.setattr(app_mod, "find_dll", lambda: tmp_path / "fake.dll")
    shown = []
    monkeypatch.setattr(app_mod.IngameRiskDialog, "exec", lambda self: shown.append(1) or app_mod.IngameRiskDialog.Rejected)
    path = tmp_path / "s.json"
    a = app_mod.App(path)
    a.offer_ingame_once()
    a.offer_ingame_once()
    assert shown == [1]
    s = load_settings(path)
    assert s.ingame_offered and not s.ingame_enabled


def test_game_found_under_the_launchers_process_name():
    from arcane_subtitles.ingame import is_game_process

    game = r"D:\SteamLibrary\steamapps\common\Hogwarts Legacy\Phoenix\Binaries\Win64\HogwartsLegacy.exe"
    assert is_game_process("ArcaneMPLauncher.exe", game)
    assert not is_game_process("ArcaneMPLauncher.exe", r"D:\ArcaneMP-1.16.4\client\ArcaneMPLauncher.exe")
    assert not is_game_process("ArcaneMPLauncher.exe", None)
    assert is_game_process("HogwartsLegacy.exe", None)
    assert not is_game_process("ArcaneMPLauncher.exe", r"C:\x\NotHogwartsLegacy.exe")


def test_game_window_recognised():
    from arcane_subtitles.ingame import is_game_window

    assert is_game_window("Hogwarts Legacy", "SomeClass")
    assert is_game_window("", "UnrealWindow")
    assert not is_game_window("ArcaneMP", "Chrome_WidgetWin_1")
