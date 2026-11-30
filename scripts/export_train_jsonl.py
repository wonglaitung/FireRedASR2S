#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="export_train_jsonl")
    parser.add_argument("session_dir", help="Directory containing sessions.csv and audio.wav")
    parser.add_argument("--output", default="")
    parser.add_argument("--split", default="train")
    args = parser.parse_args(argv)

    root = Path(args.session_dir)
    csv_path = root / "segments.csv"
    audio_path = root / "audio.flac"
    if not audio_path.exists():
        audio_path = root / "audio.wav"
    if not csv_path.exists() or not audio_path.exists():
        raise SystemExit(f"missing segments.csv or audio file in {root}")

    output = Path(args.output) if args.output else root / "train.jsonl"
    rows = 0
    with csv_path.open(encoding="utf-8-sig", newline="") as source, output.open(
        "w", encoding="utf-8"
    ) as target:
        for index, row in enumerate(csv.DictReader(source), 1):
            text = str(row.get("corrected_text", "")).strip()
            status = str(row.get("review_status", "")).strip().lower()
            if status != "approved" or not text:
                continue
            payload = {
                "session_id": root.name,
                "utt_id": f"u{index:04d}",
                "audio": str(audio_path),
                "start_ms": int(row["start_ms"]),
                "end_ms": int(row["end_ms"]),
                "text": text,
                "asr_text": str(row.get("asr_text", "")),
                "split": args.split,
            }
            target.write(json.dumps(payload, ensure_ascii=False) + "\n")
            rows += 1
    print(f"wrote {rows} approved rows to {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
