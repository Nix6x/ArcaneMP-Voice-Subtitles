from arcane_subtitles.attribution import TalkTracker


def test_single_talker_is_matched(clock):
    t = TalkTracker(clock)
    t.on_voice(7, "Nix", True)
    clock.t += 2
    t.on_voice(7, "Nix", False)
    clock.t += 0.8  # Whisper output arrives after the speech
    assert t.attribute(clock.t, clock.t) == 7
    assert t.name_of(7) == "Nix"


def test_nobody_talking_gives_none(clock):
    t = TalkTracker(clock)
    assert t.attribute(clock.t, clock.t + 1) is None
    t.on_voice(3, "A", True)
    t.on_voice(3, "A", False)  # zero-length blip
    assert t.attribute(clock.t, clock.t) is None


def test_old_speech_outside_lookback_is_ignored(clock):
    t = TalkTracker(clock, lookback_s=2.0)
    t.on_voice(1, "Old", True)
    clock.t += 1
    t.on_voice(1, "Old", False)
    clock.t += 10
    t.on_voice(2, "New", True)
    clock.t += 1.5
    assert t.attribute(clock.t, clock.t) == 2


def test_most_overlap_wins(clock):
    t = TalkTracker(clock)
    t.on_voice(1, "Short", True)
    t.on_voice(2, "Long", True)
    clock.t += 0.5
    t.on_voice(1, "Short", False)
    clock.t += 2.0
    assert t.attribute(clock.t - 2.5, clock.t) == 2


def test_voice_labels_learn_players_in_crowds(clock):
    t = TalkTracker(clock)
    # Alone first: Speaker 1 is clearly player 10, Speaker 2 is player 20.
    for pid, label in ((10, "Speaker 1"), (20, "Speaker 2"), (10, "Speaker 1"), (20, "Speaker 2")):
        t.on_voice(pid, f"p{pid}", True)
        start = clock.t
        clock.t += 1.5
        t.on_voice(pid, f"p{pid}", False)
        clock.t += 0.5
        assert t.attribute(start, clock.t, label, vote=True) == pid
        clock.t += 5
    assert t.player_for_voice("Speaker 1") == 10
    # Now both talk at once, player 20 slightly longer; the voice label decides.
    t.on_voice(10, "p10", True)
    t.on_voice(20, "p20", True)
    start = clock.t
    clock.t += 2
    assert t.attribute(start, clock.t, "Speaker 1") == 10
    assert t.attribute(start, clock.t, "Speaker 2") == 20


def test_mapped_voice_not_talking_falls_back_to_overlap(clock):
    t = TalkTracker(clock)
    t.on_voice(10, "a", True)
    clock.t += 1
    t.on_voice(10, "a", False)
    t.attribute(clock.t - 1, clock.t, "Speaker 1", vote=True)
    clock.t += 30
    t.on_voice(30, "c", True)
    clock.t += 1
    assert t.attribute(clock.t - 1, clock.t, "Speaker 1") == 30
