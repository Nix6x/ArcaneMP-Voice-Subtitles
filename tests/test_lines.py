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


def test_same_speaker_extends_own_line(clock):
    b = SubtitleBuffer(max_lines=4, line_duration_s=5, clock=clock)
    b.push("Hello there.", speaker="Speaker 1", id="u1")
    b.push("Hi!", speaker="Speaker 2", id="u2")
    clock.t += 3
    b.push("Follow me", speaker="Speaker 1", id="u3", final=False)
    texts = [(l.speaker, l.display_text) for l in b.visible()]
    assert texts == [("Speaker 1", "Hello there. Follow me"), ("Speaker 2", "Hi!")]
    # Streaming updates of the new utterance keep the earlier words.
    b.push("Follow me upstairs.", speaker="Speaker 1", id="u3", final=True)
    assert b.visible()[0].display_text == "Hello there. Follow me upstairs."
    # Its countdown restarted: Speaker 2 expires first.
    clock.t += 2.5
    assert b.expire()
    assert [l.speaker for l in b.visible()] == ["Speaker 1"]


def test_merge_can_be_turned_off(clock):
    b = SubtitleBuffer(max_lines=4, clock=clock, merge_speakers=False)
    b.push("one", speaker="A")
    b.push("two", speaker="A")
    assert len(b.visible()) == 2


def test_crosstalk_marks_overlapping_live_lines(clock):
    b = SubtitleBuffer(clock=clock)
    b.push("I was", speaker="Speaker 1", id="a", final=False)
    assert not b.visible()[0].crosstalk
    b.push("Over here", speaker="Speaker 2", id="b", final=False)
    assert all(l.crosstalk for l in b.visible())


def test_no_crosstalk_when_one_finished_before_other_started(clock):
    b = SubtitleBuffer(clock=clock)
    b.push("Done talking.", speaker="Speaker 1", id="a", final=True)
    b.push("My turn", speaker="Speaker 2", id="b", final=False)
    assert not any(l.crosstalk for l in b.visible())


def test_engine_can_override_crosstalk(clock):
    b = SubtitleBuffer(clock=clock)
    b.push("x", speaker="A", id="a", final=False)
    line = b.push("y", speaker="B", id="b", final=False, crosstalk=False)
    assert line.crosstalk is False
