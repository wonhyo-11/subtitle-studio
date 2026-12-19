import unittest
from src.subtitle_timeline import (
    TimingRecord, checked_srt, parse_and_validate_translation, split_for_translation, SubtitleEntry,
)


class IntegrityTests(unittest.TestCase):
    def test_stray_and_broken_tags(self):
        for block in ["[1]ok[/1] extra", "[1]ok[/1][2]bad[/3]", "[1]ok[2]nested[/2][/1]"]:
            report = parse_and_validate_translation([block], [1])
            self.assertFalse(report.ok)
            self.assertEqual(report.malformed_blocks, (1,))

    def test_invalid_intervals_and_ids(self):
        for i, start, end in [(0, 0, 1), (1, -1, 2), (1, float("nan"), 1), (1, 0, float("inf"))]:
            with self.assertRaises(ValueError):
                split_for_translation([SubtitleEntry(i, start, end, "text")])

    def test_no_partial_output(self):
        for block in ["[1]A[/1][1]B[/1]", "[1]A\r\n\r\nB[/1]", "[1]A[/1][", "[1] [/1]"]:
            with self.assertRaises(ValueError):
                checked_srt([TimingRecord(1, 0, 1)], [block])

    def test_restores_order_and_preserves_multiline(self):
        text = checked_srt([TimingRecord(1, 0, 1), TimingRecord(2, 1, 2)],
                           ["[2]last[/2]\r\n[1]first\r\nline[/1]"])
        self.assertEqual(text, "1\n00:00:00,000 --> 00:00:01,000\nfirst\nline\n\n"
                               "2\n00:00:01,000 --> 00:00:02,000\nlast\n")
