"""Four-quadrant tests for frame-cadence stutter guard (conform.py & qa_delivery.py):
  1) Smooth native 30fps moving video passes cleanly (dup_ratio <= 0.02)
  2) Negative anti-example: 24fps moving clip naively duplicated via fps=30 is rejected
  3) Empty / missing input fails closed
  4) Easy-to-misjudge valid edge case: intentional static title/slide card is NOT misflagged as stutter
"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import conform
import qa_delivery as qa

FFMPEG = shutil.which("ffmpeg")
try:
    import numpy  # noqa: F401
    HAS_NUMPY = True
except ImportError:
    HAS_NUMPY = False


def test_conform_fps_cadence_guard() -> None:
    # 1) Same or down-matching fps is safe
    assert conform.check_fps_cadence_safe(24.0, 24)["safe"] is True
    assert conform.check_fps_cadence_safe(30.0, 30)["safe"] is True
    assert conform.check_fps_cadence_safe(30.0, 24)["safe"] is True

    # 2) Upsampling 24 -> 30fps via naive FFmpeg fps filter is flagged
    r = conform.check_fps_cadence_safe(24.0, 30)
    assert r["safe"] is False
    assert r["code"] == "NAIVE_FPS_DUPLICATION"
    assert "20.0%" in r["warning"]

    # 3) Invalid / zero fps fails closed
    assert conform.check_fps_cadence_safe(0.0, 30)["safe"] is False
    assert conform.check_fps_cadence_safe(24.0, 0)["safe"] is False


@pytest.mark.skipif(not FFMPEG or not HAS_NUMPY, reason="ffmpeg and numpy required")
def test_qa_delivery_cadence_stutter_four_quadrants(tmp_path: Path) -> None:
    # 3) Missing / empty file fails closed
    missing = qa.measure_cadence_stutter(tmp_path / "does_not_exist.mp4")
    assert missing["checked"] is False
    assert missing["stutter_detected"] is True

    empty = tmp_path / "empty.mp4"
    empty.write_bytes(b"")
    assert qa.measure_cadence_stutter(empty)["stutter_detected"] is True

    # 1) Smooth native 30fps moving video passes cleanly
    smooth30 = tmp_path / "smooth30.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30:duration=2.0",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", str(smooth30)],
        check=True,
    )
    res_smooth = qa.measure_cadence_stutter(smooth30)
    assert res_smooth["checked"] is True
    assert res_smooth["stutter_detected"] is False
    assert res_smooth["max_moving_dup_ratio"] <= 0.02

    # 2) Anti-example: 24fps moving clip naively conformed via fps=30 MUST trigger stutter_detected
    raw24 = tmp_path / "raw24.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=24:duration=2.0",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", str(raw24)],
        check=True,
    )
    # Also verify conform_clip strict_cadence=True refuses naive 24->30fps duplication!
    with pytest.raises(ValueError, match="NAIVE_FPS_DUPLICATION"):
        conform.conform_clip(raw24, tmp_path / "blocked.mp4", width=320, height=180, fps=30, strict_cadence=True)

    # Default non-strict conform still succeeds for backward compatibility but emits cadence_warning!
    stutter30 = tmp_path / "stutter30.mp4"
    rec = conform.conform_clip(raw24, stutter30, width=320, height=180, fps=30, strict_cadence=False)
    assert rec["cadence_safe"] is False
    assert "20.0%" in rec["cadence_warning"]

    res_bad = qa.measure_cadence_stutter(stutter30)
    assert res_bad["checked"] is True
    assert res_bad["stutter_detected"] is True
    assert res_bad["max_moving_dup_ratio"] >= 0.15

    # 4) Valid edge case: intentional static title/slide hold (0% moving frames) MUST NOT false-positive as stutter!
    static_slide = tmp_path / "static_slide.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=0xF7F4EC:size=320x180:rate=30:duration=2.0",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", str(static_slide)],
        check=True,
    )
    res_static = qa.measure_cadence_stutter(static_slide)
    assert res_static["checked"] is True
    assert res_static["stutter_detected"] is False
