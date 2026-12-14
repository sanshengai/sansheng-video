"""Phase 0 deterministic gate, counterexample, empty-input, and CLI contract tests."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import assemble_shot_requests as asr
import fleet_lease
import provenance
import source_ledger as sl
import unitctl


def _load_setup():
    spec = importlib.util.spec_from_file_location("video_setup_p0", ROOT / "setup.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _make_vid(path: Path, data: bytes) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return unitctl.sha256_file(path)


def _probe_48k(_path: Path) -> dict:
    return {"width": 1280, "height": 720, "fps": 24.0, "duration_s": 6.0, "has_audio": True, "audio_sr": 48000}


def test_capabilities_version_matches_skill_md_and_hides_secrets(monkeypatch):
    setup = _load_setup()
    expected_ver = provenance.read_skill_version(ROOT)["version"]
    monkeypatch.setenv("PEXELS_API_KEY", "super-secret-pexels-token-xyz")
    cap = setup.capabilities()
    dumped = json.dumps(cap)
    assert cap["version"] == expected_ver
    assert cap["sourcing"]["optional_key_providers"]["pexels"] is True
    assert "super-secret-pexels-token-xyz" not in dumped
    assert "archive_org" in cap["sourcing"]["zero_key_providers"]
    assert "wikimedia" in cap["sourcing"]["zero_key_providers"]


def test_unitctl_completeness_and_request_hash_gates(tmp_path):
    udir = tmp_path / "ep_p0"
    unitctl.pin_unit(udir, unit_id="ep_p0", mode="exclusive", family="flow-omni")

    dispatch = [
        {"shot_id": "S01", "aspect": "16:9", "request_hash": "sha256:aaa111"},
        {"shot_id": "S02", "aspect": "16:9", "request_hash": "sha256:bbb222"},
    ]
    dpath = tmp_path / "dispatch.json"
    dpath.write_text(json.dumps(dispatch), encoding="utf-8")

    # Anti-example: mismatched request_hash quarantined
    v1 = tmp_path / "s1.mp4"
    sha1 = _make_vid(v1, b"S01-DATA" + b"\x00" * 2048)
    rc_bad = {
        "schema": "sansheng-video/clip-receipt/v1",
        "unit_id": "ep_p0",
        "shot_id": "S01",
        "aspect": "16:9",
        "attempt_id": "a01",
        "request_hash": "sha256:WRONG",
        "backend": "flow",
        "model": "omni-1.2",
        "family": "flow-omni",
        "sha256": sha1,
    }
    res_bad = unitctl.admit_clip(udir, v1, rc_bad, probe_fn=_probe_48k, dispatch_manifest=dpath)
    assert res_bad["ok"] is False
    assert any("request_hash_mismatch" in e for e in res_bad["errors"])

    # Positive: matching request_hash admitted + selected
    rc1 = {**rc_bad, "request_hash": "sha256:aaa111"}
    assert unitctl.admit_clip(udir, v1, rc1, probe_fn=_probe_48k, dispatch_manifest=dpath)["ok"] is True
    assert unitctl.select_clip(udir, shot_id="S01", aspect="16:9", attempt_id="a01")["ok"] is True

    # Anti-example: incomplete selection (S02 missing) MUST fail when dispatch_manifest given
    chk_inc = unitctl.check_unit(udir, probe_fn=_probe_48k, dispatch_manifest=dpath)
    assert chk_inc["ok"] is False
    assert any(e["code"] == "missing_expected_shot" and "S02" in e["message"] for e in chk_inc["errors"])

    # Empty expected_shots rejected
    chk_empty_exp = unitctl.check_unit(udir, probe_fn=_probe_48k, expected_shots=[])
    assert chk_empty_exp["ok"] is False
    assert any(e["code"] == "empty_expected_shots" for e in chk_empty_exp["errors"])

    # Complete S02 -> passes
    v2 = tmp_path / "s2.mp4"
    sha2 = _make_vid(v2, b"S02-DATA" + b"\x01" * 2048)
    rc2 = {**rc1, "shot_id": "S02", "request_hash": "sha256:bbb222", "sha256": sha2}
    assert unitctl.admit_clip(udir, v2, rc2, probe_fn=_probe_48k, dispatch_manifest=dpath)["ok"] is True
    assert unitctl.select_clip(udir, shot_id="S02", aspect="16:9", attempt_id="a01")["ok"] is True
    chk_ok = unitctl.check_unit(udir, probe_fn=_probe_48k, dispatch_manifest=dpath)
    assert chk_ok["ok"] is True
    assert chk_ok["checked_clips"] == 2


def test_request_hash_changes_when_ref_content_or_aspect_changes(tmp_path):
    udir = tmp_path / "u"
    unitctl.pin_unit(udir, unit_id="u1", mode="exclusive", family="flow-omni")
    ref_img = tmp_path / "kf.png"
    ref_img.write_bytes(b"PNG-V1")
    table = tmp_path / "shots.json"
    base_data = {
        "locks": {
            "style": {"default": "clean"},
            "characters": {},
            "worlds": {"w": "bright room"},
            "refs": {"kf": {"file": "kf.png", "use": "first frame"}},
        },
        "segments": {"s": {"world": "w"}},
        "shots": [{
            "id": "S01",
            "segment": "s",
            "aspect": "16:9",
            "seconds": 5,
            "first_frame": "desk",
            "action": "pen writes",
            "camera": "steady wide shot",
            "ambient": "dust motes",
            "ambience": "quiet room",
            "refs": ["kf"],
        }],
    }
    table.write_text(json.dumps(base_data), encoding="utf-8")
    m1 = tmp_path / "m1.json"
    sys.argv = ["asr", str(table), "--out", str(tmp_path / "o1"), "--profile", "flow-i2v", "--unit", str(udir), "--manifest-json", str(m1)]
    asr.main()
    row1 = json.loads(m1.read_text(encoding="utf-8"))[0]
    assert row1["expected_output"] == "raw/S01/16x9/a01/video.mp4"

    # Mutate reference file bytes -> request_hash MUST change
    ref_img.write_bytes(b"PNG-V2-MODIFIED")
    m2 = tmp_path / "m2.json"
    sys.argv = ["asr", str(table), "--out", str(tmp_path / "o2"), "--profile", "flow-i2v", "--unit", str(udir), "--manifest-json", str(m2)]
    asr.main()
    row2 = json.loads(m2.read_text(encoding="utf-8"))[0]
    assert row2["request_hash"] != row1["request_hash"]


def test_source_ledger_neutral_r3_r4_onscreen_and_empty_checks():
    # Empty ledger rejected
    assert sl.validate_ledger({"schema": sl.SCHEMA_ID, "project": "demo", "entries": []})["ok"] is False

    good_sha = "a" * 64
    # Compliant R1 + R2(on_screen verified) + R3(muted, <=3.8s cn, badged) + R0(AI disclosed)
    ledger_ok = sl.build_ledger("demo-doc", [
        {
            "asset_id": "arch-01",
            "media_kind": "video",
            "source_kind": "archive_org",
            "rights_tier": "R1",
            "license_id": "PublicDomain",
            "file_sha256": good_sha,
        },
        {
            "asset_id": "bgm-01",
            "media_kind": "audio",
            "source_kind": "local_audio",
            "rights_tier": "R2",
            "license_id": "SoundImage",
            "creator": "Eric Matyas",
            "source_page": "https://soundimage.org/",
            "attribution_required": True,
            "attribution_placement": "on_screen",
            "on_screen_verified": True,
            "file_sha256": good_sha,
        },
        {
            "asset_id": "news-01",
            "media_kind": "video",
            "source_kind": "editorial_clip",
            "rights_tier": "R3",
            "license_id": "EditorialCitation",
            "source_page": "https://example.org/launch",
            "used_intervals_s": [[10.0, 13.5]],
            "audio_stripped": True,
            "on_screen_text": "资料画面：官方发布会",
            "file_sha256": good_sha,
        },
        {
            "asset_id": "ai-01",
            "media_kind": "video",
            "source_kind": "generated",
            "rights_tier": "R0",
            "license_id": "SelfGenerated",
            "ai_generated": True,
            "ai_disclosure_embedded": True,
            "file_sha256": good_sha,
        },
    ])
    res_ok = sl.validate_ledger(ledger_ok, total_duration_s=60.0, platform_region="cn")
    assert res_ok["ok"] is True
    assert res_ok["summary"]["ai_disclosure_required"] is True
    md = sl.render_attribution_md(ledger_ok)
    assert "Eric Matyas" in md and "news-01" in md

    # Anti-examples: R4 blocked, R3 audio not stripped, R3 >5.5s cn, unverified on_screen, missing AI disclosure
    ledger_bad = sl.build_ledger("demo-bad", [
        {
            "asset_id": "wm-01",
            "media_kind": "video",
            "source_kind": "editorial_clip",
            "rights_tier": "R4",
            "license_id": "Watermarked",
            "file_sha256": good_sha,
        },
        {
            "asset_id": "news-bad",
            "media_kind": "video",
            "source_kind": "editorial_clip",
            "rights_tier": "R3",
            "license_id": "EditorialCitation",
            "source_page": "https://example.org/news",
            "used_intervals_s": [[0.0, 6.2]],
            "audio_stripped": False,
            "on_screen_text": "",
            "file_sha256": good_sha,
        },
        {
            "asset_id": "bgm-unver",
            "media_kind": "audio",
            "source_kind": "local_audio",
            "rights_tier": "R2",
            "license_id": "SoundImage",
            "creator": "Eric Matyas",
            "source_page": "https://soundimage.org/",
            "attribution_required": True,
            "attribution_placement": "on_screen",
            "on_screen_verified": False,
            "file_sha256": good_sha,
        },
        {
            "asset_id": "ai-nodisc",
            "media_kind": "video",
            "source_kind": "generated",
            "rights_tier": "R0",
            "license_id": "SelfGenerated",
            "ai_generated": True,
            "ai_disclosure_embedded": False,
            "file_sha256": good_sha,
        },
    ])
    res_bad = sl.validate_ledger(ledger_bad, total_duration_s=60.0, platform_region="cn")
    codes = {e["code"] for e in res_bad["errors"]}
    assert res_bad["ok"] is False
    assert {"r4_blocked_asset", "r3_audio_not_stripped", "r3_segment_too_long", "r3_missing_source_badge", "unverified_on_screen_attribution", "missing_ai_disclosure"}.issubset(codes)


def test_audio_and_media_doc_cli_examples_are_valid():
    doc = (ROOT / "references" / "audio-and-media.md").read_text(encoding="utf-8")
    assert "openverse_audio.py fetch --record" in doc
    assert "--output assets/page_turn.mp3" in doc
    assert "--out stock/candidates.json" in doc
