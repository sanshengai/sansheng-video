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
        self.assertEqual(shk.unicode_math_to_latex("((a+b)/2)²"), "((a+b)/2)^{2}")
        self.assertEqual(shk.unicode_math_to_latex("(0-(-3))²"), "(0-(-3))^{2}")
        self.assertEqual(shk.unicode_math_to_latex("(x²+1)³"), "(x^{2}+1)^{3}")
        self.assertEqual(shk.unicode_math_to_latex("H₂O"), "H_{2}O")
        self.assertEqual(shk.unicode_math_to_latex("SO₄²⁻"), "SO_{4}^{2-}")
        self.assertEqual(shk.unicode_math_to_latex("(mod 7)"), r"(\text{mod }\,7)")

    def test_tokenize_math_text_splits_prose_and_formulas(self):
        tokens = shk.tokenize_math_text("求 2²⁰²⁷ 除以 7，因为 (2³)⁶⁷⁵ 与 ((a+b)/2)² 满足 (mod 7) 且 H₂O 不变")
        tex_vals = [t["value"] for t in tokens if t["type"] == "tex"]
        self.assertEqual(
            tex_vals,
            ["2^{2027}", "(2^{3})^{675}", "((a+b)/2)^{2}", r"(\text{mod }\,7)", "H_{2}O"],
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
        self.assertNotIn("tpad=stop_mode=clone", plan[0]["vf"])
        self.assertIn("fps=30,trim=duration=31.149000", plan[0]["vf"])

        # Anti-examples & empty inputs must be rejected (including >0.35s tail freeze padding).
        with self.assertRaises(ValueError):
            shk.build_cfr_concat_plan([], check_files_exist=False)
        with self.assertRaises(ValueError):
            shk.build_cfr_concat_plan([{"id": "a1", "src": "a1.mp4", "duration": 0}], check_files_exist=False)
        with self.assertRaises(ValueError):
            shk.build_cfr_concat_plan([{"id": "a1", "src": "a1.mp4", "duration": 5}], pad_tail_s=1.5, check_files_exist=False)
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

    def test_cli_composite_dry_run_and_real_wav_encode(self):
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
        self.assertIn("-chunk_duration", data["command"])

        # WAV input in dry-run must encode to 48kHz AAC (never `-c:a copy`!)
        r_wav = subprocess.run(
            [
                sys.executable, str(SCRIPT), "composite",
                "--shell", "shell.mp4", "--stage", "stage.mp4",
                "--x", "120", "--y", "160",
                "--audio", "mix.wav", "--out", "out.mp4",
                "--start", "0.5", "--end", "12.0", "--dry-run",
            ],
            capture_output=True, text=True,
        )
        self.assertEqual(r_wav.returncode, 0, r_wav.stderr)
        wav_cmd = json.loads(r_wav.stdout)["command"]
        self.assertIn("overlay=x=120:y=160", json.loads(r_wav.stdout)["filter_complex"])
        self.assertIn("aac", wav_cmd)
        self.assertNotIn("copy", wav_cmd[wav_cmd.index("-c:a") : wav_cmd.index("-c:a") + 2])

        # Real physical composite with 24kHz WAV produces valid 48kHz AAC MP4 & rejects short act clip
        import export_web_delivery as ewd
        with tempfile.TemporaryDirectory() as td:
            tdp = Path(td)
            shell = tdp / "shell.mp4"
            stage = tdp / "stage.mp4"
            wav = tdp / "mix.wav"
            out = tdp / "final.mp4"
            subprocess.run([
                "ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "color=c=white:size=1920x1080:rate=30:duration=2.5",
                "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(shell),
            ], check=True)
            subprocess.run([
                "ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=1776x748:rate=30:duration=2.0",
                "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(stage),
            ], check=True)
            subprocess.run([
                "ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=24000:duration=2.5",
                "-c:a", "pcm_s16le", str(wav),
            ], check=True)
            shk.composite_hybrid(
                shell_mp4=shell, stage_mp4=stage, audio_path=wav, output_mp4=out,
                start_s=0.2, end_s=2.2, profile="speech", preset="fast",
            )
            errs, metrics = ewd.check_delivery_spec(out, profile_name="speech")
            self.assertEqual(errs, [], f"composite_hybrid output failed delivery spec: {errs}")
            self.assertEqual(metrics["audio_codec"], "aac")
            self.assertEqual(metrics["sample_rate"], 48000)

            # Negative: act clip 1.0s shorter than target duration must raise ValueError (no freeze padding)
            with self.assertRaisesRegex(ValueError, "禁止克隆尾帧"):
                shk.normalize_and_concat_acts(
                    [{"id": "short_act", "src": str(stage), "duration": 3.2}],
                    tdp / "merged.mp4",
                    tdp / "work",
                )


class VoiceTempoAndMoovCompactionTests(unittest.TestCase):
    def test_build_atempo_chain_and_rejects_invalid_speeds(self):
        self.assertEqual(shk.build_atempo_chain(1.0), "")
        self.assertEqual(shk.build_atempo_chain(1.10), "atempo=1.1000")
        self.assertEqual(shk.build_atempo_chain(1.18), "atempo=1.1800")
        self.assertEqual(shk.build_atempo_chain(2.5), "atempo=2.0000,atempo=1.2500")

        for bad in (0, -1.2, 0.49, 4.1, float("nan"), float("inf"), True):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                shk.build_atempo_chain(bad)

    def test_tune_voice_tempo_dry_run_and_cli_rejection(self):
        res = shk.tune_voice_tempo(Path("in.wav"), Path("out.wav"), speed=1.16, dry_run=True)
        self.assertEqual(res["atempo_chain"], "atempo=1.1600")
        self.assertIn("-af", res["command"])

        r_ok = subprocess.run(
            [sys.executable, str(SCRIPT), "tune-tempo", "in.wav", "-o", "out.wav", "--speed", "1.14", "--dry-run"],
            capture_output=True, text=True,
        )
        self.assertEqual(r_ok.returncode, 0, r_ok.stderr)
        self.assertEqual(json.loads(r_ok.stdout)["atempo_chain"], "atempo=1.1400")

        # Anti-example: speed out of safe bounds must fail CLI with non-zero exit code.
        r_bad = subprocess.run(
            [sys.executable, str(SCRIPT), "tune-tempo", "in.wav", "-o", "out.wav", "--speed", "5.0", "--dry-run"],
            capture_output=True, text=True,
        )
        self.assertEqual(r_bad.returncode, 1)

        # Anti-example: missing source file without dry-run must raise FileNotFoundError.
        with self.assertRaises(FileNotFoundError):
            shk.tune_voice_tempo(Path("/nonexistent/voice.wav"), Path("out.wav"), speed=1.12, dry_run=False)

    def test_compact_mp4_moov_dry_run_and_anti_examples(self):
        res = shk.compact_mp4_moov(Path("ep.mp4"), Path("ep.mp4"), chunk_duration_us=500000, dry_run=True)
        self.assertTrue(res["in_place"])
        self.assertIn("-chunk_duration", res["command"])
        self.assertIn("+faststart+use_metadata_tags", res["command"])

        r_ok = subprocess.run(
            [sys.executable, str(SCRIPT), "compact-moov", "in.mp4", "-o", "out.mp4", "--chunk-us", "500000", "--dry-run"],
            capture_output=True, text=True,
        )
        self.assertEqual(r_ok.returncode, 0, r_ok.stderr)
        self.assertEqual(json.loads(r_ok.stdout)["chunk_duration_us"], 500000)

        for bad_us in (0, -100, 99999, 20000000, True):
            with self.subTest(bad_us=bad_us), self.assertRaises(ValueError):
                shk.compact_mp4_moov(Path("in.mp4"), Path("out.mp4"), chunk_duration_us=bad_us, dry_run=True)

        with self.assertRaises(FileNotFoundError):
            shk.compact_mp4_moov(Path("/nonexistent/ep.mp4"), Path("out.mp4"), dry_run=False)


if __name__ == "__main__":
    unittest.main()
