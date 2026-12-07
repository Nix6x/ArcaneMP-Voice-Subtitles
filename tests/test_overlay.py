from PySide6.QtCore import Qt

from arcane_subtitles.overlay import OverlayWindow
from arcane_subtitles.settings import Settings


def test_window_is_click_through_and_on_top(qapp, clock):
    w = OverlayWindow(Settings(), clock=clock)
    flags = w.windowFlags()
    assert flags & Qt.WindowTransparentForInput
    assert flags & Qt.WindowStaysOnTopHint
    assert flags & Qt.FramelessWindowHint
    assert flags & Qt.Tool
    assert w.testAttribute(Qt.WA_TranslucentBackground)


def test_anchor_and_margin_position(qapp, clock):
    w = OverlayWindow(Settings(anchor="bottom", vertical_margin_pct=10), clock=clock)
    w.push("hello")
    geo = w.geometry()
    sh = qapp.primaryScreen().geometry()
    assert abs((sh.bottom() + 1 - geo.bottom() - 1) - sh.height() * 0.10) <= 1
    w.apply_settings(Settings(anchor="top", vertical_margin_pct=5))
    assert abs(w.geometry().top() - sh.top() - sh.height() * 0.05) <= 1


def test_height_grows_with_lines_and_font(qapp, clock):
    w = OverlayWindow(Settings(font_size=20, max_lines=5), clock=clock)
    w.push("one")
    h1 = w.height()
    w.push("two")
    assert w.height() > h1
    w.apply_settings(Settings(font_size=40, max_lines=5))
    assert w.height() > h1 * 1.8


def test_long_line_wraps(qapp, clock):
    w = OverlayWindow(Settings(max_width_pct=20, max_rows_per_line=10), clock=clock)
    w.push("word " * 60)
    (block,) = w._blocks
    assert len(block.rows) > 1


def test_long_line_keeps_newest_words(qapp, clock):
    w = OverlayWindow(Settings(max_width_pct=20, max_rows_per_line=2), clock=clock)
    w.push(" ".join(f"w{i}" for i in range(200)))
    (block,) = w._blocks
    assert len(block.rows) == 2
    assert block.rows[0][0].startswith("\u2026")
    assert block.rows[-1][-1] == "w199"


def test_crosstalk_tag_shown_and_can_be_hidden(qapp, clock):
    w = OverlayWindow(Settings(), clock=clock)
    w.push("I think we should", "Speaker 1", "a", final=False)
    w.push("No wait", "Speaker 2", "b", final=False)
    assert [b.tag for b in w._blocks] == ["crosstalk", "crosstalk"]
    w.apply_settings(Settings(show_crosstalk=False))
    assert [b.tag for b in w._blocks] == ["", ""]


def test_speakers_get_house_colours(qapp, clock):
    from arcane_subtitles import theme

    w = OverlayWindow(Settings(), clock=clock)
    for n in range(1, 5):
        w.push("hi", f"Speaker {n}", id=str(n))
    assert [b.color.name() for b in w._blocks] == list(theme.SPEAKER_PALETTE[:4])
    w.apply_settings(Settings(color_per_speaker=False, speaker_color="#123456"))
    assert {b.color.name() for b in w._blocks} == {"#123456"}


def test_preview_lines_toggle(qapp, clock):
    w = OverlayWindow(Settings(), clock=clock)
    w.set_preview(True)
    assert len(w.buffer.visible()) == 2
    clock.t += 1000
    w.buffer.expire()
    assert len(w.buffer.visible()) == 2  # preview lines don't time out
    w.set_preview(False)
    assert w.buffer.visible() == []


def test_paints_without_error(qapp, clock):
    w = OverlayWindow(Settings(), clock=clock)
    w.push("Seventh floor, past the tapestry.", speaker="Tobias")
    img = w.grab()
    assert not img.isNull()
