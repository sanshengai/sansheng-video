"""Comprehensive tests for Phase 2A & 2B: IR, reverse-focused triage, clustering, FFmpeg locator, conform, neutral rights, EDL v2."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import compile_edl
import conform
import production_plan as pp
from providers.base import SourcingCandidate
import query_planner as qp
import rights
import segment_locator as sloc
import source_fulfill as sf
import source_review as srev
import source_triage as triage


def _make_test_video(path: Path, *, dur_s: float = 5.0, w: int = 640, h: int = 360, fps: int = 30, src_expr: str | None = None, color: str = "blue") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    inp = src_expr or f"color=c={color}:s={w}x{h}:r={fps}:d={dur_s}"
    cmd = [
        "ffmpeg", "-y", "-v", "error",
        "-f", "lavfi", "-i", inp,
        "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path),
    ]
    subprocess.run(cmd, check=True, timeout=30)
    return path


def test_production_plan_integer_clock_and_exact_anchor_gate():
    beats = [
        {"id": "S01", "duration_s": 3.0, "visual_intent": "evidence", "truth_mode": "exact", "entity": "Apollo 11", "era": "1969", "brief": "Apollo 11 Saturn V launch"},
        {"id": "S02", "duration_s": 3.5, "visual_intent": "context", "truth_mode": "illustrative", "brief": "自然风光日落山脉空镜"},
        {"id": "S03", "duration_s": 4.0, "visual_intent": "explain", "truth_mode": "illustrative", "brief": "公式推导与数据对比柱状图"},
    ]
    plan = pp.build_plan_from_narration("test-doc", beats, fps_num=30, fps_den=1)
    assert pp.validate_plan(plan)["ok"] is True
    assert plan["clock"]["duration_frames"] == 315

    # Anti-example: exact shot missing entity anchor MUST fail
    bad_plan = json.loads(json.dumps(plan))
    bad_plan["shots"][0]["entity"] = ""
    res_bad = pp.validate_plan(bad_plan)
    assert res_bad["ok"] is False
    assert any(e["code"] == "exact_missing_entity_anchor" for e in res_bad["errors"])

    # Anti-example: empty shots rejected
    assert pp.validate_plan({**plan, "shots": []})["ok"] is False


def test_reverse_focused_triage_skips_nature_and_clusters_high_value_shots():
    # 20 nature/abstract shots -> 0 sourcing clusters (0 network requests!)
    nature_beats = [
        {"id": f"N{i:02d}", "duration_s": 3.0, "visual_intent": "context", "truth_mode": "illustrative", "brief": "清晨森林阳光自然风光空镜"}
        for i in range(1, 21)
    ]
    p_nat = pp.build_plan_from_narration("nature-only", nature_beats)
    res_nat = triage.triage_and_cluster_plan(p_nat)
    assert res_nat["quote"]["source_clusters"] == 0
    assert res_nat["quote"]["lane_counts"].get("direct_ai") == 20

    # 6 shots sharing same historical entity -> merged into 1 single cluster!
    hist_beats = [
        {"id": f"H{i:02d}", "duration_s": 3.0, "visual_intent": "evidence", "truth_mode": "exact", "entity": "Apollo 11", "era": "1969", "brief": f"1969年阿波罗11号登月历史档案片段 {i}"}
        for i in range(1, 7)
    ]
    p_hist = pp.build_plan_from_narration("apollo-doc", hist_beats)
    res_hist = triage.triage_and_cluster_plan(p_hist)
    assert res_hist["quote"]["source_clusters"] == 1
    assert res_hist["quote"]["query_reduction_vs_per_shot"] >= 0.80
    assert res_hist["clusters"][0]["providers"][0] == "nasa_dvids"
    assert "archive_org" in res_hist["clusters"][0]["providers"]

    # Query planner strips Chinese poetic rhetoric
    qb = qp.build_cluster_queries(res_hist["clusters"][0])
    assert "Apollo 11" in qb["rounds"]["round1"]["archive_org"]
    assert "浪潮澎湃" not in qb["rounds"]["round1"]["archive_org"]


def test_segment_locator_and_double_evidence_vlm_gate(tmp_path):
    # Anti-example: pure frozen solid-color clip MUST be rejected by freezedetect
    v_frozen = _make_test_video(tmp_path / "frozen.mp4", dur_s=4.0, color="blue")
    scan_frz = sloc.scan_clip_signals(v_frozen)
    assert sloc.select_golden_windows(scan_frz, target_s=2.5, handle_s=0.3) == []

    # Positive: 2s solid blue cut into 4.5s live moving testsrc2 -> selects cleanly inside moving shot after cut!
    v_blue = _make_test_video(tmp_path / "b.mp4", dur_s=2.0, color="blue")
    v_move = _make_test_video(tmp_path / "m.mp4", dur_s=4.5, src_expr="testsrc2=size=640x360:rate=30:duration=4.5")
    joined = tmp_path / "joined.mp4"
    lst = tmp_path / "list.txt"
    lst.write_text(f"file '{v_blue}'\nfile '{v_move}'\n", encoding="utf-8")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(joined)], check=True)

    scan = sloc.scan_clip_signals(joined)
    assert len(scan["cuts"]) >= 1
    wins = sloc.select_golden_windows(scan, target_s=2.5, handle_s=0.3)
    assert wins
    # Selected window must sit cleanly inside the 4.5s moving segment (after the 2.0s cut + 0.4s inset!)
    assert wins[0]["in_s"] >= 2.2
    assert wins[0]["internal_cuts"] == 0

    # Contact sheet builds cleanly
    cs = srev.build_window_contact_sheet(joined, tmp_path / "sheet.png", in_s=wins[0]["in_s"], out_s=wins[0]["out_s"])
    assert cs.is_file() and cs.stat().st_size > 512

    # VLM Double-Evidence Rule: empty verdict rejected; single visual evidence for exact rejected
    assert srev.evaluate_visual_verdict({}, truth_mode="exact")["accepted"] is False
    single_ev = srev.evaluate_visual_verdict(
        {"entity_match": 0.92, "era_match": 0.90, "evidence": ["visual"], "quality": {"watermark": False, "burned_text_ratio": 0.0}},
        truth_mode="exact",
    )
    assert single_ev["accepted"] is False
    assert single_ev["effective_truth_mode"] == "representative"
    assert "exact_missing_second_independent_evidence" in single_ev["reasons"]

    # Double evidence (visual + archive_record) accepted!
    double_ev = srev.evaluate_visual_verdict(
        {"entity_match": 0.92, "era_match": 0.90, "evidence": ["visual", "archive_record"], "quality": {"watermark": False, "burned_text_ratio": 0.0}},
        truth_mode="exact",
    )
    assert double_ev["accepted"] is True

    # Watermark rejected
    wm_ev = srev.evaluate_visual_verdict(
        {"entity_match": 0.95, "evidence": ["metadata"], "quality": {"watermark": True}},
        truth_mode="representative",
    )
    assert wm_ev["accepted"] is False


def test_cluster_global_assignment_enforces_gap_and_single_source_cap():
    shots = ["S01", "S02", "S03", "S04", "S05"]
    durs = {s: 3.0 for s in shots}
    # Single source trying to monopolize all 5 shots (cap for 5 shots = floor(5*0.4) = 2!)
    pool = [
        {"source_key": "archive:vidA", "in_s": 0.0, "out_s": 4.0, "score": 0.99},
        {"source_key": "archive:vidA", "in_s": 20.0, "out_s": 24.0, "score": 0.98},
        {"source_key": "archive:vidA", "in_s": 40.0, "out_s": 44.0, "score": 0.97},
        {"source_key": "archive:vidB", "in_s": 0.0, "out_s": 4.0, "score": 0.90},
        {"source_key": "archive:vidB", "in_s": 5.0, "out_s": 9.0, "score": 0.89},  # Too close (<10s gap!)
    ]
    assigned = sf.assign_cluster_windows(shots, durs, pool, min_same_source_gap_s=10.0)
    src_counts = {}
    for v in assigned.values():
        src_counts[v["source_key"]] = src_counts.get(v["source_key"], 0) + 1
    assert src_counts.get("archive:vidA", 0) <= 2
    assert src_counts.get("archive:vidB", 0) == 1  # Second vidB window blocked by 10s gap!


def test_conform_pillarbox_neutral_r3_direct_pass_and_edl_v2_grammar(tmp_path):
    # 4:3 archival video conformed to 16:9 30fps BT.709 with pillarbox + badge (zero minterpolate)
    v43 = _make_test_video(tmp_path / "arch43.mp4", dur_s=5.0, w=640, h=480, fps=25, color="darkgreen")
    out_conf = tmp_path / "conformed_s01.mp4"
    cres = conform.conform_clip(
        v43, out_conf, width=1280, height=720, fps=30,
        in_s=0.5, out_s=4.0, strip_audio=True, badge_text="资料画面：NASA Archive",
    )
    assert cres["ok"] is True
    assert cres["width"] == 1280 and cres["height"] == 720
    assert abs(cres["fps"] - 30.0) <= 0.1
    assert abs(cres["start_time"]) <= 0.001

    v_ai_raw = _make_test_video(tmp_path / "ai_s02_raw.mp4", dur_s=4.5, w=1280, h=720, fps=30, color="navy")
    v_ai = tmp_path / "conformed_s02.mp4"
    cres_ai = conform.conform_clip(
        v_ai_raw, v_ai, width=1280, height=720, fps=30,
        in_s=0.0, out_s=4.0, strip_audio=True, ai_disclosure_note="AI generated concept animation",
    )
    assert cres_ai["ok"] is True
    assert cres_ai["ai_disclosure_embedded"] is True
    assert cres["audio_stripped_verified"] is True
    assert cres["on_screen_verified"] is True

    # Build 2-shot hybrid plan: S01 physically conformed R3 editorial clip (3.5s <= 5.5s CN, muted & badged) + S02 AI
    plan = pp.build_plan_from_narration(
        "hybrid-test",
        [
            {"id": "S01", "duration_s": 3.5, "visual_intent": "evidence", "truth_mode": "representative", "brief": "发布会画面"},
            {"id": "S02", "duration_s": 3.5, "visual_intent": "metaphor", "truth_mode": "illustrative", "brief": "概念动画"},
        ],
        width=1280, height=720, editorial_policy="auto_neutral", region="cn",
    )
    # Build a 40s plan (S01=3.5s R3 = 8.75% <= 12%, S02=36.5s AI) to validate full ledger pass!
    plan["shots"][1]["range"] = [105, 1200]
    plan["clock"]["duration_frames"] = 1200
    plan["shots"][0]["transition_out"] = {"kind": "dissolve", "frames": 12}  # Should auto-downgrade to cut!
    plan["shots"][0]["fulfillment"] = {
        "resolved_modality": "sourced_video",
        "provider": "ytdlp_editorial",
        "conformed_file": str(out_conf),
        "conformed_in_s": cres["recommended_edl_in_s"],
        "source_in_s": 0.5,
        "source_out_s": 4.0,  # 3.5s <= 5.5s CN cap
        "sha256": cres["sha256"],
        "rights_tier": "R3",
        "license_id": "EditorialCitation",
        "source_page": "https://example.org/keynote",
        "creator": "TechKeynote",
        "audio_stripped": cres["audio_stripped_verified"],
        "audio_stripped_verified": cres["audio_stripped_verified"],
        "on_screen_text": "资料画面：NASA Archive",
        "on_screen_verified": cres["on_screen_verified"],
    }
    plan["shots"][1]["fulfillment"] = {
        "resolved_modality": "direct_ai",
        "conformed_file": str(v_ai),
        "conformed_in_s": cres_ai["recommended_edl_in_s"],
        "sha256": cres_ai["sha256"],
        "rights_tier": "R0",
        "ai_disclosure_embedded": cres_ai["ai_disclosure_embedded"],
    }

    rres = rights.enforce_plan_rights(
        plan,
        out_ledger_path=tmp_path / "source-ledger.json",
        out_attribution_path=tmp_path / "ATTRIBUTION.md",
    )
    assert rres["ok"] is True
    assert plan["shots"][0]["fulfillment"]["audio_stripped"] is True
    assert plan["shots"][0]["fulfillment"]["source_out_s"] - plan["shots"][0]["fulfillment"]["source_in_s"] <= 5.5
    assert (tmp_path / "source-ledger.json").is_file()

    edl = compile_edl.compile_plan_to_edl_v2(plan, audio_mode="silent", source_ledger_rel="source-ledger.json")
    assert edl["scenes"][0]["transition_out"]["kind"] == "cut"
    assert compile_edl.check_media_grammar(edl)["ok"] is True

    # Anti-example: explicit unfixed dissolve across real <-> ai fails grammar gate
    edl["scenes"][0]["transition_out"]["kind"] = "dissolve"
    gbad = compile_edl.check_media_grammar(edl)
    assert gbad["ok"] is False
    assert any(e["code"] == "ai_real_dissolve_forbidden" for e in gbad["errors"])


def test_pixabay_provider_env_fallback_24h_cache_and_secret_redaction(tmp_path, monkeypatch):
    from providers import base as pbase
    from providers.pixabay import PixabayOptionalProvider

    # Secret query redaction check
    redacted = pbase.redact_secrets("https://pixabay.com/api/videos/?key=SECRET-12345&q=office")
    assert "SECRET-12345" not in redacted
    assert "key=***" in redacted

    # Anti-example: missing env + missing .env returns unavailable & []
    monkeypatch.delenv("PIXABAY_API_KEY", raising=False)
    missing_env = tmp_path / "missing.env"
    p_empty = PixabayOptionalProvider(env_file=missing_env)
    assert p_empty.available() is False
    assert p_empty.search("modern office") == []

    # Positive: reads from .env file cleanly, caches with secret-free key, returns HD R1 MP4
    env_file = tmp_path / ".env"
    env_file.write_text("# comment\nPIXABAY_API_KEY=fake-test-pixabay-token\n", encoding="utf-8")
    p_ok = PixabayOptionalProvider(env_file=env_file)
    assert p_ok.available() is True

    calls = []
    def _fake_get(url, **kwargs):
        calls.append((url, kwargs))
        return {
            "hits": [
                {
                    "id": 998877,
                    "pageURL": "https://pixabay.com/videos/id-998877/",
                    "tags": "modern office, coding, laptop",
                    "user": "DemoFilmer",
                    "duration": 14,
                    "videos": {
                        "large": {"url": "https://cdn.pixabay.com/video/large.mp4", "width": 1920, "height": 1080, "thumbnail": "https://i.vimeocdn.com/t.jpg"},
                        "medium": {"url": "https://cdn.pixabay.com/video/med.mp4", "width": 1280, "height": 720},
                    },
                }
            ]
        }

    monkeypatch.setattr("providers.pixabay.http_get_json", _fake_get)
    hits = p_ok.search("modern office", limit=2, cache_dir=tmp_path / "cache")
    assert len(hits) == 1
    assert hits[0].provider == "pixabay"
    assert hits[0].rights_tier == "R1"
    assert hits[0].width == 1920 and hits[0].height == 1080
    assert calls[0][1]["cache_ttl_s"] == 86400
    assert "fake-test-pixabay-token" not in str(calls[0][1]["cache_key"])

    # Triage routes industrial_workplace & real_landmark_city to pixabay when key ready
    cap = {"sourcing": {"ytdlp_ready": True, "optional_key_providers": {"pixabay": True, "pexels": False}}}
    provs = triage.recommended_providers("industrial_workplace", capabilities=cap)
    assert provs[0] == "pixabay"
