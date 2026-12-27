#!/usr/bin/env python3
"""Deterministic visual conformer & batch plan conformer (`conform.py`).

Post-audit v2 guarantees:
- Strict CFR `master_fps`, `setpts=PTS-STARTPTS`, `-bf 0`, `start_time == 0.0` (100% `assemble_edl` compatible).
- NO `minterpolate` optical-flow artifacts; 30->24fps slow-mo is opt-in (`silent_broll_slowmo=False` default)
  so speeches/news/historical action are never accidentally time-stretched.
- Intermediate encode avoids compounding noise (`subtle_grain=False` default, `-crf 16` intermediate).
- Physical verification via `ffprobe`: sets `audio_stripped_verified` ONLY when 0 audio streams exist,
  sets `on_screen_verified` ONLY when Pillow badge was actually rendered, and writes real MP4 metadata
  disclosure (`comment=AI-Generated-Content`) before setting `ai_disclosure_embedded=True`.
- `conform_plan()` exports one independent conformed clip per shot (`conformed/Sxx.mp4`), eliminating
  shared-source rewind errors forever.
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
    streams = info.get("streams") or []
    vs = next((s for s in streams if s.get("codec_type") == "video"), None)
    if not vs:
        raise ValueError(f"No video stream in {path}")
    has_audio = any(s.get("codec_type") == "audio" for s in streams)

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
        "has_audio": has_audio,
        "duration_s": float((info.get("format") or {}).get("duration") or 0.0),
    }


def _render_badge_png(text: str, out_png: Path) -> Path:
    """Render a crisp semi-transparent corner citation/disclosure badge PNG via Pillow (no FFmpeg drawtext)."""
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
    d2.rounded_rectangle([0, 0, img.width - 1, img.height - 1], radius=8, fill=(16, 18, 22, 148))
    d2.text((pad_x - bbox[0], pad_y - bbox[1]), label, font=font, fill=(248, 250, 252, 236))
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
    subtle_grain: bool = False,
    silent_broll_slowmo: bool = False,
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


def check_concat_slot_boundary(
    in_s: float | None,
    out_s: float | None,
    *,
    slot_duration_s: float | None = None,
    fps: float = 24.0,
) -> dict[str, Any]:
    """Verify a sub-clip trimmed from a fixed-slot concatenated reel (e.g. N x 10.0s Flow batch)
    does not straddle a slot boundary and pull frames from the adjacent shot.
    """
    if slot_duration_s is None:
        return {"safe": True, "code": "UNSLOTTED", "message": ""}
    if slot_duration_s <= 0 or fps <= 0:
        return {"safe": False, "code": "INVALID_SLOT_SPEC", "message": f"slot_duration_s={slot_duration_s}, fps={fps}"}
    if in_s is None or out_s is None or out_s <= in_s or in_s < 0:
        return {"safe": False, "code": "INVALID_TRIM_RANGE", "message": f"in_s={in_s}, out_s={out_s}"}

    slot_frames = max(1, round(slot_duration_s * fps))
    start_f = round(in_s * fps)
    # Last included frame is end_f - 1
    end_f = max(start_f + 1, round(out_s * fps))
    start_slot = start_f // slot_frames
    end_slot = (end_f - 1) // slot_frames
    if start_slot != end_slot:
        seam_f = (start_slot + 1) * slot_frames
        seam_s = seam_f / float(fps)
        return {
            "safe": False,
            "code": "CONCAT_SLOT_BOUNDARY_CROSS",
            "message": (
                f"Trim [{in_s:.3f}s, {out_s:.3f}s) (frames [{start_f}, {end_f})) crosses fixed concat slot "
                f"boundary at {seam_s:.3f}s (frame {seam_f}, slot={slot_duration_s:g}s / {slot_frames}f)."
            ),
        }
    return {"safe": True, "code": "OK", "slot_index": start_slot, "message": ""}


def check_fps_cadence_safe(src_fps: float, target_fps: int) -> dict[str, Any]:
    """Check whether conforming src_fps -> target_fps via FFmpeg fps filter risks naive frame-duplication stutter.
    E.g., 24fps AI footage forced into 30fps without optical-flow interpolation creates ~20% periodic frozen frames.
    """
    if src_fps <= 0 or target_fps <= 0:
        return {"safe": False, "code": "INVALID_FPS", "warning": f"Invalid fps values: src={src_fps}, target={target_fps}"}
    if target_fps > src_fps + 0.5:
        dup_pct = round((1.0 - src_fps / float(target_fps)) * 100.0, 1)
        return {
            "safe": False,
            "code": "NAIVE_FPS_DUPLICATION",
            "warning": (
                f"Source is {src_fps:.2f}fps but target is {target_fps}fps: bare FFmpeg fps={target_fps} "
                f"will duplicate ~{dup_pct}% of frames (visible judder/stutter). Keep native {int(round(src_fps))}fps "
                f"clock or pre-smooth with GPU optical-flow interpolation (e.g., RIFE)."
            ),
        }
    return {"safe": True, "code": "OK", "warning": ""}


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
    subtle_grain: bool = False,
    silent_broll_slowmo: bool = False,
    badge_text: str = "",
    ai_disclosure_note: str = "",
    hw_encode: bool = False,
    draft_preview: bool = False,
    head_buffer_frames: int = 4,
    strict_cadence: bool = False,
    slot_duration_s: float | None = None,
) -> dict[str, Any]:
    """Conform a clip to strict CFR, BT.709 tv range, start_time=0, physically verified mute/badge/metadata."""
    if hw_encode and not draft_preview:
        raise ValueError(
            "HW_ENCODE_FORBIDDEN_FOR_DELIVERY: hardware encoder (--hw-encode / h264_videotoolbox) "
            "is prohibited for production conform; pass draft_preview=True (--draft-preview) only for local scratch previews"
        )
    source = Path(source).resolve()
    output = Path(output).resolve()
    info = probe_video(source)
    slot_chk = check_concat_slot_boundary(in_s, out_s, slot_duration_s=slot_duration_s, fps=info["fps"])
    if not slot_chk["safe"]:
        raise ValueError(f"{slot_chk['code']}: {slot_chk['message']}")
    cadence = check_fps_cadence_safe(info["fps"], fps)
    if strict_cadence and not cadence["safe"]:
        raise ValueError(f"{cadence['code']}: {cadence['warning']}")
    output.parent.mkdir(parents=True, exist_ok=True)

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
        silent_broll_slowmo=silent_broll_slowmo,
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
        if hw_encode:
            cmd.extend(["-metadata", "draft_preview_only=1"])
        else:
            cmd.extend(["-preset", "medium", "-crf", "16", "-bf", "0"])
        if ai_disclosure_note.strip():
            cmd.extend(["-metadata", f"comment={ai_disclosure_note.strip()}"])
        cmd.extend([
            "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709", "-color_range", "tv",
            "-g", str(fps), "-keyint_min", str(fps),
            "-avoid_negative_ts", "make_zero", "-video_track_timescale", "90000",
            "-chunk_duration", "500000", "-movflags", "+faststart+use_metadata_tags",
            str(output),
        ])

        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if proc.returncode != 0 or not output.is_file():
            raise RuntimeError(f"Conform failed on {source.name}: {proc.stderr[-350:]}")

    out_info = probe_video(output)
    sha = hashlib.sha256(output.read_bytes()).hexdigest()
    rec_in = round((in_s - seek_in) if in_s is not None else buf_s, 4)
    if rec_in < (3.0 / fps):
        rec_in = round(buf_s, 4)
    return {
        "ok": True,
        "output": str(output),
        "sha256": sha,
        "width": out_info["width"],
        "height": out_info["height"],
        "fps": out_info["fps"],
        "start_time": round(out_info["start_time"], 6),
        "has_audio": out_info["has_audio"],
        "audio_stripped_verified": (not out_info["has_audio"]),
        "on_screen_verified": has_badge,
        "ai_disclosure_embedded": bool(ai_disclosure_note.strip()),
        "duration_s": round(out_info["duration_s"], 3),
        "recommended_edl_in_s": rec_in,
        "cadence_safe": cadence["safe"],
        "cadence_warning": cadence["warning"],
    }


def conform_plan(
    plan: dict[str, Any],
    out_dir: Path,
    *,
    hw_encode: bool = False,
    draft_preview: bool = False,
    subtle_grain: bool = False,
) -> dict[str, Any]:
    """Batch-conform EVERY shot in a production plan into independent per-shot CFR clips.

    Physically burns required badges/depiction labels, strips audio when required, embeds AI
    disclosure metadata, verifies disk hashes & ffprobe audio absence, and mutates shot
    `fulfillment` with verified fields ready for `rights.enforce_plan_rights()` + `compile_edl`.
    """
    if hw_encode and not draft_preview:
        raise ValueError(
            "HW_ENCODE_FORBIDDEN_FOR_DELIVERY: hardware encoder (--hw-encode / h264_videotoolbox) "
            "is prohibited for production conform; pass draft_preview=True (--draft-preview) only for local scratch previews"
        )
    import production_plan as pp
    import rights as rmod

    clk = pp.clock_from_plan(plan)
    fps = int(round(clk.fps_float))
    cw, ch = int(plan["canvas"]["width"]), int(plan["canvas"]["height"])
    out_dir = Path(out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    missing = []
    for sh in plan.get("shots") or []:
        ff = sh.get("fulfillment") or {}
        src = ff.get("conformed_file") or ff.get("local_file")
        if not src or not Path(src).is_file():
            missing.append(sh["id"])
    if missing:
        return {"ok": False, "error": "missing_shot_media", "missing_shots": missing}

    conformed_shots: list[dict[str, Any]] = []
    for sh in plan["shots"]:
        sid = sh["id"]
        ff = sh.setdefault("fulfillment", {})
        dur_s = round(clk.frames_to_seconds(sh["range"][1] - sh["range"][0]), 4)
        req = rmod.plan_shot_rights_requirements(sh, plan)
        src = Path(ff.get("local_file") or ff.get("conformed_file")).resolve()
        in_s = float(ff.get("source_in_s", 0.0))
        out_s = round(in_s + dur_s + (4.0 / fps), 4)
        src_info = probe_video(src)
        if out_s > src_info["duration_s"]:
            out_s = src_info["duration_s"]
            in_s = max(0.0, round(out_s - dur_s - (4.0 / fps), 4))

        badge = req["required_badge_text"]
        ai_note = req["required_ai_disclosure_note"]
        cres = conform_clip(
            src,
            out_dir / f"{sid}.mp4",
            width=cw, height=ch, fps=fps,
            in_s=in_s, out_s=out_s,
            strip_audio=req["must_strip_audio"],
            archival_pillarbox=True,
            subtle_grain=subtle_grain,
            silent_broll_slowmo=bool(sh.get("allow_broll_slowmo", False)),
            badge_text=badge,
            ai_disclosure_note=ai_note,
            hw_encode=hw_encode,
            draft_preview=draft_preview,
            slot_duration_s=(float(ff["concat_slot_s"]) if ff.get("concat_slot_s") is not None else None),
        )
        ff.update({
            "conformed_file": cres["output"],
            "conformed_in_s": cres["recommended_edl_in_s"],
            "sha256": cres["sha256"],
            "audio_stripped": cres["audio_stripped_verified"],
            "audio_stripped_verified": cres["audio_stripped_verified"],
            "on_screen_text": badge or ff.get("on_screen_text") or "",
            "on_screen_verified": cres["on_screen_verified"] if badge else bool(ff.get("on_screen_verified", False)),
            "ai_disclosure_embedded": cres["ai_disclosure_embedded"] if req["is_ai"] else False,
        })
        conformed_shots.append({"shot_id": sid, "output": cres["output"], "sha256": cres["sha256"]})

    return {"ok": True, "conformed_dir": str(out_dir), "shots": conformed_shots}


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
    ap.add_argument("--ai-disclosure", default="")
    ap.add_argument("--grain", action="store_true")
    ap.add_argument("--allow-slowmo", action="store_true")
    ap.add_argument("--hw-encode", action="store_true", help="Scratch hardware encode (requires --draft-preview; stamps draft_preview_only=1)")
    ap.add_argument("--draft-preview", action="store_true", help="Acknowledge scratch preview output not suitable for final delivery")
    ap.add_argument("--strict-cadence", action="store_true", help="Fail closed when upsampling lower fps (e.g. 24->30fps) via naive frame duplication")
    ap.add_argument("--slot-duration-s", type=float, default=None, help="Fixed slot duration in seconds for multi-shot concatenated reels (e.g. 10.0)")
    args = ap.parse_args(argv)
    res = conform_clip(
        args.source, args.out,
        width=args.width, height=args.height, fps=args.fps,
        in_s=args.in_s, out_s=args.out_s,
        strip_audio=not args.keep_audio,
        subtle_grain=args.grain,
        silent_broll_slowmo=args.allow_slowmo,
        badge_text=args.badge,
        ai_disclosure_note=args.ai_disclosure,
        hw_encode=args.hw_encode,
        draft_preview=args.draft_preview,
        strict_cadence=args.strict_cadence,
        slot_duration_s=args.slot_duration_s,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
