"""The list of subtitle lines currently on screen, independent of any GUI.

A line can be sent once (final) or streamed: send it several times with the
same ``id`` and ``final=False`` while the speaker is still talking, then once
more with ``final=True``. A line only starts its countdown once it is final,
so a long sentence doesn't vanish halfway through.

Crowds:

* Each named speaker owns at most one line. When someone who is already on
  screen says something new, it is added to the end of their line instead of
  taking another slot, and the line's countdown starts again. The overlay
  trims the start of long lines, so the newest words are always visible.
* When two different speakers are mid-sentence at the same time, both lines
  are tagged as crosstalk. The transcription engine can also set the tag
  itself if it knows better.
"""

from __future__ import annotations

import itertools
import time
from dataclasses import dataclass, field

_auto_ids = itertools.count(1)


@dataclass
class SubtitleLine:
    text: str  # the utterance currently being transcribed (or the last one)
    speaker: str = ""
    id: str = field(default_factory=lambda: f"auto-{next(_auto_ids)}")
    final: bool = True
    updated_at: float = 0.0  # monotonic seconds
    earlier: str = ""  # what this speaker said before, still on screen
    crosstalk: bool = False

    @property
    def display_text(self) -> str:
        return f"{self.earlier} {self.text}".strip()

    def expires_at(self, duration_s: float) -> float | None:
        return self.updated_at + duration_s if self.final else None


class SubtitleBuffer:
    def __init__(
        self,
        max_lines: int = 4,
        line_duration_s: float = 5.0,
        clock=time.monotonic,
        merge_speakers: bool = True,
    ):
        self.max_lines = max_lines
        self.line_duration_s = line_duration_s
        self.merge_speakers = merge_speakers
        self._clock = clock
        self._lines: list[SubtitleLine] = []

    def push(
        self,
        text: str,
        speaker: str = "",
        id: str | None = None,
        final: bool = True,
        crosstalk: bool | None = None,
    ) -> SubtitleLine | None:
        """Add a line, or update the line with the same id (or speaker) in place.

        Returns the line that now holds the text, or None if nothing is shown.
        """
        text = " ".join(str(text).split())
        speaker = speaker.strip()
        now = self._clock()

        line = self._find(id) if id is not None else None
        if line is None and speaker and self.merge_speakers:
            line = next((l for l in self._lines if l.speaker == speaker), None)
            if line is not None:
                # Same person, new utterance: carry on in their existing line.
                if line.final:
                    line.earlier = line.display_text
                    line.crosstalk = False
                line.id = id if id is not None else f"auto-{next(_auto_ids)}"

        if line is not None:
            line.text, line.speaker, line.final, line.updated_at = text, speaker or line.speaker, final, now
            if not line.display_text:
                self._lines.remove(line)
                return None
        else:
            if not text:
                return None
            line = SubtitleLine(text=text, speaker=speaker, final=final, updated_at=now)
            if id is not None:
                line.id = id
            self._lines.append(line)

        if crosstalk is not None:
            line.crosstalk = crosstalk
        else:
            self._mark_crosstalk(line)
        self._trim()
        return line if line in self._lines else None

    def clear(self) -> None:
        self._lines.clear()

    def expire(self) -> bool:
        """Drop lines whose time is up. Returns True if anything changed."""
        now = self._clock()
        before = len(self._lines)
        self._lines = [l for l in self._lines if (l.expires_at(self.line_duration_s) or now + 1) > now]
        return len(self._lines) != before

    def visible(self) -> list[SubtitleLine]:
        return list(self._lines)

    def next_expiry(self) -> float | None:
        """Monotonic time at which the next line will expire, if any."""
        times = [t for l in self._lines if (t := l.expires_at(self.line_duration_s)) is not None]
        return min(times) if times else None

    def set_limits(self, max_lines: int, line_duration_s: float, merge_speakers: bool | None = None) -> None:
        self.max_lines = max_lines
        self.line_duration_s = line_duration_s
        if merge_speakers is not None:
            self.merge_speakers = merge_speakers
        self._trim()

    def _find(self, id: str) -> SubtitleLine | None:
        return next((l for l in self._lines if l.id == id), None)

    def _mark_crosstalk(self, line: SubtitleLine) -> None:
        if line.final or line.id.startswith("__preview"):
            return
        for other in self._lines:
            if other is line or other.final or other.id.startswith("__preview"):
                continue
            different = (other.speaker != line.speaker) if (other.speaker and line.speaker) else True
            if different:
                other.crosstalk = line.crosstalk = True

    def _trim(self) -> None:
        while len(self._lines) > self.max_lines:
            # Drop the oldest finished line first; keep in-progress lines if we can.
            victim = next((l for l in self._lines if l.final), self._lines[0])
            self._lines.remove(victim)
