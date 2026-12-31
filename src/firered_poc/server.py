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
from .correction import TextCorrector, build_corrector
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


MAX_PENDING_SEGMENTS = 3


class _ProtocolError(Exception):
    def __init__(self, code: str, message: str, close_code: int = 1008) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.close_code = close_code


class _ConnectionState:
    def __init__(self, websocket: WebSocket, session_id: str) -> None:
        self.websocket = websocket
        self.session_id = session_id
        self.send_lock = asyncio.Lock()
        self.pending = 0
        self.drained = asyncio.Event()
        self.drained.set()
        self.closed = False
        self.close_sent = False

    def reserve(self) -> bool:
        if self.pending >= MAX_PENDING_SEGMENTS:
            return False
        self.pending += 1
        self.drained.clear()
        return True

    def release(self) -> None:
        self.pending = max(0, self.pending - 1)
        if self.pending == 0:
            self.drained.set()

    async def send_json(self, payload: dict) -> bool:
        async with self.send_lock:
            if self.closed:
                return False
            try:
                await self.websocket.send_json(payload)
                return True
            except Exception:
                self.closed = True
                logger.warning(
                    "event=ws_send_failed session_id=%s event_type=%s",
                    self.session_id,
                    payload.get("type", ""),
                )
                return False

    async def close(self, code: int, reason: str = "") -> None:
        async with self.send_lock:
            if self.close_sent:
                return
            self.close_sent = True
            self.closed = True
            try:
                await self.websocket.close(code=code, reason=reason)
            except Exception:
                logger.info(
                    "event=ws_close_failed session_id=%s close_code=%s",
                    self.session_id,
                    code,
                )


class _Job:
    def __init__(self, state: _ConnectionState, segment: Segment, segment_id: int) -> None:
        self.state = state
        self.segment = segment
        self.segment_id = segment_id
        self.queued_at = time.monotonic()


async def _send_segment(
    state: _ConnectionState,
    engine: ASRAdapter,
    post: Postprocessor,
    segment: Segment,
    segment_id: int,
    corrector: TextCorrector | None = None,
) -> None:
    session_id = state.session_id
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
        await state.send_json(
            {
                "type": "error",
                "code": "ASR_FAILED",
                "message": "语音识别失败，请稍后重试",
            }
        )
        return
    text = post.process(result.text)
    asr_text = text
    if corrector is not None and text:
        corrected = await corrector.correct_async(text)
        if corrected.ok and corrected.text:
            text = corrected.text
        logger.info(
            "event=correction session_id=%s segment_id=%s ok=%s reason=%s "
            "orig_chars=%s out_chars=%s elapsed_ms=%s",
            session_id,
            segment_id,
            corrected.ok,
            corrected.reason,
            len(asr_text),
            len(text),
            corrected.elapsed_ms,
        )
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
    await state.send_json(
        {
            "type": "final",
            "segment_id": segment_id,
            "text": text,
            "asr_text": asr_text,
            "start_ms": segment.start_ms,
            "end_ms": segment.end_ms,
        }
    )


async def _asr_worker(
    queue: asyncio.Queue[_Job],
    engine: ASRAdapter,
    post: Postprocessor,
    corrector: TextCorrector | None = None,
) -> None:
    while True:
        job = await queue.get()
        queue_wait_ms = int((time.monotonic() - job.queued_at) * 1000)
        logger.info(
            "event=asr_dequeued session_id=%s segment_id=%s queue_wait_ms=%s",
            job.state.session_id,
            job.segment_id,
            queue_wait_ms,
        )
        try:
            if job.state.closed:
                logger.info(
                    "event=asr_skipped session_id=%s segment_id=%s reason=closed",
                    job.state.session_id,
                    job.segment_id,
                )
                continue
            await _send_segment(
                job.state, engine, post, job.segment, job.segment_id, corrector
            )
        except Exception:
            logger.exception(
                "event=asr_worker_failed session_id=%s segment_id=%s",
                job.state.session_id,
                job.segment_id,
            )
        finally:
            job.state.release()
            queue.task_done()


async def _protocol_error(state: _ConnectionState, error: _ProtocolError) -> None:
    logger.warning(
        "event=ws_protocol_error session_id=%s code=%s close_code=%s",
        state.session_id,
        error.code,
        error.close_code,
    )
    await state.send_json(
        {"type": "error", "code": error.code, "message": error.message}
    )
    await state.close(error.close_code, error.message)


def _validate_start(payload: dict, cfg: AppConfig) -> None:
    if payload.get("format", "pcm_s16le") != "pcm_s16le":
        raise _ProtocolError("PROTOCOL_ERROR", "不支持的音频格式")
    try:
        sample_rate = int(payload.get("sample_rate", cfg.audio.sample_rate))
    except (TypeError, ValueError) as exc:
        raise _ProtocolError("PROTOCOL_ERROR", "sample_rate 必须是整数") from exc
    if sample_rate != cfg.audio.sample_rate:
        raise _ProtocolError("PROTOCOL_ERROR", "采样率必须为 16000")


async def _enqueue_segment(
    state: _ConnectionState,
    queue: asyncio.Queue[_Job],
    segment: Segment,
    segment_id: int,
) -> bool:
    if state.closed:
        return False
    if not state.reserve():
        logger.warning(
            "event=ws_queue_full session_id=%s segment_id=%s pending=%s max=%s",
            state.session_id,
            segment_id,
            state.pending,
            MAX_PENDING_SEGMENTS,
        )
        await _protocol_error(
            state,
            _ProtocolError(
                "QUEUE_FULL",
                f"服务端待处理语音段已满（最多 {MAX_PENDING_SEGMENTS} 段），请稍后重试",
                1013,
            ),
        )
        return False
    queue.put_nowait(_Job(state, segment, segment_id))
    logger.info(
        "event=asr_queued session_id=%s segment_id=%s pending=%s",
        state.session_id,
        segment_id,
        state.pending,
    )
    return True


def create_app(config_path: str = "configs/app.yaml") -> FastAPI:
    cfg = AppConfig.load(config_path)
    engine = build_asr(cfg.asr)
    post = Postprocessor(cfg.postprocess)
    corrector = build_corrector(cfg.correction)
    if corrector is not None:
        logger.info(
            "event=correction_enabled model=%s timeout_s=%s opencode_headers=%s",
            corrector.cfg.model,
            corrector.cfg.timeout_s,
            corrector.cfg.opencode_headers,
        )
    active = {"connections": 0}
    max_connections = int(cfg.server.max_ws_connections)
    idle_timeout = float(cfg.server.websocket_idle_timeout_s)
    job_queue: asyncio.Queue[_Job] = asyncio.Queue()

    async def _log_connections() -> None:
        interval = float(cfg.server.connection_log_interval_s)
        if interval <= 0:
            return
        while True:
            await asyncio.sleep(interval)
            logger.info(
                "event=connections_active active=%s max=%s queued=%s",
                active["connections"],
                max_connections,
                job_queue.qsize(),
            )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        log_task = asyncio.create_task(_log_connections())
        worker_task = asyncio.create_task(
            _asr_worker(job_queue, engine, post, corrector)
        )
        try:
            yield
        finally:
            for task in (log_task, worker_task):
                task.cancel()
            with suppress(asyncio.CancelledError):
                await asyncio.gather(log_task, worker_task)

    app = FastAPI(title="FireRedASR2S POC", lifespan=lifespan)

    @app.get("/health")
    async def health() -> dict:
        return {
            "status": "ok",
            "asr_backend": cfg.asr.backend,
            "active_connections": active["connections"],
            "max_connections": max_connections,
            "queued_segments": job_queue.qsize(),
            "correction_enabled": corrector is not None,
            "correction_model": corrector.cfg.model if corrector else "",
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
        state = _ConnectionState(websocket, session_id)
        segment_id = 0
        audio_bytes = 0
        close_reason = "peer_closed"
        last_receive_at = time.monotonic()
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
                    close_reason = "idle_timeout"
                    logger.warning(
                        "event=ws_idle_timeout session_id=%s timeout_s=%s",
                        session_id,
                        idle_timeout,
                    )
                    await state.close(1001, "idle timeout")
                    break
                last_receive_at = time.monotonic()
                if message.get("type") == "websocket.disconnect":
                    close_reason = "client_disconnect"
                    logger.info(
                        "event=ws_client_disconnected session_id=%s close_code=%s "
                        "reason=%s",
                        session_id,
                        message.get("code", ""),
                        message.get("reason", ""),
                    )
                    break

                text = message.get("text")
                data = message.get("bytes")

                if text is not None:
                    try:
                        payload = json.loads(text)
                    except json.JSONDecodeError:
                        close_reason = "invalid_json"
                        await _protocol_error(
                            state, _ProtocolError("PROTOCOL_ERROR", "消息必须是合法 JSON")
                        )
                        break
                    if not isinstance(payload, dict):
                        close_reason = "invalid_payload"
                        await _protocol_error(
                            state, _ProtocolError("PROTOCOL_ERROR", "消息必须是 JSON 对象")
                        )
                        break
                    kind = payload.get("type")
                    if kind == "start":
                        if session is not None:
                            close_reason = "duplicate_start"
                            await _protocol_error(
                                state,
                                _ProtocolError("PROTOCOL_ERROR", "会话已经开始", 1008),
                            )
                            break
                        try:
                            _validate_start(payload, cfg)
                        except _ProtocolError as error:
                            close_reason = "invalid_start"
                            await _protocol_error(state, error)
                            break
                        session = build_session(cfg)
                        segment_id = 0
                        audio_bytes = 0
                        logger.info(
                            "event=session_start session_id=%s mode=%s lang=%s",
                            session_id,
                            payload.get("mode", ""),
                            payload.get("lang", ""),
                        )
                        if not await state.send_json(
                            {
                                "type": "ready",
                                "session_id": session_id,
                                "correction_enabled": corrector is not None,
                                "correction_model": (
                                    corrector.cfg.model if corrector else ""
                                ),
                            }
                        ):
                            close_reason = "ready_send_failed"
                            break
                    elif kind == "stop":
                        if session is None:
                            close_reason = "stop_without_start"
                            await _protocol_error(
                                state,
                                _ProtocolError("PROTOCOL_ERROR", "会话尚未开始", 1008),
                            )
                            break
                        flushed = 0
                        queue_overflow = False
                        for segment in session.flush():
                            segment_id += 1
                            flushed += 1
                            if not await _enqueue_segment(
                                state, job_queue, segment, segment_id
                            ):
                                close_reason = "queue_full"
                                queue_overflow = True
                                break
                        if queue_overflow:
                            break
                        await state.drained.wait()
                        logger.info(
                            "event=session_stop session_id=%s audio_bytes=%s "
                            "segments=%s pending=%s",
                            session_id,
                            audio_bytes,
                            flushed,
                            state.pending,
                        )
                        await state.send_json(
                            {"type": "stopped", "session_id": session_id}
                        )
                        close_reason = "normal_stop"
                        break
                    else:
                        close_reason = "unknown_message_type"
                        await _protocol_error(
                            state,
                            _ProtocolError(
                                "PROTOCOL_ERROR", f"未知消息类型：{kind!r}", 1008
                            ),
                        )
                        break
                elif data is not None:
                    if session is None:
                        close_reason = "audio_before_start"
                        await _protocol_error(
                            state,
                            _ProtocolError("PROTOCOL_ERROR", "请先发送 start", 1008),
                        )
                        break
                    audio_bytes += len(data)
                    queue_overflow = False
                    for segment in session.push_pcm(data):
                        segment_id += 1
                        if not await _enqueue_segment(
                            state, job_queue, segment, segment_id
                        ):
                            close_reason = "queue_full"
                            queue_overflow = True
                            break
                    if queue_overflow:
                        break
        except WebSocketDisconnect as exc:
            close_reason = "websocket_disconnect"
            logger.info(
                "event=ws_disconnected session_id=%s close_code=%s reason=%s",
                session_id,
                exc.code,
                exc.reason,
            )
        except Exception:
            close_reason = "server_error"
            logger.exception("event=ws_failed session_id=%s", session_id)
            raise
        finally:
            session = None
            state.closed = True
            if state.pending:
                logger.info(
                    "event=ws_closed_pending session_id=%s pending=%s queued=%s",
                    session_id,
                    state.pending,
                    job_queue.qsize(),
                )
            active["connections"] -= 1
            logger.info(
                "event=ws_closed session_id=%s close_reason=%s active=%s max=%s "
                "audio_bytes=%s last_rx_ago_ms=%s",
                session_id,
                close_reason,
                active["connections"],
                max_connections,
                audio_bytes,
                int((time.monotonic() - last_receive_at) * 1000),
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
