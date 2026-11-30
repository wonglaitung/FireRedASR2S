from __future__ import annotations

import re
from dataclasses import dataclass

_TERMINAL = ("。", "！", "？", "!", "?")
_SPLIT_RE = re.compile(r"(?<=[。！？!?])\s*")


@dataclass
class RefinedLine:
    start_ms: int
    end_ms: int
    text: str


def _join_text(left: str, right: str) -> str:
    if left and right and (left[-1].isascii() or right[0].isascii()):
        return f"{left} {right}"
    return f"{left}{right}"


def _split_line(line: RefinedLine) -> list[RefinedLine]:
    parts = [part.strip() for part in _SPLIT_RE.split(line.text) if part.strip()]
    if len(parts) <= 1:
        return [line]
    total = sum(len(part) for part in parts)
    duration = max(0, line.end_ms - line.start_ms)
    cursor = line.start_ms
    out: list[RefinedLine] = []
    for index, part in enumerate(parts):
        if index == len(parts) - 1:
            end = line.end_ms
        else:
            width = round(duration * len(part) / total) if total else 0
            end = min(line.end_ms, cursor + width)
        out.append(RefinedLine(cursor, end, part))
        cursor = end
    return out


def refine_segments(
    segments: list[dict],
    merge_gap_ms: int = 1200,
    max_merge_ms: int = 20000,
) -> list[RefinedLine]:
    """Merge fragments with short pauses, then split at sentence punctuation.

    This is display/post-processing only. The raw CSV remains one row per ASR
    final so training timestamps stay unchanged.
    """
    merged: list[RefinedLine] = []
    for item in segments:
        text = str(item.get("text", "")).strip()
        if not text:
            continue
        start = int(item.get("start_ms", 0))
        end = int(item.get("end_ms", start))
        current = RefinedLine(start, end, text)
        if merged:
            previous = merged[-1]
            gap = start - previous.end_ms
            if (
                gap <= merge_gap_ms
                and not previous.text.endswith(_TERMINAL)
                and end - previous.start_ms <= max_merge_ms
            ):
                previous.text = _join_text(previous.text, current.text)
                previous.end_ms = max(previous.end_ms, end)
                continue
        merged.append(current)
    refined: list[RefinedLine] = []
    for line in merged:
        refined.extend(_split_line(line))
    return refined
