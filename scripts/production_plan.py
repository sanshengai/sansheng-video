#!/usr/bin/env python3
"""Unified integer-frame hybrid production plan IR (`sansheng-video/production-plan/v1`).

Provides exact rational frame timing with cumulative boundary rounding (zero cumulative drift
across 24/25/30/29.97fps), strict runtime validation of clock/policy/transition/truth_mode
invariants, LLM director metadata pass-through, and lazy AI continuity group projection.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import sys
from typing import Any

SCHEMA_ID = "sansheng-video/production-plan/v1"
VALID_INTENTS = ("evidence", "context", "explain", "drama", "metaphor", "bridge")
VALID_TRUTH_MODES = ("exact", "representative", "illustrative", "fictional")
VALID_SOUND_MODES = ("source", "supplement", "quiet")
VALID_POLICIES = ("auto_neutral", "strict_cleared")
VALID_REGIONS = ("cn", "global")
VALID_CONTINUITY_SCOPES = ("group", "episode")
VALID_TRANSITIONS = ("cut", "action_cut", "dip", "dissolve", "wipe")
VALID_ENTITY_TYPES = ("person", "company", "product", "landmark", "event", "concept")
VALID_MODALITIES = ("sourced_video", "sourced_archival_photo", "code_motion", "still_image_kenburns", "direct_ai")


@dataclass(frozen=True)
class FrameClock:
    fps_num: int = 30
    fps_den: int = 1
    audio_hz: int = 48000

    @property
    def fps(self) -> Fraction:
        if isinstance(self.fps_num, bool) or isinstance(self.fps_den, bool):
            raise ValueError("fps_num and fps_den must be positive integers")
        if self.fps_num <= 0 or self.fps_den <= 0:
            raise ValueError("fps_num and fps_den must be positive integers")
        return Fraction(self.fps_num, self.fps_den)

    @property
    def fps_float(self) -> float:
        return float(self.fps)

    def seconds_to_frames(self, seconds: float) -> int:
        return int(round(Fraction(str(round(float(seconds), 6))) * self.fps))

    def frames_to_seconds(self, frames: int) -> float:
        return float(Fraction(int(frames), 1) / self.fps)

    def frames_to_audio_samples(self, frames: int) -> int:
        return int(round((Fraction(int(frames), 1) / self.fps) * self.audio_hz))


def _strict_int(val: Any, default: int | None = None) -> int:
    if val is None:
        if default is not None:
            return default
        raise ValueError("missing integer value")
    if isinstance(val, bool) or not isinstance(val, int):
        raise ValueError(f"expected integer, got {val!r}")
    return val


def clock_from_plan(plan: dict[str, Any]) -> FrameClock:
    c = plan.get("clock")
    if not isinstance(c, dict):
        raise ValueError("clock must be an object")
    fps_num = _strict_int(c.get("fps_num"), 30) if "fps_num" in c else 30
    fps_den = _strict_int(c.get("fps_den"), 1) if "fps_den" in c else 1
    audio_hz = _strict_int(c.get("audio_hz"), 48000) if "audio_hz" in c else 48000
    if audio_hz <= 0:
        raise ValueError("audio_hz must be positive")
    clk = FrameClock(fps_num=fps_num, fps_den=fps_den, audio_hz=audio_hz)
    _ = clk.fps
    return clk


def shot_input_fingerprint(shot: dict[str, Any]) -> str:
    """Stable hash of the semantic inputs of a shot (used to detect edits & invalidate stale cache)."""
    payload = {
        "range": shot.get("range"),
        "visual_intent": shot.get("visual_intent"),
        "truth_mode": shot.get("truth_mode"),
        "brief": shot.get("brief"),
        "entity": shot.get("entity"),
        "entity_type": shot.get("entity_type"),
        "action": shot.get("action"),
        "era": shot.get("era"),
        "location": shot.get("location"),
        "category": shot.get("category"),
        "preferred_modality": shot.get("preferred_modality"),
        "search_queries": shot.get("search_queries"),
        "speech_quote": bool(shot.get("speech_quote", False)),
        "character_locked": bool(shot.get("character_locked", False)),
        "sound_mode": shot.get("sound_mode") or "supplement",
    }
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


def validate_plan(plan: dict[str, Any]) -> dict[str, Any]:
    """Validate structure, exact integer-frame contiguity, policies, transitions, and truth_mode rules."""
    errors: list[dict[str, Any]] = []
    if not isinstance(plan, dict) or plan.get("schema") != SCHEMA_ID:
        return {"ok": False, "errors": [{"code": "invalid_schema", "message": f"Expected {SCHEMA_ID}"}]}
    if not str(plan.get("project") or "").strip():
        errors.append({"code": "missing_project", "message": "project must be non-empty"})

    ep = plan.get("editorial_policy", "auto_neutral")
    if ep not in VALID_POLICIES:
        errors.append({"code": "invalid_editorial_policy", "message": f"Unknown editorial_policy: {ep!r}"})
    reg = plan.get("region", "cn")
    if reg not in VALID_REGIONS:
        errors.append({"code": "invalid_region", "message": f"Unknown region: {reg!r}"})
    cscope = plan.get("continuity_scope", "group")
    if cscope not in VALID_CONTINUITY_SCOPES:
        errors.append({"code": "invalid_continuity_scope", "message": f"Unknown continuity_scope: {cscope!r}"})

    try:
        clk = clock_from_plan(plan)
    except (ValueError, TypeError) as exc:
        return {"ok": False, "errors": [{"code": "invalid_clock", "message": str(exc)}]}

    raw_dur = (plan.get("clock") or {}).get("duration_frames")
    if isinstance(raw_dur, bool) or not isinstance(raw_dur, int) or raw_dur <= 0:
        errors.append({"code": "invalid_duration_frames", "message": "clock.duration_frames must be positive int"})
        total_frames = 0
    else:
        total_frames = raw_dur

    canvas = plan.get("canvas")
    if not isinstance(canvas, dict):
        errors.append({"code": "invalid_canvas", "message": "canvas must be an object"})
    else:
        cw, ch = canvas.get("width"), canvas.get("height")
        if any(isinstance(v, bool) or not isinstance(v, int) or v < 64 for v in (cw, ch)):
            errors.append({"code": "invalid_canvas", "message": "canvas width and height must be integers >= 64"})

    shots = plan.get("shots")
    if not isinstance(shots, list) or not shots:
        return {"ok": False, "errors": [{"code": "empty_shots", "message": "shots array cannot be empty"}]}

    seen_ids: set[str] = set()
    cursor = 0
    for idx, sh in enumerate(shots):
        if not isinstance(sh, dict):
            errors.append({"index": idx, "code": "invalid_shot", "message": "shot must be object"})
            continue
        sid = str(sh.get("id") or "").strip()
        if not sid:
            errors.append({"index": idx, "code": "missing_shot_id", "message": "shot missing id"})
            continue
        if sid in seen_ids:
            errors.append({"shot_id": sid, "code": "duplicate_shot_id", "message": f"Duplicate shot id: {sid}"})
        seen_ids.add(sid)

        rng = sh.get("range")
        if not isinstance(rng, list) or len(rng) != 2 or not all(isinstance(x, int) and not isinstance(x, bool) for x in rng):
            errors.append({"shot_id": sid, "code": "invalid_range", "message": "range must be [start_frame, end_frame] integers"})
            continue
        sf, ef = rng
        if sf < 0 or ef <= sf:
            errors.append({"shot_id": sid, "code": "non_positive_range", "message": f"Invalid frame range {rng}"})
        elif sf != cursor:
            errors.append({"shot_id": sid, "code": "timeline_gap_or_overlap", "message": f"Expected start_frame={cursor}, got {sf}"})
        cursor = ef

        vi = str(sh.get("visual_intent") or "")
        if vi not in VALID_INTENTS:
            errors.append({"shot_id": sid, "code": "invalid_visual_intent", "message": f"Unknown visual_intent: {vi!r}"})
        tm = str(sh.get("truth_mode") or "")
        if tm not in VALID_TRUTH_MODES:
            errors.append({"shot_id": sid, "code": "invalid_truth_mode", "message": f"Unknown truth_mode: {tm!r}"})
        if tm == "exact" and not str(sh.get("entity") or "").strip():
            errors.append({
                "shot_id": sid,
                "code": "exact_missing_entity_anchor",
                "message": "truth_mode='exact' shot must declare a non-empty entity anchor (event/person/place)",
            })
        if not str(sh.get("brief") or "").strip():
            errors.append({"shot_id": sid, "code": "missing_brief", "message": "shot brief cannot be empty"})
        sm = str(sh.get("sound_mode") or "supplement")
        if sm not in VALID_SOUND_MODES:
            errors.append({"shot_id": sid, "code": "invalid_sound_mode", "message": f"Unknown sound_mode: {sm!r}"})

        et = sh.get("entity_type")
        if et is not None and et != "" and et not in VALID_ENTITY_TYPES:
            errors.append({"shot_id": sid, "code": "invalid_entity_type", "message": f"Unknown entity_type: {et!r}"})
        pm = sh.get("preferred_modality")
        if pm is not None and pm != "" and pm not in VALID_MODALITIES:
            errors.append({"shot_id": sid, "code": "invalid_preferred_modality", "message": f"Unknown preferred_modality: {pm!r}"})
        tr_out = sh.get("transition_out")
        if tr_out is not None:
            if not isinstance(tr_out, dict):
                errors.append({"shot_id": sid, "code": "invalid_transition", "message": "transition_out must be object"})
            else:
                tk = tr_out.get("kind", "cut")
                if tk not in VALID_TRANSITIONS:
                    errors.append({"shot_id": sid, "code": "invalid_transition", "message": f"Unknown transition kind: {tk!r}"})

    if total_frames > 0 and cursor != total_frames:
        errors.append({
            "code": "duration_mismatch",
            "message": f"Shots cover {cursor} frames, but clock.duration_frames is {total_frames}",
        })

    return {
        "ok": len(errors) == 0,
        "errors": errors,
        "shot_count": len(shots),
        "duration_s": round(clk.frames_to_seconds(cursor), 3),
    }


def build_plan_from_narration(
    project: str,
    beats: list[dict[str, Any]],
    *,
    fps_num: int = 30,
    fps_den: int = 1,
    width: int = 1920,
    height: int = 1080,
    editorial_policy: str = "auto_neutral",
    region: str = "cn",
    automation: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Audio-first plan generator using cumulative boundary rounding (zero cumulative frame drift)."""
    if not beats:
        raise ValueError("beats cannot be empty")
    clk = FrameClock(fps_num=fps_num, fps_den=fps_den)
    fps_frac = clk.fps
    shots: list[dict[str, Any]] = []
    cursor = 0
    cum_s = Fraction(0, 1)

    for idx, b in enumerate(beats, start=1):
        dur_s = float(b.get("duration_s") or 0.0)
        if dur_s <= 0:
            raise ValueError(f"beat #{idx} duration_s must be > 0")
        cum_s += Fraction(str(round(dur_s, 6)))
        target_end = int(round(cum_s * fps_frac))
        end_frame = max(cursor + 1, target_end)
        sid = str(b.get("id") or f"S{idx:02d}")
        shot: dict[str, Any] = {
            "id": sid,
            "range": [cursor, end_frame],
            "visual_intent": b.get("visual_intent") or "context",
            "truth_mode": b.get("truth_mode") or "illustrative",
            "brief": b.get("brief") or b.get("text") or f"Shot {sid}",
            "entity": b.get("entity"),
            "entity_type": b.get("entity_type"),
            "action": b.get("action"),
            "era": b.get("era"),
            "location": b.get("location"),
            "category": b.get("category") or "",
            "preferred_modality": b.get("preferred_modality"),
            "search_queries": b.get("search_queries"),
            "speech_quote": bool(b.get("speech_quote", False)),
            "evidence_note": b.get("evidence_note") or "",
            "allow_broll_slowmo": bool(b.get("allow_broll_slowmo", False)),
            "continuity_group": b.get("continuity_group") or "default",
            "character_locked": bool(b.get("character_locked", False)),
            "sound_mode": b.get("sound_mode") or "supplement",
            "narration_text": b.get("text") or "",
            "overlay": b.get("overlay"),
            "constraints": b.get("constraints") or {},
        }
        if b.get("transition_out"):
            shot["transition_out"] = b["transition_out"]
        shots.append(shot)
        cursor = end_frame

    auto_cfg = {
        "review_mode": "exceptions_only",
        "allow_archival_photo": True,
        "allow_generic_stock": True,
        "allow_share_alike": False,
        "exact_fallback": "archival_photo",
        "max_generation_seconds": 120,
        "max_attempts_per_shot": 2,
        **(automation or {}),
    }
    return {
        "schema": SCHEMA_ID,
        "project": project,
        "editorial_policy": editorial_policy,
        "region": region,
        "continuity_scope": "group",
        "automation": auto_cfg,
        "clock": {"fps_num": fps_num, "fps_den": fps_den, "audio_hz": 48000, "duration_frames": cursor},
        "canvas": {"width": width, "height": height, "color_space": "bt709"},
        "shots": shots,
        "audio_cues": [],
    }


def partition_ai_continuity_groups(plan: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """Group all shots routed/fallen-back to `direct_ai` / `ai_generated` by continuity_group."""
    groups: dict[str, list[dict[str, Any]]] = {}
    scope = str(plan.get("continuity_scope") or "group")
    for sh in plan.get("shots") or []:
        ff = sh.get("fulfillment") or {}
        mode = ff.get("resolved_modality") or ff.get("lane")
        if mode in ("ai_generated", "direct_ai", "fallback_ai", "AWAITING_AI_GENERATION"):
            gkey = "episode" if scope == "episode" else str(sh.get("continuity_group") or "default")
            groups.setdefault(gkey, []).append(sh)
    return groups


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_val = sub.add_parser("validate", help="Validate production_plan.json")
    p_val.add_argument("plan", type=Path)

    p_bld = sub.add_parser("build", help="Build production_plan.json from narration beats JSON")
    p_bld.add_argument("beats", type=Path)
    p_bld.add_argument("--project", required=True)
    p_bld.add_argument("--out", required=True, type=Path)
    p_bld.add_argument("--fps-num", type=int, default=30)
    p_bld.add_argument("--fps-den", type=int, default=1)
    p_bld.add_argument("--width", type=int, default=1920)
    p_bld.add_argument("--height", type=int, default=1080)
    p_bld.add_argument("--region", choices=VALID_REGIONS, default="cn")

    args = ap.parse_args(argv)
    if args.cmd == "validate":
        data = json.loads(args.plan.read_text(encoding="utf-8"))
        res = validate_plan(data)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res["ok"] else 1
    if args.cmd == "build":
        raw = json.loads(args.beats.read_text(encoding="utf-8"))
        beats = raw.get("beats", raw) if isinstance(raw, dict) else raw
        plan = build_plan_from_narration(
            args.project, beats,
            fps_num=args.fps_num, fps_den=args.fps_den,
            width=args.width, height=args.height, region=args.region,
        )
        val = validate_plan(plan)
        if not val["ok"]:
            print(json.dumps(val, ensure_ascii=False, indent=2), file=sys.stderr)
            return 1
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"ok": True, "out": str(args.out), **val}, ensure_ascii=False, indent=2))
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
