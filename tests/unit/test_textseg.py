from __future__ import annotations

from firered_recorder.textseg import refine_segments


def test_short_pause_without_terminal_punctuation_merges() -> None:
    lines = refine_segments(
        [
            {"start_ms": 0, "end_ms": 1000, "text": "我哋下個sprint"},
            {"start_ms": 1100, "end_ms": 2400, "text": "focus喺payment。"},
        ]
    )
    assert len(lines) == 1
    assert lines[0].text == "我哋下個sprint focus喺payment。"


def test_terminal_punctuation_prevents_merge() -> None:
    lines = refine_segments(
        [
            {"start_ms": 0, "end_ms": 1000, "text": "第一句。"},
            {"start_ms": 1100, "end_ms": 2400, "text": "第二句。"},
        ]
    )
    assert [line.text for line in lines] == ["第一句。", "第二句。"]


def test_multiple_sentences_are_split() -> None:
    lines = refine_segments(
        [{"start_ms": 0, "end_ms": 4000, "text": "第一句。第二句！第三句？"}]
    )
    assert [line.text for line in lines] == ["第一句。", "第二句！", "第三句？"]
    assert lines[0].start_ms == 0
    assert lines[-1].end_ms == 4000


def test_long_merge_is_blocked() -> None:
    lines = refine_segments(
        [
            {"start_ms": 0, "end_ms": 15000, "text": "很长的一句"},
            {"start_ms": 15100, "end_ms": 30000, "text": "继续"},
        ],
        max_merge_ms=20000,
    )
    assert len(lines) == 2


def test_short_gap_merges_even_with_punctuation() -> None:
    lines = refine_segments(
        [
            {"start_ms": 0, "end_ms": 2200, "text": "我哋下個sprint，"},
            {"start_ms": 2600, "end_ms": 4200, "text": "focus喺payment。"},
        ]
    )
    assert len(lines) == 1
    assert lines[0].text == "我哋下個sprint， focus喺payment。"


def test_strong_sentence_break_still_splits_display() -> None:
    lines = refine_segments(
        [
            {"start_ms": 0, "end_ms": 2000, "text": "今日天氣好。"},
            {"start_ms": 2400, "end_ms": 4000, "text": "我哋出去行下。"},
        ]
    )
    assert [line.text for line in lines] == ["今日天氣好。", "我哋出去行下。"]
