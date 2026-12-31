from __future__ import annotations

from PyQt6.QtCore import QSettings

from .client import DEFAULT_URL

_ORG = "FireRedASR2S"
_APP = "LingShuRecorder"
_KEY_URL = "backend/url"


def _settings() -> QSettings:
    return QSettings(_ORG, _APP)


def load_last_url(default: str = DEFAULT_URL) -> str:
    url = str(_settings().value(_KEY_URL, default)).strip()
    return url or default


def save_last_url(url: str) -> None:
    url = url.strip()
    if not url:
        return
    settings = _settings()
    settings.setValue(_KEY_URL, url)
    settings.sync()
