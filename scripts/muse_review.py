#!/usr/bin/env python3
"""Offline technical checks for one 4–30 s Muse download. Requires FFmpeg/ffprobe.

Exit 0 means ready for human review. It never attests model identity, provenance,
continuity or the nature of a sound. Contact sheet order follows sample_times_s.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import statistics
import subprocess
import sys
from array import array
from bisect import bisect_left
from pathlib import Path

MAX_SECONDS = 35  # Bound accidental long inputs while leaving room for overrun.
SIGNAL_DBFS = -55.0
PIXELS = 32 * 18


def run(command: list[str], stage: str) -> bytes:
    try:
        result = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True, timeout=120)
    except FileNotFoundError:
        raise ValueError(f"{command[0]}_missing") from None
    except subprocess.TimeoutExpired:
        raise ValueError(f"{stage}_timeout") from None
    if result.returncode or not result.stdout:
        raise ValueError(f"{stage}_failed")
    return result.stdout


def probe(path: Path, *options: str) -> dict:
    return json.loads(run(["ffprobe", "-v", "error", "-protocol_whitelist", "file",
                           *options, "-of", "json", str(path)], "probe"))


def decode(path: Path, stream: dict, stage: str, *options: str) -> bytes:
    return run(["ffmpeg", "-v", "error", "-xerror", "-protocol_whitelist", "file",
                "-i", str(path), "-map", f"0:{stream['index']}", "-t", str(MAX_SECONDS),
                *options, "pipe:1"], stage)


def measure_video(path: Path, stream: dict, report: dict) -> tuple[list[float], list[bytes]]:
    # Use presentation times, not the container's end (possibly an audio tail)
    # or nominal fps multiplied by a header count. Allow variable frame rates.
    rows = probe(path, "-select_streams", str(stream["index"]), "-read_intervals",
                 f"%+{MAX_SECONDS}", "-show_entries",
                 "frame=best_effort_timestamp_time,duration_time,pkt_duration_time").get("frames", [])
    raw = decode(path, stream, "video_decode", "-vf", "scale=32:18:flags=area,format=gray",
                 "-fps_mode", "passthrough", "-frames:v", "5000", "-f", "rawvideo")
    if len(rows) < 2 or len(raw) != len(rows) * PIXELS:
        raise ValueError("invalid_frame_count")
    pts = [float(row["best_effort_timestamp_time"]) for row in rows]
    steps = [b - a for a, b in zip(pts, pts[1:])]
    if not all(math.isfinite(step) and step > 0 for step in steps):
        raise ValueError("invalid_timestamps")
    typical = statistics.median(steps)
    last = float(rows[-1].get("duration_time") or rows[-1].get("pkt_duration_time") or 0)
    seconds = pts[-1] - pts[0] + (last if last > 0 else typical)
    tolerance = min(0.15, max(0.1, 2 * typical))
    declared = float(stream["duration"]) if "duration" in stream else None
    count = int(stream["nb_frames"]) if "nb_frames" in stream else None
    report["video"] = dict(stream_index=stream["index"], width=stream["width"], height=stream["height"],
                           start_s=pts[0], seconds=round(seconds, 6), frames=len(rows),
                           fps=round(len(rows) / seconds, 4), declared_seconds=declared,
                           declared_frames=count, tolerance_s=round(tolerance, 6))
    if abs(seconds - report["requested_seconds"]) > tolerance + 1e-6:
        report["errors"].append("duration_mismatch")
    if declared is not None and abs(declared - seconds) > tolerance + 1e-6:
        report["errors"].append("stream_duration_mismatch")
    if count is not None and count != len(rows):
        report["errors"].append("frame_count_mismatch")
    return [round(t - pts[0], 6) for t in pts], [raw[i:i+PIXELS] for i in range(0, len(raw), PIXELS)]


def difference(a: bytes, b: bytes) -> float:
    return sum(abs(x - y) for x, y in zip(a, b)) / PIXELS


def motion_cues(times: list[float], frames: list[bytes]) -> dict:
    """Low-resolution luminance changes are review cues, including on intentional holds."""
    changes = [difference(a, b) for a, b in zip(frames, frames[1:])]
    cuts = [times[i+1] for i, change in enumerate(changes) if change > 30]
    still = []
    start = 0
    for i, change in enumerate([*changes, math.inf]):
        if change >= 0.3:
            if times[i] - times[start] >= 0.5:
                still.append([times[start], times[i]])
            start = i + 1

    # Search for a visibly changing one-second sequence repeated at another time.
    # Five matching samples are a lead, never proof of a loop or a splice.
    grid = [bisect_left(times, i / 4) for i in range(int(times[-1] * 4) + 1)]
    loops = []
    for i in range(len(grid) - 8):
        window = [frames[n] for n in grid[i:i+5]]
        if max(difference(window[0], item) for item in window[1:]) < 3:
            continue
        for j in range(i + 4, len(grid) - 4):
            if all(difference(a, frames[b]) <= 1 for a, b in zip(window, grid[j:j+5])):
                loops.append([times[grid[i]], times[grid[j]]])
                break
        if len(loops) == 5:
            break
    return dict(possible_cuts_s=cuts, still_ranges_s=still, possible_repeat_starts_s=loops)


def select_samples(times: list[float]) -> list[int]:
    indices = {bisect_left(times, times[-1] * (i / 14)) for i in range(15)}
    for second in (10, 20):
        if second <= times[-1]:
            right = bisect_left(times, second)
            indices.update([right - 1, right, min(right + 1, len(times) - 1)])
    return sorted(indices)


def write_sheet(path: Path, stream: dict, indices: list[int], sheet: Path) -> None:
    selected = "+".join(f"eq(n,{i})" for i in indices)
    width, height = (320, 180) if stream["width"] >= stream["height"] else (180, 320)
    filters = (f"select='{selected}',scale={width}:{height}:force_original_aspect_ratio=decrease,"
               f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2,setsar=1,"
               f"tile=5x{math.ceil(len(indices)/5)}:nb_frames={len(indices)}:padding=2:margin=2")
    jpeg = decode(path, stream, "contact_sheet", "-vf", filters, "-frames:v", "1",
                  "-q:v", "2", "-c:v", "mjpeg", "-f", "image2pipe")
    sheet.parent.mkdir(parents=True, exist_ok=True)
    sheet.write_bytes(jpeg)


def measure_audio(path: Path, stream: dict, video: dict) -> dict:
    # Preserve channels so opposite-polarity stereo cannot cancel in a mono mix.
    pcm = array("f")
    pcm.frombytes(decode(path, stream, "audio_decode", "-ar", "48000", "-f", "f32le"))
    if sys.byteorder == "big":
        pcm.byteswap()
    rate = stream["channels"] * 48000
    offset = float(stream.get("start_time", 0)) - video["start_s"]
    seconds = len(pcm) / rate
    levels = []
    for i in range(0, len(pcm), rate // 10):
        block = pcm[i:i + rate // 10]
        power = sum(x * x for x in block) / len(block)
        levels.append(round(10 * math.log10(max(power, 1e-12)), 1))
    return dict(stream_index=stream["index"], offset_s=round(offset, 6), seconds=round(seconds, 6),
                audible=max(levels) > SIGNAL_DBFS, rms_100ms_dbfs=levels)


def check_audio(path: Path, streams: list[dict], report: dict) -> None:
    video = report["video"]
    tracks = [measure_audio(path, stream, video) for stream in streams]
    audible = any(t["audible"] for t in tracks)
    report["audio"] = dict(has_audio=bool(tracks), audible=audible, threshold_dbfs=SIGNAL_DBFS, tracks=tracks)
    if report["expected_audio"] == "mute":
        if audible:
            report["errors"].append("unexpected_audio")
    elif not tracks:
        report["errors"].append("missing_audio")
    else:
        main = tracks[0]
        if not main["audible"]:
            report["errors"].append("silent_audio")
        if (abs(main["offset_s"]) > video["tolerance_s"]
                or abs(main["seconds"] + main["offset_s"] - video["seconds"]) > video["tolerance_s"]):
            report["errors"].append("audio_duration_mismatch")


def review(args: argparse.Namespace, report: dict) -> None:
    path = args.video.resolve()
    if not path.is_file():
        raise ValueError("missing_or_empty_input")
    original = path.stat()
    if not original.st_size:
        raise ValueError("missing_or_empty_input")
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for block in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(block)
    report["sha256"] = digest.hexdigest()
    if args.sha256 is not None and args.sha256.lower() != report["sha256"]:
        report["errors"].append("sha256_mismatch")
    streams = probe(path, "-show_entries", "stream=index,codec_type,width,height,duration,nb_frames,"
                    "start_time,channels:stream_disposition=default,attached_pic").get("streams", [])
    streams.sort(key=lambda s: not s.get("disposition", {}).get("default"))
    video = next((s for s in streams if s["codec_type"] == "video"
                  and not s.get("disposition", {}).get("attached_pic")), None)
    if video is None:
        raise ValueError("missing_video")
    times, frames = measure_video(path, video, report)
    report["motion"] = motion_cues(times, frames)
    indices = select_samples(times)
    report["sample_times_s"] = [times[i] for i in indices]
    check_audio(path, [s for s in streams if s["codec_type"] == "audio"], report)
    if args.sheet:
        write_sheet(path, video, indices, args.sheet)
        report["sheet_columns"] = 5
    # Downloads may still be in progress during the separate probe/decode passes.
    current = path.stat()
    if (original.st_ino, original.st_size, original.st_mtime_ns) != (
            current.st_ino, current.st_size, current.st_mtime_ns):
        report["errors"].append("input_changed")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--video", required=True, type=Path)
    parser.add_argument("--requested-seconds", required=True, type=int)
    parser.add_argument("--audio", required=True, choices=["ambient", "mute"])
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--sheet", type=Path, help="Optional JPEG contact sheet (5 columns)")
    parser.add_argument("--sha256", help="Expected SHA-256 hex digest of the original file")
    args = parser.parse_args()
    paths = [p for p in (args.video, args.out, args.sheet) if p]
    for i, path in enumerate(paths):
        if any(path.resolve() == other.resolve() or (path.exists() and other.exists() and path.samefile(other))
               for other in paths[:i]):
            parser.error("Input, report and sheet must be separate files.")
    audio_check = ("复听环境声是否与动作同步，排查突变、对白、配乐和长段静音。"
                   if args.audio == "ambient" else "如有音轨，复听确认全程静音，注意低电平残声。")
    report = dict(requested_seconds=args.requested_seconds, expected_audio=args.audio, errors=[],
                  manual_review=["按 sample_times_s 顺序检查首尾和全程，跨过 10 或 20 秒时特别留意跳切、停顿和循环。",
                                 audio_check, "文件检测无法确认生成模型或排除拼接。"])
    try:
        if not 4 <= args.requested_seconds <= 30:
            raise ValueError("invalid_requested_seconds")
        if args.sha256 is not None and not re.fullmatch(r"[0-9a-fA-F]{64}", args.sha256):
            raise ValueError("invalid_sha256")
        review(args, report)
    except ValueError as exc:
        report["errors"].append(str(exc))
    except (KeyError, TypeError, OSError):
        report["errors"].append("invalid_media_or_io_error")
    report["ok"] = not report["errors"]
    report["status"] = "needs_review" if report["ok"] else "rejected"
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(report["status"], *report["errors"])
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
