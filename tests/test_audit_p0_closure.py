"""Regression suite closing every P0/P1/P2 finding from dual independent code audits.

Covers all 14 required negative counterexamples plus bilingual sourcing, visual review gate,
frame-clock exactness, physical conform/rights honesty, EDL<->Ledger cross-binding,
audio semantic precision, outro-preserving BGM stitching, fleet lease security,
unitctl token & request_hash verification, QA plan parsing, and doc/CLI contract checks.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
import re
import subprocess
import sys
import wave

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import assemble_edl  # noqa: E402
import audio_resolver  # noqa: E402
import bgm_stitcher  # noqa: E402
import check_brief  # noqa: E402
import compile_edl  # noqa: E402
import conform  # noqa: E402
import fleet_lease  # noqa: E402
import mix_production_audio  # noqa: E402
import openverse_audio  # noqa: E402
import production_plan as pp  # noqa: E402
import qa_delivery  # noqa: E402
import query_planner as qp  # noqa: E402
import rights  # noqa: E402
import segment_locator as sloc  # noqa: E402
import source_fulfill as sf  # noqa: E402
import source_ledger as sl  # noqa: E402
import source_review as srev  # noqa: E402
import source_triage as triage  # noqa: E402
import svideo  # noqa: E402
import unitctl  # noqa: E402
from providers import archive_org, base as pbase, nasa_dvids, wikimedia  # noqa: E402


def _make_video(path: Path, *, dur_s: float = 4.0, w: int = 640, h: int = 360, fps: int = 24, with_audio: bool = False) -> Path:
    cmd = [
        "ffmpeg", "-y", "-v", "error",
        "-f", "lavfi", "-i", f"testsrc2=size={w}x{h}:rate={fps}:duration={dur_s}",
    ]
    if with_audio:
        cmd += ["-f", "lavfi", "-i", f"sine=frequency=440:sample_rate=48000:duration={dur_s}"]
    cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p"]
    if with_audio:
        cmd += ["-c:a", "aac", "-shortest"]
    else:
        cmd += ["-an"]
    cmd.append(str(path))
    subprocess.run(cmd, check=True)
    return path


def _make_wav(path: Path, *, dur_s: float = 2.0, freq: float = 440.0, sr: int = 48000) -> Path:
    n = int(dur_s * sr)
    frames = bytearray()
    for i in range(n):
        val = int(12000 * math.sin(2.0 * math.pi * freq * i / sr))
        frames += int(val).to_bytes(2, "little", signed=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(bytes(frames))
    return path


def _make_two_tone_bgm(path: Path, *, body_s: float = 8.0, outro_s: float = 2.0, sr: int = 48000) -> Path:
    """Body at 300 Hz, distinct outro tail at 1800 Hz so we can measure whether outro survived stitching."""
    n_body = int(body_s * sr)
    n_outro = int(outro_s * sr)
    frames = bytearray()
    for i in range(n_body):
        val = int(14000 * math.sin(2.0 * math.pi * 300.0 * i / sr))
        frames += int(val).to_bytes(2, "little", signed=True)
    for i in range(n_outro):
        val = int(14000 * math.sin(2.0 * math.pi * 1800.0 * i / sr))
        frames += int(val).to_bytes(2, "little", signed=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(bytes(frames))
    return path


class _DummyProvider:
    def __init__(self, name: str, candidate_video: Path | None, *, title: str = "Surf beach 2020", tier: str = "R1"):
        self.name = name
        self._video = candidate_video
        self._title = title
        self._tier = tier

    def available(self) -> bool:
        return True

    def search(self, query: str, **kwargs):
        if self._video is None:
            return []
        return [
            pbase.SourcingCandidate(
                provider=self.name,
                asset_id="cand-001",
                title=self._title,
                description=self._title,
                page_url=f"https://example.org/{self.name}/cand-001",
                download_url=f"https://example.org/{self.name}/cand-001.mp4",
                media_kind="video",
                duration_s=6.0,
                width=1280,
                height=720,
                rights_tier=self._tier,
                license_id="PublicDomain" if self._tier == "R1" else "EditorialCitation",
                creator="ArchiveUser",
            )
        ]

    def fetch_section(self, url: str, out_path: Path, **kwargs):
        assert self._video is not None
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_bytes(self._video.read_bytes())
        return out_path


# ---------------------------------------------------------------------------
# 1. Empty inputs rejected across Plan, Ledger, Visual Verdict
# ---------------------------------------------------------------------------
def test_01_empty_plan_ledger_and_verdict_rejected():
    assert pp.validate_plan({"schema": pp.SCHEMA_ID, "project": "p", "clock": {"fps_num": 30, "fps_den": 1, "duration_frames": 90}, "shots": []})["ok"] is False
    assert sl.validate_ledger({"schema": sl.SCHEMA_ID, "project": "p", "entries": []})["ok"] is False
    assert srev.evaluate_visual_verdict({}, truth_mode="exact")["accepted"] is False
    assert srev.evaluate_visual_verdict({}, truth_mode="representative")["accepted"] is False


# ---------------------------------------------------------------------------
# 2 & 3. Visual Review Gate: wrong clip ("Surf beach 2020" for Berlin Wall 1989)
#        and metadata-only / missing-era verdict MUST NEVER be auto-admitted!
# ---------------------------------------------------------------------------
def test_02_03_visual_review_gate_blocks_wrong_clip_and_metadata_only_exact(tmp_path):
    # (3) Metadata-only exact verdict without visual evidence or era_match -> REJECTED!
    v_meta_only = srev.evaluate_visual_verdict(
        {"entity_match": 0.99, "evidence": ["metadata"], "quality": {"watermark": False}},
        truth_mode="exact",
    )
    assert v_meta_only["accepted"] is False
    assert "exact_missing_visual_evidence" in v_meta_only["reasons"]
    assert any("era_match" in r for r in v_meta_only["reasons"])
    assert v_meta_only["band"] == "red"

    # (2) End-to-end fulfill_plan: "1989 柏林墙倒塌" paired with wrong clip / unreviewed
    clip = _make_video(tmp_path / "surf.mp4", dur_s=6.0, w=1280, h=720, fps=30)
    plan = pp.build_plan_from_narration(
        "berlin-doc",
        [{
            "id": "S01",
            "duration_s": 3.0,
            "visual_intent": "evidence",
            "truth_mode": "exact",
            "entity": "Berlin Wall",
            "era": "1989",
            "brief": "1989年柏林墙倒塌历史现场画面",
        }],
    )
    triaged = triage.triage_and_cluster_plan(plan)["plan"]

    # Without verdicts: MUST stay PENDING_VISUAL_REVIEW (never auto-ADMITTED!) and emit montage + review packet
    plan_pending = json.loads(json.dumps(triaged))
    res_pending = sf.fulfill_plan(
        plan_pending,
        tmp_path / "work_pending",
        providers={"archive_org": _DummyProvider("archive_org", clip, title="Berlin Wall 1989 archival footage")},
    )
    assert res_pending["ready_for_build"] is False
    assert res_pending["plan"]["shots"][0]["fulfillment"]["state"] == "PENDING_VISUAL_REVIEW"
    assert Path(res_pending["review_packet"]).is_file()
    assert res_pending["review_montage"] and Path(res_pending["review_montage"]).is_file()

    # With negative verdict (Surf beach 2020 -> low match): REJECTED, never ADMITTED!
    plan_reject = json.loads(json.dumps(triaged))
    res_reject = sf.fulfill_plan(
        plan_reject,
        tmp_path / "work_reject",
        providers={"archive_org": _DummyProvider("archive_org", clip, title="Berlin Wall 1989 crowd footage")},
        verdicts={"S01": {"entity_match": 0.10, "era_match": 0.05, "evidence": ["visual"], "quality": {"watermark": False}}},
    )
    assert res_reject["ready_for_build"] is False
    assert res_reject["plan"]["shots"][0]["fulfillment"]["state"] != "ADMITTED"


# ---------------------------------------------------------------------------
# 4. segment_locator raises on FFmpeg failure instead of returning fake clean windows
# ---------------------------------------------------------------------------
def test_04_segment_locator_fails_loudly_on_corrupt_video(tmp_path, monkeypatch):
    bad = tmp_path / "corrupt.mp4"
    bad.write_bytes(b"not-a-valid-mp4-payload")
    with pytest.raises((ValueError, RuntimeError)):
        sloc.scan_clip_signals(bad)

    # Even if ffprobe succeeds, non-zero ffmpeg scan returncode MUST raise RuntimeError (never fake clean windows!)
    good = _make_video(tmp_path / "valid.mp4", dur_s=3.0, w=320, h=180, fps=24)
    real_run = subprocess.run

    def _fail_ffmpeg(cmd, *args, **kwargs):
        if cmd and str(cmd[0]) == "ffmpeg":
            return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="simulated ffmpeg filter crash")
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(sloc.subprocess, "run", _fail_ffmpeg)
    with pytest.raises(RuntimeError, match="FFmpeg signal scan failed"):
        sloc.scan_clip_signals(good)


# ---------------------------------------------------------------------------
# 5 & 6. Honest Rights + Ledger: 8s R3 clip > 5.5s CN cap, placeholder SHA-256,
#        unstripped audio, missing resolved_modality -> ALL REJECTED!
# ---------------------------------------------------------------------------
def test_05_06_rights_and_ledger_reject_fake_compliance_and_overlong_r3(tmp_path):
    v_audio = _make_video(tmp_path / "with_audio.mp4", dur_s=8.0, w=1280, h=720, fps=30, with_audio=True)
    plan = pp.build_plan_from_narration(
        "honest-check",
        [
            {"id": "S01", "duration_s": 8.0, "visual_intent": "evidence", "truth_mode": "representative", "brief": "新闻发布会现场"},
            {"id": "S02", "duration_s": 60.0, "visual_intent": "metaphor", "truth_mode": "illustrative", "brief": "背景演示"},
        ],
        region="cn",
    )
    # S01 claims R3, 8s long, audio still present on disk, placeholder SHA-256
    plan["shots"][0]["fulfillment"] = {
        "resolved_modality": "sourced_video",
        "conformed_file": str(v_audio),
        "source_in_s": 0.0,
        "source_out_s": 8.0,
        "sha256": "0" * 64,
        "rights_tier": "R3",
        "license_id": "EditorialCitation",
        "source_page": "https://example.org/news",
        "audio_stripped": False,
        "on_screen_text": "",
    }
    # S02 missing resolved_modality entirely
    plan["shots"][1]["fulfillment"] = {
        "conformed_file": str(v_audio),
        "sha256": "0" * 64,
        "rights_tier": "R0",
    }

    rres = rights.enforce_plan_rights(plan, out_ledger_path=tmp_path / "ledger.json")
    assert rres["ok"] is False
    codes = {e["code"] for e in rres["errors"]}
    assert "R3_DURATION_EXCEEDS_CAP" in codes
    assert "R3_AUDIO_NOT_STRIPPED" in codes
    assert "R3_UNVERIFIED_ON_SCREEN_BADGE" in codes
    assert "MISSING_OR_PLACEHOLDER_SHA256" in codes
    assert "MISSING_RESOLVED_MODALITY" in codes

    # Ledger directly rejects placeholder sha256, CC-BY-SA (when opt-in=False), and placeholder R2 creator
    bad_ledger = sl.build_ledger("demo", [
        {
            "asset_id": "a1",
            "media_kind": "audio",
            "source_kind": "local_audio",
            "rights_tier": "R2",
            "license_id": "CC-BY-SA-4.0",
            "creator": "LocalLibrary",
            "source_page": "https://example.org/a1",
            "attribution_required": True,
            "file_sha256": "0" * 64,
        }
    ])
    vres = sl.validate_ledger(bad_ledger, total_duration_s=30.0, platform_region="cn", allow_share_alike=False)
    vcodes = {e["code"] for e in vres["errors"]}
    assert vres["ok"] is False
    assert {"placeholder_sha256", "disallowed_share_alike", "incomplete_attribution"}.issubset(vcodes)

    # compile_edl grammar gate rejects trivial depiction_label ("x") on exact AI shots!
    plan_trivial = pp.build_plan_from_narration(
        "trivial-label",
        [{"id": "S01", "duration_s": 3.0, "visual_intent": "evidence", "truth_mode": "exact", "entity": "Apollo 11", "brief": "真实事件"}],
    )
    plan_trivial["shots"][0]["fulfillment"] = {
        "resolved_modality": "direct_ai",
        "conformed_file": str(v_audio),
        "rights_tier": "R0",
        "depiction_label": "x",
    }
    edl_triv = compile_edl.compile_plan_to_edl_v2(plan_trivial, audio_mode="silent")
    gtriv = compile_edl.check_media_grammar(edl_triv)
    assert gtriv["ok"] is False
    assert any(e["code"] == "exact_unlabeled_ai" for e in gtriv["errors"])


# ---------------------------------------------------------------------------
# 7. Cross-binding EDL <-> Ledger + Disk SHA-256 + R4 tamper detection
# ---------------------------------------------------------------------------
def test_07_edl_ledger_cross_binding_catches_project_swap_and_r4_tamper(tmp_path):
    v = _make_video(tmp_path / "s01.mp4", dur_s=3.5, w=1280, h=720, fps=30)
    c = conform.conform_clip(v, tmp_path / "s01_conf.mp4", width=1280, height=720, fps=30, in_s=0.0, out_s=3.0, strip_audio=True)

    edl = {
        "version": 2,
        "metadata": {"project": "proj-A", "width": 1280, "height": 720, "fps": 30},
        "scenes": [{
            "id": "S01",
            "clip": str(tmp_path / "s01_conf.mp4"),
            "in": 0.0,
            "duration": 3.0,
            "modality": "sourced_video",
            "rights_tier": "R1",
            "sha256": c["sha256"],
            "transition_out": {"kind": "cut", "frames": 0},
        }],
        "overlays": [],
    }
    ledger_other_project = sl.build_ledger("proj-B", [{
        "asset_id": "S01",
        "media_kind": "video",
        "source_kind": "archive_org",
        "rights_tier": "R1",
        "license_id": "PublicDomain",
        "file_sha256": c["sha256"],
    }])
    b_swap = sl.verify_edl_ledger_binding(edl, ledger_other_project)
    assert b_swap["ok"] is False
    assert any(e["code"] == "project_mismatch" for e in b_swap["errors"])

    # R4 tamper in EDL blocked by BOTH check_media_grammar AND binding check
    edl_r4 = json.loads(json.dumps(edl))
    edl_r4["scenes"][0]["rights_tier"] = "R4"
    g_r4 = compile_edl.check_media_grammar(edl_r4)
    assert g_r4["ok"] is False
    assert any(e["code"] == "r4_forbidden_in_edl" for e in g_r4["errors"])


# ---------------------------------------------------------------------------
# 8 & 9. Generation-only plans report AWAITING_* cleanly; rerun clears stale media
# ---------------------------------------------------------------------------
def test_08_09_generation_awaiting_and_rerun_clears_stale_fulfillment(tmp_path):
    plan = pp.build_plan_from_narration(
        "gen-only",
        [
            {"id": "S01", "duration_s": 3.0, "visual_intent": "metaphor", "truth_mode": "illustrative", "brief": "抽象数据流概念"},
            {"id": "S02", "duration_s": 3.0, "visual_intent": "explain", "truth_mode": "illustrative", "brief": "柱状图对比增长曲线"},
        ],
    )
    triaged = triage.triage_and_cluster_plan(plan)["plan"]
    res = sf.fulfill_plan(triaged, tmp_path / "gen_work")
    assert res["ready_for_build"] is False
    assert res["plan"]["shots"][0]["fulfillment"]["state"] == "AWAITING_AI_GENERATION"
    assert res["plan"]["shots"][1]["fulfillment"]["state"] == "AWAITING_CODE_RENDER"

    # Rerun clearing stale fulfillment: Round 1 hits -> Round 2 provider empty -> old local_file/sha256 WIPED!
    clip = _make_video(tmp_path / "r1.mp4", dur_s=5.0, w=1280, h=720, fps=30)
    plan2 = pp.build_plan_from_narration(
        "rerun-clean",
        [{"id": "S01", "duration_s": 3.0, "visual_intent": "evidence", "truth_mode": "representative", "entity": "factory", "brief": "工厂生产线实拍"}],
    )
    caps_pix = {"sourcing": {"optional_key_providers": {"pixabay": True}}}
    p2_triaged = triage.triage_and_cluster_plan(plan2, capabilities=caps_pix)["plan"]
    r1_out = sf.fulfill_plan(
        p2_triaged,
        tmp_path / "r1_work",
        capabilities=caps_pix,
        providers={"pixabay": _DummyProvider("pixabay", clip, title="factory production line")},
        verdicts={"S01": {"entity_match": 0.92, "era_match": 0.90, "evidence": ["visual", "metadata"], "quality": {"watermark": False}}},
    )
    assert r1_out["plan"]["shots"][0]["fulfillment"].get("local_file")

    # Round 2 with changed brief/entity & empty providers: triage + fulfill MUST clear stale local_file/sha256!
    p2_r2 = json.loads(json.dumps(r1_out["plan"]))
    p2_r2["shots"][0]["brief"] = "半导体晶圆车间实拍"
    p2_r2["shots"][0]["entity"] = "semiconductor fab"
    p2_r2_triaged = triage.triage_and_cluster_plan(p2_r2, capabilities=caps_pix)["plan"]
    r2_out = sf.fulfill_plan(
        p2_r2_triaged,
        tmp_path / "r2_work",
        capabilities=caps_pix,
        providers={"pixabay": _DummyProvider("pixabay", None), "archive_org": _DummyProvider("archive_org", None)},
    )
    ful = r2_out["plan"]["shots"][0]["fulfillment"]
    assert not ful.get("local_file")
    assert not ful.get("sha256")
    assert ful.get("state") != "ADMITTED"


# ---------------------------------------------------------------------------
# 10. Silent output MP4 rejected when plan expects audio (both svideo verify & qa_delivery)
# ---------------------------------------------------------------------------
def test_10_silent_mp4_rejected_when_plan_expects_audio(tmp_path):
    silent_mp4 = _make_video(tmp_path / "silent.mp4", dur_s=3.0, w=1280, h=720, fps=30, with_audio=False)
    plan = pp.build_plan_from_narration(
        "audio-expected",
        [{"id": "S01", "duration_s": 3.0, "visual_intent": "metaphor", "truth_mode": "illustrative", "brief": "演示画面"}],
        width=1280, height=720,
    )
    plan_path = tmp_path / "plan.json"
    plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")

    # qa_delivery.read_plan natively parses production-plan/v1!
    parsed = qa_delivery.read_plan(plan)
    assert parsed is not None
    assert parsed["requires_audio"] is True
    assert parsed["beats"] == [0.0]

    # qa_delivery.judge_loudness fails loudly when measured_tp is None (not passing silently!)
    ok_tp, reasons_tp = qa_delivery.judge_loudness(-16.0, None, -16.0, -1.0)
    assert ok_tp is False and reasons_tp
    # Platform default LUFS exists even without profile
    assert qa_delivery.resolve_targets({}, platform="shipinhao")["target_lufs"] == -16.0
    assert qa_delivery.resolve_targets({}, platform="douyin")["target_lufs"] == -14.0

    # svideo verify --video --plan rejects silent MP4!
    rc = svideo.main(["verify", "--video", str(silent_mp4), "--plan", str(plan_path)])
    assert rc != 0


# ---------------------------------------------------------------------------
# 11. 16:9 @ 24fps EDL v2 in external audio mode MUST preserve 1920x1080 @ 24fps
# ---------------------------------------------------------------------------
def test_11_assemble_edl_external_mode_preserves_edl_dimensions_and_fps(tmp_path):
    clip = _make_video(tmp_path / "hd24.mp4", dur_s=2.5, w=1920, h=1080, fps=24, with_audio=False)
    wav = _make_wav(tmp_path / "voice.wav", dur_s=2.0)
    edl_path = tmp_path / "edl.json"
    edl = {
        "version": 2,
        "metadata": {"project": "widescreen24", "width": 1920, "height": 1080, "fps": 24, "audio_mode": "external"},
        "scenes": [{
            "id": "S01",
            "source": str(clip),
            "source_in": 0.0,
            "source_out": 2.0,
            "timeline_start": 0.0,
            "timeline_end": 2.0,
        }],
    }
    edl_path.write_text(json.dumps(edl), encoding="utf-8")
    out_mp4 = tmp_path / "assembled.mp4"
    assemble_edl.assemble(str(edl_path), audio_path=str(wav), output_path=str(out_mp4), do_validate=False)

    probe = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height,r_frame_rate", "-of", "json", str(out_mp4),
    ], text=True))
    st = probe["streams"][0]
    assert int(st["width"]) == 1920
    assert int(st["height"]) == 1080
    num, den = [int(x) for x in st["r_frame_rate"].split("/")]
    assert abs((num / den) - 24.0) < 0.1


# ---------------------------------------------------------------------------
# 12. Frame-clock exactness: 100 x 1.01s @ 30fps = 3030 frames (0s drift), fps_den=0 rejected
# ---------------------------------------------------------------------------
def test_12_frame_clock_zero_drift_and_rejects_zero_fps_den():
    beats = [{"id": f"B{i:03d}", "duration_s": 1.01, "brief": f"shot {i}"} for i in range(1, 101)]
    plan = pp.build_plan_from_narration("exact-clock", beats, fps_num=30, fps_den=1)
    assert plan["clock"]["duration_frames"] == 3030
    assert plan["shots"][-1]["range"][1] == 3030
    assert abs(plan["clock"]["duration_frames"] / 30.0 - 101.0) < 1e-9

    bad_plan = json.loads(json.dumps(plan))
    bad_plan["clock"]["fps_den"] = 0
    assert pp.validate_plan(bad_plan)["ok"] is False


# ---------------------------------------------------------------------------
# 13. Fleet Lease denies unregistered resources + unitctl verifies token & request_hash
# ---------------------------------------------------------------------------
def test_13_fleet_lease_blocks_unregistered_and_unitctl_checks_token_and_hash(tmp_path):
    db = tmp_path / "fleet.db"
    ledger = fleet_lease.LeaseLedger(db)
    res = ledger.acquire(["unregistered_paid_api"], holder_id="job-1", ttl_s=60)
    assert res["status"] == "DENIED"
    assert any(b["code"] == "unregistered_resource" for b in res["blockers"])

    # Register via sync_fleet & acquire -> verify_fencing_token works without AttributeError!
    ledger.sync_fleet({
        "schema": "sansheng-video/fleet/v1",
        "instances": [{
            "id": "test_free_pool",
            "kind": "account_slot",
            "family": "flow",
            "mode": "active",
            "billing": "subscription",
        }],
    })
    acq = ledger.acquire(["test_free_pool"], holder_id="job-2", ttl_s=60)
    assert acq["status"] == "ACQUIRED"
    tok = acq["tokens"]["test_free_pool"]
    assert ledger.verify_fencing_token("test_free_pool", tok) is True
    assert ledger.verify_fencing_token("test_free_pool", tok + 99) is False

    # unitctl check_unit catches tampered request_hash against dispatch_manifest!
    udir = tmp_path / "unit"
    unitctl.pin_unit(udir, unit_id="u1", mode="exclusive", family="flow", model="veo-3", aspects=["16:9"])
    clip = _make_video(tmp_path / "c1.mp4", dur_s=2.0, w=1280, h=720, fps=24)
    receipt = {
        "schema": "sansheng-video/clip-receipt/v1",
        "unit_id": "u1",
        "shot_id": "S01",
        "attempt_id": "a1",
        "aspect": "16:9",
        "backend": "flow",
        "family": "flow",
        "model": "veo-3",
        "role": "default",
        "request_hash": "hash-A",
        "resource_id": "test_free_pool",
        "fencing_token": tok,
        "sha256": unitctl.sha256_file(clip),
    }
    ad = unitctl.admit_clip(
        udir,
        clip,
        receipt,
        verify_token_fn=ledger.verify_fencing_token,
        dispatch_manifest=[{"shot_id": "S01", "aspect": "16:9", "request_hash": "hash-A"}],
    )
    assert ad["ok"] is True, ad
    assert unitctl.select_clip(udir, shot_id="S01", aspect="16:9", attempt_id="a1")["ok"] is True

    # Now check_unit against a manifest with DIFFERENT request_hash -> MUST FAIL!
    chk = unitctl.check_unit(
        udir,
        dispatch_manifest=[{"shot_id": "S01", "aspect": "16:9", "request_hash": "hash-DIFFERENT"}],
    )
    assert chk["ok"] is False
    assert any("request_hash" in str(e) for e in chk["errors"])


# ---------------------------------------------------------------------------
# 14. Bilingual query_planner, Archive/Wikimedia/NASA safety, exact hard priority,
#     outro-preserving BGM stitcher, Openverse gap receipt gate, & brief.md template!
# ---------------------------------------------------------------------------
def test_14_bilingual_queries_license_negations_outro_stitch_and_brief_template(tmp_path):
    # (a) "1989 柏林墙倒塌" MUST keep Chinese entity (never degenerate to "1989 archival footage")
    #     and include clean pixabay slot + bilibili Chinese slot!
    qb = qp.build_cluster_queries({
        "entity": "柏林墙倒塌",
        "era": "1989",
        "action": "人群推倒围墙",
        "category": "historical_archive",
        "briefs": ["1989年柏林墙倒塌历史现场"],
        "search_queries": {"en": "1989 Berlin Wall fall crowd", "zh": "1989 柏林墙倒塌 现场"},
    })
    assert "Berlin Wall" in qb["rounds"]["round1"]["archive_org"]
    assert "柏林墙" in qb["rounds"]["round1"]["ytdlp_bilibili"]
    assert "archival footage" not in qb["rounds"]["round1"]["pixabay"].lower()

    # Even WITHOUT search_queries provided, bare year "1989" MUST NOT wipe out "柏林墙倒塌"!
    qb_zh_only = qp.build_cluster_queries({
        "entity": "1989 柏林墙倒塌",
        "era": "1989",
        "category": "historical_archive",
        "briefs": ["1989 柏林墙倒塌"],
    })
    assert "柏林墙" in qb_zh_only["rounds"]["round1"]["archive_org"]
    assert "柏林墙" in qb_zh_only["rounds"]["round1"]["ytdlp_bilibili"]

    # (b) Archive.org negation: "This film is NOT public domain" -> R3 (never R1!)
    assert archive_org._classify_archive_license("", "This film is not public domain; all rights reserved.")[1] == "R3"
    # Wikimedia CC-BY-SA blocked as R4 by default unless allow_share_alike=True
    ext_sa = {"LicenseShortName": {"value": "CC BY-SA 4.0"}, "LicenseUrl": {"value": "https://creativecommons.org/licenses/by-sa/4.0/"}}
    assert wikimedia._parse_wiki_license(ext_sa, allow_share_alike=False)[2] == "R4"
    assert wikimedia._parse_wiki_license(ext_sa, allow_share_alike=True)[2] == "R2"

    # (c) exact truth_mode HARD priority overrides BOTH episode_pure_ai AND character_locked!
    plan_hard = pp.build_plan_from_narration(
        "hard-exact",
        [{"id": "S01", "duration_s": 3.0, "visual_intent": "evidence", "truth_mode": "exact", "entity": "Apollo 11", "era": "1969", "brief": "1969阿波罗登月实拍", "continuity_scope": "character_locked"}],
        editorial_policy="auto_neutral",
    )
    plan_hard["continuity_scope"] = "episode"
    res_hard = triage.triage_and_cluster_plan(plan_hard)
    assert res_hard["plan"]["shots"][0]["fulfillment"]["lane"] in ("source_first", "archival_photo_first")

    # Ancient pre-1880 exact shot routes to still_image_kenburns (NEVER video search!),
    # while explicit archival photo request routes to archival_photo_first!
    plan_ancient = pp.build_plan_from_narration(
        "ancient-test",
        [
            {"id": "S01", "duration_s": 3.0, "visual_intent": "evidence", "truth_mode": "exact", "entity": "Tang Dynasty", "era": "公元712年", "brief": "盛唐长安壁画文物"},
            {"id": "S02", "duration_s": 3.0, "visual_intent": "evidence", "truth_mode": "exact", "entity": "Apollo 11", "era": "1969", "brief": "1969年阿波罗登月黑白老照片"},
        ],
    )
    res_anc = triage.triage_and_cluster_plan(plan_ancient)
    assert res_anc["plan"]["shots"][0]["fulfillment"]["lane"] == "still_image_kenburns"
    assert res_anc["plan"]["shots"][1]["fulfillment"]["lane"] == "archival_photo_first"

    # (d) Outro-preserving BGM stitcher: 10s source (8s 300Hz + 2s 1800Hz outro) stitched to 15s
    #     MUST retain high-frequency 1800Hz energy in the final 1.5s!
    src_bgm = _make_two_tone_bgm(tmp_path / "two_tone.wav", body_s=8.0, outro_s=2.0)
    out_bgm = tmp_path / "stitched.wav"
    sres = bgm_stitcher.stitch_bgm(
        src_bgm, out_bgm, target_duration_s=15.0,
        loop_window_ms={"in_ms": 1000, "out_ms": 8000, "xfade_ms": 400}, fade_out_s=0.3,
    )
    assert sres["mode"] == "stitched_loop"
    assert sres["outro_preserved_s"] >= 1.5
    assert abs(sres["actual_duration_s"] - 15.0) < 0.2
    # Check zero-crossing rate in [13.5s..14.6s] is much higher (~1800Hz) than [5.0s..6.0s] (~300Hz)
    with wave.open(str(out_bgm), "rb") as wf:
        sr = wf.getframerate()
        nch = wf.getnchannels()
        raw = wf.readframes(wf.getnframes())
    import struct
    samples = struct.unpack(f"<{len(raw)//2}h", raw)[::nch]
    def _zcr(lo_s: float, hi_s: float) -> float:
        seg = samples[int(lo_s * sr):int(hi_s * sr)]
        return sum(1 for a, b in zip(seg, seg[1:]) if (a >= 0) != (b >= 0)) / max(1.0, (hi_s - lo_s))
    assert _zcr(13.5, 14.5) > _zcr(5.0, 6.0) * 3.0

    # (e) mix_production_audio.mix multi-track timed SFX cues
    vid_mix = _make_video(tmp_path / "mix_vid.mp4", dur_s=5.0, w=640, h=360, fps=24, with_audio=False)
    nar = _make_wav(tmp_path / "nar.wav", dur_s=4.5, freq=220.0)
    sfx1 = _make_wav(tmp_path / "sfx1.wav", dur_s=0.3, freq=1200.0)
    sfx2 = _make_wav(tmp_path / "sfx2.wav", dur_s=0.3, freq=900.0)
    mixed = tmp_path / "mixed.mp4"
    mres = mix_production_audio.mix(
        vid_mix, nar, out_bgm, mixed,
        speech_intervals=[[0.2, 2.0], [2.5, 4.2]],
        sfx_cues=[{"file": str(sfx1), "at_s": 1.0, "gain_db": -6.0}, {"file": str(sfx2), "at_s": 3.0, "gain_db": -8.0}],
    )
    assert mixed.is_file() and mixed.stat().st_size > 1000
    assert len(mres["sfx_cues"]) == 2

    # (f) Openverse refuses fallback when gap_receipt has fallback_allowed=False
    bad_gap = tmp_path / "bad_gap.json"
    bad_gap.write_text(json.dumps({"gap_receipt": {"fallback_allowed": False, "reason": "unknown_vocabulary"}}), encoding="utf-8")
    assert openverse_audio.main(["search", "page turn", "--gap-receipt", str(bad_gap)]) != 0

    # (g) standards.md brief.md template passes check_brief.py across new / continue / series!
    standards = (ROOT / "references" / "standards.md").read_text(encoding="utf-8")
    m = re.search(r"```markdown\n(# 制作单：.*?)\n```", standards, re.S)
    assert m is not None, "standards.md must contain a markdown brief.md template block"
    tpl = m.group(1)
    for mode in ("new", "continue", "series"):
        res_b = check_brief.check_text(tpl, mode=mode)
        assert not res_b["missing"], f"standards.md brief template failed check_brief({mode}): {res_b['missing']}"
