"""A tiny local feed so another process (e.g. the transcription engine) can put
lines on the overlay.

Each UDP datagram sent to 127.0.0.1:<feed_port> is one JSON object:

    {"text": "Hello there", "speaker": "Speaker 2", "id": "utt-12", "final": false}
    {"clear": true}

Only ``text`` is required. ``"crosstalk": true/false`` overrides the overlay's
own guess about whether people are talking over each other. Reuse an ``id`` to update a line in place while it is
still being transcribed, then send it with ``"final": true``.
"""

from __future__ import annotations

import json
import socket

# No Qt imports here, so the transcription engine can use send_line() without PySide6.

MAX_DATAGRAM = 8192


def send_line(
    text: str,
    speaker: str = "",
    id: str | None = None,
    final: bool = True,
    crosstalk: bool | None = None,
    port: int = 47615,
) -> None:
    """Send one subtitle line to a running overlay. Safe to call from any thread."""
    msg = {"text": text, "speaker": speaker, "final": final}
    if id is not None:
        msg["id"] = id
    if crosstalk is not None:
        msg["crosstalk"] = crosstalk
    _send(msg, port)


def send_clear(port: int = 47615) -> None:
    _send({"clear": True}, port)


def _send(msg: dict, port: int) -> None:
    data = json.dumps(msg).encode("utf-8")[:MAX_DATAGRAM]
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.sendto(data, ("127.0.0.1", port))


def parse_message(data: bytes) -> dict | None:
    """Validate one datagram. Returns None for anything malformed."""
    try:
        msg = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return None
    if not isinstance(msg, dict):
        return None
    if msg.get("clear") is True:
        return {"clear": True}
    text = msg.get("text")
    if not isinstance(text, str):
        return None
    speaker = msg.get("speaker") or ""
    msg_id = msg.get("id")
    return {
        "text": text[:500],
        "speaker": speaker[:40] if isinstance(speaker, str) else "",
        "id": str(msg_id)[:64] if msg_id is not None else None,
        "final": bool(msg.get("final", True)),
        "crosstalk": msg["crosstalk"] if isinstance(msg.get("crosstalk"), bool) else None,
    }
