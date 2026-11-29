from __future__ import annotations

import csv
import json
import os
import sys
import uuid
import wave
from datetime import datetime
from pathlib import Path

CSV_FIELDS = ["start_ms", "end_ms", "asr_text", "corrected_text", "review_status"]


def recorder_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def default_session_dir() -> Path:
    override = os.environ.get("FIRERED_RECORDER_DATA_DIR")
    if override:
        return Path(override).expanduser()
    return recorder_dir() / "sessions"


class SessionArchive:
    """One folder per recording: audio.wav + segments.csv + session.json."""

    def __init__(self, directory: str | Path | None = None):
        self.directory = Path(directory) if directory else default_session_dir()
        self.path: Path | None = None
        self.session_id: str = ""
        self.audio_path: Path | None = None
        self.csv_path: Path | None = None
        self._started_at: str = ""
        self._meta: dict[str, str] = {}
        self._wav: wave.Wave_write | None = None
        self._csv_file = None
        self._csv: csv.DictWriter | None = None

    def start(self, url: str = "", mode: str = "", lang: str = "") -> Path:
        self.close()
        self.directory.mkdir(parents=True, exist_ok=True)
        now = datetime.now().astimezone()
        self.session_id = f"{now:%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:6]}"
        self._started_at = now.isoformat(timespec="seconds")
        self._meta = {"url": url, "mode": mode, "lang": lang}
        self.path = self.directory / self.session_id
        self.path.mkdir(parents=True, exist_ok=True)
        self.audio_path = self.path / "audio.wav"
        self.csv_path = self.path / "segments.csv"
        self._csv_file = self.csv_path.open("w", newline="", encoding="utf-8-sig")
        self._csv = csv.DictWriter(self._csv_file, fieldnames=CSV_FIELDS)
        self._csv.writeheader()
        self._csv_file.flush()
        self._write_metadata()
        return self.path

    def start_audio(self, sample_rate: int = 16000, channels: int = 1) -> None:
        if self.audio_path is None:
            return
        self._wav = wave.open(str(self.audio_path), "wb")
        self._wav.setnchannels(channels)
        self._wav.setsampwidth(2)
        self._wav.setframerate(sample_rate)

    def write_pcm(self, pcm: bytes) -> None:
        if self._wav is not None:
            self._wav.writeframes(pcm)

    def write(self, start_ms: int, end_ms: int, asr_text: str) -> None:
        if self._csv is None or self._csv_file is None:
            return
        self._csv.writerow(
            {
                "start_ms": start_ms,
                "end_ms": end_ms,
                "asr_text": asr_text,
                "corrected_text": "",
                "review_status": "pending",
            }
        )
        self._csv_file.flush()

    def close(self) -> None:
        if self._wav is not None:
            try:
                self._wav.close()
            except Exception:
                pass
        self._wav = None
        if self._csv_file is not None:
            self._csv_file.flush()
            self._csv_file.close()
        self._csv_file = None
        self._csv = None

    def _write_metadata(self) -> None:
        if self.path is None:
            return
        payload = {
            "session_id": self.session_id,
            "started_at": self._started_at,
            "audio": "audio.wav",
            "segments": "segments.csv",
            "sample_rate": 16000,
            "channels": 1,
            **self._meta,
        }
        (self.path / "session.json").write_text(
            json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    @property
    def active(self) -> bool:
        return self._csv_file is not None
