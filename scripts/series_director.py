"""Turn editorial intent into deterministic motion decisions. No inferred facts."""
from __future__ import annotations

import math
import re

from check_readability import count_chars, required_hold
from production_timeline import number, nonempty

# The first treatment is the default. Overrides can only switch compatible payloads.
CHOICES = {
    "open": ("headline", "focus"), "emphasize": ("focus", "headline"),
    "ask": ("question", "headline"), "answer": ("reveal", "definition"),
    "explain": ("definition", "reveal"), "cite": ("quote",),
    "compare": ("comparison",), "process": ("steps", "flow"),
    "sequence": ("chronology", "steps"), "cause": ("flow", "steps"),
    "verify": ("checklist", "summary"), "conclude": ("summary", "checklist"),
    "measure": ("metric",), "rank": ("bars", "table"), "trend": ("line", "table"),
    "lookup": ("table", "bars"), "show": ("evidence",),
}
ITEMS = {"comparison", "steps", "chronology", "flow", "checklist", "summary"}
DATA = {"metric", "bars", "line", "table"}


def fields(obj, required, optional=()):
    if not isinstance(obj, dict) or set(required) - obj.keys() or obj.keys() - set(required) - set(optional):
        raise ValueError(f"expected {sorted(required)}, optional {sorted(optional)}")


def luminance(color):
    if not isinstance(color, str) or not re.fullmatch("#[a-fA-F0-9]{6}", color):
        raise ValueError("use six-digit hex colors")
    rgb = [int(color[i:i+2], 16)/255 for i in (1, 3, 5)]
    return .05 + sum(w * (n / 12.92 if n <= .04045 else ((n+.055)/1.055)**2.4)
                     for w, n in zip((.2126, .7152, .0722), rgb))


def validate_style(style):
    fields(style, ("id", "version", "canvas", "paper", "ink", "accent", "gap", "caption_cps",
                   "scale", "layout", "audio", "bookends"), ("target_lufs", "sequence", "quiet_intents"))
    for key in ("id", "version"):
        nonempty(style[key], key)
    if (not isinstance(style["canvas"], list) or len(style["canvas"]) != 2
            or any(type(x) is not int or x % 2 or not 240 <= x <= 8192 for x in style["canvas"])):
        raise ValueError("expected even canvas dimensions")
    bg = luminance(style["paper"])
    for key in ("ink", "accent"):
        fg = luminance(style[key])
        if max(fg, bg) / min(fg, bg) < 4.5:
            raise ValueError("insufficient text contrast")
    if type(style["audio"]) is not bool:
        raise ValueError("declare audio policy")
    if style["audio"] and not -70 <= number(style.get("target_lufs"), "target_lufs") <= -5:
        raise ValueError("specify loudness target")
    if (not 0 <= number(style["gap"], "gap") or not 0 < number(style["caption_cps"], "cps")
            or not .8 <= number(style["scale"], "scale") <= 1.4):
        raise ValueError("invalid pacing or scale")
    if not isinstance(style["layout"], dict):
        raise ValueError("layout must be an object")
    for intent, kind in style["layout"].items():
        if kind not in CHOICES.get(intent, ()):
            raise ValueError(f"incompatible treatment for {intent}")
    for key in ("sequence", "quiet_intents"):
        if key in style:
            items = style[key]
            if not isinstance(items, list) or not items or any(i not in CHOICES for i in items):
                raise ValueError(f"invalid {key}")
    ends = style["bookends"]
    if not isinstance(ends, list) or len(ends) != 2 or any(i not in CHOICES for i in ends):
        raise ValueError("specify opening and closing intent")


def treatment(visual, style, facts):
    intent = visual.get("intent")
    if intent not in CHOICES:
        raise ValueError(f"unknown intent {intent}")
    kind = style["layout"].get(intent, CHOICES[intent][0])
    required = ["intent", "title"]
    strings = [nonempty(visual.get("title"), "title")]
    detail = {}
    if kind in ITEMS:
        required.append("items")
        items = visual.get("items")
        if not isinstance(items, list) or not 2 <= len(items) <= (2 if kind == "comparison" else 5):
            raise ValueError(f"wrong item count for {kind}")
        strings.extend(nonempty(x, "item") for x in items)
    elif kind in DATA:
        required.append("fact")
        key = nonempty(visual.get("fact"), "fact id")
        data = facts.get(key)
        fields(data, ("unit", "source", "points"))
        points = data["points"]
        unit = nonempty(data["unit"], "unit")
        strings.append(nonempty(data["source"], "source"))
        if not isinstance(points, list) or not (len(points) == 1 if kind == "metric" else 2 <= len(points) <= 6):
            raise ValueError("wrong number of data points")
        labels = set()
        for point in points:
            if not isinstance(point, list) or len(point) != 2:
                raise ValueError("expected [label, value]")
            label = nonempty(point[0], "label")
            value = number(point[1], "value")
            if label in labels or (kind == "bars" and value < 0):
                raise ValueError("ambiguous labels or negative bar value")
            labels.add(label)
            strings.extend([label, str(value), unit])
        values = [p[1] for p in points]
        if any(abs(v) > 2**53-1 for v in values) or not math.isfinite(max(values)-min(values)):
            raise ValueError("unsafe chart range")
        detail["data"] = data
    else:
        for key in {"definition": ["body"], "reveal": ["body"], "quote": ["source"],
                    "evidence": ["image", "source"]}.get(kind, []):
            required.append(key)
            value = nonempty(visual.get(key), key)
            if key != "image":
                strings.append(value)
    fields(visual, required, ("still",))
    if type(visual.get("still", False)) is not bool:
        raise ValueError("still must be boolean")
    count = sum(count_chars(s) for s in strings)
    return {"component": kind, "min_hold": required_hold(count), **detail}


def direct(style, timeline):
    """Called after production_timeline.resolve. Keep the source clock untouched."""
    validate_style(style)
    if timeline["canvas"] != style["canvas"] or timeline["fps"] != 30 or timeline["requires_audio"] != style["audio"]:
        raise ValueError("template canvas, fps or audio drift")
    if any("sound" in e for e in timeline["events"]):
        raise ValueError("mix supplemental cues upstream or use the native sound adapter")
    if any(e["timing_basis"] == "estimated" for e in timeline["events"]):
        raise ValueError("resolve estimated timings before production")
    if not timeline.get("sound_design"):
        raise ValueError("explicit sound design required")
    expected = ["mix"] if style["audio"] else []
    for row in timeline["sound_design"]:
        if row.get("source_elements", []) != expected or row["mode"] != ("source" if expected else "quiet"):
            raise ValueError("use one final mix or intentional quiet")
    if style["audio"] != ("mix" in timeline):
        raise ValueError("mix file and template audio policy differ")
    previous, last_motion, result = 0, -math.inf, []
    for e in sorted(timeline["events"], key=lambda x: x["start"]):
        length = e["end"] - e["start"]
        if "caption" in e and count_chars(e["caption"]) > length * style["caption_cps"] + 1e-8:
            raise ValueError(f"{e['id']}: caption too fast")
        v = e.get("visual")
        if v is None:
            continue
        if previous != e["start"]:
            raise ValueError(f"{e['id']}: visual gap or overlap")
        previous = e["end"]
        row = treatment(v, style, timeline.get("facts", {}))
        if length + 1e-8 < row["min_hold"]:
            raise ValueError(f"{e['id']}: needs {row['min_hold']:.2f}s of complete reading time")
        # Quiet beats retain all their information. No word or visual is removed.
        reason = ("authored still" if v.get("still") or v["intent"] in style.get("quiet_intents", []) else
                  "rest" if e["start"] - last_motion < style["gap"] else
                  "reading budget" if length < row["min_hold"] + .5 else "accent")
        if reason == "accent":
            last_motion = e["start"]
        result.append({"id": e["id"], "intent": v["intent"], **row,
                       "reason": reason, "motion": .5 if reason == "accent" else 0})
    if not result or previous != timeline["duration"]:
        raise ValueError("visual coverage incomplete")
    if [result[0]["intent"], result[-1]["intent"]] != style["bookends"]:
        raise ValueError("opening or closing intent drift")
    if "sequence" in style and [r["intent"] for r in result] != style["sequence"]:
        raise ValueError("template sequence drift")
    return result
