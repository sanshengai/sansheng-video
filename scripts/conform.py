#!/usr/bin/env python3
"""Deterministic visual conformer for hybrid timelines (`conform.py`).

Unifies heterogeneous clips (archival 4:3, 29.97/60fps news/editorial, 24fps AI, 30fps code)
into a clean master specification BEFORE EDL assembly:
- Strict CFR `master_fps` (NO `minterpolate` optical-flow artifacts!).
- Optional 0.8x smooth slow-mo for 30fps silent B-roll into 24fps master.
- Automatic Archival PillarBox for 4:3 historical footage inside 16:9 (no ugly stretch/crop).
- Unified BT.709 `tv` limited color range (`yuv420p`, `SAR 1:1`), optional 2% subtle film grain.
- Optional subtle corner source badge (`on_screen_text`) rendered cleanly during conform.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
from typing import Any


def probe_video(path: Path) -> dict[str, Any]:
    proc = subprocess.run(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "stream=codec_type,width,height,r_frame_rate,avg_frame_rate,pix_fmt,color_range,start_time:format=duration",
            "-of", "json", str(path),
        ],
        capture_output=True, text=True, timeout=20,
    )
    if proc.returncode != 0:
        raise ValueError(f"ffprobe failed for {path}: {proc.stderr[-200:]}")
    info = json.loads(proc.stdout or "{}")
    vs = next((s for s in (info.get("streams") or []) if s.get("codec_type") == "video"), None)
    if not vs:
        raise ValueError(f"No video stream in {path}")

    def _parse_rate(r: str) -> float:
        if "/" in str(r):
            a, b = str(r).split("/", 1)
            return float(a) / max(1.0, float(b))
        return float(r or 0.0)

    return {
        "width": int(vs["width"]),
        "height": int(vs["height"]),
        "fps": round(_parse_rate(vs.get("avg_frame_rate") or vs.get("r_frame_rate") or "30/1"), 3),
        "pix_fmt": vs.get("pix_fmt") or "yuv420p",
        "color_range": vs.get("color_range") or "unknown",
        "start_time": float(vs.get("start_time") or 0.0),
        "duration_s": float((info.get("format") or {}).get("duration") or 0.0),
    }


def _render_badge_png(text: str, out_png: Path) -> Path:
    """Render a crisp semi-transparent corner citation badge PNG via Pillow (works without FFmpeg drawtext)."""
    from PIL import Image, ImageDraw, ImageFont

    label = str(text or "").strip()
    font = None
    for candidate in (
        "/System/Library/Fonts/PingFang.ttc",
        "/System/Library/Fonts/STHeiti Medium.ttc",
        "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ):
        if Path(candidate).is_file():
            try:
                font = ImageFont.truetype(candidate, 22)
                break
            except Exception:
                pass
    if font is None:
        font = ImageFont.load_default()

    dummy = Image.new("RGBA", (16, 16), (0, 0, 0, 0))
    draw = ImageDraw.Draw(dummy)
    bbox = draw.textbbox((0, 0), label, font=font)
    tw, th = max(1, bbox[2] - bbox[0]), max(1, bbox[3] - bbox[1])
    pad_x, pad_y = 14, 8
    img = Image.new("RGBA", (tw + pad_x * 2, th + pad_y * 2), (0, 0, 0, 0))
    d2 = ImageDraw.Draw(img)
    d2.rounded_rectangle([0, 0, img.width - 1, img.height - 1], radius=8, fill=(16, 18, 22, 138))
    d2.text((pad_x - bbox[0], pad_y - bbox[1]), label, font=font, fill=(248, 250, 252, 232))
    out_png.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_png)
    return out_png


def build_conform_vf(
    src_w: int,
    src_h: int,
    src_fps: float,
    *,
    target_w: int,
    target_h: int,
    target_fps: int,
    archival_pillarbox: bool = True,
    subtle_grain: bool = True,
    silent_broll_slowmo: bool = True,
    strip_audio: bool = True,
    has_badge_input: bool = False,
) -> tuple[str, bool]:
    """Return (ffmpeg_filter_graph, uses_filter_complex). Never uses `minterpolate` or `drawtext`."""
    src_ar = src_w / max(1, src_h)
    tgt_ar = target_w / max(1, target_h)
    ar_diff = abs(src_ar - tgt_ar) / max(tgt_ar, 0.01)

    pts_prefix = ""
    if silent_broll_slowmo and strip_audio and target_fps == 24 and 29.0 <= src_fps <= 31.0:
        pts_prefix = "setpts=1.25*PTS,"

    grain = ",noise=alls=2:allf=t+u" if subtle_grain else ""
    color_norm = "format=yuv420p,scale=in_range=auto:out_range=tv,setsar=1"

    if archival_pillarbox and ar_diff > 0.20:
        base_out = "[vbase]" if has_badge_input else "[vout]"
        fc = (
            f"[0:v]{pts_prefix}fps={target_fps},setpts=PTS-STARTPTS,split=2[bg][fg];"
            f"[bg]scale={target_w}:{target_h}:force_original_aspect_ratio=increase,"
            f"crop={target_w}:{target_h},boxblur=24:4,eq=brightness=-0.12[bgb];"
            f"[fg]scale={target_w}:{target_h}:force_original_aspect_ratio=decrease[fgfit];"
            f"[bgb][fgfit]overlay=(W-w)/2:(H-h)/2,{color_norm}{grain}{base_out}"
        )
        if has_badge_input:
            fc += f";[vbase][1:v]overlay=W-w-28:24:format=auto,{color_norm}[vout]"
        return fc, True

    if has_badge_input:
        fc = (
            f"[0:v]{pts_prefix}fps={target_fps},setpts=PTS-STARTPTS,"
            f"scale={target_w}:{target_h}:force_original_aspect_ratio=increase,"
            f"crop={target_w}:{target_h},{color_norm}{grain}[vbase];"
            f"[vbase][1:v]overlay=W-w-28:24:format=auto,{color_norm}[vout]"
        )
        return fc, True

    vf = (
        f"{pts_prefix}fps={target_fps},setpts=PTS-STARTPTS,"
        f"scale={target_w}:{target_h}:force_original_aspect_ratio=increase,"
        f"crop={target_w}:{target_h},{color_norm}{grain}"
    )
    return vf, False


def conform_clip(
    source: Path,
    output: Path,
    *,
    width: int = 1920,
    height: int = 1080,
    fps: int = 30,
    in_s: float | None = None,
    out_s: float | None = None,
    strip_audio: bool = True,
    archival_pillarbox: bool = True,
    subtle_grain: bool = True,
    badge_text: str = "",
    hw_encode: bool = False,
    head_buffer_frames: int = 4,
) -> dict[str, Any]:
    """Conform a clip to strict CFR, BT.709 tv range, uniform resolution & optional head-buffer."""
    source = Path(source).resolve()
    output = Path(output).resolve()
    info = probe_video(source)
    output.parent.mkdir(parents=True, exist_ok=True)

    # Preserve small head-buffer before target in_s so EDL assemble_edl >=3 frame head-buffer always passes
    buf_s = head_buffer_frames / float(fps)
    seek_in = max(0.0, (in_s or 0.0) - buf_s) if in_s is not None else 0.0
    trim_dur = None
    if out_s is not None:
        base_in = in_s or 0.0
        trim_dur = max(0.2, (out_s - base_in) + (base_in - seek_in) + buf_s)

    has_badge = bool(badge_text.strip())
    vf_str, is_complex = build_conform_vf(
        info["width"], info["height"], info["fps"],
        target_w=width, target_h=height, target_fps=fps,
        archival_pillarbox=archival_pillarbox,
        subtle_grain=subtle_grain,
        strip_audio=strip_audio,
        has_badge_input=has_badge,
    )

    with tempfile.TemporaryDirectory() as tmpd:
        cmd = ["ffmpeg", "-y", "-v", "error"]
        if seek_in > 0:
            cmd.extend(["-ss", f"{seek_in:.4f}"])
        cmd.extend(["-i", str(source)])
        if has_badge:
            badge_png = _render_badge_png(badge_text.strip(), Path(tmpd) / "badge.png")
            cmd.extend(["-i", str(badge_png)])
        if trim_dur is not None:
            cmd.extend(["-t", f"{trim_dur:.4f}"])

        if is_complex:
            cmd.extend(["-filter_complex", vf_str, "-map", "[vout]"])
        else:
            cmd.extend(["-vf", vf_str])

        if strip_audio:
            cmd.append("-an")
        else:
            if is_complex:
                cmd.extend(["-map", "0:a?"])
            cmd.extend(["-c:a", "aac", "-ar", "48000", "-ac", "2", "-b:a", "128k"])

        vcodec = "h264_videotoolbox" if hw_encode else "libx264"
        cmd.extend(["-c:v", vcodec])
        if not hw_encode:
            cmd.extend(["-preset", "medium", "-crf", "19", "-bf", "0"])
        cmd.extend([
            "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709", "-color_range", "tv",
            "-g", str(fps), "-keyint_min", str(fps),
            "-avoid_negative_ts", "make_zero", "-video_track_timescale", "90000",
            "-movflags", "+faststart",
            str(output),
        ])

        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if proc.returncode != 0 or not output.is_file():
            raise RuntimeError(f"Conform failed on {source.name}: {proc.stderr[-350:]}")

    out_info = probe_video(output)
    sha = hashlib.sha256(output.read_bytes()).hexdigest()
    return {
        "ok": True,
        "output": str(output),
        "sha256": sha,
        "width": out_info["width"],
        "height": out_info["height"],
        "fps": out_info["fps"],
        "start_time": round(out_info["start_time"], 6),
        "duration_s": round(out_info["duration_s"], 3),
        "recommended_edl_in_s": round((in_s - seek_in) if in_s is not None else buf_s, 4),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("source", type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--width", type=int, default=1920)
    ap.add_argument("--height", type=int, default=1080)
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--in-s", type=float, default=None)
    ap.add_argument("--out-s", type=float, default=None)
    ap.add_argument("--keep-audio", action="store_true")
    ap.add_argument("--badge", default="")
    ap.add_argument("--no-grain", action="store_true")
    ap.add_argument("--hw-encode", action="store_true")
    args = ap.parse_args(argv)
    res = conform_clip(
        args.source, args.out,
        width=args.width, height=args.height, fps=args.fps,
        in_s=args.in_s, out_s=args.out_s,
        strip_audio=not args.keep_audio,
        subtle_grain=not args.no_grain,
        badge_text=args.badge,
        hw_encode=args.hw_encode,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
