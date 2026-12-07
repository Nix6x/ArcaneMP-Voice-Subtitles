"""A small log file, so problems on a player's PC can be diagnosed.

Written to ``%LOCALAPPDATA%\\ArcaneMP-Voice-Subtitles\\logs\\app.log`` (rotated
at 1 MB). It holds start-up steps, errors and timings only: never audio, and
never what anyone said.
"""

from __future__ import annotations

import faulthandler
import logging
import logging.handlers
import sys
import threading

from .settings import data_dir

_fault_file = None


def logs_dir():
    return data_dir() / "logs"


def setup() -> None:
    global _fault_file
    d = logs_dir()
    try:
        d.mkdir(parents=True, exist_ok=True)
        handler = logging.handlers.RotatingFileHandler(d / "app.log", maxBytes=1_000_000, backupCount=2,
                                                       encoding="utf-8")
    except OSError:
        return
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(threadName)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(handler)
    for noisy in ("httpx", "httpcore", "urllib3", "huggingface_hub", "filelock"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    def thread_hook(args):
        logging.getLogger("thread").error("uncaught error in %s", args.thread.name if args.thread else "?",
                                          exc_info=(args.exc_type, args.exc_value, args.exc_traceback))

    threading.excepthook = thread_hook
    sys.excepthook = lambda *exc: logging.getLogger("app").error("uncaught error", exc_info=exc)
    try:
        _fault_file = open(d / "stacks.log", "w", encoding="utf-8")
        faulthandler.enable(_fault_file)  # hard crashes (e.g. a GPU library) leave a trace
    except OSError:
        _fault_file = None
    from . import __name__ as pkg

    logging.getLogger(pkg).info("---- app start, Python %s, %s", sys.version.split()[0], sys.platform)


def dump_stacks(reason: str) -> None:
    """Write every thread's stack to stacks.log, e.g. when start-up seems stuck."""
    logging.getLogger("app").warning("dumping thread stacks: %s", reason)
    if _fault_file is not None:
        _fault_file.write(f"\n---- {reason}\n")
        _fault_file.flush()
        faulthandler.dump_traceback(_fault_file, all_threads=True)
        _fault_file.flush()
