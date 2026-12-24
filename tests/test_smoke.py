# -*- coding: utf-8 -*-
"""冒烟单元测试：python -m unittest discover -s tests -v"""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from video_auto_editor.models import parse_time, load_storyboard, parse_srt, write_srt
from video_auto_editor.engine import timeline
from video_auto_editor.models import Shot


class TestParse(unittest.TestCase):
    def test_parse_time(self):
        self.assertEqual(parse_time("6"), 6.0)
        self.assertEqual(parse_time("01:30"), 90.0)
        self.assertAlmostEqual(parse_time("00:01:02.500"), 62.5)
        self.assertIsNone(parse_time(""))
        self.assertEqual(parse_time(None, 0.0), 0.0)

    def test_storyboard_csv_chinese_headers(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "sb.csv"
            p.write_text("镜头编号,顺序,素材文件,起始,结束,转场\n"
                         "02,2,b.mp4,0,5,fade\n01,1,a.mp4,1,4,cut\n",
                         encoding="utf-8-sig")
            shots = load_storyboard(p)
            self.assertEqual([s.shot_id for s in shots], ["01", "02"])
            self.assertEqual(shots[0].dur, 3.0)
            self.assertEqual(shots[1].transition, "fade")

    def test_srt_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "s.srt"
            write_srt([{"start": 0.1, "end": 2.9, "text": "你好"}], p)
            entries = parse_srt(p)
            self.assertEqual(len(entries), 1)
            self.assertEqual(entries[0]["text"], "你好")
            self.assertAlmostEqual(entries[0]["end"], 2.9, places=2)

    def test_timeline_xfade_overlap(self):
        shots = [Shot("01", 1, "a.mp4", 0, 3),
                 Shot("02", 2, "b.mp4", 0, 3, transition="fade",
                      transition_duration=0.5),
                 Shot("03", 3, "c.mp4", 0, 3)]
        rows, total = timeline(shots)
        self.assertEqual(total, 8.5)
        self.assertEqual(rows[1]["out_start"], 2.5)


if __name__ == "__main__":
    unittest.main()
