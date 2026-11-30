from __future__ import annotations

import argparse
import asyncio
import json
import logging
import logging.config
import socket
import time
import uuid
from contextlib import asynccontextmanager, suppress
from datetime import datetime

import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect

from .asr import ASRAdapter, build_asr
from .config import AppConfig
from .postprocess import Postprocessor
from .segmenter import Segment
from .session import Session, build_session

logger = logging.getLogger("firered_poc.server")

class IsoFormatter(logging.Formatter):
    def formatTime(self, record: logging.LogRecord, datefmt: str | None = None) -> str:
        moment = datetime.fromtimestamp(record.created).astimezone()
        return (
            moment.strftime("%Y-%m-%dT%H:%M:%S")
            + f".{int(record.msecs):03d}"
            + moment.strftime("%z")
        )


LOG_CONFIG = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "default": {
            "()": "firered_poc.server.IsoFormatter",
            "format": "%(asctime)s %(levelname)-8s [%(name)s] %(message)s",
        }
    },
    "handlers": {
        "default": {
            "class": "logging.StreamHandler",
            "formatter": "default",
            "stream": "ext://sys.stdout",
        }
    },
    "loggers": {
        "uvicorn": {"handlers": ["default"], "level": "INFO", "propagate": False},
        "uvicorn.error": {"handlers": ["default"], "level": "INFO", "propagate": False},
        "uvicorn.access": {"handlers": ["default"], "level": "INFO", "propagate": False},
        "firered_poc": {"handlers": ["default"], "level": "INFO", "propagate": False},
    },
    "root": {"handlers": ["default"], "level": "INFO"},
}


def configure_logging() -> None:
    logging.config.dictConfig(LOG_CONFIG)


async def _send_segment(
    websocket: WebSocket,
    engine: ASRAdapter,
    post: Postprocessor,
    segment: Segment,
    segment_id: int,
    session_id: str,
) -> None:
    started = time.monotonic()
    logger.info(
        "event=asr_start session_id=%s segment_id=%s start_ms=%s end_ms=%s bytes=%s",
        session_id,
        segment_id,
        segment.start_ms,
        segment.end_ms,
        len(segment.pcm),
    )
    try:
        result = await asyncio.to_thread(engine.transcribe, segment.pcm, segment.sample_rate)
    except Exception as exc:  # pragma: no cover - runtime failure path
        logger.exception(
            "event=asr_failed session_id=%s segment_id=%s start_ms=%s end_ms=%s "
            "error_type=%s elapsed_ms=%s",
            session_id,
            segment_id,
            segment.start_ms,
            segment.end_ms,
            type(exc).__name__,
            int((time.monotonic() - started) * 1000),
        )
        await websocket.send_json(
            {
                "type": "error",
                "code": "ASR_FAILED",
                "message": "语音识别失败，请稍后重试",
            }
        )
        return
    text = post.process(result.text)
    elapsed_ms = int((time.monotonic() - started) * 1000)
    if not text:
        logger.info(
            "event=asr_empty session_id=%s segment_id=%s elapsed_ms=%s",
            session_id,
            segment_id,
            elapsed_ms,
        )
        return
    logger.info(
        "event=asr_final session_id=%s segment_id=%s start_ms=%s end_ms=%s "
        "chars=%s elapsed_ms=%s",
        session_id,
        segment_id,
        segment.start_ms,
        segment.end_ms,
        len(text),
        elapsed_ms,
    )
    await websocket.send_json(
        {
            "type": "final",
            "segment_id": segment_id,
            "text": text,
            "start_ms": segment.start_ms,
            "end_ms": segment.end_ms,
        }
    )


def create_app(config_path: str = "configs/app.yaml") -> FastAPI:
    cfg = AppConfig.load(config_path)
    engine = build_asr(cfg.asr)
    post = Postprocessor(cfg.postprocess)
    active = {"connections": 0}
    max_connections = int(cfg.server.max_ws_connections)
    idle_timeout = float(cfg.server.websocket_idle_timeout_s)

    async def _log_connections() -> None:
        interval = float(cfg.server.connection_log_interval_s)
        if interval <= 0:
            return
        while True:
            await asyncio.sleep(interval)
            logger.info(
                "event=connections_active active=%s max=%s",
                active["connections"],
                max_connections,
            )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        task = asyncio.create_task(_log_connections())
        try:
            yield
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    app = FastAPI(title="FireRedASR2S POC", lifespan=lifespan)

    @app.get("/health")
    async def health() -> dict:
        return {
            "status": "ok",
            "asr_backend": cfg.asr.backend,
            "active_connections": active["connections"],
            "max_connections": max_connections,
        }

    @app.websocket("/ws")
    async def websocket_endpoint(websocket: WebSocket) -> None:
        if max_connections > 0 and active["connections"] >= max_connections:
            await websocket.accept()
            logger.warning(
                "event=ws_rejected reason=max_connections active=%s max=%s",
                active["connections"],
                max_connections,
            )
            await websocket.send_json(
                {
                    "type": "error",
                    "code": "SERVER_BUSY",
                    "message": f"服务端连接数已满（最多 {max_connections} 个）",
                    "active": active["connections"],
                    "max": max_connections,
                }
            )
            await websocket.close(code=1013)
            return

        active["connections"] += 1
        session: Session | None = None
        session_id = uuid.uuid4().hex
        segment_id = 0
        audio_bytes = 0
        logger.info(
            "event=ws_connected session_id=%s active=%s max=%s",
            session_id,
            active["connections"],
            max_connections,
        )

        try:
            await websocket.accept()
            while True:
                try:
                    if idle_timeout > 0:
                        message = await asyncio.wait_for(
                            websocket.receive(), timeout=idle_timeout
                        )
                    else:
                        message = await websocket.receive()
                except asyncio.TimeoutError:
                    logger.warning(
                        "event=ws_idle_timeout session_id=%s timeout_s=%s",
                        session_id,
                        idle_timeout,
                    )
                    await websocket.close(code=1001)
                    break
                if message.get("type") == "websocket.disconnect":
                    break

                text = message.get("text")
                data = message.get("bytes")

                if text is not None:
                    payload = json.loads(text)
                    kind = payload.get("type")
                    if kind == "start":
                        session = build_session(cfg)
                        segment_id = 0
                        audio_bytes = 0
                        logger.info(
                            "event=session_start session_id=%s mode=%s lang=%s",
                            session_id,
                            payload.get("mode", ""),
                            payload.get("lang", ""),
                        )
                        await websocket.send_json({"type": "ready", "session_id": session_id})
                    elif kind == "stop":
                        flushed = 0
                        if session is not None:
                            for segment in session.flush():
                                segment_id += 1
                                flushed += 1
                                await _send_segment(
                                    websocket, engine, post, segment, segment_id, session_id
                                )
                        logger.info(
                            "event=session_stop session_id=%s audio_bytes=%s "
                            "segments=%s",
                            session_id,
                            audio_bytes,
                            flushed,
                        )
                        await websocket.send_json({"type": "stopped", "session_id": session_id})
                        break
                elif data is not None and session is not None:
                    audio_bytes += len(data)
                    for segment in session.push_pcm(data):
                        segment_id += 1
                        await _send_segment(
                            websocket, engine, post, segment, segment_id, session_id
                        )
        except WebSocketDisconnect:
            logger.info("event=ws_disconnected session_id=%s", session_id)
        except Exception:
            logger.exception("event=ws_failed session_id=%s", session_id)
            raise
        finally:
            session = None
            active["connections"] -= 1
            logger.info(
                "event=ws_closed session_id=%s active=%s max=%s audio_bytes=%s",
                session_id,
                active["connections"],
                max_connections,
                audio_bytes,
            )

    return app


def _lan_ipv4_addresses() -> list[str]:
    ips: set[str] = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("8.8.8.8", 80))
            ips.add(sock.getsockname()[0])
    except OSError:
        pass
    return sorted(ip for ip in ips if not ip.startswith("127.") and ip != "0.0.0.0")


def connection_urls(host: str, port: int) -> list[str]:
    if host in {"0.0.0.0", "::", ""}:
        urls = [f"ws://127.0.0.1:{port}/ws"]
        urls.extend(f"ws://{ip}:{port}/ws" for ip in _lan_ipv4_addresses())
        return list(dict.fromkeys(urls))
    return [f"ws://{host}:{port}/ws"]


def format_startup_banner(cfg: AppConfig, host: str, port: int) -> str:
    urls = connection_urls(host, port)
    health_urls = [url.replace("ws://", "http://").replace("/ws", "/health") for url in urls]
    lines = [
        "",
        "=" * 66,
        " FireRedASR2S ASR backend",
        f" ASR backend : {cfg.asr.backend}",
        f" VAD backend : {cfg.vad.backend}",
        f" Postprocess : punctuation={cfg.postprocess.punctuation} "
        f"itn={cfg.postprocess.itn} script={cfg.postprocess.output_script}",
        "",
        " WebSocket endpoints:",
        *[f"   {url}" for url in urls],
        "",
        " Health check:",
        *[f"   {url}" for url in health_urls],
        "",
        " Recorder (same machine / other machine):",
        *[f"   --url {url}" for url in urls],
        "=" * 66,
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="firered_poc.server")
    parser.add_argument("--config", default="configs/app.yaml")
    parser.add_argument("--host", default=None)
    parser.add_argument("--port", type=int, default=None)
    args = parser.parse_args(argv)

    configure_logging()
    cfg = AppConfig.load(args.config)
    host = args.host or cfg.server.host
    port = args.port or cfg.server.port
    logger.info(
        "event=server_startup backend=%s max_ws=%s idle_timeout_s=%s "
        "hard_max_segment_ms=%s",
        cfg.asr.backend,
        cfg.server.max_ws_connections,
        cfg.server.websocket_idle_timeout_s,
        cfg.vad.hard_max_segment_ms,
    )
    print(format_startup_banner(cfg, host, port), flush=True)
    uvicorn.run(
        create_app(args.config),
        host=host,
        port=port,
        log_config=None,
        # App-level idle timeout closes stale sessions; disabling protocol pings
        # avoids server-side 1011 keepalive closes during GPU stalls.
        ws_ping_interval=None,
        ws_ping_timeout=None,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
