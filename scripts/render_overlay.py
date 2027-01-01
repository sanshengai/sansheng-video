#!/usr/bin/env python3
"""Sparse Alpha overlay renderer & FFmpeg compositor (`render_overlay.py`).

Composites local timed overlays (corner source citations, chapter pills, stat callouts,
or pre-rendered HyperFrames WebM/ProRes Alpha clips) onto base real/AI video ONLY during
their active `[start_s, end_s]` intervals — avoiding full-video browser re-renders.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import tempfile
import sys
from typing import Any

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)
import export_web_delivery as delivery  # noqa: E402


def local_asset(root: Path | None, value: str) -> Path:
    """Resolve a regular file below the document, including symlink checks."""
    from pathlib import PureWindowsPath
    if root is None or not isinstance(value, str) or not value.strip():
        raise ValueError("Missing asset root or empty relative path")
    rel = Path(value)
    if rel.is_absolute() or PureWindowsPath(value).anchor or ".." in rel.parts or "\\" in value:
        raise ValueError(f"Expected a relative path inside the document folder: {value}")
    root = Path(root).resolve()
    path = (root / rel).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError(f"Missing file or path outside document folder: {value}")
    return path


def local_face(root: Path | None, value: str, text: str):
    """Pin the exact bytes used for measurement, glyph checks, output and reporting."""
    import hashlib
    import io
    import unicodedata
    from PIL import ImageFont
    path = local_asset(root, value)
    blob = path.read_bytes()
    try:
        face = ImageFont.truetype(io.BytesIO(blob), 96)
    except (OSError, ValueError) as exc:
        raise ValueError(f"Invalid font_file: {value}") from exc
    if not text.strip():
        raise ValueError("Empty text for font_file")
    missing = []
    placeholder = face.getmask(chr(0x10ffff))
    signature = bytes(placeholder)
    for char in dict.fromkeys(text):
        if char in " \n":
            continue
        if (unicodedata.category(char) in {"Cc", "Cf", "Cs"} or
                0xFE00 <= ord(char) <= 0xFE0F or 0xE0100 <= ord(char) <= 0xE01EF):
            raise ValueError(f"Unsupported control or variation selector U+{ord(char):04X}")
        glyph = face.getmask(char)
        if ((not glyph.getbbox() and not char.isspace()) or
                (glyph.size == placeholder.size and bytes(glyph) == signature)):
            missing.append(char)
    if missing:
        raise ValueError(f"font_file {value} missing glyphs: {''.join(missing)}")
    family, style = face.getname()
    metadata = {"font_file": value, "family": family, "style": style,
                "sha256": hashlib.sha256(blob).hexdigest()}
    return face, metadata



def overlay_media(spec, root: Path, alpha_path: Path | None = None):
    """Return the static image if any. Never let an image take the finite video branch."""
    if "image" in spec and "alpha_video" in spec:
        raise ValueError("Choose either image or alpha_video")
    if ("image" in spec or "alpha_video" in spec) and "font_file" in (spec.get("props") or {}):
        raise ValueError("font_file requires a rendered card")
    if "image" in spec:
        from PIL import Image
        path = local_asset(root, spec["image"])
        with Image.open(path) as im:
            if im.format not in {"PNG", "WEBP"} or getattr(im, "n_frames", 1) != 1:
                raise ValueError("image requires a single static PNG or WebP")
            im.load()
        return path
    if "alpha_video" in spec:
        if not alpha_path:
            raise ValueError("Missing alpha_video")
        if not alpha_path.is_file():
            raise FileNotFoundError(f"Alpha overlay video missing: {alpha_path}")
        probe = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=format_name",
             "-of", "default=nk=1:nw=1", str(alpha_path)],
            capture_output=True, text=True, timeout=30,
        )
        kind = probe.stdout.strip()
        if probe.returncode or not kind:
            raise ValueError("Could not identify alpha_video")
        if (alpha_path.suffix.lower() in {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".tiff", ".avif"}
                or kind.endswith("_pipe") or kind in {"image2", "gif", "apng", "webp", "ico"}):
            raise ValueError("Still images must use image, not alpha_video")
    return None


def _load_font(size: int):
    from PIL import ImageFont
    for cand in (
        "/System/Library/Fonts/PingFang.ttc",
        "/System/Library/Fonts/STHeiti Medium.ttc",
        # Keep legacy faces first so existing cards retain their exact glyphs.
        Path.home() / "Library/Fonts/NotoSansCJKsc-Regular.otf",
        *sorted(Path("/System/Library/AssetsV2/com_apple_MobileAsset_Font8").glob("*.asset/AssetData/PingFang.ttc")),
        "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ):
        if Path(cand).is_file():
            try:
                if str(cand).endswith("NotoSansCJK-Regular.ttc") and "/opentype/" in str(cand):
                    return ImageFont.truetype(cand, size, index=2)
                return ImageFont.truetype(cand, size)
            except Exception:
                pass
    return ImageFont.load_default()


def render_card_png(spec: dict[str, Any], out_png: Path, *, canvas_w: int = 1920,
                    canvas_h: int = 1080, asset_root: Path | None = None,
                    fonts: list[dict] | None = None) -> tuple[Path, str, str]:
    """Render a crisp transparent RGBA overlay PNG and return (png_path, x_expr, y_expr)."""
    from PIL import Image, ImageDraw

    template = str(spec.get("template") or "corner_citation")
    props = spec.get("props") if isinstance(spec.get("props"), dict) else {}
    text = str(props.get("text") or spec.get("text") or "").strip()
    subtitle = str(props.get("subtitle") or "").strip()
    if not text:
        raise ValueError("Overlay card requires non-empty text")

    fixed = None
    if "font_file" in props:
        text = str(props.get("text") or spec.get("text") or "")
        fixed, info = local_face(asset_root, props["font_file"], text)

    def main_font(size):
        return fixed.font_variant(size=size) if fixed else _load_font(size)

    if template == "corner_citation":
        font = main_font(max(20, int(round(canvas_h * 0.020))))
        dummy = Image.new("RGBA", (16, 16), (0, 0, 0, 0))
        d = ImageDraw.Draw(dummy)
        bb = d.textbbox((0, 0), text, font=font)
        tw, th = max(1, bb[2] - bb[0]), max(1, bb[3] - bb[1])
        px, py = 14, 8
        img = Image.new("RGBA", (tw + px * 2, th + py * 2), (0, 0, 0, 0))
        d2 = ImageDraw.Draw(img)
        d2.rounded_rectangle([0, 0, img.width - 1, img.height - 1], radius=8, fill=(14, 18, 22, 148))
        d2.text((px - bb[0], py - bb[1]), text, font=font, fill=(248, 250, 252, 236))
        pos = ("W-w-28", "24")
    elif template == "chapter_card":
        font_t = main_font(max(26, int(round(canvas_h * 0.032))))
        font_s = _load_font(max(20, int(round(canvas_h * 0.020))))
        dummy = Image.new("RGBA", (16, 16), (0, 0, 0, 0))
        d = ImageDraw.Draw(dummy)
        bt = d.textbbox((0, 0), text, font=font_t)
        tw, th = max(1, bt[2] - bt[0]), max(1, bt[3] - bt[1])
        sw, sh = (0, 0)
        if subtitle:
            bs = d.textbbox((0, 0), subtitle, font=font_s)
            sw, sh = max(1, bs[2] - bs[0]), max(1, bs[3] - bs[1])
        w = max(tw, sw) + 56
        h = th + (sh + 10 if subtitle else 0) + 32
        img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        d2 = ImageDraw.Draw(img)
        d2.rounded_rectangle([0, 0, w - 1, h - 1], radius=12, fill=(14, 22, 20, 205))
        d2.rectangle([0, 12, 6, h - 12], fill=(14, 146, 111, 255))
        d2.text((24 - bt[0], 14 - bt[1]), text, font=font_t, fill=(255, 255, 255, 245))
        if subtitle:
            bs = d2.textbbox((0, 0), subtitle, font=font_s)
            d2.text((24 - bs[0], 22 + th - bs[1]), subtitle, font=font_s, fill=(210, 230, 224, 230))
        pos = ("48", "H-h-120")
    else:  # stat_callout / generic pill
        font = main_font(max(24, int(canvas_h * 0.028)))
        dummy = Image.new("RGBA", (16, 16), (0, 0, 0, 0))
        d = ImageDraw.Draw(dummy)
        bb = d.textbbox((0, 0), text, font=font)
        tw, th = max(1, bb[2] - bb[0]), max(1, bb[3] - bb[1])
        img = Image.new("RGBA", (tw + 44, th + 24), (0, 0, 0, 0))
        d2 = ImageDraw.Draw(img)
        d2.rounded_rectangle([0, 0, img.width - 1, img.height - 1], radius=10, fill=(14, 146, 111, 224))
        d2.text((22 - bb[0], 12 - bb[1]), text, font=font, fill=(255, 255, 255, 250))
        pos = ("(W-w)/2", "H-h-140")

    if fixed:
        margin_x, margin_y = {"chapter_card": (48, 120), "corner_citation": (28, 24)}.get(template, (0, 140))
        if img.width + margin_x > canvas_w or img.height + margin_y > canvas_h:
            raise ValueError("Title would extend beyond the canvas")
        if fonts is not None:
            fonts.append(info)
    out_png.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_png)
    return out_png, pos[0], pos[1]


def _probe_baked_overlay_tag(video: Path) -> bool:
    """Return True if container metadata indicates sparse/title overlays were already baked into `video`."""
    proc = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format_tags=sansheng_overlays_baked", "-of", "json", str(video)],
        capture_output=True, text=True, timeout=15,
    )
    if proc.returncode != 0:
        return False
    try:
        tags = ((json.loads(proc.stdout or "{}").get("format") or {}).get("tags") or {})
    except json.JSONDecodeError:
        return False
    val = str(tags.get("sansheng_overlays_baked") or tags.get("SANSHENG_OVERLAYS_BAKED") or "").strip().lower()
    return val in {"1", "true", "yes"}


def _estimate_overlay_box(spec: dict[str, Any], *, canvas_w: int = 1920, canvas_h: int = 1080) -> tuple[float, float, float, float] | None:
    """Resolve approximate `(x1, y1, x2, y2)` pixel box on `(canvas_w, canvas_h)` for collision checks."""
    if spec.get("allow_overlap") is True:
        return None
    raw_box = spec.get("box")
    if isinstance(raw_box, (list, tuple)) and len(raw_box) == 4:
        try:
            bx, by, bw, bh = (float(raw_box[0]), float(raw_box[1]), float(raw_box[2]), float(raw_box[3]))
            if bw > 0 and bh > 0:
                return (bx, by, bx + bw, by + bh)
        except (TypeError, ValueError):
            pass
    if spec.get("alpha_video") or spec.get("image"):
        try:
            ax = float(spec.get("x", 0))
            ay = float(spec.get("y", 0))
            aw = float(spec.get("w", canvas_w))
            ah = float(spec.get("h", canvas_h))
            if aw > 0 and ah > 0:
                return (ax, ay, ax + aw, ay + ah)
        except (TypeError, ValueError):
            return None
        return None

    template = str(spec.get("template") or "corner_citation")
    props = spec.get("props") if isinstance(spec.get("props"), dict) else {}
    text = str(props.get("text") or spec.get("text") or "").strip()
    if not text:
        return None
    if template == "corner_citation":
        h = max(34.0, canvas_h * 0.036)
        w = min(canvas_w * 0.55, max(120.0, len(text) * (canvas_h * 0.020) + 32.0))
        return (canvas_w - w - 28.0, 24.0, canvas_w - 28.0, 24.0 + h)
    if template == "chapter_card":
        h = max(64.0, canvas_h * 0.082)
        w = min(canvas_w * 0.65, max(180.0, len(text) * (canvas_h * 0.032) + 64.0))
        return (48.0, canvas_h - h - 120.0, 48.0 + w, canvas_h - 120.0)
    h = max(48.0, canvas_h * 0.052)
    w = min(canvas_w * 0.65, max(150.0, len(text) * (canvas_h * 0.028) + 48.0))
    cx = (canvas_w - w) / 2.0
    return (cx, canvas_h - h - 140.0, cx + w, canvas_h - 140.0)


def detect_overlay_collisions(
    overlays: list[dict[str, Any]], *, canvas_w: int = 1920, canvas_h: int = 1080
) -> list[str]:
    """Detect simultaneous overlay tracks that collide spatially on the same region (causing double-overlay ghosting)."""
    items: list[tuple[int, float, float, tuple[float, float, float, float]]] = []
    for idx, ov in enumerate(overlays or []):
        if not isinstance(ov, dict) or ov.get("allow_overlap") is True:
            continue
        t0 = float(ov.get("timeline_start", 0.0))
        t1 = float(ov.get("timeline_end", 0.0))
        spec = ov.get("spec") if isinstance(ov.get("spec"), dict) else ov
        box = _estimate_overlay_box(spec, canvas_w=canvas_w, canvas_h=canvas_h)
        if box is not None and t1 > t0:
            items.append((idx, t0, t1, box))

    collisions: list[str] = []
    for i in range(len(items)):
        i_idx, a0, a1, (ax1, ay1, ax2, ay2) = items[i]
        for j in range(i + 1, len(items)):
            j_idx, b0, b1, (bx1, by1, bx2, by2) = items[j]
            if min(a1, b1) - max(a0, b0) <= 0.02:
                continue
            ix1, iy1 = max(ax1, bx1), max(ay1, by1)
            ix2, iy2 = min(ax2, bx2), min(ay2, by2)
            if ix2 > ix1 and iy2 > iy1:
                inter = (ix2 - ix1) * (iy2 - iy1)
                min_area = max(1.0, min((ax2 - ax1) * (ay2 - ay1), (bx2 - bx1) * (by2 - by1)))
                if inter / min_area > 0.10:
                    collisions.append(
                        f"overlay #{i_idx} [{a0:.2f}-{a1:.2f}s] collides with overlay #{j_idx} [{b0:.2f}-{b1:.2f}s] "
                        f"(box overlap {inter / min_area:.0%})"
                    )
    return collisions


def apply_sparse_overlays(
    base_video: Path,
    overlays: list[dict[str, Any]],
    output: Path,
    *,
    width: int = 1920,
    height: int = 1080,
    hw_encode: bool = False,
    draft_preview: bool = False,
    allow_reoverlay: bool = False,
    allow_box_overlap: bool = False,
    profile: str = "drama",
    asset_root: Path | None = None,
) -> dict[str, Any]:
    """Composite one or more timed overlays onto base_video in a single FFmpeg pass."""
    if hw_encode and not draft_preview:
        raise ValueError(
            "HW_ENCODE_FORBIDDEN_FOR_DELIVERY: hardware encoder (--hw-encode / h264_videotoolbox) "
            "is prohibited for final deliverables due to 0-B-frame / VBV quality degradation; "
            "pass draft_preview=True (--draft-preview) only for local scratch previews"
        )
    base_video = Path(base_video).resolve()
    output = Path(output).resolve()
    if not base_video.is_file():
        raise FileNotFoundError(f"Base video not found: {base_video}")
    if not overlays:
        raise ValueError("overlays list cannot be empty")
    if not allow_reoverlay and _probe_baked_overlay_tag(base_video):
        raise ValueError(
            f"DOUBLE_OVERLAY_ON_BAKED_MASTER: base video '{base_video.name}' already carries baked overlays "
            "(sansheng_overlays_baked=1); pass clean raw media or set allow_reoverlay=True explicitly"
        )
    if not allow_box_overlap:
        cols = detect_overlay_collisions(overlays, canvas_w=width, canvas_h=height)
        if cols:
            raise ValueError("OVERLAY_TRACK_COLLISION: " + "; ".join(cols))
    output.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmpd:
        cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(base_video)]
        filters: list[str] = []
        cur = "0:v"
        applied = 0
        fonts = []
        root = asset_root or base_video.parent

        for idx, ov in enumerate(overlays):
            t0 = float(ov.get("timeline_start", 0.0))
            t1 = float(ov.get("timeline_end", 0.0))
            if t1 <= t0:
                raise ValueError(f"Overlay #{idx} has invalid window [{t0}, {t1}]")
            spec = ov.get("spec") if isinstance(ov.get("spec"), dict) else ov
            alpha_file = spec.get("alpha_video")
            inp_idx = idx + 1

            apath = Path(alpha_file).resolve() if alpha_file else None
            still = overlay_media(spec, root, apath)
            if alpha_file:
                cmd.extend(["-itsoffset", f"{t0:.3f}", "-i", str(apath)])
                x_expr, y_expr = str(spec.get("x", "0")), str(spec.get("y", "0"))
                nxt = f"v{idx}"
                filters.append(
                    f"[{cur}][{inp_idx}:v]overlay=x={x_expr}:y={y_expr}:"
                    f"enable='between(t,{t0:.3f},{t1:.3f})':eof_action=pass:format=auto[{nxt}]"
                )
            else:
                if still:
                    png_path, x_expr, y_expr = still, str(spec.get("x", "0")), str(spec.get("y", "0"))
                else:
                    png_path, x_expr, y_expr = render_card_png(
                        spec, Path(tmpd) / f"ovl_{idx}.png", canvas_w=width, canvas_h=height,
                        asset_root=root, fonts=fonts,
                    )
                cmd.extend(["-i", str(png_path)])
                nxt = f"v{idx}"
                filters.append(
                    f"[{cur}][{inp_idx}:v]overlay=x={x_expr}:y={y_expr}:"
                    f"enable='between(t,{t0:.3f},{t1:.3f})':format=auto[{nxt}]"
                )
            cur = nxt
            applied += 1

        filters.append(f"[{cur}]format=yuv420p[vfinal]")
        cmd.extend(["-filter_complex", ";".join(filters), "-map", "[vfinal]", "-map", "0:a?"])
        probe = delivery.ffprobe_media(base_video)
        stream = next(s for s in probe["streams"] if s["codec_type"] == "video")
        fps = delivery._detect_fps(stream)
        dur = float(probe["format"]["duration"])
        if hw_encode:
            spec = delivery.PROFILES[profile]
            cmd += ["-c:v", "h264_videotoolbox", "-profile:v", "high", "-level:v", "4.2",
                    "-b:v", f"{spec.maxrate_kbps}k", "-maxrate", f"{spec.maxrate_kbps}k",
                    "-g", str(max(1, round(fps * spec.gop_seconds))),
                    "-metadata", "draft_preview_only=1"]
        else:
            cmd += delivery.video_args(profile, fps, duration=dur)
        aud_s = next((s for s in probe["streams"] if s.get("codec_type") == "audio"), None)
        aud_ch = (2 if int(aud_s.get("channels") or 1) >= 2 else 1) if aud_s else None
        cmd.extend([
            *delivery.audio_args(profile, silent=(aud_s is None), channels=aud_ch),
            "-metadata", "sansheng_overlays_baked=1",
            *delivery.mux_args(dur, fps),
            str(output),
        ])

        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
        if proc.returncode != 0 or not output.is_file():
            raise RuntimeError(f"Overlay composite failed: {proc.stderr[-350:]}")

    return {"ok": True, "output": str(output), "overlays_applied": applied, **({"fonts": fonts} if fonts else {})}


def audit_imperative_draw_calls(
    draw_records: list[dict[str, Any]],
    *,
    canvas_w: int = 1920,
    canvas_h: int = 1080,
    edge_margin_px: int = 16,
    max_overlap_ratio: float = 0.10,
) -> list[dict[str, Any]]:
    """Deterministic layout gate for imperative Python/Pillow/Canvas frame renderers.

    Each record in `draw_records` expects `{"text": str, "box": [x1, y1, x2, y2], "allow_overlap"?: bool}`.
    Flags same-frame bounding-box overlaps (`TEXT_BOX_OVERLAP`), accidental loop duplicate draws at the
    same position (`DUPLICATE_LOOP_DRAW`), and canvas edge clipping (`EDGE_MARGIN_CLIP`).
    """
    if not isinstance(draw_records, list):
        raise ValueError("draw_records must be a list of draw dicts")
    issues: list[dict[str, Any]] = []
    valid: list[tuple[int, str, tuple[float, float, float, float], bool]] = []

    for idx, rec in enumerate(draw_records):
        if not isinstance(rec, dict):
            continue
        txt = str(rec.get("text") or "").strip()
        raw_box = rec.get("box")
        if not isinstance(raw_box, (list, tuple)) or len(raw_box) != 4:
            continue
        x1, y1, x2, y2 = (float(raw_box[0]), float(raw_box[1]), float(raw_box[2]), float(raw_box[3]))
        if x2 <= x1 or y2 <= y1:
            continue
        if not rec.get("allow_edge_bleed"):
            if x1 < edge_margin_px or y1 < edge_margin_px or x2 > canvas_w - edge_margin_px or y2 > canvas_h - edge_margin_px:
                issues.append({
                    "code": "EDGE_MARGIN_CLIP",
                    "text": txt,
                    "box": [round(x1, 1), round(y1, 1), round(x2, 1), round(y2, 1)],
                    "message": f"Draw '{txt[:24]}' box {[round(x1), round(y1), round(x2), round(y2)]} violates {edge_margin_px}px edge margin on {canvas_w}x{canvas_h}.",
                })
        valid.append((idx, txt, (x1, y1, x2, y2), bool(rec.get("allow_overlap"))))

    for i in range(len(valid)):
        i_idx, t1, (ax1, ay1, ax2, ay2), allow1 = valid[i]
        for j in range(i + 1, len(valid)):
            j_idx, t2, (bx1, by1, bx2, by2), allow2 = valid[j]
            if t1 and t1 == t2 and abs(ax1 - bx1) <= 2.0 and abs(ay1 - by1) <= 2.0:
                issues.append({
                    "code": "DUPLICATE_LOOP_DRAW",
                    "text": t1,
                    "message": f"Text '{t1[:24]}' drawn multiple times at identical coordinates ({round(ax1)}, {round(ay1)}) on the same frame (loop indentation bug).",
                })
                continue
            if allow1 or allow2:
                continue
            ix1, iy1 = max(ax1, bx1), max(ay1, by1)
            ix2, iy2 = min(ax2, bx2), min(ay2, by2)
            if ix2 > ix1 and iy2 > iy1:
                inter = (ix2 - ix1) * (iy2 - iy1)
                min_area = max(1.0, min((ax2 - ax1) * (ay2 - ay1), (bx2 - bx1) * (by2 - by1)))
                ratio = inter / min_area
                if ratio > max_overlap_ratio:
                    issues.append({
                        "code": "TEXT_BOX_OVERLAP",
                        "text": f"{t1} <-> {t2}",
                        "overlap_ratio": round(ratio, 3),
                        "message": f"Draw '{t1[:20]}' overlaps '{t2[:20]}' by {ratio:.1%} (> {max_overlap_ratio:.0%}).",
                    })
    return issues


def audit_frame_renderer(
    render_fn: Any,
    *,
    sample_progress: tuple[float, ...] = (0.25, 0.60, 0.90),
    canvas_w: int = 1920,
    canvas_h: int = 1080,
    edge_margin_px: int = 16,
    max_overlap_ratio: float = 0.10,
) -> list[dict[str, Any]]:
    """Invoke `render_fn(u, draw_recorder)` across `sample_progress` and verify zero draw collisions
    AND zero in-place cache mutation (calling twice at the same `u` must produce byte-identical frames).
    """
    import hashlib as _hl

    if not callable(render_fn):
        raise ValueError("render_fn must be callable as render_fn(u, recorder_list)")
    all_issues: list[dict[str, Any]] = []
    for u in sample_progress:
        rec1: list[dict[str, Any]] = []
        frame1 = render_fn(float(u), rec1)
        all_issues.extend(
            {**iss, "u": u}
            for iss in audit_imperative_draw_calls(
                rec1, canvas_w=canvas_w, canvas_h=canvas_h,
                edge_margin_px=edge_margin_px, max_overlap_ratio=max_overlap_ratio,
            )
        )
        if frame1 is not None and hasattr(frame1, "tobytes"):
            h1 = _hl.sha256(frame1.tobytes()).hexdigest()
            rec2: list[dict[str, Any]] = []
            frame2 = render_fn(float(u), rec2)
            h2 = _hl.sha256(frame2.tobytes()).hexdigest()
            if h1 != h2:
                all_issues.append({
                    "code": "CACHE_BUFFER_MUTATION",
                    "u": u,
                    "message": f"Consecutive renders at u={u} yielded different pixel hashes ({h1[:10]} != {h2[:10]}); check @lru_cache in-place buffer mutation.",
                })
    return all_issues


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("video", type=Path)
    ap.add_argument("--overlays-json", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--width", type=int, default=1920)
    ap.add_argument("--height", type=int, default=1080)
    ap.add_argument("--profile", choices=sorted(delivery.PROFILES), default="drama")
    ap.add_argument("--hw-encode", action="store_true", help="Scratch hardware encode (requires --draft-preview; stamps draft_preview_only=1)")
    ap.add_argument("--draft-preview", action="store_true", help="Acknowledge scratch preview output not suitable for final delivery")
    args = ap.parse_args(argv)
    data = json.loads(args.overlays_json.read_text(encoding="utf-8"))
    ovls = data.get("overlay_tracks", data) if isinstance(data, dict) else data
    res = apply_sparse_overlays(
        args.video, ovls, args.out, width=args.width, height=args.height,
        hw_encode=args.hw_encode, draft_preview=args.draft_preview, profile=args.profile,
        asset_root=args.overlays_json.resolve().parent,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
