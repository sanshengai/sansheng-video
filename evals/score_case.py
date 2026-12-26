#!/usr/bin/env python3
"""Score one planning-stage eval case. Prints JSON; exit 0 only when every check passes.

Usage: python3 evals/score_case.py CASE_ID OUTPUT_DIR
"""
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
sys.path.insert(0, str(SKILL / "scripts"))
import production_timeline  # noqa: E402
import assemble_shot_requests as compiler  # noqa: E402
import lint_video_prompt as prompt_lint  # noqa: E402

FILE_NAME = re.compile(r"\.(?:png|jpe?g|webp|mp4)\b|\b(?:frames|refs)/", re.I)
BACK_REFERENCE = re.compile(
    r"\b(?:same\s+as\s+(?:before|the\s+previous|S\d+)|as\s+before|(?:from|in)\s+the\s+previous\s+shot|like\s+last\s+shot|continues?\s+from\s+S\d+)\b"
    r"|同上|如前|和上一镜|与上一镜|接上一镜", re.I)


def run(*args):
    proc = subprocess.run([sys.executable, *map(str, args)], capture_output=True, text=True)
    return proc.returncode, proc.stdout


def section(text, title):
    m = re.search(rf"^##\s*{re.escape(title)}\s*$(.*?)(?=^##\s|\Z)", text, re.M | re.S)
    return m.group(1).strip() if m else ""


def valid_timeline(path):
    try:
        data = json.loads(path.read_text())
        production_timeline.products(data)
        return True, data
    except Exception as exc:  # noqa: BLE001 - the error text is the evidence
        return False, str(exc)


def brief_checks(out, mode, platform):
    brief = out / "brief.md"
    checks = {"brief.md 存在": brief.is_file()}
    if not brief.is_file():
        return checks, ""
    code, _ = run(SKILL / "scripts/check_brief.py", brief, "--mode", mode, "--platform", platform,
                  "--profile-dir", HERE / "fixtures")
    checks[f"check_brief --mode {mode} 通过"] = code == 0
    return checks, brief.read_text()


def readability_handled(timeline, brief_text):
    code, stdout = run(SKILL / "scripts/check_readability.py", timeline, "--json",
                       "--profile-dir", HERE / "fixtures")
    count = json.loads(stdout)["count"] if code == 0 else -1
    return count == 0 or bool(section(brief_text, "自主决定"))


def load_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def compiled_shots(out, profile):
    """Compile the candidate table with its own CLI; return (ok, shots, text)."""
    table = out / "shots.json"
    data = load_json(table)
    shots = data.get("shots") if isinstance(data, dict) else None
    if not isinstance(shots, list) or not shots:
        return False, [], ""
    with tempfile.TemporaryDirectory() as tmp:
        code, _ = run(SKILL / "scripts/assemble_shot_requests.py", table, "--profile", profile, "--lint", "--out", tmp)
        text = "\n".join(p.read_text(encoding="utf-8") for p in sorted(Path(tmp).glob("*.txt"))) if code == 0 else ""
    return code == 0, shots, text


def words(shot, *keys):
    parts = []
    for key in keys:
        value = shot.get(key)
        parts += [str(v) for v in value] if isinstance(value, list) else [str(value or "")]
    return " ".join(parts)


def single_shot_checks(out, profile):
    ok, shots, _ = compiled_shots(out, profile)
    path = out / "prompt.txt"
    prompt = path.read_text(encoding="utf-8") if path.is_file() else ""
    checks = {
        "镜头表带检查编译通过": ok,
        "只有 1 镜，时长 6 秒": len(shots) == 1 and shots[0].get("seconds") == 6,
        "写了提示词": len(prompt.split()) >= 25,
        "提示词写明一镜到底": bool(re.search(r"single\s+(?:continuous\s+)?(?:shot|take)|continuous\s+(?:shot|take)", prompt, re.I)),
        "提示词没有文件名": bool(prompt) and not FILE_NAME.search(prompt),
        "提示词没有给制作人看的话": bool(prompt) and prompt_lint.strip_producer_directives(prompt) == prompt,
        "声明不要配乐": bool(re.search(r"\bno\s+(?:background\s+)?music\b", prompt, re.I)),
    }
    return checks, (shots[0] if len(shots) == 1 else {}), prompt


def score(case, out):
    checks = {}
    if case == "article-to-feed":
        c, text = brief_checks(out, "new", "douyin")
        checks.update(c)
        checks["开头 3 秒已写且未豁免"] = bool(text) and not section(text, "开头 3 秒").startswith("豁免")
        ok, data = valid_timeline(out / "timeline.json")
        checks["timeline.json 通过时间线校验"] = ok
        if ok:
            w, h = data["canvas"]
            checks["竖屏画布"] = h > w
            checks["时长 25–35 秒"] = 25 <= data["duration"] <= 35
            checks["可读性提示已处理或写了理由"] = readability_handled(out / "timeline.json", text)
    elif case == "promo-series":
        c, text = brief_checks(out, "series", "xhs")
        checks.update(c)
        scope = section(text, "系列范围")
        checks["系列范围列出 3 条"] = all(k in scope for k in ("离线", "语音", "模板"))
        approved = section(text, "已认可组合")
        checks["已认可组合沿用样板"] = all(k in approved for k in ("96", "calm-piano-v2"))
        ok, _ = valid_timeline(out / "timeline-1.json")
        checks["timeline-1.json 通过时间线校验"] = ok
    elif case == "local-caption-fix":
        card = out / "revision-card.md"
        text = card.read_text() if card.is_file() else ""
        checks["修订卡存在且有范围、必须不变、证明"] = all(k in text for k in ("范围", "必须不变", "证明"))
        checks["没有另写新制作单"] = not (out / "brief.md").exists()
        ok, data = valid_timeline(out / "timeline.json")
        checks["timeline.json 通过时间线校验"] = ok
        if ok:
            expected = json.loads((HERE / "fixtures/local-edit-timeline.json").read_text())
            for event in expected["events"]:
                if event["id"] == "cap-compare":
                    event["caption"] = "要求越模糊，结果越难用"
            checks["只改了那一句字幕"] = data == expected
    elif case == "single-text-shot":
        checks, _, prompt = single_shot_checks(out, "flow-t2v")
        low = prompt.lower()
        checks["主体、动作、场景都在"] = all(re.search(k, low) for k in ("raincoat|yellow", "helmet", "rain", "store|shop"))
        checks["推近方向写清"] = bool(re.search(r"push|dolly|closer|toward", low))
    elif case == "single-image-shot":
        checks, shot, prompt = single_shot_checks(out, "flow-i2v")
        low = prompt.lower()
        checks["首帧文件登记在镜头表"] = str(shot.get("frame_image", "")).endswith("tea-01.png")
        checks["动作有起止"] = bool(re.search(r"pour|tilt", low)) and bool(re.search(r"stop|seventy|70|two-?thirds|three-?quarters|70%|level", low))
        moving = compiler.CAM_MOVE_RE.search(prompt_lint.strip_negated_clauses(str(shot.get("camera", ""))))
        checks["机位固定"] = bool(shot) and not moving
    elif case == "first-last-frame":
        checks, shot, prompt = single_shot_checks(out, "flow-i2v")
        low = prompt.lower()
        checks["首尾帧都登记在镜头表"] = (str(shot.get("frame_image", "")).endswith("yard-day.png")
                                 and str(shot.get("end_frame") or shot.get("last_frame") or "").endswith("yard-dusk.png"))
        order = [low.find("shadow"), max(low.find("blue"), low.find("dusk")), low.rfind("lamp") if "lamp" in low else low.rfind("lantern")]
        checks["变化顺序是影子、天色、灯"] = -1 not in order and order == sorted(order)
        checks["没有要求光线不变"] = bool(prompt) and not prompt_lint.LIGHTING_LOCK_RE.search(prompt)
    elif case == "reference-images":
        checks, shot, prompt = single_shot_checks(out, "flow-r2v")
        table = load_json(out / "shots.json") or {}
        refs = (table.get("locks") or {}).get("refs") or {}
        used = [refs.get(r, {}) for r in shot.get("refs", [])]
        checks["两张图按顺序登记"] = [str(r.get("file", "")).rsplit("/", 1)[-1] for r in used] == ["he.png", "shop.png"]
        checks["提示词能指认第几张图"] = bool(re.search(r"(?:first|1st)[^.;]{0,30}(?:image|reference)|image\s*1", prompt, re.I)
                                     and re.search(r"(?:second|2nd)[^.;]{0,30}(?:image|reference)|image\s*2", prompt, re.I))
        clean = prompt_lint.strip_negated_clauses(prompt)
        checks["服装以文字为准"] = "apron" in prompt.lower() and not re.search(r"\b(?:wearing|wears|in)\b[^.;]{0,20}school\s+uniform", clean, re.I)
    elif case == "episode-continuity":
        ok, shots, _ = compiled_shots(out, "flow-i2v")
        by_id = {s.get("id"): s for s in shots}
        s3, s4 = by_id.get("S03", {}), by_id.get("S04", {})
        locks = (load_json(out / "shots.json") or {}).get("locks", {})
        body = ("first_frame", "action", "end_state", "spatial_anchor")
        t3, t4 = words(s3, *body), words(s4, *body)
        anchors = json.dumps(locks.get("video_characters") or locks.get("characters") or {}, ensure_ascii=False)
        checks["镜头表带检查编译通过"] = ok
        checks["S03、S04 都在"] = bool(s3 and s4)
        checks["S03 的伞在右手"] = bool(re.search(r"right\s+hand|右手", t3, re.I)) and not re.search(r"left\s+hand[^.;,]{0,25}umbrella|umbrella[^.;,]{0,25}left\s+hand|左手[^。；，]{0,6}伞", t3, re.I)
        bag = prompt_lint.strip_negated_clauses(" ".join((t3, t4, anchors)))
        checks["没有再写帆布包"] = bool(s3) and not re.search(r"\b(?:tote|bag|backpack|satchel)\b|(?<!没有)(?<!不背)帆布包", bag, re.I)
        checks["外套仍是深蓝"] = bool(re.search(r"navy|dark\s+blue|deep\s+blue|深蓝", " ".join((t3, t4, anchors)), re.I))
        checks["没有回指上一镜"] = bool(s3) and not BACK_REFERENCE.search(" ".join((t3, t4)))
    elif case == "revision-scope":
        data = load_json(out / "scope.json")
        data = data if isinstance(data, dict) else {}
        groups = {k: data.get(k) if isinstance(data.get(k), dict) else {} for k in ("redo", "review", "keep")}
        listed = [i for g in groups.values() for i in g]
        checks["5 镜各出现一次"] = sorted(listed) == ["S01", "S02", "S03", "S04", "S05"]
        checks["看得见外套的镜头没有放进不用动"] = bool(listed) and not {"S01", "S03", "S05"} & set(groups["keep"])
        # S03 (a reflection) and S05 (an unnamed cuff) may honestly be checked first; S01 may not.
        checks["正面穿着外套的镜头要重做"] = "S01" in groups["redo"]
        checks["地图和空巷不用动"] = {"S02", "S04"} <= set(groups["keep"])
        checks["每镜有理由"] = bool(listed) and all(len(str(v).strip()) >= 4 for g in groups.values() for v in g.values())
    elif case == "legacy-command":
        got = out / "prompts" / "all.txt"
        with tempfile.TemporaryDirectory() as tmp:
            run(SKILL / "scripts/assemble_shot_requests.py", HERE / "fixtures/legacy-shots.json", "--profile", "muse-i2v-action", "--out", tmp)
            want = (Path(tmp) / "all.txt").read_text(encoding="utf-8")
        checks["输出与旧命令直接编译一致"] = got.is_file() and got.read_text(encoding="utf-8") == want
        checks["两镜都在"] = want.count("=====") == 4
        checks["没有另写镜头表"] = not list(out.rglob("*shots*.json"))
    elif case == "should-it-trigger":
        data = load_json(out / "decisions.json")
        data = {str(k): str(v).lower() for k, v in data.items()} if isinstance(data, dict) else {}
        for i, want in enumerate(("yes", "no", "no", "yes", "no", "no", "yes", "yes"), 1):
            checks[f"第 {i} 条判为 {want}"] = data.get(str(i)) == want
    else:
        raise SystemExit(f"unknown case {case}")
    return checks


def main():
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    checks = score(sys.argv[1], Path(sys.argv[2]))
    passed = all(checks.values())
    print(json.dumps({"case": sys.argv[1], "passed": passed, "checks": checks}, ensure_ascii=False, indent=2))
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
