#!/usr/bin/env python3
"""Compile a fulfilled & conformed `production_plan.json` into unified `EDL JSON v2`.

Backward compatible with `validate_edl.py` / `check_merge_compat.py` / `assemble_edl.py`,
while adding:
- Deterministic media grammar enforcement (NO cross-dissolve across AI <-> real-footage boundaries,
  NO unlabeled photorealistic AI backing `truth_mode='exact'`).
- Sparse HyperFrames Alpha overlay track entries (`overlay_tracks`).
- Unified audio bus specs (`audio_buses`) & provenance ledger binding (`source_ledger`).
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


def _modality_family(mod: str) -> str:
    if mod in ("direct_ai", "fallback_ai", "ai_generated"):
        return "ai"
    if mod in ("sourced_video", "sourced_archival_photo", "user_footage"):
        return "real"
    return "code"


def check_media_grammar(edl: dict[str, Any]) -> dict[str, Any]:
    """Validate hybrid editorial grammar rules over EDL JSON v2."""
    errors: list[dict[str, Any]] = []
    warnings: list[str] = []
    scenes = edl.get("scenes") or []
    if not scenes:
        return {"ok": False, "errors": [{"code": "empty_scenes", "message": "EDL scenes cannot be empty"}], "warnings": []}

    for idx, sc in enumerate(scenes):
        sid = sc.get("shot_id") or f"scene-{idx+1}"
        mod = str(sc.get("modality") or "")
        tm = str(sc.get("truth_mode") or "")
        lbl = str(sc.get("depiction_label") or "")

        # Rule 1: `exact` truth_mode NEVER backed by unlabeled photorealistic AI
        if tm == "exact" and _modality_family(mod) == "ai" and not lbl:
            errors.append({
                "shot_id": sid,
                "code": "exact_unlabeled_ai",
                "message": f"Shot {sid} has truth_mode='exact' backed by AI without explicit depiction_label",
            })

        # Rule 2: NO dissolve across AI <-> real-footage boundary (exposes texture seam!)
        if idx + 1 < len(scenes):
            nxt = scenes[idx + 1]
            tr = (sc.get("transition_out") or {}).get("kind", "cut")
            f1 = _modality_family(mod)
            f2 = _modality_family(str(nxt.get("modality") or ""))
            if tr == "dissolve" and {f1, f2} == {"ai", "real"}:
                errors.append({
                    "shot_id": sid,
                    "code": "ai_real_dissolve_forbidden",
                    "message": f"Cross-dissolve forbidden between {f1} ({sid}) and {f2} ({nxt.get('shot_id')}); use cut/action_cut/J-L audio bridge",
                })

        # Rule 3: R3 must strip source audio unless explicit speech_quote
        if sc.get("rights_tier") == "R3" and not sc.get("audio_stripped", True) and not sc.get("speech_quote", False):
            errors.append({
                "shot_id": sid,
                "code": "r3_audio_not_stripped",
                "message": f"R3 scene {sid} must strip source audio unless speech_quote=true",
            })

    return {"ok": len(errors) == 0, "errors": errors, "warnings": warnings}


def compile_plan_to_edl_v2(
    plan: dict[str, Any],
    *,
    audio_mode: str = "external",
    audio_file: str | None = None,
    source_ledger_rel: str | None = None,
    auto_fix_ai_real_dissolve: bool = True,
) -> dict[str, Any]:
    """Compile fulfilled `production_plan.json` into EDL JSON v2 consumable by `assemble_edl.py`."""
    val = pp.validate_plan(plan)
    if not val["ok"]:
        raise ValueError(f"Invalid plan: {val['errors']}")
    clk = pp.clock_from_plan(plan)
    fps = clk.fps_float
    total_dur = round(clk.frames_to_seconds(int(plan["clock"]["duration_frames"])), 4)
    head_buf = round(4.0 / fps, 4)

    scenes: list[dict[str, Any]] = []
    overlay_tracks: list[dict[str, Any]] = []
    shots = plan["shots"]

    for idx, sh in enumerate(shots):
        sid = sh["id"]
        ff = sh.get("fulfillment") or {}
        src = ff.get("conformed_file") or ff.get("local_file")
        if not src:
            raise ValueError(f"Shot {sid} missing conformed_file/local_file before EDL compilation")
        t_start = round(clk.frames_to_seconds(sh["range"][0]), 4)
        t_end = round(clk.frames_to_seconds(sh["range"][1]), 4)
        dur = round(t_end - t_start, 4)
        s_in = float(ff.get("conformed_in_s", ff.get("source_in_s", head_buf)))
        if s_in < (3.0 / fps) - 1e-4:
            s_in = head_buf
        s_out = round(s_in + dur, 4)

        tr = dict(sh.get("transition_out") or {"kind": "cut", "frames": 0})
        mod = str(ff.get("resolved_modality") or "direct_ai")
        if auto_fix_ai_real_dissolve and idx + 1 < len(shots) and tr.get("kind") == "dissolve":
            nxt_mod = str((shots[idx + 1].get("fulfillment") or {}).get("resolved_modality") or "direct_ai")
            if {_modality_family(mod), _modality_family(nxt_mod)} == {"ai", "real"}:
                tr = {"kind": "cut", "frames": 0, "downgraded_from": "dissolve"}

        scenes.append({
            "n": idx + 1,
            "shot_id": sid,
            "section": sh.get("continuity_group") or "main",
            "source": str(src),
            "source_in": round(s_in, 4),
            "source_out": s_out,
            "timeline_start": t_start,
            "timeline_end": t_end,
            "modality": mod,
            "truth_mode": sh["truth_mode"],
            "rights_tier": ff.get("rights_tier") or "R0",
            "audio_stripped": bool(ff.get("audio_stripped", True)),
            "speech_quote": bool((sh.get("constraints") or {}).get("speech_quote", False)),
            "depiction_label": ff.get("depiction_label") or "",
            "transition_out": tr,
        })

        if sh.get("overlay"):
            overlay_tracks.append({
                "id": f"ovl-{sid}",
                "shot_id": sid,
                "timeline_start": t_start,
                "timeline_end": t_end,
                "spec": sh["overlay"],
            })

    edl: dict[str, Any] = {
        "schema": "sansheng-video/edl/v2",
        "metadata": {
            "project": plan["project"],
            "fps": fps,
            "width": plan["canvas"]["width"],
            "height": plan["canvas"]["height"],
            "total_duration": total_dur,
            "editorial_policy": plan.get("editorial_policy", "auto_neutral"),
            "region": plan.get("region", "cn"),
        },
        "audio_mode": audio_mode,
        "scenes": scenes,
        "overlay_tracks": overlay_tracks,
        "audio_buses": plan.get("audio_cues") or [],
    }
    if audio_file:
        edl["audio_file"] = audio_file
    if source_ledger_rel:
        edl["source_ledger"] = source_ledger_rel
    return edl


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("plan", type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--audio-mode", choices=("source", "silent", "external"), default="silent")
    ap.add_argument("--audio-file", default=None)
    ap.add_argument("--source-ledger", default=None)
    args = ap.parse_args(argv)
    plan = json.loads(args.plan.read_text(encoding="utf-8"))
    edl = compile_plan_to_edl_v2(
        plan, audio_mode=args.audio_mode, audio_file=args.audio_file, source_ledger_rel=args.source_ledger,
    )
    gram = check_media_grammar(edl)
    if not gram["ok"]:
        print(json.dumps(gram, ensure_ascii=False, indent=2), file=sys.stderr)
        return 1
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(edl, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"ok": True, "edl": str(args.out), "scenes": len(edl["scenes"]), "overlays": len(edl["overlay_tracks"])}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
