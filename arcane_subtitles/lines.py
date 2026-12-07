"""The list of subtitle lines currently on screen, independent of any GUI.

A line can be sent once (final) or streamed: send it several times with the
same ``id`` and ``final=False`` while the speaker is still talking, then once
more with ``final=True``. A line only starts its countdown once it is final,
so a long sentence doesn't vanish halfway through.
"""

from __future__ import annotations

import itertools
import time
from dataclasses import dataclass, field

_auto_ids = itertools.count(1)


@dataclass
class SubtitleLine:
    text: str
    speaker: str = ""
    id: str = field(default_factory=lambda: f"auto-{next(_auto_ids)}")
    final: bool = True
    updated_at: float = 0.0  # monotonic seconds

    def expires_at(self, duration_s: float) -> float | None:
        return self.updated_at + duration_s if self.final else None


class SubtitleBuffer:
    def __init__(self, max_lines: int = 3, line_duration_s: float = 5.0, clock=time.monotonic):
        self.max_lines = max_lines
        self.line_duration_s = line_duration_s
        self._clock = clock
        self._lines: list[SubtitleLine] = []

    def push(self, text: str, speaker: str = "", id: str | None = None, final: bool = True) -> SubtitleLine:
        """Add a line, or update the line with the same id in place."""
        text = " ".join(str(text).split())
        now = self._clock()
        if id is not None:
            for line in self._lines:
                if line.id == id:
                    line.text, line.speaker, line.final, line.updated_at = text, speaker, final, now
                    if not text:
                        self._lines.remove(line)
                    return line
        line = SubtitleLine(text=text, speaker=speaker, final=final, updated_at=now)
        if id is not None:
            line.id = id
        if text:
            self._lines.append(line)
            self._trim()
        return line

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

    def set_limits(self, max_lines: int, line_duration_s: float) -> None:
        self.max_lines = max_lines
        self.line_duration_s = line_duration_s
        self._trim()

    def _trim(self) -> None:
        while len(self._lines) > self.max_lines:
            # Drop the oldest finished line first; keep in-progress lines if we can.
            victim = next((l for l in self._lines if l.final), self._lines[0])
            self._lines.remove(victim)
