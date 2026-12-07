"""Experimental in-game mode: loads ``arcane_captions_ingame.dll`` into the game
so captions are drawn on the game's own frames.

This is opt-in. It only runs when the player has accepted the in-game risk
notice and then picks "Load captions into the game" from the tray menu. It uses
the plain, documented Windows route (CreateRemoteThread + LoadLibraryW) and
makes no attempt to hide. While the DLL reports that it is drawing, the passive
overlay steps aside; if the DLL stops answering, the passive overlay comes back.

Captions reach the DLL over localhost UDP (see ``ingame/src/protocol.h``).
"""

from __future__ import annotations

import socket
import sys
import time
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtNetwork import QHostAddress, QUdpSocket

from .lines import SubtitleBuffer
from .settings import Settings

GAME_EXE = "HogwartsLegacy.exe"
DLL_NAME = "arcane_captions_ingame.dll"
STATE_PORT = 47616
HEARTBEAT_PORT = 47617
PROTOCOL_VERSION = 1

US, RS = "\x1f", "\n"


class InjectError(RuntimeError):
    pass


# ---- finding things ---------------------------------------------------------


def find_dll() -> Path | None:
    here = Path(__file__).resolve().parent
    candidates = [
        Path(getattr(sys, "_MEIPASS", here)) / DLL_NAME,  # inside a PyInstaller build
        Path(sys.executable).resolve().parent / DLL_NAME,
        here / "bin" / DLL_NAME,
        here.parent / "ingame" / "build" / "Release" / DLL_NAME,
        here.parent / "ingame" / "build" / DLL_NAME,
    ]
    return next((c for c in candidates if c.is_file()), None)


# The ArcaneMP launcher starts the game in a way that makes Windows list it
# under the launcher's name (ArcaneMPLauncher.exe), while its image path is
# still ...\Phoenix\Binaries\Win64\HogwartsLegacy.exe.
LAUNCHER_EXE = "ArcaneMPLauncher.exe"
# The kernel may also report the launcher's path for it, so the game is
# recognised by its window too: an Unreal Engine window, or one titled
# "Hogwarts Legacy", owned by a launcher-named process.
GAME_WINDOW_TITLE = "Hogwarts Legacy"
GAME_WINDOW_CLASS = "UnrealWindow"


def is_game_window(title: str, class_name: str) -> bool:
    return class_name == GAME_WINDOW_CLASS or title.strip().lower().startswith(GAME_WINDOW_TITLE.lower())


def _game_window_pids() -> set[int]:
    """PIDs owning a top-level window that looks like the game's."""
    import ctypes
    from ctypes import wintypes

    u32 = ctypes.WinDLL("user32", use_last_error=True)
    pids: set[int] = set()
    proc_t = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def visit(hwnd, _lparam):
        title = ctypes.create_unicode_buffer(256)
        cls = ctypes.create_unicode_buffer(256)
        u32.GetWindowTextW(hwnd, title, 256)
        u32.GetClassNameW(hwnd, cls, 256)
        if is_game_window(title.value, cls.value):
            pid = wintypes.DWORD()
            u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            pids.add(int(pid.value))
        return True

    u32.EnumWindows(proc_t(visit), 0)
    return pids


def is_game_process(name: str, image_path: str | None, exe: str = GAME_EXE) -> bool:
    if name.lower() == exe.lower():
        return True
    return bool(image_path) and image_path.replace("/", "\\").lower().endswith("\\" + exe.lower())


def _image_path(k32, pid: int) -> str | None:
    """Full path of a process's executable (asks Windows only; reads no memory)."""
    import ctypes
    from ctypes import wintypes

    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    h = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return None
    try:
        buf = ctypes.create_unicode_buffer(32768)
        size = wintypes.DWORD(len(buf))
        if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return buf.value
        return None
    finally:
        k32.CloseHandle(h)


def find_game_pid(exe: str = GAME_EXE) -> int | None:
    """PID of the running game, found by process name or executable path only."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    TH32CS_SNAPPROCESS = 0x00000002

    class PROCESSENTRY32W(ctypes.Structure):
        _fields_ = [
            ("dwSize", wintypes.DWORD),
            ("cntUsage", wintypes.DWORD),
            ("th32ProcessID", wintypes.DWORD),
            ("th32DefaultHeapID", ctypes.c_size_t),
            ("th32ModuleID", wintypes.DWORD),
            ("cntThreads", wintypes.DWORD),
            ("th32ParentProcessID", wintypes.DWORD),
            ("pcPriClassBase", ctypes.c_long),
            ("dwFlags", wintypes.DWORD),
            ("szExeFile", ctypes.c_wchar * 260),
        ]

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                               ctypes.POINTER(wintypes.DWORD)]
    snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0)
    if not snap or snap == wintypes.HANDLE(-1).value:
        return None
    launchers: list[int] = []
    try:
        entry = PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(entry)
        ok = k32.Process32FirstW(snap, ctypes.byref(entry))
        while ok:
            name = entry.szExeFile
            if name.lower() == exe.lower():
                return int(entry.th32ProcessID)
            if name.lower() == LAUNCHER_EXE.lower():
                pid = int(entry.th32ProcessID)
                if is_game_process(name, _image_path(k32, pid), exe):
                    return pid
                launchers.append(pid)
            ok = k32.Process32NextW(snap, ctypes.byref(entry))
    finally:
        k32.CloseHandle(snap)
    if launchers:
        windows = _game_window_pids()
        for pid in launchers:
            if pid in windows:
                return pid
        _log_once(f"{LAUNCHER_EXE} running (pids {launchers}) but no game window yet; game windows: {sorted(windows)}")
    return None


_last_note = ""


def _log_once(note: str) -> None:
    global _last_note
    if note != _last_note:
        _last_note = note
        import logging

        logging.getLogger(__name__).info(note)


def inject(pid: int, dll: Path, timeout_ms: int = 10000) -> None:
    """Load ``dll`` into process ``pid`` with LoadLibraryW. Raises InjectError."""
    if sys.platform != "win32":
        raise InjectError("In-game mode only works on Windows.")
    if sys.maxsize <= 2**32:
        raise InjectError("In-game mode needs the 64-bit build of the app.")
    import ctypes
    from ctypes import wintypes

    PROCESS_CREATE_THREAD = 0x0002
    PROCESS_QUERY_INFORMATION = 0x0400
    PROCESS_VM_OPERATION = 0x0008
    PROCESS_VM_WRITE = 0x0020
    PROCESS_VM_READ = 0x0010
    MEM_COMMIT_RESERVE = 0x1000 | 0x2000
    MEM_RELEASE = 0x8000
    PAGE_READWRITE = 0x04

    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.VirtualAllocEx.restype = ctypes.c_void_p
    k32.VirtualAllocEx.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_size_t, wintypes.DWORD, wintypes.DWORD]
    k32.VirtualFreeEx.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_size_t, wintypes.DWORD]
    k32.WriteProcessMemory.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p]
    k32.GetModuleHandleW.restype = wintypes.HMODULE
    k32.GetProcAddress.restype = ctypes.c_void_p
    k32.GetProcAddress.argtypes = [wintypes.HMODULE, ctypes.c_char_p]
    k32.CreateRemoteThread.restype = wintypes.HANDLE
    k32.CreateRemoteThread.argtypes = [
        wintypes.HANDLE, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p
    ]
    k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k32.GetExitCodeThread.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    k32.CloseHandle.argtypes = [wintypes.HANDLE]

    path = str(dll.resolve())
    data = ctypes.create_unicode_buffer(path)
    size = ctypes.sizeof(data)

    access = PROCESS_CREATE_THREAD | PROCESS_QUERY_INFORMATION | PROCESS_VM_OPERATION | PROCESS_VM_WRITE | PROCESS_VM_READ
    proc = k32.OpenProcess(access, False, pid)
    if not proc:
        raise InjectError(f"Couldn't open the game process (error {ctypes.get_last_error()}). Try running as the same user as the game.")
    remote = None
    try:
        remote = k32.VirtualAllocEx(proc, None, size, MEM_COMMIT_RESERVE, PAGE_READWRITE)
        if not remote:
            raise InjectError(f"Couldn't reserve memory in the game (error {ctypes.get_last_error()}).")
        if not k32.WriteProcessMemory(proc, remote, data, size, None):
            raise InjectError(f"Couldn't write the DLL path (error {ctypes.get_last_error()}).")
        load_library = k32.GetProcAddress(k32.GetModuleHandleW("kernel32.dll"), b"LoadLibraryW")
        thread = k32.CreateRemoteThread(proc, None, 0, load_library, remote, 0, None)
        if not thread:
            raise InjectError(f"Couldn't start the loader thread (error {ctypes.get_last_error()}).")
        try:
            if k32.WaitForSingleObject(thread, timeout_ms) != 0:
                raise InjectError("The game didn't load the DLL in time.")
            code = wintypes.DWORD(0)
            k32.GetExitCodeThread(thread, ctypes.byref(code))
            if code.value == 0:
                raise InjectError("The game refused to load the DLL.")
        finally:
            k32.CloseHandle(thread)
    finally:
        if remote:
            k32.VirtualFreeEx(proc, remote, 0, MEM_RELEASE)
        k32.CloseHandle(proc)


# ---- talking to the DLL -----------------------------------------------------


def encode_state(settings: Settings, buffer: SubtitleBuffer, opacity_of, color_of, name_of=lambda sp: sp) -> bytes:
    s = settings
    records = [
        f"V{US}{PROTOCOL_VERSION}",
        US.join(
            [
                "S",
                str(s.font_size),
                s.anchor,
                f"{s.vertical_margin_pct:g}",
                f"{s.max_width_pct:g}",
                f"{s.background_opacity:.2f}",
                s.alignment,
                s.text_color,
                str(s.outline_width),
                str(s.max_rows_per_line),
            ]
        ),
    ]
    for line in buffer.visible():
        tag = "crosstalk" if (s.show_crosstalk and line.crosstalk) else ""
        fields = [
            "L",
            color_of(line.speaker),
            tag,
            "0" if line.final else "1",
            f"{opacity_of(line):.2f}",
            _clean(name_of(line.speaker)),
            _clean(line.display_text),
        ]
        records.append(US.join(fields))
    return RS.join(records).encode("utf-8")[:16000]


def _clean(text: str) -> str:
    return text.replace(US, " ").replace(RS, " ")


class IngameBridge(QObject):
    """Streams caption state to the DLL and watches its heartbeat."""

    statusChanged = Signal(str)  # "off", "waiting", "rendering", "unsupported"

    HEARTBEAT_TIMEOUT_S = 3.0

    def __init__(self, overlay, parent=None):
        super().__init__(parent)
        self.overlay = overlay
        self.status = "off"
        self._last_beat = 0.0
        self._last_sent = b""
        self._last_send_time = 0.0
        self._tx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._rx = QUdpSocket(self)
        self._rx.readyRead.connect(self._read_heartbeat)
        self._listening = self._rx.bind(QHostAddress(QHostAddress.LocalHost), HEARTBEAT_PORT)
        self._timer = QTimer(self)
        self._timer.setInterval(50)
        self._timer.timeout.connect(self._tick)
        self._timer.start()

    def request_unload(self) -> None:
        self._send(b"U")

    def payload(self) -> bytes:
        o = self.overlay
        return encode_state(
            o.settings, o.buffer, o._line_opacity, lambda sp: o._speaker_color(sp).name(), o.display_speaker
        )

    def _send(self, data: bytes) -> None:
        try:
            self._tx.sendto(data, ("127.0.0.1", STATE_PORT))
        except OSError:
            pass

    def _tick(self) -> None:
        now = time.monotonic()
        if self.status != "off" and now - self._last_beat > self.HEARTBEAT_TIMEOUT_S:
            self._set_status("off")
        if self.status == "off":
            return
        data = self.payload()
        if data != self._last_sent or now - self._last_send_time > 1.0:
            self._send(data)
            self._last_sent, self._last_send_time = data, now

    def _read_heartbeat(self) -> None:
        while self._rx.hasPendingDatagrams():
            msg = bytes(self._rx.receiveDatagram(256).data()).decode("utf-8", "replace").split()
            if len(msg) == 3 and msg[0] == "arcane-ingame" and msg[2] in ("waiting", "rendering", "unsupported"):
                self._last_beat = time.monotonic()
                self._set_status(msg[2])

    def _set_status(self, status: str) -> None:
        if status != self.status:
            self.status = status
            self.statusChanged.emit(status)
