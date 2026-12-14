"""Unit and anti-example tests for unit-level backend pinning & 3-gate provenance (unitctl.py)."""
from __future__ import annotations

import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import unitctl


def _make_dummy_video(path: Path, payload: bytes = b"FAKE-MP4-HEADER" + b"\x00" * 4096) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    return unitctl.sha256_file(path)


def _probe_48k(_path: Path) -> dict:
    return {"width": 1280, "height": 720, "fps": 24.0, "duration_s": 8.0, "has_audio": True, "audio_sr": 48000}


def _probe_32k_h3(_path: Path) -> dict:
    return {"width": 1280, "height": 704, "fps": 24.0, "duration_s": 7.3, "has_audio": True, "audio_sr": 32000}


def test_exclusive_pin_dispatch_gate_blocks_mismatch_dialogue_and_empty(tmp_path):
    unit = unitctl.pin_unit(tmp_path / "ep101", unit_id="ep101", mode="exclusive", family="openweights-h3")

    # Empty shot list rejected
    empty = unitctl.check_dispatch(unit, [])
    assert empty["ok"] is False
    assert empty["errors"][0]["code"] == "empty_shots"

    # Matching non-dialogue shot passes
    ok = unitctl.check_dispatch(unit, [
        {"shot_id": "S01", "aspect": "16:9", "family": "openweights-h3", "has_dialogue": False},
    ])
    assert ok["ok"] is True

    # Wrong family shot rejected
    mix = unitctl.check_dispatch(unit, [
        {"shot_id": "S01", "aspect": "16:9", "family": "openweights-h3"},
        {"shot_id": "S02", "aspect": "16:9", "family": "flow-omni"},
    ])
    assert mix["ok"] is False
    assert any(e["code"] == "family_mismatch" and e["shot_id"] == "S02" for e in mix["errors"])

    # Lip-sync dialogue shot on openweights-h3 (verified_lip_dialogue=False) rejected
    dlg = unitctl.check_dispatch(unit, [
        {"shot_id": "S03", "aspect": "16:9", "family": "openweights-h3", "dialogue": "MINA says: Hello."},
    ])
    assert dlg["ok"] is False
    assert any(e["code"] == "dialogue_unsupported_by_family" for e in dlg["errors"])


def test_role_partitioned_pin_enforces_registered_roles(tmp_path):
    unit = unitctl.pin_unit(
        tmp_path / "ep200",
        unit_id="ep200",
        mode="role-partitioned",
        roles={"dialogue": "flow-omni", "broll": "muse"},
    )
    ok = unitctl.check_dispatch(unit, [
        {"shot_id": "S01", "role": "dialogue", "family": "flow-omni", "has_dialogue": True},
        {"shot_id": "S02", "role": "broll", "family": "muse", "has_dialogue": False},
    ])
    assert ok["ok"] is True

    # Undeclared role rejected
    bad_role = unitctl.check_dispatch(unit, [
        {"shot_id": "S03", "role": "montage", "family": "openweights-h3"},
    ])
    assert bad_role["ok"] is False
    assert bad_role["errors"][0]["code"] == "undeclared_role"


def test_immutable_admit_quarantines_forged_fingerprint_and_prevents_overwrite(tmp_path):
    udir = tmp_path / "ep105"
    unitctl.pin_unit(udir, unit_id="ep105", mode="exclusive", family="flow-omni")

    # 1. Valid 48kHz Flow clip admitted cleanly
    vid1 = tmp_path / "src1.mp4"
    sha1 = _make_dummy_video(vid1, b"FLOW-CLIP-1" + b"\x01" * 4096)
    rc1 = {
        "schema": "sansheng-video/clip-receipt/v1",
        "unit_id": "ep105",
        "shot_id": "S01",
        "aspect": "16:9",
        "attempt_id": "a01",
        "request_hash": "sha256:req1",
        "backend": "flow",
        "model": "omni-1.2-flash",
        "family": "flow-omni",
        "sha256": sha1,
    }
    res1 = unitctl.admit_clip(udir, vid1, rc1, probe_fn=_probe_48k)
    assert res1["ok"] is True

    # 2. Attempting to overwrite existing attempt a01 with different bytes -> QUARANTINED, original intact
    vid1_alt = tmp_path / "src1_alt.mp4"
    sha1_alt = _make_dummy_video(vid1_alt, b"FLOW-CLIP-ALT" + b"\x02" * 4096)
    rc1_alt = {**rc1, "sha256": sha1_alt}
    res_ow = unitctl.admit_clip(udir, vid1_alt, rc1_alt, probe_fn=_probe_48k)
    assert res_ow["ok"] is False
    assert res_ow["quarantined"] is True
    assert any("immutable" in e for e in res_ow["errors"])
    assert unitctl.sha256_file(udir / "raw/S01/16x9/a01/video.mp4") == sha1

    # 3. Anti-example: 32kHz H3 clip disguised with receipt family='flow-omni' -> QUARANTINED by fingerprint check
    vid_forged = tmp_path / "h3_disguised.mp4"
    sha_forged = _make_dummy_video(vid_forged, b"H3-CLIP-32K" + b"\x03" * 4096)
    rc_forged = {**rc1, "attempt_id": "a02", "sha256": sha_forged}
    res_forged = unitctl.admit_clip(udir, vid_forged, rc_forged, probe_fn=_probe_32k_h3)
    assert res_forged["ok"] is False
    assert res_forged["quarantined"] is True
    assert any("audio_sr_mismatch" in e for e in res_forged["errors"])

    # 4. Anti-example: Stale lease fencing token rejected
    res_stale = unitctl.admit_clip(
        udir,
        vid1_alt,
        {**rc1_alt, "attempt_id": "a03", "instance_alias": "flow/acct-a", "lease_token": 1},
        probe_fn=_probe_48k,
        verify_token_fn=lambda _alias, _tok: False,
    )
    assert res_stale["ok"] is False
    assert "stale_or_invalid_lease_token" in res_stale["errors"]


def test_select_pre_assembly_check_and_tamper_detection(tmp_path):
    udir = tmp_path / "ep109"
    unitctl.pin_unit(udir, unit_id="ep109", mode="exclusive", family="flow-omni")

    vid = tmp_path / "ok.mp4"
    sha = _make_dummy_video(vid, b"FLOW-OK" + b"\x05" * 4096)
    rc = {
        "schema": "sansheng-video/clip-receipt/v1",
        "unit_id": "ep109",
        "shot_id": "S01",
        "aspect": "16:9",
        "attempt_id": "a01",
        "request_hash": "sha256:req1",
        "backend": "flow",
        "model": "omni-1.2-flash",
        "family": "flow-omni",
        "sha256": sha,
    }
    assert unitctl.admit_clip(udir, vid, rc, probe_fn=_probe_48k)["ok"] is True
    assert unitctl.select_clip(udir, shot_id="S01", aspect="16:9", attempt_id="a01")["ok"] is True

    # Clean check passes
    chk = unitctl.check_unit(udir, probe_fn=_probe_48k)
    assert chk["ok"] is True
    assert chk["checked_clips"] == 1

    # Anti-example: silently replacing admitted video file on disk breaks SHA-256 gate
    (udir / "raw/S01/16x9/a01/video.mp4").write_bytes(b"TAMPERED-MUSE-CLIP" + b"\x09" * 4096)
    chk_bad = unitctl.check_unit(udir, probe_fn=_probe_48k)
    assert chk_bad["ok"] is False
    assert chk_bad["errors"][0]["code"] == "sha256_tampered"


def test_repin_auto_when_empty_and_requires_restart_when_admitted(tmp_path):
    udir = tmp_path / "ep120"
    unitctl.pin_unit(udir, unit_id="ep120", mode="exclusive", family="flow-omni")

    # 0 admitted clips -> automatic repin succeeds without restart
    r0 = unitctl.repin_unit(udir, mode="exclusive", family="openweights-h3", reason="channel_rebalance")
    assert r0["ok"] is True
    assert unitctl.load_unit(udir)["pin"]["family"] == "openweights-h3"

    # Admit one clip under openweights-h3
    vid = tmp_path / "h3.mp4"
    sha = _make_dummy_video(vid, b"H3-VALID" + b"\x07" * 4096)
    assert unitctl.admit_clip(
        udir,
        vid,
        {
            "schema": "sansheng-video/clip-receipt/v1",
            "unit_id": "ep120",
            "shot_id": "S01",
            "aspect": "16:9",
            "attempt_id": "a01",
            "request_hash": "sha256:req-h3",
            "backend": "openweights",
            "model": "minimax-h3",
            "family": "openweights-h3",
            "sha256": sha,
        },
        probe_fn=_probe_32k_h3,
    )["ok"] is True

    # With >=1 admitted clips, repin without restart/approval is BLOCKED
    blocked = unitctl.repin_unit(udir, mode="exclusive", family="muse", reason="switch")
    assert blocked["ok"] is False

    # With approved_by + restart=True, old clips move to raw/_superseded/ and revision bumps
    switched = unitctl.repin_unit(
        udir,
        mode="exclusive",
        family="muse",
        reason="approved_switch",
        approved_by="producer",
        restart=True,
    )
    assert switched["ok"] is True
    assert unitctl.load_unit(udir)["pin"]["family"] == "muse"
    assert unitctl.list_admitted_receipts(udir) == []
    assert (udir / "raw/_superseded").is_dir()
