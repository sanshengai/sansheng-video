"""Tests for double-overlay anti-ghosting, simultaneous text box overlap, and 960px bookends preview sheet."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import check_readability as cr
import qa_delivery as qd
import render_overlay as ro

FFMPEG = shutil.which("ffmpeg")


def _make_test_mp4(path: Path, dur_s: float = 5.0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", f"testsrc2=size=1280x720:rate=24:duration={dur_s}",
            "-f", "lavfi", "-i", f"sine=frequency=440:duration={dur_s}:sample_rate=48000",
            "-af", "volume=-14dB",
            "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-shortest", str(path),
        ],
        check=True, timeout=30,
    )
    return path


@pytest.mark.skipif(not FFMPEG, reason="ffmpeg missing")
def test_double_overlay_on_baked_master_and_colliding_tracks_rejected(tmp_path: Path):
    base = _make_test_mp4(tmp_path / "clean_base.mp4", dur_s=4.0)
    first_pass = tmp_path / "first_pass.mp4"
    ov_a = [{"timeline_start": 0.4, "timeline_end": 2.8, "spec": {"template": "corner_citation", "props": {"text": "Archive Source A"}}}]

    # 1. Clean base -> first overlay pass succeeds and stamps `sansheng_overlays_baked=1`
    res = ro.apply_sparse_overlays(base, ov_a, first_pass, width=1280, height=720)
    assert res["ok"] is True
    assert ro._probe_baked_overlay_tag(first_pass) is True
    assert ro._probe_baked_overlay_tag(base) is False

    # 2. Negative case A: feeding `first_pass.mp4` back into `apply_sparse_overlays` MUST fail with DOUBLE_OVERLAY_ON_BAKED_MASTER
    with pytest.raises(ValueError, match="DOUBLE_OVERLAY_ON_BAKED_MASTER"):
        ro.apply_sparse_overlays(first_pass, ov_a, tmp_path / "second_pass.mp4", width=1280, height=720)

    # Explicit opt-in `allow_reoverlay=True` is respected when intentionally layering distinct pass
    ov_diff_corner = [{"timeline_start": 0.5, "timeline_end": 2.5, "spec": {"template": "chapter_card", "props": {"text": "Chapter 01"}}}]
    res_opt = ro.apply_sparse_overlays(first_pass, ov_diff_corner, tmp_path / "opt_in.mp4", width=1280, height=720, allow_reoverlay=True)
    assert res_opt["ok"] is True

    # 3. Negative case B: two simultaneous overlays targeting the SAME top-right corner MUST fail with OVERLAY_TRACK_COLLISION
    colliding = [
        {"timeline_start": 0.5, "timeline_end": 2.5, "spec": {"template": "corner_citation", "props": {"text": "Citation One"}}},
        {"timeline_start": 1.2, "timeline_end": 3.0, "spec": {"template": "corner_citation", "props": {"text": "Citation Two Ghost"}}},
    ]
    with pytest.raises(ValueError, match="OVERLAY_TRACK_COLLISION"):
        ro.apply_sparse_overlays(base, colliding, tmp_path / "collide.mp4", width=1280, height=720)

    # 4. Easy-to-misjudge legal cases: sequential non-overlapping times at same corner OR simultaneous at different corners MUST pass!
    legal_sequential = [
        {"timeline_start": 0.2, "timeline_end": 1.5, "spec": {"template": "corner_citation", "props": {"text": "Clip 1 Source"}}},
        {"timeline_start": 1.5, "timeline_end": 2.8, "spec": {"template": "corner_citation", "props": {"text": "Clip 2 Source"}}},
    ]
    assert ro.detect_overlay_collisions(legal_sequential, canvas_w=1280, canvas_h=720) == []


def test_readability_catches_overlapping_boxes_and_duplicate_draws_without_bilingual_false_positive():
    # 1. Empty input safe
    assert cr.check_text_overlaps({}) == []
    assert cr.check_text_overlaps(None) == []

    # 2. Easy-to-misjudge legal case: stacked bilingual lines active simultaneously + sequential repeated chorus -> 0 overlap notices!
    legal_tl = {
        "canvas": [1920, 1080],
        "texts": [
            {"id": "zh", "from": 1.0, "to": 4.0, "text": "春分昼夜平分", "box": [360, 860, 1200, 50]},
            {"id": "en", "from": 1.0, "to": 4.0, "text": "Vernal Equinox Equal Day and Night", "box": [360, 922, 1200, 38]},
            {"id": "chorus1", "from": 0.0, "to": 1.0, "text": "核心结论"},
            {"id": "chorus2", "from": 4.5, "to": 6.0, "text": "核心结论"},
        ],
    }
    assert cr.check_text_overlaps(legal_tl) == []

    # 3. Negative cases: overlapping boxes at t=[1.5, 3.0] AND simultaneous duplicate string inside shot reads!
    bad_tl = {
        "canvas": [1920, 1080],
        "texts": [
            {"id": "t_old", "from": 0.5, "to": 3.5, "text": "栏目主标题", "box": [640, 460, 640, 70]},
            {"id": "t_dup", "from": 1.0, "to": 3.2, "text": "栏目主标题二次叠印", "box": [620, 452, 680, 82]},
        ],
        "shots": [
            {
                "id": "s1",
                "start": 0.0,
                "end": 5.0,
                "reads": [
                    {"start": 1.0, "end": 3.5, "text": "循环体内误绘两遍的说明字"},
                    {"start": 1.2, "end": 3.5, "text": "循环体内误绘两遍的说明字"},
                ],
            }
        ],
    }
    notices = cr.check_text_overlaps(bad_tl)
    assert len(notices) == 2
    assert all(n["kind"] == "文字重叠" for n in notices)


@pytest.mark.skipif(not FFMPEG, reason="ffmpeg missing")
def test_bookends_preview_sheet_generated_in_qa_delivery(tmp_path: Path):
    mp4 = _make_test_mp4(tmp_path / "film.mp4", dur_s=5.0)
    qa_out = tmp_path / "qa"
    sheet_path = qd.export_bookends_preview_sheet(mp4, qa_out, duration_s=5.0, preview_sec=2.2, first_beat_s=1.4)
    assert sheet_path is not None
    sp = Path(sheet_path)
    assert sp.is_file() and sp.stat().st_size > 4096
