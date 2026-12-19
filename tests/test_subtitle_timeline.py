"""Unit tests for the Subtitle Studio timeline-preserving translation core."""

import unittest

from src.subtitle_timeline import (
    SPLIT_TRANSLATION_COUNT,
    SubtitleEntry,
    build_srt_from_timing_and_translation,
    format_srt_timestamp,
    parse_and_validate_translation,
    split_for_translation,
)


class SubtitleTimelineTests(unittest.TestCase):
    def test_format_srt_timestamp_precision(self) -> None:
        self.assertEqual(format_srt_timestamp(0.0), "00:00:00,000")
        self.assertEqual(format_srt_timestamp(65.432), "00:01:05,432")
        self.assertEqual(format_srt_timestamp(3661.9994), "01:01:01,999")
        with self.assertRaises(ValueError):
            format_srt_timestamp(-0.1)

    def test_split_respects_default_200_chunk_boundary_and_short_tail(self) -> None:
        entries = [
            SubtitleEntry(id=i, start_sec=float(i), end_sec=float(i) + 0.8, text=f"line {i}")
            for i in range(1, SPLIT_TRANSLATION_COUNT + 3)
        ]
        timing, blocks = split_for_translation(entries)
        self.assertEqual(len(timing), SPLIT_TRANSLATION_COUNT + 2)
        self.assertEqual(len(blocks), 2)
        self.assertIn("[1]line 1[/1]", blocks[0])
        self.assertIn(f"[{SPLIT_TRANSLATION_COUNT}]line {SPLIT_TRANSLATION_COUNT}[/{SPLIT_TRANSLATION_COUNT}]", blocks[0])
        self.assertEqual(
            blocks[1],
            f"[{SPLIT_TRANSLATION_COUNT + 1}]line {SPLIT_TRANSLATION_COUNT + 1}[/{SPLIT_TRANSLATION_COUNT + 1}]\n"
            f"[{SPLIT_TRANSLATION_COUNT + 2}]line {SPLIT_TRANSLATION_COUNT + 2}[/{SPLIT_TRANSLATION_COUNT + 2}]",
        )

    def test_split_rejects_invalid_timestamps_and_duplicate_ids(self) -> None:
        with self.assertRaises(ValueError):
            split_for_translation([SubtitleEntry(id=1, start_sec=5.0, end_sec=4.0, text="bad")])
        with self.assertRaises(ValueError):
            split_for_translation(
                [
                    SubtitleEntry(id=1, start_sec=1.0, end_sec=2.0, text="a"),
                    SubtitleEntry(id=1, start_sec=2.0, end_sec=3.0, text="b"),
                ]
            )

    def test_validation_detects_missing_duplicate_unexpected_and_empty_ids(self) -> None:
        blocks = [
            "[1]첫 줄[/1]\n[1]중복 줄[/1]\n[2]   [/2]\n[99]없는 번호[/99]"
        ]
        report = parse_and_validate_translation(blocks, expected_ids=[1, 2, 3])
        self.assertFalse(report.ok)
        self.assertEqual(report.missing_ids, (3,))
        self.assertEqual(report.duplicate_ids, (1,))
        self.assertEqual(report.unexpected_ids, (99,))
        self.assertEqual(report.empty_ids, (2,))

    def test_multiline_translation_and_strict_timestamp_preservation(self) -> None:
        entries = [
            SubtitleEntry(id=1, start_sec=10.5, end_sec=12.25, text="A\nB"),
            SubtitleEntry(id=2, start_sec=13.0, end_sec=15.75, text="C"),
        ]
        timing, _ = split_for_translation(entries, chunk_size=200)
        # Even if model output mentions a bogus timestamp inside the text,
        # the SRT timing header must remain strictly bound to timing_records.
        translated = [
            "[1]첫째 줄\n둘째 줄[/1]\n[2]시간표는 건드리지 않음[/2]"
        ]
        report = parse_and_validate_translation(translated, expected_ids=[1, 2])
        self.assertTrue(report.ok)

        srt = build_srt_from_timing_and_translation(timing, report.translations)
        expected_srt = (
            "1\n00:00:10,500 --> 00:00:12,250\n첫째 줄\n둘째 줄\n\n"
            "2\n00:00:13,000 --> 00:00:15,750\n시간표는 건드리지 않음\n"
        )
        self.assertEqual(srt, expected_srt)

    def test_build_srt_raises_if_translation_missing(self) -> None:
        entries = [SubtitleEntry(id=1, start_sec=0.0, end_sec=1.0, text="hi")]
        timing, _ = split_for_translation(entries)
        with self.assertRaises(ValueError):
            build_srt_from_timing_and_translation(timing, {})


if __name__ == "__main__":
    unittest.main()
