from __future__ import annotations

import csv
import json
from pathlib import Path

import soundfile as sf

from firered_recorder.storage import CSV_FIELDS, SessionArchive, default_session_dir


def read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def test_session_archive_persists_audio_and_segments(tmp_path: Path) -> None:
    archive = SessionArchive(tmp_path)
    session_dir = archive.start("ws://127.0.0.1:8000/ws", "balanced", "auto")
    archive.start_audio()
    archive.write_pcm(b"\x00\x00" * 1600)
    archive.write(1000, 2500, "我聽日同Alice開會")
    archive.write(3000, 4200, "記得帶laptop")
    archive.close()

    rows = read_csv(session_dir / "segments.csv")
    assert [row["asr_text"] for row in rows] == ["我聽日同Alice開會", "記得帶laptop"]
    assert rows[0]["start_ms"] == "1000"
    assert rows[0]["end_ms"] == "2500"
    assert rows[0]["review_status"] == "pending"
    assert set(rows[0]) == set(CSV_FIELDS)
    info = sf.info(str(session_dir / "audio.flac"))
    assert info.samplerate == 16000
    assert info.channels == 1
    assert info.subtype == "PCM_16"
    assert info.frames == 1600
    meta = json.loads((session_dir / "session.json").read_text(encoding="utf-8"))
    assert meta["session_id"] == session_dir.name
    assert meta["audio"] == "audio.flac"


def test_session_archive_creates_a_new_folder(tmp_path: Path) -> None:
    archive = SessionArchive(tmp_path)
    first = archive.start()
    archive.write(0, 100, "第一句")
    second = archive.start()
    archive.write(0, 100, "第二句")
    archive.close()

    assert first != second
    assert read_csv(first / "segments.csv")[0]["asr_text"] == "第一句"
    assert read_csv(second / "segments.csv")[0]["asr_text"] == "第二句"


def test_default_session_dir_can_be_overridden(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("FIRERED_RECORDER_DATA_DIR", str(tmp_path))
    assert default_session_dir() == tmp_path


def test_session_archive_persists_corrected_text(tmp_path: Path) -> None:
    archive = SessionArchive(tmp_path)
    session_dir = archive.start()
    archive.write(0, 1000, "嗯，今天下午三点开会。", "今天下午三点开会。")
    archive.close()
    row = read_csv(session_dir / "segments.csv")[0]
    assert row["asr_text"] == "嗯，今天下午三点开会。"
    assert row["corrected_text"] == "今天下午三点开会。"
