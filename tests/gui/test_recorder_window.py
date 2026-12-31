from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

pytest.importorskip("PyQt6")

from PyQt6.QtWidgets import QApplication  # noqa: E402

from firered_recorder.app import RecorderWindow  # noqa: E402
from firered_recorder.client import RecorderConfig  # noqa: E402
from firered_recorder.storage import SessionArchive  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def test_window_smoke(app) -> None:
    window = RecorderWindow(RecorderConfig())
    try:
        assert "灵枢-录音器" in window.windowTitle()
        assert not window.windowIcon().isNull()
        assert window.record_btn.isEnabled()
        assert not window.stop_btn.isEnabled()

        window._append_final(
            {"type": "final", "text": "你好世界。", "start_ms": 0, "end_ms": 800}
        )
        assert "你好世界。" in window.transcript.toPlainText()
    finally:
        window.close()


def test_new_text_scrolls_to_bottom(app) -> None:
    window = RecorderWindow(RecorderConfig())
    try:
        window.show()
        app.processEvents()
        for index in range(40):
            window._append_final(
                {"type": "final", "text": f"第 {index} 行 " * 20, "start_ms": index * 1000}
            )
        app.processEvents()
        scrollbar = window.transcript.verticalScrollBar()
        assert scrollbar.maximum() > 0
        assert scrollbar.value() == scrollbar.maximum()
    finally:
        window.close()


def test_final_is_written_to_csv(app, tmp_path) -> None:
    import csv

    window = RecorderWindow(RecorderConfig())
    window._csv = SessionArchive(tmp_path)
    session_dir = window._csv.start()
    try:
        window._append_final(
            {"type": "final", "text": "我聽日同Alice開會", "start_ms": 1000, "end_ms": 2500}
        )
        window._csv.close()
        with (session_dir / "segments.csv").open(encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.DictReader(handle))
        assert rows[0]["asr_text"] == "我聽日同Alice開會"
        assert rows[0]["start_ms"] == "1000"
    finally:
        window.close()


def test_subtitle_mode_shows_two_line_overlay(app) -> None:
    window = RecorderWindow(RecorderConfig())
    try:
        window.show()
        app.processEvents()
        window.subtitle_btn.setChecked(True)
        app.processEvents()
        window._append_final(
            {"type": "final", "text": "我聽日同Alice開會", "start_ms": 1000, "end_ms": 2500}
        )
        app.processEvents()
        assert window.subtitle.isVisible()
        assert window.subtitle.text.toPlainText() == "我聽日同Alice開會"
        assert window.subtitle.height() < 200
        assert window.subtitle_btn.text() == "退出字幕"

        window.subtitle_btn.setChecked(False)
        app.processEvents()
        assert not window.subtitle.isVisible()
        assert window.subtitle_btn.text() == "会议字幕"
    finally:
        window.close()


def test_stop_keeps_window_open(app) -> None:
    window = RecorderWindow(RecorderConfig())
    try:
        window.show()
        app.processEvents()
        window.stop_recording()
        app.processEvents()
        assert window.isVisible()
        assert window.record_btn.isEnabled()
    finally:
        window.close()


def test_audio_after_client_missing_is_noop(app) -> None:
    window = RecorderWindow(RecorderConfig())
    try:
        window._client = None
        window._send_audio(b"\x00\x00" * 320)
        assert window._client is None
    finally:
        window.close()


def test_backend_error_does_not_close_window(app) -> None:
    window = RecorderWindow(RecorderConfig())
    try:
        window.show()
        app.processEvents()
        window._on_event({"type": "error", "code": "ASR_FAILED", "message": "test"})
        app.processEvents()
        assert window.isVisible()
    finally:
        window.close()


def test_server_busy_keeps_connection_limit_message(app) -> None:
    window = RecorderWindow(RecorderConfig())
    try:
        window.show()
        app.processEvents()
        window._on_event(
            {
                "type": "error",
                "code": "SERVER_BUSY",
                "message": "服务端连接数已满（最多 3 个）",
                "active": 3,
                "max": 3,
            }
        )
        app.processEvents()
        assert "连接数已满" in window.status.text()
        assert window.record_btn.isEnabled()
        assert window._csv.path is None
        assert window.isVisible()
    finally:
        window.close()


def test_queue_full_keeps_specific_message(app) -> None:
    window = RecorderWindow(RecorderConfig())
    try:
        window.show()
        app.processEvents()
        window._on_event(
            {
                "type": "error",
                "code": "QUEUE_FULL",
                "message": "服务端待处理语音段已满（最多 3 段）",
            }
        )
        app.processEvents()
        assert "3 段" in window.status.text()
        assert window.record_btn.isEnabled()
    finally:
        window.close()


def test_append_final_separates_asr_and_corrected_text(app, tmp_path) -> None:
    window = RecorderWindow(RecorderConfig())
    window._csv = SessionArchive(tmp_path)
    window._csv.start()
    try:
        window._append_final(
            {
                "type": "final",
                "text": "今天下午三点开会。",
                "asr_text": "嗯，今天下午三点开会。",
                "start_ms": 0,
                "end_ms": 1000,
            }
        )
        window._csv.close()
        with (window._csv.csv_path).open(encoding="utf-8-sig", newline="") as handle:
            import csv

            row = list(csv.DictReader(handle))[0]
        assert row["asr_text"] == "嗯，今天下午三点开会。"
        assert row["corrected_text"] == "今天下午三点开会。"
    finally:
        window.close()


def test_correction_label_reflects_ready_event(app) -> None:
    window = RecorderWindow(RecorderConfig())
    try:
        assert window.correction_label.text() == "校正：—"
        window._on_event(
            {
                "type": "ready",
                "session_id": "abc",
                "correction_enabled": True,
                "correction_model": "opencode/test",
            }
        )
        app.processEvents()
        assert "开启" in window.correction_label.text()
        assert "opencode/test" in window.correction_label.text()

        window._on_event({"type": "ready", "correction_enabled": False})
        app.processEvents()
        assert window.correction_label.text() == "校正：关闭"
    finally:
        window.close()


def test_url_persisted_on_start(app, monkeypatch) -> None:
    saved: list[str] = []
    from firered_recorder import app as app_mod

    monkeypatch.setattr(app_mod, "save_last_url", saved.append)
    window = RecorderWindow(RecorderConfig())
    window.url.setText("ws://192.168.1.20:8000/ws")
    window._save_url()
    assert saved == ["ws://192.168.1.20:8000/ws"]
