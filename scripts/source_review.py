#!/usr/bin/env python3
"""Contact-sheet VLM review gate, Double-Evidence exactness enforcer, montage builder & Ken Burns renderer.

Post-audit v2 guarantees:
- `evaluate_visual_verdict()` REQUIRES explicit visual evidence (`"visual"` in evidence) PLUS
  independent non-visual corroboration (`caption`/`ocr`/`metadata`/`archive_record`/`official_press`)
  AND explicit `era_match >= 0.70` (missing `era_match` defaults to `0.0` for `exact`, NEVER `1.0`!).
- `classify_confidence_band()` maps verdicts to `green` / `yellow` / `red` for zero-friction
  exception-only human review.
- `build_review_montage()` stitches candidate 5-frame strips + shot/source metadata into one single
  labeled review PNG for 1-call multimodal Agent inspection or 30s author yellow-zone sign-off.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys
from typing import Any

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)
import export_web_delivery as delivery  # noqa: E402

NON_VISUAL_EVIDENCE = ("caption", "ocr", "metadata", "archive_record", "official_press")
VISUAL_EVIDENCE = ("visual", "vlm_visual", "human_visual", "contact_sheet")


def build_window_contact_sheet(
    video_path: Path,
    out_png: Path,
    *,
    in_s: float,
    out_s: float,
    tile_w: int = 384,
) -> Path:
    """Extract 5 evenly spaced frames across `[in_s, out_s]` into a 5x1 review strip."""
    video_path = Path(video_path).resolve()
    out_png = Path(out_png).resolve()
    out_png.parent.mkdir(parents=True, exist_ok=True)
    span = max(0.2, out_s - in_s)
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
    require_contact_sheet: bool = False,
    contact_sheet_path: str | Path | None = None,
) -> dict[str, Any]:
    """Deterministic Python gate over a structured VLM/multimodal review JSON verdict.

    Enforces:
    - Empty/unparseable verdict -> REJECT (never default to pass).
    - Missing contact sheet when required -> REJECT.
    - Watermark / logo / burned text > 3% / bad reframe / temporal cut -> REJECT.
    - `truth_mode == "exact"` -> MUST satisfy BOTH explicit visual inspection (`visual` evidence +
      `semantic_match >= 0.80` + explicit `era_match >= 0.70`) AND independent non-visual evidence
      (`caption`/`ocr`/`metadata`/`archive_record`/`official_press`). Metadata alone CANNOT pass `exact`!
    """
    if not isinstance(verdict, dict) or not verdict:
        return {
            "accepted": False,
            "band": "red",
            "effective_truth_mode": truth_mode,
            "score": 0.0,
            "independent_evidence": [],
            "reasons": ["empty_or_invalid_verdict"],
        }

    reasons: list[str] = []
    if require_contact_sheet:
        if not contact_sheet_path or not Path(contact_sheet_path).is_file():
            reasons.append("missing_contact_sheet")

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
    evidence = [str(e).strip().lower() for e in (verdict.get("evidence") or []) if str(e).strip()]
    visual_ev = [e for e in evidence if e in VISUAL_EVIDENCE]
    non_visual_ev = [e for e in evidence if e in NON_VISUAL_EVIDENCE]

    # CRITICAL post-audit fix: missing `era_match` defaults to 0.0 for `exact` (NEVER 1.0!)
    has_era_score = "era_match" in verdict and verdict["era_match"] is not None
    era_score = float(verdict["era_match"]) if has_era_score else (0.0 if truth_mode == "exact" else 1.0)

    effective_tm = truth_mode
    if truth_mode == "exact":
        if not visual_ev:
            reasons.append("exact_missing_visual_evidence")
        if sem_score < 0.80:
            reasons.append(f"exact_entity_match_low:{sem_score:.2f}")
        if not has_era_score or era_score < 0.70:
            reasons.append(f"exact_era_match_low:{era_score:.2f}")
        if not non_visual_ev:
            effective_tm = "representative"
            reasons.append("exact_missing_second_independent_evidence")
    else:
        if not visual_ev and not verdict.get("visual_verified"):
            reasons.append("missing_visual_evidence")
        if sem_score < 0.60:
            reasons.append(f"semantic_match_low:{sem_score:.2f}")

    accepted = len(reasons) == 0
    hard_red_codes = ("visible_watermark", "burned_caption_pollution", "identifiable_minor_blocked", "missing_contact_sheet")
    if any(r in hard_red_codes for r in reasons) or sem_score < 0.55:
        band = "red"
    elif accepted and sem_score >= 0.82:
        band = "green"
    elif accepted:
        band = "yellow" if truth_mode == "exact" else "green"
    else:
        band = "yellow" if (0.55 <= sem_score < 0.85 and not any(r in hard_red_codes for r in reasons)) else "red"

    return {
        "accepted": accepted,
        "band": band,
        "effective_truth_mode": effective_tm,
        "score": round(sem_score, 3),
        "era_score": round(era_score, 3),
        "visual_evidence": visual_ev,
        "independent_evidence": non_visual_ev,
        "reasons": reasons,
    }


def _load_cjk_font(size: int = 18):
    from PIL import ImageFont
    for candidate in (
        "/System/Library/Fonts/PingFang.ttc",
        "/System/Library/Fonts/STHeiti Medium.ttc",
        "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ):
        if Path(candidate).is_file():
            try:
                return ImageFont.truetype(candidate, size)
            except Exception:
                pass
    return ImageFont.load_default()


def build_review_montage(review_items: list[dict[str, Any]], out_png: Path, *, row_w: int = 1280) -> Path | None:
    """Stitch candidate 5-frame strips + shot/source headers into one labeled PNG for 1-shot inspection."""
    if not review_items:
        return None
    from PIL import Image, ImageDraw

    font = _load_cjk_font(18)
    rows_img: list[Image.Image] = []
    header_h = 44
    for item in review_items:
        sp = item.get("contact_sheet")
        strip = None
        if sp and Path(sp).is_file():
            try:
                strip = Image.open(sp).convert("RGB")
                scale = row_w / max(1, strip.width)
                strip = strip.resize((row_w, max(80, int(strip.height * scale))))
            except Exception:
                strip = None
        if strip is None:
            strip = Image.new("RGB", (row_w, 120), (36, 38, 44))
            d_err = ImageDraw.Draw(strip)
            d_err.text((16, 48), "[CONTACT SHEET MISSING — MUST REJECT OR RE-GENERATE]", fill=(245, 100, 100), font=font)

        row = Image.new("RGB", (row_w, header_h + strip.height + 6), (20, 22, 28))
        draw = ImageDraw.Draw(row)
        label = (
            f"{item.get('review_id', '?')} | Shot {item.get('shot_id', '?')} ({item.get('truth_mode', '?')}) | "
            f"{item.get('provider', '?')}/{item.get('rights_tier', '?')} | "
            f"{str(item.get('title') or '')[:38]} | Brief: {str(item.get('brief') or '')[:36]}"
        )
        draw.text((12, 10), label, fill=(242, 245, 250), font=font)
        row.paste(strip, (0, header_h))
        rows_img.append(row)

    total_h = sum(r.height for r in rows_img)
    canvas = Image.new("RGB", (row_w, max(1, total_h)), (14, 16, 20))
    y = 0
    for r in rows_img:
        canvas.paste(r, (0, y))
        y += r.height
    out_png = Path(out_png).resolve()
    out_png.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_png)
    return out_png


def render_photo_ken_burns(
    image_path: Path,
    out_mp4: Path,
    *,
    duration_s: float,
    width: int = 1920,
    height: int = 1080,
    fps: int = 30,
    zoom_end: float = 1.08,
    profile: str = "drama",
    allow_upscale: bool = False,
) -> Path:
    """Turn a verified real historical/archival photograph into a smooth sub-pixel slow-push CFR clip.

    Uses floating-point bicubic affine sampling piped directly into `delivery.video_args()` (never
    FFmpeg integer-pixel `zoompan` or `-bf 0`), and enforces `src_width >= round(width * zoom_end)`
    by default so Pan & Zoom clips never blur low-resolution source images.
    """
    from PIL import Image

    image_path = Path(image_path).resolve()
    out_mp4 = Path(out_mp4).resolve()
    if not image_path.is_file():
        raise FileNotFoundError(f"Historical photo not found: {image_path}")
    if duration_s <= 0.2:
        raise ValueError("duration_s must be > 0.2")
    if width <= 0 or height <= 0 or width % 2 != 0 or height % 2 != 0:
        raise ValueError(f"width/height must be positive even integers, got {width}x{height}")
    if fps <= 0 or fps > 120:
        raise ValueError(f"fps must be in (0, 120], got {fps}")
    if zoom_end < 1.0 or zoom_end > 2.5:
        raise ValueError(f"zoom_end must be in [1.0, 2.5], got {zoom_end}")
    if profile not in delivery.PROFILES:
        raise ValueError(f"Unknown delivery profile: {profile}")

    im = Image.open(image_path).convert("RGB")
    src_w, src_h = im.size
    min_src_w = int(round(width * zoom_end))
    min_src_h = int(round(height * zoom_end))
    if not allow_upscale and (src_w < min_src_w or src_h < min_src_h):
        raise ValueError(
            f"Source photo {src_w}x{src_h} is smaller than required {min_src_w}x{min_src_h} "
            f"for {width}x{height} @ {zoom_end:.2f}x sub-pixel push (use a higher-res archival scan "
            "or pass allow_upscale=True explicitly)"
        )

    # Fit/crop source to exact target aspect ratio at full oversampled resolution (>= min_src_w x min_src_h)
    target_ar = width / float(height)
    if src_w < min_src_w or src_h < min_src_h:
        scale_up = max(min_src_w / float(src_w), min_src_h / float(src_h))
        im = im.resize(
            (max(min_src_w, int(round(src_w * scale_up))), max(min_src_h, int(round(src_h * scale_up)))),
            resample=Image.Resampling.BICUBIC,
        )
        src_w, src_h = im.size
    src_ar = src_w / float(src_h)
    if src_ar > target_ar:
        crop_h = src_h
        crop_w = max(width, int(round(crop_h * target_ar)))
    else:
        crop_w = src_w
        crop_h = max(height, int(round(crop_w / target_ar)))
    left = max(0, (src_w - crop_w) // 2)
    top = max(0, (src_h - crop_h) // 2)
    cropped = im.crop((left, top, left + crop_w, top + crop_h))

    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    n_frames = max(2, int(round(duration_s * fps)))
    exact_dur = n_frames / float(fps)
    cmd = [
        "ffmpeg", "-y", "-v", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24",
        "-s", f"{width}x{height}", "-framerate", str(fps),
        "-i", "pipe:0",
        "-vf", "format=yuv420p,setsar=1",
        *delivery.video_args(profile, fps, duration=exact_dur),
        "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709", "-color_range", "tv",
        "-avoid_negative_ts", "make_zero", "-video_track_timescale", "90000",
        "-an",
        *delivery.mux_args(exact_dur, fps),
        str(out_mp4),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    err_bytes = b""
    try:
        assert proc.stdin is not None
        for idx in range(n_frames):
            progress = idx / float(max(1, n_frames - 1))
            z = 1.0 + (zoom_end - 1.0) * progress
            win_w = crop_w / z
            win_h = crop_h / z
            dx = (crop_w - win_w) * 0.5
            dy = (crop_h - win_h) * 0.5
            ax = win_w / float(width)
            ay = win_h / float(height)
            frame = cropped.transform(
                (width, height),
                Image.Transform.AFFINE,
                (ax, 0.0, dx, 0.0, ay, dy),
                resample=Image.Resampling.BICUBIC,
            )
            proc.stdin.write(frame.tobytes())
        proc.stdin.close()
        proc.stdin = None
        _, err_bytes = proc.communicate(timeout=120)
    except Exception:
        proc.kill()
        proc.wait()
        raise
    if proc.returncode != 0 or not out_mp4.is_file():
        stderr_tail = err_bytes.decode("utf-8", errors="replace")[-350:]
        raise RuntimeError(f"Ken Burns render failed: {stderr_tail}")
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
    p_kb.add_argument("--zoom-end", type=float, default=1.08)
    p_kb.add_argument("--profile", choices=sorted(delivery.PROFILES), default="drama")
    p_kb.add_argument("--allow-upscale", action="store_true", help="Explicitly allow upscaling a photo narrower than width * zoom_end")

    p_ver = sub.add_parser("verify", help="Evaluate a VLM review verdict JSON against truth_mode rules")
    p_ver.add_argument("verdict_json", type=Path)
    p_ver.add_argument("--truth-mode", choices=("exact", "representative", "illustrative", "fictional"), default="representative")

    args = ap.parse_args(argv)
    if args.cmd == "contact-sheet":
        p = build_window_contact_sheet(args.video, args.out, in_s=args.in_s, out_s=args.out_s)
        print(json.dumps({"ok": True, "contact_sheet": str(p)}, ensure_ascii=False))
        return 0
    if args.cmd == "verify":
        data = json.loads(args.verdict_json.read_text(encoding="utf-8"))
        res = evaluate_visual_verdict(data, truth_mode=args.truth_mode)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res["accepted"] else 1
    p = render_photo_ken_burns(
        args.image, args.out, duration_s=args.duration, width=args.width, height=args.height,
        fps=args.fps, zoom_end=args.zoom_end, profile=args.profile, allow_upscale=args.allow_upscale,
    )
    print(json.dumps({"ok": True, "video": str(p)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
