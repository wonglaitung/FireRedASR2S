from __future__ import annotations

import asyncio
import json
import logging
import queue
from collections.abc import Callable
from dataclasses import dataclass

import websockets
from websockets.exceptions import ConnectionClosed

from .audio import SAMPLE_RATE

DEFAULT_URL = "ws://127.0.0.1:8000/ws"
logger = logging.getLogger(__name__)


@dataclass
class RecorderConfig:
    url: str = DEFAULT_URL
    mode: str = "balanced"
    lang: str = "auto"
    output_script: str = "simplified"


def start_message(cfg: RecorderConfig) -> dict:
    return {
        "type": "start",
        "sample_rate": SAMPLE_RATE,
        "format": "pcm_s16le",
        "mode": cfg.mode,
        "lang": cfg.lang,
        "output_script": cfg.output_script,
    }


class AsrStreamClient:
    """WebSocket client that streams PCM frames and surfaces server events."""

    def __init__(self, cfg: RecorderConfig, on_event: Callable[[dict], None]):
        self.cfg = cfg
        self.on_event = on_event
        self.session_id = "-"
        self._outbox: queue.Queue[bytes | None] = queue.Queue()

    def send(self, pcm: bytes) -> None:
        self._outbox.put(pcm)

    def stop(self) -> None:
        self._outbox.put(None)

    async def run(self) -> None:
        logger.info("event=ws_connect url=%s", self.cfg.url)
        saw_busy = False
        saw_error = False
        try:
            async with websockets.connect(
                self.cfg.url,
                max_size=None,
                open_timeout=10,
                # The backend can be busy on GPU; avoid client-side keepalive
                # closing a long recording due a transient stall.
                ping_interval=None,
                close_timeout=10,
            ) as ws:
                logger.info("event=ws_connected")
                await ws.send(json.dumps(start_message(self.cfg)))
                sender = asyncio.create_task(self._send_loop(ws))
                try:
                    async for raw in ws:
                        try:
                            event = json.loads(raw)
                        except json.JSONDecodeError:
                            continue
                        if event.get("type") == "ready":
                            self.session_id = str(event.get("session_id", ""))
                        logger.info(
                            "event=ws_event type=%s session_id=%s code=%s",
                            event.get("type", ""),
                            event.get("session_id", self.session_id) or "-",
                            event.get("code", ""),
                        )
                        if event.get("type") == "error":
                            saw_error = True
                        if event.get("code") in {"SERVER_BUSY", "QUEUE_FULL"}:
                            saw_busy = True
                        self.on_event(event)
                        if event.get("type") == "stopped":
                            break
                finally:
                    logger.info("event=ws_closing session_id=%s", self.session_id)
                    self._outbox.put(None)
                    sender.cancel()
                    await asyncio.gather(sender, return_exceptions=True)
        except ConnectionClosed as exc:
            close_code = exc.rcvd.code if exc.rcvd is not None else None
            if close_code == 1013:
                logger.warning("event=ws_busy close_code=1013")
                if not saw_busy:
                    self.on_event(
                        {
                            "type": "error",
                            "code": "SERVER_BUSY",
                            "message": "服务端繁忙（连接数已满或处理队列已满），请稍后重试",
                        }
                    )
                return
            if close_code == 1008 and saw_error:
                logger.warning("event=ws_protocol_closed close_code=1008")
                return
            logger.error("event=ws_failed close_code=%s", close_code)
            raise

    async def _send_loop(self, ws) -> None:
        while True:
            item = await asyncio.to_thread(self._outbox.get)
            if item is None:
                logger.info("event=ws_stop session_id=%s", self.session_id)
                await ws.send(json.dumps({"type": "stop"}))
                return
            await ws.send(item)
