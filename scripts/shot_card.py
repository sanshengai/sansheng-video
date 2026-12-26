"""Model-neutral shot card and its translation into each video model's own prompt structure.

A card says what one shot has to do; the translators decide how each model wants to hear it.
Tables without a card still work: `from_shot` derives one from the existing shot fields.
Sources and check dates live in references/shot-card.md.
"""
from __future__ import annotations

import re

ENDINGS = ("settle", "cut_in_motion", "continue", "land_on_end_frame")
CARD_KEYS = {"purpose", "start", "end", "action", "steps", "camera", "sound", "refs", "keep", "change", "ending"}
ACTION_KEYS = {"who", "part", "move", "amount", "result"}
CAMERA_KEYS = {"move", "from", "to"}
SOUND_KEYS = {"sfx", "ambience"}
REF_KEYS = {"id", "shows", "take", "ignore"}
MOVING_INTENTS = {"action_match": "cut_in_motion", "direction_match": "continue", "whip_pan": "continue"}
NONE = ("", "none", "n/a")


def _text(value) -> str:
    return str(value or "").strip().rstrip(".").strip()


def _sentence(value) -> str:
    text = _text(value)
    return f"{text[:1].upper()}{text[1:]}." if text else ""


def _items(value) -> list[str]:
    values = [value] if isinstance(value, str) else (value or [])
    return [t for t in map(_text, values) if t]


def _join(values) -> str:
    values = list(values)
    return values[0] if len(values) == 1 else ", ".join(values[:-1]) + " and " + values[-1] if values else ""


def _table(value, keys, where, main):
    if value is None:
        return {}
    if isinstance(value, str):
        return {main: value}
    if not isinstance(value, dict) or set(value) - keys:
        raise ValueError(f"{where} 须为文字，或只含 {'、'.join(sorted(keys))} 的对象")
    return dict(value)


def validate(shot: dict, locks: dict) -> dict | None:
    """Check an explicit card. Returns None when the shot has none."""
    if "card" not in shot:
        return None
    label = f"{shot.get('id', '?')} 的镜头卡"
    card = shot["card"]
    if not isinstance(card, dict) or not card:
        raise ValueError(f"{label}为空：至少写 action 或 steps")
    extra = set(card) - CARD_KEYS
    if extra:
        raise ValueError(f"{label}有不认识的字段：{'、'.join(sorted(extra))}")
    action = _table(card.get("action"), ACTION_KEYS, f"{label} action", "move")
    if not _text(action.get("move")) and not _items(card.get("steps")):
        raise ValueError(f"{label}缺主要动作：写 action（一个主动作）或 steps（首尾帧之间的先后变化）")
    _table(card.get("camera"), CAMERA_KEYS, f"{label} camera", "move")
    _table(card.get("sound"), SOUND_KEYS, f"{label} sound", "ambience")
    ending = card.get("ending")
    if ending is not None and ending not in ENDINGS:
        raise ValueError(f"{label} ending 须为 {'、'.join(ENDINGS)} 之一")
    has_end = bool(_text(shot.get("end_frame") or shot.get("last_frame")))
    if ending == "land_on_end_frame" and not has_end:
        raise ValueError(f"{label}要落到尾帧，但这一镜没有 end_frame")
    if has_end and ending in ("cut_in_motion", "continue"):
        raise ValueError(f"{label}有尾帧，ending 只能是 land_on_end_frame，不能写成 {ending}")
    both = {x.lower() for x in _items(card.get("keep"))} & {x.lower() for x in _items(card.get("change"))}
    if both:
        raise ValueError(f"{label}把同一项同时写进 keep 和 change：{'、'.join(sorted(both))}")
    known = locks.get("refs") or {}
    refs = card.get("refs") or []
    if not isinstance(refs, list):
        raise ValueError(f"{label} refs 须为数组")
    for ref in refs:
        if not isinstance(ref, dict) or set(ref) - REF_KEYS or not _text(ref.get("id")) or not _text(ref.get("take")):
            raise ValueError(f"{label} refs 每项须写 id 和 take，可选 shows、ignore")
        if ref["id"] not in known:
            raise ValueError(f"{label}引用了未定义的参考图：{ref['id']}")
    listed = [r["id"] for r in refs]
    if len(listed) != len(set(listed)):
        raise ValueError(f"{label}同一张参考图出现两次：每张图只管一件事")
    if refs and shot.get("refs") and list(shot["refs"]) != listed:
        raise ValueError(f"{label} refs 的顺序与 shot.refs 不一致，上传顺序会对不上")
    return card


def fill_fields(shot: dict, locks: dict) -> None:
    """Let a table that only has cards compile with the classic templates too. Existing fields always win."""
    card = validate(shot, locks)
    if card is None:
        return
    action = _table(card.get("action"), ACTION_KEYS, "action", "move")
    camera = _table(card.get("camera"), CAMERA_KEYS, "camera", "move")
    sound = _table(card.get("sound"), SOUND_KEYS, "sound", "ambience")
    steps = _items(card.get("steps"))
    derived = {
        "first_frame": _text(card.get("start")),
        "action": "; then ".join(steps) if steps else action_text(action),
        "end_state": _text(card.get("end")),
        "camera": camera_text(camera) or "static shot",
        "ambient": "natural ambient motion only",
        "ambience": _text(sound.get("ambience")) or "quiet room tone",
        "foley": _text(sound.get("sfx")) or "none",
        "refs": [r["id"] for r in card.get("refs") or []],
    }
    for key, value in derived.items():
        if value and not shot.get(key):
            shot[key] = value


def action_text(action: dict) -> str:
    who, part, move, amount, result = (_text(action.get(k)) for k in ("who", "part", "move", "amount", "result"))
    subject = f"{who}'s {part}" if who and part else who or part
    text = " ".join(p for p in (subject, move, amount) if p)
    return f"{text}; {result}" if text and result else text or result


def camera_text(camera: dict) -> str:
    move, start, end = (_text(camera.get(k)) for k in ("move", "from", "to"))
    if start and end:
        return f"{move}, from {start} to {end}"
    return f"{move} to {end}" if end else move


def from_shot(shot: dict, locks: dict) -> dict:
    """Normalise a card, deriving whatever is missing from the classic fields."""
    card = dict(validate(shot, locks) or {})
    act = shot.get("action") or ""
    beats = [act] if isinstance(act, str) else list(act)
    explicit = _table(card.get("action"), ACTION_KEYS, "action", "move")
    steps = _items(card.get("steps"))
    if not explicit and not steps:
        beats = _items(beats)
        if len(beats) > 1:
            steps = beats
        elif beats:
            explicit = {"move": beats[0]}
    camera = _table(card.get("camera"), CAMERA_KEYS, "camera", "move")
    sound = _table(card.get("sound"), SOUND_KEYS, "sound", "ambience")
    has_end = bool(_text(shot.get("end_frame") or shot.get("last_frame")))
    intent = str(shot.get("transition_intent") or "").strip().lower()
    ending = card.get("ending") or ("land_on_end_frame" if has_end else MOVING_INTENTS.get(intent, "settle"))
    refs = card.get("refs") or [
        {"id": r, "take": _text(locks["refs"][r].get("use"))} for r in shot.get("refs") or []
    ]
    sfx = _text(sound.get("sfx") if "sfx" in sound else shot.get("foley"))
    ambience = _text(sound.get("ambience") if "ambience" in sound else shot.get("ambience"))
    ambient = _text(shot.get("ambient"))
    return {
        "start": _text(card.get("start") or shot.get("first_frame")),
        "end": _text(card.get("end") or shot.get("end_state")),
        "action": action_text(explicit),
        "steps": steps,
        "camera": camera_text(camera) or _text(shot.get("camera")),
        "sfx": "" if sfx.lower() in NONE else sfx,
        "ambience": "" if ambience.lower() in NONE else ambience,
        "ambient": "" if "card" in shot and ambient == "natural ambient motion only" else ambient,
        "refs": refs,
        "keep": _items(card.get("keep")),
        "change": _items(card.get("change")),
        "ending": ending,
        "dialogue": _text(shot.get("dialogue")),
        "guard": _text(shot.get("guard")),
    }


# ---------------------------------------------------------------- shared sentences

def _motion(card) -> str:
    if card["steps"]:
        steps = card["steps"]
        if len(steps) == 1:
            return _sentence(steps[0])
        return _sentence("; ".join([f"first, {steps[0]}", *(f"then {x}" for x in steps[1:-1]), f"last, {steps[-1]}"]))
    return _sentence(card["action"])


def _ending(card) -> str:
    end = card["end"]
    if card["ending"] == "cut_in_motion":
        return "The clip ends mid-motion, before the movement finishes."
    if card["ending"] == "continue":
        return "The movement is still going when the clip ends."
    if card["ending"] == "land_on_end_frame":
        return ""  # the last frame already shows the end state
    return _sentence(f"by the end, {end}") if end else ""


def _camera(card) -> str:
    cam = card["camera"]
    if not cam:
        return ""
    if re.fullmatch(r"(?:static|fixed|locked(?:-off)?)(?:\s+(?:shot|camera|view|frame))?", cam, re.I):
        return "Static camera."
    return _sentence(cam if re.match(r"(?:the\s+)?camera\b", cam, re.I) else f"camera: {cam}")


def _hold(card) -> str:
    keep = _join(card["keep"])
    if keep:
        return _sentence(f"{keep} stay{'s' if len(card['keep']) == 1 else ''} the same throughout")
    return ""


def _who(shot, locks, *, visible=False) -> str:
    """Explain a private name once. In image-driven shots a plain phrase such as 'the farmer' needs no introduction."""
    table = locks.get("video_characters") or locks.get("characters") or {}
    names = locks.get("names") or {}
    out = []
    for key in shot.get("characters") or []:
        desc = _text(table.get(key))
        name = names.get(key, key.upper())
        if desc and not (visible and re.match(r"(?:the|a|an)\s", name, re.I)):
            out.append(f"{name} is {desc}.")
    return " ".join(out)


def _sound(card) -> str:
    parts = [p for p in (card["sfx"], card["ambience"]) if p] or ["quiet natural room tone"]
    out = f"Audio: {', '.join(parts)}."
    if card["dialogue"]:
        out += f" {_sentence(card['dialogue'])} No music."
    else:
        out += " No music, no speech."
    return out + " No on-screen text."


def _refs_prose(card) -> str:
    """Google: say in plain words which image is which and what to take from it; no tags."""
    order = ("first", "second", "third", "fourth", "fifth", "sixth", "seventh")
    out = []
    for i, ref in enumerate(card["refs"]):
        nth = order[i] if i < len(order) else f"number {i + 1}"
        shows = _text(ref.get("shows"))
        text = f"from the {nth} image{f' ({shows})' if shows else ''}, use only {_text(ref['take'])}"
        if _text(ref.get("ignore")):
            text += f" and ignore {_text(ref['ignore'])}"
        out.append(_sentence(text))
    return " ".join(out)


def _refs_tags(card, tag, first) -> str:
    out = []
    for i, ref in enumerate(card["refs"], first):
        text = f"use {tag.format(i)} only for {_text(ref['take'])}"
        if _text(ref.get("ignore")):
            text += f", not its {_text(ref['ignore'])}"
        out.append(_sentence(text))
    return " ".join(out)


def _paragraph(*parts) -> str:
    return " ".join(p.strip() for p in parts if p and p.strip())


ONE_SHOT = "Single continuous shot, no cuts."


# ---------------------------------------------------------------- translators

def _image_to_video(shot, card, locks, *, opening, both_frames) -> str:
    """Frames already show the scene: spend the words on motion, order and what must not move."""
    if card["ending"] == "land_on_end_frame":
        lead = both_frames
        if card["keep"] and card["change"]:
            hold = _sentence(f"{_join(card['keep'])} stay fixed while {_join(card['change'])} changes")
        else:
            hold = _hold(card)
    else:
        lead, hold = opening, _hold(card)
    return _paragraph(lead, _who(shot, locks, visible=True), hold, _motion(card), _sentence(card["ambient"]), _ending(card),
                      _camera(card), ONE_SHOT, _sentence(card["guard"]), _sound(card))


def _scene(shot, card, locks, style, world, lead="") -> str:
    """Text or reference driven: nothing is given, so every layer has to be written."""
    return _paragraph(lead, _sentence(style), _sentence(card["start"]), _who(shot, locks), _sentence(world), _motion(card),
                      _sentence(card["ambient"]), _hold(card), _ending(card), _camera(card), ONE_SHOT,
                      _sentence(card["guard"]), _sound(card))


def _h3(shot, card, locks, style, header) -> str:
    camera = _camera(card).replace("Camera: ", "The camera moves: ").replace("Static camera.", "The camera holds a static shot.")
    end = "The motion settles into the composition of the last picture as the shot ends." if card["ending"] == "land_on_end_frame" else _ending(card)
    body = _paragraph("[Shot 1]", _sentence(style), _sentence(card["start"]), _who(shot, locks), _hold(card), _motion(card),
                      _sentence(card["ambient"]), camera, end, _sentence(card["guard"]))
    sound = ", ".join(p for p in (card["sfx"], card["ambience"]) if p) or "very quiet natural room tone"
    return "\n\n".join(p for p in (header, f"integrated_multimodal_description: {body}",
                                   f"overall_soundscape: {_sentence(sound)}", "non_diegetic_music: N/A") if p)


def translate(shot, locks, *, profile, style="", world="", h3_header="", muse_audio="", muse_timeline="") -> str:
    card = from_shot(shot, locks)
    if muse_timeline:  # explicit beats already carry the motion
        card.update(action="", steps=[])
    if profile == "flow-i2v":
        return _image_to_video(shot, card, locks, opening="Use the image as the opening frame.",
                               both_frames="Open on the first frame and end exactly on the last frame.")
    if profile in ("muse-i2v-still", "muse-i2v-action", "muse-i2v-continuous"):
        text = _image_to_video(shot, card, locks, opening="Use @Image1 as the first frame.",
                               both_frames="Use @Image1 as the first frame and @Image2 as the last frame.")
        return _muse(text, muse_audio, muse_timeline)
    if profile == "openweights-i2v":
        return _image_to_video(shot, card, locks, opening="Continue from the given first frame.",
                               both_frames="Start on the given first frame and arrive exactly at the given last frame.")
    if profile == "openweights-h3":
        return _h3(shot, card, locks, style, h3_header)
    if profile == "flow-t2v":
        return _scene(shot, card, locks, style, world)
    if profile == "muse-t2v":
        return _muse(_scene(shot, card, locks, style, world), muse_audio, muse_timeline)
    if profile == "flow-r2v":
        return _scene(shot, card, locks, "", "", _refs_prose(card))
    if profile == "omni-ref":
        return _scene(shot, card, locks, "", "", _refs_tags(card, "@image{}", 1))
    if profile == "grok-r2v":
        first = 1 if _text(shot.get("frame_image")) else 0  # a pinned first frame takes <IMAGE_0>
        return _scene(shot, card, locks, "", "", _refs_tags(card, "<IMAGE_{}>", first))
    raise ValueError(f"{profile} 没有镜头卡写法")


def _muse(text, audio, timeline) -> str:
    """Explicit Muse options (beats, mute) stay authoritative over the card's own sound line."""
    if timeline:
        text = f"{text}\n{timeline}"
    if audio:
        text = re.sub(r"Audio: .*?(?= No on-screen text\.)", "", text, count=1).replace("  ", " ") + f"\n{audio}"
    return text
