from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import time
import urllib.error
import urllib.request
import uuid
from dataclasses import dataclass, replace

from .config import CorrectionConfig

logger = logging.getLogger(__name__)

_QUOTES = "\"'`"
_REJECT_MARKERS = ("原文", "校正", "校对", "解释", "说明", "抱歉", "无法", "```")


@dataclass
class CorrectionResult:
    text: str
    ok: bool
    reason: str
    elapsed_ms: int


def _gate(raw: str, original: str, max_chars: int) -> tuple[str | None, str]:
    cleaned = raw.strip()
    while cleaned and cleaned[0] in _QUOTES:
        cleaned = cleaned[1:].strip()
    while cleaned and cleaned[-1] in _QUOTES:
        cleaned = cleaned[:-1].strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    if not cleaned:
        return None, "empty"
    if "\n" in raw or any(marker in cleaned for marker in _REJECT_MARKERS):
        return None, "format_rejected"
    if len(cleaned) > max_chars or len(cleaned) > len(original) * 2 + 20:
        return None, "length_rejected"
    return cleaned, "ok"


class TextCorrector:
    """Optional opencode-compatible post-ASR text correction with timeout fallback."""

    def __init__(self, cfg: CorrectionConfig):
        self.cfg = cfg
        self.api_key = (
            os.environ.get("FIRERED_CORRECTION_API_KEY")
            or os.environ.get("OPENCODE_API_KEY")
            or cfg.api_key
        )
        self.session_id = f"ses_{uuid.uuid4().hex}"

    def enabled(self) -> bool:
        return self.cfg.enabled and bool(self.cfg.base_url) and bool(self.cfg.model)

    @staticmethod
    def _endpoint(base_url: str) -> str:
        if not base_url.startswith(("http://", "https://")):
            raise ValueError("correction.base_url must start with http:// or https://")
        return base_url.rstrip("/") + "/chat/completions"

    def _request_once(self, text: str) -> str:
        payload = {
            "model": self.cfg.model,
            "temperature": self.cfg.temperature,
            "messages": [
                {"role": "system", "content": self.cfg.prompt},
                {"role": "user", "content": text},
            ],
        }
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        if self.cfg.opencode_headers:
            session_id = self.session_id
            headers.update(
                {
                    "User-Agent": self.cfg.user_agent,
                    "x-opencode-session-id": session_id,
                    "x-opencode-session": session_id,
                    "x-opencode-request": uuid.uuid4().hex,
                    "x-opencode-client": self.cfg.client,
                    "x-session-affinity": session_id,
                    "X-Session-Id": session_id,
                    "HTTP-Referer": "https://opencode.ai/",
                    "X-Title": "opencode",
                }
            )
            if self.cfg.project:
                headers["x-opencode-project"] = self.cfg.project
        if self.cfg.extra_headers:
            try:
                extra = json.loads(self.cfg.extra_headers)
                if isinstance(extra, dict):
                    headers.update({str(k): str(v) for k, v in extra.items()})
            except json.JSONDecodeError:
                logger.warning("event=correction_headers_invalid")
        request = urllib.request.Request(
            self._endpoint(self.cfg.base_url),
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(request, timeout=self.cfg.timeout_s) as response:
            body = json.loads(response.read().decode("utf-8"))
        choices = body.get("choices") or []
        if not choices:
            raise ValueError("empty choices")
        message = choices[0].get("message") or {}
        return str(message.get("content") or "")

    def correct(self, text: str) -> CorrectionResult:
        started = time.monotonic()
        if not self.enabled():
            return CorrectionResult(text, False, "disabled", 0)
        if len(text) > self.cfg.max_chars:
            return CorrectionResult(text, False, "too_long", 0)
        try:
            raw = self._request_once(text)
            cleaned, reason = _gate(raw, text, self.cfg.max_chars)
            if cleaned is None:
                return CorrectionResult(
                    text, False, reason, int((time.monotonic() - started) * 1000)
                )
            return CorrectionResult(
                cleaned, True, "ok", int((time.monotonic() - started) * 1000)
            )
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                body = json.loads(exc.read().decode("utf-8"))
                detail = str((body.get("error") or {}).get("message") or "")[:200]
            except Exception:
                pass
            logger.warning(
                "event=correction_http_error http_status=%s detail=%s elapsed_ms=%s",
                exc.code,
                detail,
                int((time.monotonic() - started) * 1000),
            )
            return CorrectionResult(
                text,
                False,
                f"http_{exc.code}",
                int((time.monotonic() - started) * 1000),
            )
        except (urllib.error.URLError, TimeoutError, ValueError, KeyError, OSError) as exc:
            logger.warning(
                "event=correction_failed error_type=%s elapsed_ms=%s",
                type(exc).__name__,
                int((time.monotonic() - started) * 1000),
            )
            return CorrectionResult(
                text, False, "error", int((time.monotonic() - started) * 1000)
            )

    async def correct_async(self, text: str) -> CorrectionResult:
        try:
            return await asyncio.wait_for(
                asyncio.to_thread(self.correct, text),
                timeout=self.cfg.timeout_s + 0.5,
            )
        except asyncio.TimeoutError:
            logger.warning(
                "event=correction_timeout timeout_s=%s",
                self.cfg.timeout_s + 0.5,
            )
            return CorrectionResult(text, False, "timeout", 0)


def build_corrector(cfg: CorrectionConfig) -> TextCorrector | None:
    overrides = {}
    enabled = os.environ.get("FIRERED_CORRECTION_ENABLED", "").strip()
    if enabled:
        overrides["enabled"] = enabled.lower() in {"1", "true", "yes"}
    for env_name, field_name in (
        ("FIRERED_CORRECTION_BASE_URL", "base_url"),
        ("FIRERED_CORRECTION_MODEL", "model"),
    ):
        value = os.environ.get(env_name, "").strip()
        if value:
            overrides[field_name] = value
    timeout = os.environ.get("FIRERED_CORRECTION_TIMEOUT_S", "").strip()
    if timeout:
        try:
            overrides["timeout_s"] = float(timeout)
        except ValueError:
            logger.warning("invalid FIRERED_CORRECTION_TIMEOUT_S=%r", timeout)
    flags = {"FIRERED_CORRECTION_OPENCODE_HEADERS": "opencode_headers"}
    for env_name, field_name in flags.items():
        value = os.environ.get(env_name, "").strip()
        if value:
            overrides[field_name] = value.lower() in {"1", "true", "yes"}
    for env_name, field_name in (
        ("FIRERED_CORRECTION_USER_AGENT", "user_agent"),
        ("FIRERED_CORRECTION_CLIENT", "client"),
        ("FIRERED_CORRECTION_PROJECT", "project"),
        ("FIRERED_CORRECTION_EXTRA_HEADERS", "extra_headers"),
    ):
        value = os.environ.get(env_name, "").strip()
        if value:
            overrides[field_name] = value
    corrector = TextCorrector(replace(cfg, **overrides))
    return corrector if corrector.enabled() else None
