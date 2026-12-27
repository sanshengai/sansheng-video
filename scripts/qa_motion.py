#!/usr/bin/env python3
"""Deterministic, zero-GPU pixel-level motion smoothness & anti-stutter analyzer.

Detects four distinct motion defects on rendered MP4 deliverables (with or without a timeline/plan/EDL):
  1. HARD_DUP_STUTTER         -- periodic frozen/duplicate frames in moving segments (e.g. 24->30 bare fps=30)
  2. BLEND_GHOST_JUDDER       -- linear alpha cross-fade ghosting from `minterpolate=mi_mode=blend`
  3. TAIL_OR_MID_FREEZE       -- >=0.4s digital clone freeze inside or at the tail of a moving shot
  4. ZOOMPAN_STAIRCASE_JITTER -- integer-pixel step shaking from FFmpeg `zoompan` on still-image zooms

Analyzes a downscaled center region-of-interest (ROI) so animated top headers or bottom captions neither
mask video stutter nor trigger false positives on intentionally static title/diagram cards.
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

STATIC_KINDS = frozenset({"anim", "aha", "sting", "end", "card", "title", "slide", "overlay", "diagram"})
STILL_ZOOM_SOURCES = frozenset({"ai_still", "still", "still_image_kenburns", "ken_burns", "photo_zoom"})
STRICT_2PCT_DUP_RATIO = 0.02
ROOT = Path(__file__).resolve().parents[1]


def _resolve_profile_dup_ratio(profile_dir: str | None = None) -> float | None:
    try:
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from setup import profile as load_setup_profile
        loaded = load_setup_profile(profile_dir)
        val = (((loaded or {}).get("configuration") or {}).get("delivery") or {}).get("max_dup_ratio")
        if isinstance(val, (int, float)) and not isinstance(val, bool) and 0 < float(val) <= 1.0:
            return float(val)
    except Exception:
        pass
    return None


def probe_video_geometry(video: Path) -> tuple[int, int, float]:
    """Return (width, height, fps) for the primary video stream."""
    out = subprocess.check_output(
        [
            "ffprobe", "-v", "error", "-select_streams", "v:0",
            "-show_entries", "stream=width,height,r_frame_rate",
            "-of", "json", str(video),
        ],
        text=True,
    )
    streams = json.loads(out).get("streams") or []
    if not streams:
        raise RuntimeError(f"no video stream in {video}")
    st = streams[0]
    w = int(st.get("width") or 0)
    h = int(st.get("height") or 0)
    raw_fps = str(st.get("r_frame_rate") or "30/1")
    if "/" in raw_fps:
        num, den = raw_fps.split("/", 1)
        fps = float(num) / max(1.0, float(den))
    else:
        fps = float(raw_fps or 30.0)
    return w, h, (fps if fps > 0 else 30.0)


def decode_roi_gray(video: Path, *, portrait: bool | None = None) -> tuple[Any, bool, float]:
    """Decode video into a downscaled float32 gray center-ROI array (T, H_roi, W_roi)."""
    import numpy as np

    vw, vh, fps = probe_video_geometry(video)
    is_portrait = (vh > vw) if portrait is None else bool(portrait)
    w, h = (90, 160) if is_portrait else (160, 90)
    proc = subprocess.run(
        [
            "ffmpeg", "-v", "error", "-i", str(video),
            "-vf", f"scale={w}:{h},format=gray",
            "-f", "rawvideo", "-pix_fmt", "gray", "-",
        ],
        capture_output=True,
    )
    if proc.returncode != 0 or not proc.stdout:
        raise RuntimeError(f"ffmpeg decode failed ({proc.returncode}) on {video}")
    raw = proc.stdout
    nf = len(raw) // (w * h)
    if nf < 4:
        raise RuntimeError(f"video too short ({nf} frames): {video}")
    arr = np.frombuffer(raw[: nf * w * h], dtype=np.uint8).reshape(nf, h, w).astype(np.float32)
    roi = arr[:, 24:118, :] if is_portrait else arr[:, 14:68, :]
    return roi, is_portrait, fps


def analyze_roi_segment(
    roi: Any,
    *,
    is_still_zoom: bool = False,
    dup_thresh: float = 0.10,
    max_interleaved_dup_ratio: float = 0.14,
    freeze_thresh: float = 0.020,
    tail_freeze_thresh: float = 0.020,
    fps: float = 30.0,
) -> dict[str, Any]:
    """Compute four-quadrant motion smoothness metrics and issue classifications on ROI frames (T, H, W)."""
    import numpy as np

    n = int(roi.shape[0])
    if n < 6:
        return {"frames": n, "issues": [], "skipped": "too_short", "interleaved_dup_ratio": 0.0, "dup10_ratio": 0.0}

    v = roi[1:] - roi[:-1]
    d1 = np.mean(np.abs(v), axis=(1, 2))
    mean_mad = float(np.mean(d1))
    med_mad = float(np.median(d1))
    p90 = float(np.percentile(d1, 90))
    cv = float(np.std(d1) / (mean_mad + 1e-6))
    dup10 = float(np.mean(d1 < dup_thresh))

    v1, v2 = v[:-1], v[1:]
    dot = np.sum(v1 * v2, axis=(1, 2))
    norm = np.sqrt(np.sum(v1 * v1, axis=(1, 2)) * np.sum(v2 * v2, axis=(1, 2))) + 1e-6
    cos = dot / norm
    cos_med = float(np.median(cos)) if len(cos) else 0.0

    # Second-derivative ratio ||d2F|| / ||d1F||: linear alpha blending (`mi_mode=blend`) drives d2F -> 0
    # between sparse source keyframes and spikes at keyframe boundaries (low p15, wide p85-p15 spread & high CV).
    d2 = np.mean(np.abs(v2 - v1), axis=(1, 2))
    d2_ratio = d2 / (0.5 * (d1[1:] + d1[:-1]) + 1e-6)
    r_p15 = float(np.percentile(d2_ratio, 15)) if len(d2_ratio) else 1.0
    r_p85 = float(np.percentile(d2_ratio, 85)) if len(d2_ratio) else 1.0
    r_spread = r_p85 - r_p15
    r_cv = float(np.std(d2_ratio) / (np.mean(d2_ratio) + 1e-6)) if len(d2_ratio) else 0.0

    max_freeze = 0
    cur = 0
    if p90 > 0.35:
        for x in d1:
            if x < freeze_thresh:
                cur += 1
                if cur > max_freeze:
                    max_freeze = cur
            else:
                cur = 0

    tail_freeze = 0
    if p90 > 0.35:
        for x in reversed(d1[-min(len(d1), 60):]):
            if x < tail_freeze_thresh:
                tail_freeze += 1
            else:
                break

    issues: list[dict[str, Any]] = []
    worst_moving_win_dup = 0.0
    eff_fps = max(1.0, float(fps))

    if is_still_zoom:
        # Sub-pixel float zoom maintains steady frame-to-frame motion (~0.5-0.9 * mean_mad);
        # integer-pixel FFmpeg zoompan produces periodic near-zero stair treads (< min(dup_thresh, 0.40 * mean_mad)).
        stair_tread_ratio = float(np.mean(d1 < min(dup_thresh, 0.40 * mean_mad)))
        if p90 >= 0.30 and stair_tread_ratio >= 0.08 and cv >= 0.65 and cos_med <= 0.25:
            issues.append({
                "code": "ZOOMPAN_STAIRCASE_JITTER",
                "detail": f"still zoom integer-pixel staircase jitter (cv={cv:.2f}, cos={cos_med:+.2f}, tread={stair_tread_ratio*100:.1f}%)",
            })
    elif p90 > 0.35:
        if tail_freeze >= 12:
            issues.append({
                "code": "TAIL_OR_MID_FREEZE",
                "detail": f"tail frozen for {tail_freeze} frames ({tail_freeze/eff_fps:.2f}s)",
            })
        elif max_freeze >= 15:
            issues.append({
                "code": "TAIL_OR_MID_FREEZE",
                "detail": f"mid-shot frozen for {max_freeze} consecutive frames ({max_freeze/eff_fps:.2f}s)",
            })

        m = len(d1)
        dup_steps = np.zeros(m, dtype=np.float32)
        for i in range(1, m - 1):
            if d1[i] < dup_thresh:
                req = max(0.30, 3.0 * float(d1[i]))
                prev_max = float(np.max(d1[max(0, i - 2) : i]))
                next_max = float(np.max(d1[i + 1 : min(m, i + 3)]))
                if prev_max >= req and next_max >= req:
                    dup_steps[i] = 1.0

        win_len = min(45, m)
        step = max(15, win_len // 2)
        for ws in range(0, max(1, m - win_len + 1), step):
            wseg = d1[ws : ws + win_len]
            if float(np.mean(wseg >= 0.30)) >= 0.25:
                wdup = float(np.mean(dup_steps[ws : ws + win_len]))
                if wdup > worst_moving_win_dup:
                    worst_moving_win_dup = wdup

        if mean_mad >= 0.25 and worst_moving_win_dup >= max_interleaved_dup_ratio:
            issues.append({
                "code": "HARD_DUP_STUTTER",
                "detail": (
                    f"periodic duplicate-frame stutter in moving window "
                    f"(interleaved_dup={worst_moving_win_dup*100:.1f}%, overall_dup10={dup10*100:.1f}%)"
                ),
            })
        elif mean_mad >= 0.8 and r_p15 <= 0.37 and r_spread >= 0.75 and r_cv >= 0.415:
            issues.append({
                "code": "BLEND_GHOST_JUDDER",
                "detail": f"alpha-blend ghosting judder (d2_p15={r_p15:.2f}, spread={r_spread:.2f}, cv={r_cv:.2f}, mean_mad={mean_mad:.2f})",
            })

    return {
        "frames": n,
        "mean_mad": round(mean_mad, 3),
        "med_mad": round(med_mad, 3),
        "p90": round(p90, 3),
        "cv": round(cv, 3),
        "cos_med": round(cos_med, 3),
        "d2_p15": round(r_p15, 3),
        "d2_spread": round(r_spread, 3),
        "d2_cv": round(r_cv, 3),
        "dup10_ratio": round(dup10, 4),
        "interleaved_dup_ratio": round(worst_moving_win_dup, 4),
        "dup10_pct": round(dup10 * 100.0, 1),
        "interleaved_dup_pct": round(worst_moving_win_dup * 100.0, 1),
        "max_freeze": max_freeze,
        "tail_freeze": tail_freeze,
        "is_still_zoom": is_still_zoom,
        "issues": issues,
    }


def _extract_segments_from_timeline(tl: dict[str, Any], default_fps: float) -> list[dict[str, Any]] | None:
    """Normalize production_plan.json, EDL v2, or timeline.json into [{shot_id, t0, t1, is_still, trim_margins}]."""
    # 1) sansheng-video/production-plan/v1
    plan_obj = tl.get("plan") if isinstance(tl.get("plan"), dict) else tl
    if plan_obj.get("schema") == "sansheng-video/production-plan/v1":
        clk = plan_obj.get("clock") or {}
        p_fps = float(clk.get("fps_num") or default_fps) / max(1.0, float(clk.get("fps_den") or 1.0))
        shots = plan_obj.get("shots") or []
        if not shots:
            return []
        segs = []
        for idx, s in enumerate(shots):
            if not isinstance(s, dict):
                continue
            rng = s.get("range")
            if not (isinstance(rng, list) and len(rng) == 2):
                continue
            kind = str(s.get("kind") or "").lower()
            mod = str(s.get("preferred_modality") or s.get("resolved_modality") or s.get("source") or "").lower()
            if kind in STATIC_KINDS or mod in {"code_animation", "explainer", "static_card"}:
                continue
            t0, t1 = float(rng[0]) / p_fps, float(rng[1]) / p_fps
            is_still = (kind == "still") or (mod in STILL_ZOOM_SOURCES) or bool(s.get("is_still_zoom"))
            segs.append({
                "shot_id": str(s.get("id") or s.get("shot_id") or f"shot_{idx+1}"),
                "source": mod or kind or "video",
                "t0": t0,
                "t1": t1,
                "is_still": is_still,
                "trim_margins": True,
            })
        return segs

    # 2) EDL JSON v2 (`video_track`)
    if isinstance(tl.get("video_track"), list):
        vtrack = tl.get("video_track") or []
        if not vtrack:
            return []
        segs = []
        cur_t = 0.0
        for idx, c in enumerate(vtrack):
            if not isinstance(c, dict):
                continue
            dur_s = float(c.get("duration") or 0.0)
            if dur_s <= 0 and c.get("out_point") is not None and c.get("in_point") is not None:
                dur_s = max(0.0, float(c["out_point"]) - float(c["in_point"]))
            t0 = float(c.get("timeline_start")) if c.get("timeline_start") is not None else cur_t
            t1 = t0 + dur_s
            cur_t = t1
            if dur_s <= 0:
                continue
            mod = str(c.get("modality") or c.get("kind") or c.get("source_type") or "video").lower()
            if mod in STATIC_KINDS:
                continue
            is_still = (mod in STILL_ZOOM_SOURCES) or bool(c.get("ken_burns")) or bool(c.get("is_still_zoom"))
            segs.append({
                "shot_id": str(c.get("id") or c.get("shot_id") or f"clip_{idx+1}"),
                "source": mod,
                "t0": t0,
                "t1": t1,
                "is_still": is_still,
                "trim_margins": True,
            })
        return segs

    # 3) Track B / series `timeline.json` (`shots` with `t0/t1` or `start/end`)
    if "shots" in tl and isinstance(tl.get("shots"), list):
        shots_in = tl.get("shots") or []
        if not shots_in:
            return []
        has_plate_kind = any(isinstance(s, dict) and s.get("kind") == "plate" for s in shots_in)
        end_t0 = next(
            (float(x.get("t0", x.get("start", 0.0))) for x in shots_in if isinstance(x, dict) and x.get("kind") == "end"),
            None,
        )
        segs = []
        for idx, s in enumerate(shots_in):
            if not isinstance(s, dict):
                continue
            kind = str(s.get("kind") or "").lower()
            if has_plate_kind and kind != "plate":
                continue
            if not has_plate_kind and kind in STATIC_KINDS:
                continue
            t0_raw = s.get("t0") if s.get("t0") is not None else s.get("start")
            t1_raw = s.get("t1") if s.get("t1") is not None else s.get("end")
            if t0_raw is None or t1_raw is None:
                continue
            t0, t1 = float(t0_raw), float(t1_raw)
            if t1 <= t0:
                continue
            src = str(s.get("source") or kind or "video")
            is_still = (src in STILL_ZOOM_SOURCES) or (kind == "still") or bool(s.get("still_asset")) or bool(s.get("is_still_zoom"))
            near_end = (end_t0 is not None and abs(t1 - end_t0) < 0.15)
            segs.append({
                "shot_id": str(s.get("shot_id") or s.get("id") or f"shot_{idx+1}"),
                "source": src,
                "t0": t0,
                "t1": t1,
                "is_still": is_still,
                "trim_margins": True,
                "tail_trim": 0.90 if near_end else 0.35,
            })
        return segs

    return None


def audit_video_motion(
    video: Path | str,
    timeline: Path | str | dict[str, Any] | None = None,
    *,
    portrait: bool | None = None,
    max_dup_ratio: float = 0.14,
    dup_thresh: float = 0.10,
    is_still_zoom: bool = False,
) -> dict[str, Any]:
    """Audit rendered MP4 motion smoothness across all timeline shots or full-duration sliding windows."""
    vp = Path(video)
    if not vp.is_file() or vp.stat().st_size == 0:
        return {
            "ok": False,
            "checked": False,
            "video": str(vp),
            "issue_count": 1,
            "issues": [{"shot_id": "*", "code": "MISSING_OR_EMPTY_VIDEO", "detail": f"missing or empty: {vp}"}],
            "shots": [],
        }

    try:
        import numpy as np  # noqa: F401
    except ImportError:
        return {
            "ok": True,
            "checked": False,
            "video": str(vp),
            "issue_count": 0,
            "issues": [],
            "shots": [],
            "skipped": "numpy_unavailable",
        }

    tl_dict: dict[str, Any] | None = None
    if timeline is not None:
        if isinstance(timeline, (str, Path)):
            tp = Path(timeline)
            if not tp.is_file():
                return {
                    "ok": False,
                    "checked": False,
                    "video": str(vp),
                    "issue_count": 1,
                    "issues": [{"shot_id": "*", "code": "MISSING_TIMELINE", "detail": f"missing timeline: {tp}"}],
                    "shots": [],
                }
            try:
                tl_dict = json.loads(tp.read_text(encoding="utf-8"))
            except ValueError as exc:
                return {
                    "ok": False,
                    "checked": False,
                    "video": str(vp),
                    "issue_count": 1,
                    "issues": [{"shot_id": "*", "code": "INVALID_TIMELINE", "detail": str(exc)}],
                    "shots": [],
                }
        elif isinstance(timeline, dict):
            tl_dict = timeline
        else:
            return {
                "ok": False,
                "checked": False,
                "video": str(vp),
                "issue_count": 1,
                "issues": [{"shot_id": "*", "code": "INVALID_TIMELINE", "detail": "timeline must be dict or Path"}],
                "shots": [],
            }

    try:
        roi, is_portrait, fps = decode_roi_gray(vp, portrait=portrait)
    except Exception as exc:
        return {
            "ok": False,
            "checked": False,
            "video": str(vp),
            "issue_count": 1,
            "issues": [{"shot_id": "*", "code": "DECODE_FAILED", "detail": str(exc)}],
            "shots": [],
        }

    n_frames = int(roi.shape[0])
    segs: list[dict[str, Any]] | None = None
    if tl_dict is not None:
        segs = _extract_segments_from_timeline(tl_dict, fps)
        if segs is not None and len(segs) == 0 and not (tl_dict.get("shots") or tl_dict.get("video_track") or (tl_dict.get("plan") or {}).get("shots")):
            return {
                "ok": False,
                "checked": False,
                "video": str(vp),
                "issue_count": 1,
                "issues": [{"shot_id": "*", "code": "EMPTY_TIMELINE", "detail": "timeline contains zero shots"}],
                "shots": [],
            }

    # Timeline-free fallback: cover 100% of the video with overlapping 3.0s windows (or single full span for <=4.5s clips).
    if segs is None:
        total_s = n_frames / fps
        if total_s <= 4.5:
            segs = [{"shot_id": "full", "source": "still" if is_still_zoom else "video", "t0": 0.0, "t1": total_s, "is_still": is_still_zoom, "trim_margins": False}]
        else:
            win_s = 3.0
            step_s = 2.0
            segs = []
            cur = 0.0
            idx = 1
            while cur < total_s - 0.5:
                end_t = min(total_s, cur + win_s)
                if end_t - cur >= 0.6:
                    segs.append({
                        "shot_id": f"win_{idx:03d}",
                        "source": "still" if is_still_zoom else "video",
                        "t0": round(cur, 3),
                        "t1": round(end_t, 3),
                        "is_still": is_still_zoom,
                        "trim_margins": False,
                    })
                    idx += 1
                if end_t >= total_s:
                    break
                cur += step_s

    all_issues: list[dict[str, Any]] = []
    shot_reports: list[dict[str, Any]] = []
    for seg in segs:
        t0, t1 = float(seg["t0"]), float(seg["t1"])
        if seg.get("trim_margins") and (t1 - t0) >= 1.4:
            head_trim = 0.45 if t0 >= 0.5 else min(0.45, 14.0 / fps)
            tail_trim = float(seg.get("tail_trim", 0.35))
            f0 = max(0, int(round((t0 + head_trim) * fps)))
            f1 = min(n_frames, int(round((t1 - tail_trim) * fps)))
        else:
            f0 = max(0, int(round(t0 * fps)))
            f1 = min(n_frames, int(round(t1 * fps)))
        if f1 - f0 < 6:
            continue
        res = analyze_roi_segment(
            roi[f0:f1],
            is_still_zoom=bool(seg.get("is_still") or is_still_zoom),
            dup_thresh=dup_thresh,
            max_interleaved_dup_ratio=max_dup_ratio,
            fps=fps,
        )
        rec = {"shot_id": seg["shot_id"], "source": seg["source"], "t0": round(t0, 2), "t1": round(t1, 2), **res}
        shot_reports.append(rec)
        for iss in res["issues"]:
            all_issues.append({"shot_id": seg["shot_id"], "source": seg["source"], "t0": round(t0, 2), "t1": round(t1, 2), **iss})

    return {
        "ok": len(all_issues) == 0,
        "checked": len(shot_reports) > 0,
        "video": str(vp),
        "layout": "9x16" if is_portrait else "16x9",
        "fps": round(fps, 3),
        "segments_checked": len(shot_reports),
        "issue_count": len(all_issues),
        "issues": all_issues,
        "shots": shot_reports,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video", type=Path, help="Rendered MP4 path to inspect")
    ap.add_argument("--timeline", type=Path, default=None, help="Optional timeline.json, production_plan.json, or EDL JSON v2")
    ap.add_argument("--profile-dir", default=None, help="Optional profile directory (auto-discovered when omitted)")
    ap.add_argument("--max-dup-ratio", type=float, default=None, help="Max interleaved duplicate-frame ratio in moving windows (default 0.14, or profile delivery.max_dup_ratio)")
    ap.add_argument("--strict-2pct", action="store_true", help="Enforce strict <=2%% duplicate-frame threshold (max_dup_ratio=0.02)")
    ap.add_argument("--dup-thresh", type=float, default=0.10, help="Frame-to-frame ROI gray MAD duplicate threshold (default 0.10)")
    ap.add_argument("--still-zoom", action="store_true", help="Treat timeline-free clip as a still-image zoom (check zoompan staircase jitter)")
    ap.add_argument("--fail-on-issues", action="store_true", help="Exit 1 when any motion smoothness defect is found")
    ap.add_argument("--json", action="store_true", help="Print full JSON report")
    args = ap.parse_args(argv)

    if args.strict_2pct:
        eff_max_dup = STRICT_2PCT_DUP_RATIO
    elif args.max_dup_ratio is not None:
        eff_max_dup = float(args.max_dup_ratio)
    else:
        prof_dup = _resolve_profile_dup_ratio(args.profile_dir)
        eff_max_dup = prof_dup if prof_dup is not None else 0.14

    res = audit_video_motion(
        args.video,
        timeline=args.timeline,
        max_dup_ratio=eff_max_dup,
        dup_thresh=args.dup_thresh,
        is_still_zoom=args.still_zoom,
    )
    if args.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        status = "PASS" if res["ok"] else "FAIL"
        print(f"[QA-MOTION {status}] {res['video']} ({res.get('segments_checked', 0)} segment(s), {res.get('issue_count', 0)} issue(s))")
        for iss in res.get("issues", []):
            print(f"  - {iss['shot_id']} [{iss['code']}]: {iss['detail']}")
    if not res.get("checked") and not res.get("skipped"):
        return 2
    if args.fail_on_issues and not res["ok"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
