"""Bridge to the optional ArcaneMP ``voice-subtitles`` server resource.

On a server that runs the resource, its client script loads
``http://127.0.0.1:47618/`` in an invisible web view. That page (served here)
opens a WebSocket back to this app on port 47619 and relays two things:

* in:  who near the player started or stopped talking (from the server)
* out: caption labels to draw above a player's nametag (``Nametags.setLabel``)

Everything stays on 127.0.0.1. The WebSocket only accepts the page served
here (checked by its Origin), so other web pages can't read captions.
"""

from __future__ import annotations

import json
import time

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QHostAddress, QTcpServer
from PySide6.QtWebSockets import QWebSocketProtocol, QWebSocketServer

from .attribution import TalkTracker
from .lines import SubtitleLine

HTTP_PORT = 47618
WS_PORT = 47619
PAGE_ORIGIN = f"http://127.0.0.1:{HTTP_PORT}"
LABEL_CHARS_PER_ROW = 38
LABEL_ROWS = 2

PAGE = f"""<!doctype html>
<meta charset="utf-8">
<title>voice-subtitles bridge</title>
<script>
// Relays between the voice-subtitles client script and the companion app.
let ws = null, open = false;
function send(name, obj) {{ try {{ callEvent(name, JSON.stringify(obj)); }} catch (e) {{}} }}
function start() {{
  ws = new WebSocket("ws://127.0.0.1:{WS_PORT}/");
  ws.onopen = () => {{ open = true; callEvent("avs:ready", null); }};
  ws.onmessage = (ev) => {{
    let msg; try {{ msg = JSON.parse(ev.data); }} catch (e) {{ return; }}
    if (msg.type === "label") send("avs:label", msg);
    else if (msg.type === "clear") send("avs:clear", msg);
  }};
  ws.onclose = () => {{ if (open) callEvent("avs:gone", null); open = false; }};
}}
window.addEventListener("avs:voice", (ev) => {{
  if (open) ws.send(JSON.stringify(Object.assign({{type: "voice"}}, ev.detail)));
}});
start();
</script>
"""


def label_text(text: str, chars_per_row: int = LABEL_CHARS_PER_ROW, rows: int = LABEL_ROWS) -> str:
    """The newest words of a caption, wrapped to a couple of short rows."""
    words = text.split()
    lines: list[str] = []
    cur = ""
    for w in words:
        if cur and len(cur) + 1 + len(w) > chars_per_row:
            lines.append(cur)
            cur = w
        else:
            cur = f"{cur} {w}" if cur else w
    if cur:
        lines.append(cur)
    if len(lines) > rows:
        lines = lines[-rows:]
        lines[0] = "…" + lines[0]
    return "\n".join(lines)


def pack_color(hex_rgb: str) -> int:
    """'#c7ac63' -> 0xFFC7AC63 (alpha first, as Nametags.setLabel wants)."""
    return 0xFF000000 | int(hex_rgb.lstrip("#")[:6], 16)


class NametagBridge(QObject):
    """Serves the bridge page, talks to it over a WebSocket, and decides which
    caption goes above which player's nametag."""

    connectedChanged = Signal(bool)
    namesChanged = Signal()  # a voice label ("Speaker 2") now maps to a player name

    def __init__(self, overlay, clock=time.monotonic, http_port: int = HTTP_PORT, ws_port: int = WS_PORT, parent=None):
        super().__init__(parent)
        self.overlay = overlay
        self._clock = clock
        self.tracker = TalkTracker(clock)
        self.http_port, self.ws_port = http_port, ws_port
        self._page_origin = f"http://127.0.0.1:{http_port}"
        self._page = PAGE.replace(str(WS_PORT), str(ws_port)) if ws_port != WS_PORT else PAGE
        self._http = QTcpServer(self)
        self._http.newConnection.connect(self._on_http)
        self._ws = QWebSocketServer("arcane-subtitles", QWebSocketServer.NonSecureMode, self)
        self._ws.newConnection.connect(self._on_ws)
        self._clients = []
        self._rejected = []
        self._http_socks = []
        self._first_seen: dict[str, float] = {}  # caption line id -> monotonic time
        self._placed: dict[str, int] = {}  # caption line id -> player id it is shown above
        self._voted: set[str] = set()
        self._known_names: dict[str, str] = {}

    # ---- lifecycle --------------------------------------------------------

    def start(self) -> bool:
        lh = QHostAddress(QHostAddress.LocalHost)
        return self._http.listen(lh, self.http_port) and self._ws.listen(lh, self.ws_port)

    def stop(self) -> None:
        for c in list(self._clients) + list(self._rejected):
            try:
                c.disconnected.disconnect()
                c.textMessageReceived.disconnect()
            except (RuntimeError, TypeError):
                pass
            c.close()
        self._clients.clear()
        self._rejected.clear()
        self._http.close()
        self._ws.close()

    @property
    def connected(self) -> bool:
        return bool(self._clients)

    # ---- captions in ------------------------------------------------------

    def on_line(self, line: SubtitleLine | None) -> None:
        """Call after every caption update (with the overlay's line object)."""
        if line is None or not self._clients:
            return
        now = self._clock()
        if len(self._first_seen) > 200:
            self._first_seen = {k: v for k, v in self._first_seen.items() if now - v < 120}
        start = self._first_seen.setdefault(line.id, now)
        vote = line.final and line.id not in self._voted
        if vote:
            self._voted.add(line.id)
        pid = self.tracker.attribute(start, now, line.speaker, vote=vote)
        if line.speaker and vote:
            self._update_name(line.speaker)
        old = self._placed.get(line.id)
        if old is not None and old != pid:
            self._send({"type": "clear", "id": old})
        if pid is None:
            self._placed.pop(line.id, None)
            return
        self._placed[line.id] = pid
        s = self.overlay.settings
        self._send(
            {
                "type": "label",
                "id": pid,
                "text": label_text(line.text),
                "durationMs": 0 if not line.final else int(s.line_duration_s * 1000),
                "color": pack_color(self.overlay._speaker_color(line.speaker).name()),
            }
        )

    def display_name(self, voice_label: str) -> str:
        """Player name for a voice label, once it is known; else ''."""
        return self._known_names.get(voice_label, "")

    def _update_name(self, voice_label: str) -> None:
        pid = self.tracker.player_for_voice(voice_label)
        name = self.tracker.name_of(pid) if pid is not None else ""
        if name and self._known_names.get(voice_label) != name:
            self._known_names[voice_label] = name
            self.namesChanged.emit()

    # ---- HTTP: one tiny page ----------------------------------------------

    def _on_http(self) -> None:
        while self._http.hasPendingConnections():
            sock = self._http.nextPendingConnection()
            self._http_socks.append(sock)
            sock.readyRead.connect(lambda s=sock: self._serve(s))
            sock.disconnected.connect(lambda s=sock: self._http_done(s))

    def _http_done(self, sock) -> None:
        # Children of the server; dropping the reference is enough.
        if sock in self._http_socks:
            self._http_socks.remove(sock)

    def _serve(self, sock) -> None:
        request = bytes(sock.readAll()).decode("latin-1", "replace")
        first = request.split("\r\n", 1)[0].split()
        if len(first) >= 2 and first[0] == "GET" and first[1] in ("/", "/index.html"):
            body = self._page.encode("utf-8")
            head = (
                "HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\n"
                f"Content-Length: {len(body)}\r\nCache-Control: no-store\r\nConnection: close\r\n\r\n"
            )
        else:
            body = b"not found"
            head = f"HTTP/1.1 404 Not Found\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n"
        sock.write(head.encode("ascii") + body)
        sock.disconnectFromHost()

    # ---- WebSocket: the in-game page --------------------------------------

    def _on_ws(self) -> None:
        while self._ws.hasPendingConnections():
            c = self._ws.nextPendingConnection()
            if c.origin() != self._page_origin:
                # Only our own page may connect.
                self._rejected.append(c)
                c.disconnected.connect(lambda c=c: self._forget_rejected(c))
                c.close(QWebSocketProtocol.CloseCodePolicyViolated, "origin not allowed")
                continue
            self._clients.append(c)
            c.textMessageReceived.connect(self._on_message)
            c.disconnected.connect(lambda c=c: self._drop(c))
            if len(self._clients) == 1:
                self.connectedChanged.emit(True)

    def _forget_rejected(self, c) -> None:
        # Sockets are children of the server, which frees them; just drop our reference.
        if c in self._rejected:
            self._rejected.remove(c)

    def _drop(self, c) -> None:
        if c in self._clients:
            self._clients.remove(c)
            if not self._clients:
                self.tracker.clear()
                self._placed.clear()
                self.connectedChanged.emit(False)

    def _on_message(self, text: str) -> None:
        try:
            msg = json.loads(text)
        except ValueError:
            return
        if not isinstance(msg, dict) or msg.get("type") != "voice" or not isinstance(msg.get("id"), int):
            return
        name = msg.get("name") if isinstance(msg.get("name"), str) else ""
        dist = msg.get("distance") if isinstance(msg.get("distance"), (int, float)) else None
        self.tracker.on_voice(msg["id"], name[:64], bool(msg.get("talking")), dist)

    def _send(self, msg: dict) -> None:
        data = json.dumps(msg)
        for c in self._clients:
            c.sendTextMessage(data)
