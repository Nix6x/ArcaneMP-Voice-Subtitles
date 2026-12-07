from arcane_subtitles.lines import SubtitleBuffer


def test_lines_expire_after_duration(clock):
    b = SubtitleBuffer(max_lines=3, line_duration_s=5, clock=clock)
    b.push("hello")
    clock.t += 4.9
    assert not b.expire()
    clock.t += 0.2
    assert b.expire()
    assert b.visible() == []


def test_max_lines_drops_oldest(clock):
    b = SubtitleBuffer(max_lines=2, line_duration_s=5, clock=clock)
    for t in ("one", "two", "three"):
        b.push(t)
    assert [l.text for l in b.visible()] == ["two", "three"]


def test_streaming_update_in_place_and_no_expiry_until_final(clock):
    b = SubtitleBuffer(max_lines=3, line_duration_s=2, clock=clock)
    b.push("hel", speaker="A", id="u1", final=False)
    clock.t += 10
    assert not b.expire()
    b.push("hello there", speaker="A", id="u1", final=True)
    assert [l.text for l in b.visible()] == ["hello there"]
    clock.t += 2.1
    assert b.expire()


def test_trim_prefers_dropping_finished_lines(clock):
    b = SubtitleBuffer(max_lines=2, line_duration_s=5, clock=clock)
    b.push("still talking", id="live", final=False)
    b.push("done one")
    b.push("done two")
    assert [l.text for l in b.visible()] == ["still talking", "done two"]


def test_empty_text_removes_line(clock):
    b = SubtitleBuffer(clock=clock)
    b.push("x", id="a", final=False)
    b.push("", id="a")
    assert b.visible() == []
    b.push("   ")
    assert b.visible() == []
