from __future__ import annotations

import atexit
import faulthandler
import logging
import os
import sys
import tempfile
import threading
import traceback
from datetime import datetime
from pathlib import Path

from PyQt6.QtCore import QtMsgType, qInstallMessageHandler

from . import __version__
from .storage import recorder_dir

_LOG_FILE = None
_LOG_PATH: Path | None = None
_CONFIGURED = False


def _fallback_dir() -> Path:
    return Path(tempfile.gettempdir()) / "firered_recorder" / "logs"


def _open_log() -> tuple[Path, object]:
    base = recorder_dir() / "logs"
    try:
        base.mkdir(parents=True, exist_ok=True)
        path = base / f"recorder-{datetime.now():%Y%m%d-%H%M%S}.log"
        handle = path.open("a", encoding="utf-8", buffering=1)
        return path, handle
    except OSError:
        base = _fallback_dir()
        base.mkdir(parents=True, exist_ok=True)
        path = base / f"recorder-{datetime.now():%Y%m%d-%H%M%S}.log"
        handle = path.open("a", encoding="utf-8", buffering=1)
        return path, handle


def _qt_message_handler(mode, context, message: str) -> None:
    logger = logging.getLogger("firered_recorder.qt")
    level = {
        QtMsgType.QtDebugMsg: logging.DEBUG,
        QtMsgType.QtInfoMsg: logging.INFO,
        QtMsgType.QtWarningMsg: logging.WARNING,
        QtMsgType.QtCriticalMsg: logging.ERROR,
        QtMsgType.QtFatalMsg: logging.CRITICAL,
    }.get(mode, logging.INFO)
    location = f"{context.file}:{context.line}" if context.file else ""
    logger.log(level, "%s %s", location, message)


def setup_logging() -> Path | None:
    global _LOG_FILE, _LOG_PATH, _CONFIGURED
    if _CONFIGURED:
        return _LOG_PATH
    _CONFIGURED = True
    try:
        path, handle = _open_log()
    except OSError:
        return None

    _LOG_FILE = handle
    _LOG_PATH = path
    formatter = logging.Formatter(
        "%(asctime)s %(levelname)s [%(threadName)s] %(name)s: %(message)s"
    )
    file_handler = logging.StreamHandler(handle)
    file_handler.setFormatter(formatter)
    stream_handler = logging.StreamHandler()
    stream_handler.setFormatter(formatter)
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.handlers[:] = [file_handler, stream_handler]

    faulthandler.enable(file=handle, all_threads=True)
    qInstallMessageHandler(_qt_message_handler)

    def excepthook(exc_type, exc_value, exc_tb):
        logging.getLogger("firered_recorder").critical(
            "uncaught exception\n%s",
            "".join(traceback.format_exception(exc_type, exc_value, exc_tb)),
        )
        sys.__excepthook__(exc_type, exc_value, exc_tb)

    def thread_excepthook(args):
        logging.getLogger("firered_recorder").critical(
            "uncaught thread exception in %s",
            args.thread.name if args.thread else "unknown",
            exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
        )

    sys.excepthook = excepthook
    threading.excepthook = thread_excepthook
    atexit.register(lambda: logging.getLogger("firered_recorder").info("process exit"))
    logging.getLogger("firered_recorder").info(
        "logging started version=%s pid=%s python=%s",
        __version__,
        os.getpid(),
        sys.executable,
    )
    return path


def current_log_path() -> Path | None:
    return _LOG_PATH
