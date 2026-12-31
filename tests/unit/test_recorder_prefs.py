from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("PyQt6")

from PyQt6.QtCore import QSettings  # noqa: E402

from firered_recorder import prefs  # noqa: E402


def test_last_url_roundtrip(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    conf = tmp_path / "prefs.ini"
    monkeypatch.setattr(
        prefs, "_settings", lambda: QSettings(str(conf), QSettings.Format.IniFormat)
    )
    assert prefs.load_last_url() == prefs.DEFAULT_URL
    prefs.save_last_url("ws://192.168.1.20:8000/ws")
    assert prefs.load_last_url() == "ws://192.168.1.20:8000/ws"
    prefs.save_last_url("  ws://10.0.0.5:8000/ws  ")
    assert prefs.load_last_url() == "ws://10.0.0.5:8000/ws"
