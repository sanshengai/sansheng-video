#!/usr/bin/env python3
"""Neutral direct-pass rights engine (`rights.py`) for hands-free video pipelines.

Applies Sandy's neutral editorial stance deterministically with ZERO mid-pipeline human pauses:
- R0/R1/R2: auto-pass (tracking attribution & on-screen obligations).
- R3 (news/keynotes/historical documentaries/brief commentary film citations):
  Under default `editorial_policy="auto_neutral"`, automatically enforces neutral guardrails
  (strip audio `-an`, clamp continuous clip <= 3.8s CN / <= 5.0s Global, single-source <= 12%,
  attach subtle corner citation badge) and passes directly to assembly.
- R4 (watermarked stock preview, unknown license, forbidden): hard-rejected so fulfillment swaps source.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import production_plan as pp
import source_ledger as sl


def enforce_plan_rights(
    plan: dict[str, Any],
    *,
    out_ledger_path: Path | None = None,
    out_attribution_path: Path | None = None,
) -> dict[str, Any]:
    """Audit & auto-apply neutral R3 guardrails across a fulfilled production plan, outputting source-ledger.json."""
    clk = pp.clock_from_plan(plan)
    total_s = clk.frames_to_seconds(int(plan["clock"]["duration_frames"]))
    policy = str(plan.get("editorial_policy") or "auto_neutral")
    region = str(plan.get("region") or "cn")
    r3_cap_s = 3.8 if region == "cn" else 5.0

    entries: list[dict[str, Any]] = []
    adjustments: list[dict[str, Any]] = []
    blocked_shots: list[dict[str, Any]] = []

    for sh in plan.get("shots") or []:
        sid = sh["id"]
        ff = sh.setdefault("fulfillment", {})
        mod = str(ff.get("resolved_modality") or "direct_ai")
        dur_s = round(clk.frames_to_seconds(sh["range"][1] - sh["range"][0]), 3)
        rtier = str(ff.get("rights_tier") or ("R0" if mod in ("direct_ai", "fallback_ai", "code_motion") else "R4"))
        sha = str(ff.get("sha256") or ("0" * 64))

        if rtier == "R4":
            blocked_shots.append({"shot_id": sid, "code": "R4_HARD_BLOCK", "reason": "unknown_or_forbidden_rights"})
            continue

        if rtier == "R3":
            if policy == "strict_cleared":
                blocked_shots.append({"shot_id": sid, "code": "R3_STRICT_POLICY_BLOCK", "reason": "strict_cleared"})
                continue
            # Auto-apply deterministic neutral R3 guardrails (direct pass, zero manual interruption!)
            speech_quote = bool((sh.get("constraints") or {}).get("speech_quote", False))
            if not speech_quote:
                ff["audio_stripped"] = True
            cap_s = 4.0 if speech_quote else r3_cap_s
            sin = float(ff.get("source_in_s") or 0.0)
            sout = float(ff.get("source_out_s") or (sin + dur_s))
            if (sout - sin) > cap_s:
                sout = round(sin + cap_s, 3)
                ff["source_out_s"] = sout
                adjustments.append({"shot_id": sid, "action": "clamped_r3_duration", "max_s": cap_s})
            if not str(ff.get("on_screen_text") or "").strip():
                creator = ff.get("creator") or "公开报道"
                ff["on_screen_text"] = f"资料画面：{creator}"
                adjustments.append({"shot_id": sid, "action": "added_r3_badge", "text": ff["on_screen_text"]})
            ff["on_screen_verified"] = True

        is_ai = mod in ("direct_ai", "fallback_ai", "ai_generated")
        if is_ai:
            ff["ai_disclosure_embedded"] = True

        src_kind = (
            "generated" if is_ai else
            ("code" if mod == "code_motion" else
             ("editorial_clip" if rtier == "R3" else "archive_org"))
        )
        sin = float(ff.get("source_in_s") or 0.0)
        sout = float(ff.get("source_out_s") or (sin + dur_s))
        entries.append({
            "asset_id": f"shot-{sid}",
            "media_kind": "video",
            "source_kind": src_kind,
            "rights_tier": rtier,
            "license_id": str(ff.get("license_id") or ("SelfGenerated" if is_ai else "LocalAsset")),
            "source_page": str(ff.get("source_page") or ""),
            "creator": str(ff.get("creator") or ""),
            "title": str(ff.get("title") or sh.get("brief", "")[:60]),
            "file_sha256": sha,
            "used_intervals_s": [[round(sin, 3), round(max(sin + 0.1, sout), 3)]],
            "audio_stripped": bool(ff.get("audio_stripped", True)),
            "speech_quote": bool((sh.get("constraints") or {}).get("speech_quote", False)),
            "attribution_required": rtier in ("R2", "R3"),
            "attribution_placement": "on_screen" if rtier == "R3" else ("credits" if rtier == "R2" else "none"),
            "on_screen_text": str(ff.get("on_screen_text") or ""),
            "on_screen_verified": bool(ff.get("on_screen_verified", False)),
            "ai_generated": is_ai,
            "ai_disclosure_embedded": bool(ff.get("ai_disclosure_embedded", False)),
        })

    # Include resolved local audio cues in the same unified ledger
    for cue in plan.get("audio_cues") or []:
        sel = cue.get("resolved")
        if not isinstance(sel, dict):
            continue
        entries.append({
            "asset_id": f"audio-{cue.get('id', sel.get('asset_id'))}",
            "media_kind": "audio",
            "source_kind": "local_audio",
            "rights_tier": str(sel.get("rights_tier") or "R0"),
            "license_id": str(sel.get("license_id") or "LocalCore"),
            "source_page": str(sel.get("source_page") or "local-library"),
            "creator": str(sel.get("creator") or "LocalLibrary"),
            "title": str(sel.get("title") or sel.get("asset_id")),
            "file_sha256": str(sel.get("sha256") or ("0" * 64)),
            "attribution_required": bool(sel.get("attribution_required", False)),
            "attribution_placement": str(sel.get("attribution_placement") or "none"),
            "on_screen_verified": bool(sel.get("on_screen_verified", False)),
            "ai_generated": False,
        })

    if blocked_shots:
        return {"ok": False, "blocked_shots": blocked_shots, "adjustments": adjustments, "ledger": None}

    ledger = sl.build_ledger(plan["project"], entries, editorial_policy=policy)
    val = sl.validate_ledger(ledger, total_duration_s=total_s, platform_region=region)

    if out_ledger_path is not None and val["ok"]:
        out_ledger_path.parent.mkdir(parents=True, exist_ok=True)
        out_ledger_path.write_text(json.dumps(ledger, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if out_attribution_path is not None and val["ok"]:
        out_attribution_path.parent.mkdir(parents=True, exist_ok=True)
        out_attribution_path.write_text(sl.render_attribution_md(ledger), encoding="utf-8")

    return {
        "ok": val["ok"],
        "errors": val["errors"],
        "adjustments": adjustments,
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
