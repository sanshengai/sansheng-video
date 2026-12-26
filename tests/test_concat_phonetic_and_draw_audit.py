#!/usr/bin/env python3
"""Four-quadrant unit tests (positive, negative, empty, boundary) for v4.10.0 structural gates:
1. `conform.check_concat_slot_boundary`
2. `check_readability.check_phonetic_leak`
3. `render_overlay.audit_imperative_draw_calls` & `audit_frame_renderer`
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import check_readability as cr  # noqa: E402
import conform  # noqa: E402
import render_overlay as ro  # noqa: E402


class TestConcatSlotBoundary(unittest.TestCase):
    def test_unslotted_passes_any_range(self) -> None:
        res = conform.check_concat_slot_boundary(8.5, 14.2, slot_duration_s=None, fps=24.0)
        self.assertTrue(res["safe"])
        self.assertEqual(res["code"], "UNSLOTTED")

    def test_valid_single_slot_passes(self) -> None:
        # Frames [1032, 1192) inside slot #4 [960, 1200) @ 24fps (10.0s slots)
        res = conform.check_concat_slot_boundary(43.0, 1192 / 24.0, slot_duration_s=10.0, fps=24.0)
        self.assertTrue(res["safe"])
        self.assertEqual(res["slot_index"], 4)

    def test_exact_slot_end_boundary_passes_without_false_positive(self) -> None:
        # Boundary case: [40.0s, 50.0s) == frames [960, 1200), last included frame is 1199 (still slot 4!)
        res = conform.check_concat_slot_boundary(40.0, 50.0, slot_duration_s=10.0, fps=24.0)
        self.assertTrue(res["safe"])
        self.assertEqual(res["slot_index"], 4)

    def test_straddling_slot_seam_rejected(self) -> None:
        # Negative case: frames [1032, 1212) crosses f=1200 (50.0s) by 12 frames
        res = conform.check_concat_slot_boundary(43.0, 50.5, slot_duration_s=10.0, fps=24.0)
        self.assertFalse(res["safe"])
        self.assertEqual(res["code"], "CONCAT_SLOT_BOUNDARY_CROSS")

    def test_empty_or_invalid_inputs_rejected(self) -> None:
        self.assertFalse(conform.check_concat_slot_boundary(None, 5.0, slot_duration_s=10.0)["safe"])
        self.assertFalse(conform.check_concat_slot_boundary(5.0, 4.0, slot_duration_s=10.0)["safe"])
        self.assertFalse(conform.check_concat_slot_boundary(1.0, 3.0, slot_duration_s=0.0)["safe"])


class TestPhoneticLeakCheck(unittest.TestCase):
    def test_empty_timeline_safe(self) -> None:
        self.assertEqual(cr.check_phonetic_leak({}), [])
        self.assertEqual(cr.check_phonetic_leak(None), [])

    def test_clean_dual_track_passes_even_with_shared_common_chars(self) -> None:
        # Legal boundary: display_text uses canonical classical characters while say substitutes homophones,
        # and caption uses canonical display_text (even containing shared characters like '水' or '公').
        tl = {
            "events": [
                {
                    "id": "e1",
                    "start": 1.0,
                    "end": 5.0,
                    "display_text": "雨我公田，山气见朝隮。",
                    "say": "玉我公田，山气见招机。",
                    "caption": "雨我公田，山气见朝隮",
                }
            ]
        }
        self.assertEqual(cr.check_phonetic_leak(tl), [])

    def test_leaked_tts_homophone_in_caption_rejected(self) -> None:
        tl = {
            "events": [
                {
                    "id": "e1",
                    "start": 2.5,
                    "end": 6.0,
                    "display_text": "观测心宿二与朝隮于西",
                    "say": "观测心秀二与招机于西",
                    "caption": "观测心秀二与朝隮于西",
                }
            ]
        }
        notices = cr.check_phonetic_leak(tl)
        self.assertGreaterEqual(len(notices), 1)
        self.assertEqual(notices[0]["kind"], "注音词上屏")


class TestImperativeDrawAuditor(unittest.TestCase):
    def test_empty_records_and_invalid_inputs(self) -> None:
        self.assertEqual(ro.audit_imperative_draw_calls([]), [])
        with self.assertRaises(ValueError):
            ro.audit_imperative_draw_calls("not-a-list")  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            ro.audit_frame_renderer(None)

    def test_clean_stacked_lines_pass(self) -> None:
        # Legal boundary: two stacked centered lines with slight 4% vertical box touch <= 10%
        recs = [
            {"text": "上行主标题", "box": [600, 720, 1320, 760]},
            {"text": "下行补充说明注脚", "box": [540, 759, 1380, 798]},
        ]
        self.assertEqual(ro.audit_imperative_draw_calls(recs), [])

    def test_duplicate_loop_draw_and_overlap_and_edge_clip_caught(self) -> None:
        recs = [
            {"text": "每一圈都平分", "box": [620, 780, 1300, 816]},
            {"text": "每一圈都平分", "box": [620, 780, 1300, 816]},  # loop triple/double draw!
            {"text": "地心", "box": [1360, 718, 1430, 752]},
            {"text": "低斜冬日把影差放大三倍", "box": [1160, 730, 1680, 766]},  # overlaps 地心!
            {"text": "右栏贴边长注脚", "box": [1280, 740, 1915, 774]},  # 5px from 1920 edge!
        ]
        issues = ro.audit_imperative_draw_calls(recs)
        codes = {i["code"] for i in issues}
        self.assertIn("DUPLICATE_LOOP_DRAW", codes)
        self.assertIn("TEXT_BOX_OVERLAP", codes)
        self.assertIn("EDGE_MARGIN_CLIP", codes)

    def test_cache_buffer_mutation_caught(self) -> None:
        shared_cached_canvas = np.zeros((64, 64, 3), dtype=np.uint8)

        def buggy_renderer(u: float, rec: list[dict]) -> np.ndarray:
            # Mutates shared buffer in-place without .copy()!
            shared_cached_canvas[10:20, 10:20] = np.minimum(255, shared_cached_canvas[10:20, 10:20] + 40)
            rec.append({"text": "标题", "box": [100, 100, 400, 140]})
            return shared_cached_canvas

        issues = ro.audit_frame_renderer(buggy_renderer, sample_progress=(0.5,))
        self.assertTrue(any(i["code"] == "CACHE_BUFFER_MUTATION" for i in issues))


if __name__ == "__main__":
    unittest.main()
