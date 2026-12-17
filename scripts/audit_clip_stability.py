#!/usr/bin/env python3
"""Pre-review stability & trim-window analyzer for generated video clips (I2V / T2V).

Evaluates scene-cut timestamps, sampled luminance trajectory (lums), and frame-to-frame
mean absolute error (maes) against a required edit duration:
1. Early mathematical scene-cut rejection (`AUTO_REJECT_CUT`) when no contiguous cut-free
   sub-window within `[0, cap_s]` satisfies `min_duration_s`.
2. Exposure collapse / flicker detection (`EXPOSURE_DRIFT`) when luminance drifts beyond
   `max_lum_drift` inside the candidate window.
3. Early-settle trim rescue (`EARLY_SETTLE`) when frame 0..settle_s has an initial I2V
   keyframe settle jump while `[settle_s, cap_s]` remains steady and long enough.
"""
from __future__ import annotations

import argparse
import json
import math
import re
import subprocess
import sys
from pathlib import Path

GRID_STEP = 0.25


def snap_up(val: float, step: float = GRID_STEP) -> float:
    return round(math.ceil((val - 1e-9) / step) * step, 4)


def snap_down(val: float, step: float = GRID_STEP) -> float:
    return round(math.floor((val + 1e-9) / step) * step, 4)


def longest_cut_free_window(
    cuts_s: list[float],
    *,
    cap_s: float = 9.0,
    margin_s: float = 0.25,
) -> tuple[float, float, float]:
    """Return (start_s, end_s, duration_s) of the longest cut-free window aligned to 0.25s grid."""
    if cap_s <= 0:
        return (0.0, 0.0, 0.0)
    interior = sorted(c for c in (cuts_s or []) if 0.0 < c < cap_s)
    boundaries = [0.0, *interior, cap_s]
    best = (0.0, 0.0, 0.0)
    for idx in range(len(boundaries) - 1):
        raw_s = boundaries[idx] + (margin_s if idx > 0 else 0.0)
        raw_e = boundaries[idx + 1] - (margin_s if idx + 1 < len(boundaries) - 1 else 0.0)
        s = snap_up(max(0.0, raw_s))
        e = snap_down(min(cap_s, raw_e))
        dur = round(max(0.0, e - s), 4)
        if dur > best[2]:
            best = (s, e, dur)
    return best


def probe_video_duration(video_path: Path) -> float | None:
    """Return actual media duration in seconds via ffprobe, or None if unavailable."""
    try:
        proc = subprocess.run(
            [
                "ffprobe", "-v", "error",
                "-show_entries", "format=duration",
                "-of", "default=noprint_wrappers=1:nokey=1",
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
        val = float((proc.stdout or "").strip())
    except ValueError:
        return None
    return val if math.isfinite(val) and val > 0 else None


DEFAULT_KEYFRAME_EXPOSURE = {
    "mean_min": 0.34,
    "p95_min": 0.70,
    "dark_frac_max": 0.35,
    "clip_frac_max": 0.12,
    "lowkey_p95_min": 0.52,
}


def exposure_stats(image_path: Path, *, size: tuple[int, int] = (160, 90)) -> dict:
    """Compute normalized [0..1] grayscale exposure statistics for a keyframe PNG/JPG/WebP."""
    from PIL import Image
    import numpy as np

    im = Image.open(image_path).convert("RGB").resize(size)
    arr = np.asarray(im, dtype=np.float32) / 255.0
    lum = 0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]
    return {
        "mean": round(float(lum.mean()), 4),
        "p05": round(float(np.percentile(lum, 5)), 4),
        "p50": round(float(np.percentile(lum, 50)), 4),
        "p95": round(float(np.percentile(lum, 95)), 4),
        "dark_frac": round(float((lum < 0.18).mean()), 4),
        "clip_frac": round(float((lum > 0.98).mean()), 4),
    }


def judge_exposure(
    stats: dict,
    *,
    intent: str = "bright",
    thresholds: dict | None = None,
) -> dict:
    """Classify keyframe exposure as OK | UNDEREXPOSED | MUDDY | CLIPPED | LOWKEY_NO_KEY."""
    if not isinstance(stats, dict) or not stats:
        return {"status": "UNMEASURED", "ok": False, "why": ["empty exposure stats"]}
    th = {**DEFAULT_KEYFRAME_EXPOSURE, **(thresholds or {})}
    why: list[str] = []
    if str(intent).lower() in ("low-key", "low_key", "dark"):
        if float(stats.get("p95", 0.0)) < th["lowkey_p95_min"]:
            return {
                "status": "LOWKEY_NO_KEY",
                "ok": False,
                "why": [f"p95={stats.get('p95')} < {th['lowkey_p95_min']} (no readable illuminated subject key light)"],
            }
        return {"status": "OK", "ok": True, "why": []}

    mean_v = float(stats.get("mean", 0.0))
    p95_v = float(stats.get("p95", 0.0))
    dark_f = float(stats.get("dark_frac", 0.0))
    clip_f = float(stats.get("clip_frac", 0.0))
    if mean_v < th["mean_min"] or dark_f > th["dark_frac_max"]:
        if mean_v < th["mean_min"]:
            why.append(f"mean={mean_v:.3f} < {th['mean_min']}")
        if dark_f > th["dark_frac_max"]:
            why.append(f"dark_frac={dark_f:.3f} > {th['dark_frac_max']}")
        return {"status": "UNDEREXPOSED", "ok": False, "why": why}
    if p95_v < th["p95_min"]:
        return {"status": "MUDDY", "ok": False, "why": [f"p95={p95_v:.3f} < {th['p95_min']} (flat/grey highlights)"]}
    if clip_f > th["clip_frac_max"]:
        return {"status": "CLIPPED", "ok": False, "why": [f"clip_frac={clip_f:.3f} > {th['clip_frac_max']} (blown highlights)"]}
    return {"status": "OK", "ok": True, "why": []}


def detect_scene_cuts(video_path: Path, threshold: float = 0.32) -> list[float]:
    """Detect spontaneous mid-clip scene cuts via FFmpeg scene-score filter (for 10-15s open-weights clips)."""
    if not video_path.is_file():
        return []
    proc = subprocess.run(
        [
            "ffmpeg", "-v", "info", "-i", str(video_path),
            "-vf", f"select='gt(scene,{float(threshold):.2f})',showinfo",
            "-f", "null", "-",
        ],
        capture_output=True,
        text=True,
        timeout=45,
    )
    cuts: list[float] = []
    for ln in (proc.stderr or "").splitlines():
        if "pts_time:" not in ln:
            continue
        m = re.search(r"pts_time:\s*([0-9]+(?:\.[0-9]+)?)", ln)
        if m:
            t = round(float(m.group(1)), 3)
            if t > 0.25:
                cuts.append(t)
    return sorted(set(cuts))


def analyze_clip_metrics(
    *,
    lums: list[float],
    maes: list[float],
    cuts_s: list[float] | None = None,
    sample_times_s: list[float] | None = None,
    min_duration_s: float = 5.0,
    cap_s: float | str | None = "auto",
    actual_duration_s: float | None = None,
    family: str = "",
    max_lum_drift: float = 4.0,
    locked_still: bool = False,
    min_median_luma: float = 0.0,
) -> dict:
    """Classify clip usability and recommend a 0.25s-aligned trim window.

    `cap_s="auto"` (default) preserves backward-compatible 9.0s cap for legacy/Muse/Flow clips
    (protecting against 9-10s tail collapse) while following full `actual_duration_s` for
    `openweights*` 10-15s clips. Passing `cap_s=0` explicitly follows full `actual_duration_s`.
    """
    is_openweights = str(family or "").strip().lower().startswith("openweights")
    if cap_s is None or (isinstance(cap_s, str) and cap_s.strip().lower() == "auto"):
        if is_openweights and actual_duration_s is not None:
            effective_cap = max(0.0, float(actual_duration_s))
        elif actual_duration_s is not None:
            effective_cap = max(0.0, min(9.0, float(actual_duration_s)))
        else:
            effective_cap = 9.0
    else:
        cap_val = float(cap_s)
        if cap_val > 0:
            effective_cap = max(0.0, min(cap_val, float(actual_duration_s))) if actual_duration_s is not None else cap_val
        elif actual_duration_s is not None:
            effective_cap = max(0.0, float(actual_duration_s))
        else:
            effective_cap = 9.0
    cuts = sorted(float(c) for c in (cuts_s or []) if float(c) > 0)
    win_s, win_e, win_dur = longest_cut_free_window(cuts, cap_s=effective_cap)
    if win_dur + 1e-6 < min_duration_s:
        return {
            "status": "AUTO_REJECT_CUT",
            "usable": False,
            "recommended_start": None,
            "recommended_end": None,
            "usable_duration": win_dur,
            "reason": (
                f"Longest cut-free window {win_dur:.2f}s ({win_s:.2f}s--{win_e:.2f}s) "
                f"is shorter than required {min_duration_s:.2f}s (cuts={cuts}, cap={effective_cap:.2f}s)."
            ),
        }

    if not lums:
        return {
            "status": "UNMEASURED",
            "usable": False,
            "needs_review": True,
            "recommended_start": None,
            "recommended_end": None,
            "usable_duration": 0.0,
            "reason": "Cut check passed, but no luminance samples were measured; manual review or re-probe required.",
        }

    n = len(lums)
    if sample_times_s and len(sample_times_s) == n:
        times = [float(t) for t in sample_times_s]
    else:
        span = effective_cap if actual_duration_s is not None else max(effective_cap, 10.0)
        times = [round(i * span / max(1, n - 1), 3) for i in range(n)]

    def _window_drift(t_start: float, t_end: float) -> tuple[float, float]:
        sub_lums = [lums[i] for i, t in enumerate(times) if t_start - 0.05 <= t <= t_end + 0.05]
        sub_maes = [maes[i] for i, t in enumerate(times) if i < len(maes) and t_start - 0.05 <= t <= t_end + 0.05]
        if len(sub_lums) < 2:
            return 0.0, 0.0
        lum_range = max(sub_lums) - min(sub_lums)
        mae_spread = max(sub_maes[1:], default=0.0) - min(sub_maes[1:], default=0.0) if len(sub_maes) > 2 else 0.0
        return round(lum_range, 3), round(mae_spread, 3)

    full_drift, _ = _window_drift(win_s, win_e)
    if full_drift <= max_lum_drift:
        # Check if frame 0 had a minor initial keyframe settle jump on a locked still
        if locked_still and len(maes) >= 3 and maes[1] >= 1.5:
            tail_maes = maes[1:]
            if max(tail_maes) - min(tail_maes) <= 0.8:
                settle_start = max(win_s, snap_up(max(1.5, times[1] if len(times) > 1 else 1.5)))
                if win_e - settle_start + 1e-6 >= min_duration_s:
                    return {
                        "status": "EARLY_SETTLE_RESCUE",
                        "usable": True,
                        "recommended_start": settle_start,
                        "recommended_end": win_e,
                        "usable_duration": round(win_e - settle_start, 4),
                        "reason": (
                            f"Initial keyframe settle at 0--{settle_start:.2f}s (mae={maes[1]:.2f}); "
                            f"locked rock-steady across {settle_start:.2f}--{win_e:.2f}s."
                        ),
                    }
        res = {
            "status": "PASS",
            "usable": True,
            "recommended_start": win_s,
            "recommended_end": win_e,
            "usable_duration": win_dur,
            "reason": f"Luminance drift {full_drift:.2f} <= {max_lum_drift:.2f} across {win_s:.2f}--{win_e:.2f}s.",
        }
        if min_median_luma > 0 and lums:
            sorted_l = sorted(lums)
            med = sorted_l[len(sorted_l) // 2]
            res["median_luma"] = round(med, 2)
            if med < min_median_luma:
                res["status"] = "UNDEREXPOSED_CLIP"
                res["usable"] = False
                res["reason"] = f"Median clip luminance {med:.2f} is below required min_median_luma {min_median_luma:.2f}."
        return res

    # Try rescuing by trimming initial settle (1.5s / 3.0s) or tail dip (dynamic -1.5s for long clips, plus 8.0s legacy cap)
    tail_e = round(max(win_s, win_e - 1.5), 4) if win_e > 9.5 else min(win_e, 8.0)
    candidates = [
        (max(win_s, 1.5), win_e, "EARLY_SETTLE_RESCUE"),
        (max(win_s, 3.0), win_e, "EARLY_SETTLE_RESCUE"),
        (win_s, tail_e, "TAIL_TRIM_RESCUE"),
        (max(win_s, 1.5), tail_e, "WINDOW_TRIM_RESCUE"),
    ]
    if tail_e > 8.0:
        candidates.append((win_s, min(win_e, 8.0), "TAIL_TRIM_RESCUE"))
        candidates.append((max(win_s, 1.5), min(win_e, 8.0), "WINDOW_TRIM_RESCUE"))
    for cand_s, cand_e, tag in candidates:
        cand_s = snap_up(cand_s)
        cand_e = snap_down(cand_e)
        dur = round(cand_e - cand_s, 4)
        if dur + 1e-6 < min_duration_s:
            continue
        drift, _ = _window_drift(cand_s, cand_e)
        if drift <= max_lum_drift:
            return {
                "status": tag,
                "usable": True,
                "recommended_start": cand_s,
                "recommended_end": cand_e,
                "usable_duration": dur,
                "reason": (
                    f"Full-clip drift was {full_drift:.2f}, but sub-window "
                    f"{cand_s:.2f}--{cand_e:.2f}s ({dur:.2f}s) holds drift {drift:.2f} <= {max_lum_drift:.2f}."
                ),
            }

    return {
        "status": "EXPOSURE_DRIFT",
        "usable": False,
        "recommended_start": None,
        "recommended_end": None,
        "usable_duration": 0.0,
        "reason": f"Luminance drift {full_drift:.2f} exceeds {max_lum_drift:.2f} with no steady sub-window >= {min_duration_s:.2f}s.",
    }


def sample_video_metrics(
    video_path: Path,
    sample_times_s: list[float] | None = None,
    *,
    duration_s: float | None = None,
) -> tuple[list[float], list[float], list[float]]:
    """Sample grayscale luminance mean and MAE vs first sample using ffmpeg + Pillow/numpy."""
    from PIL import Image
    import numpy as np

    if sample_times_s:
        times = sample_times_s
    elif duration_s is not None and duration_s > 0:
        end_t = max(0.0, duration_s - 0.1)
        steps = max(6, min(12, int(round(end_t / 1.5))))
        times = [round(i * end_t / steps, 3) for i in range(steps + 1)]
    else:
        times = [0.0, 1.5, 3.0, 4.5, 6.0, 7.5, 9.0]
    lums: list[float] = []
    maes: list[float] = []
    ref_arr = None
    actual_times: list[float] = []
    for t in times:
        proc = subprocess.run(
            [
                "ffmpeg", "-v", "error", "-ss", f"{t:.3f}", "-i", str(video_path),
                "-frames:v", "1", "-vf", "scale=320:-1", "-f", "image2pipe", "-vcodec", "png", "-",
            ],
            capture_output=True,
            timeout=20,
        )
        if proc.returncode != 0 or not proc.stdout:
            continue
        import io
        im = Image.open(io.BytesIO(proc.stdout)).convert("RGB")
        arr = np.asarray(im, dtype=np.float32)
        lum = float((0.299 * arr[:, :, 0] + 0.587 * arr[:, :, 1] + 0.114 * arr[:, :, 2]).mean())
        if ref_arr is None:
            ref_arr = arr
            mae = 0.0
        else:
            mae = float(np.abs(arr - ref_arr).mean())
        lums.append(round(lum, 2))
        maes.append(round(mae, 2))
        actual_times.append(t)
    return lums, maes, actual_times


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Audit generated clip stability, keyframe exposure, and trim windows.")
    ap.add_argument("input", type=Path, help="Video file (.mp4), keyframe image (--keyframe), or JSON metrics file")
    ap.add_argument("--keyframe", action="store_true", help="Audit a still keyframe image for exposure stats.")
    ap.add_argument("--intent", default="bright", choices=["bright", "low_key"], help="Expected exposure intent for --keyframe.")
    ap.add_argument("--min-duration", type=float, default=5.0, help="Required usable duration in seconds.")
    ap.add_argument("--cap", default="auto", help="Hard end-time cap: 'auto' (9.0s default; full duration for openweights* family), 0 (full duration), or explicit seconds.")
    ap.add_argument("--family", default="", help="Optional model family (e.g. openweights-h3, muse, flow-omni).")
    ap.add_argument("--detect-cuts", action="store_true", help="Run FFmpeg scene-cut detection on input video (auto-enabled for openweights* family).")
    ap.add_argument("--max-lum-drift", type=float, default=4.0, help="Max allowed luminance range within usable window.")
    ap.add_argument("--min-median-luma", type=float, default=0.0, help="Optional [0..255] median luminance floor for bright clips.")
    ap.add_argument("--locked-still", action="store_true", help="Enable strict initial-settle trim rescue for locked stills.")
    ap.add_argument("--json", action="store_true", dest="as_json")
    args = ap.parse_args(argv)

    if not args.input.is_file():
        print(f"Input not found: {args.input}", file=sys.stderr)
        return 2

    if args.keyframe:
        stats = exposure_stats(args.input)
        verdict = judge_exposure(stats, intent=args.intent)
        payload = {"file": str(args.input), "intent": args.intent, "stats": stats, **verdict}
        if args.as_json:
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print(f"{verdict['status']}: mean={stats['mean']:.3f} p95={stats['p95']:.3f} dark={stats['dark_frac']:.3f} clip={stats['clip_frac']:.3f}")
        return 0 if verdict["ok"] else 1

    actual_duration_s: float | None = None
    if args.input.suffix.lower() == ".json":
        data = json.loads(args.input.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            print("Metrics JSON must be an object.", file=sys.stderr)
            return 2
        lums = [float(x) for x in (data.get("lums") or [])]
        maes = [float(x) for x in (data.get("maes") or [])]
        cuts = [float(x) for x in (data.get("cuts_s") or data.get("scene_changes_seconds") or [])]
        times = data.get("sample_times_s")
        raw_dur = data.get("duration_s")
        if raw_dur is not None:
            actual_duration_s = float(raw_dur)
    else:
        actual_duration_s = probe_video_duration(args.input)
        lums, maes, times = sample_video_metrics(args.input, duration_s=actual_duration_s)
        want_cuts = bool(args.detect_cuts) or str(args.family or "").strip().lower().startswith("openweights")
        cuts = detect_scene_cuts(args.input) if want_cuts else []

    res = analyze_clip_metrics(
        lums=lums,
        maes=maes,
        cuts_s=cuts,
        sample_times_s=times,
        min_duration_s=args.min_duration,
        cap_s=args.cap,
        actual_duration_s=actual_duration_s,
        family=args.family,
        max_lum_drift=args.max_lum_drift,
        locked_still=args.locked_still,
        min_median_luma=args.min_median_luma,
    )
    if actual_duration_s is not None:
        res["actual_duration"] = round(actual_duration_s, 4)
    res["lums"] = lums
    res["maes"] = maes
    if args.as_json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(f"[{res['status']}] usable={res['usable']} window={res['recommended_start']}..{res['recommended_end']}s ({res['usable_duration']}s) -- {res['reason']}")
    return 0 if res["usable"] else 1


if __name__ == "__main__":
    sys.exit(main())
