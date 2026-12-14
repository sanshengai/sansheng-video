#!/usr/bin/env python3
"""Compile a fulfilled & conformed `production_plan.json` into unified `EDL JSON v2`.

Post-audit v2 guarantees:
- Strict media grammar: rejects R4 in EDL, rejects cross-dissolve across AI <-> real-footage
  boundaries, rejects unlabeled or trivial (`"x"`) depiction_label on `exact` AI shots, and
  rejects unstripped R3 audio.
- Honors R3/source_out duration caps strictly (never stretches an 8s clip while ledger says 5.5s!).
- Auto-emits `corner_citation` overlay track entry if `on_screen_text` is present and not yet burned in.
- Embeds `sha256`, `provider`, and `project` on EDL scenes for end-to-end cross-file binding.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import production_plan as pp
import source_ledger as sl

_VALID_DEPICTION_RE = re.compile(
    r"(?:示意|演示|图解|模拟|还原|虚构|AI|生成|\b(?:illustration|simulated|concept|recreation|ai[- ]generated)\b)",
    re.I,
)


def _modality_family(mod: str) -> str:
    if mod in ("direct_ai", "fallback_ai", "ai_generated", "still_image_kenburns"):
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

    region = str(((edl.get("metadata") or {}).get("region")) or "cn")
    r3_cap = sl.R3_MAX_CONTINUOUS_CN_S if region == "cn" else sl.R3_MAX_CONTINUOUS_GLOBAL_S

    for idx, sc in enumerate(scenes):
        sid = sc.get("shot_id") or f"scene-{idx+1}"
        mod = str(sc.get("modality") or "")
        tm = str(sc.get("truth_mode") or "")
        lbl = str(sc.get("depiction_label") or "").strip()
        rtier = str(sc.get("rights_tier") or "")

        if rtier == "R4":
            errors.append({
                "shot_id": sid,
                "code": "r4_forbidden_in_edl",
                "message": f"Scene {sid} carries forbidden R4 rights_tier",
            })

        # Rule 1: `exact` truth_mode NEVER backed by unlabeled or trivial-label (`"x"`) AI!
        if tm == "exact" and _modality_family(mod) == "ai":
            if len(lbl) < 4 or not _VALID_DEPICTION_RE.search(lbl):
                errors.append({
                    "shot_id": sid,
                    "code": "exact_unlabeled_ai",
                    "message": f"Shot {sid} has truth_mode='exact' backed by AI with missing/trivial depiction_label ({lbl!r})",
                })

        # Rule 2: NO dissolve across AI <-> real-footage boundary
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

        # Rule 3: R3 must strip source audio & stay within continuous cap
        if rtier == "R3":
            speech_quote = bool(sc.get("speech_quote", False))
            if not sc.get("audio_stripped", False) and not speech_quote:
                errors.append({
                    "shot_id": sid,
                    "code": "r3_audio_not_stripped",
                    "message": f"R3 scene {sid} must strip source audio unless speech_quote=true",
                })
            seg_dur = float(sc.get("source_out", 0.0)) - float(sc.get("source_in", 0.0))
            cap = 4.0 if speech_quote else r3_cap
            if seg_dur > cap + 0.05:
                errors.append({
                    "shot_id": sid,
                    "code": "r3_duration_exceeds_cap",
                    "message": f"R3 scene {sid} duration {seg_dur:.2f}s exceeds {cap:.1f}s cap ({region})",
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
    """Compile fulfilled & conformed `production_plan.json` into EDL JSON v2."""
    val = pp.validate_plan(plan)
    if not val["ok"]:
        raise ValueError(f"Invalid plan: {val['errors']}")
    clk = pp.clock_from_plan(plan)
    fps = clk.fps_float
    region = str(plan.get("region") or "cn")
    r3_cap = sl.R3_MAX_CONTINUOUS_CN_S if region == "cn" else sl.R3_MAX_CONTINUOUS_GLOBAL_S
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

        rtier = str(ff.get("rights_tier") or "")
        speech_quote = bool(sh.get("speech_quote") or (sh.get("constraints") or {}).get("speech_quote", False))
        # Honor declared source_out_s cap if un-conformed raw clip has an explicit upper bound
        if not ff.get("conformed_file") and ff.get("source_out_s") is not None:
            avail = float(ff["source_out_s"]) - float(ff.get("source_in_s") or 0.0)
            if dur > avail + 0.08:
                raise ValueError(f"Shot {sid} duration {dur:.2f}s exceeds authorized source window {avail:.2f}s")
        if rtier == "R3":
            cap = 4.0 if speech_quote else r3_cap
            if dur > cap + 0.05:
                raise ValueError(f"R3 shot {sid} duration {dur:.2f}s exceeds {cap:.1f}s cap ({region})")

        tr = dict(sh.get("transition_out") or {"kind": "cut", "frames": 0})
        mod = str(ff.get("resolved_modality") or "")
        if not mod:
            raise ValueError(f"Shot {sid} missing resolved_modality")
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
            "provider": str(ff.get("provider") or ""),
            "sha256": str(ff.get("sha256") or ""),
            "truth_mode": sh["truth_mode"],
            "rights_tier": rtier or "R0",
            "audio_stripped": bool(ff.get("audio_stripped_verified", ff.get("audio_stripped", False))),
            "speech_quote": speech_quote,
            "depiction_label": str(ff.get("depiction_label") or ""),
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
        elif str(ff.get("on_screen_text") or "").strip() and not bool(ff.get("on_screen_verified", False)):
            overlay_tracks.append({
                "id": f"badge-{sid}",
                "shot_id": sid,
                "timeline_start": t_start,
                "timeline_end": t_end,
                "spec": {"template": "corner_citation", "props": {"text": ff["on_screen_text"]}},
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
            "region": region,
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
