#!/usr/bin/env python3
"""成片测量适配器：把本仓 timeline.json 翻译给 vendor 的 qa_video.py，并按本仓口径出中文结论。

用法：
  python3 scripts/qa_delivery.py final.mp4 [--timeline timeline.json] [--platform douyin|shipinhao|xhs|…]
                                 --out 工程/qa [--profile-dir 目录] [--json]

vendor 脚本只通过子进程调用，不 import、不修改。响度是否达标由本脚本自己判定；
冻结段与切点只给提示。退出码：1 = 响度不达标；2 = vendor 没有生成 report.json 或输入有误；其余 0。
适配器只用标准库（numpy、Pillow 只由 vendor 使用）。
"""
import argparse
import json
import math
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "scripts" / "vendor" / "video-director" / "qa_video.py"

DEFAULT_LUFS = -16.0          # 没有 profile 且未指定信息流短视频平台时的通用/课程默认目标（对齐 standards.md）
PLATFORM_DEFAULT_LUFS = {"shipinhao": -16.0, "bilibili": -16.0, "youtube": -14.0, "douyin": -14.0, "xhs": -14.0}
STRICT_2PCT_DUP_RATIO = 0.02
DEFAULT_TRUE_PEAK_MAX = -1.0  # 真峰值上限：AAC 编码会抬高峰值，留 1 dB 余量防削波
SILENT_LUFS = -70.0            # ebur128 的绝对门限：低于它视为静音轨
LOUDNESS_TOLERANCE_LU = 1.0   # ±1 LU：平台响度归一的常见容差，见 references/standards.md
HOLD_OVERLAP_RATIO = 0.5      # 与 reads 重叠达到冻结段一半以上 = 设计停留
REVIEW_SECS = 3.0             # 非设计停留且 >= 3 秒 = 待查
CUT_MERGE_FRAMES = 2          # 相邻间隔 <= 2 帧的检出切点合并为一次
CUT_MATCH_FRAMES = 3          # 与计划切点相差在 3 帧以内算对上
_NON_PLATFORM_KEYS = {"true_peak_max", "normalize_true_peak", "default"}


# ---------------------------------------------------------------- 目标解析

def load_profile(profile_dir=None):
    sys.path.insert(0, str(ROOT))
    from setup import profile  # setup.py 的 main 受 __name__ 保护，import 不会执行
    return profile(profile_dir)


def canon_platform(name):
    """与 check_brief 共用平台别名：「视频号」→ shipinhao；认不出的原样小写。"""
    from check_brief import canon_platform as canon
    return canon(name)


def resolve_targets(configuration, platform=None):
    """返回 {platform, target_lufs, true_peak_max, source}。"""
    platform = canon_platform(platform)
    loud = {}
    if isinstance(configuration, dict):
        delivery = configuration.get("delivery")
        if isinstance(delivery, dict) and isinstance(delivery.get("loudness"), dict):
            loud = delivery["loudness"]

    def num(key):
        v = loud.get(key)
        return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None

    tp = num("true_peak_max")
    tp = DEFAULT_TRUE_PEAK_MAX if tp is None else tp
    if platform and platform not in _NON_PLATFORM_KEYS and num(platform) is not None:
        return {"platform": platform, "target_lufs": num(platform), "true_peak_max": tp,
                "source": f"profile 平台 {platform}"}
    if num("default") is not None:
        why = f"平台 {platform} 不在 profile 中，" if platform else "未指定平台，"
        return {"platform": platform, "target_lufs": num("default"), "true_peak_max": tp,
                "source": why + "使用 profile 的 default"}
    if platform and platform in PLATFORM_DEFAULT_LUFS:
        return {"platform": platform, "target_lufs": PLATFORM_DEFAULT_LUFS[platform], "true_peak_max": tp,
                "source": f"无 profile 响度配置，使用平台默认 {platform} ({PLATFORM_DEFAULT_LUFS[platform]:g} LUFS)"}
    return {"platform": platform, "target_lufs": DEFAULT_LUFS, "true_peak_max": tp,
            "source": "无 profile 响度配置，使用通用默认 -16 LUFS"}


def judge_loudness(measured_lufs, measured_tp, target, tp_max):
    """返回 (是否达标, 原因列表)。"""
    reasons = []
    if measured_lufs is None or not math.isfinite(measured_lufs):
        reasons.append("整合响度无法测得（可能全程无声）")
    elif abs(measured_lufs - target) > LOUDNESS_TOLERANCE_LU:
        reasons.append(f"整合响度 {measured_lufs:.1f} LUFS 偏离目标 {target:g} 超过 ±{LOUDNESS_TOLERANCE_LU:g} LU")
    if measured_tp is None or not math.isfinite(measured_tp):
        reasons.append("真峰值无法测得")
    elif measured_tp > tp_max:
        reasons.append(f"真峰值 {measured_tp:.1f} dBTP 高于上限 {tp_max:g}")
    return (not reasons), reasons


# ---------------------------------------------------------------- 时间线翻译

def _num(v):
    return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def read_plan(timeline):
    """从本仓 timeline.json 或 production_plan.json 取出计划切点、节拍、reads 与音频需求。"""
    # Support unified integer-frame `sansheng-video/production-plan/v1` natively!
    if isinstance(timeline, dict) and timeline.get("schema") == "sansheng-video/production-plan/v1":
        clk = timeline.get("clock") or {}
        fps = float(clk.get("fps_num") or 30) / max(1.0, float(clk.get("fps_den") or 1))
        raw_shots = [s for s in timeline.get("shots", []) if isinstance(s, dict) and isinstance(s.get("range"), list) and len(s["range"]) == 2]
        raw_shots.sort(key=lambda s: s["range"][0])
        end_s = max((float(s["range"][1]) / fps for s in raw_shots), default=0.0)
        bounds = sorted({round(float(v) / fps, 4) for s in raw_shots for v in s["range"] if (float(v) / fps) > 1e-6 and (float(v) / fps) < end_s - 1e-6})
        beats = sorted({round(float(s["range"][0]) / fps, 4) for s in raw_shots})
        req_audio = any(str(s.get("sound_mode") or "supplement") != "quiet" for s in raw_shots)
        return {"cuts": bounds, "beats": beats, "reads": [], "requires_audio": req_audio}

    shots = [s for s in timeline.get("shots", []) if isinstance(s, dict)
             and _num(s.get("start")) is not None and _num(s.get("end")) is not None]
    shots.sort(key=lambda s: s["start"])
    end = max((float(s["end"]) for s in shots), default=0.0)
    bounds = sorted({float(v) for s in shots for v in (s["start"], s["end"])
                     if v > 1e-6 and v < end - 1e-6})
    beats = sorted({float(s["start"]) for s in shots})
    reads = []
    for s in shots:
        for r in s.get("reads", []) or []:
            a, b = _num(r.get("start")), _num(r.get("end"))
            if a is not None and b is not None and b > a:
                reads.append((a, b))
    reads.sort()
    return {"cuts": bounds, "beats": beats, "reads": reads,
            "requires_audio": timeline.get("requires_audio") is True}


def vendor_timeline(plan):
    # quiet 只表示「不加场景声音」，对白和整片配乐照常存在，不当作静音段交给 vendor。
    return {"scenes": [{"id": f"shot{i}", "start": b} for i, b in enumerate(plan["beats"])],
            "cuts": plan["cuts"]}


# ---------------------------------------------------------------- 冻结段与切点

def _overlap(a, b, reads):
    """[a,b] 与 reads 并集的重叠长度。"""
    merged = []
    for s, e in sorted(reads):
        if merged and s <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    return sum(max(0.0, min(b, e) - max(a, s)) for s, e in merged)


def classify_frozen(frozen, reads):
    out = {"design_hold": [], "review": [], "short_pause": []}
    for fr in frozen:
        a, b = float(fr["from"]), float(fr["to"])
        length = b - a
        item = {"from": a, "to": b, "secs": round(length, 2), "to_end": bool(fr.get("to_end"))}
        if length > 0 and _overlap(a, b, reads) >= HOLD_OVERLAP_RATIO * length - 1e-9:
            out["design_hold"].append(item)
        elif length >= REVIEW_SECS:
            out["review"].append(item)
        else:
            out["short_pause"].append(item)
    return out


def merge_cuts(cuts, fps):
    """相邻间隔 <= 2 帧的合并为一次，取这一串的第一个时刻。"""
    gap = CUT_MERGE_FRAMES / fps + 1e-3
    merged = []
    last = None
    for t in sorted(float(c) for c in cuts):
        if last is not None and t - last <= gap:
            last = t
            continue
        merged.append(t)
        last = t
    return merged


def compare_cuts(detected, planned, fps):
    tol = CUT_MATCH_FRAMES / fps + 1e-3
    free = list(detected)
    matched, missing = [], []
    for p in planned:
        near = min(free, key=lambda c: abs(c - p), default=None)
        if near is not None and abs(near - p) <= tol:
            matched.append({"planned": p, "detected": near, "err_frames": round((near - p) * fps, 2)})
            free.remove(near)
        else:
            missing.append(p)
    return {"matched": matched, "missing": missing, "extra": free}


# ---------------------------------------------------------------- 主流程

def _fmt_range(item):
    tail = "（到片尾）" if item.get("to_end") else ""
    return f"{item['from']:.2f}–{item['to']:.2f} 秒（{item['secs']:.2f} 秒）{tail}"


def _jnum(v):
    if isinstance(v, float) and not math.isfinite(v):
        return str(v)
    return v


def measure_cadence_stutter(
    video: Path,
    *,
    duration_s: float | None = None,
    max_dup_ratio: float = 0.08,
    dup_pixel_threshold: float = 0.08,
    timeline_raw: dict | None = None,
) -> dict:
    """Detect four-quadrant motion smoothness defects across full video or timeline shots via qa_motion:
      - HARD_DUP_STUTTER (periodic duplicate frames in moving windows, e.g. 24->30 bare fps=30)
      - BLEND_GHOST_JUDDER (linear cross-fade ghosting from `minterpolate=mi_mode=blend`)
      - TAIL_OR_MID_FREEZE (>=0.4s digital clone freeze inside or at the end of a moving shot)
      - ZOOMPAN_STAIRCASE_JITTER (integer-pixel staircase shaking on still-image zooms)
    """
    p = Path(video)
    if not p.is_file() or p.stat().st_size == 0:
        return {"checked": False, "stutter_detected": True, "max_moving_dup_ratio": 1.0,
                "issues": [{"shot_id": "*", "code": "MISSING_OR_EMPTY_VIDEO", "detail": str(p)}],
                "issue_codes": ["MISSING_OR_EMPTY_VIDEO"],
                "windows": [], "reason": f"MISSING_OR_EMPTY_VIDEO: {p}"}
    try:
        import numpy as np  # noqa: F401
    except ImportError:
        return {"checked": False, "stutter_detected": False, "max_moving_dup_ratio": 0.0,
                "issues": [], "issue_codes": [],
                "windows": [], "reason": "numpy unavailable; cadence check skipped"}

    if duration_s is None or duration_s <= 0:
        pr = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", str(p)],
            capture_output=True, text=True,
        )
        try:
            duration_s = float(pr.stdout.strip())
        except ValueError:
            return {"checked": False, "stutter_detected": True, "max_moving_dup_ratio": 1.0,
                    "issues": [{"shot_id": "*", "code": "FFPROBE_DURATION_FAILED", "detail": str(p)}],
                    "issue_codes": ["FFPROBE_DURATION_FAILED"],
                    "windows": [], "reason": "FFPROBE_DURATION_FAILED"}

    if duration_s < 0.4:
        return {"checked": False, "stutter_detected": False, "max_moving_dup_ratio": 0.0,
                "issues": [], "issue_codes": [],
                "windows": [], "reason": f"clip shorter than 0.4s ({duration_s:.2f}s)"}

    if str(ROOT / "scripts") not in sys.path:
        sys.path.insert(0, str(ROOT / "scripts"))
    import qa_motion

    res = qa_motion.audit_video_motion(
        p,
        timeline=timeline_raw,
        max_dup_ratio=max_dup_ratio,
        dup_thresh=max(0.08, dup_pixel_threshold),
    )
    if not res.get("checked") and not res.get("ok"):
        return {
            "checked": False,
            "stutter_detected": True,
            "max_moving_dup_ratio": 1.0,
            "issues": res.get("issues", []),
            "issue_codes": [i["code"] for i in res.get("issues", [])],
            "windows": [],
            "reason": "; ".join(f"{i['code']}: {i['detail']}" for i in res.get("issues", [])) or "DECODE_FAILED",
        }

    windows = []
    worst_moving_dup = 0.0
    stutter_windows = 0
    for sh in res.get("shots", []):
        is_moving = float(sh.get("p90", 0.0)) > 0.35
        dup_r = float(sh.get("interleaved_dup_ratio", 0.0))
        if is_moving:
            worst_moving_dup = max(worst_moving_dup, dup_r)
        sh_issues = sh.get("issues") or []
        if sh_issues:
            stutter_windows += 1
        windows.append({
            "shot_id": sh.get("shot_id"),
            "start_s": sh.get("t0", 0.0),
            "span_s": round(max(0.0, float(sh.get("t1", 0.0)) - float(sh.get("t0", 0.0))), 2),
            "frames": sh.get("frames", 0),
            "dup_ratio": round(dup_r, 4),
            "moving_window": is_moving,
            "stutter": len(sh_issues) > 0,
            "issues": sh_issues,
        })

    issues = res.get("issues") or []
    codes = sorted({i["code"] for i in issues})
    return {
        "checked": len(windows) > 0,
        "stutter_detected": len(issues) > 0,
        "max_dup_ratio_limit": max_dup_ratio,
        "max_moving_dup_ratio": round(worst_moving_dup, 4),
        "stutter_windows": stutter_windows,
        "issues": issues,
        "issue_codes": codes,
        "windows": windows,
        "reason": (
            f"MOTION_DEFECT_DETECTED ({','.join(codes)}): "
            + "; ".join(f"{i['shot_id']}:{i['code']}({i['detail']})" for i in issues[:4])
            if issues else ""
        ),
    }


def export_bookends_preview_sheet(
    video: Path,
    out_dir: Path,
    *,
    duration_s: float,
    preview_sec: float = 2.2,
    first_beat_s: float | None = None,
) -> str | None:
    """Export high-readability 960px-wide bookend & resting-preview inspection sheet (`bookends_sheet.jpg`).

    Covers opening frame (0.0s), explicit disclosure window (0.6s), player resting preview timestamp
    (e.g. `#t=2.2`), first content beat, and closing credits frame so bumper/preview ghosting is never
    hidden outside body beat sampling or downscaled away in 360px hook thumbnails.
    """
    if duration_s <= 0:
        return None
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        return None

    cand_times: list[tuple[str, float]] = [("open_0.0s", 0.0)]
    if duration_s >= 0.9:
        cand_times.append(("disclosure_0.6s", 0.6))
    if 0.05 < preview_sec < duration_s - 0.05:
        cand_times.append((f"preview_{preview_sec:.2f}s", float(preview_sec)))
    if first_beat_s is not None and 0.2 < first_beat_s < duration_s - 0.1:
        cand_times.append((f"first_beat_{first_beat_s:.2f}s", float(first_beat_s)))
    if duration_s >= 3.5:
        cand_times.append((f"closing_{max(0.0, duration_s - 2.5):.2f}s", max(0.0, duration_s - 2.5)))

    picked: list[tuple[str, float]] = []
    for label, ts in cand_times:
        if all(abs(ts - prev_t) >= 0.18 for _, prev_t in picked):
            picked.append((label, ts))

    tiles: list[Any] = []
    with tempfile.TemporaryDirectory(prefix="qa_bookends_") as td:
        for idx, (label, ts) in enumerate(picked):
            fp = Path(td) / f"bk_{idx}.jpg"
            pr = subprocess.run(
                [
                    "ffmpeg", "-y", "-v", "error", "-ss", f"{ts:.3f}", "-i", str(video),
                    "-frames:v", "1", "-vf", "scale='min(960,iw)':-2", "-q:v", "2", str(fp),
                ],
                capture_output=True,
            )
            if pr.returncode == 0 and fp.is_file() and fp.stat().st_size > 0:
                im = Image.open(fp).convert("RGB")
                d = ImageDraw.Draw(im)
                tag = f"{label} (@{ts:.2f}s)"
                d.rectangle([0, 0, min(im.width, len(tag) * 8 + 16), 24], fill=(0, 0, 0))
                d.text((6, 5), tag, fill=(255, 255, 190))
                tiles.append(im)

    if not tiles:
        return None
    tw, th = tiles[0].size
    cols = min(2, len(tiles))
    rows = (len(tiles) + cols - 1) // cols
    sheet_im = Image.new("RGB", (tw * cols, th * rows), (18, 22, 20))
    for idx, tile in enumerate(tiles):
        if tile.size != (tw, th):
            tile = tile.resize((tw, th))
        sheet_im.paste(tile, ((idx % cols) * tw, (idx // cols) * th))
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "bookends_sheet.jpg"
    sheet_im.save(out_path, quality=90)
    return str(out_path)


def build_summary_md(s):
    L = ["# 成片测量摘要", "", f"文件：{s['video']}", ""]
    ld = s["loudness"]
    L += ["## 平台与响度目标", ""]
    L.append(f"- 平台：{s['platform'] or '未指定'}；目标 {ld['target_lufs']:g} LUFS（±{LOUDNESS_TOLERANCE_LU:g} LU），"
             f"真峰值上限 {ld['true_peak_max']:g} dBTP（{ld['source']}）")
    if ld["measured_lufs"] is None and ld["measured_true_peak"] is None:
        L.append("- 实测：成片没有音轨，未测响度" + ("" if not ld["ok"] else "（无声作品，不判不达标）"))
    else:
        L.append(f"- 实测：整合响度 {ld['measured_lufs']} LUFS，真峰值 {ld['measured_true_peak']} dBTP")
    L.append("- 结论：" + ("响度达标" if ld["ok"] else "响度不达标：" + "；".join(ld["reasons"])))
    for n in ld.get("notices", []):
        L.append(f"- 提示：{n}")
    L += ["", "## 冻结段", ""]
    fz = s["frozen"]
    for key, title in (("design_hold", "设计停留（落在 reads 区间内）"),
                       ("review", "待查（不在 reads 内且 ≥3 秒）"),
                       ("short_pause", "短停顿（仅供参考）")):
        L.append(f"- {title}：" + ("无" if not fz[key] else "；".join(_fmt_range(i) for i in fz[key])))
    L += ["", "## 切点比对", ""]
    c = s["cuts"]
    if c["planned"] is None:
        L.append(f"- 未提供时间线，不比对计划切点。检出切点（合并后）：{c['detected'] or '无'}")
    else:
        L.append(f"- 计划 {len(c['planned'])} 个，检出（合并后）{len(c['detected'])} 个，对上 {len(c['matched'])} 个")
        L.append("- 缺失（计划有、成片没检出）：" + (", ".join(f"{t:.2f}" for t in c["missing"]) or "无"))
        L.append("- 多出（成片检出、计划没有）：" + (", ".join(f"{t:.2f}" for t in c["extra"]) or "无"))
        L.append("- 以上均为提示，不影响退出码。只对硬切的片子有参考价值：代码动画的镜头之间多是渐变或连续运动，"
                 "画面变化常落在镜头边界之后，对不上属正常，不要为此改时间线")
    L += ["", "## 联系表", ""]
    uses = {"hook": "0–3 秒每 0.5 秒一帧，看静音开头能不能看懂这是什么、要做什么",
            "bookends": "片头显式标窗、播放器默认停留预览帧与片尾署名高清抽帧（960px 宽，排查二次叠字重影与头尾漏抽）",
            "phone": "每秒一帧缩成手机宽度，看字在手机上是否看得清",
            "beats": "每个节拍点后取一帧，逐段看每段画面"}
    for k in ("hook", "bookends", "phone", "beats"):
        L.append(f"- {s['sheets'].get(k) or '（未生成）'}：{uses[k]}")
    if s.get("unit_check") is not None:
        uc = s["unit_check"]
        L += ["", "## 单元来源与一致性门禁", ""]
        if uc.get("ok"):
            L.append(f"- 结论：通过（已校验 {uc.get('checked_clips', 0)} 条已选镜头，来源家族、SHA-256 与媒体指纹一致）")
        else:
            errs = "; ".join(f"{e.get('key', '?')}:{e.get('code')}" for e in uc.get("errors", []))
            L.append(f"- 结论：不通过（{errs or 'unit check failed'}）")
    if s.get("cadence") is not None:
        cd = s["cadence"]
        L += ["", "## 流畅度与运动异常遥测", ""]
        if not cd.get("checked"):
            L.append(f"- 状态：未检测（{cd.get('reason') or 'skipped'}）")
        elif cd.get("stutter_detected"):
            codes = ", ".join(cd.get("issue_codes") or ["HARD_DUP_STUTTER"])
            L.append(
                f"- 结论：**检出运动卡顿或异常**（类型 `{codes}`；最大运动窗交错重复帧占比 "
                f"{cd.get('max_moving_dup_ratio', 0)*100:.1f}%；详情：{cd.get('reason')}）"
            )
        else:
            L.append(f"- 结论：流畅（全片中心 ROI 无硬复制、无混合重影、无短定格、无推近阶梯；最大交错重复帧占比 {cd.get('max_moving_dup_ratio', 0)*100:.1f}%）")
    L += ["", f"原始报告：{s['report_md']}、{s['report_json']}", ""]
    return "\n".join(L)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video")
    ap.add_argument("--timeline")
    ap.add_argument("--platform")
    ap.add_argument("--out", required=True, help="测量输出目录，放在工程里，如 PROJECT/qa")
    ap.add_argument("--profile-dir")
    ap.add_argument("--unit-dir", help="可选单元目录（含 unit.json）；存在时一并执行来源家族与 SHA-256 校验")
    ap.add_argument("--fail-on-stutter", action="store_true", help="检出运动段周期性重复帧卡顿（如 24→30fps 硬复制）时返回非零退出码")
    ap.add_argument("--max-dup-ratio", type=float, default=None, help="运动窗允许的最大重复帧占比（默认 0.08，或读取 profile delivery.max_dup_ratio）")
    ap.add_argument("--strict-2pct", action="store_true", help="启用严格流畅度门禁（运动窗允许重复帧占比 <= 2%%，即 max_dup_ratio=0.02）")
    ap.add_argument("--preview-sec", type=float, default=2.2, help="播放器默认静止预览秒数（如 #t=2.2），一并打入 bookends_sheet.jpg 高清复核")
    ap.add_argument("--json", action="store_true", help="标准输出打印 summary.json")
    args = ap.parse_args(argv)

    video = Path(args.video)
    if not video.is_file():
        print(f"找不到成片：{video}", file=sys.stderr)
        return 2
    try:
        prof = load_profile(args.profile_dir)
    except (OSError, ValueError) as exc:
        print(f"profile 读取失败：{exc}", file=sys.stderr)
        return 2
    prof_cfg = prof["configuration"] if prof else None
    targets = resolve_targets(prof_cfg, args.platform)
    prof_dup = ((prof_cfg or {}).get("delivery") or {}).get("max_dup_ratio")
    if args.strict_2pct:
        eff_max_dup_ratio = STRICT_2PCT_DUP_RATIO
    elif args.max_dup_ratio is not None:
        eff_max_dup_ratio = float(args.max_dup_ratio)
    elif isinstance(prof_dup, (int, float)) and not isinstance(prof_dup, bool) and 0 < float(prof_dup) <= 1.0:
        eff_max_dup_ratio = float(prof_dup)
    else:
        eff_max_dup_ratio = 0.08

    plan = None
    timeline_raw = None
    if args.timeline:
        try:
            timeline_raw = json.loads(Path(args.timeline).read_text())
            plan = read_plan(timeline_raw)
        except (OSError, ValueError) as exc:
            print(f"时间线读取失败：{exc}", file=sys.stderr)
            return 2

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for stale in ("report.json", "report.md"):
        (out / stale).unlink(missing_ok=True)

    with tempfile.TemporaryDirectory(prefix="qa_delivery_") as tmp:
        cmd = [sys.executable, str(VENDOR), str(video), "--out", str(out),
               "--lufs", str(targets["target_lufs"]), "--tp", str(targets["true_peak_max"])]
        if plan:
            tl = Path(tmp) / "timeline.json"
            tl.write_text(json.dumps(vendor_timeline(plan)))
            cmd += ["--beats", str(tl)]
        proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                              errors="replace")
    rj = out / "report.json"
    if not rj.is_file():
        tail = "\n".join(proc.stderr.strip().splitlines()[-15:])
        print("vendor 没有生成 report.json，测量失败。stderr 末尾：\n" + tail, file=sys.stderr)
        return 2
    report = json.loads(rj.read_text())

    fps = float(report["info"]["fps"])
    aud = report.get("audio")
    lufs = aud.get("lufs") if aud else None
    tp = aud.get("true_peak") if aud else None
    notices = []
    silent_track = aud is not None and (lufs is None or not math.isfinite(lufs) or lufs <= SILENT_LUFS)
    if aud is None or (silent_track and plan and not plan["requires_audio"]):
        # 无音轨（或只有静音轨）只有在时间线声明有声时才是缺陷；无声作品照常通过。
        if plan and plan["requires_audio"]:
            ok, reasons = False, ["时间线声明有声（requires_audio: true），成片却没有音轨"]
        else:
            ok, reasons = True, []
        if aud is not None:
            notices.append("时间线声明无声，成片带了一条静音轨；不影响判定，可在交付前去掉")
    else:
        ok, reasons = judge_loudness(lufs, tp, targets["target_lufs"], targets["true_peak_max"])

    reads = plan["reads"] if plan else []
    frozen = classify_frozen(report["picture"]["frozen"], reads)
    detected = merge_cuts(report["picture"]["cuts"], fps)
    cuts = {"detected": detected, "planned": plan["cuts"] if plan else None,
            "matched": [], "missing": [], "extra": []}
    if plan:
        cuts.update(compare_cuts(detected, plan["cuts"], fps))

    unit_check = None
    unit_dir = Path(args.unit_dir) if args.unit_dir else (video.parent if (video.parent / "unit.json").is_file() else None)
    if unit_dir is not None:
        sys.path.insert(0, str(ROOT / "scripts"))
        import unitctl
        try:
            unit_check = unitctl.check_unit(unit_dir)
        except (OSError, ValueError) as exc:
            unit_check = {"ok": False, "checked_clips": 0, "errors": [{"code": "unit_load_failed", "message": str(exc)}], "warnings": []}

    dur_s = float(report["info"].get("duration") or 0.0) or None
    first_beat = next((b for b in (plan["beats"] if plan else []) if b > 0.25), None)
    bookends_sheet = export_bookends_preview_sheet(
        video, out, duration_s=float(dur_s or 0.0), preview_sec=float(args.preview_sec), first_beat_s=first_beat
    )
    sheets_map = dict(report.get("sheets", {}))
    if bookends_sheet:
        sheets_map["bookends"] = bookends_sheet
    cadence = measure_cadence_stutter(video, duration_s=dur_s, max_dup_ratio=eff_max_dup_ratio, timeline_raw=timeline_raw)
    cadence_ok = (not args.fail_on_stutter) or (not cadence.get("stutter_detected"))

    unit_ok = True if unit_check is None else bool(unit_check.get("ok"))
    all_ok = ok and unit_ok and cadence_ok
    if all_ok:
        status_str = "loudness_ok"
    elif not cadence_ok:
        status_str = "cadence_stutter_failed"
    elif not ok and not unit_ok:
        status_str = "loudness_and_unit_failed"
    elif not unit_ok:
        status_str = "unit_provenance_failed"
    else:
        status_str = "loudness_failed"

    summary = {
        "status": status_str,
        "video": str(video), "platform": args.platform, "fps": fps,
        "loudness": {**targets, "tolerance_lu": LOUDNESS_TOLERANCE_LU,
                     "measured_lufs": _jnum(lufs), "measured_true_peak": _jnum(tp),
                     "ok": ok, "reasons": reasons, "notices": notices},
        "frozen": frozen, "cuts": cuts,
        "cadence": cadence,
        "sheets": sheets_map,
        "report_md": str(out / "report.md"), "report_json": str(rj),
    }
    if unit_check is not None:
        summary["unit_check"] = unit_check
    (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2))
    md = build_summary_md(summary)
    (out / "summary.md").write_text(md)
    print(json.dumps(summary, ensure_ascii=False, indent=2) if args.json else md)
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
