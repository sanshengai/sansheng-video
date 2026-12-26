#!/usr/bin/env python3
"""Keep shots consistent with each other and with what was actually filmed.

  check    compare every shot with the last known state of its people, props, time and place
  observe  record what a finished clip really shows; it overrides the plan from then on
  next     print the state the next shot has to start from
  impact   after a rewrite, sort shots into redo / review / keep, each with a reason
  board    put the key frames of a stretch on one sheet, with the credit estimate
  approve  store the author's own words for a new look, so later episodes are not interrupted
  judge    accept or reject takes: one veto is enough, there is no average
  rework   log one repair: what kind, and the single factor that changed

State lives in shots.json (`state.start`, `state.end`, optional `gap`); observations live in a sidecar file, so
recording them never changes a request hash. Field guide: references/continuity.md.
"""
from __future__ import annotations

import argparse
import copy
import difflib
import hashlib
import itertools
import json
import math
import os
import re
import sys
import tempfile
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))
import assemble_shot_requests as asm  # noqa: E402

PERSON_KEYS = {"wears": "服装", "look": "外貌", "left": "左手", "right": "右手", "place": "位置"}
PROP_KEYS = {"is": "样子", "at": "位置"}
STATE_KEYS = {"people", "props", "time", "place"}
MOVABLE = {"left", "right", "place", "at"}  # may change while off screen; looks may not
EMPTY = {"empty", "nothing", "none", "free", "空", "空手", "无"}
VETOES = {
    "face_or_hand": "人脸或手明显变形", "extra_or_missing": "凭空多出或少了人、物", "action_failed": "主动作没做完或做错",
    "physics": "物理上说不通", "unwanted_cut": "中途切镜", "text_on_screen": "画面出现乱字", "continuity": "和前后镜对不上",
    "ending": "结尾接不上下一镜", "sound": "声音明显出错",
}
KINDS = {"keep": "保留", "post": "后期修", "edit": "局部编辑", "reroll": "原词重抽", "rewrite": "改写"}
FACTORS = {
    "opening": "首帧", "action": "动作", "camera": "运镜", "light": "光线与画风", "ending": "结尾",
    "refs": "参考图", "sound": "声音", "duration": "时长", "model": "模型",
}
MAX_RETRIES = 2
COMMON = set("""the and with her his their over under from into woman man person people girl boy short long tall small large big old young new light dark
black white grey gray red orange yellow green blue navy purple pink brown gold silver beige cream mustard""".split())


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def write(path, data):
    """Atomic, so an interrupted run never leaves half a record."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    os.replace(tmp, path)


# ------------------------------------------------------------------ state

def check_state(state, where):
    if not isinstance(state, dict) or not state:
        raise ValueError(f"{where} 须写 {'、'.join(sorted(STATE_KEYS))} 中至少一项")
    extra = set(state) - STATE_KEYS
    if extra:
        raise ValueError(f"{where} 有不认识的字段：{'、'.join(sorted(extra))}")
    people, props = state.get("people") or {}, state.get("props") or {}
    if not isinstance(people, dict) or not isinstance(props, dict):
        raise ValueError(f"{where} 的 people、props 须为「名字: 内容」")
    for name, item in props.items():
        if not isinstance(item, str) and (not isinstance(item, dict) or not item or set(item) - set(PROP_KEYS)):
            raise ValueError(f"{where} 的道具 {name} 写一句样子，或只含 is（样子）、at（在哪）的对象")
    for name, items in people.items():
        if not isinstance(items, dict) or set(items) - set(PERSON_KEYS):
            raise ValueError(f"{where} 的 {name} 只能写 {'、'.join(PERSON_KEYS)}")
    return state


def flat(state) -> dict[tuple[str, ...], str]:
    state = state or {}
    out = {(k,): str(state[k]) for k in ("time", "place") if state.get(k)}
    for name, item in (state.get("props") or {}).items():
        out.update({("props", name, k): str(v) for k, v in (item if isinstance(item, dict) else {"is": item}).items()})
    for name, items in (state.get("people") or {}).items():
        out.update({("people", name, k): str(v) for k, v in items.items()})
    return out


def label(key):
    if key[0] == "people":
        return f"{key[1]} 的{PERSON_KEYS[key[2]]}"
    return f"{key[1]} 的{PROP_KEYS[key[2]]}" if key[0] == "props" else {"time": "时间", "place": "地点"}[key[0]]


def words(text):
    text = text.lower().strip()
    if re.search(r"[\u4e00-\u9fff]", text):
        return set(re.sub(r"[^\w]|[的着了]", "", text))
    return {w.rstrip("s") for w in re.findall(r"\w+", text)} - {"a", "an", "the", "her", "his", "their", "in", "on", "of", "with", "and"}


def same(a, b):
    """'navy jacket' and 'a navy cotton jacket' agree: one simply says more."""
    if is_empty(a) or is_empty(b):
        return is_empty(a) and is_empty(b)
    x, y = words(a), words(b)
    return x <= y or y <= x


def is_empty(text):
    return text.strip().lower() in EMPTY or not text.strip()


def shot_state(shot, part, actual):
    seen = (actual or {}).get(shot["id"]) or {}
    plan = flat((shot.get("state") or {}).get(part))
    return {**plan, **flat(seen.get(part))}, bool(seen.get(part))


def validate_states(data, actual):
    ids = [s.get("id") for s in data["shots"]]
    for shot in data["shots"]:
        state = shot.get("state")
        if state is not None:
            if not isinstance(state, dict) or set(state) - {"start", "end"} or not state:
                raise ValueError(f"{shot.get('id', '?')} 的 state 只能写 start 和 end")
            for part, value in state.items():
                check_state(value, f"{shot['id']} state.{part}")
        if "gap" in shot and not (isinstance(shot["gap"], str) and shot["gap"].strip()):
            raise ValueError(f"{shot['id']} 的 gap 须写明隔了多久或换到哪里")
    for sid, seen in (actual or {}).items():
        if sid not in ids:
            raise ValueError(f"实际状态里的 {sid} 不在镜头表中")
        for part in ("start", "end"):
            if seen.get(part):
                check_state(seen[part], f"{sid} 实际 {part}")


def walk(data, actual=None):
    """Yield (shot, last known state before it, its own start state, where each value was last seen)."""
    known, origin = {}, {}
    for shot in data["shots"]:
        start, start_seen = shot_state(shot, "start", actual)
        end, end_seen = shot_state(shot, "end", actual)
        yield shot, dict(known), start, dict(origin)
        for values, seen in ((start, start_seen), (end, end_seen)):
            known.update(values)
            origin.update({k: (shot["id"], seen) for k in values})


def compare(data, actual=None):
    validate_states(data, actual)
    if not any(s.get("state") for s in data["shots"]) and not actual:
        return [{"level": "note", "shot": None, "message": "镜头表没有写 state，无法检查连续性"}]
    out = []
    previous = None
    for shot, known, start, origin in walk(data, actual):
        gap, swapped = shot.get("gap"), set()

        def add(level, message):
            out.append({"level": level, "shot": shot["id"], "message": message})
        moved_place = ("place",) in known and ("place",) in start and not same(known[("place",)], start[("place",)])
        for key, now in start.items():
            if key == ("place",) or key not in known or same(known[key], now):
                continue  # cutting to another location is ordinary editing
            before, (src, seen) = known[key], origin[key]
            was = f"{label(key)}：{src} {'成片' if seen else '计划'}是「{before}」，这一镜开头是「{now}」"
            if gap:
                add("note", f"{was}。已写明间隔「{gap}」，确认是有意的")
            elif key[-1] in MOVABLE and src != previous:
                add("note", f"{was}。中间隔了别的镜头，可能是画面外动过，看观众会不会觉得突然")
            elif key == ("time",) and moved_place:
                add("note", f"{was}。地点也换了，确认是有意的")
            elif key[0] == "people" and key[2] in ("left", "right") and _swapped(key, known, start):
                if key[:2] not in swapped:
                    swapped.add(key[:2])
                    add("conflict", f"{key[1]} 手里的东西换了手。{was}")
            else:
                add("conflict", was)
        previous = shot["id"]
    return out


def _swapped(key, known, start):
    other = (*key[:2], "right" if key[2] == "left" else "left")
    pairs = ((known.get(key, ""), start.get(other, "")), (start.get(key, ""), known.get(other, "")))
    return any(not is_empty(a) and same(a, b) for a, b in pairs)


# ------------------------------------------------------------------ impact

def _picture(shot, locks, segments):
    world, _ = asm.resolve(shot, segments)
    who = shot.get("characters") or []
    return {
        "opening": [shot.get("first_frame"), shot.get("frame_image"), shot.get("extras"), locks["worlds"].get(world), shot.get("shot_size")],
        "people": {c: [(locks.get(k) or {}).get(c) for k in ("characters", "video_characters", "names")] for c in who},
        "light": [(locks.get("style") or {}), locks.get("visual_policy"), shot.get("exposure_intent"), shot.get("light")],
        "refs": {r: (locks.get("refs") or {}).get(r) for r in shot.get("refs") or []},
        "ending": [shot.get("end_frame"), shot.get("last_frame"), shot.get("end_state"), (shot.get("card") or {}).get("ending"), (shot.get("card") or {}).get("end"), shot.get("transition_intent")],
        "duration": [shot.get(k) for k in ("seconds", "duration", "duration_s", "aspect")],
        "model": [shot.get(k) for k in ("profile", "backend", "flow_model", "prompt_style")],
    }


def _motion(shot):
    card = shot.get("card") or {}
    return {"action": [shot.get(k) for k in ("action", "ambient", "dialogue", "guard")] + [card.get(k) for k in ("action", "steps", "keep", "change")],
            "camera": [shot.get("camera"), card.get("camera")]}


def _sound(shot):
    return [shot.get("ambience"), shot.get("foley"), (shot.get("card") or {}).get("sound"), shot.get("audio")]


def _rest(shot):
    """Anything not named above. Unknown fields may reach a prompt, so they are never silently ignored."""
    named = {"id", "segment", "first_frame", "frame_image", "extras", "shot_size", "characters", "exposure_intent", "light", "refs", "end_frame",
             "last_frame", "end_state", "transition_intent", "seconds", "duration", "duration_s", "aspect", "profile", "backend", "flow_model",
             "prompt_style", "action", "ambient", "dialogue", "guard", "camera", "ambience", "foley", "audio", "card", "state", "gap", "note", "notes"}
    return {k: v for k, v in shot.items() if k not in named}


def factors_changed(old, new, old_data, new_data):
    a, b = (_picture(s, d["locks"], d.get("segments", {})) for s, d in ((old, old_data), (new, new_data)))
    out = {k for k in a if a[k] != b[k]}
    m, n = _motion(old), _motion(new)
    out |= {k for k in m if m[k] != n[k]}
    if _sound(old) != _sound(new):
        out.add("sound")
    if _rest(old) != _rest(new):
        out.add("other")
    return out


FACTOR_NAMES = {**FACTORS, "people": "人物设定", "other": "其他生成设置"}


def _mentions(shot, name, locks):
    text = _shot_text(shot)
    names = {str((locks.get("names") or {}).get(name, name.upper()))}
    # Short names such as "HE" or "AL" are matched exactly, or every pronoun would count as a mention.
    return any(re.search(rf"(?<!\w){re.escape(n)}(?!\w)", text, re.I if len(n) > 3 else 0) for n in names if n)


def _shot_text(shot):
    return json.dumps({k: v for k, v in shot.items() if k not in ("state", "characters", "id", "segment")}, ensure_ascii=False)


def _edited_things(old, new):
    """The words that changed in a description plus the noun they sit on: 'navy coat' -> 'red coat' gives 'coat'."""
    out = set()
    for a, b in zip(old, new):
        x, y = (re.findall(r"[\w'-]+|[,.;]", str(v or "").lower()) for v in (a, b))
        for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, x, y, autojunk=False).get_opcodes():
            if tag == "equal":
                continue
            for seq, end in ((x, i2), (y, j2)):
                tail = list(itertools.takewhile(lambda w: w not in (",", ".", ";", "and", "with", "in", "over", "of"), seq[end:end + 3]))
                out |= set(tail)
            out |= set(x[i1:i2]) | set(y[j1:j2])
    return {w for w in out if len(w) > 2 and w not in COMMON}


def impact(old_data, new_data, changed_files=()):
    old, new = ({s["id"]: s for s in d["shots"]} for d in (old_data, new_data))
    groups = {"redo": {}, "review": {}, "keep": {}, "removed": sorted(set(old) - set(new))}
    files = {Path(f).name for f in changed_files}
    old_people, new_people = ({c: [(d["locks"].get(k) or {}).get(c) for k in ("characters", "video_characters", "names")]
                               for c in d["locks"].get("characters") or {}} for d in (old_data, new_data))
    edited_people = {c for c in new_people if c in old_people and old_people[c] != new_people[c]}
    order_old, order_new = ([s["id"] for s in d["shots"]] for d in (old_data, new_data))
    for sid, shot in new.items():
        if sid not in old:
            groups["redo"][sid] = "新增的镜头"
            continue
        changed = factors_changed(old[sid], shot, old_data, new_data)
        used = [shot.get("frame_image"), shot.get("end_frame"), *((new_data["locks"].get("refs") or {}).get(r, {}).get("file") for r in shot.get("refs") or [])]
        hit = files & {Path(str(f)).name for f in used if f}
        if hit:
            groups["redo"][sid] = f"用到的图换过了：{'、'.join(sorted(hit))}"
        elif changed - {"sound"}:
            groups["redo"][sid] = f"改了{'、'.join(FACTOR_NAMES[k] for k in FACTOR_NAMES if k in changed)}"
        elif changed:
            groups["review"][sid] = "只改了声音，画面可留，后期换声音即可"
        else:
            mentioned = sorted(c for c in edited_people if _mentions(shot, c, new_data["locks"]))
            text = set(re.findall(r"[\w'-]+", _shot_text(shot).lower()))
            things = sorted({w for c in edited_people for w in _edited_things(old_people[c], new_people[c])} & text)
            if mentioned:
                groups["review"][sid] = f"文字里提到改过设定的 {'、'.join(mentioned)}，看画面里有没有露出来"
            elif things:
                groups["review"][sid] = f"画面写到了改过的东西（{'、'.join(things)}），看是不是同一件"
    for i, sid in enumerate(order_new):
        if any(sid in groups[g] for g in ("redo", "review")):
            continue
        before = order_new[i - 1] if i else None
        j = order_old.index(sid)
        was = order_old[j - 1] if j else None
        links = [n for n in (before, order_new[i + 1] if i + 1 < len(order_new) else None) if n in groups["redo"] and n in old]
        ends = [n for n in links if _shares(new[n], new[sid]) and (n == before and _tail(old[n], new[n]) or n != before and _head(old[n], new[n]))]
        if before != was:
            groups["review"][sid] = f"前一镜由 {was or '无'} 变成 {before or '无'}，看衔接"
        elif ends:
            groups["review"][sid] = f"相邻的 {'、'.join(ends)} 衔接处改了，看接不接得上"
        elif flat((old[sid].get("state") or {}).get("start")) != flat((new[sid].get("state") or {}).get("start")):
            groups["review"][sid] = "记录的开头状态改了，看成片符不符合"
        else:
            groups["keep"][sid] = "用到的画面、动作、声音和参考图都没变"
    return groups


def _shares(a, b):
    return bool(set(a.get("characters") or []) & set(b.get("characters") or [])) or a.get("segment") == b.get("segment")


def _tail(old, new):
    keys = ("end_state", "end_frame", "last_frame", "transition_intent")
    return any(old.get(k) != new.get(k) for k in keys) or (old.get("card") or {}).get("ending") != (new.get("card") or {}).get("ending") \
        or (old.get("state") or {}).get("end") != (new.get("state") or {}).get("end")


def _head(old, new):
    return any(old.get(k) != new.get(k) for k in ("first_frame", "frame_image")) or (old.get("state") or {}).get("start") != (new.get("state") or {}).get("start")


# ------------------------------------------------------------------ board, look approval

def look_id(data):
    locks = data["locks"]
    blob = json.dumps({"style": locks.get("style"), "policy": locks.get("visual_policy")}, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()[:16]


def estimate(data, takes=1, facts=None):
    """Credits come only from the dated table; an unlisted model is reported, never guessed."""
    table = (facts or read(SCRIPT_DIR.parent / "references" / "model-facts.json"))["models"]
    total, unknown = 0, []
    for shot in data["shots"]:
        model = shot.get("flow_model") or shot.get("model") or shot.get("backend") or shot.get("profile")
        sec = float(shot.get("seconds") or shot.get("duration") or shot.get("duration_s") or 0)
        res = str(shot.get("resolution") or "720p")
        tiers = ((table.get(str(model)) or {}).get("credits") or {}).get(res) or []
        if not tiers or not 0 < sec <= tiers[-1]["to_second"]:
            unknown.append(shot["id"])
            continue
        done = 0
        for tier in tiers:  # only the seconds beyond a tier cost the higher rate
            total += max(0, min(sec, tier["to_second"]) - done) * tier["per_second"] * takes
            done = tier["to_second"]
    return total, unknown


def board(data, root, out, *, frames=None, columns=4):
    from PIL import Image, ImageDraw, ImageFont
    shots, missing = data["shots"], []
    w, h, bar = 480, 270, 30
    if shots and str(shots[0].get("aspect") or "") == "9:16":
        w, h = 270, 480
    rows = max(1, math.ceil(len(shots) / columns))
    sheet = Image.new("RGB", (columns * w, rows * (h + bar)), "white")
    draw, font = ImageDraw.Draw(sheet), ImageFont.load_default(size=18)
    for i, shot in enumerate(shots):
        x, y = i % columns * w, i // columns * (h + bar)
        options = [root / shot["frame_image"]] if shot.get("frame_image") else []
        if frames:
            options += sorted(p for p in Path(frames).glob("*") if p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp") and re.match(rf"{re.escape(shot['id'])}(?![0-9A-Za-z])(?!.*end)", p.stem))
        path = next((p for p in options if p.is_file()), None)
        if path is None:
            missing.append(shot["id"])
            draw.rectangle((x + 4, y + 4, x + w - 5, y + h - 5), outline="#b3261e", width=3)
        else:
            with Image.open(path) as im:
                im = im.convert("RGB")
                im.thumbnail((w - 4, h - 4))
                sheet.paste(im, (x + (w - im.width) // 2, y + (h - im.height) // 2))
        draw.text((x + 8, y + h + 4), f"{shot['id']}  {shot.get('seconds') or '?'}s", fill="#222222", font=font)
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    sheet.save(out, quality=88)
    return missing


# ------------------------------------------------------------------ judging and repairs

def judge(verdicts):
    """Every veto must be answered. One 'yes' rejects the take; a high score elsewhere cannot buy it back."""
    if not isinstance(verdicts, dict) or not verdicts:
        raise ValueError("没有审片记录：每条片写一项，逐个回答否决项")
    out = {}
    for take, row in verdicts.items():
        if not isinstance(row, dict):
            raise ValueError(f"{take} 须写成「否决项: true/false」")
        extra = set(row) - set(VETOES) - {"note"}
        if extra:
            raise ValueError(f"{take} 有不认识的项：{'、'.join(sorted(extra))}。这里不打分，只回答否决项")
        bad = [k for k in VETOES if k in row and not isinstance(row[k], bool)]
        if bad:
            raise ValueError(f"{take} 的 {'、'.join(bad)} 须为 true 或 false")
        hits, todo = [VETOES[k] for k in VETOES if row.get(k)], [VETOES[k] for k in VETOES if k not in row]
        out[take] = {"result": "reject" if hits else "unjudged" if todo else "accept", "why": hits or todo}
    return out


def rework(log, entry, old_data=None, new_data=None):
    kind, factor, sid = entry["kind"], entry.get("factor"), entry["shot"]
    if not str(entry.get("why") or "").strip():
        raise ValueError("写明看到了什么问题")
    if kind == "rewrite" and not factor:
        raise ValueError(f"改写要写明改的是哪一个因素：{'、'.join(FACTORS)}")
    if kind != "rewrite" and factor:
        raise ValueError(f"{KINDS[kind]}不改提示词，不写 factor")
    if (old_data is None) != (new_data is None):
        raise ValueError("--old 和 --new 要一起给")
    if kind == "rewrite" and old_data is None:
        raise ValueError("改写要给改前、改后的镜头表（--old、--new），用来确认只改了一处")
    if old_data is not None:
        a, b = (next((s for s in d["shots"] if s["id"] == sid), None) for d in (old_data, new_data))
        if a is None or b is None:
            raise ValueError(f"镜头表里没有 {sid}")
        changed = factors_changed(a, b, old_data, new_data)
        if "people" in changed:
            changed = changed - {"people"} | {"opening"}
        want = {factor} if kind == "rewrite" else set()
        if changed != want:
            got = "、".join(FACTOR_NAMES[k] for k in FACTOR_NAMES if k in changed) or "没有改动"
            raise ValueError(f"{sid} 登记的是{KINDS[kind]}{'「' + FACTORS[factor] + '」' if factor else ''}，镜头表里实际是：{got}。一次只改一个因素，才知道是哪处起了作用")
    rows = [json.loads(x) for x in Path(log).read_text(encoding="utf-8").splitlines() if x.strip()] if Path(log).exists() else []
    tries = sum(r["shot"] == sid and r["kind"] in ("reroll", "rewrite") for r in rows)
    if kind in ("reroll", "rewrite") and tries >= MAX_RETRIES and not entry.get("switch"):
        raise ValueError(f"{sid} 已重拍 {tries} 次仍没过。换一条路：改首尾帧、拆短镜、局部编辑或换模型，并用 --switch 写明换成什么")
    row = {k: v for k, v in entry.items() if v}
    Path(log).parent.mkdir(parents=True, exist_ok=True)
    with open(log, "a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    return row


# ------------------------------------------------------------------ command line

def load_table(path):
    data = read(path)
    if not isinstance(data, dict) or not isinstance(data.get("shots"), list) or not data["shots"]:
        raise ValueError(f"{path} 里没有镜头")
    ids = [s.get("id") for s in data["shots"]]
    if None in ids or len(ids) != len(set(ids)):
        raise ValueError(f"{path} 的镜头编号有缺失或重复")
    data.setdefault("locks", {})
    for key in ("worlds", "characters"):
        data["locks"].setdefault(key, {})
    return data


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    def cmd(name, *args):
        p = sub.add_parser(name)
        for flags, kw in args:
            p.add_argument(*flags, **kw)
        return p
    shots, actual = (("shots",), {}), (("--actual",), {"help": "成片实际状态文件"})
    cmd("check", shots, actual, (("--json",), {"action": "store_true"}))
    cmd("observe", shots, (("shot",), {}), (("--actual",), {"required": True}), (("--clip",), {"required": True}),
        (("--state",), {"required": True, "help": '看片后的状态 JSON 或文件，如 {"end": {"people": {"wang": {"right": "red umbrella"}}}}'}))
    cmd("next", shots, (("shot",), {}), actual)
    cmd("impact", (("old",), {}), (("new",), {}), (("--changed-file",), {"action": "append", "default": []}), (("--out",), {}))
    cmd("board", shots, (("--out",), {"required": True}), (("--frames",), {}), (("--takes",), {"type": int, "default": 1}), (("--looks",), {"help": "已认可画风记录"}))
    cmd("approve", shots, (("--looks",), {"required": True}), (("--words",), {"required": True, "help": "作者认可的原话"}), (("--board",), {"required": True}))
    cmd("judge", (("verdicts",), {}))
    cmd("rework", (("log",), {}), (("--shot",), {"required": True}), (("--kind",), {"required": True, "choices": KINDS}), (("--why",), {"required": True}),
        (("--factor",), {"choices": FACTORS}), (("--old",), {}), (("--new",), {}), (("--switch",), {}), (("--clip",), {}))
    a = ap.parse_args(argv)
    try:
        return run(a)
    except (ValueError, KeyError, OSError) as exc:
        raise SystemExit(f"没有完成：{exc}") from exc


def run(a):
    show = lambda x: print(json.dumps(x, ensure_ascii=False, indent=2))  # noqa: E731
    if a.cmd == "judge":
        result = judge(read(a.verdicts))
        show(result)
        return 0 if all(r["result"] == "accept" for r in result.values()) else 1
    if a.cmd == "rework":
        tables = [load_table(p) if p else None for p in (a.old, a.new)]
        show(rework(a.log, {k: getattr(a, k) for k in ("shot", "kind", "factor", "why", "switch", "clip")}, *tables))
        return 0
    if a.cmd == "impact":
        result = impact(load_table(a.old), load_table(a.new), a.changed_file)
        if a.out:
            write(a.out, result)
        show(result)
        return 0
    data = load_table(a.shots)
    seen = read(a.actual) if getattr(a, "actual", None) and Path(a.actual).exists() else {}
    if a.cmd == "check":
        found = compare(data, seen)
        if a.json:
            show(found)
        else:
            for f in found:
                print(f"[{'冲突' if f['level'] == 'conflict' else '提示'}] {f['shot'] or '整集'}：{f['message']}")
            print(f"冲突 {sum(f['level'] == 'conflict' for f in found)} 处")
        return 1 if any(f["level"] == "conflict" for f in found) else 0
    if a.cmd == "observe":
        text = a.state if a.state.lstrip().startswith("{") else Path(a.state).read_text(encoding="utf-8")
        state = json.loads(text)
        if not isinstance(state, dict) or not state or set(state) - {"start", "end"}:
            raise ValueError("看片状态只能写 start 和 end")
        if not Path(a.clip).is_file():
            raise ValueError(f"找不到成片 {a.clip}")
        seen[a.shot] = {**copy.deepcopy(state), "clip": str(a.clip), "sha256": hashlib.sha256(Path(a.clip).read_bytes()).hexdigest()}
        validate_states(data, seen)
        write(a.actual, seen)
        after = [s["id"] for s in data["shots"]]
        later = set(after[after.index(a.shot) + 1:])
        hits = [f for f in compare(data, seen) if f["level"] == "conflict" and f["shot"] in later]
        print(f"已记录 {a.shot} 的实际状态。" + ("后面的镜头要跟着改：" if hits else "后面的镜头不用改。"))
        for f in hits:
            print(f"- {f['shot']}：{f['message']}")
        return 0
    if a.cmd == "next":
        validate_states(data, seen)
        for shot, known, _, origin in walk(data, seen):
            if shot["id"] == a.shot:
                show({"shot": a.shot, "start_from": [{"what": label(k), "value": v, "from": origin[k][0], "seen_in_clip": origin[k][1]} for k, v in known.items()]})
                return 0
        raise ValueError(f"镜头表里没有 {a.shot}")
    key = look_id(data)
    if a.cmd == "approve":
        if not a.words.strip() or not Path(a.board).is_file():
            raise ValueError("要有作者的原话和当时看的拼图")
        looks = read(a.looks) if Path(a.looks).exists() else {}
        looks[key] = {"words": a.words, "board": str(a.board), "board_sha256": hashlib.sha256(Path(a.board).read_bytes()).hexdigest()}
        write(a.looks, looks)
        print("已记录，这套画风的后续集数不用再问。")
        return 0
    if a.takes < 1:
        raise ValueError("--takes 至少为 1")
    missing = board(data, Path(a.shots).resolve().parent, a.out, frames=a.frames)
    total, unknown = estimate(data, a.takes)
    known = bool(a.looks and Path(a.looks).exists() and key in read(a.looks))
    print(f"拼图：{a.out}")
    print(f"预计 {total:g} 积分（每镜 {a.takes} 条）" + (f"，未计入没有单价的镜头：{'、'.join(unknown)}" if unknown else "") + "。以提交页报价为准。")
    if missing:
        print(f"还缺画面：{'、'.join(missing)}")
        return 1
    print("这套画风已认可，可以直接生成。" if known else "这是新画风：把拼图和额度给作者看一次，认可后用 approve 记下原话，再开始生成。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
