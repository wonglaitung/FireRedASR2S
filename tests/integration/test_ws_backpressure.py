from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from firered_poc.asr.base import ASRResult
from firered_poc.segmenter import Segment
from firered_poc.server import create_app

ROOT = Path(__file__).resolve().parents[2]


class _FakeASR:
    def transcribe(self, pcm: bytes, sample_rate: int = 16000) -> ASRResult:
        return ASRResult(text="测试文本")


class _FourSegmentSession:
    def push_pcm(self, pcm: bytes) -> list[Segment]:
        return [
            Segment(pcm=b"\x00\x00" * 160, start_ms=i * 1000, end_ms=(i + 1) * 1000,
                    sample_rate=16000)
            for i in range(4)
        ]

    def flush(self) -> list[Segment]:
        return []


@pytest.fixture()
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr("firered_poc.server.build_asr", lambda _cfg: _FakeASR())
    return TestClient(create_app(str(ROOT / "configs" / "app.yaml")))


def test_invalid_json_gets_protocol_error(client: TestClient) -> None:
    with client.websocket_connect("/ws") as ws:
        ws.send_text("{")
        event = ws.receive_json()
        assert event["type"] == "error"
        assert event["code"] == "PROTOCOL_ERROR"
        with pytest.raises(WebSocketDisconnect) as exc:
            ws.receive_json()
        assert exc.value.code == 1008


def test_audio_before_start_gets_protocol_error(client: TestClient) -> None:
    with client.websocket_connect("/ws") as ws:
        ws.send_bytes(b"\x00\x00" * 320)
        event = ws.receive_json()
        assert event["code"] == "PROTOCOL_ERROR"
        with pytest.raises(WebSocketDisconnect) as exc:
            ws.receive_json()
        assert exc.value.code == 1008


def test_queue_full_rejects_fourth_segment(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        "firered_poc.server.build_session", lambda _cfg: _FourSegmentSession()
    )
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"type": "start"})
        assert ws.receive_json()["type"] == "ready"
        ws.send_bytes(b"\x00\x00" * 320)
        event = None
        for _ in range(6):
            try:
                item = ws.receive_json()
            except WebSocketDisconnect:
                break
            if item.get("code") == "QUEUE_FULL":
                event = item
                break
        assert event is not None
        assert event["code"] == "QUEUE_FULL"
        with pytest.raises(WebSocketDisconnect) as exc:
            ws.receive_json()
        assert exc.value.code == 1013


def test_ready_exposes_correction_state(client: TestClient) -> None:
    with client.websocket_connect("/ws") as ws:
        ws.send_json({"type": "start"})
        event = ws.receive_json()
        assert event["type"] == "ready"
        assert event["correction_enabled"] is False
        assert event["correction_model"] == ""
