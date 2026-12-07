"""Match captions to the players who said them.

The audio is one mixed stream, so the transcriber can't tell who spoke. The
optional ArcaneMP server resource can: it reports when each nearby player
starts and stops talking. A caption is matched to the player whose talking
overlaps it most.

Whisper output lags the speech, so a caption's window reaches back
``lookback_s`` before it was first seen. When the transcriber also separates
voices ("Speaker 1", "Speaker 2"), each match is remembered as a vote, so a
voice that keeps lining up with one player maps to them even when several
people talk at once.
"""

from __future__ import annotations

import time
from collections import defaultdict
from dataclasses import dataclass, field


@dataclass
class Talker:
    id: int
    name: str = ""
    distance: float | None = None
    talking_since: float | None = None
    intervals: list[tuple[float, float]] = field(default_factory=list)  # finished talk spans


class TalkTracker:
    HISTORY_S = 60.0
    MIN_OVERLAP_S = 0.15
    VOTE_SHARE = 0.6  # a voice maps to a player once they hold this share of its votes

    def __init__(self, clock=time.monotonic, lookback_s: float = 2.5):
        self._clock = clock
        self.lookback_s = lookback_s
        self.talkers: dict[int, Talker] = {}
        self._votes: dict[str, dict[int, float]] = defaultdict(lambda: defaultdict(float))

    # ---- input from the server resource -----------------------------------

    def on_voice(self, player_id: int, name: str, talking: bool, distance: float | None = None) -> None:
        now = self._clock()
        t = self.talkers.get(player_id)
        if t is None:
            t = self.talkers[player_id] = Talker(player_id)
        if name:
            t.name = name
        t.distance = distance
        if talking and t.talking_since is None:
            t.talking_since = now
        elif not talking and t.talking_since is not None:
            t.intervals.append((t.talking_since, now))
            t.talking_since = None
        self._prune(now)

    def clear(self) -> None:
        self.talkers.clear()
        self._votes.clear()

    def name_of(self, player_id: int) -> str:
        t = self.talkers.get(player_id)
        return t.name if t else ""

    # ---- matching ---------------------------------------------------------

    def overlaps(self, start: float, end: float) -> dict[int, float]:
        """Seconds each player spent talking inside [start - lookback, end]."""
        lo = start - self.lookback_s
        now = self._clock()
        out: dict[int, float] = {}
        for t in self.talkers.values():
            spans = list(t.intervals)
            if t.talking_since is not None:
                spans.append((t.talking_since, max(now, end)))
            total = sum(max(0.0, min(e, end) - max(s, lo)) for s, e in spans)
            if total >= self.MIN_OVERLAP_S:
                out[t.id] = total
        return out

    def attribute(self, start: float, end: float, voice_label: str = "", vote: bool = False) -> int | None:
        """The player who most likely said a caption spoken between start and end.

        Pass ``vote=True`` once per finished caption so the voice-to-player
        mapping learns from it."""
        overlap = self.overlaps(start, end)
        if voice_label and vote:
            for pid, secs in overlap.items():
                self._votes[voice_label][pid] += secs
        if voice_label:
            mapped = self.player_for_voice(voice_label)
            if mapped is not None and (mapped in overlap or not overlap):
                return mapped
        if not overlap:
            return None
        # Closest wins a tie: they are the loudest in the mix.
        return max(overlap, key=lambda pid: (overlap[pid], -(self.talkers[pid].distance or 0)))

    def player_for_voice(self, voice_label: str) -> int | None:
        votes = self._votes.get(voice_label)
        if not votes:
            return None
        total = sum(votes.values())
        pid, best = max(votes.items(), key=lambda kv: kv[1])
        return pid if total > 0 and best / total >= self.VOTE_SHARE else None

    def _prune(self, now: float) -> None:
        cutoff = now - self.HISTORY_S
        for t in self.talkers.values():
            t.intervals = [(s, e) for s, e in t.intervals if e >= cutoff]
