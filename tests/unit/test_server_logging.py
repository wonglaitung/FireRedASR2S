from __future__ import annotations

import asyncio
import logging

from firered_poc.asr.base import ASRResult
from firered_poc.segmenter import Segment
from firered_poc.server import _send_segment


class _FakeState:
    def __init__(self) -> None:
        self.events: list[dict] = []
        self.session_id = "session-abc"

    async def send_json(self, payload: dict) -> bool:
        self.events.append(payload)
        return True


class _FakeEngine:
    def __init__(self, exc: Exception | None = None) -> None:
        self.exc = exc

    def transcribe(self, pcm: bytes, sample_rate: int = 16000) -> ASRResult:
        if self.exc is not None:
            raise self.exc
        return ASRResult(text="你好。")


class _FakePost:
    def process(self, text: str) -> str:
        return text


def _segment() -> Segment:
    return Segment(pcm=b"\x00\x00" * 1600, start_ms=100, end_ms=1200, sample_rate=16000)


def test_asr_final_log_has_session_and_timing(caplog) -> None:
    caplog.set_level(logging.INFO, logger="firered_poc.server")
    state = _FakeState()
    asyncio.run(
        _send_segment(state, _FakeEngine(), _FakePost(), _segment(), 7)
    )
    assert state.events[0]["type"] == "final"
    assert "event=asr_start" in caplog.text
    assert "session_id=session-abc" in caplog.text
    assert "event=asr_final" in caplog.text
    assert "segment_id=7" in caplog.text
    assert "elapsed_ms=" in caplog.text


def test_asr_error_logs_stack_but_hides_detail_from_client(caplog) -> None:
    caplog.set_level(logging.INFO, logger="firered_poc.server")
    state = _FakeState()
    state.session_id = "session-def"
    asyncio.run(
        _send_segment(
            state,
            _FakeEngine(RuntimeError("internal cuda detail")),
            _FakePost(),
            _segment(),
            8,
        )
    )
    event = state.events[0]
    assert event["code"] == "ASR_FAILED"
    assert "internal cuda detail" not in event["message"]
    assert "event=asr_failed" in caplog.text
    assert "session_id=session-def" in caplog.text
    assert "RuntimeError" in caplog.text


class _FakeCorrector:
    def __init__(self, text: str = "今天下午三点开会。", ok: bool = True) -> None:
        self.text = text
        self.ok = ok

    async def correct_async(self, text: str):
        from firered_poc.correction import CorrectionResult

        return CorrectionResult(
            self.text if self.ok else text,
            self.ok,
            "ok" if self.ok else "timeout",
            12,
        )


def test_final_keeps_asr_text_and_uses_corrected_text(caplog) -> None:
    caplog.set_level(logging.INFO, logger="firered_poc.server")
    state = _FakeState()
    asyncio.run(
        _send_segment(
            state,
            _FakeEngine(),
            _FakePost(),
            _segment(),
            9,
            _FakeCorrector(),
        )
    )
    event = state.events[0]
    assert event["type"] == "final"
    assert event["asr_text"] == "你好。"
    assert event["text"] == "今天下午三点开会。"
    assert "event=correction" in caplog.text


def test_correction_timeout_falls_back_to_asr_text(caplog) -> None:
    caplog.set_level(logging.INFO, logger="firered_poc.server")
    state = _FakeState()
    asyncio.run(
        _send_segment(
            state,
            _FakeEngine(),
            _FakePost(),
            _segment(),
            10,
            _FakeCorrector(ok=False),
        )
    )
    event = state.events[0]
    assert event["asr_text"] == "你好。"
    assert event["text"] == "你好。"
