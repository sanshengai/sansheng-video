"""Unit tests for compile_remake_plan.py (selective & cumulative slot swaps, packing, lint, SHA-256, HTML workbench)."""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import compile_remake_plan as crp  # noqa: E402


def _sample_plan() -> dict:
    return {
        "schema_version": "remake-manifest/1.0",
        "source": {
            "video": "source_ref.mp4",
            "aspect": "9:16",
            "duration_s": 9.0,
        },
        "segment_max_s": 5.0,
        "forbidden_source_terms": ["AcmePerfume", "原片品牌名"],
        "shots": [
            {
                "id": "S01",
                "start_s": 0.0,
                "end_s": 2.0,
                "duration_s": 2.0,
                "cut_type": "opening",
                "camera": "Slow lateral glide past soft dark foreground",
                "camera_vs_light": "Fixed table edge; warm specular band sweeps across bottle shoulder",
                "description": "Amber glass bottle rests on rough timber pedestal with soft foreground bokeh",
            },
            {
                "id": "S02",
                "start_s": 2.0,
                "end_s": 4.5,
                "duration_s": 2.5,
                "cut_type": "strong",
                "camera": "Gentle push-in low three-quarter close-up",
                "description": "Full bottle stands upright on timber block; foreground occlusion clears bottom right",
            },
            {
                "id": "S03",
                "start_s": 4.5,
                "end_s": 7.0,
                "duration_s": 2.5,
                "cut_type": "strong",
                "camera": "Locked-off tripod macro shot",
                "description": "Empty wood grain texture with warm dust motes drifting slowly across shaft of soft side light",
            },
            {
                "id": "S04",
                "start_s": 7.0,
                "end_s": 9.0,
                "duration_s": 2.0,
                "cut_type": "weak",
                "camera": "Steady wide static frame",
                "description": "Wide view of bottle resting steadily on timber pedestal",
            },
        ],
        "slots": [
            {
                "id": "product",
                "category": "Product / Bottle",
                "status": "keep_source",
                "affected_shots": ["S01", "S02", "S04"],
                "original": "Amber square glass bottle with matte black cap",
            },
            {
                "id": "scene",
                "category": "Scene & Surface",
                "status": "keep_source",
                "affected_shots": ["S01", "S02", "S03", "S04"],
                "original": "Rough dark timber pedestal",
            },
            {
                "id": "talent",
                "category": "Talent / Hand",
                "status": "keep_source",
                "affected_shots": ["S02", "S04"],
                "original": "No human in source frame",
            },
        ],
    }


def test_selective_swap_keeps_untouched_slots_and_renumbers_segment_uploads(tmp_path: Path):
    plan = _sample_plan()
    swap_r1 = {
        "slots": {
            "product": {
                "replacement": "Matte ceramic tea flask with brushed steel lid",
                "image": "assets/tea_flask.png",
                "shot_overrides": {
                    "S01": "Matte ceramic tea flask rests on rough timber pedestal; soft diffuse sheen replaces glass refraction",
                },
            }
        }
    }
    res = crp.compile_plan(
        plan,
        swap_patch=swap_r1,
        platform="seedance",
        segment_max_s=5.0,
        depth_video="depth_ref.mp4",
    )

    assert res["has_swaps"] is True
    # 9s split with cap 5s -> P01 (S01+S02=4.5s), P02 (S03+S04=4.5s)
    assert [(s["id"], s["shots"]) for s in res["segments"]] == [
        ("P01", ["S01", "S02"]),
        ("P02", ["S03", "S04"]),
    ]
    # Original prompt stays pure with zero swap pollution
    assert "Matte ceramic tea flask" not in res["original"]["full"]
    assert "Amber glass bottle" in res["original"]["full"]

    # Swapped prompt includes @image1, explicit unchanged slots, structured override on S01, and leaves S03 untouched
    swapped_full = res["swapped"]["full"]
    assert "@image1" in swapped_full
    assert "Unchanged (keep from source reference): Scene & Surface, Talent / Hand." in swapped_full
    assert "soft diffuse sheen replaces glass refraction (@image1)" in swapped_full
    assert "S03 (4.50s-7.00s):" in swapped_full and "[Unchanged: keep source reference elements.]" in swapped_full
    assert "No source music or voiceover carried to commercial output" in swapped_full

    # Zero lint errors across original & swapped full + segments
    issues = crp.lint_compiled_result(res)
    assert [i for i in issues if i["severity"] == "error"] == []


def test_cumulative_swaps_preserve_prior_round_and_bind_sha256_and_workbench(tmp_path: Path):
    plan_file = tmp_path / "plan.json"
    plan_file.write_text(json.dumps(_sample_plan(), ensure_ascii=False), encoding="utf-8")
    out1 = tmp_path / "r1"
    state_file = tmp_path / "state.json"

    # Round 1: swap product only
    rc1 = crp.main([
        str(plan_file), "--out", str(out1), "--state", str(state_file),
        "--set-slot", "product=Clear frosted glass thermos",
        "--slot-image", "product=assets/thermos.png",
        "--depth-video", "depth_ref.mp4",
        "--platform", "kling", "--segment-max-s", "5", "--lint",
    ])
    assert rc1 == 0
    m1 = json.loads((out1 / "upload_manifest.json").read_text(encoding="utf-8"))
    assert len(m1["uploads_full"]) == 1
    assert m1["uploads_full"][0]["slot_id"] == "product"

    # Round 2: cumulative add talent WITHOUT re-passing product
    out2 = tmp_path / "r2"
    wb_path = out2 / "workbench.html"
    rc2 = crp.main([
        str(plan_file), "--out", str(out2), "--cumulative", "--state", str(state_file),
        "--set-slot", "talent=Designer hand gently steadying the flask",
        "--slot-image", "talent=assets/hand_ref.png",
        "--platform", "kling", "--segment-max-s", "5", "--lint",
        "--workbench-html", str(wb_path),
    ])
    assert rc2 == 0
    m2 = json.loads((out2 / "upload_manifest.json").read_text(encoding="utf-8"))
    assert [u["slot_id"] for u in m2["uploads_full"]] == ["product", "talent"]
    assert [u["tag"] for u in m2["uploads_full"]] == ["@image1", "@image2"]
    assert m2["delivery_sha256"] != m1["delivery_sha256"]
    assert m2["depth_video"] == "depth_ref.mp4"

    # Offline HTML workbench exists, carries SHA-256, both variants, and zero external CDN links
    html_text = wb_path.read_text(encoding="utf-8")
    assert m2["delivery_sha256"] in html_text
    assert "Clear frosted glass thermos" in html_text
    assert "Designer hand gently steadying the flask" in html_text
    assert "http://" not in html_text and "https://" not in html_text


def test_cli_lint_blocks_source_brand_leak_and_oversized_shot(tmp_path: Path):
    bad_plan = _sample_plan()
    bad_plan["shots"][0]["description"] = "Bottle with AcmePerfume embossed on glass"
    p = tmp_path / "bad_brand.json"
    p.write_text(json.dumps(bad_plan, ensure_ascii=False), encoding="utf-8")
    rc = crp.main([str(p), "--out", str(tmp_path / "out_brand"), "--lint"])
    assert rc == 1

    # Single shot exceeding segment cap triggers segment_duration_exceeded error
    long_plan = _sample_plan()
    long_plan["shots"][0]["end_s"] = 8.0
    long_plan["shots"][0]["duration_s"] = 8.0
    long_plan["shots"] = [long_plan["shots"][0]]
    p2 = tmp_path / "bad_dur.json"
    p2.write_text(json.dumps(long_plan, ensure_ascii=False), encoding="utf-8")
    rc2 = crp.main([str(p2), "--out", str(tmp_path / "out_dur"), "--segment-max-s", "5", "--lint"])
    assert rc2 == 1


def test_load_plan_rejects_empty_and_duplicate_shots(tmp_path: Path):
    empty_p = tmp_path / "empty.json"
    empty_p.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="shots"):
        crp.load_plan(empty_p)

    dup = _sample_plan()
    dup["shots"][1]["id"] = "S01"
    dup_p = tmp_path / "dup.json"
    dup_p.write_text(json.dumps(dup), encoding="utf-8")
    with pytest.raises(ValueError, match="Duplicate"):
        crp.load_plan(dup_p)


def test_public_remake_minimal_example_compiles_lints_and_exports_workbench(tmp_path: Path):
    example_dir = Path(__file__).resolve().parents[1] / "examples" / "remake-minimal"
    plan_file = example_dir / "remake_plan.json"
    swap_file = example_dir / "swap_round1.json"
    assert plan_file.is_file() and swap_file.is_file()

    out_r1 = tmp_path / "r1"
    wb_r1 = out_r1 / "workbench.html"
    rc1 = crp.main([
        str(plan_file), "--swap-file", str(swap_file),
        "--platform", "seedance", "--segment-max-s", "5",
        "--out", str(out_r1), "--lint",
        "--workbench-html", str(wb_r1),
    ])
    assert rc1 == 0
    assert wb_r1.is_file() and "http://" not in wb_r1.read_text(encoding="utf-8")

    # Round 2 cumulative hand swap from example README
    out_r2 = tmp_path / "r2"
    rc2 = crp.main([
        str(plan_file), "--cumulative", "--state", str(out_r1 / "remake_state.json"),
        "--set-slot", "talent=Presenter hand gently steadying the ceramic flask lid",
        "--slot-image", "talent=assets/presenter_hand.png",
        "--platform", "seedance", "--segment-max-s", "5",
        "--out", str(out_r2), "--lint",
    ])
    assert rc2 == 0
    m2 = json.loads((out_r2 / "upload_manifest.json").read_text(encoding="utf-8"))
    assert [u["slot_id"] for u in m2["uploads_full"]] == ["product", "talent"]

