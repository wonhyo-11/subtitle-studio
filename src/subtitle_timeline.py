"""Timeline-preserving subtitle split, validation, and SRT reassembly core.

Implements the Subtitle Studio translation-safety workflow:
1. Keep timestamps strictly separated from translation text (`timing` records).
2. Split lines into fixed-size `[id]...[/id]` blocks (`SPLIT_TRANSLATION_COUNT = 200`).
3. Validate returned translation blocks for missing, duplicate, unexpected, or empty IDs.
4. Reassemble valid `.srt` output strictly from the original preserved timestamps.
"""

from __future__ import annotations

import argparse
import json
import math
import re
from dataclasses import asdict, dataclass
from typing import Dict, Iterable, List, Sequence, Tuple

SPLIT_TRANSLATION_COUNT = 200

_TAG_PATTERN = re.compile(r"\[(\d+)\](.*?)\[/\1\]", re.DOTALL)


@dataclass(frozen=True)
class SubtitleEntry:
    """A single timed subtitle segment produced by ASR + forced alignment."""

    id: int
    start_sec: float
    end_sec: float
    text: str


@dataclass(frozen=True)
class TimingRecord:
    """Immutable timestamp record kept outside the LLM translation loop."""

    id: int
    start_sec: float
    end_sec: float


@dataclass(frozen=True)
class ValidationReport:
    """Structured result of checking translated `[id]...[/id]` blocks."""

    ok: bool
    expected_count: int
    parsed_count: int
    missing_ids: Tuple[int, ...]
    duplicate_ids: Tuple[int, ...]
    unexpected_ids: Tuple[int, ...]
    empty_ids: Tuple[int, ...]
    translations: Dict[int, str]
    malformed_blocks: Tuple[int, ...] = ()


def _check_timing(entry: SubtitleEntry | TimingRecord) -> None:
    if type(entry.id) is not int or entry.id < 1:
        raise ValueError("Subtitle IDs must be positive integers")
    if not (math.isfinite(entry.start_sec) and math.isfinite(entry.end_sec)
            and 0 <= entry.start_sec <= entry.end_sec):
        raise ValueError(f"Invalid interval for subtitle {entry.id}")


def _body(text: str) -> str:
    """Normalize line endings and prevent a blank line from starting a new cue."""
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if re.search(r"\n[ \t]*\n|\[/?\d+\]", text):
        raise ValueError("Reserved tag or blank line inside a subtitle")
    return text


def format_srt_timestamp(seconds: float) -> str:
    """Convert non-negative seconds into `HH:MM:SS,mmm` SRT format."""
    if not math.isfinite(seconds) or seconds < 0:
        raise ValueError(f"Timestamp must be non-negative, got {seconds}")
    total_ms = int(round(seconds * 1000))
    ms = total_ms % 1000
    total_sec = total_ms // 1000
    sec = total_sec % 60
    total_min = total_sec // 60
    minute = total_min % 60
    hour = total_min // 60
    return f"{hour:02d}:{minute:02d}:{sec:02d},{ms:03d}"


def make_tagged_block(entries: Sequence[SubtitleEntry]) -> str:
    """Format subtitle lines as `[id]text[/id]` without exposing timestamps."""
    return "\n".join(f"[{entry.id}]{entry.text}[/{entry.id}]" for entry in entries)


def split_for_translation(
    entries: Sequence[SubtitleEntry],
    chunk_size: int = SPLIT_TRANSLATION_COUNT,
) -> Tuple[List[TimingRecord], List[str]]:
    """Separate immutable timestamps and generate chunked translation blocks.

    Args:
        entries: Ordered subtitle entries with unique positive integer IDs.
        chunk_size: Maximum subtitle items per translation prompt block.

    Returns:
        Tuple of `(timing_records, tagged_blocks)`.
    """
    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive")

    seen_ids = set()
    timing_records: List[TimingRecord] = []
    for entry in entries:
        if entry.id in seen_ids:
            raise ValueError(f"Duplicate subtitle id in input: {entry.id}")
        _check_timing(entry)
        _body(entry.text)
        seen_ids.add(entry.id)
        timing_records.append(
            TimingRecord(id=entry.id, start_sec=entry.start_sec, end_sec=entry.end_sec)
        )

    blocks: List[str] = []
    for offset in range(0, len(entries), chunk_size):
        blocks.append(make_tagged_block(entries[offset : offset + chunk_size]))

    return timing_records, blocks


def parse_and_validate_translation(
    translated_blocks: Iterable[str],
    expected_ids: Sequence[int],
    *,
    allow_empty: bool = False,
) -> ValidationReport:
    """Parse `[id]...[/id]` translation output and verify structural integrity."""
    expected_set = set(expected_ids)
    if len(expected_set) != len(expected_ids) or any(type(i) is not int or i < 1 for i in expected_ids):
        raise ValueError("Expected IDs must be unique positive integers")
    malformed = set()
    translations: Dict[int, str] = {}
    duplicates: List[int] = []
    unexpected: List[int] = []
    empty_ids: List[int] = []

    for number, block in enumerate(translated_blocks, start=1):
        end = 0
        for match in _TAG_PATTERN.finditer(block):
            if block[end:match.start()].strip():
                malformed.add(number)
            end = match.end()
            try:
                item_id = int(match.group(1))
                translated_text = _body(match.group(2))
            except ValueError:
                malformed.add(number)
                continue

            if item_id not in expected_set:
                if item_id not in unexpected:
                    unexpected.append(item_id)
                continue

            if item_id in translations:
                if item_id not in duplicates:
                    duplicates.append(item_id)
                continue

            translations[item_id] = translated_text
            if not translated_text:
                empty_ids.append(item_id)

        if block[end:].strip() or not end:
            malformed.add(number)

    missing = [item_id for item_id in expected_ids if item_id not in translations]
    ok = (
        not missing
        and not malformed
        and not duplicates
        and not unexpected
        and (allow_empty or not empty_ids)
    )

    return ValidationReport(
        ok=ok,
        expected_count=len(expected_ids),
        parsed_count=len(translations),
        missing_ids=tuple(missing),
        duplicate_ids=tuple(duplicates),
        unexpected_ids=tuple(unexpected),
        empty_ids=tuple(empty_ids),
        translations=translations,
        malformed_blocks=tuple(sorted(malformed)),
    )


def build_srt_from_timing_and_translation(
    timing_records: Sequence[TimingRecord],
    translations: Dict[int, str],
) -> str:
    """Reassemble final SRT text strictly from preserved timing records."""
    ids = {r.id for r in timing_records}
    if len(ids) != len(timing_records) or set(translations) - ids:
        raise ValueError("Duplicate timing or unexpected translation ID")
    missing = [rec.id for rec in timing_records if rec.id not in translations]
    if missing:
        raise ValueError(f"Missing translations for subtitle IDs: {missing}")

    srt_blocks: List[str] = []
    for seq_no, rec in enumerate(timing_records, start=1):
        _check_timing(rec)
        start_ts = format_srt_timestamp(rec.start_sec)
        end_ts = format_srt_timestamp(rec.end_sec)
        text = _body(translations[rec.id])
        if not text:
            raise ValueError(f"Empty translation for subtitle {rec.id}")
        srt_blocks.append(f"{seq_no}\n{start_ts} --> {end_ts}\n{text}")

    return "\n\n".join(srt_blocks) + ("\n" if srt_blocks else "")


def checked_srt(timing_records: Sequence[TimingRecord], translated_blocks: Iterable[str]) -> str:
    """Only emit SRT after the entire translated response passes validation."""
    report = parse_and_validate_translation(translated_blocks, [r.id for r in timing_records])
    if not report.ok:
        raise ValueError(
            f"Invalid translation: missing={report.missing_ids}, duplicate={report.duplicate_ids}, "
            f"unexpected={report.unexpected_ids}, empty={report.empty_ids}, "
            f"malformed blocks={report.malformed_blocks}"
        )
    return build_srt_from_timing_and_translation(timing_records, report.translations)


def run_demo() -> None:
    """Run a self-contained demonstration of split -> validate -> reassemble."""
    sample_entries = [
        SubtitleEntry(id=1, start_sec=1.25, end_sec=3.80, text="聞こえますか？"),
        SubtitleEntry(id=2, start_sec=4.10, end_sec=7.45, text="BGMが大きくて\n少し聞き取りにくいですね。"),
        SubtitleEntry(id=3, start_sec=8.00, end_sec=10.50, text="音声分離を使えば大丈夫です。"),
    ]

    timing_records, blocks = split_for_translation(sample_entries, chunk_size=2)
    print("=== Preserved Timing JSON ===")
    print(json.dumps([asdict(rec) for rec in timing_records], ensure_ascii=False, indent=2))
    print("\n=== Generated Translation Blocks (chunk_size=2) ===")
    for idx, block in enumerate(blocks, start=1):
        print(f"-- Block {idx} --\n{block}")

    simulated_translation = [
        "[1]들리시나요?[/1]\n[2]배경음이 커서\n조금 듣기 어렵네요.[/2]",
        "[3]음성 분리를 쓰면 괜찮습니다.[/3]",
    ]
    report = parse_and_validate_translation(
        simulated_translation,
        expected_ids=[rec.id for rec in timing_records],
    )
    print(f"\n=== Validation OK: {report.ok} ({report.parsed_count}/{report.expected_count}) ===")
    print("\n=== Reassembled SRT ===")
    print(checked_srt(timing_records, simulated_translation))


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Subtitle Studio timeline-preserving translation core."
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Run a built-in split, validation, and SRT reassembly demonstration.",
    )
    args = parser.parse_args()
    if args.demo:
        run_demo()
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
