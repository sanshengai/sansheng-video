#!/usr/bin/env python3
"""将视频母版导出为流媒体秒开交付版（H.264 High + yuv420p + VBV 限峰 + 2-3s GOP + faststart），或只读验收。

用法：
  python3 scripts/export_web_delivery.py input.mp4 -o output.mp4 --profile drama
  python3 scripts/export_web_delivery.py --check-only output.mp4 --profile drama

特点：
  - 新片合成时直接调用编码参数，合规存量文件免重压。保留源分辨率（不降 720p 避免文字发虚）与源容器元数据（-map_metadata 0 +use_metadata_tags）。
  - 通过 VBV (-maxrate / -bufsize) 消除开场码率尖峰，配合 2-3 秒 GOP 与 +faststart 实现网页与移动端首帧秒开。
  - 内置体积退化保护：存量修复时若节省有限，比较合规的视频流拷贝与重编码结果。
"""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import json
import math
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
from typing import Any
import warnings


@dataclass(frozen=True)
class DeliveryProfile:
    name: str
    crf: int
    maxrate_kbps: int
    bufsize_kbps: int
    gop_seconds: float
    audio_kbps: int
    audio_channels: int
    max_total_kbps: int
    max_audio_kbps: int
    max_gop_seconds: float
    max_moov_kb: int
    min_short_side: int | None = 1080
    allow_no_audio: bool = False
    strip_audio: bool = False


PROFILES: dict[str, DeliveryProfile] = {
    # 剧情短片、古风/人文长片、动漫短剧、产品宣传片、文章视频（立体声配乐 + 高动态画面黄金单档）
    "drama": DeliveryProfile(
        name="drama",
        crf=19,
        maxrate_kbps=2800,
        bufsize_kbps=5600,
        gop_seconds=2.0,
        audio_kbps=96,
        audio_channels=2,
        max_total_kbps=3000,
        max_audio_kbps=136,
        max_gop_seconds=3.5,
        max_moov_kb=512,
        min_short_side=1080,
    ),
    # 纪录长片、绘本叙事、AI 生成镜头长片（24fps 为主，3s GOP 兼顾体积与起播）
    "documentary": DeliveryProfile(
        name="documentary",
        crf=26,
        maxrate_kbps=2400,
        bufsize_kbps=4800,
        gop_seconds=3.0,
        audio_kbps=96,
        audio_channels=2,
        max_total_kbps=3200,
        max_audio_kbps=136,
        max_gop_seconds=4.0,
        max_moov_kb=512,
        min_short_side=1080,
    ),
    # 知识口播、词卡、代码/图解讲解（低动态画面 + 单声道清晰人声，配乐双声道可切 96k Stereo）
    "speech": DeliveryProfile(
        name="speech",
        crf=24,
        maxrate_kbps=1400,
        bufsize_kbps=2800,
        gop_seconds=2.0,
        audio_kbps=64,
        audio_channels=1,
        max_total_kbps=1600,
        max_audio_kbps=104,
        max_gop_seconds=4.0,
        max_moov_kb=512,
        min_short_side=1080,
    ),
    # 开屏动画、轻量静音背景循环（2-5 秒短片，默认去音轨）
    "splash": DeliveryProfile(
        name="splash",
        crf=24,
        maxrate_kbps=1800,
        bufsize_kbps=3600,
        gop_seconds=2.0,
        audio_kbps=0,
        audio_channels=0,
        max_total_kbps=2400,
        max_audio_kbps=96,
        max_gop_seconds=3.5,
        max_moov_kb=128,
        min_short_side=None,
        allow_no_audio=True,
        strip_audio=True,
    ),
}


def ffprobe_media(path: Path) -> dict[str, Any]:
    proc = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration,bit_rate,size:format_tags:"
            "stream=codec_type,codec_name,profile,level,has_b_frames,width,height,r_frame_rate,avg_frame_rate,pix_fmt,bit_rate,sample_rate,channels",
            "-of",
            "json",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(proc.stdout)


def _iter_boxes(buf: bytes, start: int = 0, end: int | None = None):
    limit = len(buf) if end is None else end
    pos = start
    while pos + 8 <= limit:
        size, kind = struct.unpack(">I4s", buf[pos:pos + 8])
        hdr = 8
        if size == 1:
            if pos + 16 > limit:
                break
            size = struct.unpack(">Q", buf[pos + 8:pos + 16])[0]
            hdr = 16
        elif size == 0:
            size = limit - pos
        if size < hdr or pos + size > limit:
            break
        yield kind.decode("latin1"), pos + hdr, pos + size
        pos += size


def _parse_video_gop_from_moov(moov_bytes: bytes) -> float | None:
    for kind, s, e in _iter_boxes(moov_bytes):
        if kind != "trak":
            continue
        mdia = next(((cs, ce) for ck, cs, ce in _iter_boxes(moov_bytes, s, e) if ck == "mdia"), None)
        if not mdia:
            continue
        is_video = False
        timescale = 0
        minf = None
        for ck, cs, ce in _iter_boxes(moov_bytes, mdia[0], mdia[1]):
            if ck == "mdhd":
                ver = moov_bytes[cs]
                if ver == 0 and cs + 20 <= ce:
                    timescale = struct.unpack(">I", moov_bytes[cs + 12:cs + 16])[0]
                elif ver == 1 and cs + 28 <= ce:
                    timescale = struct.unpack(">I", moov_bytes[cs + 20:cs + 24])[0]
            elif ck == "hdlr" and cs + 12 <= ce:
                if moov_bytes[cs + 8:cs + 12] == b"vide":
                    is_video = True
            elif ck == "minf":
                minf = (cs, ce)
        if not is_video or not timescale or not minf:
            continue
        stbl = next(((cs, ce) for ck, cs, ce in _iter_boxes(moov_bytes, minf[0], minf[1]) if ck == "stbl"), None)
        if not stbl:
            continue
        stts_entries: list[tuple[int, int]] = []
        stss_samples: list[int] = []
        for ck, cs, ce in _iter_boxes(moov_bytes, stbl[0], stbl[1]):
            if ck == "stts" and cs + 8 <= ce:
                count = struct.unpack(">I", moov_bytes[cs + 4:cs + 8])[0]
                p = cs + 8
                for _ in range(count):
                    if p + 8 > ce:
                        break
                    stts_entries.append(struct.unpack(">II", moov_bytes[p:p + 8]))
                    p += 8
            elif ck == "stss" and cs + 8 <= ce:
                count = struct.unpack(">I", moov_bytes[cs + 4:cs + 8])[0]
                p = cs + 8
                for _ in range(count):
                    if p + 4 > ce:
                        break
                    stss_samples.append(struct.unpack(">I", moov_bytes[p:p + 4])[0])
                    p += 4
        if not stts_entries:
            return None
        total_samples = sum(c for c, _ in stts_entries)
        total_ticks = sum(c * d for c, d in stts_entries)
        if not stss_samples:
            return round(total_ticks / timescale, 3) if total_ticks else None
        avg_tick = total_ticks / max(total_samples, 1)
        deltas = [stss_samples[i + 1] - stss_samples[i] for i in range(len(stss_samples) - 1)]
        tail = (total_samples + 1) - stss_samples[-1]
        if tail > 0:
            deltas.append(tail)
        if not deltas:
            return None
        return round((max(deltas) * avg_tick) / timescale, 3)
    return None


def inspect_mp4_boxes(path: Path) -> dict[str, Any]:
    if not path.is_file() or path.stat().st_size == 0:
        raise ValueError(f"Empty or missing file: {path}")
    total = path.stat().st_size
    boxes: list[str] = []
    moov_span: tuple[int, int] | None = None
    pos = 0
    with path.open("rb") as f:
        while pos + 8 <= total and len(boxes) < 32:
            f.seek(pos)
            head = f.read(8)
            if len(head) < 8:
                break
            size, kind_raw = struct.unpack(">I4s", head)
            hdr = 8
            if size == 1:
                ext = f.read(8)
                if len(ext) < 8:
                    break
                size = struct.unpack(">Q", ext)[0]
                hdr = 16
            elif size == 0:
                size = total - pos
            if size < hdr:
                break
            kind = kind_raw.decode("latin1")
            boxes.append(kind)
            if kind == "moov" and moov_span is None:
                moov_span = (pos + hdr, size - hdr)
            pos += size
    moov_before_mdat = ("moov" in boxes and "mdat" in boxes and boxes.index("moov") < boxes.index("mdat"))
    moov_kb = round(moov_span[1] / 1024.0, 1) if moov_span else 0.0
    max_gop_s = None
    if moov_span and moov_span[1] <= 32 * 1024 * 1024:
        with path.open("rb") as f:
            f.seek(moov_span[0])
            max_gop_s = _parse_video_gop_from_moov(f.read(moov_span[1]))
    return {
        "boxes": boxes,
        "moov_before_mdat": moov_before_mdat,
        "moov_kb": moov_kb,
        "max_gop_seconds": max_gop_s,
    }


def check_delivery_spec(
    path: Path,
    profile_name: str = "drama",
    *,
    expected_tags: dict[str, str] | None = None,
    silent: bool = False,
    expected_size: tuple[int, int] | None = None,
    expected_fps: float | None = None,
    require_aigc: bool = False,
    allow_sub1080: bool = False,
) -> tuple[list[str], dict[str, Any]]:
    """校验 MP4 是否满足流媒体交付红线。返回 (违规列表, 实测指标)。"""
    if profile_name not in PROFILES:
        raise ValueError(f"Unknown profile: {profile_name}")
    prof = PROFILES[profile_name]
    if not path.is_file() or path.stat().st_size == 0:
        return [f"File missing or empty: {path}"], {}
    try:
        probe = ffprobe_media(path)
        boxes = inspect_mp4_boxes(path)
    except Exception as exc:  # noqa: BLE001
        return [f"Media probe failed: {exc}"], {}

    fmt = probe.get("format") or {}
    streams = probe.get("streams") or []
    v = next((s for s in streams if s.get("codec_type") == "video"), None)
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    dur = float(fmt.get("duration") or 0.0)
    size_bytes = path.stat().st_size
    total_kbps = round((size_bytes * 8.0 / 1000.0) / dur, 1) if dur > 0 else 0.0
    audio_kbps = round(int(a.get("bit_rate") or 0) / 1000.0, 1) if a and a.get("bit_rate") else 0.0
    tags = fmt.get("tags") or {}

    metrics = {
        "path": str(path),
        "profile": prof.name,
        "bytes": size_bytes,
        "duration_s": round(dur, 3),
        "total_kbps": total_kbps,
        "video_codec": v.get("codec_name") if v else None,
        "video_profile": v.get("profile") if v else None,
        "video_level": v.get("level") if v else None,
        "has_b_frames": v.get("has_b_frames") if v else None,
        "fps": _detect_fps(v) if v else None,
        "sample_rate": int(a.get("sample_rate") or 0) if a else None,
        "audio_channels": int(a.get("channels") or 0) if a else None,
        "pix_fmt": v.get("pix_fmt") if v else None,
        "width": v.get("width") if v else None,
        "height": v.get("height") if v else None,
        "audio_codec": a.get("codec_name") if a else None,
        "audio_kbps": audio_kbps,
        "moov_before_mdat": boxes["moov_before_mdat"],
        "moov_kb": boxes["moov_kb"],
        "max_gop_seconds": boxes["max_gop_seconds"],
    }

    errors: list[str] = []
    draft_flag = str(tags.get("draft_preview_only") or tags.get("DRAFT_PREVIEW_ONLY") or "").strip().lower()
    if draft_flag in {"1", "true", "yes"}:
        errors.append("Draft hardware-encoded preview (draft_preview_only=1) cannot be used as final deliverable")
    if dur <= 0 or v is None:
        errors.append("Missing valid video stream or zero duration")
    else:
        vw, vh = int(v.get("width") or 0), int(v.get("height") or 0)
        if v.get("codec_name") != "h264":
            errors.append(f"Video codec is {v.get('codec_name')}, expected h264 for universal hardware decoding")
        if v.get("pix_fmt") != "yuv420p":
            errors.append(f"Pixel format is {v.get('pix_fmt')}, expected yuv420p")
        if expected_size is not None:
            if (vw, vh) != expected_size:
                errors.append(f"Canvas differs from plan {expected_size}")
        elif not allow_sub1080 and prof.min_short_side is not None and min(vw, vh) < prof.min_short_side:
            errors.append(
                f"Resolution {vw}x{vh} short side {min(vw, vh)} < {prof.min_short_side}p minimum for profile "
                f"'{prof.name}' (pass expected_size / --size or --allow-sub1080 if intentional)"
            )
        if not metrics["fps"]:
            errors.append("Missing valid frame rate")
        if expected_fps is not None and (not math.isfinite(expected_fps) or expected_fps <= 0
                                        or abs(_detect_fps(v) - expected_fps) > 0.05):
            errors.append(f"Frame rate differs from plan {expected_fps}")
        if v.get("profile") != "High" or not 0 < int(v.get("level") or 0) <= 42:
            errors.append("Expected H.264 High, level at most 4.2")
        b_frames = int(v.get("has_b_frames") or 0)
        if min(vw, vh) >= 720 and b_frames <= 0 and total_kbps >= 700.0:
            errors.append(
                f"{vw}x{vh} stream has 0 B-frames at {total_kbps} kbps (>= 700 kbps static-vector floor); "
                "re-encode with software libx264 (-bf 3)"
            )
    if require_aigc and not str(tags.get("AIGC", "")).strip():
        errors.append("Missing AIGC metadata")
    if not boxes["moov_before_mdat"]:
        errors.append(f"Missing +faststart (moov is not before mdat: {boxes['boxes'][:6]})")
    if boxes["moov_kb"] > prof.max_moov_kb:
        errors.append(f"moov atom too large ({boxes['moov_kb']} KB > {prof.max_moov_kb} KB)")
    if total_kbps > prof.max_total_kbps:
        errors.append(f"Total bitrate too high ({total_kbps} kbps > {prof.max_total_kbps} kbps)")
    if boxes["max_gop_seconds"] is None and dur > prof.max_gop_seconds:
        errors.append("Cannot verify GOP")
    if boxes["max_gop_seconds"] is not None:
        if boxes["max_gop_seconds"] > prof.max_gop_seconds:
            errors.append(f"Max GOP too long ({boxes['max_gop_seconds']}s > {prof.max_gop_seconds}s)")
    if a is None:
        if not (silent or prof.allow_no_audio):
            errors.append("Missing audio stream")
    else:
        if silent or prof.strip_audio:
            errors.append("Expected silent video")
        if metrics["sample_rate"] != 48000:
            errors.append("Audio sample rate must be 48000 Hz")
        if audio_kbps <= 0:
            errors.append("Cannot verify audio bitrate")
        if a.get("codec_name") != "aac":
            errors.append(f"Audio codec is {a.get('codec_name')}, expected aac")
        if audio_kbps > prof.max_audio_kbps:
            errors.append(f"Audio bitrate too high ({audio_kbps} kbps > {prof.max_audio_kbps} kbps)")
    if expected_tags:
        for tk, tv in expected_tags.items():
            if tags.get(tk) != tv:
                errors.append(f"Container metadata tag {tk!r} mismatch after transcode")
    return errors, metrics


def _detect_fps(video_stream: dict[str, Any] | None) -> float:
    if not video_stream:
        return 0.0
    rate = video_stream.get("avg_frame_rate") or video_stream.get("r_frame_rate") or "0/1"
    try:
        num, _, den = rate.partition("/")
        fps = float(num) / float(den or 1)
        if 0 < fps <= 120.0:
            return fps
    except Exception:
        pass
    return 0.0


def video_args(
    profile_name: str = "drama",
    fps: float = 30,
    *,
    preset: str = "slow",
    threads: int = 4,
    duration: float = 0,
    segment_seconds: float | None = None,
    force_compact_bframes: int | None = None,
) -> list[str]:
    """Attach at the last pixel-producing stage. Preserve the timeline clock."""
    prof = PROFILES[profile_name]
    if not math.isfinite(fps) or fps <= 0 or fps > 120 or not math.isfinite(duration) or duration < 0:
        raise ValueError("Invalid timeline")
    if duration <= 0:
        warnings.warn(
            "video_args() called with duration <= 0; pass real episode duration in seconds so "
            "long-video (>420s / >600s) moov/ctts compaction engages automatically.",
            RuntimeWarning,
            stacklevel=2,
        )
    gop = str(max(1, round(fps * prof.gop_seconds)))
    settings: list[str] = []
    if profile_name == "drama":
        settings += ["aq-mode=1", "aq-strength=0.6", "psy-rd=0.80,0.0"]

    # Three-tier moov/ctts adaptive protection for long movies (>420s / >600s).
    total_frames = duration * fps
    if force_compact_bframes is not None:
        bf_count = max(1, int(force_compact_bframes))
        no_b_pyramid = True
    elif duration > 600.0 or total_frames > 18000:
        bf_count = 8
        no_b_pyramid = True
    elif duration > 420.0 or total_frames > 12600:
        bf_count = 6
        no_b_pyramid = True
    else:
        bf_count = 3
        no_b_pyramid = False

    if no_b_pyramid:
        settings += ["b-pyramid=none", f"bframes={bf_count}", "b-adapt=0"]

    # A fresh VBV buffer for every short shot can overshoot the whole-film
    # ceiling. Limit the initial allowance to the headroom of that shot.
    span = duration if segment_seconds is None else segment_seconds
    if span > 0:
        headroom = prof.max_total_kbps - prof.maxrate_kbps - prof.max_audio_kbps - 24
        allowance = max(1 / fps, 0.75 * headroom * span / prof.bufsize_kbps)
        if allowance < 0.9:
            settings.append(f"vbv-init={allowance:.5f}")
    compact = ["-x264-params", ":".join(settings)] if settings else []
    return [
        "-c:v", "libx264", "-preset", preset, "-crf", str(prof.crf),
        "-maxrate", f"{prof.maxrate_kbps}k", "-bufsize", f"{prof.bufsize_kbps}k",
        "-profile:v", "high", "-level:v", "4.2", "-bf", str(bf_count), *compact,
        "-g", gop, "-keyint_min", gop, "-sc_threshold", "0",
        "-pix_fmt", "yuv420p", "-threads", str(threads),
    ]


def audio_args(
    profile_name: str = "drama",
    *,
    silent: bool = False,
    channels: int | None = None,
) -> list[str]:
    prof = PROFILES[profile_name]
    if silent or prof.strip_audio:
        return ["-an"]
    if channels is not None and channels not in (1, 2):
        raise ValueError(f"audio channels must be 1 or 2, got {channels!r}")
    ac = prof.audio_channels if channels is None else int(channels)
    kbps = 96 if (profile_name == "speech" and ac == 2) else prof.audio_kbps
    return ["-c:a", "aac", "-b:a", f"{kbps}k", "-ar", "48000", "-ac", str(ac)]


MUX_ARGS = ("-chunk_duration", "500000", "-movflags", "+faststart+use_metadata_tags")
LONG_MUX_ARGS = ("-chunk_duration", "1000000", "-movflags", "+faststart+use_metadata_tags")


def mux_args(duration: float = 0.0, fps: float = 30.0) -> tuple[str, ...]:
    """Return MP4 muxer args with 0.5s default interleaving or 1.0s on >420s long movies."""
    if math.isfinite(duration) and math.isfinite(fps) and (duration > 420.0 or duration * fps > 12600):
        return LONG_MUX_ARGS
    return MUX_ARGS


class DeliveryError(ValueError):
    """A production file failed its delivery gate."""


def require_delivery(path: Path, profile_name: str = "drama", **intent: Any) -> dict[str, Any]:
    errors, metrics = check_delivery_spec(path, profile_name, **intent)
    if errors:
        raise DeliveryError("Delivery check failed: " + "; ".join(errors))
    return metrics


def build_ffmpeg_command(
    src: Path,
    dst: Path,
    profile_name: str,
    *,
    fps: float = 24.0,
    preset: str = "slow",
    threads: int = 4,
    copy_video: bool = False,
    duration: float = 0,
    audio_channels: int | None = None,
    force_compact_bframes: int | None = None,
    force_long_mux: bool = False,
) -> list[str]:
    if profile_name not in PROFILES:
        raise ValueError(f"Unknown profile: {profile_name}")
    prof = PROFILES[profile_name]
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(src), "-map", "0:v:0"]
    if not prof.strip_audio:
        cmd += ["-map", "0:a:0?"]
    cmd += ["-map_metadata", "0"]
    cmd += (
        ["-c:v", "copy"]
        if copy_video
        else video_args(
            profile_name, fps, preset=preset, threads=threads,
            duration=duration, force_compact_bframes=force_compact_bframes,
        )
    )
    cmd += audio_args(profile_name, channels=audio_channels)
    m_args = LONG_MUX_ARGS if force_long_mux else mux_args(duration, fps)
    cmd += [*m_args, "-f", "mp4", str(dst)]
    return cmd


def export_delivery(
    src: Path,
    dst: Path,
    *,
    profile_name: str = "drama",
    preset: str = "slow",
    threads: int = 4,
    min_savings_ratio: float = 0.05,
    silent: bool = False,
    preserve_tag_keys: tuple[str, ...] = ("AIGC",),
    allow_sub1080: bool = False,
    audio_channels: int | None = None,
) -> dict[str, Any]:
    """将源母版导出为流媒体交付版，自动验帧率/分辨率/时长/元数据/+faststart/体积不膨胀。"""
    if not src.is_file() or src.stat().st_size == 0:
        raise ValueError(f"Source file missing or empty: {src}")
    if profile_name not in PROFILES:
        raise ValueError(f"Unknown profile: {profile_name}")
    src_probe = ffprobe_media(src)
    src_v = next((s for s in (src_probe.get("streams") or []) if s.get("codec_type") == "video"), None)
    if src_v is None:
        raise ValueError(f"Source has no video stream: {src}")
    if silent and any(s.get("codec_type") == "audio" for s in src_probe["streams"]):
        raise ValueError("Expected silent video")
    src_fps = _detect_fps(src_v)
    src_bytes = src.stat().st_size
    src_dur = float((src_probe.get("format") or {}).get("duration") or 0.0)
    src_tags = (src_probe.get("format") or {}).get("tags") or {}
    expected_tags = {k: src_tags[k] for k in preserve_tag_keys if k in src_tags}

    dst.parent.mkdir(parents=True, exist_ok=True)
    errors, original = check_delivery_spec(
        src, profile_name, expected_tags=expected_tags, silent=silent, allow_sub1080=allow_sub1080
    )
    if not errors:
        if src.resolve() != dst.resolve():
            with tempfile.TemporaryDirectory(dir=dst.parent) as temp:
                copy = Path(temp) / "pass.mp4"
                shutil.copyfile(src, copy)
                copy.replace(dst)
        return {"mode": "reuse", "profile": profile_name, "src_bytes": src_bytes, "dst_bytes": src_bytes,
                "savings_pct": 0.0, "metrics": {**original, "path": str(dst)}}
    if src.resolve() == dst.resolve():
        raise ValueError("In-place re-encoding is forbidden")
    tempdir = tempfile.TemporaryDirectory(dir=dst.parent)
    tmp = Path(tempdir.name) / "delivery.mp4"
    try:
        cmd = build_ffmpeg_command(
            src, tmp, profile_name, fps=src_fps, preset=preset, threads=threads,
            copy_video=False, duration=src_dur, audio_channels=audio_channels,
        )
        subprocess.run(cmd, check=True)
        errs, metrics = check_delivery_spec(
            tmp, profile_name=profile_name, expected_tags=expected_tags,
            silent=silent, allow_sub1080=allow_sub1080,
        )
        mode = "reencode"
        prof = PROFILES[profile_name]
        # 自动紧缩兜底：若边缘片长导致 moov 超过 max_moov_kb，自动升至 bf=8 + b-pyramid=none + 1s chunk 重编一次
        if metrics.get("moov_kb", 0.0) > prof.max_moov_kb:
            retry_tmp = tmp.with_name("delivery_compact.mp4")
            retry_cmd = build_ffmpeg_command(
                src, retry_tmp, profile_name, fps=src_fps, preset=preset, threads=threads,
                copy_video=False, duration=max(src_dur, 601.0), audio_channels=audio_channels,
                force_compact_bframes=8, force_long_mux=True,
            )
            subprocess.run(retry_cmd, check=True)
            retry_tmp.replace(tmp)
            errs, metrics = check_delivery_spec(
                tmp, profile_name=profile_name, expected_tags=expected_tags,
                silent=silent, allow_sub1080=allow_sub1080,
            )
            mode = "reencode-compact-moov"

        if abs(metrics.get("fps", 0) - src_fps) > 0.05:
            errs.append("Frame rate changed")
        if errs:
            raise RuntimeError("Delivery spec check failed: " + "; ".join(errs))
        if (metrics["width"], metrics["height"]) != (src_v.get("width"), src_v.get("height")):
            raise RuntimeError("Output resolution drifted from source")
        if abs(metrics["duration_s"] - src_dur) > 0.35:
            raise RuntimeError(f"Output duration drifted: {src_dur:.2f}s -> {metrics['duration_s']:.2f}s")

        # 体积保护：若已很小或未达最小缩小比例且源本身已是 H.264/yuv420p，尝试视频无损直拷仅瘦身音轨
        if metrics["bytes"] > int(src_bytes * (1.0 - min_savings_ratio)):
            if src_v.get("codec_name") == "h264" and src_v.get("pix_fmt") == "yuv420p":
                fb_tmp = tmp.with_name("copy.mp4")
                try:
                    fb_cmd = build_ffmpeg_command(
                        src, fb_tmp, profile_name, fps=src_fps, threads=threads,
                        copy_video=True, duration=src_dur, audio_channels=audio_channels,
                    )
                    subprocess.run(fb_cmd, check=True)
                    fb_errs, fb_metrics = check_delivery_spec(
                        fb_tmp, profile_name=profile_name, expected_tags=expected_tags,
                        silent=silent, allow_sub1080=allow_sub1080,
                    )
                    if not fb_errs and fb_metrics["bytes"] < metrics["bytes"]:
                        fb_tmp.replace(tmp)
                        metrics = fb_metrics
                        mode = "copy-video-reencode-audio"
                finally:
                    fb_tmp.unlink(missing_ok=True)
        metrics["path"] = str(dst)
        tmp.replace(dst)
        return {
            "mode": mode,
            "profile": profile_name,
            "src_bytes": src_bytes,
            "dst_bytes": metrics["bytes"],
            "savings_pct": round((1.0 - metrics["bytes"] / max(src_bytes, 1)) * 100.0, 1),
            "metrics": metrics,
        }
    finally:
        tempdir.cleanup()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("input", nargs="?", type=Path, help="源视频路径（或待校验路径）")
    parser.add_argument("-o", "--output", type=Path, help="输出流媒体交付版路径")
    parser.add_argument("--profile", default="drama", choices=sorted(PROFILES))
    parser.add_argument("--preset", default="slow", choices=["fast", "medium", "slow"])
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--check-only", action="store_true", help="仅做流媒体交付红线校验，不转码")
    parser.add_argument("--silent", action="store_true", help="验收明确无声的成片")
    parser.add_argument("--size", nargs=2, type=int, metavar=("WIDTH", "HEIGHT"))
    parser.add_argument("--fps", type=float)
    parser.add_argument("--require-aigc", action="store_true")
    parser.add_argument("--allow-sub1080", action="store_true", help="兼容低于 1080p 短边的存量视频体检或历史适配")
    parser.add_argument("--audio-channels", type=int, choices=[1, 2], default=None, help="覆盖音轨声道数（如 speech 双声道配乐 96k）")
    parser.add_argument("--self-test", action="store_true", help="运行内建正反例单测")
    args = parser.parse_args(argv)
    if args.self_test:
        test_file = Path(__file__).resolve().parents[1] / "tests" / "test_export_web_delivery.py"
        return subprocess.call([sys.executable, "-m", "pytest", "-q", str(test_file)])
    if args.input is None:
        parser.error("the following arguments are required: input (or --self-test)")
    if not args.check_only and (args.silent or args.size or args.fps is not None or args.require_aigc):
        parser.error("Intent checks require --check-only")

    if args.check_only:
        errs, metrics = check_delivery_spec(
            args.input,
            profile_name=args.profile,
            silent=args.silent,
            expected_size=tuple(args.size) if args.size else None,
            expected_fps=args.fps,
            require_aigc=args.require_aigc,
            allow_sub1080=args.allow_sub1080,
        )
        print(json.dumps({"ok": not errs, "errors": errs, "metrics": metrics}, ensure_ascii=False, indent=2))
        return 0 if not errs else 1

    if not args.output:
        parser.error("Non-check mode requires -o / --output")
    report = export_delivery(
        args.input,
        args.output,
        profile_name=args.profile,
        preset=args.preset,
        threads=args.threads,
        allow_sub1080=args.allow_sub1080,
        audio_channels=args.audio_channels,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
