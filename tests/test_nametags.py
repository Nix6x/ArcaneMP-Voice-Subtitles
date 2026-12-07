import json
import socket
import time

from PySide6.QtCore import QUrl
from PySide6.QtNetwork import QAbstractSocket
from PySide6.QtWebSockets import QWebSocket

from arcane_subtitles.nametags import NametagBridge, label_text, pack_color
from arcane_subtitles.overlay import OverlayWindow
from arcane_subtitles.settings import Settings


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _pump(qapp, cond, secs=3.0):
    end = time.time() + secs
    while not cond() and time.time() < end:
        qapp.processEvents()
        time.sleep(0.01)
    return cond()


def test_label_text_keeps_newest_words():
    assert label_text("Hello there") == "Hello there"
    long = " ".join(f"word{i}" for i in range(40))
    out = label_text(long, chars_per_row=20, rows=2)
    rows = out.split("\n")
    assert len(rows) == 2 and rows[0].startswith("…") and rows[-1].endswith("word39")


def test_pack_color():
    assert pack_color("#c7ac63") == 0xFFC7AC63


def _bridge(qapp, clock):
    hp, wp = _free_port(), _free_port()
    overlay = OverlayWindow(Settings(), clock=clock)
    b = NametagBridge(overlay, clock=clock, http_port=hp, ws_port=wp)
    assert b.start()
    return b, overlay, hp, wp


def test_serves_bridge_page(qapp, clock):
    b, _, hp, wp = _bridge(qapp, clock)
    got = []

    import threading

    def fetch():
        with socket.create_connection(("127.0.0.1", hp)) as s:
            s.sendall(b"GET / HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
            data = b""
            while chunk := s.recv(65536):
                data += chunk
            got.append(data)

    th = threading.Thread(target=fetch)
    th.start()
    assert _pump(qapp, lambda: not th.is_alive())
    assert got[0].startswith(b"HTTP/1.1 200")
    assert f"ws://127.0.0.1:{wp}/".encode() in got[0]
    assert b'callEvent("avs:ready"' in got[0]
    b.stop()


def test_rejects_other_origins_and_places_captions(qapp, clock):
    b, overlay, hp, wp = _bridge(qapp, clock)

    evil = QWebSocket("https://evil.example")
    evil_closed = []
    evil.disconnected.connect(lambda: evil_closed.append(1))
    evil.open(QUrl(f"ws://127.0.0.1:{wp}/"))
    assert _pump(qapp, lambda: evil_closed)
    assert not b.connected

    page = QWebSocket(f"http://127.0.0.1:{hp}")
    got = []
    page.textMessageReceived.connect(lambda m: got.append(json.loads(m)))
    page.open(QUrl(f"ws://127.0.0.1:{wp}/"))
    assert _pump(qapp, lambda: b.connected and page.state() == QAbstractSocket.ConnectedState)

    # Server says player 42 (Nix) started talking.
    page.sendTextMessage(json.dumps({"type": "voice", "id": 42, "name": "Nix", "talking": True, "distance": 300}))
    assert _pump(qapp, lambda: 42 in b.tracker.talkers)
    clock.t += 1.5
    line = overlay.push("Over by the fountain", "Speaker 1", "u1", final=False)
    b.on_line(line)
    assert _pump(qapp, lambda: got)
    assert got[-1]["type"] == "label" and got[-1]["id"] == 42
    assert got[-1]["text"] == "Over by the fountain" and got[-1]["durationMs"] == 0

    page.sendTextMessage(json.dumps({"type": "voice", "id": 42, "name": "Nix", "talking": False}))
    _pump(qapp, lambda: b.tracker.talkers[42].talking_since is None)
    line = overlay.push("Over by the fountain, hurry.", "Speaker 1", "u1", final=True)
    b.on_line(line)
    assert _pump(qapp, lambda: got[-1].get("durationMs", 0) > 0)
    assert got[-1]["durationMs"] == int(overlay.settings.line_duration_s * 1000)
    # The voice label now maps to the player's name in the overlay.
    assert b.display_name("Speaker 1") == "Nix"

    page.close()
    assert _pump(qapp, lambda: not b.connected)
    b.stop()
    evil.abort()


def test_overlay_shows_player_name(qapp, clock):
    overlay = OverlayWindow(Settings(), clock=clock)
    overlay.push("hi", "Speaker 1")
    overlay.set_name_resolver(lambda sp: "Nix" if sp == "Speaker 1" else "")
    assert overlay._blocks[0].header == "Nix"
