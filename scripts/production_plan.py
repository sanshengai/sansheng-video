#!/usr/bin/env python3
"""Unified integer-frame hybrid production plan IR (`sansheng-video/production-plan/v1`).

Provides exact rational frame timing (zero cumulative rounding drift across 24/25/30/29.97fps),
validates `truth_mode` & contiguity invariants, derives plans audio-first from narration
segments, and projects AI continuity groups lazily (zero GPU lease needed when AI count == 0).
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from fractions import Fraction
import json
from pathlib import Path
import sys
from typing import Any

SCHEMA_ID = "sansheng-video/production-plan/v1"
VALID_INTENTS = ("evidence", "context", "explain", "drama", "metaphor", "bridge")
VALID_TRUTH_MODES = ("exact", "representative", "illustrative", "fictional")
VALID_SOUND_MODES = ("source", "supplement", "quiet")


@dataclass(frozen=True)
class FrameClock:
    fps_num: int = 30
    fps_den: int = 1
    audio_hz: int = 48000

    @property
    def fps(self) -> Fraction:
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


def clock_from_plan(plan: dict[str, Any]) -> FrameClock:
    c = plan.get("clock") or {}
    return FrameClock(
        fps_num=int(c.get("fps_num") or 30),
        fps_den=int(c.get("fps_den") or 1),
        audio_hz=int(c.get("audio_hz") or 48000),
    )


def validate_plan(plan: dict[str, Any]) -> dict[str, Any]:
    """Validate structure, exact integer-frame contiguity, truth_mode rules, and continuity groups."""
    errors: list[dict[str, Any]] = []
    if not isinstance(plan, dict) or plan.get("schema") != SCHEMA_ID:
        return {"ok": False, "errors": [{"code": "invalid_schema", "message": f"Expected {SCHEMA_ID}"}]}
    if not str(plan.get("project") or "").strip():
        errors.append({"code": "missing_project", "message": "project must be non-empty"})

    try:
        clk = clock_from_plan(plan)
        _ = clk.fps
    except (ValueError, TypeError) as exc:
        return {"ok": False, "errors": [{"code": "invalid_clock", "message": str(exc)}]}

    total_frames = int((plan.get("clock") or {}).get("duration_frames") or 0)
    if total_frames <= 0:
        errors.append({"code": "invalid_duration_frames", "message": "clock.duration_frames must be > 0"})

    canvas = plan.get("canvas") or {}
    if int(canvas.get("width") or 0) < 64 or int(canvas.get("height") or 0) < 64:
        errors.append({"code": "invalid_canvas", "message": "canvas width and height must be >= 64"})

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
) -> dict[str, Any]:
    """Audio-first plan generator: converts timed narration beats into exact contiguous integer frames."""
    if not beats:
        raise ValueError("beats cannot be empty")
    clk = FrameClock(fps_num=fps_num, fps_den=fps_den)
    shots: list[dict[str, Any]] = []
    cursor = 0
    for idx, b in enumerate(beats, start=1):
        dur_s = float(b.get("duration_s") or 0.0)
        if dur_s <= 0:
            raise ValueError(f"beat #{idx} duration_s must be > 0")
        n_frames = max(1, clk.seconds_to_frames(dur_s))
        sid = str(b.get("id") or f"S{idx:02d}")
        shots.append({
            "id": sid,
            "range": [cursor, cursor + n_frames],
            "visual_intent": b.get("visual_intent") or "context",
            "truth_mode": b.get("truth_mode") or "illustrative",
            "brief": b.get("brief") or b.get("text") or f"Shot {sid}",
            "entity": b.get("entity"),
            "era": b.get("era"),
            "location": b.get("location"),
            "category": b.get("category") or "",
            "continuity_group": b.get("continuity_group") or "default",
            "character_locked": bool(b.get("character_locked", False)),
            "sound_mode": b.get("sound_mode") or "supplement",
            "narration_text": b.get("text") or "",
            "overlay": b.get("overlay"),
            "constraints": b.get("constraints") or {},
        })
        cursor += n_frames

    return {
        "schema": SCHEMA_ID,
        "project": project,
        "editorial_policy": editorial_policy,
        "region": region,
        "continuity_scope": "group",
        "clock": {"fps_num": fps_num, "fps_den": fps_den, "audio_hz": 48000, "duration_frames": cursor},
        "canvas": {"width": width, "height": height, "color_space": "bt709"},
        "shots": shots,
        "audio_cues": [],
    }


def partition_ai_continuity_groups(plan: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """Group all shots routed/fallen-back to `ai_generated` by continuity_group (lazy fleet lease)."""
    groups: dict[str, list[dict[str, Any]]] = {}
    scope = str(plan.get("continuity_scope") or "group")
    for sh in plan.get("shots") or []:
        ff = sh.get("fulfillment") or {}
        mode = ff.get("resolved_modality") or ff.get("lane")
        if mode in ("ai_generated", "direct_ai", "fallback_ai"):
            gkey = "episode" if scope == "episode" else str(sh.get("continuity_group") or "default")
            groups.setdefault(gkey, []).append(sh)
    return groups


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_val = sub.add_parser("validate", help="Validate production_plan.json")
    p_val.add_argument("plan", type=Path)
    args = ap.parse_args(argv)
    data = json.loads(args.plan.read_text(encoding="utf-8"))
    res = validate_plan(data)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
