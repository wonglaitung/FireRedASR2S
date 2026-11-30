from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from firered_poc.server import create_app

ROOT = Path(__file__).resolve().parents[2]


class _FakeASR:
    def transcribe(self, pcm: bytes, sample_rate: int = 16000):  # noqa: ANN001
        from firered_poc.asr.base import ASRResult

        return ASRResult(text="")


@pytest.fixture()
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr("firered_poc.server.build_asr", lambda _cfg: _FakeASR())
    return TestClient(create_app(str(ROOT / "configs" / "app.yaml")))


def test_max_three_websocket_connections(client: TestClient) -> None:
    with (
        client.websocket_connect("/ws") as _ws1,
        client.websocket_connect("/ws") as _ws2,
        client.websocket_connect("/ws") as _ws3,
    ):
        health = client.get("/health").json()
        assert health["active_connections"] == 3
        assert health["max_connections"] == 3

        with client.websocket_connect("/ws") as ws4:
            event = ws4.receive_json()
            assert event["type"] == "error"
            assert event["code"] == "SERVER_BUSY"
            assert event["active"] == 3
            assert event["max"] == 3
            with pytest.raises(WebSocketDisconnect) as exc:
                ws4.receive_json()
            assert exc.value.code == 1013

        assert client.get("/health").json()["active_connections"] == 3

    with client.websocket_connect("/ws") as _ws5:
        assert client.get("/health").json()["active_connections"] == 1
