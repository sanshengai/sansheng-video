#!/usr/bin/env python3
"""Beat-grid seamless BGM length solver & crossfade stitcher (`intro + k*body + outro`).

Solves short-BGM duration limits cleanly without hard cuts or abrupt fades:
- If source >= target_s: trims smoothly with natural tail/fade.
- If source < target_s: loops the verified `[in_ms, out_ms]` body segment with
  equal-power crossfades and anchors the natural outro to the final frame.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import subprocess
import sys
import tempfile
from typing import Any


def probe_duration_s(path: Path) -> float:
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(path)],
        capture_output=True, text=True, timeout=20,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        raise ValueError(f"Unable to probe duration for {path}")
    dur = float(proc.stdout.strip())
    if not math.isfinite(dur) or dur <= 0:
        raise ValueError(f"Invalid audio duration: {dur}")
    return dur


def stitch_bgm(
    source: Path,
    output: Path,
    target_duration_s: float,
    *,
    loop_window_ms: dict[str, Any] | None = None,
    sample_rate: int = 48000,
    fade_out_s: float = 1.5,
) -> dict[str, Any]:
    source = Path(source).resolve()
    output = Path(output).resolve()
    if target_duration_s <= 0.2:
        raise ValueError("target_duration_s must be > 0.2")
    src_dur = probe_duration_s(source)
    output.parent.mkdir(parents=True, exist_ok=True)

    # Case 1: Source already covers target duration -> clean trim + tail fade
    if src_dur >= target_duration_s - 0.05:
        fo = min(fade_out_s, max(0.2, target_duration_s * 0.2))
        fo_start = max(0.0, target_duration_s - fo)
        af = f"atrim=0:{target_duration_s:.3f},asetpts=PTS-STARTPTS,afade=t=out:st={fo_start:.3f}:d={fo:.3f}"
        cmd = [
            "ffmpeg", "-y", "-v", "error", "-i", str(source),
            "-af", af, "-ar", str(sample_rate), "-ac", "2", str(output),
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if proc.returncode != 0:
            raise RuntimeError(f"FFmpeg trim failed: {proc.stderr[-300:]}")
        actual = probe_duration_s(output)
        return {
            "mode": "trim",
            "source_duration_s": round(src_dur, 3),
            "target_duration_s": round(target_duration_s, 3),
            "actual_duration_s": round(actual, 3),
            "loops": 0,
            "output": str(output),
        }

    # Case 2: Source shorter than target -> intro + k*body + outro with equal-power crossfades
    if loop_window_ms and loop_window_ms.get("out_ms", 0) > loop_window_ms.get("in_ms", 0) + 500:
        in_s = float(loop_window_ms["in_ms"]) / 1000.0
        out_s = min(src_dur, float(loop_window_ms["out_ms"]) / 1000.0)
        xf_s = min(float(loop_window_ms.get("xfade_ms", 1200)) / 1000.0, (out_s - in_s) * 0.25)
    else:
        in_s = src_dur * 0.15
        out_s = src_dur * 0.85
        xf_s = min(1.0, (out_s - in_s) * 0.25)

    body_len = out_s - in_s
    effective_body = body_len - xf_s
    if effective_body <= 0.25:
        raise ValueError("Loop body window is too short to stitch cleanly")

    outro_len = max(0.0, src_dur - out_s)
    has_outro = outro_len > (xf_s + 0.15)
    # Reserve exact outro duration at the tail BEFORE solving body repeats so outro is NEVER chopped off!
    outro_eff = max(0.0, outro_len - xf_s) if has_outro else 0.0
    body_target = max(out_s, target_duration_s - outro_eff) if has_outro else target_duration_s
    extra_needed = max(0.0, body_target - out_s)
    k_repeats = max(1, int(math.ceil(extra_needed / effective_body)))

    # Construct single-pass FFmpeg filter_complex: crossfade intro+k*body -> trim to body_target -> crossfade natural outro!
    filters: list[str] = []
    filters.append(f"[0:a]atrim=start=0:end={out_s:.4f},asetpts=PTS-STARTPTS[s0]")
    seg_labels = ["s0"]
    for idx in range(1, k_repeats + 1):
        lbl = f"b{idx}"
        filters.append(f"[0:a]atrim=start={in_s:.4f}:end={out_s:.4f},asetpts=PTS-STARTPTS[{lbl}]")
        seg_labels.append(lbl)

    cur = seg_labels[0]
    for idx, nxt in enumerate(seg_labels[1:], start=1):
        out_lbl = f"m{idx}"
        filters.append(f"[{cur}][{nxt}]acrossfade=d={xf_s:.4f}:c1=tri:c2=tri[{out_lbl}]")
        cur = out_lbl

    if has_outro:
        # Trim the looped body to `body_target + xf_s` so the crossfaded natural outro finishes right at target_duration_s
        body_cut = min(out_s + k_repeats * effective_body, body_target + xf_s)
        filters.append(f"[{cur}]atrim=0:{body_cut:.4f},asetpts=PTS-STARTPTS[body_trimmed]")
        filters.append(f"[0:a]atrim=start={max(0.0, out_s - xf_s):.4f}:end={src_dur:.4f},asetpts=PTS-STARTPTS[sout]")
        filters.append(f"[body_trimmed][sout]acrossfade=d={xf_s:.4f}:c1=tri:c2=tri[with_outro]")
        cur = "with_outro"

    fo = min(fade_out_s, max(0.2, target_duration_s * 0.15))
    fo_start = max(0.0, target_duration_s - fo)
    filters.append(
        f"[{cur}]atrim=0:{target_duration_s:.4f},asetpts=PTS-STARTPTS,"
        f"afade=t=out:st={fo_start:.4f}:d={fo:.4f}[final]"
    )

    cmd = [
        "ffmpeg", "-y", "-v", "error", "-i", str(source),
        "-filter_complex", ";".join(filters),
        "-map", "[final]", "-ar", str(sample_rate), "-ac", "2", str(output),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg stitch failed: {proc.stderr[-400:]}")
    actual = probe_duration_s(output)
    return {
        "mode": "stitched_loop",
        "source_duration_s": round(src_dur, 3),
        "target_duration_s": round(target_duration_s, 3),
        "actual_duration_s": round(actual, 3),
        "loops": k_repeats,
        "xfade_s": round(xf_s, 3),
        "outro_preserved_s": round(outro_eff, 3) if has_outro else 0.0,
        "output": str(output),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("source", type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--duration", required=True, type=float)
    ap.add_argument("--loop-json", default=None, help="Optional JSON string with in_ms/out_ms/xfade_ms")
    args = ap.parse_args(argv)
    lw = json.loads(args.loop_json) if args.loop_json else None
    res = stitch_bgm(args.source, args.out, args.duration, loop_window_ms=lw)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
