"""Phase 3 tests: sparse alpha overlays, vocal EQ nudge mix, and unified `svideo` CLI facade."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import production_plan as pp
import render_overlay as ro
import svideo


def _make_video(path: Path, dur_s: float = 3.0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "lavfi", "-i", f"testsrc2=size=640x360:rate=30:duration={dur_s}",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path),
        ],
        check=True, timeout=30,
    )
    return path


def test_sparse_overlay_renders_cards_and_rejects_empty(tmp_path):
    base = _make_video(tmp_path / "base.mp4", dur_s=3.0)
    out = tmp_path / "out.mp4"
    overlays = [
        {"timeline_start": 0.2, "timeline_end": 1.8, "spec": {"template": "corner_citation", "props": {"text": "资料画面：NASA Archive"}}},
        {"timeline_start": 1.0, "timeline_end": 2.6, "spec": {"template": "chapter_card", "props": {"text": "第一章 · 关键转折", "subtitle": "1969年实拍档案"}}},
    ]
    res = ro.apply_sparse_overlays(base, overlays, out, width=640, height=360)
    assert res["ok"] is True
    assert res["overlays_applied"] == 2
    assert out.is_file() and out.stat().st_size > 2048

    # Anti-example: empty overlay list rejected
    try:
        ro.apply_sparse_overlays(base, [], tmp_path / "bad.mp4")
        assert False, "expected ValueError on empty overlays"
    except ValueError:
        pass


def test_svideo_cli_capabilities_plan_and_verify(tmp_path, capsys):
    assert svideo.main(["capabilities"]) == 0
    cap = json.loads(capsys.readouterr().out)
    assert cap["skill"] == "sansheng-video"
    assert "archive_org" in cap["sourcing"]["zero_key_providers"]

    plan = pp.build_plan_from_narration(
        "cli-demo",
        [
            {"id": "S01", "duration_s": 3.0, "visual_intent": "evidence", "truth_mode": "exact", "entity": "Apollo 11", "era": "1969", "brief": "Apollo 11 launch historical footage"},
            {"id": "S02", "duration_s": 3.0, "visual_intent": "context", "truth_mode": "illustrative", "brief": "清晨森林自然风光空镜"},
        ],
    )
    pfile = tmp_path / "plan.json"
    pfile.write_text(json.dumps(plan), encoding="utf-8")
    assert svideo.main(["plan", str(pfile), "--quote-only"]) == 0
    q = json.loads(capsys.readouterr().out)
    assert q["source_clusters"] == 1
    assert q["lane_counts"]["direct_ai"] == 1

    # Verify with zero args fails cleanly
    assert svideo.main(["verify"]) == 1
    ver = json.loads(capsys.readouterr().out)
    assert ver["ok"] is False
