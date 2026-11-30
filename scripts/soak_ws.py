#!/usr/bin/env python3
from __future__ import annotations

import argparse
import asyncio
import json
import time
from pathlib import Path

import websockets

from firered_poc.audio import float_to_int16, load_wav


async def run(args: argparse.Namespace) -> dict:
    samples, sample_rate = load_wav(args.wav, 16000)
    pcm = float_to_int16(samples)
    if not pcm:
        raise SystemExit("empty audio")
    events: list[dict] = []
    errors: list[dict] = []

    async with websockets.connect(
        args.url,
        max_size=None,
        open_timeout=10,
        ping_interval=None,
        close_timeout=10,
    ) as ws:
        await ws.send(json.dumps({"type": "start"}))
        started = time.monotonic()

        async def receive() -> None:
            async for raw in ws:
                try:
                    event = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                events.append(event)
                if event.get("type") == "error":
                    errors.append(event)
                    print("ERROR", event, flush=True)
                elif event.get("type") == "final":
                    print("FINAL", event.get("start_ms"), event.get("end_ms"),
                          len(event.get("text", "")), flush=True)
                elif event.get("type") == "stopped":
                    print("STOPPED", flush=True)
                    break

        receiver = asyncio.create_task(receive())
        offset = 0
        frame_bytes = 640
        try:
            while time.monotonic() - started < args.duration:
                chunk = pcm[offset : offset + frame_bytes]
                if not chunk:
                    offset = 0
                    continue
                offset += len(chunk)
                await ws.send(chunk)
                if not args.no_realtime:
                    await asyncio.sleep(0.02)
            await ws.send(json.dumps({"type": "stop"}))
        finally:
            try:
                await asyncio.wait_for(receiver, timeout=30)
            except asyncio.TimeoutError:
                receiver.cancel()
                await asyncio.gather(receiver, return_exceptions=True)

    return {"events": events, "errors": errors, "elapsed_s": time.monotonic() - started}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="soak_ws")
    parser.add_argument("--url", default="ws://127.0.0.1:8000/ws")
    parser.add_argument("--wav", required=True)
    parser.add_argument("--duration", type=float, default=60.0, help="seconds of audio to send")
    parser.add_argument(
        "--no-realtime", action="store_true", help="send frames as fast as possible"
    )
    parser.add_argument("--output", default="")
    args = parser.parse_args(argv)
    result = asyncio.run(run(args))
    finals = [e for e in result["events"] if e.get("type") == "final"]
    print(
        f"events={len(result['events'])} finals={len(finals)} "
        f"errors={len(result['errors'])} elapsed={result['elapsed_s']:.1f}s"
    )
    if args.output:
        Path(args.output).write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    return 1 if result["errors"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
