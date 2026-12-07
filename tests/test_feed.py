import socket
import time

from arcane_subtitles.feed import parse_message, send_clear, send_line
from arcane_subtitles.feed_receiver import FeedReceiver


def test_parse_message():
    assert parse_message(b'{"text": "hi"}') == {"text": "hi", "speaker": "", "id": None, "final": True, "crosstalk": None}
    assert parse_message(b'{"clear": true}') == {"clear": True}
    assert parse_message(b"nope") is None
    assert parse_message(b'{"text": 5}') is None
    assert parse_message(b'"text"') is None
    assert parse_message(b"\xff\xfe") is None
    m = parse_message(b'{"text": "a", "speaker": "B", "id": 7, "final": false, "crosstalk": true}')
    assert m == {"text": "a", "speaker": "B", "id": "7", "final": False, "crosstalk": True}


def _free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_receiver_gets_lines(qapp):
    port = _free_port()
    rx = FeedReceiver(port)
    assert rx.start()
    got, cleared = [], []
    rx.lineReceived.connect(lambda *a: got.append(a))
    rx.clearRequested.connect(lambda: cleared.append(True))
    send_line("hello", speaker="Seren", id="u1", final=False, port=port)
    send_clear(port=port)
    deadline = time.time() + 2
    while (not got or not cleared) and time.time() < deadline:
        qapp.processEvents()
        time.sleep(0.01)
    rx.stop()
    assert got == [("hello", "Seren", "u1", False, None)]
    assert cleared == [True]
