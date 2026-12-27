#!/usr/bin/env python3
"""Hybrid STEM video toolkit: bare-Unicode math script gate, offline KaTeX tokenizer,
ManimGX inspect layout parser, VFR-to-CFR act normalizer, and lossless shell overlay compositor.

Pure Python standard library (zero third-party Python dependencies).
Runtime binaries (`ffmpeg`, `ffprobe`) are invoked only when executing media commands.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from typing import Iterable, Sequence

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)
import export_web_delivery as delivery  # noqa: E402

# Unicode superscripts & subscripts that cause mismatched CJK font fallback in Chromium/SVG.
UNICODE_SUPERSCRIPTS = "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿⁱ"
UNICODE_SUBSCRIPTS = "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑₒₓ"
UNICODE_SCRIPT_CHARS = UNICODE_SUPERSCRIPTS + UNICODE_SUBSCRIPTS

SUP_TO_ASCII = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ⁿⁱ", "0123456789+-=()ni")
SUB_TO_ASCII = str.maketrans("₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑₒₓ", "0123456789+-=()aeox")

BARE_SCRIPT_RE = re.compile(rf"[^\s<>\"']*[({re.escape(UNICODE_SCRIPT_CHARS)})][^\s<>\"']*")
SCRIPT_CHAR_RE = re.compile(f"[{re.escape(UNICODE_SCRIPT_CHARS)}]+")

# Math expression tokenizer for Chinese/English mixed subtitles, titles, and recap cards.
MATH_TOKEN_RE = re.compile(
    r"(?:"
    r"\((?:[^()\s]|\([^()\s]*\))+\)[⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻ⁿⁱ]+"
    r"|\-?[0-9a-zA-Z]+(?:[⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻ⁿⁱ]+|[₀₁₂₃₄₅₆₇₈₉ₐₑₒₓ]+)+(?:[0-9a-zA-Z]+(?:[⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻ⁿⁱ]+|[₀₁₂₃₄₅₆₇₈₉ₐₑₒₓ]+)*)*"
    r"|\(mod\s*\d+\)"
    r"|\bmod\s*\d+\b"
    r")"
)

# ManimGX inspect/render layout warning parser.
# Example lines:
#   layout: 3 problems
#     [1] t=12.2–15.45s (scene.py:89)  digits (Text '...') and err_txt (Text '...'): texts overlap
#     [3] t=19.8–31.1s (scene.py:89)  node (Text '一'): text is 6 px tall at 1080p
LAYOUT_PROBLEM_RE = re.compile(r"^\s*\[(\d+)\]\s+(.+)$")
SINGLE_STROKE_CJK_HEIGHT_RE = re.compile(
    r"\(Text\s+'([一二三—\-])'\):\s+text is \d+ px tall at \d+p\s*$"
)


# ---------------------------------------------------------------------------
# 1. Bare Unicode superscript/subscript detector & offline KaTeX tokenizer
# ---------------------------------------------------------------------------

def unicode_math_to_latex(token: str) -> str:
    """Convert a single inline Unicode math token into clean LaTeX for KaTeX/Typst."""
    if not isinstance(token, str) or not token.strip():
        raise ValueError("数学 token 不能为空")
    tok = token.strip()
    if re.fullmatch(r"\(mod\s*\d+\)", tok):
        num = re.search(r"\d+", tok).group(0)
        return rf"(\text{{mod }}\,{num})"
    if re.fullmatch(r"mod\s*\d+", tok):
        num = re.search(r"\d+", tok).group(0)
        return rf"\text{{mod }}\,{num}"

    m_paren = re.fullmatch(
        r"\(((?:[^()\s]|\([^()\s]*\))+)\)([⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻ⁿⁱ]+)", tok
    )
    if m_paren:
        inner, outer_exp = m_paren.groups()
        inner_tex = unicode_math_to_latex(inner) if SCRIPT_CHAR_RE.search(inner) else inner
        return f"({inner_tex})^{{{outer_exp.translate(SUP_TO_ASCII)}}}"

    # Generic base with sequential superscript / subscript runs (supports H₂O, v₀, x², 2²⁰²⁷, SO₄²⁻).
    out: list[str] = []
    i = 0
    n = len(tok)
    while i < n:
        ch = tok[i]
        if ch in UNICODE_SUPERSCRIPTS:
            j = i
            while j < n and tok[j] in UNICODE_SUPERSCRIPTS:
                j += 1
            out.append(f"^{{{tok[i:j].translate(SUP_TO_ASCII)}}}")
            i = j
        elif ch in UNICODE_SUBSCRIPTS:
            j = i
            while j < n and tok[j] in UNICODE_SUBSCRIPTS:
                j += 1
            out.append(f"_{{{tok[i:j].translate(SUB_TO_ASCII)}}}")
            i = j
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def tokenize_math_text(text: str) -> list[dict[str, str]]:
    """Split mixed prose + Unicode math into deterministic text / tex segments for offline KaTeX."""
    if not isinstance(text, str):
        raise ValueError("输入文本必须为字符串")
    if not text:
        return []

    tokens: list[dict[str, str]] = []
    pos = 0
    for m in MATH_TOKEN_RE.finditer(text):
        if m.start() > pos:
            tokens.append({"type": "text", "value": text[pos:m.start()]})
        raw = m.group(0)
        tokens.append({"type": "tex", "value": unicode_math_to_latex(raw), "raw": raw})
        pos = m.end()
    if pos < len(text):
        tokens.append({"type": "text", "value": text[pos:]})
    return tokens


@dataclass(frozen=True)
class UnicodeScriptFinding:
    line: int
    token: str
    suggested_latex: str
    excerpt: str


def check_unicode_math_scripts(text: str, *, strip_html_comments: bool = True) -> list[UnicodeScriptFinding]:
    """Find bare Unicode superscript/subscript characters that break CJK font fallback.

    Returns a list of findings (empty list means clean).
    """
    if not isinstance(text, str):
        raise ValueError("待检文本必须为字符串")
    if not text.strip():
        raise ValueError("待检文本不能为空")

    cleaned = re.sub(r"<!--[\s\S]*?-->", lambda m: "\n" * m.group(0).count("\n"), text) if strip_html_comments else text
    findings: list[UnicodeScriptFinding] = []
    for lineno, line_str in enumerate(cleaned.splitlines(), start=1):
        for m in SCRIPT_CHAR_RE.finditer(line_str):
            # Expand outward to capture the readable token around the script run
            s = m.start()
            e = m.end()
            while s > 0 and not line_str[s - 1].isspace() and line_str[s - 1] not in "<>\"',;()[]{}:":
                s -= 1
            while e < len(line_str) and not line_str[e].isspace() and line_str[e] not in "<>\"',;()[]{}:":
                e += 1
            tok = line_str[s:e]
            findings.append(
                UnicodeScriptFinding(
                    line=lineno,
                    token=tok,
                    suggested_latex=unicode_math_to_latex(tok),
                    excerpt=line_str.strip()[:120],
                )
            )
    return findings


# ---------------------------------------------------------------------------
# 2. ManimGX inspect / render layout audit parser
# ---------------------------------------------------------------------------

def check_manimgx_layout_output(
    output_text: str,
    *,
    ignore_single_stroke_cjk: bool = True,
) -> dict[str, object]:
    """Parse stdout/stderr from `manimgx inspect` or `manimgx render` into a hard gate verdict.

    - Fails on empty output (cannot silently pass an empty log).
    - Fails on any real overlap, clipping, or out-of-frame warning.
    - Optionally ignores single-stroke CJK height notices (e.g. `'一'` being 5--6 px tall).
    """
    if not isinstance(output_text, str) or not output_text.strip():
        raise ValueError("ManimGX 输出日志不能为空")

    blocking: list[str] = []
    ignored: list[str] = []
    saw_layout_summary = False

    for line in output_text.splitlines():
        low = line.strip().lower()
        if low.startswith("layout:"):
            saw_layout_summary = True
            continue
        m = LAYOUT_PROBLEM_RE.match(line)
        if not m:
            continue
        detail = m.group(2).strip()
        if ignore_single_stroke_cjk and SINGLE_STROKE_CJK_HEIGHT_RE.search(detail):
            ignored.append(detail)
        else:
            blocking.append(detail)

    if not saw_layout_summary and not blocking and not ignored:
        raise ValueError("日志中未找到 ManimGX 的 layout 巡检段，无法放行")

    return {
        "ok": len(blocking) == 0,
        "blocking_count": len(blocking),
        "ignored_count": len(ignored),
        "blocking": blocking,
        "ignored": ignored,
    }


# ---------------------------------------------------------------------------
# 3. ManimGX VFR -> CFR 30fps act normalization & concat planner
# ---------------------------------------------------------------------------

MAX_ACT_ROUNDING_GAP_S = 0.35


def build_cfr_concat_plan(
    acts: Sequence[dict[str, object]],
    *,
    fps: int = 30,
    pad_tail_s: float = 0.0,
    crf: int = 17,
    check_files_exist: bool = True,
) -> list[dict[str, object]]:
    """Validate per-act ManimGX clip specs and build exact VFR->CFR ffmpeg normalize commands.

    Long tail freeze-padding (`tpad=stop_mode=clone` > 0.35s) is strictly forbidden so acts
    never hide timeline shortfalls behind frozen frames (`TAIL_OR_MID_FREEZE`).
    """
    if not isinstance(acts, Sequence) or len(acts) == 0:
        raise ValueError("acts 清单不能为空")
    if fps <= 0 or fps > 120:
        raise ValueError(f"非法帧率 fps={fps}")
    if pad_tail_s < 0 or pad_tail_s > MAX_ACT_ROUNDING_GAP_S:
        raise ValueError(
            f"pad_tail_s 必须在 [0, {MAX_ACT_ROUNDING_GAP_S}] 秒内（禁止用 tpad=clone 克隆定格凑时长）：{pad_tail_s}"
        )

    seen_ids: set[str] = set()
    plan: list[dict[str, object]] = []
    for idx, item in enumerate(acts):
        if not isinstance(item, dict):
            raise ValueError(f"acts[{idx}] 必须为对象")
        act_id = str(item.get("id", "")).strip()
        if not act_id:
            raise ValueError(f"acts[{idx}] 缺少非空 id")
        if act_id in seen_ids:
            raise ValueError(f"acts 存在重复 id：{act_id}")
        seen_ids.add(act_id)

        src_raw = str(item.get("src", "")).strip()
        if not src_raw:
            raise ValueError(f"acts[{idx}] ({act_id}) 缺少 src 路径")
        src_path = Path(src_raw)
        if check_files_exist and not src_path.is_file():
            raise FileNotFoundError(f"缺少分幕视频文件：{src_path}")

        try:
            duration = float(item["duration"])
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError(f"acts[{idx}] ({act_id}) 缺少合法 duration") from exc
        if duration <= 0:
            raise ValueError(f"acts[{idx}] ({act_id}) duration 必须大于 0：{duration}")

        vf = f"fps={fps},trim=duration={duration:.6f},setpts=PTS-STARTPTS"
        plan.append({
            "id": act_id,
            "src": str(src_path),
            "duration": round(duration, 6),
            "vf": vf,
            "fps": fps,
            "crf": crf,
        })
    return plan


def normalize_and_concat_acts(
    acts: Sequence[dict[str, object]],
    output_mp4: Path,
    work_dir: Path | None = None,
    *,
    fps: int = 30,
    pad_tail_s: float = 0.0,
    crf: int = 17,
) -> dict[str, object]:
    """Normalize ManimGX VFR clips to exact-duration CFR and concatenate losslessly."""
    plan = build_cfr_concat_plan(acts, fps=fps, pad_tail_s=pad_tail_s, crf=crf, check_files_exist=True)
    output_mp4.parent.mkdir(parents=True, exist_ok=True)
    own_tmp = tempfile.TemporaryDirectory(prefix="stem_acts_", dir=output_mp4.parent) if work_dir is None else None
    eff_work = Path(own_tmp.name) if own_tmp is not None else Path(work_dir)
    eff_work.mkdir(parents=True, exist_ok=True)

    try:
        concat_entries: list[str] = []
        results: list[dict[str, object]] = []
        for entry in plan:
            src_probe = subprocess.run(
                [
                    "ffprobe", "-v", "error",
                    "-show_entries", "format=duration",
                    "-of", "default=nw=1:nk=1",
                    str(entry["src"]),
                ],
                capture_output=True, text=True, check=True,
            )
            src_dur = float(src_probe.stdout.strip())
            target_dur = float(entry["duration"])
            shortfall = target_dur - src_dur
            if shortfall > MAX_ACT_ROUNDING_GAP_S:
                raise ValueError(
                    f"分幕 {entry['id']} 源视频时长 {src_dur:.3f}s 比目标时长 {target_dur:.3f}s 短 {shortfall:.3f}s "
                    f"(> {MAX_ACT_ROUNDING_GAP_S}s 容差)；请修正分幕时间轴，禁止克隆尾帧凑时长"
                )
            vf_str = str(entry["vf"])
            if shortfall > 0:
                # Sub-0.35s VFR frame-boundary rounding only (below 0.40s freeze threshold)
                vf_str = f"tpad=stop_mode=clone:stop_duration={shortfall + (1.0 / fps):.4f},{vf_str}"

            dst = eff_work / f"{entry['id']}.cfr.mp4"
            subprocess.run(
                [
                    "ffmpeg", "-y", "-loglevel", "error",
                    "-i", str(entry["src"]),
                    "-vf", vf_str,
                    "-c:v", "libx264", "-crf", str(crf), "-preset", "veryfast",
                    "-pix_fmt", "yuv420p", "-an",
                    str(dst),
                ],
                check=True,
            )
            probe = subprocess.run(
                [
                    "ffprobe", "-v", "error",
                    "-show_entries", "format=duration",
                    "-of", "default=nw=1:nk=1",
                    str(dst),
                ],
                capture_output=True, text=True, check=True,
            )
            actual = float(probe.stdout.strip())
            concat_entries.append(f"file '{dst.resolve()}'")
            results.append({
                "id": entry["id"],
                "target_duration": target_dur,
                "actual_duration": round(actual, 3),
                "cfr_mp4": str(dst),
            })

        concat_list = eff_work / "acts_concat.txt"
        concat_list.write_text("\n".join(concat_entries) + "\n", encoding="utf-8")
        subprocess.run(
            [
                "ffmpeg", "-y", "-loglevel", "error",
                "-f", "concat", "-safe", "0", "-i", str(concat_list),
                "-c", "copy", "-movflags", "+faststart",
                str(output_mp4),
            ],
            check=True,
        )
        return {"output_mp4": str(output_mp4), "acts": results}
    finally:
        if own_tmp is not None:
            own_tmp.cleanup()


# ---------------------------------------------------------------------------
# 4. Lossless Shell + Central Stage Overlay Filter & Compositor
# ---------------------------------------------------------------------------

def build_overlay_filter(
    *,
    shell_size: tuple[int, int],
    stage_size: tuple[int, int],
    offset: tuple[int, int],
    start_s: float,
    end_s: float,
) -> str:
    """Validate viewport geometry and return exact ffmpeg filter_complex for shell+stage overlay."""
    sw, sh = int(shell_size[0]), int(shell_size[1])
    vw, vh = int(stage_size[0]), int(stage_size[1])
    ox, oy = int(offset[0]), int(offset[1])

    if sw <= 0 or sh <= 0 or vw <= 0 or vh <= 0:
        raise ValueError("壳层与舞台宽高必须为正整数")
    if vw % 2 != 0 or vh % 2 != 0:
        raise ValueError(f"舞台宽高必须为偶数以兼容 yuv420p：{vw}x{vh}")
    if ox < 0 or oy < 0 or ox + vw > sw or oy + vh > sh:
        raise ValueError(
            f"舞台视口越界：offset=({ox},{oy}) + stage=({vw},{vh}) 超出壳层 ({sw},{sh})"
        )
    if start_s < 0 or end_s <= start_s:
        raise ValueError(f"非法叠加时间窗口：start_s={start_s}, end_s={end_s}")

    return (
        f"[1:v]setpts=PTS+{start_s:.3f}/TB[stem_stage];"
        f"[0:v][stem_stage]overlay=x={ox}:y={oy}:"
        f"enable='between(t,{start_s:.3f},{end_s:.3f})':eof_action=pass[vout]"
    )


def _resolve_composite_audio_args(
    audio_path: Path | None,
    profile: str,
    *,
    dry_run: bool,
) -> list[str]:
    """Return `-an`, `-c:a copy` (only for verified 48kHz compliant AAC), or `delivery.audio_args()`."""
    if audio_path is None:
        return ["-an"]
    prof = delivery.PROFILES[profile]
    if prof.strip_audio:
        return ["-an"]
    ext = audio_path.suffix.lower()
    if dry_run:
        if ext in {".m4a", ".aac", ".mp4"}:
            return ["-c:a", "copy"]
        return delivery.audio_args(profile)

    probe = delivery.ffprobe_media(audio_path)
    a = next((s for s in (probe.get("streams") or []) if s.get("codec_type") == "audio"), None)
    if a is None:
        raise ValueError(f"音轨文件中未找到有效音频流：{audio_path}")
    sr = int(a.get("sample_rate") or 0)
    ch = int(a.get("channels") or 1)
    ac_norm = 2 if ch >= 2 else 1
    kbps = round(int(a.get("bit_rate") or 0) / 1000.0, 1) if a.get("bit_rate") else 0.0
    if (
        ext in {".m4a", ".aac", ".mp4"}
        and a.get("codec_name") == "aac"
        and sr == 48000
        and 0 < kbps <= prof.max_audio_kbps
    ):
        return ["-c:a", "copy"]
    return delivery.audio_args(profile, channels=ac_norm)


def composite_hybrid(
    *,
    shell_mp4: Path,
    stage_mp4: Path,
    audio_path: Path | None,
    output_mp4: Path,
    shell_size: tuple[int, int] = (1920, 1080),
    stage_size: tuple[int, int] = (1776, 748),
    offset: tuple[int, int] = (72, 112),
    start_s: float = 0.0,
    end_s: float = 10.0,
    profile: str = "speech",
    fps: float = 30.0,
    duration: float | None = None,
    preset: str = "slow",
    dry_run: bool = False,
) -> dict[str, object]:
    """Build or run the ffmpeg command compositing a ManimGX stage onto a HyperFrames brand shell."""
    if profile not in delivery.PROFILES:
        raise ValueError(f"未知交付档位：{profile}")
    fc = build_overlay_filter(
        shell_size=shell_size,
        stage_size=stage_size,
        offset=offset,
        start_s=start_s,
        end_s=end_s,
    )
    eff_fps = float(fps)
    eff_dur = float(duration) if (duration is not None and duration > 0) else float(end_s)
    if not dry_run:
        if not shell_mp4.is_file():
            raise FileNotFoundError(f"缺少外壳视频：{shell_mp4}")
        if not stage_mp4.is_file():
            raise FileNotFoundError(f"缺少中央舞台视频：{stage_mp4}")
        if audio_path is not None and not audio_path.is_file():
            raise FileNotFoundError(f"缺少音轨文件：{audio_path}")
        sh_probe = delivery.ffprobe_media(shell_mp4)
        sh_v = next((s for s in (sh_probe.get("streams") or []) if s.get("codec_type") == "video"), None)
        if sh_v is not None:
            detected_fps = delivery._detect_fps(sh_v)
            if detected_fps > 0:
                eff_fps = detected_fps
        sh_dur = float((sh_probe.get("format") or {}).get("duration") or 0.0)
        if sh_dur > 0:
            eff_dur = sh_dur

    cmd = ["ffmpeg", "-v", "error", "-y", "-i", str(shell_mp4), "-i", str(stage_mp4)]
    if audio_path is not None:
        cmd += ["-i", str(audio_path)]
    cmd += ["-filter_complex", fc, "-map", "[vout]"]
    if audio_path is not None and not delivery.PROFILES[profile].strip_audio:
        cmd += ["-map", "2:a:0"]
    cmd += delivery.video_args(profile, eff_fps, preset=preset, duration=eff_dur)
    cmd += _resolve_composite_audio_args(audio_path, profile, dry_run=dry_run)
    cmd += [*delivery.mux_args(eff_dur, eff_fps), "-shortest", str(output_mp4)]

    if not dry_run:
        output_mp4.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(cmd, check=True)
    return {
        "filter_complex": fc,
        "command": cmd,
        "output_mp4": str(output_mp4),
        "profile": profile,
        "dry_run": dry_run,
    }


# ---------------------------------------------------------------------------
# 5. Per-speaker lossless tempo tuning & post-metadata moov compaction
# ---------------------------------------------------------------------------

def build_atempo_chain(speed: float) -> str:
    """Build a pitch-preserving FFmpeg atempo filter chain for speeds in [0.5, 4.0].

    Returns empty string when speed is effectively 1.0 (no filter needed).
    """
    import math
    if isinstance(speed, bool) or not isinstance(speed, (int, float)) or not math.isfinite(speed):
        raise ValueError(f"非法语速倍率：{speed}")
    sp = float(speed)
    if sp < 0.5 or sp > 4.0:
        raise ValueError(f"语速倍率超出安全范围 [0.5, 4.0]：{sp}")
    if abs(sp - 1.0) < 1e-4:
        return ""

    stages: list[str] = []
    rem = sp
    while rem > 2.0:
        stages.append("atempo=2.0000")
        rem /= 2.0
    stages.append(f"atempo={rem:.4f}")
    return ",".join(stages)


def tune_voice_tempo(
    src_audio: Path,
    dst_audio: Path,
    *,
    speed: float,
    sample_rate: int = 24000,
    channels: int = 1,
    dry_run: bool = False,
) -> dict[str, object]:
    """Adjust a voice clip's pacing without pitch distortion via FFmpeg atempo."""
    if not str(src_audio).strip() or not str(dst_audio).strip():
        raise ValueError("输入与输出音频路径不能为空")
    if sample_rate <= 0 or channels <= 0:
        raise ValueError(f"非法音频参数：sample_rate={sample_rate}, channels={channels}")
    chain = build_atempo_chain(speed)
    if not dry_run and not src_audio.is_file():
        raise FileNotFoundError(f"缺少源音频文件：{src_audio}")

    cmd = ["ffmpeg", "-v", "error", "-y", "-i", str(src_audio)]
    if chain:
        cmd += ["-af", chain]
    cmd += ["-ar", str(sample_rate), "-ac", str(channels), "-c:a", "pcm_s16le", str(dst_audio)]

    if not dry_run:
        dst_audio.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(cmd, check=True)
    return {
        "src": str(src_audio),
        "dst": str(dst_audio),
        "speed": round(float(speed), 4),
        "atempo_chain": chain,
        "command": cmd,
        "dry_run": dry_run,
    }


def compact_mp4_moov(
    src_mp4: Path,
    dst_mp4: Path,
    *,
    chunk_duration_us: int = 500000,
    dry_run: bool = False,
) -> dict[str, object]:
    """Losslessly remux an MP4 with chunked interleaving so the faststart moov atom stays compact.

    Preserves all container metadata tags (`-map_metadata 0 -movflags +faststart+use_metadata_tags`).
    Supports in-place compaction (`src_mp4 == dst_mp4`) via atomic temp file swap.
    """
    if not str(src_mp4).strip() or not str(dst_mp4).strip():
        raise ValueError("输入与输出视频路径不能为空")
    if isinstance(chunk_duration_us, bool) or not isinstance(chunk_duration_us, int) or chunk_duration_us < 100000 or chunk_duration_us > 10000000:
        raise ValueError(f"chunk_duration_us 必须在 [100000, 10000000] 微秒内：{chunk_duration_us}")
    if not dry_run and not src_mp4.is_file():
        raise FileNotFoundError(f"缺少待整理的视频文件：{src_mp4}")

    in_place = src_mp4.resolve() == dst_mp4.resolve() if not dry_run else (str(src_mp4) == str(dst_mp4))
    target = dst_mp4.with_suffix(".moovtmp.mp4") if in_place else dst_mp4
    cmd = [
        "ffmpeg", "-v", "error", "-y",
        "-i", str(src_mp4),
        "-c", "copy",
        "-map_metadata", "0",
        "-movflags", "+faststart+use_metadata_tags",
        "-chunk_duration", str(chunk_duration_us),
        str(target),
    ]
    if not dry_run:
        dst_mp4.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(cmd, check=True)
        if in_place:
            target.replace(dst_mp4)
    return {
        "src": str(src_mp4),
        "dst": str(dst_mp4),
        "chunk_duration_us": chunk_duration_us,
        "in_place": in_place,
        "command": cmd,
        "dry_run": dry_run,
    }


# ---------------------------------------------------------------------------
# 6. CLI Entrypoint
# ---------------------------------------------------------------------------

def _parse_size(raw: str) -> tuple[int, int]:
    parts = raw.lower().split("x")
    if len(parts) != 2:
        raise argparse.ArgumentTypeError(f"尺寸格式应为 WxH：{raw}")
    return int(parts[0]), int(parts[1])


def _parse_offset(raw: str) -> tuple[int, int]:
    parts = raw.split(",")
    if len(parts) != 2:
        raise argparse.ArgumentTypeError(f"偏移格式应为 X,Y：{raw}")
    return int(parts[0]), int(parts[1])


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Hybrid STEM video gates and compositing helpers.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_lint = sub.add_parser("lint-unicode", help="Reject bare Unicode superscripts/subscripts in HTML/SVG/JSON.")
    p_lint.add_argument("files", nargs="+", help="One or more UTF-8 source files to inspect.")

    p_tok = sub.add_parser("tokenize-math", help="Split mixed text + Unicode math into offline KaTeX tokens.")
    p_tok.add_argument("text", help="Input prose or subtitle string.")

    p_insp = sub.add_parser("check-inspect", help="Gate a ManimGX inspect/render log for 2D layout collisions.")
    p_insp.add_argument("log_file", help="Path to saved stdout/stderr log, or '-' for stdin.")
    p_insp.add_argument("--strict-single-stroke", action="store_true", help="Do not ignore single-stroke CJK height notices.")

    p_cat = sub.add_parser("concat-acts", help="Normalize VFR ManimGX act clips to CFR and concatenate.")
    p_cat.add_argument("manifest", help="JSON file with list of {id, src, duration}.")
    p_cat.add_argument("-o", "--output", "--out", dest="output", required=True, help="Output merged central stage MP4.")
    p_cat.add_argument("--work-dir", default=None, help="Optional directory for normalized CFR act clips.")
    p_cat.add_argument("--fps", type=int, default=30)
    p_cat.add_argument("--dry-run", action="store_true")

    p_comp = sub.add_parser("composite", help="Overlay central ManimGX stage onto HyperFrames brand shell.")
    p_comp.add_argument("--shell", required=True, help="Brand shell MP4 (e.g. 1920x1080).")
    p_comp.add_argument("--stage", required=True, help="Central STEM stage MP4 (e.g. 1776x748).")
    p_comp.add_argument("--audio", help="Optional normalized WAV/AAC/M4A audio track.")
    p_comp.add_argument("-o", "--output", "--out", dest="output", required=True, help="Output composite MP4.")
    p_comp.add_argument("--shell-size", type=_parse_size, default=(1920, 1080))
    p_comp.add_argument("--stage-size", type=_parse_size, default=(1776, 748))
    p_comp.add_argument("--offset", type=_parse_offset, default=(72, 112))
    p_comp.add_argument("--x", type=int, default=None, help="Optional X offset overriding --offset.")
    p_comp.add_argument("--y", type=int, default=None, help="Optional Y offset overriding --offset.")
    p_comp.add_argument("--start", type=float, default=0.0, help="Stage start time (s) on shell timeline.")
    p_comp.add_argument("--end", type=float, default=None, help="Stage end time (s) on shell timeline.")
    p_comp.add_argument("--profile", choices=sorted(delivery.PROFILES), default="speech")
    p_comp.add_argument("--preset", choices=("fast", "medium", "slow"), default="slow")
    p_comp.add_argument("--dry-run", action="store_true")

    p_tempo = sub.add_parser("tune-tempo", help="Adjust per-speaker voice pacing losslessly via FFmpeg atempo.")
    p_tempo.add_argument("src", help="Source voice WAV/audio path.")
    p_tempo.add_argument("-o", "--output", required=True, help="Output tuned WAV path.")
    p_tempo.add_argument("--speed", type=float, required=True, help="Playback speed multiplier in [0.5, 4.0] (e.g. 1.15).")
    p_tempo.add_argument("--sample-rate", type=int, default=24000)
    p_tempo.add_argument("--channels", type=int, default=1)
    p_tempo.add_argument("--dry-run", action="store_true")

    p_moov = sub.add_parser("compact-moov", help="Losslessly remux MP4 with chunked interleaving for compact faststart moov.")
    p_moov.add_argument("src", help="Source MP4 path.")
    p_moov.add_argument("-o", "--output", required=True, help="Output MP4 path (may equal src for atomic in-place).")
    p_moov.add_argument("--chunk-us", type=int, default=500000, help="Interleaving chunk duration in microseconds (default 500000).")
    p_moov.add_argument("--dry-run", action="store_true")

    args = parser.parse_args(argv)
    try:
        if args.cmd == "lint-unicode":
            report = []
            for f in args.files:
                p = Path(f)
                if not p.is_file():
                    raise FileNotFoundError(f"文件不存在：{p}")
                hits = check_unicode_math_scripts(p.read_text(encoding="utf-8"))
                report.append({
                    "file": str(p),
                    "ok": len(hits) == 0,
                    "findings": [h.__dict__ for h in hits],
                })
            ok = all(r["ok"] for r in report)
            print(json.dumps({"ok": ok, "files": report}, ensure_ascii=False, indent=2))
            return 0 if ok else 1

        if args.cmd == "tokenize-math":
            if not args.text.strip():
                raise ValueError("输入文本不能为空")
            print(json.dumps(tokenize_math_text(args.text), ensure_ascii=False, indent=2))
            return 0

        if args.cmd == "check-inspect":
            raw = sys.stdin.read() if args.log_file == "-" else Path(args.log_file).read_text(encoding="utf-8")
            res = check_manimgx_layout_output(raw, ignore_single_stroke_cjk=not args.strict_single_stroke)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0 if res["ok"] else 1

        if args.cmd == "concat-acts":
            acts_data = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
            if isinstance(acts_data, dict) and "acts" in acts_data:
                acts_data = acts_data["acts"]
            if args.dry_run:
                plan = build_cfr_concat_plan(acts_data, fps=args.fps, check_files_exist=False)
                print(json.dumps({"dry_run": True, "acts": plan}, ensure_ascii=False, indent=2))
                return 0
            wdir = Path(args.work_dir) if args.work_dir else None
            res = normalize_and_concat_acts(acts_data, Path(args.output), wdir, fps=args.fps)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0

        if args.cmd == "composite":
            eff_offset = (
                args.x if args.x is not None else args.offset[0],
                args.y if args.y is not None else args.offset[1],
            )
            eff_end = args.end
            if eff_end is None:
                if args.dry_run:
                    raise ValueError("--dry-run 模式下必须提供 --end")
                sh_p = delivery.ffprobe_media(Path(args.shell))
                eff_end = float((sh_p.get("format") or {}).get("duration") or 0.0)
            res = composite_hybrid(
                shell_mp4=Path(args.shell),
                stage_mp4=Path(args.stage),
                audio_path=Path(args.audio) if args.audio else None,
                output_mp4=Path(args.output),
                shell_size=args.shell_size,
                stage_size=args.stage_size,
                offset=eff_offset,
                start_s=args.start,
                end_s=float(eff_end),
                profile=args.profile,
                preset=args.preset,
                dry_run=args.dry_run,
            )
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0

        if args.cmd == "tune-tempo":
            res = tune_voice_tempo(
                Path(args.src),
                Path(args.output),
                speed=args.speed,
                sample_rate=args.sample_rate,
                channels=args.channels,
                dry_run=args.dry_run,
            )
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0

        if args.cmd == "compact-moov":
            res = compact_mp4_moov(
                Path(args.src),
                Path(args.output),
                chunk_duration_us=args.chunk_us,
                dry_run=args.dry_run,
            )
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0
    except (ValueError, FileNotFoundError, OSError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
