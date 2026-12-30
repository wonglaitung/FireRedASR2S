from __future__ import annotations

import csv
import json
import os
import sys
import uuid
from datetime import datetime
from pathlib import Path

import numpy as np
import soundfile as sf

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
        self._audio: sf.SoundFile | None = None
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
        self.audio_path = self.path / "audio.flac"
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
        self._audio = sf.SoundFile(
            str(self.audio_path),
            mode="w",
            samplerate=sample_rate,
            channels=channels,
            format="FLAC",
            subtype="PCM_16",
        )

    def write_pcm(self, pcm: bytes) -> None:
        if self._audio is None or not pcm:
            return
        samples = np.frombuffer(pcm, dtype=np.int16).astype(np.float32) / 32768.0
        if samples.size:
            self._audio.write(samples)

    def write(
        self, start_ms: int, end_ms: int, asr_text: str, corrected_text: str = ""
    ) -> None:
        if self._csv is None or self._csv_file is None:
            return
        self._csv.writerow(
            {
                "start_ms": start_ms,
                "end_ms": end_ms,
                "asr_text": asr_text,
                "corrected_text": corrected_text,
                "review_status": "pending",
            }
        )
        self._csv_file.flush()

    def close(self) -> None:
        if self._audio is not None:
            try:
                self._audio.close()
            except Exception:
                pass
        self._audio = None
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
            "audio": "audio.flac",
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
