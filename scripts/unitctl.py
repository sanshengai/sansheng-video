#!/usr/bin/env python3
"""Unit-level backend-family pinning & 3-gate clip provenance enforcer.

Prevents silent cross-backend mixing inside a production unit (typically one episode)
across multi-channel parallel waves, repairs, and cross-session handoffs.

Three deterministic gates:
1. Dispatch gate (`check-dispatch`): validates the whole unit's shot roles & capabilities
   against `unit.json` before spending a single credit.
2. Immutable admit gate (`admit`): verifies real media decode, SHA-256, pinned family match,
   render fingerprint consistency (fps / audio_sr), and optional lease fencing token. Valid
   clips move atomically to `raw/<shot>/<aspect>/<attempt_id>/`; invalid/mismatched clips
   are isolated into `raw/_quarantine/` without overwriting existing assets.
3. Pre-assembly gate (`check`): verifies every selected clip has an admitted receipt
   matching `unit.json` and passes physical ffprobe fingerprint verification.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
from typing import Any, Callable

# Canonical family capability defaults (used when no explicit capability file is passed)
DEFAULT_FAMILY_CAPABILITIES: dict[str, dict[str, Any]] = {
    "flow-omni": {
        "backend": "flow",
        "fps": 24.0,
        "audio_sr": 48000,
        "verified_lip_dialogue": True,
        "native_audio": True,
    },
    "flow-veo-lite": {
        "backend": "flow",
        "fps": 24.0,
        "audio_sr": 48000,
        "verified_lip_dialogue": False,
        "native_audio": True,
    },
    "muse": {
        "backend": "muse",
        "fps": 24.0,
        "audio_sr": None,
        "verified_lip_dialogue": False,
        "native_audio": False,
    },
    "openweights-h3": {
        "backend": "openweights",
        "fps": 24.0,
        "audio_sr": 32000,
        "verified_lip_dialogue": False,
        "native_audio": True,
    },
    "openweights-ltx": {
        "backend": "openweights",
        "fps": 24.0,
        "audio_sr": 48000,
        "verified_lip_dialogue": False,
        "native_audio": True,
    },
    "openweights-wan": {
        "backend": "openweights",
        "fps": 16.0,
        "audio_sr": None,
        "verified_lip_dialogue": False,
        "native_audio": False,
    },
    "grok": {
        "backend": "grok",
        "fps": 24.0,
        "audio_sr": 48000,
        "verified_lip_dialogue": True,
        "native_audio": True,
    },
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def compute_binding_hash(pin: dict[str, Any]) -> str:
    payload = {
        "mode": pin.get("mode"),
        "family": pin.get("family"),
        "model": pin.get("model"),
        "roles": dict(sorted((pin.get("roles") or {}).items())),
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return "sha256:" + hashlib.sha256(raw).hexdigest()[:24]


def ffprobe_render(video_path: Path) -> dict[str, Any] | None:
    """Probe real media dimensions, fps, duration, and audio sample rate via ffprobe."""
    if not video_path.is_file() or video_path.stat().st_size < 1024:
        return None
    try:
        proc = subprocess.run(
            [
                "ffprobe", "-v", "error",
                "-show_entries", "stream=codec_type,width,height,r_frame_rate,sample_rate:format=duration",
                "-of", "json",
                str(video_path),
            ],
            capture_output=True,
            text=True,
            timeout=15,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    try:
        info = json.loads(proc.stdout or "{}")
    except json.JSONDecodeError:
        return None
    streams = info.get("streams") or []
    vstream = next((s for s in streams if s.get("codec_type") == "video"), None)
    if not vstream:
        return None
    astream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    rfr = str(vstream.get("r_frame_rate") or "0/1")
    if "/" in rfr:
        num, den = rfr.split("/", 1)
        fps = round(float(num) / max(1.0, float(den)), 3)
    else:
        fps = round(float(rfr), 3)
    dur = float((info.get("format") or {}).get("duration") or 0.0)
    if dur <= 0 or int(vstream.get("width") or 0) < 64:
        return None
    return {
        "width": int(vstream["width"]),
        "height": int(vstream["height"]),
        "fps": fps,
        "duration_s": round(dur, 3),
        "has_audio": astream is not None,
        "audio_sr": int(astream["sample_rate"]) if (astream and astream.get("sample_rate")) else None,
    }


def unit_path(unit_dir: Path) -> Path:
    return Path(unit_dir) / "unit.json"


def load_unit(unit_dir: Path) -> dict[str, Any]:
    p = unit_path(unit_dir)
    if not p.is_file():
        raise FileNotFoundError(f"unit.json not found in {unit_dir}")
    return json.loads(p.read_text(encoding="utf-8"))


def save_unit(unit_dir: Path, unit: dict[str, Any]) -> Path:
    d = Path(unit_dir)
    d.mkdir(parents=True, exist_ok=True)
    p = unit_path(d)
    tmp = p.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(unit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(p)
    return p


def pin_unit(
    unit_dir: Path,
    *,
    unit_id: str,
    mode: str = "exclusive",
    family: str | None = None,
    model: str = "",
    roles: dict[str, str] | None = None,
    aspects: list[str] | None = None,
    pinned_by: str = "unitctl",
    approved_by: str | None = None,
    edition_id: str = "main",
    continuity_group: str | None = None,
    expected_shots: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    if mode not in ("exclusive", "role-partitioned"):
        raise ValueError(f"Invalid pin mode: {mode!r}")
    if mode == "exclusive":
        if not family or not str(family).strip():
            raise ValueError("exclusive mode requires a non-empty family")
        if roles:
            raise ValueError("exclusive mode cannot specify roles map; use mode='role-partitioned'")
        pin_obj: dict[str, Any] = {
            "mode": "exclusive",
            "family": str(family).strip(),
            "model": model,
            "pinned_at": _now_iso(),
            "pinned_by": pinned_by,
            "approved_by": approved_by,
        }
    else:
        if not roles or not isinstance(roles, dict):
            raise ValueError("role-partitioned mode requires a non-empty roles -> family map")
        clean_roles = {}
        for rk, fam in roles.items():
            rk_s, fam_s = str(rk).strip(), str(fam).strip()
            if not rk_s or not fam_s:
                raise ValueError("Role names and target families must be non-empty")
            clean_roles[rk_s] = fam_s
        pin_obj = {
            "mode": "role-partitioned",
            "roles": clean_roles,
            "pinned_at": _now_iso(),
            "pinned_by": pinned_by,
            "approved_by": approved_by,
        }
    pin_obj["binding_hash"] = compute_binding_hash(pin_obj)
    unit = {
        "schema": "sansheng-video/unit/v1",
        "unit_id": unit_id,
        "edition_id": edition_id,
        "revision": 1,
        "aspects": list(aspects or ["16:9", "9:16"]),
        "pin": pin_obj,
        "legacy_unverified": False,
        "repins": [],
    }
    if continuity_group:
        unit["continuity_group"] = str(continuity_group).strip()
    if expected_shots is not None:
        unit["expected_shots"] = [
            {"shot_id": str(s.get("shot_id") or s.get("id") or "").strip(), "aspect": str(s.get("aspect") or "16:9").strip()}
            for s in expected_shots
        ]
    save_unit(unit_dir, unit)
    return unit


def expected_family(unit: dict[str, Any], role: str = "default") -> str:
    pin = unit.get("pin") or {}
    mode = pin.get("mode")
    if mode == "exclusive":
        fam = str(pin.get("family") or "").strip()
        if not fam:
            raise ValueError("Unit pin missing family")
        return fam
    if mode == "role-partitioned":
        roles = pin.get("roles") or {}
        if role not in roles:
            raise ValueError(f"Shot role {role!r} is not declared in unit role-partitioned pin ({sorted(roles)})")
        return str(roles[role]).strip()
    raise ValueError(f"Unknown unit pin mode: {mode!r}")


# ── Gate 1: Dispatch gate ────────────────────────────────────────────────

def check_dispatch(
    unit: dict[str, Any],
    shots: list[dict[str, Any]],
    *,
    capabilities: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Validate an entire unit's shot list against its backend-family lock and capabilities."""
    caps = {**DEFAULT_FAMILY_CAPABILITIES, **(capabilities or {})}
    errors: list[dict[str, Any]] = []
    if not shots:
        return {"ok": False, "errors": [{"code": "empty_shots", "message": "Shot list cannot be empty"}]}

    seen_ids: set[tuple[str, str]] = set()
    resolved: list[dict[str, Any]] = []
    for sh in shots:
        sid = str(sh.get("shot_id") or sh.get("id") or "").strip()
        aspect = str(sh.get("aspect") or "16:9").strip()
        if not sid:
            errors.append({"code": "missing_shot_id", "message": "Shot is missing id/shot_id"})
            continue
        key = (sid, aspect)
        if key in seen_ids:
            errors.append({"shot_id": sid, "aspect": aspect, "code": "duplicate_shot", "message": f"Duplicate shot {sid} ({aspect})"})
            continue
        seen_ids.add(key)

        role = str(sh.get("role") or "default").strip()
        try:
            exp_fam = expected_family(unit, role)
        except ValueError as exc:
            errors.append({"shot_id": sid, "code": "undeclared_role", "message": str(exc)})
            continue

        req_fam = str(sh.get("family") or exp_fam).strip()
        if req_fam != exp_fam:
            errors.append({
                "shot_id": sid,
                "code": "family_mismatch",
                "expected": exp_fam,
                "actual": req_fam,
                "message": f"Shot {sid} targets family '{req_fam}' but unit pin locks role '{role}' to '{exp_fam}'",
            })
            continue

        has_dialogue = bool(sh.get("has_dialogue") or str(sh.get("dialogue") or "").strip())
        fam_cap = caps.get(exp_fam)
        if has_dialogue and fam_cap is not None and not fam_cap.get("verified_lip_dialogue", False):
            errors.append({
                "shot_id": sid,
                "code": "dialogue_unsupported_by_family",
                "family": exp_fam,
                "message": f"Shot {sid} requires lip-sync dialogue, but pinned family '{exp_fam}' has verified_lip_dialogue=false",
            })
            continue

        resolved.append({"shot_id": sid, "aspect": aspect, "role": role, "family": exp_fam})

    return {"ok": len(errors) == 0, "resolved": resolved, "errors": errors}


# ── Gate 2: Immutable admit gate ─────────────────────────────────────────

def _fingerprint_matches_family(
    render: dict[str, Any],
    family: str,
    capabilities: dict[str, dict[str, Any]],
) -> tuple[bool, str, bool]:
    cap = capabilities.get(family)
    if not cap:
        return True, "", False
    exp_sr = cap.get("audio_sr")
    actual_sr = render.get("audio_sr")
    # Detect forged receipt: e.g., 32kHz H3 clip disguised as 48kHz Flow
    if exp_sr is not None and actual_sr is not None and int(actual_sr) != int(exp_sr):
        return False, f"audio_sr_mismatch(expected={exp_sr}, actual={actual_sr} for family={family})", True
    exp_fps = cap.get("fps")
    actual_fps = render.get("fps")
    if exp_fps is not None and actual_fps is not None and abs(float(actual_fps) - float(exp_fps)) > 2.5:
        return False, f"fps_mismatch(expected={exp_fps}, actual={actual_fps} for family={family})", True
    return True, "", True


def _load_dispatch_rows(dispatch_manifest: Path | list[dict[str, Any]] | None) -> list[dict[str, Any]] | None:
    if dispatch_manifest is None:
        return None
    if isinstance(dispatch_manifest, list):
        return dispatch_manifest
    p = Path(dispatch_manifest)
    data = json.loads(p.read_text(encoding="utf-8"))
    if isinstance(data, dict) and isinstance(data.get("shots"), list):
        return data["shots"]
    if isinstance(data, list):
        return data
    raise ValueError(f"Unsupported dispatch manifest structure: {p}")


def _quarantine(unit_dir: Path, video_path: Path, receipt: dict[str, Any], errors: list[str]) -> Path:
    qdir = Path(unit_dir) / "raw" / "_quarantine" / f"{receipt.get('shot_id', 'unknown')}-{receipt.get('attempt_id', 'na')}"
    qdir.mkdir(parents=True, exist_ok=True)
    if video_path.is_file():
        shutil.copy2(video_path, qdir / "video.mp4")
    (qdir / "quarantine_report.json").write_text(
        json.dumps({"receipt": receipt, "errors": errors, "quarantined_at": _now_iso()}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return qdir


def list_admitted_receipts(unit_dir: Path) -> list[Path]:
    raw_root = Path(unit_dir) / "raw"
    if not raw_root.is_dir():
        return []
    out: list[Path] = []
    for p in sorted(raw_root.rglob("receipt.json")):
        if "_quarantine" in p.parts or "_superseded" in p.parts:
            continue
        out.append(p)
    return out


def admit_clip(
    unit_dir: Path,
    video_path: Path,
    receipt: dict[str, Any],
    *,
    capabilities: dict[str, dict[str, Any]] | None = None,
    probe_fn: Callable[[Path], dict[str, Any] | None] = ffprobe_render,
    verify_token_fn: Callable[[str, int], bool] | None = None,
    dispatch_manifest: Path | list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Validate and immutably admit a generated clip + provenance receipt into unit raw/."""
    caps = {**DEFAULT_FAMILY_CAPABILITIES, **(capabilities or {})}
    unit = load_unit(unit_dir)
    errors: list[str] = []
    fingerprint_verified = False

    req_keys = ("schema", "unit_id", "shot_id", "aspect", "attempt_id", "request_hash", "backend", "model", "family", "sha256")
    for k in req_keys:
        if not receipt.get(k):
            errors.append(f"receipt_missing_field:{k}")
    if receipt.get("schema") != "sansheng-video/clip-receipt/v1":
        errors.append(f"invalid_receipt_schema:{receipt.get('schema')}")
    if receipt.get("unit_id") != unit.get("unit_id"):
        errors.append(f"unit_id_mismatch(receipt={receipt.get('unit_id')}, unit={unit.get('unit_id')})")

    role = str(receipt.get("role") or "default").strip()
    try:
        exp_fam = expected_family(unit, role)
        if receipt.get("family") != exp_fam:
            errors.append(f"family_mismatch(expected={exp_fam}, actual={receipt.get('family')})")
    except ValueError as exc:
        errors.append(f"role_invalid:{exc}")

    if dispatch_manifest is not None:
        rows = _load_dispatch_rows(dispatch_manifest) or []
        matched = [
            r for r in rows
            if str(r.get("shot_id") or r.get("id") or "") == str(receipt.get("shot_id") or "")
            and str(r.get("aspect") or "16:9") == str(receipt.get("aspect") or "16:9")
        ]
        if not matched:
            errors.append(f"shot_not_in_dispatch_manifest:{receipt.get('shot_id')}:{receipt.get('aspect')}")
        else:
            exp_req_hash = matched[0].get("request_hash")
            if exp_req_hash and receipt.get("request_hash") != exp_req_hash:
                errors.append(f"request_hash_mismatch(expected={exp_req_hash}, actual={receipt.get('request_hash')})")

    if not video_path.is_file():
        errors.append("video_file_missing")
    else:
        actual_sha = sha256_file(video_path)
        if receipt.get("sha256") and actual_sha != receipt["sha256"]:
            errors.append(f"sha256_mismatch(expected={receipt['sha256'][:12]}, actual={actual_sha[:12]})")
        probed = probe_fn(video_path)
        if not probed:
            errors.append("video_probe_failed_or_corrupt")
        else:
            ok_fp, fp_err, fingerprint_verified = _fingerprint_matches_family(probed, str(receipt.get("family") or ""), caps)
            if not ok_fp:
                errors.append(fp_err)
            receipt = {**receipt, "render": probed, "fingerprint_verified": fingerprint_verified}

    if verify_token_fn and receipt.get("instance_alias") and receipt.get("lease_token") is not None:
        if not verify_token_fn(str(receipt["instance_alias"]), int(receipt["lease_token"])):
            errors.append("stale_or_invalid_lease_token")

    if errors:
        qdir = _quarantine(unit_dir, video_path, receipt, errors)
        return {"ok": False, "quarantined": True, "quarantine_dir": str(qdir), "errors": errors}

    aspect_slug = str(receipt["aspect"]).replace(":", "x")
    dest_dir = Path(unit_dir) / "raw" / str(receipt["shot_id"]) / aspect_slug / str(receipt["attempt_id"])
    if dest_dir.exists():
        # Never silently overwrite an immutable admitted attempt
        existing_r = dest_dir / "receipt.json"
        if existing_r.is_file() and json.loads(existing_r.read_text(encoding="utf-8")).get("sha256") == receipt["sha256"]:
            return {"ok": True, "idempotent": True, "dest_dir": str(dest_dir)}
        errors.append(f"attempt_already_exists_immutable:{dest_dir.name}")
        qdir = _quarantine(unit_dir, video_path, receipt, errors)
        return {"ok": False, "quarantined": True, "quarantine_dir": str(qdir), "errors": errors}

    dest_dir.mkdir(parents=True, exist_ok=True)
    stamped = {
        **receipt,
        "binding_hash": unit["pin"]["binding_hash"],
        "admitted_at": _now_iso(),
    }
    tmp_vid = dest_dir / "video.mp4.tmp"
    shutil.copy2(video_path, tmp_vid)
    tmp_vid.replace(dest_dir / "video.mp4")
    tmp_rc = dest_dir / "receipt.json.tmp"
    tmp_rc.write_text(json.dumps(stamped, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp_rc.replace(dest_dir / "receipt.json")
    return {"ok": True, "dest_dir": str(dest_dir), "receipt": stamped}


# ── Selection & Gate 3: Pre-assembly gate ────────────────────────────────

def select_clip(unit_dir: Path, *, shot_id: str, aspect: str, attempt_id: str) -> dict[str, Any]:
    unit = load_unit(unit_dir)
    aspect_slug = aspect.replace(":", "x")
    rc_path = Path(unit_dir) / "raw" / shot_id / aspect_slug / attempt_id / "receipt.json"
    if not rc_path.is_file():
        return {"ok": False, "error": f"Admitted receipt not found: {rc_path}"}
    rc = json.loads(rc_path.read_text(encoding="utf-8"))
    if rc.get("binding_hash") != unit["pin"]["binding_hash"]:
        return {"ok": False, "error": "Receipt binding_hash does not match active unit pin"}

    sel_path = Path(unit_dir) / "selections" / "selection.json"
    sel_path.parent.mkdir(parents=True, exist_ok=True)
    data = json.loads(sel_path.read_text(encoding="utf-8")) if sel_path.is_file() else {
        "schema": "sansheng-video/selection/v1",
        "unit_id": unit["unit_id"],
        "selections": {},
    }
    sel_key = f"{shot_id}:{aspect_slug}"
    data["selections"][sel_key] = {
        "shot_id": shot_id,
        "aspect": aspect,
        "attempt_id": attempt_id,
        "family": rc["family"],
        "sha256": rc["sha256"],
        "binding_hash": rc["binding_hash"],
        "receipt_rel": str(rc_path.relative_to(unit_dir)),
        "video_rel": str((rc_path.parent / "video.mp4").relative_to(unit_dir)),
        "selected_at": _now_iso(),
    }
    tmp = sel_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(sel_path)
    return {"ok": True, "selected": data["selections"][sel_key]}


def check_unit(
    unit_dir: Path,
    *,
    capabilities: dict[str, dict[str, Any]] | None = None,
    probe_fn: Callable[[Path], dict[str, Any] | None] = ffprobe_render,
    expected_shots: list[dict[str, Any]] | None = None,
    dispatch_manifest: Path | list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Pre-assembly gate: verify all selected clips match unit pin, SHA-256, fingerprint, and optional full-set completeness."""
    caps = {**DEFAULT_FAMILY_CAPABILITIES, **(capabilities or {})}
    unit = load_unit(unit_dir)
    sel_path = Path(unit_dir) / "selections" / "selection.json"
    errors: list[dict[str, Any]] = []
    warnings: list[str] = []

    if unit.get("legacy_unverified"):
        warnings.append("unit marked legacy_unverified; provenance not fully verified")

    if not sel_path.is_file():
        return {"ok": False, "errors": [{"code": "missing_selection", "message": "selections/selection.json not found"}], "warnings": warnings}

    sels = (json.loads(sel_path.read_text(encoding="utf-8")) or {}).get("selections") or {}
    if not sels:
        return {"ok": False, "errors": [{"code": "empty_selection", "message": "No clips selected"}], "warnings": warnings}

    expected_rows = expected_shots
    if expected_rows is None and dispatch_manifest is not None:
        expected_rows = _load_dispatch_rows(dispatch_manifest)
    if expected_rows is None and isinstance(unit.get("expected_shots"), list):
        expected_rows = unit["expected_shots"]

    expected_hash_by_pair: dict[tuple[str, str], str] = {}
    if expected_rows is not None:
        if not expected_rows:
            errors.append({"code": "empty_expected_shots", "message": "Expected shot list is empty"})
        else:
            exp_pairs = set()
            for r in expected_rows:
                pair = (str(r.get("shot_id") or r.get("id") or "").strip(), str(r.get("aspect") or "16:9").strip())
                exp_pairs.add(pair)
                if r.get("request_hash"):
                    expected_hash_by_pair[pair] = str(r["request_hash"])
            act_pairs = {
                (str(e.get("shot_id") or "").strip(), str(e.get("aspect") or "16:9").strip())
                for e in sels.values()
            }
            for sid, asp in sorted(exp_pairs - act_pairs):
                errors.append({
                    "key": f"{sid}:{asp.replace(':', 'x')}",
                    "code": "missing_expected_shot",
                    "message": f"Expected shot {sid} ({asp}) is missing from selections/selection.json",
                })
            for sid, asp in sorted(act_pairs - exp_pairs):
                errors.append({
                    "key": f"{sid}:{asp.replace(':', 'x')}",
                    "code": "unexpected_selected_shot",
                    "message": f"Selected shot {sid} ({asp}) is not in expected shot set",
                })

    checked = 0
    for key, entry in sels.items():
        rc_path = Path(unit_dir) / entry["receipt_rel"]
        vid_path = Path(unit_dir) / entry["video_rel"]
        if not rc_path.is_file() or not vid_path.is_file():
            errors.append({"key": key, "code": "missing_asset", "message": "Selected video or receipt missing"})
            continue
        rc = json.loads(rc_path.read_text(encoding="utf-8"))
        role = str(rc.get("role") or "default")
        try:
            exp_fam = expected_family(unit, role)
        except ValueError as exc:
            errors.append({"key": key, "code": "invalid_role", "message": str(exc)})
            continue
        if rc.get("family") != exp_fam:
            errors.append({"key": key, "code": "family_mismatch", "expected": exp_fam, "actual": rc.get("family")})
            continue
        if rc.get("binding_hash") != unit["pin"]["binding_hash"]:
            errors.append({"key": key, "code": "stale_binding_hash"})
            continue
        spair = (str(entry.get("shot_id") or "").strip(), str(entry.get("aspect") or "16:9").strip())
        if spair in expected_hash_by_pair and rc.get("request_hash") != expected_hash_by_pair[spair]:
            errors.append({
                "key": key,
                "code": "request_hash_mismatch",
                "expected": expected_hash_by_pair[spair],
                "actual": rc.get("request_hash"),
            })
            continue
        actual_sha = sha256_file(vid_path)
        if actual_sha != rc.get("sha256") or actual_sha != entry.get("sha256"):
            errors.append({"key": key, "code": "sha256_tampered"})
            continue
        probed = probe_fn(vid_path)
        if not probed:
            errors.append({"key": key, "code": "video_unreadable"})
            continue
        ok_fp, fp_err, fp_ver = _fingerprint_matches_family(probed, exp_fam, caps)
        if not ok_fp:
            errors.append({"key": key, "code": "fingerprint_mismatch", "message": fp_err})
            continue
        if not fp_ver:
            warnings.append(f"{key}: family '{exp_fam}' has no declared fingerprint capability; unverified")
        checked += 1

    return {"ok": len(errors) == 0, "checked_clips": checked, "errors": errors, "warnings": warnings}


# ── Repin protocol ───────────────────────────────────────────────────────

def repin_unit(
    unit_dir: Path,
    *,
    mode: str = "exclusive",
    family: str | None = None,
    roles: dict[str, str] | None = None,
    restart: bool = False,
    approved_by: str | None = None,
    reason: str = "",
) -> dict[str, Any]:
    unit = load_unit(unit_dir)
    admitted = list_admitted_receipts(unit_dir)

    if admitted:
        if not approved_by or not str(approved_by).strip():
            return {
                "ok": False,
                "code": "approval_required",
                "admitted_count": len(admitted),
                "message": "Unit already has admitted clips; repin requires explicit --approved-by and either --restart or role-partitioned mode.",
            }
        if mode == "exclusive" and not restart:
            return {
                "ok": False,
                "code": "restart_required",
                "admitted_count": len(admitted),
                "message": "Switching an exclusive unit with existing admitted clips requires --restart to supersede old clips cleanly.",
            }
        if restart:
            old_fam = unit["pin"].get("family") or "layered"
            sup_root = Path(unit_dir) / "raw" / "_superseded" / f"rev{unit['revision']}-{old_fam}"
            sup_root.mkdir(parents=True, exist_ok=True)
            for rc_file in admitted:
                attempt_dir = rc_file.parent
                rel = attempt_dir.relative_to(Path(unit_dir) / "raw")
                target = sup_root / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(attempt_dir), str(target))
            sel_path = Path(unit_dir) / "selections" / "selection.json"
            if sel_path.is_file():
                shutil.move(str(sel_path), str(sup_root / "selection.json"))

    old_pin = dict(unit["pin"])
    new_pin: dict[str, Any] = {
        "mode": mode,
        "pinned_at": _now_iso(),
        "pinned_by": "unitctl-repin",
        "approved_by": approved_by,
    }
    if mode == "exclusive":
        if not family:
            raise ValueError("exclusive repin requires family")
        new_pin["family"] = family.strip()
    else:
        if not roles:
            raise ValueError("role-partitioned repin requires roles map")
        new_pin["roles"] = dict(roles)
    new_pin["binding_hash"] = compute_binding_hash(new_pin)

    unit["revision"] = int(unit.get("revision", 1)) + 1
    unit.setdefault("repins", []).append({
        "from_pin": old_pin,
        "to_pin": new_pin,
        "restart": bool(restart),
        "reason": reason,
        "approved_by": approved_by,
        "at": _now_iso(),
    })
    unit["pin"] = new_pin
    save_unit(unit_dir, unit)
    return {"ok": True, "revision": unit["revision"], "pin": new_pin, "superseded_count": len(admitted) if restart else 0}


# ── CLI ──────────────────────────────────────────────────────────────────

def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_pin = sub.add_parser("pin", help="Initialize and pin a unit to a backend family or role map")
    p_pin.add_argument("unit_dir")
    p_pin.add_argument("--unit-id", required=True)
    p_pin.add_argument("--mode", choices=("exclusive", "role-partitioned"), default="exclusive")
    p_pin.add_argument("--family", default=None)
    p_pin.add_argument("--roles-json", default=None)
    p_pin.add_argument("--approved-by", default=None)

    p_disp = sub.add_parser("check-dispatch", help="Gate 1: validate shots JSON against unit pin")
    p_disp.add_argument("unit_dir")
    p_disp.add_argument("shots_json")

    p_adm = sub.add_parser("admit", help="Gate 2: validate and immutably admit a clip + receipt")
    p_adm.add_argument("unit_dir")
    p_adm.add_argument("video_mp4")
    p_adm.add_argument("receipt_json")
    p_adm.add_argument("--dispatch-manifest", default=None, help="Optional dispatch.json to verify request_hash binding")
    p_adm.add_argument("--fleet-ledger", default=None, help="Optional fleet SQLite ledger path to verify lease fencing token")

    p_sel = sub.add_parser("select", help="Select an admitted attempt for assembly")
    p_sel.add_argument("unit_dir")
    p_sel.add_argument("--shot", required=True)
    p_sel.add_argument("--aspect", required=True)
    p_sel.add_argument("--attempt", required=True)

    p_chk = sub.add_parser("check", help="Gate 3: pre-assembly provenance & fingerprint verification")
    p_chk.add_argument("unit_dir")
    p_chk.add_argument("--dispatch-manifest", default=None, help="Optional dispatch.json to enforce complete shot-set selection")

    p_rep = sub.add_parser("repin", help="Change unit pin (requires approval + restart if clips exist)")
    p_rep.add_argument("unit_dir")
    p_rep.add_argument("--mode", choices=("exclusive", "role-partitioned"), default="exclusive")
    p_rep.add_argument("--family", default=None)
    p_rep.add_argument("--roles-json", default=None)
    p_rep.add_argument("--restart", action="store_true")
    p_rep.add_argument("--approved-by", default=None)
    p_rep.add_argument("--reason", default="")
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    udir = Path(args.unit_dir)
    if args.cmd == "pin":
        roles = json.loads(args.roles_json) if args.roles_json else None
        res = pin_unit(udir, unit_id=args.unit_id, mode=args.mode, family=args.family, roles=roles, approved_by=args.approved_by)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "check-dispatch":
        unit = load_unit(udir)
        raw = json.loads(Path(args.shots_json).read_text(encoding="utf-8"))
        shots = raw["shots"] if isinstance(raw, dict) and "shots" in raw else raw
        res = check_dispatch(unit, shots)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res["ok"] else 1
    if args.cmd == "admit":
        rc = json.loads(Path(args.receipt_json).read_text(encoding="utf-8"))
        verify_fn = None
        if args.fleet_ledger:
            sys.path.insert(0, str(Path(__file__).resolve().parent))
            import fleet_lease
            ledger = fleet_lease.LeaseLedger(Path(args.fleet_ledger))
            verify_fn = ledger.verify_token
        res = admit_clip(
            udir,
            Path(args.video_mp4),
            rc,
            verify_token_fn=verify_fn,
            dispatch_manifest=Path(args.dispatch_manifest) if args.dispatch_manifest else None,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res["ok"] else 1
    if args.cmd == "select":
        res = select_clip(udir, shot_id=args.shot, aspect=args.aspect, attempt_id=args.attempt)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res["ok"] else 1
    if args.cmd == "check":
        res = check_unit(
            udir,
            dispatch_manifest=Path(args.dispatch_manifest) if args.dispatch_manifest else None,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res["ok"] else 1
    if args.cmd == "repin":
        roles = json.loads(args.roles_json) if args.roles_json else None
        res = repin_unit(
            udir, mode=args.mode, family=args.family, roles=roles,
            restart=args.restart, approved_by=args.approved_by, reason=args.reason,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res["ok"] else 1
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
