"""Four-quadrant unit tests for scripts/explainer_kit.py."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import explainer_kit as ek  # noqa: E402


def test_min_text_alpha_warm_paper_contrast():
    # Deep pine ink on warm mist paper requires ~0.50 opacity to meet 3:1 large-text WCAG contrast
    a = ek.min_text_alpha("#1E2622", "#F3F0E8", ratio=3.0)
    assert 0.49 <= a <= 0.51
    assert ek.contrast_ratio("#1E2622", "#F3F0E8", alpha=a) >= 3.0
    assert ek.contrast_ratio("#1E2622", "#F3F0E8", alpha=0.40) < 2.5


def test_emitted_runtime_js_passes_node_syntax_check(tmp_path: Path):
    res = ek.emit_assets(tmp_path)
    js_path = Path(res["explainer_kit_js"])
    assert js_path.is_file()
    txt = js_path.read_text(encoding="utf-8")
    code_only = "\n".join(line for line in txt.splitlines() if not line.lstrip().startswith(("//", "*", "/*")))
    assert "bindClock" in code_only and "lazy: false" in code_only and "willChange" not in code_only and "will-change" not in code_only
    node = shutil.which("node")
    if node:
        proc = subprocess.run([node, "--check", str(js_path)], capture_output=True, text=True)
        assert proc.returncode == 0, proc.stderr


def test_primitives_and_flow_requires_means():
    cam = ek.StageCamera2D(900, 560, "cam")
    assert "StageKit.reframe" in cam.focus_rect(100, 80, 300, 200, at=1.2)
    assert '"scale": 1.0' in cam.reset(at=4.0)

    svg, js = ek.trace_connector("e1", "M 0 0 L 200 0", at=0.5, arrow_id="arr")
    assert 'pathLength="1"' in svg and 'marker-end' not in svg
    assert '"arrow": "#arr"' in js

    svg_of, js_of = ek.outline_then_fill("box1", "M 0 0 H 100 V 80 H 0 Z", at=1.0)
    assert "box1-stroke" in svg_of and "box1-fill" in svg_of and "immediateRender" in js_of

    with pytest.raises(ValueError):
        ek.flow_particles("f1", "e1", at=1.0, until=5.0, means="   ")
    f_svg, f_js = ek.flow_particles("f1", "e1", at=1.0, until=5.0, means="water current", stop=0.6)
    assert "f1-p0" in f_svg and '"stop": 0.6' in f_js and "f1-ring" not in f_svg

    iso = ek.iso_box_svg(300, 200, 60, 40, 50)
    assert iso.count("<polygon") == 3
    sphere = ek.crescent_sphere_svg(100, 100, 40)
    assert "<circle" in sphere and "<path" in sphere
    defs, boil_js = ek.ink_boil_defs()
    assert "ink-boil-2" in defs and "EX.bindClock" in boil_js


def test_lint_plan_four_quadrants():
    # 1. Empty / malformed inputs
    assert ek.lint_plan(None)[0]["code"] == "invalid_plan"
    assert ek.lint_plan({"stages": []}) == []
    assert any(i["code"] == "uncovered_sentence" for i in ek.lint_plan({"stages": []}, authoritative_cues=["c1"]))

    # 2. Valid paragraph stage passes with 0 errors
    good_plan = {
        "schema": "stage-plan/1",
        "stages": [
            {
                "id": "water-wheel",
                "covers": ["c1", "c2", "c3"],
                "duration_s": 18.0,
                "world": "cutaway",
                "nodes": [{"id": "gate", "label": "Sluice Gate"}, {"id": "wheel", "label": "Turbine Wheel"}],
                "edges": [{"id": "stream", "from": "gate.out", "to": "wheel.rim"}],
                "beats": [
                    {"cue": "c1", "role": "establish", "do": [{"build": "gate"}, {"build": "wheel"}]},
                    {"cue": "c2", "role": "cause", "do": [{"draw": "stream"}, {"flow": "stream", "means": "falling water"}]},
                    {"cue": "c3", "role": "consequence", "do": [
                        {"react": "wheel"},
                        {"focus": ["wheel"], "context": ["gate"], "dim_opacity": 0.55},
                    ]},
                ],
            }
        ],
    }
    good_issues = ek.lint_plan(good_plan, authoritative_cues=["c1", "c2", "c3"], cue_times={"c1": 0.0, "c2": 5.0, "c3": 11.0})
    assert [i for i in good_issues if i["severity"] == "error"] == []

    # 3. Counterexamples: missing cue (bidirectional check), undrawn flow, no means, blocked causal leak, dim text contrast, future leak
    bad_plan = {
        "schema": "stage-plan/1",
        "stages": [
            {
                "id": "broken",
                "covers": ["c1", "ghost99"],
                "duration_s": 8.0,
                "nodes": [{"id": "n1", "label": "INPUT"}, {"id": "n2", "label": "OUTPUT"}],
                "edges": [{"id": "pipe", "from": "n1", "to": "n2"}],
                "beats": [
                    {"cue": "c1", "do": []},
                    {"cue": "c1", "do": [{"flow": "pipe", "blocked": True, "stop": 0.4, "at": 0.1}]},
                    {"cue": "c1", "do": [{"respond": "n2"}, {"focus": ["n1"], "context": ["n2"], "dim_opacity": 0.30}]},
                ],
            }
        ],
    }
    codes = {i["code"] for i in ek.lint_plan(bad_plan, authoritative_cues=["c1", "c2"], cue_times={"c1": 2.0, "c2": 6.0})}
    assert {
        "uncovered_sentence",
        "ghost_cue",
        "beat_without_action",
        "connector_not_drawn",
        "flow_without_means",
        "blocked_flow_leak",
        "dim_text_contrast",
        "future_leak",
        "generic_label",
        "stage_too_short",
    }.issubset(codes)


def test_callout_highlight_sweep_starts_hidden() -> None:
    """highlight_sweep bars and labels must start opacity='0' so immediateRender:false never leaks blank pre-bars."""
    svg_plain, js_plain = ek.callout_mark("hl1", 100, 200, 300, 36, at=3.5, kind="highlight_sweep", color="#EAB308")
    assert 'id="hl1-bar"' in svg_plain
    assert 'opacity="0"' in svg_plain
    assert 'opacity="0.34"' not in svg_plain
    assert '"opacity": 0' in js_plain and '"opacity": 0.34' in js_plain
    assert '"immediateRender": false' in js_plain

    svg_lbl, js_lbl = ek.callout_mark("hl2", 100, 200, 300, 36, at=4.0, kind="highlight_sweep", label="KEY")
    assert 'id="hl2-lbl"' in svg_lbl
    assert svg_lbl.count('opacity="0"') >= 2
    assert 'tl.fromTo("#hl2-lbl"' in js_lbl
