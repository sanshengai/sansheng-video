#!/usr/bin/env python3
"""Honest neutral rights planner & verifier (`rights.py`) — ZERO fabricated verification flags!

Post-audit v2 architecture:
1. `plan_shot_rights_requirements(shot, plan)`: pure policy calculation (what mute, duration cap,
   corner badge, and AI disclosure MUST be physically applied by `conform.py`).
2. `enforce_plan_rights(plan)`: verifies that required physical operations WERE genuinely executed:
   - NEVER fabricates `on_screen_verified=True`, `audio_stripped=True`, `ai_disclosure_embedded=True`,
     or 64-zero `sha256`!
   - NEVER defaults missing `resolved_modality` to `direct_ai` / `R0`!
   - Rejects R3 shots whose timeline duration exceeds `5.5s` (CN) / `6.5s` (Global) rather than
     quietly truncating ledger metadata while EDL still plays 8 seconds!
   - Preserves true provider `source_kind` (`wikimedia`, `nasa_dvids`, `pixabay`, `archive_org`, etc.).
   - Validates real R2 audio creator/source_page/sha256 (no `"LocalLibrary"` placeholder pass!).
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import production_plan as pp
from providers.base import probe_has_audio
import source_ledger as sl


def _real_sha256(path_str: str | None) -> str:
    if not path_str:
        return ""
    p = Path(path_str)
    if not p.is_file():
        return ""
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def plan_shot_rights_requirements(shot: dict[str, Any], plan: dict[str, Any]) -> dict[str, Any]:
    """Pure policy calculation: what physical treatments conform.py MUST apply to this shot."""
    ff = shot.get("fulfillment") or {}
    mod = str(ff.get("resolved_modality") or "")
    rtier = str(ff.get("rights_tier") or "")
    region = str(plan.get("region") or "cn")
    r3_cap_s = sl.R3_MAX_CONTINUOUS_CN_S if region == "cn" else sl.R3_MAX_CONTINUOUS_GLOBAL_S
    speech_quote = bool(shot.get("speech_quote") or (shot.get("constraints") or {}).get("speech_quote", False))
    is_ai = mod in ("direct_ai", "fallback_ai", "ai_generated", "still_image_kenburns")

    badge_text = str(ff.get("on_screen_text") or "").strip()
    if rtier == "R3" and not badge_text:
        creator = str(ff.get("creator") or ff.get("provider") or "公开报道").strip()
        badge_text = f"资料画面：{creator}"
    elif shot.get("truth_mode") == "exact" and is_ai:
        badge_text = str(ff.get("depiction_label") or "AI画面示意").strip()

    ai_note = f"AI-Generated-Content: {mod} ({plan.get('project', '')}/{shot.get('id', '')})" if is_ai else ""
    must_strip = (not speech_quote) if rtier == "R3" else (str(shot.get("sound_mode") or "supplement") != "source")

    return {
        "is_ai": is_ai,
        "speech_quote": speech_quote,
        "must_strip_audio": must_strip,
        "max_duration_s": (4.0 if speech_quote else r3_cap_s) if rtier == "R3" else None,
        "required_badge_text": badge_text,
        "required_ai_disclosure_note": ai_note,
    }


def _resolve_true_source_kind(mod: str, rtier: str, provider: str) -> str:
    if mod in ("direct_ai", "fallback_ai", "ai_generated"):
        return "ai_generated"
    if mod == "still_image_kenburns":
        return "still_image"
    if mod == "code_motion":
        return "code_motion"
    if provider:
        return provider
    if rtier == "R3":
        return "editorial_clip"
    return "local_media"


def audio_entry_id(cue, selection):
    return "audio-" + str(cue.get("id") or selection.get("asset_id"))


def enforce_plan_rights(
    plan: dict[str, Any],
    *,
    out_ledger_path: Path | None = None,
    out_attribution_path: Path | None = None,
    verify_disk_media: bool = True,
) -> dict[str, Any]:
    """Verify rights & physical compliance across a fulfilled+conformed plan and emit source-ledger.json."""
    clk = pp.clock_from_plan(plan)
    total_s = clk.frames_to_seconds(int(plan["clock"]["duration_frames"]))
    policy = str(plan.get("editorial_policy") or "auto_neutral")
    region = str(plan.get("region") or "cn")
    auto = plan.get("automation") if isinstance(plan.get("automation"), dict) else {}
    allow_sa = bool(auto.get("allow_share_alike", False))

    entries: list[dict[str, Any]] = []
    blocked_shots: list[dict[str, Any]] = []

    for sh in plan.get("shots") or []:
        sid = sh["id"]
        ff = sh.get("fulfillment") or {}
        mod = str(ff.get("resolved_modality") or "").strip()
        if not mod:
            blocked_shots.append({"shot_id": sid, "code": "MISSING_RESOLVED_MODALITY", "reason": "fulfillment.resolved_modality is required"})
            continue

        rtier = str(ff.get("rights_tier") or "").strip()
        if not rtier:
            blocked_shots.append({"shot_id": sid, "code": "MISSING_RIGHTS_TIER", "reason": "fulfillment.rights_tier must be explicitly declared"})
            continue
        if rtier == "R4":
            blocked_shots.append({"shot_id": sid, "code": "R4_HARD_BLOCK", "reason": "unknown_or_forbidden_rights"})
            continue

        media_file = ff.get("conformed_file") or ff.get("local_file")
        sha = str(ff.get("sha256") or "").strip()
        shot_bad = False
        if sha == sl.PLACEHOLDER_SHA256:
            blocked_shots.append({"shot_id": sid, "code": "MISSING_OR_PLACEHOLDER_SHA256", "reason": "placeholder all-zero sha256 rejected"})
            shot_bad = True
        elif verify_disk_media and media_file and Path(media_file).is_file():
            disk_sha = _real_sha256(media_file)
            if not sha:
                sha = disk_sha
            elif sha != disk_sha:
                blocked_shots.append({"shot_id": sid, "code": "SHA256_MISMATCH", "reason": f"declared sha256 {sha[:12]} != disk {disk_sha[:12]}"})
                shot_bad = True
        if not sha:
            blocked_shots.append({"shot_id": sid, "code": "MISSING_OR_PLACEHOLDER_SHA256", "reason": "real file sha256 required"})
            shot_bad = True

        dur_s = round(clk.frames_to_seconds(sh["range"][1] - sh["range"][0]), 3)
        req = plan_shot_rights_requirements(sh, plan)
        speech_quote = req["speech_quote"]
        is_ai = req["is_ai"]

        # Verify physical audio strip on disk if available, otherwise rely on explicit verified boolean (NEVER fabricate True!)
        audio_stripped = bool(ff.get("audio_stripped_verified", ff.get("audio_stripped", False)))
        if verify_disk_media and media_file and Path(media_file).is_file():
            try:
                audio_stripped = not probe_has_audio(Path(media_file))
            except Exception:
                pass

        if rtier == "R3":
            if policy == "strict_cleared":
                blocked_shots.append({"shot_id": sid, "code": "R3_STRICT_POLICY_BLOCK", "reason": "strict_cleared"})
                shot_bad = True
            cap_s = req["max_duration_s"] or (sl.R3_MAX_CONTINUOUS_CN_S if region == "cn" else sl.R3_MAX_CONTINUOUS_GLOBAL_S)
            if dur_s > cap_s + 0.05:
                blocked_shots.append({
                    "shot_id": sid,
                    "code": "R3_DURATION_EXCEEDS_CAP",
                    "reason": f"Shot duration {dur_s:.2f}s exceeds R3 cap {cap_s:.1f}s ({region}); split shot or replace source",
                })
                shot_bad = True
            if not speech_quote and not audio_stripped:
                blocked_shots.append({
                    "shot_id": sid,
                    "code": "R3_AUDIO_NOT_STRIPPED",
                    "reason": "R3 clip still carries audio stream (run conform.py with strip_audio=True first)",
                })
                shot_bad = True
            if not str(ff.get("on_screen_text") or "").strip() or not bool(ff.get("on_screen_verified", False)):
                blocked_shots.append({
                    "shot_id": sid,
                    "code": "R3_UNVERIFIED_ON_SCREEN_BADGE",
                    "reason": "R3 clip requires physically rendered corner citation badge (run conform.py --badge first)",
                })
                shot_bad = True

        if shot_bad:
            continue

        sin = float(ff.get("conformed_in_s", ff.get("source_in_s", 0.0)))
        sout = round(sin + dur_s, 3)
        src_kind = _resolve_true_source_kind(mod, rtier, str(ff.get("provider") or ""))
        lic_id = str(ff.get("license_id") or ("SelfGenerated" if is_ai else ("SelfRendered" if mod == "code_motion" else ""))).strip()
        if not lic_id:
            blocked_shots.append({"shot_id": sid, "code": "MISSING_LICENSE_ID", "reason": "license_id required"})
            continue

        entries.append({
            "asset_id": f"shot-{sid}",
            "media_kind": "video",
            "source_kind": src_kind,
            "rights_tier": rtier,
            "license_id": lic_id,
            "source_page": str(ff.get("source_page") or ""),
            "creator": str(ff.get("creator") or ""),
            "title": str(ff.get("title") or sh.get("brief", "")[:60]),
            "file_sha256": sha,
            "used_intervals_s": [[round(sin, 3), sout]],
            "audio_stripped": audio_stripped,
            "speech_quote": speech_quote,
            "attribution_required": rtier in ("R2", "R3"),
            "attribution_placement": "on_screen" if rtier == "R3" else ("credits" if rtier == "R2" else "none"),
            "on_screen_text": str(ff.get("on_screen_text") or ""),
            "on_screen_verified": bool(ff.get("on_screen_verified", False)),
            "ai_generated": is_ai,
            "ai_disclosure_embedded": bool(ff.get("ai_disclosure_embedded", False)),
        })

    # Include resolved local audio cues — NEVER invent R0 / zero-hash / fake creator!
    anonymous = {}
    for idx, cue in enumerate(plan.get("audio_cues") or []):
        if cue.get("skip") or cue.get("sound_mode") in ("quiet", "source"):
            continue
        sel = cue.get("resolved")
        if sel is None:
            continue
        if not isinstance(sel, dict) or not sel:
            blocked_shots.append({"audio_cue": cue.get("id") or idx, "code": "EMPTY_AUDIO_RESOLVED", "reason": "resolved audio cue cannot be empty"})
            continue
        asha = str(sel.get("sha256") or "").strip()
        if verify_disk_media and sel.get("file_path") and Path(sel["file_path"]).is_file():
            actual = _real_sha256(sel["file_path"])
            if asha and actual != asha:
                blocked_shots.append({"audio_cue": idx, "code": "AUDIO_CHANGED", "reason": "audio hash mismatch"})
                continue
            asha = actual
        if sel.get("unreviewed") or sel.get("rights_tier") == "R4":
            blocked_shots.append({"audio_cue": idx, "code": "AUDIO_RESTRICTED", "reason": "unreviewed or restricted audio"})
            continue
        if not asha or asha == sl.PLACEHOLDER_SHA256:
            blocked_shots.append({"audio_cue": cue.get("id") or idx, "code": "MISSING_AUDIO_SHA256", "reason": "audio cue missing real sha256"})
            continue
        artier = str(sel.get("rights_tier") or "").strip()
        if not artier:
            blocked_shots.append({"audio_cue": cue.get("id") or idx, "code": "MISSING_AUDIO_RIGHTS_TIER", "reason": "audio cue missing rights_tier"})
            continue
        entry = {
            "asset_id": audio_entry_id(cue, sel),
            "media_kind": "audio",
            "source_kind": "audio_" + str(sel.get("origin_kind") or "unknown"),
            "origin_kind": sel.get("origin_kind","unknown"),
            "library_added_at": sel.get("library_added_at"),
            "origin_evidence": sel.get("origin_evidence"),
            "source_asset_id": sel.get("asset_id"),
            "rights_tier": artier,
            "license_id": str(sel.get("license_id") or "").strip(),
            "source_page": str(sel.get("source_page") or "").strip(),
            "credit": str(sel.get("credit") or "").strip(),
            "creator": str(sel.get("creator") or "").strip(),
            "title": str(sel.get("title") or sel.get("asset_id") or ""),
            "file_sha256": asha,
            "attribution_required": bool(sel.get("attribution_required", artier == "R2")),
            "attribution_placement": str(sel.get("attribution_placement") or ("credits" if artier == "R2" else "none")),
            "on_screen_verified": bool(sel.get("on_screen_verified", False)),
            "ai_generated": sel.get("ai_generated"),
            "ai_disclosure_embedded": sel.get("ai_disclosure_embedded") is True or plan.get("ai_disclosure_embedded") is True,
        }
        # The ledger describes sources. Repeated placements stay separate in the mix.
        if not cue.get("id") and sel.get("asset_id"):
            key = entry["asset_id"]
            if key in anonymous and anonymous[key] == entry:
                continue
            anonymous[key] = entry
        entries.append(entry)

    if blocked_shots:
        return {"ok": False, "blocked_shots": blocked_shots, "errors": blocked_shots, "ledger": None}

    ledger = sl.build_ledger(plan["project"], entries, editorial_policy=policy)
    if plan.get("commercial") and any(e.get("media_kind") == "audio" for e in entries):
        ledger["audio_commercial"] = True
    val = sl.validate_ledger(ledger, total_duration_s=total_s, platform_region=region, allow_share_alike=allow_sa)

    if out_ledger_path is not None and val["ok"]:
        out_ledger_path.parent.mkdir(parents=True, exist_ok=True)
        out_ledger_path.write_text(json.dumps(ledger, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if out_attribution_path is not None and val["ok"]:
        out_attribution_path.parent.mkdir(parents=True, exist_ok=True)
        out_attribution_path.write_text(sl.render_attribution_md(ledger), encoding="utf-8")

    return {
        "ok": val["ok"],
        "errors": val["errors"],
        "summary": val["summary"],
        "ledger": ledger,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("plan", type=Path)
    ap.add_argument("--out-ledger", type=Path, default=None)
    ap.add_argument("--out-attribution", type=Path, default=None)
    args = ap.parse_args(argv)
    plan = json.loads(args.plan.read_text(encoding="utf-8"))
    res = enforce_plan_rights(plan, out_ledger_path=args.out_ledger, out_attribution_path=args.out_attribution)
    print(json.dumps({k: v for k, v in res.items() if k != "ledger"}, ensure_ascii=False, indent=2))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
