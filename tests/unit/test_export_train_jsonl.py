from __future__ import annotations

import csv
import importlib.util
import json
from pathlib import Path
from types import ModuleType

import soundfile as sf

ROOT = Path(__file__).resolve().parents[2]
_SPEC = importlib.util.spec_from_file_location(
    "export_train_jsonl", ROOT / "scripts" / "export_train_jsonl.py"
)
assert _SPEC and _SPEC.loader
_MODULE = importlib.util.module_from_spec(_SPEC)
assert isinstance(_MODULE, ModuleType)
_SPEC.loader.exec_module(_MODULE)


def test_export_only_approved_rows(tmp_path: Path) -> None:
    session = tmp_path / "20261128-220000-abcdef"
    session.mkdir()
    sf.write(
        str(session / "audio.flac"),
        [0.0] * 1600,
        16000,
        format="FLAC",
        subtype="PCM_16",
    )
    with (session / "segments.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(
            handle,
            fieldnames=["start_ms", "end_ms", "asr_text", "corrected_text", "review_status"],
        )
        writer.writeheader()
        writer.writerow(
            {
                "start_ms": 0,
                "end_ms": 1000,
                "asr_text": "原文",
                "corrected_text": "校对文本",
                "review_status": "approved",
            }
        )
        writer.writerow(
            {
                "start_ms": 1000,
                "end_ms": 2000,
                "asr_text": "未校对",
                "corrected_text": "",
                "review_status": "pending",
            }
        )

    assert _MODULE.main([str(session)]) == 0
    lines = (session / "train.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    row = json.loads(lines[0])
    assert row["text"] == "校对文本"
    assert row["asr_text"] == "原文"
    assert row["audio"].endswith("audio.flac")
