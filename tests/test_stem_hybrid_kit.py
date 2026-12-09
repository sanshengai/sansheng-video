import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/stem_hybrid_kit.py"
sys.path.insert(0, str(ROOT / "scripts"))
import stem_hybrid_kit as shk


class UnicodeMathGateTests(unittest.TestCase):
    def test_unicode_math_to_latex_handles_powers_nested_negative_and_chemistry(self):
        self.assertEqual(shk.unicode_math_to_latex("2²⁰²⁷"), "2^{2027}")
        self.assertEqual(shk.unicode_math_to_latex("(2³)⁶⁷⁵"), "(2^{3})^{675}")
        self.assertEqual(shk.unicode_math_to_latex("(-1)²⁰²⁷"), "(-1)^{2027}")
        self.assertEqual(shk.unicode_math_to_latex("H₂O"), "H_{2}O")
        self.assertEqual(shk.unicode_math_to_latex("SO₄²⁻"), "SO_{4}^{2-}")
        self.assertEqual(shk.unicode_math_to_latex("(mod 7)"), r"(\text{mod }\,7)")

    def test_tokenize_math_text_splits_prose_and_formulas(self):
        tokens = shk.tokenize_math_text("求 2²⁰²⁷ 除以 7，因为 (2³)⁶⁷⁵ 满足 (mod 7) 且 H₂O 不变")
        tex_vals = [t["value"] for t in tokens if t["type"] == "tex"]
        self.assertEqual(
            tex_vals,
            ["2^{2027}", "(2^{3})^{675}", r"(\text{mod }\,7)", "H_{2}O"],
        )
        self.assertEqual(shk.tokenize_math_text(""), [])

    def test_lint_rejects_bare_unicode_superscripts_and_empty_input(self):
        # Clean HTML using KaTeX passes with zero findings.
        clean_html = '<div class="sub">因为 <span class="katex">2^{2027}</span> 满足同余</div>'
        self.assertEqual(shk.check_unicode_math_scripts(clean_html), [])

        # HTML comments are ignored by default.
        comment_only = "<!-- 旧稿 2²⁰²⁷ 注释 -->\n<div>纯中文与 LaTeX 2^{2027}</div>"
        self.assertEqual(shk.check_unicode_math_scripts(comment_only), [])

        # Anti-example: bare Unicode superscript must be flagged with exact line & LaTeX suggestion.
        bad_html = "<div>第一行正常</div>\n<div>求 2²⁰²⁷ 与 v₀ 的值</div>"
        findings = shk.check_unicode_math_scripts(bad_html)
        self.assertEqual(len(findings), 2)
        self.assertEqual(findings[0].line, 2)
        self.assertEqual(findings[0].token, "2²⁰²⁷")
        self.assertEqual(findings[0].suggested_latex, "2^{2027}")
        self.assertEqual(findings[1].suggested_latex, "v_{0}")

        # Empty input must be rejected.
        with self.assertRaises(ValueError):
            shk.check_unicode_math_scripts("   \n  ")

    def test_cli_lint_unicode_exit_codes(self):
        with tempfile.TemporaryDirectory() as td:
            good_f = Path(td) / "good.html"
            bad_f = Path(td) / "bad.html"
            empty_f = Path(td) / "empty.html"
            good_f.write_text("<p>2^{2027} = 4</p>", encoding="utf-8")
            bad_f.write_text("<p>2²⁰²⁷ = 4</p>", encoding="utf-8")
            empty_f.write_text("   ", encoding="utf-8")

            r_ok = subprocess.run([sys.executable, str(SCRIPT), "lint-unicode", str(good_f)], capture_output=True, text=True)
            self.assertEqual(r_ok.returncode, 0, r_ok.stderr)

            r_bad = subprocess.run([sys.executable, str(SCRIPT), "lint-unicode", str(bad_f)], capture_output=True, text=True)
            self.assertEqual(r_bad.returncode, 1)
            payload = json.loads(r_bad.stdout)
            self.assertFalse(payload["ok"])
            self.assertEqual(payload["files"][0]["findings"][0]["suggested_latex"], "2^{2027}")

            r_empty = subprocess.run([sys.executable, str(SCRIPT), "lint-unicode", str(empty_f)], capture_output=True, text=True)
            self.assertEqual(r_empty.returncode, 1)


class ManimGXInspectGateTests(unittest.TestCase):
    def test_accepts_zero_problems_and_benign_single_stroke_cjk(self):
        clean_log = "scene.mp4  19.85 s, 1776x748 at 30 fps\nlayout: no problems in 11 samples\n"
        res = shk.check_manimgx_layout_output(clean_log)
        self.assertTrue(res["ok"])
        self.assertEqual(res["blocking_count"], 0)

        cjk_only = (
            "layout: 1 problem\n"
            "  [1] t=1.0–15.0s (scene.py:89)  clock[1] (Text '一'): text is 6 px tall at 1080p\n"
        )
        res2 = shk.check_manimgx_layout_output(cjk_only)
        self.assertTrue(res2["ok"])
        self.assertEqual(res2["ignored_count"], 1)

        # Strict mode rejects even single-stroke notice.
        res_strict = shk.check_manimgx_layout_output(cjk_only, ignore_single_stroke_cjk=False)
        self.assertFalse(res_strict["ok"])

    def test_rejects_real_overlap_and_empty_or_unrecognized_log(self):
        bad_log = (
            "layout: 2 problems\n"
            "  [1] t=12.2–15.4s (scene.py:89)  digits (Text '...') and err (Text 'OVERFLOW'): texts overlap\n"
            "  [2] t=19.8–31.1s (scene.py:89)  clock[1] (Text '一'): text is 6 px tall at 1080p\n"
        )
        res = shk.check_manimgx_layout_output(bad_log)
        self.assertFalse(res["ok"])
        self.assertEqual(res["blocking_count"], 1)
        self.assertEqual(res["ignored_count"], 1)

        # Empty log or missing layout summary must raise ValueError.
        for bad_input in ("", "   \n", "random stdout with no layout block"):
            with self.subTest(bad_input=bad_input), self.assertRaises(ValueError):
                shk.check_manimgx_layout_output(bad_input)


class CfrAndOverlayPlannerTests(unittest.TestCase):
    def test_cfr_concat_plan_validates_and_rejects_bad_inputs(self):
        plan = shk.build_cfr_concat_plan(
            [
                {"id": "act1", "src": "a1.mp4", "duration": 31.149},
                {"id": "act2", "src": "a2.mp4", "duration": 74.679},
            ],
            fps=30,
            check_files_exist=False,
        )
        self.assertEqual(len(plan), 2)
        self.assertIn("tpad=stop_mode=clone", plan[0]["vf"])
        self.assertIn("fps=30,trim=duration=31.149000", plan[0]["vf"])

        # Anti-examples & empty inputs must be rejected.
        with self.assertRaises(ValueError):
            shk.build_cfr_concat_plan([], check_files_exist=False)
        with self.assertRaises(ValueError):
            shk.build_cfr_concat_plan([{"id": "a1", "src": "a1.mp4", "duration": 0}], check_files_exist=False)
        with self.assertRaises(ValueError):
            shk.build_cfr_concat_plan(
                [{"id": "dup", "src": "a.mp4", "duration": 5}, {"id": "dup", "src": "b.mp4", "duration": 5}],
                check_files_exist=False,
            )

    def test_overlay_filter_validates_viewport_and_timing(self):
        fc = shk.build_overlay_filter(
            shell_size=(1920, 1080),
            stage_size=(1776, 748),
            offset=(72, 112),
            start_s=3.8,
            end_s=282.8,
        )
        self.assertIn("setpts=PTS+3.800/TB", fc)
        self.assertIn("overlay=x=72:y=112:enable='between(t,3.800,282.800)':eof_action=pass", fc)

        # Anti-examples: out-of-bounds viewport, odd stage width, inverted time window.
        with self.assertRaisesRegex(ValueError, "越界"):
            shk.build_overlay_filter(shell_size=(1920, 1080), stage_size=(1800, 748), offset=(200, 112), start_s=0, end_s=10)
        with self.assertRaisesRegex(ValueError, "偶数"):
            shk.build_overlay_filter(shell_size=(1920, 1080), stage_size=(1775, 748), offset=(72, 112), start_s=0, end_s=10)
        with self.assertRaisesRegex(ValueError, "时间窗口"):
            shk.build_overlay_filter(shell_size=(1920, 1080), stage_size=(1776, 748), offset=(72, 112), start_s=10, end_s=10)

    def test_cli_composite_dry_run(self):
        r = subprocess.run(
            [
                sys.executable, str(SCRIPT), "composite",
                "--shell", "shell.mp4",
                "--stage", "stage.mp4",
                "--audio", "mix.m4a",
                "-o", "out.mp4",
                "--start", "3.8", "--end", "282.8",
                "--dry-run",
            ],
            capture_output=True, text=True,
        )
        self.assertEqual(r.returncode, 0, r.stderr)
        data = json.loads(r.stdout)
        self.assertTrue(data["dry_run"])
        self.assertIn("overlay=x=72:y=112", data["filter_complex"])


if __name__ == "__main__":
    unittest.main()
