from arcane_subtitles.notice import NOTICE_VERSION, NoticeDialog
from arcane_subtitles.settings import Settings, load_settings, save_settings


def test_notice_builds(qapp):
    from PySide6.QtWidgets import QLabel

    d = NoticeDialog(first_run=True)
    text = " ".join(l.text() for l in d.findChildren(QLabel))
    assert "unofficial" in text and "at your own risk" in text


def test_accepting_notice_is_remembered(qapp, tmp_path, monkeypatch):
    from arcane_subtitles import app as app_mod

    path = tmp_path / "s.json"
    save_settings(Settings(), path)
    monkeypatch.setattr(app_mod.NoticeDialog, "exec", lambda self: NoticeDialog.Accepted)
    a = app_mod.App(path)
    assert a.ensure_notice_accepted()
    assert load_settings(path).accepted_notice_version == NOTICE_VERSION

    # Already accepted: not shown again.
    monkeypatch.setattr(app_mod.NoticeDialog, "exec", lambda self: (_ for _ in ()).throw(AssertionError("shown")))
    assert app_mod.App(path).ensure_notice_accepted()


def test_declining_notice_quits(qapp, tmp_path, monkeypatch):
    from arcane_subtitles import app as app_mod

    monkeypatch.setattr(app_mod.NoticeDialog, "exec", lambda self: NoticeDialog.Rejected)
    assert not app_mod.App(tmp_path / "s.json").ensure_notice_accepted()
