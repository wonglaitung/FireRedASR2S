from __future__ import annotations

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from firered_poc.config import CorrectionConfig
from firered_poc.correction import TextCorrector, build_corrector


class _Handler(BaseHTTPRequestHandler):
    response_text = "今天下午三点开会。"
    delay = 0.0
    captured: list[dict] = []
    headers: list[dict] = []

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers.get("Content-Length", "0"))
        payload = json.loads(self.rfile.read(length).decode("utf-8"))
        type(self).captured.append(payload)
        type(self).headers.append(dict(self.headers))
        if self.delay:
            time.sleep(self.delay)
        body = json.dumps(
            {"choices": [{"message": {"content": type(self).response_text}}]},
            ensure_ascii=False,
        ).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args) -> None:  # noqa: A002
        return


@pytest.fixture()
def server():
    _Handler.captured = []
    _Handler.headers = []
    _Handler.response_text = "今天下午三点开会。"
    _Handler.delay = 0.0
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{httpd.server_port}/v1"
    httpd.shutdown()
    httpd.server_close()
    thread.join(timeout=2)


def _cfg(server: str, **kwargs) -> CorrectionConfig:
    base = {
        "enabled": True,
        "base_url": server,
        "model": "test-model",
        "timeout_s": 1.0,
    }
    base.update(kwargs)
    return CorrectionConfig(**base)


def test_disabled_returns_none() -> None:
    assert build_corrector(CorrectionConfig()) is None


def test_correct_success(server: str) -> None:
    result = TextCorrector(_cfg(server)).correct("嗯，今天下午三点开会。")
    assert result.ok
    assert result.text == "今天下午三点开会。"
    assert result.reason == "ok"
    assert _Handler.captured[0]["model"] == "test-model"
    assert _Handler.captured[0]["messages"][1]["content"] == "嗯，今天下午三点开会。"


def test_gate_rejects_explanation(server: str) -> None:
    _Handler.response_text = "校正：今天下午三点开会。"
    result = TextCorrector(_cfg(server)).correct("嗯，今天下午三点开会。")
    assert not result.ok
    assert result.reason == "format_rejected"
    assert result.text == "嗯，今天下午三点开会。"


def test_gate_rejects_runaway_length(server: str) -> None:
    _Handler.response_text = "今天下午三点开会。" * 20
    original = "嗯，今天下午三点开会。"
    result = TextCorrector(_cfg(server, max_chars=500)).correct(original)
    assert not result.ok
    assert result.reason == "length_rejected"
    assert result.text == original


def test_timeout_falls_back_to_original(server: str) -> None:
    _Handler.delay = 2.0
    original = "嗯，今天下午三点开会。"
    result = TextCorrector(_cfg(server, timeout_s=0.2)).correct(original)
    assert not result.ok
    assert result.text == original


def test_env_overrides_enable_and_key(server: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FIRERED_CORRECTION_ENABLED", "1")
    monkeypatch.setenv("FIRERED_CORRECTION_BASE_URL", server)
    monkeypatch.setenv("FIRERED_CORRECTION_MODEL", "env-model")
    monkeypatch.setenv("FIRERED_CORRECTION_API_KEY", "secret-key")
    corrector = build_corrector(CorrectionConfig())
    assert corrector is not None
    assert result_ok(corrector)
    assert _Handler.captured[0]["model"] == "env-model"
    assert _Handler.captured[0]["messages"][1]["content"] == "嗯，开会。"


def result_ok(corrector: TextCorrector) -> bool:
    return corrector.correct("嗯，开会。").ok


def test_opencode_headers_and_env_api_key(server: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FIRERED_CORRECTION_ENABLED", "1")
    monkeypatch.setenv("FIRERED_CORRECTION_BASE_URL", server)
    monkeypatch.setenv("FIRERED_CORRECTION_MODEL", "opencode/claude-sonnet-5")
    monkeypatch.setenv("OPENCODE_API_KEY", "env-only-key")
    monkeypatch.setenv("FIRERED_CORRECTION_PROJECT", "asr")
    monkeypatch.setenv("FIRERED_CORRECTION_EXTRA_HEADERS", '{"X-Custom": "v1"}')
    corrector = build_corrector(CorrectionConfig())
    assert corrector is not None
    assert corrector.correct("嗯，开会。").ok
    headers = {k.lower(): v for k, v in _Handler.headers[0].items()}
    assert headers["authorization"] == "Bearer env-only-key"
    assert headers["user-agent"] == "opencode/1.19.4"
    assert headers["x-opencode-client"] == "cli"
    assert headers["x-opencode-project"] == "asr"
    assert headers["x-opencode-session-id"].startswith("ses_")
    assert headers["x-title"] == "opencode"
    assert headers["x-custom"] == "v1"


def test_opencode_headers_can_be_disabled(server: str) -> None:
    result = TextCorrector(_cfg(server, opencode_headers=False)).correct("嗯，开会。")
    assert result.ok
    headers = {k.lower(): v for k, v in _Handler.headers[0].items()}
    assert "x-opencode-session-id" not in headers
    assert headers["user-agent"] != "opencode/1.19.4"


def test_http_error_reports_status(caplog) -> None:
    import logging
    from io import BytesIO
    from urllib.error import HTTPError

    caplog.set_level(logging.WARNING, logger="firered_poc.correction")
    corrector = TextCorrector(_cfg("http://127.0.0.1:1/v1"))
    err = HTTPError(
        "http://127.0.0.1:1/v1/chat/completions",
        402,
        "Payment Required",
        {},
        BytesIO(b'{"error":{"message":"balance empty"}}'),
    )
    original_calls = corrector._request_once
    corrector._request_once = lambda text: (_ for _ in ()).throw(err)  # type: ignore[method-assign]
    try:
        result = corrector.correct("嗯，开会。")
    finally:
        corrector._request_once = original_calls  # type: ignore[method-assign]
    assert not result.ok
    assert result.reason == "http_402"
    assert result.text == "嗯，开会。"
    assert "event=correction_http_error http_status=402" in caplog.text
    assert "balance empty" in caplog.text
