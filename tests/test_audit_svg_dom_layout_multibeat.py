"""Four-quadrant tests for multi-beat sampling & explainer gates in audit_svg_dom_layout.mjs."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
AUDITOR = ROOT / "scripts" / "audit_svg_dom_layout.mjs"


def _find_playwright_from() -> str | None:
    if os.environ.get("SANSHENG_PLAYWRIGHT_FROM"):
        return os.environ["SANSHENG_PLAYWRIGHT_FROM"]
    for cand in [ROOT.parents[1] / "个人网站" / "web", ROOT]:
        if (cand / "node_modules" / "playwright").is_dir():
            return str(cand)
    return None


def _run_auditor(html_path: Path, extra_args: list[str], pw_from: str) -> tuple[int, dict]:
    cmd = [
        "node", str(AUDITOR),
        "--html", str(html_path),
        "--playwright-from", pw_from,
        "--json",
        *extra_args,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    return proc.returncode, json.loads(proc.stdout)


def test_multibeat_overlap_and_explainer_gates(tmp_path: Path):
    if not shutil.which("node"):
        pytest.skip("node not installed")
    pw_from = _find_playwright_from()
    if not pw_from:
        pytest.skip("playwright not available in test environment")

    # 1. Mid-timeline overlap hidden at t=end (caught ONLY by multi-beat seek, not progress(1))
    mid_bad = tmp_path / "mid_bad.html"
    mid_bad.write_text(
        """<!doctype html><html><head><meta charset="utf-8"><style>
        body{margin:0;width:1920px;height:1080px;background:#fff}.stage{width:1776px;height:780px}
        </style></head><body><div class="stage">
        <svg viewBox="0 0 900 560" style="width:900px;height:560px">
          <g id="g1"><text x="200" y="200" font-size="28" fill="#111">Alpha Stage Label</text></g>
          <g id="g2"><text x="210" y="202" font-size="28" fill="#111">Beta Collision Label</text></g>
          <text x="450" y="530" font-size="28" fill="#111">Intrudes Caption Zone</text>
        </svg></div><script>
        window.__stageBeats = [{name:"b1", at:0.2, dur:0.4, kind:"build"}, {name:"b2", at:6.0, dur:0.4, kind:"build"}];
        const state = {t: 0};
        window.__timelines = { main: {
          duration: () => 8.0,
          progress: (p) => window.__timelines.main.seek(p * 8.0),
          seek: (t) => {
            state.t = t;
            document.getElementById("g1").style.opacity = (t >= 0.5 && t <= 4.0) ? "1" : "0";
            document.getElementById("g2").style.opacity = (t >= 1.5 && t <= 7.5) ? "1" : "0";
          }
        }};
        window.__timelines.main.seek(0);
        </script></body></html>""",
        encoding="utf-8",
    )
    rc, res = _run_auditor(mid_bad, ["--sample-times", "2.5,7.0", "--explainer-gates"], pw_from)
    assert rc == 1
    joined = "\n".join(res["results"][0]["issues"])
    assert "@t=2.50s" in joined and "texts overlap" in joined
    assert "CAPTION_SAFEZONE_INTRUSION" in joined
    assert "DEAD_BEAT_WINDOW" in joined

    # 2. Time-disjoint sequential occupancy + data-ovl-ok allowlist -> PASS (0 false positives)
    good = tmp_path / "good.html"
    good.write_text(
        """<!doctype html><html><head><meta charset="utf-8"><style>
        body{margin:0;width:1920px;height:1080px;background:#fff}.stage{width:1776px;height:780px}
        </style></head><body><div class="stage">
        <svg viewBox="0 0 900 560" style="width:900px;height:560px">
          <g id="g1"><text x="200" y="200" font-size="28" fill="#111">Phase One State</text></g>
          <g id="g2"><text x="200" y="200" font-size="28" fill="#111">Phase Two State</text></g>
          <text data-ovl-ok="badge" x="600" y="200" font-size="24" fill="#111">A</text>
          <text data-ovl-ok="badge" x="602" y="202" font-size="24" fill="#111">B</text>
        </svg></div><script>
        window.__stageBeats = [
          {name:"b1", at:0.2, dur:0.5, kind:"build"},
          {name:"b2", at:2.6, dur:0.5, kind:"focus"},
          {name:"b3", at:4.8, dur:0.5, kind:"react"}
        ];
        window.__timelines = { main: {
          duration: () => 6.0,
          progress: (p) => window.__timelines.main.seek(p * 6.0),
          seek: (t) => {
            document.getElementById("g1").style.opacity = t < 2.5 ? "1" : "0";
            document.getElementById("g2").style.opacity = t >= 2.6 ? "1" : "0";
          }
        }};
        window.__timelines.main.seek(0);
        </script></body></html>""",
        encoding="utf-8",
    )
    rc2, res2 = _run_auditor(good, ["--sample-times", "1.0,4.0", "--explainer-gates"], pw_from)
    assert rc2 == 0, res2
