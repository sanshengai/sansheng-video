#!/usr/bin/env python3
"""Compile a reference-video remake plan with incremental element-slot swaps.

Pure Python standard library; consumes a structured remake manifest (such as
remake-manifest/1.0 produced from shot-by-shot reference breakdown), merges
optional incremental slot swaps without clobbering prior rounds, packs shots
along real cut boundaries within a target platform's duration limit, outputs
both faithful original and element-swapped prompts (full + P01..Pn segments),
binds uploads and compiled text with SHA-256, optionally lints via
lint_video_prompt.py, and optionally exports a single-file offline HTML
remake workbench.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
import hashlib
import html
import json
from pathlib import Path
import sys
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from lint_video_prompt import lint_shot_prompt  # noqa: E402

PLATFORM_SPECS: dict[str, dict[str, Any]] = {
    "seedance": {
        "label": "Seedance 2.0 / 2.5",
        "mode": "Omni-Reference (Video Ref + Multi-Image Subjects)",
        "default_max_s": 15.0,
        "draft_resolution": "720P",
        "final_resolution": "1080P",
        "supports_depth_video": True,
        "steps": [
            "Open the multi-modal / omni-reference video workspace (verify current UI mode and duration tier).",
            "Upload the depth/motion reference video into the video reference slot (if using depth control).",
            "Upload replacement element images in the exact @image1..@imageN order listed for this segment.",
            "Match source aspect ratio; run a high-risk segment at 720P first to verify motion and contact before 1080P.",
            "Copy the full or segmented prompt below; for commercial release, strip source audio and mix original/licensed audio in post.",
        ],
    },
    "kling": {
        "label": "Kling (Omni / Multi-Subject Reference)",
        "mode": "Video Motion Reference + Multi-Image Subject Reference",
        "default_max_s": 10.0,
        "draft_resolution": "720P",
        "final_resolution": "1080P",
        "supports_depth_video": True,
        "steps": [
            "Select the multi-subject / motion-reference video workspace (verify active model tier limits).",
            "Attach the depth/motion reference video if supported by the chosen mode.",
            "Upload replacement element images in the exact @image1..@imageN order for the segment.",
            "Match source aspect ratio and generate segment by segment (5s or 10s tier), testing the riskiest cut first.",
            "Assemble accepted MP4 segments in post and replace source audio with original/licensed voice and music.",
        ],
    },
    "minimax-h3": {
        "label": "MiniMax H3",
        "mode": "Multi-Reference / Subject Reference Video",
        "default_max_s": 10.0,
        "draft_resolution": "720P",
        "final_resolution": "1080P",
        "supports_depth_video": True,
        "steps": [
            "Open the reference-guided video mode and verify current duration/resolution limits.",
            "Attach the depth reference video (when supported) and replacement images in exact @image1..@imageN order.",
            "Test one representative segment before running all segments P01..Pn.",
            "Assemble segments along source cuts and replace source audio before commercial publishing.",
        ],
    },
    "magi-2": {
        "label": "MAGI-2",
        "mode": "Chunk-Based Cinematic Continuation / Reference",
        "default_max_s": 10.0,
        "draft_resolution": "720P",
        "final_resolution": "1080P",
        "supports_depth_video": True,
        "steps": [
            "Confirm current MAGI-2 reference input options and per-chunk duration limit.",
            "Feed reference video / keyframe and replacement subject images in @image1..@imageN order.",
            "Generate sequentially across P01..Pn while checking cut continuity and lighting stability.",
            "Strip any draft source audio and run final mix + loudness QA before delivery.",
        ],
    },
    "i2v-keyframe": {
        "label": "Single-Image I2V (Keyframe Re-render Track)",
        "mode": "Per-Shot Re-rendered Keyframe -> Single-Image I2V",
        "default_max_s": 7.0,
        "draft_resolution": "720P",
        "final_resolution": "1080P",
        "supports_depth_video": False,
        "steps": [
            "For each affected shot, re-render its start keyframe image with your replacement element while keeping source framing and lighting.",
            "Verify every keyframe (composition, lighting, contact points, no unintended source text) before video generation.",
            "Submit one keyframe per shot using your single-image I2V profile (e.g., muse-i2v-continuous / still / action).",
            "Trim to reliable motion windows, assemble via timeline/EDL, and mix original/licensed audio.",
        ],
    },
}

DEFAULT_SLOT_CATEGORIES = {
    "product": "Product / Core Subject",
    "scene": "Scene / Background & Surface",
    "lighting": "Lighting / Color & Atmosphere",
    "talent": "Talent / Hands & Human Presence",
    "wardrobe": "Wardrobe / Carried Props",
}


def load_plan(path: Path) -> dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not data.get("shots"):
        raise ValueError(f"Remake plan must be a JSON object with a non-empty 'shots' list: {path}")
    seen_ids: set[str] = set()
    for idx, shot in enumerate(data["shots"], 1):
        sid = str(shot.get("id") or f"S{idx:02d}").strip()
        if sid in seen_ids:
            raise ValueError(f"Duplicate shot id in remake plan: {sid}")
        seen_ids.add(sid)
        shot["id"] = sid
        if "start_s" not in shot or "end_s" not in shot:
            dur = float(shot.get("duration_s") or 2.0)
            prev_end = float(data["shots"][idx - 2]["end_s"]) if idx > 1 else 0.0
            shot["start_s"] = round(prev_end, 3)
            shot["end_s"] = round(prev_end + dur, 3)
        shot["start_s"] = round(float(shot["start_s"]), 3)
        shot["end_s"] = round(float(shot["end_s"]), 3)
        shot["duration_s"] = round(max(0.0, shot["end_s"] - shot["start_s"]), 3)
    return data


def _normalize_slots(raw_slots: list[dict[str, Any]] | None, all_shot_ids: list[str]) -> list[dict[str, Any]]:
    slots: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in raw_slots or []:
        sid = str(item.get("id", "")).strip()
        if not sid or sid in seen:
            continue
        seen.add(sid)
        affected = [str(x).strip() for x in (item.get("affected_shots") or []) if str(x).strip()]
        rep = str(item.get("replacement") or "").strip()
        img = str(item.get("image") or "").strip()
        status = str(item.get("status") or ("swapped" if (rep or img) else "keep_source")).strip()
        slots.append({
            "id": sid,
            "category": str(item.get("category") or DEFAULT_SLOT_CATEGORIES.get(sid, sid)).strip(),
            "status": status,
            "affected_shots": affected,
            "original": str(item.get("original") or "").strip(),
            "replacement": rep,
            "image": img,
            "shot_overrides": dict(item.get("shot_overrides") or {}),
        })
    if not slots:
        for sid, cat in DEFAULT_SLOT_CATEGORIES.items():
            slots.append({
                "id": sid,
                "category": cat,
                "status": "keep_source",
                "affected_shots": list(all_shot_ids) if sid in ("product", "scene", "lighting") else [],
                "original": "",
                "replacement": "",
                "image": "",
                "shot_overrides": {},
            })
    return slots


def merge_swaps(
    base_slots: list[dict[str, Any]],
    *,
    prior_state: dict[str, Any] | None = None,
    swap_patch: dict[str, Any] | None = None,
    cli_slots: dict[str, str] | None = None,
    cli_images: dict[str, str] | None = None,
    all_shot_ids: list[str] | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Merge prior cumulative state and new swap overrides into canonical slot list.

    Unspecified slots remain untouched (keep_source or previous round's swapped state).
    Returns (merged_slots, merged_forbidden_source_terms).
    """
    slots = deepcopy(base_slots)
    by_id = {s["id"]: s for s in slots}
    all_ids = list(all_shot_ids or [])

    def _apply_slot_map(slot_updates: dict[str, Any] | list[dict[str, Any]] | None) -> None:
        if not slot_updates:
            return
        if isinstance(slot_updates, list):
            items = [(str(x.get("id", "")).strip(), x) for x in slot_updates if isinstance(x, dict)]
        elif isinstance(slot_updates, dict):
            items = [(str(k).strip(), v) for k, v in slot_updates.items()]
        else:
            return
        for sid, patch in items:
            if not sid:
                continue
            if sid not in by_id:
                new_slot = {
                    "id": sid,
                    "category": DEFAULT_SLOT_CATEGORIES.get(sid, sid),
                    "status": "keep_source",
                    "affected_shots": list(all_ids),
                    "original": "",
                    "replacement": "",
                    "image": "",
                    "shot_overrides": {},
                }
                slots.append(new_slot)
                by_id[sid] = new_slot
            cur = by_id[sid]
            if isinstance(patch, str):
                patch = {"replacement": patch}
            if not isinstance(patch, dict):
                continue
            if patch.get("reset") or patch.get("status") == "keep_source":
                cur["status"] = "keep_source"
                cur["replacement"] = ""
                cur["image"] = ""
                cur["shot_overrides"] = {}
                continue
            if patch.get("category"):
                cur["category"] = str(patch["category"]).strip()
            if "affected_shots" in patch and isinstance(patch["affected_shots"], list):
                cur["affected_shots"] = [str(x).strip() for x in patch["affected_shots"] if str(x).strip()]
            if "replacement" in patch and patch["replacement"] is not None:
                cur["replacement"] = str(patch["replacement"]).strip()
            if "image" in patch and patch["image"] is not None:
                cur["image"] = str(patch["image"]).strip()
            if isinstance(patch.get("shot_overrides"), dict):
                merged_ov = dict(cur.get("shot_overrides") or {})
                for k, v in patch["shot_overrides"].items():
                    if str(v).strip():
                        merged_ov[str(k).strip()] = str(v).strip()
                cur["shot_overrides"] = merged_ov
            if cur["replacement"] or cur["image"] or cur["shot_overrides"]:
                cur["status"] = "swapped"
                if not cur["affected_shots"] and all_ids:
                    cur["affected_shots"] = list(all_ids)

    forbidden: list[str] = []
    if prior_state:
        _apply_slot_map(prior_state.get("slots"))
        forbidden.extend(str(t).strip() for t in (prior_state.get("forbidden_source_terms") or []) if str(t).strip())
    if swap_patch:
        _apply_slot_map(swap_patch.get("slots"))
        forbidden.extend(str(t).strip() for t in (swap_patch.get("forbidden_source_terms") or []) if str(t).strip())
    if cli_slots:
        _apply_slot_map({k: {"replacement": v} for k, v in cli_slots.items()})
    if cli_images:
        _apply_slot_map({k: {"image": v} for k, v in cli_images.items()})

    return slots, list(dict.fromkeys(forbidden))


def pack_segments(shots: list[dict[str, Any]], max_s: float) -> list[dict[str, Any]]:
    """Pack contiguous shots into P01..Pn segments along cut boundaries within max_s."""
    cap = max(1.0, float(max_s))
    groups: list[list[dict[str, Any]]] = []
    cur: list[dict[str, Any]] = []
    cur_dur = 0.0
    for s in shots:
        sdur = float(s["duration_s"])
        if cur and (cur_dur + sdur) > cap + 1e-6:
            groups.append(cur)
            cur = [s]
            cur_dur = sdur
        else:
            cur.append(s)
            cur_dur += sdur
    if cur:
        groups.append(cur)

    packed: list[dict[str, Any]] = []
    for idx, grp in enumerate(groups, 1):
        start_s = grp[0]["start_s"]
        end_s = grp[-1]["end_s"]
        dur = round(end_s - start_s, 3)
        packed.append({
            "id": f"P{idx:02d}",
            "shots": [g["id"] for g in grp],
            "start_s": start_s,
            "end_s": end_s,
            "duration_s": dur,
            "exceeds_limit": dur > cap + 1e-6,
        })
    return packed


def _shot_base_line(shot: dict[str, Any], index_in_block: int) -> str:
    cut_label = "Opening" if index_in_block == 1 and shot.get("cut_type") == "opening" else "Hard cut"
    parts: list[str] = [cut_label]
    if shot.get("camera"):
        parts.append(f"Camera: {str(shot['camera']).strip().rstrip('.')}")
    if shot.get("camera_vs_light"):
        parts.append(f"Light/Optics: {str(shot['camera_vs_light']).strip().rstrip('.')}")
    if shot.get("description"):
        parts.append(str(shot["description"]).strip().rstrip("."))
    if shot.get("contact_chain"):
        parts.append(f"Contact: {str(shot['contact_chain']).strip().rstrip('.')}")
    if shot.get("mechanism"):
        parts.append(f"Mechanism: {str(shot['mechanism']).strip().rstrip('.')}")
    if len(parts) == 1:
        parts.append("Follow source visual composition and pacing")
    return f"{shot['id']} ({shot['start_s']:.2f}s-{shot['end_s']:.2f}s): " + "; ".join(parts) + "."


def _build_uploads_for_shots(
    slots: list[dict[str, Any]], shot_ids: set[str]
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Assign deterministic local @image1..M indices for slots active in shot_ids."""
    uploads: list[dict[str, Any]] = []
    slot_tag: dict[str, str] = {}
    img_idx = 0
    for s in slots:
        if s["status"] != "swapped" or not s["image"]:
            continue
        if not (set(s["affected_shots"]) & shot_ids):
            continue
        img_idx += 1
        tag = f"@image{img_idx}"
        slot_tag[s["id"]] = tag
        uploads.append({
            "index": img_idx,
            "tag": tag,
            "slot_id": s["id"],
            "category": s["category"],
            "file": s["image"],
            "description": s["replacement"] or s["category"],
            "affected_shots": [sid for sid in s["affected_shots"] if sid in shot_ids],
        })
    return uploads, slot_tag


def _compile_block(
    shots: list[dict[str, Any]],
    *,
    aspect: str,
    slots: list[dict[str, Any]],
    swapped: bool,
    depth_video: str,
    depth_has_audio: bool,
    commercial_strip_audio: bool,
    platform: str,
) -> tuple[str, list[dict[str, Any]]]:
    shot_ids = {s["id"] for s in shots}
    spec = PLATFORM_SPECS[platform]
    lines: list[str] = [f"Aspect ratio {aspect}. Platform mode: {spec['label']} ({spec['mode']})."]

    if depth_video and spec["supports_depth_video"]:
        audio_note = (
            "strip source audio for commercial release; mix original/licensed audio in post"
            if commercial_strip_audio
            else ("depth video carries draft source audio for rhythm check only; replace audio before publishing"
                  if depth_has_audio else "mute depth video; add original/licensed audio in post")
        )
        lines.append(f"Video Ref: {depth_video} (lock camera trajectory, cut timing and spatial depth; {audio_note}).")

    uploads: list[dict[str, Any]] = []
    slot_tag: dict[str, str] = {}
    if swapped:
        uploads, slot_tag = _build_uploads_for_shots(slots, shot_ids)
        active_swaps = [s for s in slots if s["status"] == "swapped" and (set(s["affected_shots"]) & shot_ids)]
        kept_slots = [s for s in slots if s["status"] != "swapped"]
        if uploads:
            lines.append("Image Refs (upload in order): " + "; ".join(
                f"{u['tag']} = {u['category']} ({u['description']}, file: {u['file']})" for u in uploads
            ) + ".")
        if active_swaps:
            swap_summary = []
            for s in active_swaps:
                tag = slot_tag.get(s["id"])
                label = s["replacement"] or s["category"]
                swap_summary.append(f"{s['category']} -> {label}" + (f" ({tag})" if tag else ""))
            lines.append("Element Swaps: " + "; ".join(swap_summary) + ".")
        if kept_slots:
            lines.append(
                "Unchanged (keep from source reference): "
                + ", ".join(s["category"] for s in kept_slots)
                + "."
            )
    else:
        lines.append("Mode: Faithful original remake skeleton (no element swaps applied).")

    lines.append("")
    for idx, shot in enumerate(shots, 1):
        if not swapped:
            lines.append(_shot_base_line(shot, idx))
            continue

        affecting = [s for s in slots if s["status"] == "swapped" and shot["id"] in s["affected_shots"]]
        if not affecting:
            lines.append(_shot_base_line(shot, idx) + " [Unchanged: keep source reference elements.]")
            continue

        # Prefer explicit structured shot override written by agent/author for material-accurate rewrites
        override_texts: list[str] = []
        fallback_swaps: list[str] = []
        used_tags_in_overrides: set[str] = set()
        for s in affecting:
            tag = slot_tag.get(s["id"])
            ov = (s.get("shot_overrides") or {}).get(shot["id"])
            if ov:
                text_ov = ov.strip().rstrip(".")
                if tag and tag not in text_ov:
                    text_ov = f"{text_ov} ({tag})"
                override_texts.append(text_ov)
                if tag:
                    used_tags_in_overrides.add(tag)
            else:
                desc = s["replacement"] or s["category"]
                fallback_swaps.append(f"{s['category']} -> {desc}" + (f" ({tag})" if tag else ""))

        if override_texts and not fallback_swaps:
            cut_label = "Opening" if idx == 1 and shot.get("cut_type") == "opening" else "Hard cut"
            cam_bit = f"Camera: {str(shot['camera']).strip().rstrip('.')}; " if shot.get("camera") else ""
            lines.append(
                f"{shot['id']} ({shot['start_s']:.2f}s-{shot['end_s']:.2f}s): "
                f"{cut_label}; {cam_bit}" + "; ".join(override_texts) + "."
            )
        else:
            base = _shot_base_line(shot, idx).rstrip(".")
            extras = [*override_texts, *(f"Swap {x}" for x in fallback_swaps)]
            lines.append(f"{base}; " + "; ".join(extras) + ".")

    lines.append("")
    if commercial_strip_audio:
        lines.append("Audio & Compliance: No source music or voiceover carried to commercial output; mix original/licensed audio in post.")
    else:
        lines.append("Audio & Compliance: Draft rhythm reference only; replace source music and voiceover with original/licensed tracks before publishing.")
    return "\n".join(lines).strip(), uploads


def compile_plan(
    plan: dict[str, Any],
    *,
    prior_state: dict[str, Any] | None = None,
    swap_patch: dict[str, Any] | None = None,
    cli_slots: dict[str, str] | None = None,
    cli_images: dict[str, str] | None = None,
    platform: str = "seedance",
    segment_max_s: float | None = None,
    depth_video: str = "",
    depth_has_audio: bool = False,
    commercial_strip_audio: bool = True,
    recreation_video: str = "",
) -> dict[str, Any]:
    if platform not in PLATFORM_SPECS:
        raise ValueError(f"Unsupported platform {platform!r}; choose from {', '.join(PLATFORM_SPECS)}")
    shots = deepcopy(plan["shots"])
    all_shot_ids = [s["id"] for s in shots]
    source = dict(plan.get("source") or {})
    aspect = str(source.get("aspect") or "9:16")

    base_slots = _normalize_slots(plan.get("slots"), all_shot_ids)
    merged_slots, extra_forbidden = merge_swaps(
        base_slots,
        prior_state=prior_state,
        swap_patch=swap_patch,
        cli_slots=cli_slots,
        cli_images=cli_images,
        all_shot_ids=all_shot_ids,
    )
    forbidden = list(dict.fromkeys([
        *(str(t).strip() for t in (plan.get("forbidden_source_terms") or []) if str(t).strip()),
        *extra_forbidden,
    ]))

    eff_depth = depth_video or str((swap_patch or {}).get("depth_video") or (prior_state or {}).get("depth_video") or "").strip()
    eff_max_s = float(
        segment_max_s
        if segment_max_s is not None
        else (plan.get("segment_max_s") or PLATFORM_SPECS[platform]["default_max_s"])
    )
    segments = pack_segments(shots, eff_max_s)
    shots_by_id = {s["id"]: s for s in shots}

    orig_full, _ = _compile_block(
        shots, aspect=aspect, slots=merged_slots, swapped=False,
        depth_video=eff_depth, depth_has_audio=depth_has_audio,
        commercial_strip_audio=commercial_strip_audio, platform=platform,
    )
    swap_full, full_uploads = _compile_block(
        shots, aspect=aspect, slots=merged_slots, swapped=True,
        depth_video=eff_depth, depth_has_audio=depth_has_audio,
        commercial_strip_audio=commercial_strip_audio, platform=platform,
    )

    compiled_segments: list[dict[str, Any]] = []
    for seg in segments:
        seg_shots = [shots_by_id[sid] for sid in seg["shots"]]
        orig_seg, _ = _compile_block(
            seg_shots, aspect=aspect, slots=merged_slots, swapped=False,
            depth_video=eff_depth, depth_has_audio=depth_has_audio,
            commercial_strip_audio=commercial_strip_audio, platform=platform,
        )
        swap_seg, seg_uploads = _compile_block(
            seg_shots, aspect=aspect, slots=merged_slots, swapped=True,
            depth_video=eff_depth, depth_has_audio=depth_has_audio,
            commercial_strip_audio=commercial_strip_audio, platform=platform,
        )
        compiled_segments.append({
            **seg,
            "original_prompt": orig_seg,
            "swapped_prompt": swap_seg,
            "uploads": seg_uploads,
        })

    digest_payload = {
        "platform": platform,
        "segment_max_s": eff_max_s,
        "depth_video": eff_depth,
        "uploads": full_uploads,
        "original_full": orig_full,
        "swapped_full": swap_full,
        "segments": [
            {
                "id": s["id"],
                "shots": s["shots"],
                "uploads": s["uploads"],
                "original_prompt": s["original_prompt"],
                "swapped_prompt": s["swapped_prompt"],
            }
            for s in compiled_segments
        ],
    }
    sha256_hex = hashlib.sha256(
        json.dumps(digest_payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()

    has_any_swap = any(s["status"] == "swapped" for s in merged_slots)
    return {
        "schema_version": "remake-compiled/1.0",
        "platform": platform,
        "platform_spec": PLATFORM_SPECS[platform],
        "source": source,
        "depth_video": eff_depth,
        "depth_has_audio": depth_has_audio,
        "commercial_strip_audio": commercial_strip_audio,
        "recreation_video": recreation_video,
        "segment_max_s": eff_max_s,
        "has_swaps": has_any_swap,
        "slots": merged_slots,
        "forbidden_source_terms": forbidden,
        "shots": shots,
        "original": {"full": orig_full},
        "swapped": {"full": swap_full, "uploads": full_uploads},
        "segments": compiled_segments,
        "upgrade_suggestions": list(plan.get("upgrade_suggestions") or []),
        "delivery_sha256": sha256_hex,
    }


def lint_compiled_result(result: dict[str, Any]) -> list[dict[str, Any]]:
    """Run lint_video_prompt (omni-ref mode) over original + swapped full and segment outputs."""
    issues_out: list[dict[str, Any]] = []
    forbidden = result.get("forbidden_source_terms") or []
    max_s = float(result["segment_max_s"])

    checks = [
        ("original_full", result["original"]["full"], 0, None, None),
        ("swapped_full", result["swapped"]["full"], len(result["swapped"]["uploads"]), None, None),
    ]
    for seg in result["segments"]:
        checks.append((f"original_{seg['id']}", seg["original_prompt"], 0, seg["duration_s"], max_s))
        checks.append((f"swapped_{seg['id']}", seg["swapped_prompt"], len(seg["uploads"]), seg["duration_s"], max_s))

    for target_id, text, ref_count, seg_dur, cap_s in checks:
        shot_obj: dict[str, Any] = {
            "id": target_id,
            "raw_prompt": text,
            "forbidden_source_terms": forbidden,
            "ref_count": ref_count,
            "require_all_refs": ref_count > 0,
            "no_speech": False,
        }
        if seg_dur is not None and cap_s is not None:
            shot_obj["segment_duration_s"] = seg_dur
            shot_obj["max_duration_s"] = cap_s
        for item in lint_shot_prompt(shot_obj, mode="omni-ref"):
            issues_out.append({"target": target_id, **item})
    return issues_out


def render_workbench_html(result: dict[str, Any], out_path: Path) -> Path:
    """Render a self-contained single-file offline HTML workbench (zero external CDN)."""
    esc = html.escape
    spec = result["platform_spec"]
    src_video = str((result.get("source") or {}).get("video") or "")
    depth_video = str(result.get("depth_video") or "")
    rec_video = str(result.get("recreation_video") or "")

    payload_json = json.dumps(
        {
            "platform": result["platform"],
            "platformLabel": spec["label"],
            "mode": spec["mode"],
            "hasSwaps": result["has_swaps"],
            "sha256": result["delivery_sha256"],
            "srcVideo": src_video,
            "depthVideo": depth_video,
            "recVideo": rec_video,
            "originalFull": result["original"]["full"],
            "swappedFull": result["swapped"]["full"],
            "fullUploads": result["swapped"]["uploads"],
            "segments": [
                {
                    "id": s["id"],
                    "shots": s["shots"],
                    "start_s": s["start_s"],
                    "end_s": s["end_s"],
                    "duration_s": s["duration_s"],
                    "exceeds_limit": s["exceeds_limit"],
                    "original": s["original_prompt"],
                    "swapped": s["swapped_prompt"],
                    "uploads": s["uploads"],
                }
                for s in result["segments"]
            ],
            "slots": result["slots"],
            "steps": spec["steps"],
        },
        ensure_ascii=False,
    ).replace("</", "<\\/")

    slot_rows = []
    for s in result["slots"]:
        badge = "Swapped" if s["status"] == "swapped" else "Keep Source"
        cls = "badge-swap" if s["status"] == "swapped" else "badge-keep"
        detail = esc(s["replacement"] or s["original"] or "Inherit from source reference")
        shots_str = esc(", ".join(s["affected_shots"]) or "None")
        img_str = esc(s["image"] or "--")
        slot_rows.append(
            f"<tr><td><strong>{esc(s['id'])}</strong><br><small>{esc(s['category'])}</small></td>"
            f"<td><span class='badge {cls}'>{badge}</span></td>"
            f"<td>{shots_str}</td><td>{detail}</td><td><code>{img_str}</code></td></tr>"
        )

    steps_li = "".join(f"<li>{esc(step)}</li>" for step in spec["steps"])
    compliance_msg = (
        "Commercial audio compliance enabled: strip source audio/BGM and mix original or licensed tracks before release."
        if result["commercial_strip_audio"]
        else "Draft timing mode: replace source audio/BGM with original or licensed tracks before any public or commercial release."
    )

    page = f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Remake &amp; Slot-Swap Workbench ({esc(spec['label'])})</title>
<style>
:root{{--bg:#f6f7f9;--card:#fff;--ink:#18181b;--muted:#63636b;--line:#e4e4e7;--accent:#0f62fe;--swap:#0a7f5a;--warn:#b45309}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--ink);font:14px/1.6 -apple-system,BlinkMacSystemFont,'SF Pro Text','PingFang SC',sans-serif}}
.wrap{{max-width:1180px;margin:0 auto;padding:24px 20px 48px}}
.top{{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:12px;margin-bottom:18px}}
h1{{margin:0;font-size:20px;letter-spacing:-.02em}}
.meta{{color:var(--muted);font-size:12.5px}}
.banner{{background:#fffbeb;border:1px solid #fde68a;color:var(--warn);padding:10px 14px;border-radius:10px;margin-bottom:18px;font-size:13px}}
.grid{{display:grid;grid-template-columns:1.15fr .85fr;gap:18px;align-items:start}}
@media(max-width:900px){{.grid{{grid-template-columns:1fr}}}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:16px 18px;margin-bottom:16px;box-shadow:0 1px 3px rgba(0,0,0,.03)}}
.card h2{{margin:0 0 10px;font-size:15px}}
.tabs{{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:12px}}
button{{border:1px solid var(--line);background:#fff;color:var(--ink);padding:6px 12px;border-radius:8px;cursor:pointer;font:500 13px/1.2 inherit}}
button.active{{background:var(--accent);color:#fff;border-color:var(--accent)}}
button.copy{{background:#f4f4f5}}
button.copy:hover{{background:#e4e4e7}}
pre{{margin:8px 0 0;background:#111318;color:#f4f4f5;padding:13px;border-radius:10px;white-space:pre-wrap;word-break:break-word;font:12.5px/1.55 ui-monospace,SFMono-Regular,Menlo,monospace;max-height:360px;overflow:auto}}
table{{width:100%;border-collapse:collapse;font-size:13px}}
th,td{{text-align:left;padding:8px 6px;border-bottom:1px solid var(--line);vertical-align:top}}
.badge{{display:inline-block;padding:2px 8px;border-radius:999px;font-size:11.5px;font-weight:600}}
.badge-swap{{background:#d1fae5;color:var(--swap)}}
.badge-keep{{background:#f4f4f5;color:var(--muted)}}
.wipe-box{{position:relative;width:100%;aspect-ratio:16/9;background:#0b0b0e;border-radius:10px;overflow:hidden;display:flex;align-items:center;justify-content:center;color:#a1a1aa;font-size:12.5px}}
.wipe-box video{{position:absolute;inset:0;width:100%;height:100%;object-fit:contain}}
#vOverlay{{clip-path:inset(0 50% 0 0)}}
.slider-row{{display:flex;align-items:center;gap:10px;margin-top:8px;font-size:12.5px;color:var(--muted)}}
.slider-row input{{flex:1}}
.sha{{font-family:ui-monospace,Menlo,monospace;font-size:11.5px;color:var(--muted);word-break:break-all}}
ol{{margin:6px 0 0 18px;padding:0}}
li{{margin-bottom:5px}}
</style>
</head>
<body>
<div class="wrap">
  <div class="top">
    <div>
      <h1>Remake &amp; Slot-Swap Workbench</h1>
      <div class="meta">Platform: {esc(spec['label'])} -- {esc(spec['mode'])} | Segment limit: {result['segment_max_s']:.1f}s | Shots: {len(result['shots'])}</div>
    </div>
    <div class="sha">SHA-256: {esc(result['delivery_sha256'])}</div>
  </div>
  <div class="banner">{esc(compliance_msg)}</div>
  <div class="grid">
    <div>
      <div class="card">
        <h2>Prompts (Original Remake vs Element-Swapped)</h2>
        <div class="tabs">
          <button id="btnSwap" class="active" onclick="setVariant('swapped')">Element-Swapped</button>
          <button id="btnOrig" onclick="setVariant('original')">Original Remake</button>
          <button class="copy" onclick="copyText(currentFull())">Copy Full Prompt</button>
        </div>
        <div id="uploadSummary" class="meta"></div>
        <pre id="fullPrompt"></pre>
      </div>
      <div class="card">
        <h2>Segments (P01..Pn)</h2>
        <div id="segTabs" class="tabs"></div>
        <div id="segMeta" class="meta"></div>
        <pre id="segPrompt"></pre>
      </div>
    </div>
    <div>
      <div class="card">
        <h2>Local Video Monitor (Source / Depth / Recreation)</h2>
        <div class="wipe-box" id="monitor">
          <span id="monitorHint">Attach local video paths (--depth-video / --recreation-video) to enable synced wipe preview.</span>
          <video id="vBase" muted playsinline controls hidden></video>
          <video id="vOverlay" muted playsinline hidden></video>
        </div>
        <div class="slider-row">
          <span>Wipe compare</span>
          <input id="wipe" type="range" min="0" max="100" value="50" oninput="setWipe(this.value)">
          <button onclick="togglePlay()">Play / Pause</button>
        </div>
      </div>
      <div class="card">
        <h2>Element Slots (Keep Source by Default)</h2>
        <table>
          <thead><tr><th>Slot</th><th>State</th><th>Shots</th><th>Detail</th><th>Image</th></tr></thead>
          <tbody>{''.join(slot_rows)}</tbody>
        </table>
      </div>
      <div class="card">
        <h2>Platform Execution Steps</h2>
        <ol>{steps_li}</ol>
      </div>
    </div>
  </div>
</div>
<script>
const DATA = {payload_json};
let variant = DATA.hasSwaps ? 'swapped' : 'original';
let segIdx = 0;
function currentFull(){{ return variant === 'swapped' ? DATA.swappedFull : DATA.originalFull; }}
function setVariant(v){{
  variant = v;
  document.getElementById('btnSwap').classList.toggle('active', v === 'swapped');
  document.getElementById('btnOrig').classList.toggle('active', v === 'original');
  renderPrompts();
}}
function renderPrompts(){{
  document.getElementById('fullPrompt').textContent = currentFull();
  const up = variant === 'swapped' && DATA.fullUploads.length
    ? 'Upload order: ' + DATA.fullUploads.map(u => u.tag + '=' + u.file).join(' | ')
    : 'No replacement images attached for this view.';
  document.getElementById('uploadSummary').textContent = up;
  const bar = document.getElementById('segTabs');
  bar.innerHTML = '';
  DATA.segments.forEach((s, i) => {{
    const b = document.createElement('button');
    b.textContent = s.id + ' (' + s.duration_s + 's)';
    if(i === segIdx) b.className = 'active';
    b.onclick = () => {{ segIdx = i; renderPrompts(); }};
    bar.appendChild(b);
  }});
  const seg = DATA.segments[segIdx];
  if(seg){{
    const txt = variant === 'swapped' ? seg.swapped : seg.original;
    const cp = document.createElement('button');
    cp.className = 'copy';
    cp.textContent = 'Copy ' + seg.id;
    cp.onclick = () => copyText(txt);
    bar.appendChild(cp);
    const segUp = variant === 'swapped' && seg.uploads.length
      ? ' | Uploads: ' + seg.uploads.map(u => u.tag + '=' + u.file).join(', ')
      : '';
    document.getElementById('segMeta').textContent =
      seg.id + ': ' + seg.shots.join(', ') + ' (' + seg.start_s + 's-' + seg.end_s + 's)' + segUp;
    document.getElementById('segPrompt').textContent = txt;
  }}
}}
function copyText(t){{
  if(navigator.clipboard && navigator.clipboard.writeText){{ navigator.clipboard.writeText(t); }}
}}
function setWipe(val){{
  document.getElementById('vOverlay').style.clipPath = 'inset(0 ' + (100 - Number(val)) + '% 0 0)';
}}
function initVideos(){{
  const base = document.getElementById('vBase');
  const over = document.getElementById('vOverlay');
  const hint = document.getElementById('monitorHint');
  const primary = DATA.srcVideo || DATA.depthVideo || DATA.recVideo;
  const secondary = DATA.recVideo && DATA.recVideo !== primary ? DATA.recVideo : (DATA.depthVideo && DATA.depthVideo !== primary ? DATA.depthVideo : '');
  if(primary){{ base.src = primary; base.hidden = false; hint.hidden = true; }}
  if(secondary){{ over.src = secondary; over.hidden = false; }}
  base.addEventListener('timeupdate', () => {{
    if(!over.hidden && Math.abs(over.currentTime - base.currentTime) > 0.12) over.currentTime = base.currentTime;
  }});
}}
function togglePlay(){{
  const base = document.getElementById('vBase'), over = document.getElementById('vOverlay');
  if(base.hidden) return;
  if(base.paused){{ base.play(); if(!over.hidden) over.play(); }}
  else {{ base.pause(); if(!over.hidden) over.pause(); }}
}}
setVariant(variant);
initVideos();
</script>
</body>
</html>
"""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(page, encoding="utf-8")
    return out_path


def _parse_kv(items: list[str]) -> dict[str, str]:
    parsed: dict[str, str] = {}
    for raw in items:
        if "=" not in raw:
            raise ValueError(f"Expected KEY=VALUE, got {raw!r}")
        k, v = raw.split("=", 1)
        parsed[k.strip()] = v.strip()
    return parsed


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("plan", type=Path, help="Input remake manifest JSON (e.g. remake-manifest/1.0)")
    ap.add_argument("--out", type=Path, required=True, help="Output directory for compiled prompts & manifest")
    ap.add_argument("--swap-file", type=Path, default=None, help="Optional JSON patch defining slot swaps")
    ap.add_argument("--set-slot", action="append", default=[], help="Quick slot description override: slot_id=text")
    ap.add_argument("--slot-image", action="append", default=[], help="Quick slot image binding: slot_id=path")
    ap.add_argument("--state", type=Path, default=None, help="Path for cumulative swap state JSON")
    ap.add_argument("--cumulative", action="store_true", help="Layer new swaps on top of prior state JSON")
    ap.add_argument("--platform", default="seedance", choices=sorted(PLATFORM_SPECS))
    ap.add_argument("--segment-max-s", type=float, default=None, help="Override segment packing duration ceiling")
    ap.add_argument("--depth-video", default="", help="Optional depth/motion reference video path")
    ap.add_argument("--depth-has-audio", action="store_true", help="Depth reference video contains draft source audio")
    ap.add_argument("--draft-keep-audio", action="store_true", help="Mark output as draft timing run rather than commercial stripped audio")
    ap.add_argument("--recreation-video", default="", help="Optional generated recreation MP4 for workbench comparison")
    ap.add_argument("--lint", action="store_true", help="Run lint_video_prompt (omni-ref) and fail on errors")
    ap.add_argument("--workbench-html", type=Path, default=None, help="Optional path to export offline single-file HTML workbench")
    args = ap.parse_args(argv)

    plan = load_plan(args.plan)
    state_path = args.state or (args.out / "remake_state.json")
    prior_state = None
    if args.cumulative and state_path.is_file():
        prior_state = json.loads(state_path.read_text(encoding="utf-8"))
    swap_patch = json.loads(args.swap_file.read_text(encoding="utf-8")) if args.swap_file else None
    cli_slots = _parse_kv(args.set_slot)
    cli_images = _parse_kv(args.slot_image)

    result = compile_plan(
        plan,
        prior_state=prior_state,
        swap_patch=swap_patch,
        cli_slots=cli_slots,
        cli_images=cli_images,
        platform=args.platform,
        segment_max_s=args.segment_max_s,
        depth_video=args.depth_video,
        depth_has_audio=args.depth_has_audio,
        commercial_strip_audio=not args.draft_keep_audio,
        recreation_video=args.recreation_video,
    )

    if args.lint:
        lint_issues = lint_compiled_result(result)
        errors = [x for x in lint_issues if x["severity"] == "error"]
        if errors:
            for e in errors:
                print(f"[LINT ERROR] {e['target']} ({e['code']}): {e['message']}", file=sys.stderr)
            return 1

    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "original_full.txt").write_text(result["original"]["full"] + "\n", encoding="utf-8")
    (args.out / "swapped_full.txt").write_text(result["swapped"]["full"] + "\n", encoding="utf-8")
    for seg in result["segments"]:
        (args.out / f"original_{seg['id']}.txt").write_text(seg["original_prompt"] + "\n", encoding="utf-8")
        (args.out / f"swapped_{seg['id']}.txt").write_text(seg["swapped_prompt"] + "\n", encoding="utf-8")

    manifest_out = {
        "schema_version": result["schema_version"],
        "platform": result["platform"],
        "segment_max_s": result["segment_max_s"],
        "depth_video": result["depth_video"],
        "commercial_strip_audio": result["commercial_strip_audio"],
        "has_swaps": result["has_swaps"],
        "uploads_full": result["swapped"]["uploads"],
        "segments": [
            {
                "id": s["id"],
                "shots": s["shots"],
                "start_s": s["start_s"],
                "end_s": s["end_s"],
                "duration_s": s["duration_s"],
                "exceeds_limit": s["exceeds_limit"],
                "uploads": s["uploads"],
            }
            for s in result["segments"]
        ],
        "delivery_sha256": result["delivery_sha256"],
    }
    (args.out / "upload_manifest.json").write_text(
        json.dumps(manifest_out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    state_payload = {
        "slots": result["slots"],
        "forbidden_source_terms": result["forbidden_source_terms"],
        "depth_video": result["depth_video"],
    }
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    wb_written = None
    if args.workbench_html:
        wb_written = str(render_workbench_html(result, args.workbench_html))

    print(json.dumps({
        "platform": result["platform"],
        "shots": len(result["shots"]),
        "segments": len(result["segments"]),
        "has_swaps": result["has_swaps"],
        "uploads": len(result["swapped"]["uploads"]),
        "delivery_sha256": result["delivery_sha256"],
        "workbench_html": wb_written,
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
