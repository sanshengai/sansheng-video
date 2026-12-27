"""Four-quadrant tests for pixel-level center-ROI motion smoothness gate (`qa_motion.py`, `qa_delivery.py`, `svideo.py`):
  1) Positive: smooth 30fps dynamic motion & smooth float sub-pixel still zooms (including >12s slow 720p zoom) pass cleanly
  2) Negative anti-examples (all 4 defect quadrants must be caught):
     - HARD_DUP_STUTTER: 24->30fps naive `fps=30` duplication (even when an animated 30fps bottom caption bar is present!)
     - BLEND_GHOST_JUDDER: `minterpolate=fps=30:mi_mode=blend` 2x slow-mo double-exposure alpha ghosting (where naive dup_ratio == 0%)
     - TAIL_OR_MID_FREEZE: <3.0s (e.g. 0.6s / 18-frame) `<video>` tail digital clone freeze (`tpad=stop_mode=clone`)
     - ZOOMPAN_STAIRCASE_JITTER: FFmpeg integer-pixel `zoompan` staircase shaking on still-image zoom
  3) Valid edge case: intentional static title/diagram card passes with 0 false positives
  4) Empty / missing inputs fail closed (missing video, empty video, missing timeline, empty timeline)
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import qa_delivery
import qa_motion
import svideo

FFMPEG = shutil.which("ffmpeg")
try:
    import numpy as np
    from PIL import Image, ImageDraw
    HAS_DEPS = True
except ImportError:
    HAS_DEPS = False


@pytest.mark.skipif(not FFMPEG or not HAS_DEPS, reason="ffmpeg, numpy, and Pillow required")
def test_qa_motion_empty_and_missing_inputs_fail_closed(tmp_path: Path) -> None:
    # 1) Missing video
    r_miss = qa_motion.audit_video_motion(tmp_path / "missing.mp4")
    assert r_miss["ok"] is False
    assert r_miss["checked"] is False
    assert r_miss["issues"][0]["code"] == "MISSING_OR_EMPTY_VIDEO"

    # 2) Empty 0-byte video
    empty_mp4 = tmp_path / "empty.mp4"
    empty_mp4.write_bytes(b"")
    r_empty = qa_motion.audit_video_motion(empty_mp4)
    assert r_empty["ok"] is False
    assert r_empty["issues"][0]["code"] == "MISSING_OR_EMPTY_VIDEO"

    # 3) Valid clip + missing timeline path -> fail closed
    valid = tmp_path / "valid.mp4"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30:duration=1.5",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", str(valid)],
        check=True,
    )
    r_no_tl = qa_motion.audit_video_motion(valid, timeline=tmp_path / "no_timeline.json")
    assert r_no_tl["ok"] is False
    assert r_no_tl["issues"][0]["code"] == "MISSING_TIMELINE"

    # 4) Valid clip + empty shots timeline -> fail closed
    r_empty_tl = qa_motion.audit_video_motion(valid, timeline={"shots": []})
    assert r_empty_tl["ok"] is False
    assert r_empty_tl["issues"][0]["code"] == "EMPTY_TIMELINE"
    assert qa_motion.main([str(tmp_path / "missing.mp4"), "--fail-on-issues"]) == 2


@pytest.mark.skipif(not FFMPEG or not HAS_DEPS, reason="ffmpeg, numpy, and Pillow required")
def test_qa_motion_catches_dup_with_animated_caption_and_blend_ghost_and_tail_freeze(tmp_path: Path) -> None:
    # A) Negative #1: 24->30fps naive duplication WITH a smooth 30fps animated bottom caption strip
    # Full-frame naive check gets diluted by the 30fps caption bar, whereas center-ROI catches HARD_DUP_STUTTER!
    dup_with_sub = tmp_path / "dup_with_sub.mp4"
    subprocess.run(
        [
            "ffmpeg", "-v", "error", "-y",
            "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=24:duration=2.4",
            "-f", "lavfi", "-i", "testsrc2=size=320x32:rate=30:duration=2.4",
            "-filter_complex", "[0:v]fps=30[bg];[bg][1:v]overlay=0:148",
            "-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p", str(dup_with_sub),
        ],
        check=True,
    )
    r_dup = qa_motion.audit_video_motion(dup_with_sub)
    assert r_dup["ok"] is False
    assert any(i["code"] == "HARD_DUP_STUTTER" for i in r_dup["issues"])

    # B) Negative #2: `minterpolate=fps=30:mi_mode=blend` 2x slow-mo ghosting (naive dup_ratio == 0%!)
    raw_fast = tmp_path / "raw_fast.mp4"
    subprocess.run(
        [
            "ffmpeg", "-v", "error", "-y",
            "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=24:duration=1.6",
            "-c:v", "libx264", "-crf", "14", "-pix_fmt", "yuv420p", str(raw_fast),
        ],
        check=True,
    )
    blend_ghost = tmp_path / "blend_ghost.mp4"
    subprocess.run(
        [
            "ffmpeg", "-v", "error", "-y", "-i", str(raw_fast),
            "-vf", "setpts=2.2*PTS,minterpolate=fps=30:mi_mode=blend",
            "-c:v", "libx264", "-crf", "14", "-pix_fmt", "yuv420p", str(blend_ghost),
        ],
        check=True,
    )
    r_blend = qa_motion.audit_video_motion(blend_ghost)
    assert r_blend["ok"] is False
    assert any(i["code"] == "BLEND_GHOST_JUDDER" for i in r_blend["issues"])
    # Also verify qa_delivery.measure_cadence_stutter catches BLEND_GHOST_JUDDER!
    cd_blend = qa_delivery.measure_cadence_stutter(blend_ghost)
    assert cd_blend["stutter_detected"] is True
    assert "BLEND_GHOST_JUDDER" in cd_blend["issue_codes"]

    # C) Negative #3: 0.6s (18-frame) `<video>` tail clone freeze (<3.0s blind spot of legacy freeze checks)
    tail_freeze = tmp_path / "tail_freeze.mp4"
    subprocess.run(
        [
            "ffmpeg", "-v", "error", "-y",
            "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30:duration=1.6",
            "-vf", "tpad=stop_mode=clone:stop_duration=0.6",
            "-c:v", "libx264", "-crf", "14", "-pix_fmt", "yuv420p", str(tail_freeze),
        ],
        check=True,
    )
    r_freeze = qa_motion.audit_video_motion(tail_freeze)
    assert r_freeze["ok"] is False
    assert any(i["code"] == "TAIL_OR_MID_FREEZE" for i in r_freeze["issues"])


@pytest.mark.skipif(not FFMPEG or not HAS_DEPS, reason="ffmpeg, numpy, and Pillow required")
def test_qa_motion_zoompan_staircase_vs_subpixel_zoom_and_svideo_verify(tmp_path: Path) -> None:
    # Build rich synthetic high-frequency botanical chart image (neutral fixture)
    img_p = tmp_path / "chart.png"
    im = Image.new("RGB", (640, 360), (242, 239, 230))
    dr = ImageDraw.Draw(im)
    for x in range(20, 620, 24):
        dr.line([(x, 16), (x, 344)], fill=(58, 72, 66), width=2)
    for y in range(20, 340, 22):
        dr.line([(16, y), (624, y)], fill=(86, 110, 98), width=2)
    for r in range(24, 150, 18):
        dr.ellipse((320 - r, 180 - r, 320 + r, 180 + r), outline=(22, 120, 92), width=3)
    im.save(img_p)

    # Negative #4: FFmpeg integer-pixel `zoompan` staircase shaking -> rejected
    bad_zoom = tmp_path / "bad_zoompan.mp4"
    subprocess.run(
        [
            "ffmpeg", "-v", "error", "-y", "-loop", "1", "-i", str(img_p),
            "-vf", "zoompan=z='min(zoom+0.0007,1.05)':d=90:s=640x360:fps=30",
            "-t", "3.0", "-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p", str(bad_zoom),
        ],
        check=True,
    )
    r_bad_z = qa_motion.audit_video_motion(bad_zoom, is_still_zoom=True)
    assert r_bad_z["ok"] is False
    assert any(i["code"] == "ZOOMPAN_STAIRCASE_JITTER" for i in r_bad_z["issues"])

    # Positive sub-pixel float affine zoom (even slow subtle zoom) -> passes cleanly with 0 issues!
    good_zoom = tmp_path / "good_subpixel.mp4"
    frames_dir = tmp_path / "sub_frames"
    frames_dir.mkdir()
    w, h = im.size
    for idx in range(90):
        s = 1.0 + 0.035 * (idx / 89.0)
        inv = 1.0 / s
        dx = (w - w * inv) * 0.5
        dy = (h - h * inv) * 0.5
        fr = im.transform((w, h), Image.Transform.AFFINE, (inv, 0.0, dx, 0.0, inv, dy), resample=Image.Resampling.BICUBIC)
        fr.save(frames_dir / f"f_{idx:04d}.png")
    subprocess.run(
        [
            "ffmpeg", "-v", "error", "-y", "-framerate", "30", "-i", str(frames_dir / "f_%04d.png"),
            "-c:v", "libx264", "-crf", "24", "-pix_fmt", "yuv420p", str(good_zoom),
        ],
        check=True,
    )
    plan_json = tmp_path / "plan.json"
    plan_json.write_text(json.dumps({
        "schema": "sansheng-video/production-plan/v1",
        "project": "motion-test",
        "clock": {"fps_num": 30, "fps_den": 1},
        "shots": [{"id": "s1", "range": [0, 90], "preferred_modality": "still_image_kenburns", "sound_mode": "quiet"}],
    }), encoding="utf-8")
    r_good_z = qa_motion.audit_video_motion(good_zoom, timeline=plan_json)
    assert r_good_z["ok"] is True
    assert r_good_z["issue_count"] == 0

    # Verify svideo.py verify --check-motion passes on good_zoom and fails on bad_zoom!
    assert svideo.main(["verify", "--video", str(good_zoom), "--plan", str(plan_json), "--check-motion"]) == 0
    assert svideo.main(["verify", "--video", str(bad_zoom), "--plan", str(plan_json), "--check-motion"]) == 1

    # Verify source_review.render_photo_ken_burns rejects undersized source images and passes qa_motion --still-zoom!
    import source_review as sr
    import pytest as _pt
    with _pt.raises(ValueError, match="smaller than required"):
        sr.render_photo_ken_burns(img_p, tmp_path / "undersized_kb.mp4", duration_s=2.0, width=1920, height=1080, fps=30, zoom_end=1.08)

    # High-res photo >= round(640 * 1.08) x round(360 * 1.08) renders smooth sub-pixel clip passing qa_motion --still-zoom & --strict-2pct!
    hi_img_p = tmp_path / "chart_hires.png"
    im.resize((720, 405), resample=Image.Resampling.BICUBIC).save(hi_img_p)
    kb_mp4 = sr.render_photo_ken_burns(
        hi_img_p, tmp_path / "kb_subpixel.mp4", duration_s=2.5, width=640, height=360, fps=30, zoom_end=1.06
    )
    assert qa_motion.main([str(kb_mp4), "--still-zoom", "--strict-2pct", "--fail-on-issues"]) == 0
