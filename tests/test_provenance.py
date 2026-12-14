"""Four-quadrant unit tests for scripts/provenance.py."""
from __future__ import annotations

from pathlib import Path
import sys

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import provenance as pv  # noqa: E402


def test_provenance_stamp_and_classify_four_quadrants(tmp_path: Path):
    # 1. Missing / empty -> honest legacy inference
    assert pv.classify_generation(None)["gen_id"] == "legacy"
    assert pv.classify_generation({})["gen_id"] == "legacy"
    assert pv.read_build_meta(tmp_path / "missing.json") is None

    # 2. Malformed / unknown schema -> invalid
    assert pv.classify_generation({"foo": "bar"})["gen_id"] == "invalid"

    # 3. Full upgraded stamp
    skill_root = Path(__file__).resolve().parents[1]
    payload = pv.build_meta_payload(
        visual_rev="vis-2",
        skill_roots=[skill_root],
        contracts=["stage-plan/1", "visual-policy/1"],
        lighting_policy="bright_clear_v1",
        framing_policy="wide_first_v1",
        diagram_engine="stage_arc_v2",
        features={"stages": 2, "slide_seams": 0, "close_ratio": 0.15},
    )
    out = pv.stamp_build_meta(tmp_path / "build_meta.json", payload)
    loaded = pv.read_build_meta(out)
    cls = pv.classify_generation(loaded)
    assert cls["gen_id"] == "upgraded" and not cls["hollow"]
    expected_ver = pv.read_skill_version(skill_root)["version"]
    assert expected_ver and expected_ver in cls["label"]

    # 4. Hollow upgrade detection (declares stage_arc_v2 but stages=0)
    hollow_payload = {**payload, "features": {"stages": 0}}
    hcls = pv.classify_generation(hollow_payload)
    assert hcls["gen_id"] == "upgraded" and hcls["hollow"]

    # 5. Partial upgrade (bright_clear only, legacy diagram)
    part_payload = pv.build_meta_payload(
        visual_rev="vis-1b",
        skill_roots=[skill_root],
        lighting_policy="bright_clear_v1",
        diagram_engine="legacy",
    )
    assert pv.classify_generation(part_payload)["gen_id"] == "partial"
