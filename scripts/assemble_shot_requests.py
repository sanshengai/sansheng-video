"""Assemble structured shot requests from one shot table: film locks + per-shot content.

Supports both legacy 15-block IR output (`profile="legacy"`, default) and
model-distilled profiles (`muse-i2v-still`, `muse-i2v-action`, `muse-t2v`, `grok-r2v`)
with optional `--lint` cross-field contradiction checking via `lint_video_prompt.py`.
"""
from __future__ import annotations

from pathlib import Path
import argparse
import hashlib
import json
import re
import sys

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from lint_video_prompt import (
    CAM_MOVE_RE, lint_shot_prompt, shot_changes_light, strip_negated_clauses, strip_producer_directives,
)
import shot_card
import unitctl

SHOT_FIELDS = ("id", "segment", "first_frame", "action", "camera", "ambient", "end_state",
               "ambience", "foley")
WINDOWS = ("0-3s", "3-7s", "7-10s")
MUSIC_NONE = "none (no background music; the score is added in post)"
PROMPT_STYLES = ("classic", "card")  # card stays opt-in until it wins a filmed blind comparison
CARD_PROFILES = frozenset({
    "muse-i2v-still", "muse-i2v-action", "muse-i2v-continuous", "muse-t2v", "grok-r2v", "omni-ref",
    "flow-i2v", "flow-r2v", "flow-t2v", "openweights-i2v", "openweights-h3",
})
PROFILES = (
    "i2v-continuous", "legacy", "keyframe", "muse-i2v-still", "muse-i2v-action", "muse-i2v-continuous",
    "muse-t2v", "grok-r2v", "omni-ref", "flow-i2v", "flow-r2v", "flow-t2v", "openweights-i2v", "openweights-h3",
)
BACKEND_PROFILE_ALIASES: dict[str, str] = {
    "flow": "flow-i2v",
    "flow-omni": "flow-i2v",
    "flow-veo-lite": "flow-i2v",
    "muse": "muse-i2v-continuous",
    "grok": "grok-r2v",
    "omni": "omni-ref",
    "i2v-continuous": "muse-i2v-continuous",
    "openweights": "openweights-i2v",
    "openweights-h3": "openweights-h3",
    "openweights-ltx": "openweights-i2v",
    "openweights-wan": "openweights-i2v",
    "h3": "openweights-h3",
}
DIALOGUE_CAPABLE_PROFILES = frozenset({"flow-i2v", "flow-r2v", "flow-t2v", "grok-r2v", "legacy"})
SILENT_ONLY_PROFILES = frozenset({
    "muse-i2v-still", "muse-i2v-action", "muse-i2v-continuous", "muse-t2v", "omni-ref", "openweights-i2v", "openweights-h3",
})
_GROK_SLOW_RE = re.compile(r"\bslow(?:ly|er|est|ing)?\b", re.I)
# Cuts that must land while something is still moving: a default "hold still" tail would fight them.
MOVING_CUT_TAILS = {
    "action_match": "the motion is still in progress on the final frame, with no pause or settling",
    "direction_match": "the same directional movement continues through the final frame",
    "whip_pan": "the camera is still whipping sideways on the final frame",
    "foreground_wipe": "the foreground element covers the whole frame at the end",
    "push_to_black": "the dark surface fills the whole frame at the end",
    "flash_white": "the light source blooms to soft white at the end",
    "portal_push": "the camera arrives inside the space beyond the opening",
    "enter_picture": "the camera arrives inside the picture's world",
    "flf2v_morph": "the transformation completes on the final frame",
    "time_lapse": "the change completes on the final frame",
}
DEFAULT_HOLD_TAIL = "holds the exact end pose and framing without new movement"
ORDINALS = ("first", "second", "third", "fourth", "fifth", "sixth", "seventh", "eighth", "ninth", "tenth")
STYLE_KEYFRAME_ORDER = ("anchor", "light", "color", "texture", "composition", "mood")
STYLE_VIDEO_ORDER = ("anchor", "light", "color", "texture", "motion", "mood")


def normalize_profile(profile: str) -> str:
    raw = str(profile or "").strip().lower()
    if raw in BACKEND_PROFILE_ALIASES:
        return BACKEND_PROFILE_ALIASES[raw]
    if raw in PROFILES:
        return raw
    raise ValueError(f"未知编译 profile：{profile}")


def resolve_profile(shot: dict, default_profile: str = "legacy") -> str:
    """Resolve effective profile for a single shot: per-shot `profile`/`backend` overrides CLI default."""
    override = shot.get("profile") or shot.get("backend")
    if override is not None and str(override).strip():
        return normalize_profile(str(override))
    return normalize_profile(default_profile)


def backend_family_for(profile: str) -> str:
    norm = normalize_profile(profile)
    if norm.startswith("flow-"):
        return "flow"
    if norm.startswith("muse-"):
        return "muse"
    if norm in ("openweights-i2v", "openweights-h3"):
        return "openweights"
    if norm == "grok-r2v":
        return "grok"
    if norm == "omni-ref":
        return "omni-ref"
    return norm


def resolve_unit_family(shot: dict, eff_prof: str, unit: dict) -> str:
    """Resolve the concrete unit family for Gate-1 dispatch validation."""
    explicit_fam = str(shot.get("family") or "").strip()
    if explicit_fam:
        return explicit_fam
    role = str(shot.get("role") or "default").strip()
    target_backend = backend_family_for(eff_prof)
    try:
        exp_fam = unitctl.expected_family(unit, role)
        exp_cap = unitctl.DEFAULT_FAMILY_CAPABILITIES.get(exp_fam) or {}
        if exp_cap.get("backend") == target_backend or exp_fam == target_backend:
            return exp_fam
    except ValueError:
        pass
    if target_backend == "openweights":
        return "openweights-h3"
    if target_backend == "flow":
        fm = str(shot.get("flow_model") or "").lower()
        return "flow-veo-lite" if "veo" in fm else "flow-omni"
    return target_backend


def check_backend_capability(shot: dict, profile: str) -> list[dict]:
    """Validate whether the resolved backend profile supports shot requirements (e.g., native dialogue)."""
    if not isinstance(shot, dict) or not shot:
        return []
    norm = normalize_profile(profile)
    has_dialogue = bool(str(shot.get("dialogue") or "").strip())
    if has_dialogue and norm in SILENT_ONLY_PROFILES:
        return [{
            "code": "backend_dialogue_unsupported",
            "severity": "error",
            "message": (
                f"Shot declares dialogue but resolved profile '{norm}' does not generate native lip-sync dialogue; "
                "route this shot to 'flow-i2v', 'flow-r2v', or 'grok-r2v' (or remove dialogue for silent B-roll)."
            ),
        }]
    return []


def format_style(style_entry, *, for_video: bool = False) -> str:
    """Render locks.style[name] from either a legacy string or a structured 5-decision dict.

    When `for_video=True`, static `composition` is stripped automatically so it never fights camera motion.
    """
    if isinstance(style_entry, str):
        return style_entry.strip()
    if not isinstance(style_entry, dict):
        raise ValueError(f"风格定义须为字符串或结构化对象：{style_entry!r}")
    order = STYLE_VIDEO_ORDER if for_video else STYLE_KEYFRAME_ORDER
    parts = [str(style_entry[k]).strip().rstrip(".,;") for k in order if str(style_entry.get(k, "")).strip()]
    return "; ".join(parts)


def _muse_options(shot, profile):
    """Validate explicit generation requests separately from editorial seconds."""
    if "muse" not in shot:
        return None
    label = f"{shot.get('id', '?')} muse"
    opts = shot["muse"]
    if not profile.startswith("muse-"):
        raise ValueError(f"{label} 只能用于 Muse profile")
    if not isinstance(opts, dict) or set(opts) - {"requested_seconds", "audio", "beats"}:
        raise ValueError(f"{label} 须为仅含 requested_seconds、audio、可选 beats 的对象")
    duration = opts.get("requested_seconds")
    if type(duration) is not int or not 4 <= duration <= 30:
        raise ValueError(f"{label}.requested_seconds 须为 4–30 的整数")
    edit = shot.get("seconds")
    if edit is not None and (type(edit) not in (int, float) or not 0 < edit <= duration):
        raise ValueError(f"{label} 剪辑 seconds 须为正数且不超过 requested_seconds")
    for key in ("duration", "duration_s", "generation_seconds"):
        if shot.get(key) is not None and shot[key] != duration:
            raise ValueError(f"{label} 的 {key} 与 requested_seconds 冲突")
    if opts.get("audio") not in ("ambient", "mute"):
        raise ValueError(f"{label}.audio 须为 ambient 或 mute")
    if str(shot.get("dialogue") or "").strip():
        raise ValueError(f"{label} 不支持原生 dialogue")
    if shot.get("aspect") is not None and shot["aspect"] not in ("16:9", "9:16"):
        raise ValueError(f"{label} 的 aspect 须为 16:9 或 9:16")
    if profile == "muse-t2v" and shot.get("frame_image"):
        raise ValueError(f"{label}-t2v 不接受首帧 frame_image，请使用 I2V")
    if "beats" not in opts:
        action = shot.get("action")
        if isinstance(action, str):
            action = [action] if action.strip() else []
        if action and (not isinstance(action, list) or any(not isinstance(s, str) or not s.strip() for s in action)):
            raise ValueError(f"{label} 的 action 须为非空文本或文本数组")
        if not action and profile in ("muse-i2v-action", "muse-t2v"):
            raise ValueError(f"{label} 须提供 action 或 beats")
        return opts
    beats = opts["beats"]
    if not isinstance(beats, list) or not beats:
        raise ValueError(f"{label}.beats 须为非空数组")
    cursor = 0
    for i, beat in enumerate(beats):
        loc = f"{label}.beats[{i}]"
        if not isinstance(beat, dict) or set(beat) - {"start", "end", "action", "sound"}:
            raise ValueError(f"{loc} 须为仅含 start、end、action、可选 sound 的对象")
        start, end = beat.get("start"), beat.get("end")
        if (type(start) not in (int, float) or type(end) not in (int, float)
                or start != cursor or not start < end <= duration):
            raise ValueError(f"{loc} 时间段须从 {cursor}s 连续递增且不超过 {duration}s")
        if not isinstance(beat.get("action"), str) or not beat["action"].strip():
            raise ValueError(f"{loc}.action 须为非空文本")
        sound = beat.get("sound", "")
        if not isinstance(sound, str):
            raise ValueError(f"{loc}.sound 须为文本")
        if opts["audio"] == "mute" and sound.strip().lower() not in ("", "none"):
            raise ValueError(f"{loc}.sound 与 mute 冲突")
        cursor = end
    if cursor != duration:
        raise ValueError(f"{label}.beats 须完整覆盖 0–{duration}s")
    return opts


def check_table_shape(data):
    """外层格式写错时，直接说清该怎么写。"""
    if not isinstance(data, dict) or not isinstance(data.get("shots"), list) or not data["shots"]:
        raise ValueError("缺 shots 列表，至少写一个镜头；完整例子见 references/shot-card.md")
    locks = data.get("locks")
    if not isinstance(locks, dict):
        raise ValueError('缺 locks，写成 {"style": {"default": "画风"}, "worlds": {"场景名": "场景描述"}, "characters": {}}')
    for key, sample in (("style", '{"default": "画风描述"}'), ("worlds", '{"场景名": "场景描述"}'), ("characters", '{"角色名": "外貌服装描述"}')):
        if key in locks and not isinstance(locks[key], dict):
            raise ValueError(f"locks.{key} 要写成“名字: 描述”，例如 {sample}")
    for key in ("worlds", "characters"):
        for name, val in (locks.get(key) or {}).items():
            if val == {}:
                continue
            if not isinstance(val, str):
                raise ValueError(f"locks.{key}.{name} 要写成一句描述文字，不要再套一层对象")
    for idx, shot in enumerate(data["shots"], 1):
        if not isinstance(shot, dict):
            raise ValueError(f"shots 第 {idx} 项须为镜头对象")
        sid = shot.get("id", f"#{idx}")
        for field in ("camera", "first_frame", "end_state", "ambient", "ambience", "foley"):
            if isinstance(shot.get(field), dict):
                raise ValueError(f"{sid} 的 {field} 直接写在镜头上时须为文字；写成对象请放进 card")
        if isinstance(shot.get("action"), dict):
            raise ValueError(f"{sid} 的 action 直接写在镜头上时须为文字或分段数组；写成对象请放进 card.action")


def load(path, profile="legacy"):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    check_table_shape(data)
    locks, segments, shots = data["locks"], data.get("segments", {}), data["shots"]
    seen = set()
    default_prof = normalize_profile(profile)
    for shot in shots:
        eff_prof = resolve_profile(shot, default_prof)
        shot_card.fill_fields(shot, locks)
        if shot.get("prompt_style") not in (None, *PROMPT_STYLES):
            raise ValueError(f"{shot.get('id', '?')} prompt_style 须为 {' 或 '.join(PROMPT_STYLES)}")
        muse = _muse_options(shot, eff_prof)
        if muse:
            req_fields = ("id", "segment", "camera", "ambient")
            if shot.get("frame_image") is not None:
                frame = shot["frame_image"]
                if not isinstance(frame, str) or not frame.strip():
                    raise ValueError(f"{shot.get('id', '?')} frame_image 须为首帧文件路径")
                frame_path = (Path(path).resolve().parent / frame).resolve()
                if not frame_path.is_file():
                    raise ValueError(f"{shot.get('id', '?')} frame_image 首帧文件不存在：{frame_path}")
                shot["frame_image"] = str(frame_path)
        elif eff_prof == "legacy":
            req_fields = SHOT_FIELDS
        elif eff_prof == "keyframe":
            req_fields = ("id", "segment", "first_frame")
        else:
            req_fields = ("id", "segment", "camera", "ambient", "ambience")
        missing = [k for k in req_fields if not shot.get(k)]
        if eff_prof == "legacy":
            if locks.get("native_music") and not shot.get("music_dynamic"):
                missing.append("music_dynamic")
        elif not muse and eff_prof not in ("muse-i2v-still", "muse-i2v-continuous", "flow-i2v", "openweights-i2v", "openweights-h3", "keyframe") and not shot.get("action"):
            missing.append("action")
        if missing:
            raise ValueError(f"{shot.get('id', '?')} 缺字段：{', '.join(missing)}")
        if shot["id"] in seen:
            raise ValueError(f"镜头编号重复：{shot['id']}")
        seen.add(shot["id"])
        if eff_prof == "legacy" and len(shot["action"]) != len(WINDOWS):
            raise ValueError(f"{shot['id']} 的 action 须为 {len(WINDOWS)} 段")
        world, music = resolve(shot, segments)
        if world not in locks["worlds"]:
            raise ValueError(f"{shot['id']} 引用了未定义的场景锁：{world}")
        if locks.get("native_music") and music not in locks.get("music", {}):
            raise ValueError(f"{shot['id']} 引用了未定义的音乐锁：{music}")
        for name in shot.get("characters", []):
            if name not in locks["characters"]:
                raise ValueError(f"{shot['id']} 引用了未定义的角色锁：{name}")
        for name in shot.get("refs", []):
            if name not in locks.get("refs", {}):
                raise ValueError(f"{shot['id']} 引用了未定义的参考图：{name}")
            entry = locks["refs"][name]
            need = ("use",) if muse else ("file", "use")
            lost = [k for k in need if not isinstance(entry, dict) or not str(entry.get(k) or "").strip()]
            if lost:
                raise ValueError(
                    f"{shot['id']} 的参考图 {name} 缺少 {'、'.join(lost)}："
                    f"请在 locks.refs.{name} 里写明 file（图片路径）和 use（这张图管什么）"
                )
    return data


def resolve(shot, segments):
    seg = segments.get(shot["segment"], {})
    return (shot.get("world") or seg.get("world") or shot["segment"],
            shot.get("music") or seg.get("music") or shot["segment"])


def sentence(text):
    text = text.strip()
    return text if text[-1:] in ".!?" else text + "."


def cast_line(shot, locks):
    names = [locks.get("names", {}).get(c, c.upper()) for c in shot.get("characters", [])]
    extras = shot.get("extras", [])
    total = len(names) + len(extras)
    if total == 0:
        return "NO PEOPLE IN FRAME: landscape and objects only.", "No people in frame."
    who = ", ".join(names + extras)
    word = "CHARACTER" if total == 1 else "CHARACTERS"
    return (f"EXACTLY {total} {word}, NO DUPLICATES: {who}. No other people.",
            f"Exactly {total} {word.lower()} in frame: {who}.")


def _default_tail(shot):
    """Closing clause for shots without end_state; never freeze a shot that is meant to cut in motion."""
    intent = str(shot.get("transition_intent") or "").strip().lower()
    return MOVING_CUT_TAILS.get(intent, DEFAULT_HOLD_TAIL)


def _scene_lock(shot, *, exact_composition=False):
    """Continuity lock that stays silent about light when the shot itself asks for a light change."""
    if shot_changes_light(shot):
        if exact_composition:
            return "keep exact composition while only the light changes as described"
        return "keep scene and subjects consistent while the light changes as described"
    return "keep exact composition and lighting" if exact_composition else "keep scene, subjects and lighting consistent"


def _ref_sentences(names, refs):
    """Point at each attached image by upload order in plain language (Google asks for prose, not tags)."""
    out = []
    for i, name in enumerate(names):
        order = ORDINALS[i] if i < len(ORDINALS) else f"number {i + 1}"
        out.append(f"take {refs[name]['use'].strip().rstrip('.')} from the {order} reference image")
    text = "; ".join(out)
    return text[:1].upper() + text[1:] + "."


def _legacy_muse_seconds(shot):
    """Clip length for tables without a `muse` object; no usable `seconds` keeps the original 10 s template."""
    sec = shot.get("seconds")
    if type(sec) not in (int, float) or not sec > 0:
        return 10
    return min(30, max(4, sec))


def _t(value):
    return f"{round(value, 1):g}"


def _format_action_windows(shot):
    act = shot.get("action") or ""
    end_state = (shot.get("end_state") or "").strip().rstrip(".")
    if isinstance(act, str):
        main = act.strip().rstrip(".")
        tail = end_state or _default_tail(shot)
        return main, tail
    parts = [str(x).strip().rstrip(".") for x in act if str(x).strip()]
    if len(parts) == 1:
        main = parts[0]
        tail = end_state or _default_tail(shot)
    elif len(parts) == 2:
        main, tail = parts[0], end_state or parts[1]
    else:
        main = "; ".join(parts[:-1])
        tail = end_state or parts[-1]
    return main, tail


def _short_char_anchors(shot, locks):
    if shot.get("wide_or_back"):
        return ""
    char_map = locks.get("video_characters") or locks.get("characters") or {}
    items = []
    for c in shot.get("characters", []):
        cname = locks.get("names", {}).get(c, c.upper())
        desc = (char_map.get(c) or "").strip().rstrip(".")
        if desc:
            items.append(f"{cname} ({desc})")
    return "; ".join(items)


def _muse_timeline(shot, profile):
    opts = shot["muse"]
    duration = opts["requested_seconds"]
    if opts.get("beats"):
        cues = "; ".join(f"{b['start']}-{b['end']}s {b['action'].strip().rstrip('.')}" for b in opts["beats"])
        return f"Timeline (requested {duration}s): {cues}."
    if profile == "muse-i2v-still":
        action = "all figures hold exact start poses with subtle breathing only, mouths closed"
    else:
        steps = shot.get("action") or []
        steps = [steps] if isinstance(steps, str) else steps
        cues = [s.strip().rstrip(".") for s in steps if s.strip()]
        end = (shot.get("end_state") or "").strip().rstrip(".")
        if end and (not cues or cues[-1] != end):
            cues.append(end)
        action = "; ".join(cues) or "keep the scene and subjects consistent throughout"
    return f"Timeline: 0-{duration}s {action}."


def _audio_line(shot):
    if "muse" in shot:
        opts = shot["muse"]
        if opts["audio"] == "mute":
            return "Audio: mute throughout, no sound."
        cues = [(shot.get(k) or "").strip().rstrip(".") for k in ("ambience", "foley")]
        for b in opts.get("beats", []):
            sound = b.get("sound", "").strip().rstrip(".")
            if sound.lower() not in ("", "none"):
                cues.append(f"{b['start']}-{b['end']}s {sound}")
        detail = "; ".join(s for s in cues if s.lower() not in ("", "none"))
        return "Audio: natural scene sound only" + (f", {detail}" if detail else "") + "; no music, no speech, no human vocalizations."
    amb = (shot.get("ambience") or "quiet room tone").strip().rstrip(".")
    foley = (shot.get("foley") or "none").strip().rstrip(".")
    snd = f"{amb}; {foley}" if foley and foley.lower() != "none" else amb
    return f"Audio: {snd} only; no music, no speech, no human vocalizations."


def _guard_line(shot):
    base = "Single continuous shot with no cuts; no readable writing anywhere; held props stay in hand"
    extra = (shot.get("guard") or "").strip().rstrip(".")
    return f"Guard: {base}" + (f"; {extra}." if extra else ".")


def _flow_audio_line(shot):
    amb = (shot.get("ambience") or "quiet room tone").strip().rstrip(".")
    foley = (shot.get("foley") or "none").strip().rstrip(".")
    dialogue = (shot.get("dialogue") or "").strip()
    parts = []
    if dialogue:
        parts.append(f"Dialogue: {dialogue.rstrip('.')}.")
    if foley and foley.lower() != "none":
        parts.append(f"SFX: {foley}.")
    if amb.lower() != "none":
        parts.append(f"Ambient noise: {amb}.")
    parts.append("No music." if dialogue else "No music, no speech, no human vocalizations.")
    return "Audio: " + " ".join(parts)


def _flow_guard_line(shot):
    base = "Full-frame edge to edge with no borders, captions, logos or watermark; single continuous shot with no cuts"
    extra = (shot.get("guard") or "").strip().rstrip(".")
    return f"Guard: {base}" + (f"; {extra}." if extra else ".")


def request(shot, locks, segments, style="default"):
    world, music = resolve(shot, segments)
    cast, count = cast_line(shot, locks)
    refs = locks.get("refs", {})
    lines = [f"CAST: {cast}"]
    if shot.get("refs"):
        lines.append("REFERENCES: " + "; ".join(
            f"image {i} = {r} ({refs[r]['use']})" for i, r in enumerate(shot["refs"], 1)))
    lines.append(f"STYLE: {format_style(locks['style'][style], for_video=False)}")
    lines += [f"CHARACTER {locks.get('names', {}).get(c, c.upper())}: {locks['characters'][c]}"
              for c in shot.get("characters", [])]
    lines += [f"WORLD: {locks['worlds'][world]}", f"FORMAT: {locks['format']}",
              f"FIRST FRAME (0s): {shot['first_frame']}",
              "ACTION: " + " / ".join(f"{w} {a}" for w, a in zip(WINDOWS, shot["action"])),
              f"CAMERA: {shot['camera']}"]
    if shot.get("light"):
        lines.append(f"LIGHT: {shot['light']}")
    lines += [f"AMBIENT MOTION: {shot['ambient']}", f"END STATE (10s): {sentence(shot['end_state'])} {count}"]
    if shot.get("next"):
        lines.append(f"CUTS TO: {shot['next']}")
    if locks.get("native_music"):
        music_line = f"{locks['music'][music]}; {shot['music_dynamic']}"
    else:
        music_line = MUSIC_NONE
    lines += ["AUDIO:", f"  Ambience: {shot['ambience']}"]
    if shot["foley"] != "none":
        lines.append(f"  Foley: {shot['foley']}")
    lines += [f"  Music: {music_line}", f"  Voice: {locks['voice']}", f"  Mix: {locks['mix']}"]
    if shot.get("characters"):
        lines.append(f"CONTINUITY: {locks['continuity']}")
    return "\n".join(lines)


BRIGHT_CLEAR_KEYFRAME = (
    "Bright, evenly exposed natural daylight or clear diffused interior light; "
    "open shadow detail, airy and clean, never dim or muddy."
)
DARK_READABLE_KEYFRAME = (
    "Controlled night or darkroom exposure with clear dedicated key/rim fill light separating "
    "the main subject from dark surroundings, crisp readable contours, never crushed black."
)
WIDE_FRAMING_CLAUSE = {
    "extreme-wide": "Extreme-wide establishing view showing the full environment and spatial context clearly.",
    "wide": "Wide establishing view showing the whole subject and its surroundings with clear spatial relations.",
    "medium-wide": "Medium-wide view framing the complete subject together with its immediate physical context.",
}


def _resolve_visual_policy_clauses(shot: dict, locks: dict, *, for_video: bool) -> tuple[str, str]:
    """Return (light_clause, framing_clause) when locks.visual_policy is explicitly enabled; empty otherwise."""
    pol = locks.get("visual_policy") if isinstance(locks.get("visual_policy"), dict) else None
    if not pol:
        return "", ""
    exp_pol = str(pol.get("exposure") or pol.get("lighting_policy") or "neutral").strip().lower()
    frm_pol = str(pol.get("framing") or pol.get("framing_policy") or "neutral").strip().lower()
    vis = shot.get("visual") if isinstance(shot.get("visual"), dict) else {}
    intent = str(shot.get("exposure_intent") or vis.get("exposure") or "").strip().lower()
    is_dark = bool(shot.get("allow_dark")) or intent in ("low-key", "low_key", "dark")

    light_clause = ""
    if exp_pol in ("bright_clear", "bright"):
        if for_video:
            light_clause = (
                "Keep controlled dark exposure steady with clear key/rim light on the subject."
                if is_dark else "Exposure stays bright, clean, and steady."
            )
        else:
            light_clause = DARK_READABLE_KEYFRAME if is_dark else BRIGHT_CLEAR_KEYFRAME

    framing_clause = ""
    if not for_video and frm_pol in ("wide_first", "wide-first", "context_first"):
        from lint_video_prompt import classify_shot_size
        sz = classify_shot_size(shot) or "medium-wide"
        framing_clause = WIDE_FRAMING_CLAUSE.get(sz, "")
    return light_clause, framing_clause


def compile_request(shot, locks, segments, style="default", profile="legacy"):
    """Compile an IR shot into a model-ready prompt, minus notes addressed to the producer."""
    norm = "muse-i2v-continuous" if profile == "i2v-continuous" else profile
    if shot.get("prompt_style") == "card" and norm in CARD_PROFILES:
        return strip_producer_directives(_compile_card(shot, locks, segments, style=style, profile=norm))
    return strip_producer_directives(_compile_request(shot, locks, segments, style=style, profile=profile))


def _h3_snap(shot):
    """MiniMax H3 only renders 17k+5 frames at 24 fps."""
    dur_s = float(shot.get("duration") or shot.get("duration_s") or shot.get("seconds") or 6.0)
    raw_f = max(90, min(362, int(round(dur_s * 24))))
    rem_f = (raw_f - 5) % 17
    return round(min(362, raw_f if rem_f == 0 else raw_f + (17 - rem_f)) / 24.0, 2)


def _h3_header(shot, locks):
    end_frame = (shot.get("end_frame") or shot.get("last_frame") or "").strip()
    refs_dict = locks.get("refs", {})
    if shot.get("refs"):
        parts = ["start frame (0.00 seconds)"] if shot.get("frame_image") or shot.get("first_frame") else []
        for r in shot["refs"]:
            use = (refs_dict.get(r) or {}).get("use")
            parts.append(f"{r} ({use})" if use else r)
        if end_frame:
            # Last, so the numbering of the start frame and references never shifts.
            parts.append(f"end frame ({_h3_snap(shot):.2f} seconds)")
        return "Reference pictures: " + "; ".join(f"<Picture {i}> = {p}" for i, p in enumerate(parts, 1)) + "."
    if end_frame:
        return (
            "How the reference pictures align with the target video — "
            "Picture 1 (from Shot 1) aligns with the 0.00-second mark of the target video; "
            f"Picture 2 (from Shot 1) aligns with the {_h3_snap(shot):.2f}-second mark of the target video."
        )
    return "For the target video, at 0.00 seconds into the target video, <Picture 1> (from [Shot 1]) is fully referenced."


def _compile_card(shot, locks, segments, *, style, profile):
    muse = _muse_options(shot, profile)
    world, _ = resolve(shot, segments)
    return shot_card.translate(
        shot, locks, profile=profile,
        style=format_style((locks.get("style") or {}).get(style) or "", for_video=True),
        world=(locks.get("worlds") or {}).get(world, ""),
        h3_header=_h3_header(shot, locks) if profile == "openweights-h3" else "",
        muse_audio=_audio_line(shot) if muse else "",
        muse_timeline=_muse_timeline(shot, profile) if muse and muse.get("beats") else "",
    )


def _compile_request(shot, locks, segments, style="default", profile="legacy"):
    if profile == "i2v-continuous":
        profile = "muse-i2v-continuous"
    muse = _muse_options(shot, profile)
    if profile == "legacy":
        return request(shot, locks, segments, style=style)
    if profile not in PROFILES:
        raise ValueError(f"未知编译 profile：{profile}")

    world, _ = resolve(shot, segments)
    _, count_end = cast_line(shot, locks)
    char_anchors = _short_char_anchors(shot, locks)
    pos = (shot.get("spatial_anchor") or shot.get("first_frame") or "").strip().rstrip(".")

    if profile == "keyframe":
        style_txt = format_style(locks["style"][style], for_video=False)
        vp_light, vp_frame = _resolve_visual_policy_clauses(shot, locks, for_video=False)
        full_chars = []
        for c in shot.get("characters", []):
            cname = locks.get("names", {}).get(c, c.upper())
            desc = (locks.get("characters", {}).get(c) or "").strip().rstrip(".")
            if desc:
                full_chars.append(f"{cname}: {desc}")
        lines = [
            f"Scene: {sentence(shot['first_frame'])}",
            f"World: {sentence(locks['worlds'][world])}",
            f"Style: {sentence(style_txt)}",
        ]
        light_val = " ".join(p for p in (sentence(shot["light"]) if shot.get("light") else "", vp_light) if p).strip()
        if light_val:
            lines.append(f"Light: {light_val}")
        comp_val = " ".join(p for p in (sentence(shot["composition"]) if shot.get("composition") else "", vp_frame) if p).strip()
        if comp_val:
            lines.append(f"Composition: {comp_val}")
        if full_chars:
            lines.append("Characters: " + "; ".join(full_chars) + ".")
        extra_guard = (shot.get("guard") or "").strip().rstrip(".")
        guard_txt = "Single continuous scene from one camera; no text, captions, signs, logos or watermark"
        lines.append(f"Guard: {guard_txt}" + (f"; {extra_guard}." if extra_guard else "."))
        return "\n".join(line for line in lines if line.strip())

    if profile in ("muse-i2v-still", "muse-i2v-action", "muse-i2v-continuous"):
        cam_has_move = bool(CAM_MOVE_RE.search(strip_negated_clauses(shot.get("camera") or "")))
        if profile == "muse-i2v-continuous" or (profile == "muse-i2v-action" and cam_has_move):
            lock_head = f"Exact start image as frame 1, {_scene_lock(shot)}"
        else:
            lock_head = f"Exact start image as frame 1, {_scene_lock(shot, exact_composition=True)}"
        lock_parts = [lock_head]
        if pos:
            lock_parts.append(pos)
        if char_anchors:
            lock_parts.append(char_anchors)
        lock_parts.append(count_end.rstrip("."))
        lines = [
            "Ref Lock: " + "; ".join(lock_parts) + ".",
            f"Camera: {sentence(shot['camera'])}",
        ]
        clip = _legacy_muse_seconds(shot)
        if muse:
            lines.append(_muse_timeline(shot, profile))
        elif profile == "muse-i2v-still":
            lines.append(f"Timeline: 0-{_t(clip)}s all figures hold exact start poses with subtle breathing only, mouths closed.")
        elif profile == "muse-i2v-continuous":
            if shot.get("action"):
                main, _ = _format_action_windows(shot)
                lines.append(f"Timeline: 0-{_t(clip * 0.7)}s starting at frame 1, {main}, unfolding evenly through second {_t(clip * 0.7)}.")
            else:
                lines.append(f"Timeline: 0-{_t(clip)}s keep the scene and subjects consistent as the camera moves steadily.")
        else:
            main, tail = _format_action_windows(shot)
            lines.append(f"Timeline: 0-{_t(clip * 0.4)}s {main}; {_t(clip * 0.4)}-{_t(clip)}s {tail}.")
        only = "Apart from the described light change, nothing else moves." if shot_changes_light(shot) else "Nothing else moves."
        lines.append(f"Ambient: {sentence(shot['ambient'])} {only}")
        lines.append(_guard_line(shot))
        lines.append(_audio_line(shot))
        return "\n".join(lines)

    if profile == "muse-t2v":
        if muse:
            timeline = _muse_timeline(shot, profile)
        else:
            main, tail = _format_action_windows(shot)
            clip = _legacy_muse_seconds(shot)
            timeline = f"Timeline: 0-{_t(clip * 0.4)}s {main}; {_t(clip * 0.4)}-{_t(clip)}s {tail}."
        style_txt = format_style(locks["style"][style], for_video=True)
        lines = [
            f"Shot & Style: {sentence(style_txt)} {sentence(locks['worlds'][world])}",
            f"Scene: {sentence(shot.get('first_frame') or '')}" + (f" {char_anchors}." if char_anchors else ""),
            f"Camera: {sentence(shot['camera'])}",
            timeline,
            f"Ambient: {sentence(shot['ambient'])}",
            _guard_line(shot),
            _audio_line(shot),
        ]
        return "\n".join(line for line in lines if line.strip())

    if profile == "omni-ref":
        main, tail = _format_action_windows(shot)
        refs = locks.get("refs", {})
        lines = []
        depth_ref = shot.get("depth_video") or locks.get("depth_video")
        if depth_ref:
            lines.append(f"Video Ref: {depth_ref} (follow camera trajectory, timing and spatial geometry).")
        if shot.get("refs"):
            lines.append("Image Refs: " + "; ".join(
                f"@image{i} = {r} ({refs[r]['use']})" for i, r in enumerate(shot["refs"], 1)) + ".")
        keep_slots = shot.get("keep_source_slots") or []
        if keep_slots:
            lines.append("Keep from source reference: " + ", ".join(str(x) for x in keep_slots) + ".")
        if shot.get("first_frame"):
            lines.append(f"Scene: {sentence(shot['first_frame'])}")
        if char_anchors:
            lines.append(f"Subjects: {char_anchors}.")
        lines.append(f"Camera: {sentence(shot['camera'])}")
        lines.append(f"Action: {main}. {tail}.")
        lines.append(f"Ambient: {sentence(shot['ambient'])}")
        lines.append(_guard_line(shot))
        lines.append(_audio_line(shot))
        return "\n".join(line for line in lines if line.strip())

    if profile in ("openweights-i2v", "openweights-h3"):
        end_frame = (shot.get("end_frame") or shot.get("last_frame") or "").strip()
        refs_list = shot.get("refs") or []
        depth_ref = shot.get("depth_video") or locks.get("depth_video")
        use_structured_h3 = (profile == "openweights-h3") or bool(shot.get("structured_av") or locks.get("structured_av"))

        if use_structured_h3:
            header = _h3_header(shot, locks)

            # Official H3 guide: [Shot 1] opens with overall style and initial composition, then motion.
            desc_parts = []
            style_txt = format_style((locks.get("style") or {}).get(style) or "", for_video=True)
            if style_txt:
                desc_parts.append(sentence(style_txt))
            if pos:
                desc_parts.append(sentence(pos))
            if char_anchors:
                desc_parts.append(sentence(char_anchors))
            desc_parts.append(f"Camera: {sentence(shot['camera'])}")
            if depth_ref:
                # Keep raw filesystem paths strictly in manifest metadata, never in model prompt prose.
                desc_parts.append("Follow the supplied spatial control trajectory and timing.")
            if shot.get("action"):
                main, tail = _format_action_windows(shot)
                desc_parts.append(f"{main}. {tail}.")
            else:
                stays = "subjects and clothing" if shot_changes_light(shot) else "subjects, clothing, and lighting"
                desc_parts.append(f"Continuous steady progression from <Picture 1> while {stays} remain consistent.")
            if shot.get("ambient"):
                desc_parts.append(sentence(shot["ambient"]))
            desc_parts.append(count_end)
            if not shot.get("multi_shot"):
                desc_parts.append("Single continuous take, full-frame edge to edge, no borders, no text, no logos.")

            sound_parts = [p for p in (shot.get("ambience"), shot.get("foley")) 
                           if str(p or "").strip().rstrip(".").lower() not in ("", "none", "n/a")]
            soundscape = "; ".join(str(p).strip().rstrip(".") for p in sound_parts) + "." if sound_parts else "Very quiet, subtle natural room tone only."
            music_spec = str(shot.get("music") or "").strip()
            if not music_spec or music_spec.lower() in ("none", "no", "n/a", "no music"):
                music_spec = "N/A"
            return "\n\n".join([
                header,
                "integrated_multimodal_description: [Shot 1] " + " ".join(p.strip() for p in desc_parts if p and p.strip()),
                f"overall_soundscape: {soundscape}",
                f"non_diegetic_music: {music_spec}",
            ])

        lock_parts = ["Exact start image as frame 1"]
        if end_frame:
            lock_parts.append("end frame locked to target end keyframe")
        lock_parts.append(_scene_lock(shot))
        if pos:
            lock_parts.append(pos)
        if char_anchors:
            lock_parts.append(char_anchors)
        lock_parts.append(count_end.rstrip("."))
        lines = ["Ref Lock: " + "; ".join(lock_parts) + "."]
        if depth_ref:
            lines.append("Motion Control: Follow supplied spatial control trajectory and timing.")
        if refs_list:
            lines.append("Image Refs: " + "; ".join(f"@image{i} = {r}" for i, r in enumerate(refs_list, 1)) + ".")
        lines.append(f"Camera: {sentence(shot['camera'])}")
        if shot.get("action"):
            main, tail = _format_action_windows(shot)
            lines.append(f"Action: {main}. {tail}.")
        else:
            lines.append("Action: Continuous steady progression from frame 1 while subjects and scene remain consistent.")
        lines.append(f"Ambient: {sentence(shot['ambient'])}")
        lines.append(_flow_guard_line(shot))
        lines.append(_audio_line(shot))
        return "\n".join(line for line in lines if line.strip())

    if profile == "flow-i2v":
        end_frame = (shot.get("end_frame") or shot.get("last_frame") or "").strip()
        lock_parts = ["Start frame locked as frame 1"]
        if end_frame:
            lock_parts.append("end frame locked as final frame")
        lock_parts.append(_scene_lock(shot))
        if pos:
            lock_parts.append(pos)
        if char_anchors:
            lock_parts.append(char_anchors)
        lock_parts.append(count_end.rstrip("."))
        lines = [
            "Ref Lock: " + "; ".join(lock_parts) + ".",
            f"Camera: {sentence(shot['camera'])}",
        ]
        if shot.get("action"):
            main, tail = _format_action_windows(shot)
            lines.append(f"Action: {main}. {tail}.")
        else:
            lines.append("Action: Continuous steady progression from frame 1 while subjects and scene remain consistent.")
        lines.append(f"Ambient: {sentence(shot['ambient'])}")
        lines.append(_flow_guard_line(shot))
        lines.append(_flow_audio_line(shot))
        return "\n".join(line for line in lines if line.strip())

    if profile == "flow-r2v":
        main, tail = _format_action_windows(shot)
        refs = locks.get("refs", {})
        entities = shot.get("character_entities") or []
        if isinstance(entities, str):
            entities = [x.strip() for x in entities.split(",") if x.strip()]
        lines = []
        if entities:
            ent_tags = ", ".join(e if e.startswith("@") else f"@{e}" for e in entities)
            lines.append(f"Character Entity: {ent_tags}.")
        if shot.get("refs"):
            lines.append("Image Refs: " + _ref_sentences(shot["refs"], refs))
        if shot.get("first_frame"):
            lines.append(f"Scene: {sentence(shot['first_frame'])}")
        if char_anchors:
            lines.append(f"Subjects & Wardrobe: {char_anchors}.")
        lines.append(f"Camera: {sentence(shot['camera'])}")
        lines.append(f"Action: {main}. {tail}.")
        lines.append(f"Ambient: {sentence(shot['ambient'])}")
        lines.append(_flow_guard_line(shot))
        lines.append(_flow_audio_line(shot))
        return "\n".join(line for line in lines if line.strip())

    if profile == "flow-t2v":
        main, tail = _format_action_windows(shot)
        style_txt = format_style(locks["style"][style], for_video=True)
        lines = [
            f"Shot & Style: {sentence(style_txt)} {sentence(locks['worlds'][world])}",
            f"Scene: {sentence(shot.get('first_frame') or '')}" + (f" {char_anchors}." if char_anchors else ""),
            f"Camera: {sentence(shot['camera'])}",
            f"Action: {main}. {tail}.",
            f"Ambient: {sentence(shot['ambient'])}",
            _flow_guard_line(shot),
            _flow_audio_line(shot),
        ]
        return "\n".join(line for line in lines if line.strip())

    # grok-r2v
    main, tail = _format_action_windows(shot)
    for field_name, val in (("camera", shot["camera"]), ("action", main), ("end_state", tail)):
        if _GROK_SLOW_RE.search(val):
            raise ValueError(f"{shot['id']} grok-r2v 禁用 slow 类运动词（出现在 {field_name}）：{val!r}")
    cast, _ = cast_line(shot, locks)
    lines = [f"CAST: {cast}"]
    if shot.get("refs"):
        refs = locks.get("refs", {})
        lines.append("REFERENCES: " + "; ".join(
            f"image {i} = {r} ({refs[r]['use']})" for i, r in enumerate(shot["refs"], 1)))
    if char_anchors:
        lines.append(f"CHARACTERS: {char_anchors}.")
    lines.append(f"CAMERA: {sentence(shot['camera'])}")
    dialogue = (shot.get("dialogue") or "").strip()
    after_line = "; hold expression and posture for ~1s after final word" if dialogue else ""
    lines.append(f"ACTION: {main}. {tail}{after_line}.")
    lines.append(f"AMBIENT: {sentence(shot['ambient'])}")
    amb = (shot.get("ambience") or "quiet room tone").strip().rstrip(".")
    foley = (shot.get("foley") or "none").strip().rstrip(".")
    audio_parts = [f"Ambience: {amb}"]
    if foley and foley.lower() != "none":
        audio_parts.append(f"Foley: {foley}")
    if dialogue:
        audio_parts.append(f"Dialogue: {dialogue}")
    else:
        audio_parts.append("Dialogue: none")
    audio_parts.append("Music: none")
    lines.append("AUDIO: " + "; ".join(audio_parts) + ".")
    return "\n".join(lines)


def _lint_mode_for(profile):
    return {
        "i2v-continuous": "i2v-continuous",
        "legacy": "legacy",
        "keyframe": "keyframe",
        "muse-i2v-still": "i2v-still",
        "muse-i2v-action": "i2v-action",
        "muse-i2v-continuous": "i2v-continuous",
        "muse-t2v": "t2v",
        "grok-r2v": "r2v-dialogue",
        "omni-ref": "omni-ref",
        "flow-i2v": "flow-i2v",
        "flow-r2v": "flow-r2v",
        "flow-t2v": "flow-t2v",
        "openweights-i2v": "openweights-i2v",
        "openweights-h3": "openweights-h3",
    }[profile]


def shot_dict_for_lint(shot, locks, segments, style="default", profile="legacy"):
    world, _ = resolve(shot, segments)
    compiled = compile_request(shot, locks, segments, style=style, profile=profile)
    start_txt = shot.get("first_frame") or ""
    if profile in ("legacy", "muse-t2v", "flow-t2v", "keyframe"):
        start_txt = f"{locks['worlds'][world]} {start_txt}".strip()
    vp_meta = {
        k: shot[k]
        for k in (
            "locked_still", "architectural_lock", "shot_size", "framing", "size", "visual",
            "exposure_intent", "exposure_reason", "allow_dark", "dark_reason",
            "framing_reason", "closeup_reason", "scale_role", "hook_insert",
            "transition_intent", "light_change", "end_frame", "last_frame",
        )
        if k in shot
    }
    if profile == "keyframe":
        return {
            "id": shot["id"],
            "raw_prompt": compiled,
            "start": start_txt,
            "light": shot.get("light") or "",
            "camera": shot.get("composition") or "",
            "guard": shot.get("guard") or "",
            "indoor": shot.get("indoor"),
            "no_speech": False,
            **vp_meta,
        }
    is_flow = profile in ("flow-i2v", "flow-r2v", "flow-t2v")
    has_dialogue = bool((shot.get("dialogue") or "").strip())
    if "muse" in shot:
        action = _muse_timeline(shot, profile)
    else:
        main, tail = _format_action_windows(shot)
        action = f"{main} {tail}".strip() if profile != "muse-i2v-still" else "hold exact start pose, mouths closed"
    out = {
        "id": shot["id"],
        "raw_prompt": compiled,
        "start": start_txt,
        "light": shot.get("light") or (locks["worlds"][world] if profile in ("muse-t2v", "flow-t2v") else ""),
        "camera": shot["camera"],
        "action": action,
        "ambient": shot["ambient"],
        "guard": shot.get("guard") or "",
        "audio": _flow_audio_line(shot) if is_flow else (_audio_line(shot) if profile != "grok-r2v" else (shot.get("ambience") or "")),
        "indoor": shot.get("indoor"),
        "no_speech": (not has_dialogue) if (profile == "grok-r2v" or is_flow) else True,
        **vp_meta,
    }
    if is_flow:
        out["ref_count"] = len(shot.get("refs") or [])
        if shot.get("character_entities") is not None:
            out["character_entities"] = shot["character_entities"]
        if shot.get("face_ref_count") is not None:
            out["face_ref_count"] = shot["face_ref_count"]
        flow_model = shot.get("flow_model") or locks.get("flow_model")
        if flow_model:
            out["flow_model"] = flow_model
    if profile == "omni-ref":
        out["ref_count"] = len(shot.get("refs") or [])
        if locks.get("forbidden_source_terms") or shot.get("forbidden_source_terms"):
            out["forbidden_source_terms"] = list(dict.fromkeys([
                *(locks.get("forbidden_source_terms") or []),
                *(shot.get("forbidden_source_terms") or []),
            ]))
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("table")
    ap.add_argument("--out", required=True, help="输出目录；每个 batch 一个 txt")
    ap.add_argument("--shots", help="只拼这些镜头，逗号分隔，如 S13,S35")
    ap.add_argument("--style", default="default", help="locks.style 中的变体名")
    ap.add_argument("--profile", default="i2v-continuous", choices=PROFILES, help="默认输出编译模式（镜头级 profile/backend 字段可逐镜覆盖；旧 15 段台账显式传 legacy）")
    ap.add_argument("--prompt-style", default="classic", choices=PROMPT_STYLES, help="classic 为默认写法；card 按镜头卡和各模型官方结构翻译（可选，镜头级 prompt_style 优先）")
    ap.add_argument("--lint", action="store_true", help="拼装后运行跨字段矛盾与后端能力边界校验，有 error 则退出码 1")
    ap.add_argument("--unit", help="单元目录（含 unit.json）；启用 Gate 1 全集一致性和能力校验，并在 --manifest-json 中写入绑定元数据")
    ap.add_argument("--manifest-json", help="可选输出后端中立的分发清单 JSON（含逐镜 resolved profile / backend_family / prompt / expected_output）")
    args = ap.parse_args()
    try:
        data = load(args.table, profile=args.profile)
    except ValueError as exc:
        raise SystemExit(f"镜头表有误：{exc}") from exc
    locks, segments = data["locks"], data.get("segments", {})
    for s in data["shots"]:
        s.setdefault("prompt_style", args.prompt_style)
    if args.style not in locks["style"]:
        raise SystemExit(f"未定义的风格变体：{args.style}")

    unit = None
    all_resolved_profiles = {s["id"]: resolve_profile(s, args.profile) for s in data["shots"]}
    unit_families: dict[str, str] = {}
    if args.unit:
        unit = unitctl.load_unit(Path(args.unit))
        dispatch_rows = []
        for s in data["shots"]:
            eff_prof = all_resolved_profiles[s["id"]]
            ufam = resolve_unit_family(s, eff_prof, unit)
            unit_families[s["id"]] = ufam
            dispatch_rows.append({
                "shot_id": s["id"],
                "aspect": str(s.get("aspect") or "16:9"),
                "role": str(s.get("role") or "default"),
                "family": ufam,
                "has_dialogue": bool(str(s.get("dialogue") or "").strip()),
            })
        gate = unitctl.check_dispatch(unit, dispatch_rows)
        if not gate["ok"]:
            for err in gate["errors"]:
                print(f"[UNIT GATE ERROR] {err.get('shot_id', '?')} ({err.get('code')}): {err.get('message')}", file=sys.stderr)
            raise SystemExit(1)

    wanted = set(args.shots.split(",")) if args.shots else None
    shots = [s for s in data["shots"] if wanted is None or s["id"] in wanted]
    if wanted and len(shots) != len(wanted):
        raise SystemExit(f"找不到镜头：{', '.join(sorted(wanted - {s['id'] for s in shots}))}")

    default_norm = normalize_profile(args.profile)
    resolved_profiles = {s["id"]: all_resolved_profiles[s["id"]] for s in shots}

    lint_errors = []
    if args.lint:
        has_vp = isinstance(locks.get("visual_policy"), dict)
        has_tr = any(isinstance(s, dict) and s.get("transition_intent") for s in data["shots"])
        if has_vp or has_tr:
            from lint_video_prompt import lint_shot_sequence
            vp = locks.get("visual_policy") if has_vp else None
            seq_rows = [
                shot_dict_for_lint(s, locks, segments, args.style, all_resolved_profiles[s["id"]])
                for s in data["shots"]
            ]
            for issue in lint_shot_sequence(seq_rows, visual_policy=vp, locked=bool((vp or {}).get("strict"))):
                tag = issue.get("shot_id") or "_sequence"
                if issue["severity"] == "error":
                    lint_errors.append(f"{tag} ({issue['code']}): {issue['message']}")
                elif issue["severity"] == "warning":
                    print(f"[LINT WARN] {tag} ({issue['code']}): {issue['message']}", file=sys.stderr)
        for s in shots:
            eff_prof = resolved_profiles[s["id"]]
            issues = check_backend_capability(s, eff_prof)
            issues.extend(
                lint_shot_prompt(
                    shot_dict_for_lint(s, locks, segments, args.style, eff_prof),
                    mode=_lint_mode_for(eff_prof),
                )
            )
            for issue in issues:
                if issue["severity"] == "error":
                    lint_errors.append(f"{s['id']} ({issue['code']}): {issue['message']}")
                elif issue["severity"] == "warning":
                    print(f"[LINT WARN] {s['id']} ({issue['code']}): {issue['message']}", file=sys.stderr)
        if lint_errors:
            for err in lint_errors:
                print(f"[LINT ERROR] {err}", file=sys.stderr)
            raise SystemExit(1)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    batches = {}
    for s in shots:
        key = "selected" if wanted else s.get("batch", "all")
        batches.setdefault(key, []).append(s)
    refs = locks.get("refs", {})
    compiled_by_id: dict[str, str] = {}
    for key, group in batches.items():
        used = list(dict.fromkeys(r for s in group if "muse" not in s for r in s.get("refs", [])))
        head = ""
        if used:
            head = "REFERENCES (attach in this order):\n" + "\n".join(
                f"- {r}: {refs[r]['file']} | {refs[r]['use']}" for r in used) + "\n\n"
        blocks = []
        for s in group:
            eff_prof = resolved_profiles[s["id"]]
            compiled = compile_request(s, locks, segments, args.style, profile=eff_prof)
            compiled_by_id[s["id"]] = compiled
            prof_tag = f" [profile: {eff_prof}]" if eff_prof != default_norm else ""
            ref_tag = f" refs: {', '.join(s['refs'])}" if s.get("refs") else ""
            timing = f"{s.get('seconds', '?')}s"
            if "muse" in s:
                edit = f"edit {timing}, " if s.get("seconds") is not None else ""
                timing = f"{edit}request {s['muse']['requested_seconds']}s"
                ref_tag = f" first frame: {Path(s['frame_image']).name}" if s.get("frame_image") else ""
                if s.get("refs"):
                    ref_tag += f" appearance guides only: {', '.join(s['refs'])}"
            blocks.append(f"===== {s['id']} ({timing}){ref_tag}{prof_tag} =====\n{compiled}")
        body = head + "\n\n".join(blocks)
        name = f"{key}-{args.style}.txt" if args.style != "default" else f"{key}.txt"
        (out / name).write_text(body + "\n", encoding="utf-8")

    if args.manifest_json:
        manifest_rows = []
        for s in shots:
            row = {
                "id": s["id"],
                "batch": s.get("batch", "all"),
                "seconds": s.get("seconds"),
                "profile": resolved_profiles[s["id"]],
                "backend_family": backend_family_for(resolved_profiles[s["id"]]),
                "has_dialogue": bool(str(s.get("dialogue") or "").strip()),
                "refs": list(s.get("refs") or []),
                "ref_roles": [
                    f"{r} ({refs[r]['use']})" if r in refs and refs[r].get("use") else r
                    for r in (s.get("refs") or [])
                ],
                "prompt": compiled_by_id[s["id"]],
                "expected_output": f"raw/{s['id']}/v1/video.mp4",
            }
            if s.get("frame_image"):
                row["frame_image"] = str(s["frame_image"])
            if "muse" in s:
                row["muse"] = s["muse"]
                row["ref_roles"] = [f"{r} (appearance guide only)" for r in row["refs"]]
                if s.get("aspect"):
                    row["aspect"] = s["aspect"]
            ef = s.get("end_frame") or s.get("last_frame")
            if ef:
                row["end_frame"] = str(ef)
            if s.get("depth_video"):
                row["depth_video"] = str(s["depth_video"])
            if s.get("multi_shot") is True:
                row["multi_shot"] = True
            if unit is not None:
                ufam = unit_families[s["id"]]
                aspect_str = str(s.get("aspect") or "16:9")
                aspect_slug = aspect_str.replace(":", "x")
                table_dir = Path(args.table).resolve().parent
                ref_hashes: dict[str, str] = {}
                for rname in row["refs"]:
                    rfile = (refs.get(rname) or {}).get("file")
                    if rfile:
                        cand = Path(rfile) if Path(rfile).is_absolute() else (table_dir / rfile)
                        if cand.is_file():
                            ref_hashes[rname] = unitctl.sha256_file(cand)
                        else:
                            ref_hashes[rname] = str(rfile)
                payload = {
                    "unit_id": unit["unit_id"],
                    "shot_id": s["id"],
                    "aspect": aspect_str,
                    "seconds": s.get("seconds"),
                    "profile": row["profile"],
                    "family": ufam,
                    "binding_hash": unit["pin"]["binding_hash"],
                    "prompt": row["prompt"],
                    "refs": row["refs"],
                    "ref_hashes": ref_hashes,
                }
                if "muse" in row:
                    payload["muse"] = row["muse"]
                    if row.get("frame_image"):
                        payload["frame_sha256"] = unitctl.sha256_file(Path(row["frame_image"]))
                req_blob = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
                row.update({
                    "schema": "sansheng-video/video-request/v1",
                    "unit_id": unit["unit_id"],
                    "shot_id": s["id"],
                    "aspect": aspect_str,
                    "role": str(s.get("role") or "default"),
                    "family": ufam,
                    "binding_hash": unit["pin"]["binding_hash"],
                    "expected_output": f"raw/{s['id']}/{aspect_slug}/a01/video.mp4",
                    "request_hash": "sha256:" + hashlib.sha256(req_blob).hexdigest()[:24],
                })
            manifest_rows.append(row)
        mpath = Path(args.manifest_json)
        mpath.parent.mkdir(parents=True, exist_ok=True)
        mpath.write_text(json.dumps(manifest_rows, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    profile_counts: dict[str, int] = {}
    for eff in resolved_profiles.values():
        profile_counts[eff] = profile_counts.get(eff, 0) + 1
    summary = {"shots": len(shots), "files": len(batches), "style": args.style, "profile": args.profile}
    if len(profile_counts) > 1 or next(iter(profile_counts), default_norm) != default_norm:
        summary["profiles"] = profile_counts
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
