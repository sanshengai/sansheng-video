#!/usr/bin/env python3
"""Contact-sheet VLM review gate, Double-Evidence exactness enforcer & real-photo Ken Burns generator."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
from typing import Any


def build_window_contact_sheet(
    video_path: Path,
    out_png: Path,
    *,
    in_s: float,
    out_s: float,
    tile_w: int = 384,
) -> Path:
    """Extract 5 evenly spaced frames (0/25/50/75/95%) across `[in_s, out_s]` into a 5x1 review strip."""
    video_path = Path(video_path).resolve()
    out_png = Path(out_png).resolve()
    out_png.parent.mkdir(parents=True, exist_ok=True)
    span = max(0.2, out_s - in_s)
    # Use fps sampling tuned to yield 5 frames across [in_s, out_s]
    sample_fps = 5.0 / span
    vf = f"fps={sample_fps:.4f},scale={tile_w}:-2,tile=5x1"
    cmd = [
        "ffmpeg", "-y", "-v", "error",
        "-ss", f"{max(0.0, in_s):.3f}",
        "-t", f"{span:.3f}",
        "-i", str(video_path),
        "-frames:v", "1",
        "-vf", vf,
        str(out_png),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    if proc.returncode != 0 or not out_png.is_file() or out_png.stat().st_size < 512:
        raise RuntimeError(f"Contact sheet generation failed: {proc.stderr[-300:]}")
    return out_png


def evaluate_visual_verdict(
    verdict: dict[str, Any] | None,
    *,
    truth_mode: str = "representative",
    allow_public_figure: bool = True,
) -> dict[str, Any]:
    """Deterministic Python gate over a structured VLM review JSON verdict.

    Enforces:
    - Empty/unparseable verdict -> REJECT (never default to pass).
    - Watermark / logo / burned text > 3% / bad reframe -> REJECT.
    - `truth_mode == "exact"` -> MUST satisfy Double-Evidence Rule (visual + metadata/caption/ocr),
      otherwise auto-downgrade to `representative` (never let VLM alone verify historical identity!).
    """
    if not isinstance(verdict, dict) or not verdict:
        return {"accepted": False, "effective_truth_mode": truth_mode, "reasons": ["empty_or_invalid_verdict"]}

    reasons: list[str] = []
    q = verdict.get("quality") if isinstance(verdict.get("quality"), dict) else {}
    if q.get("watermark") is True or verdict.get("visible_watermark") == "yes":
        reasons.append("visible_watermark")
    if float(q.get("burned_text_ratio") or 0.0) > 0.03 or verdict.get("embedded_caption") == "yes":
        reasons.append("burned_caption_pollution")
    if verdict.get("crop_safe") == "no" or verdict.get("reframe_ok") is False:
        reasons.append("reframe_unsafe")
    if verdict.get("temporal_coherence") == "no":
        reasons.append("temporal_cut_or_glitch")

    people = verdict.get("people") if isinstance(verdict.get("people"), dict) else {}
    if people.get("minor") is True:
        reasons.append("identifiable_minor_blocked")
    if people.get("identifiable_private") is True and not allow_public_figure:
        reasons.append("identifiable_private_person")

    sem_score = float(verdict.get("semantic_match", verdict.get("entity_match", 0.0)))
    era_score = float(verdict.get("era_match", 1.0))
    evidence = [str(e).lower() for e in (verdict.get("evidence") or [])]
    non_visual_ev = [e for e in evidence if e in ("caption", "ocr", "metadata", "archive_record", "official_press")]

    effective_tm = truth_mode
    if truth_mode == "exact":
        if sem_score < 0.80:
            reasons.append(f"exact_entity_match_low:{sem_score:.2f}")
        if era_score < 0.70:
            reasons.append(f"exact_era_match_low:{era_score:.2f}")
        if not non_visual_ev:
            # Double-Evidence Rule: VLM alone cannot verify exact historical identity
            effective_tm = "representative"
            reasons.append("exact_missing_second_independent_evidence")
    else:
        if sem_score < 0.60:
            reasons.append(f"semantic_match_low:{sem_score:.2f}")

    accepted = len(reasons) == 0
    return {
        "accepted": accepted,
        "effective_truth_mode": effective_tm,
        "score": round(sem_score, 3),
        "independent_evidence": non_visual_ev,
        "reasons": reasons,
    }


def render_photo_ken_burns(
    image_path: Path,
    out_mp4: Path,
    *,
    duration_s: float,
    width: int = 1920,
    height: int = 1080,
    fps: int = 30,
    zoom_end: float = 1.08,
) -> Path:
    """Turn a verified real historical/archival photograph into a smooth subtle slow-push CFR clip."""
    image_path = Path(image_path).resolve()
    out_mp4 = Path(out_mp4).resolve()
    if not image_path.is_file():
        raise FileNotFoundError(f"Historical photo not found: {image_path}")
    if duration_s <= 0.2:
        raise ValueError("duration_s must be > 0.2")
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    n_frames = max(2, int(round(duration_s * fps)))
    zoom_step = (zoom_end - 1.0) / max(1, n_frames - 1)
    # Pre-scale generously so zoompan has crisp pixels and never jitters
    vf = (
        f"scale={width * 2}:{height * 2}:force_original_aspect_ratio=increase,"
        f"crop={width * 2}:{height * 2},"
        f"zoompan=z='min({zoom_end:.3f},1+{zoom_step:.6f}*on)':"
        f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
        f"d={n_frames}:s={width}x{height}:fps={fps},"
        "format=yuv420p,setsar=1"
    )
    cmd = [
        "ffmpeg", "-y", "-v", "error",
        "-loop", "1", "-i", str(image_path),
        "-vf", vf, "-t", f"{duration_s:.3f}",
        "-c:v", "libx264", "-preset", "medium", "-crf", "19",
        "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709", "-color_range", "tv",
        "-g", str(fps), "-an", "-movflags", "+faststart",
        str(out_mp4),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if proc.returncode != 0 or not out_mp4.is_file():
        raise RuntimeError(f"Ken Burns render failed: {proc.stderr[-300:]}")
    return out_mp4


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_sh = sub.add_parser("contact-sheet", help="Render 5-frame verification contact sheet")
    p_sh.add_argument("video", type=Path)
    p_sh.add_argument("--in-s", type=float, required=True)
    p_sh.add_argument("--out-s", type=float, required=True)
    p_sh.add_argument("--out", type=Path, required=True)

    p_kb = sub.add_parser("ken-burns", help="Render subtle slow-push clip from real historical photo")
    p_kb.add_argument("image", type=Path)
    p_kb.add_argument("--out", type=Path, required=True)
    p_kb.add_argument("--duration", type=float, required=True)
    p_kb.add_argument("--width", type=int, default=1920)
    p_kb.add_argument("--height", type=int, default=1080)
    p_kb.add_argument("--fps", type=int, default=30)

    args = ap.parse_args(argv)
    if args.cmd == "contact-sheet":
        p = build_window_contact_sheet(args.video, args.out, in_s=args.in_s, out_s=args.out_s)
        print(json.dumps({"ok": True, "contact_sheet": str(p)}, ensure_ascii=False))
        return 0
    p = render_photo_ken_burns(args.image, args.out, duration_s=args.duration, width=args.width, height=args.height, fps=args.fps)
    print(json.dumps({"ok": True, "video": str(p)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
