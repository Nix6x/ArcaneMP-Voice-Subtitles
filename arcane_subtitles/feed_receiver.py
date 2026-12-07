"""Qt side of the local feed: receives lines sent with feed.send_line()."""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QHostAddress, QUdpSocket

from .feed import MAX_DATAGRAM, parse_message


class FeedReceiver(QObject):
    """Listens on localhost only and emits each valid message."""

    lineReceived = Signal(str, str, object, bool, object)  # text, speaker, id or None, final, crosstalk or None
    clearRequested = Signal()

    def __init__(self, port: int, parent=None):
        super().__init__(parent)
        self.port = port
        self._sock = QUdpSocket(self)
        self._sock.readyRead.connect(self._read)

    def start(self) -> bool:
        return self._sock.bind(QHostAddress(QHostAddress.LocalHost), self.port)

    def stop(self) -> None:
        self._sock.close()

    def restart(self, port: int) -> bool:
        self.stop()
        self.port = port
        return self.start()

    def _read(self) -> None:
        while self._sock.hasPendingDatagrams():
            dg = self._sock.receiveDatagram(MAX_DATAGRAM)
            msg = parse_message(bytes(dg.data()))
            if msg is None:
                continue
            if msg.get("clear"):
                self.clearRequested.emit()
            else:
                self.lineReceived.emit(msg["text"], msg["speaker"], msg["id"], msg["final"], msg["crosstalk"])
