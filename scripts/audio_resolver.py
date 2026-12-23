#!/usr/bin/env python3
"""Local-first orthogonal audio resolver with 10-20% pragmatic tolerance & anti-fatigue decay.

Operates cleanly on any `sansheng-video/audio-catalog/v3` JSON catalog (zero private
dependencies). Enforces:
1. Hard constraints (rights, project scope, dialogue vocal-safety, visible action, event window).
2. Soft preferences (UCS-Lite class compatibility, mood adjacency, energy +/-1, texture).
3. Three-tier pragmatic outcome: `exact` (>=0.86), `pragmatic_substitute` (0.72..0.86, with
   optional FFmpeg vocal-pocket EQ nudge), or formal `gap_receipt` (<0.72) before external/AI fallback.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
from typing import Any

SCHEMA_ID = "sansheng-video/audio-catalog/v3"

BGM_CLASSES = (
    "BGM_EXPLAIN", "BGM_TECH", "BGM_BIZ_NEWS", "BGM_HISTORY", "BGM_WARM",
    "BGM_UPBEAT", "BGM_TENSION", "BGM_PROMO", "BGM_REFLECT", "BGM_OUTRO",
)
SFX_CLASSES = (
    "SFX_UI", "SFX_SWISH", "SFX_IMPACT", "SFX_BUILD", "SFX_DATA", "SFX_TIME",
    "SFX_OFFICE", "SFX_MEDIA", "SFX_FOLEY", "AMB_ROOM", "AMB_CITY_NATURE", "SFX_REACTION",
)
ALL_CLASSES = BGM_CLASSES + SFX_CLASSES

CORE_BGM_QUOTAS: dict[str, int] = {
    "BGM_EXPLAIN": 6,
    "BGM_TECH": 5,
    "BGM_BIZ_NEWS": 5,
    "BGM_HISTORY": 4,
    "BGM_WARM": 4,
    "BGM_UPBEAT": 4,
    "BGM_TENSION": 4,
    "BGM_PROMO": 3,
    "BGM_REFLECT": 3,
    "BGM_OUTRO": 2,
}
CORE_SFX_QUOTAS: dict[str, int] = {
    "SFX_UI": 12,
    "SFX_SWISH": 10,
    "SFX_IMPACT": 10,
    "SFX_BUILD": 8,
    "SFX_DATA": 8,
    "SFX_TIME": 6,
    "SFX_OFFICE": 8,
    "SFX_MEDIA": 6,
    "SFX_FOLEY": 10,
    "AMB_ROOM": 6,
    "AMB_CITY_NATURE": 8,
    "SFX_REACTION": 4,
}

# Bilingual lookup aliases (canonical IDs live in catalog; Chinese aliases live strictly here)
CLASS_ALIASES: dict[str, str] = {
    "explain": "BGM_EXPLAIN", "科普": "BGM_EXPLAIN", "讲解": "BGM_EXPLAIN", "教学": "BGM_EXPLAIN", "理性科普": "BGM_EXPLAIN",
    "tech": "BGM_TECH", "科技": "BGM_TECH", "ai": "BGM_TECH", "数字产品": "BGM_TECH", "科技脉冲": "BGM_TECH",
    "news": "BGM_BIZ_NEWS", "business": "BGM_BIZ_NEWS", "新闻": "BGM_BIZ_NEWS", "商业": "BGM_BIZ_NEWS", "商业新闻": "BGM_BIZ_NEWS", "财经": "BGM_BIZ_NEWS", "纪实": "BGM_BIZ_NEWS",
    "history": "BGM_HISTORY", "历史": "BGM_HISTORY", "人文": "BGM_HISTORY", "传记": "BGM_HISTORY", "国风": "BGM_HISTORY", "古风": "BGM_HISTORY",
    "warm": "BGM_WARM", "温暖": "BGM_WARM", "日常": "BGM_WARM", "生活": "BGM_WARM", "亲子": "BGM_WARM", "治愈": "BGM_WARM", "叙事": "BGM_WARM", "故事": "BGM_WARM",
    "upbeat": "BGM_UPBEAT", "轻快": "BGM_UPBEAT", "轻松": "BGM_UPBEAT", "律动": "BGM_UPBEAT", "vlog": "BGM_UPBEAT", "钩子": "BGM_UPBEAT", "俏皮": "BGM_UPBEAT",
    "tension": "BGM_TENSION", "悬念": "BGM_TENSION", "悬疑": "BGM_TENSION", "调查": "BGM_TENSION", "反转": "BGM_TENSION", "紧张": "BGM_TENSION",
    "promo": "BGM_PROMO", "宣传": "BGM_PROMO", "发布": "BGM_PROMO", "品牌": "BGM_PROMO", "高潮": "BGM_PROMO", "史诗": "BGM_PROMO",
    "reflect": "BGM_REFLECT", "沉思": "BGM_REFLECT", "回忆": "BGM_REFLECT", "留白": "BGM_REFLECT", "安静": "BGM_REFLECT", "情感": "BGM_REFLECT", "抒情": "BGM_REFLECT",
    "outro": "BGM_OUTRO", "片尾": "BGM_OUTRO", "收尾": "BGM_OUTRO", "结束": "BGM_OUTRO",
    "ui": "SFX_UI", "点击": "SFX_UI", "交互": "SFX_UI", "弹窗": "SFX_UI", "弹出": "SFX_UI", "提示": "SFX_UI", "通知": "SFX_UI", "叮": "SFX_UI", "按钮": "SFX_UI",
    "swish": "SFX_SWISH", "whoosh": "SFX_SWISH", "转场": "SFX_SWISH", "掠过": "SFX_SWISH", "风声转场": "SFX_SWISH",
    "impact": "SFX_IMPACT", "重击": "SFX_IMPACT", "重音": "SFX_IMPACT", "boom": "SFX_IMPACT", "低音下潜": "SFX_IMPACT", "下潜": "SFX_IMPACT", "印章": "SFX_IMPACT", "落版": "SFX_IMPACT", "强调": "SFX_IMPACT",
    "build": "SFX_BUILD", "riser": "SFX_BUILD", "拉升": "SFX_BUILD", "上升": "SFX_BUILD", "蓄力": "SFX_BUILD", "铺垫": "SFX_BUILD", "倒放": "SFX_BUILD", "章节音标": "SFX_BUILD",
    "data": "SFX_DATA", "数据": "SFX_DATA", "扫描": "SFX_DATA", "故障": "SFX_DATA", "glitch": "SFX_DATA", "脉冲": "SFX_DATA",
    "time": "SFX_TIME", "时钟": "SFX_TIME", "倒计时": "SFX_TIME", "心跳": "SFX_TIME", "滴答": "SFX_TIME",
    "office": "SFX_OFFICE", "办公": "SFX_OFFICE", "键盘": "SFX_OFFICE", "打字": "SFX_OFFICE", "翻页": "SFX_OFFICE", "翻书": "SFX_OFFICE", "纸张": "SFX_OFFICE", "书写": "SFX_OFFICE",
    "media": "SFX_MEDIA", "快门": "SFX_MEDIA", "相机": "SFX_MEDIA", "胶片": "SFX_MEDIA", "新闻提示": "SFX_MEDIA", "电讯": "SFX_MEDIA",
    "foley": "SFX_FOLEY", "拟音": "SFX_FOLEY", "脚步": "SFX_FOLEY", "开关门": "SFX_FOLEY", "动作": "SFX_FOLEY",
    "room": "AMB_ROOM", "环境": "AMB_ROOM", "室内": "AMB_ROOM", "室内环境": "AMB_ROOM", "房间底噪": "AMB_ROOM", "咖啡馆": "AMB_ROOM", "教室": "AMB_ROOM",
    "city": "AMB_CITY_NATURE", "nature": "AMB_CITY_NATURE", "城市": "AMB_CITY_NATURE", "自然": "AMB_CITY_NATURE", "雨声": "AMB_CITY_NATURE", "风声": "AMB_CITY_NATURE", "海浪": "AMB_CITY_NATURE",
    "reaction": "SFX_REACTION", "反馈": "SFX_REACTION", "成功": "SFX_REACTION", "搞笑": "SFX_REACTION", "掌声": "SFX_REACTION", "答对": "SFX_REACTION", "完成": "SFX_REACTION",
}

MOOD_ALIASES: dict[str, str] = {
    "calm": "calm", "平静": "calm", "安静": "calm", "宁静": "calm", "舒缓": "calm",
    "warm": "warm", "温暖": "warm", "温柔": "warm", "治愈": "warm", "柔和": "warm",
    "focused": "focused", "专注": "focused", "理性": "focused", "冷静": "focused", "客观": "focused", "中立": "focused", "克制": "focused", "专业": "focused", "科技": "focused",
    "upbeat": "upbeat", "轻快": "upbeat", "明亮": "upbeat", "活力": "upbeat", "振奋": "upbeat", "愉悦": "upbeat", "好奇": "upbeat", "昂扬": "upbeat", "动感": "upbeat", "节奏": "upbeat",
    "playful": "playful", "俏皮": "playful", "轻松": "playful", "幽默": "playful", "轻喜剧": "playful",
    "serious": "serious", "严肃": "serious", "庄重": "serious", "厚重": "serious", "深沉": "serious", "纪实": "serious",
    "tense": "tense", "紧张": "tense", "紧迫": "tense", "压迫": "tense", "危机": "tense",
    "mysterious": "mysterious", "悬疑": "mysterious", "悬念": "mysterious", "神秘": "mysterious",
    "epic": "epic", "史诗": "epic", "宏大": "epic", "高潮": "epic", "燃": "epic",
    "melancholy": "melancholy", "忧郁": "melancholy", "怀旧": "melancholy", "回忆": "melancholy", "沉思": "melancholy",
}

# Specific physical-sound alias -> semantic tokens (prevents broad class_id collapse like "键盘"->"厚书合上"!)
ALIAS_ACTION_HINTS: dict[str, tuple[str, ...]] = {
    "点击": ("click", "tap", "button", "点击", "轻点"),
    "按钮": ("click", "button", "tap", "按钮", "点击"),
    "弹窗": ("pop", "popup", "弹窗", "弹出", "气泡"),
    "弹出": ("pop", "popup", "弹出", "弹窗", "气泡"),
    "提示": ("notice", "ding", "chime", "notify", "提示", "通知"),
    "通知": ("notice", "phone", "notify", "通知", "提示"),
    "叮": ("ding", "chime", "bell", "叮", "清脆"),
    "掠过": ("whoosh", "swish", "掠过", "风声"),
    "风声转场": ("whoosh", "wind", "transition", "转场", "风声"),
    "印章": ("stamp", "seal", "印章", "落槌"),
    "落版": ("stamp", "boom", "hit", "落版", "落槌", "重击"),
    "低音下潜": ("sub", "drop", "bass", "boom", "下潜", "低音"),
    "下潜": ("sub", "drop", "bass", "下潜", "低音"),
    "重击": ("impact", "hit", "boom", "重击", "重音"),
    "重音": ("impact", "hit", "boom", "accent", "重音", "重击"),
    "拉升": ("riser", "rise", "build", "拉升", "上升"),
    "上升": ("riser", "rise", "build", "上升", "拉升"),
    "蓄力": ("riser", "build", "tension", "蓄力", "铺垫"),
    "倒放": ("reverse", "suck", "倒放"),
    "扫描": ("scan", "radar", "data", "扫描"),
    "故障": ("glitch", "static", "error", "故障", "失真"),
    "glitch": ("glitch", "static", "故障"),
    "脉冲": ("pulse", "beep", "data", "脉冲"),
    "时钟": ("clock", "tick", "时钟", "滴答"),
    "滴答": ("tick", "clock", "stopwatch", "滴答", "秒表"),
    "倒计时": ("countdown", "stopwatch", "tick", "倒计时", "秒表"),
    "心跳": ("heart", "heartbeat", "心跳"),
    "键盘": ("typing", "keyboard", "key", "键盘", "敲击", "打字"),
    "打字": ("typing", "keyboard", "key", "打字", "键盘", "敲击"),
    "翻页": ("pages", "page", "flip", "翻页", "书页"),
    "翻书": ("pages", "book", "page", "翻书", "翻页"),
    "纸张": ("paper", "pages", "纸张", "翻页"),
    "书写": ("writing", "pen", "chalk", "书写", "写字", "粉笔"),
    "快门": ("shutter", "camera", "flash", "快门", "相机"),
    "相机": ("camera", "shutter", "flash", "相机", "快门"),
    "胶片": ("film", "reel", "tape", "projector", "胶片", "放映", "磁带"),
    "电讯": ("telegraph", "morse", "radio", "telex", "电讯", "电报", "播报"),
    "新闻提示": ("news", "telex", "flash", "chime", "新闻"),
    "脚步": ("step", "steps", "foot", "walk", "脚步", "走路"),
    "开关门": ("door", "open", "close", "门", "开门", "关门"),
    "咖啡馆": ("cafe", "coffee", "room", "library", "咖啡"),
    "教室": ("school", "classroom", "bell", "校园", "教室"),
    "房间底噪": ("room", "ambient", "study", "clock", "室内", "底声"),
    "雨声": ("rain", "雨", "细雨"),
    "风声": ("wind", "风", "树叶"),
    "海浪": ("sea", "wave", "coast", "ocean", "海浪", "海岸"),
    "城市": ("city", "street", "traffic", "urban", "城市", "街道"),
    "自然": ("birds", "park", "crickets", "forest", "nature", "自然", "鸟", "虫鸣"),
    "掌声": ("applause", "clap", "cheer", "掌声", "鼓掌"),
    "答对": ("success", "correct", "ding", "chime", "答对", "成功"),
    "成功": ("success", "complete", "win", "成功", "完成"),
    "完成": ("success", "complete", "done", "完成", "成功"),
    "搞笑": ("comedy", "boing", "pop", "playful", "搞笑", "滑稽"),
}

# Bilingual synonym expansion for explicit `action` parameter
ACTION_SYNONYMS: dict[str, tuple[str, ...]] = {
    **ALIAS_ACTION_HINTS,
    "typing": ("typing", "keyboard", "键盘", "打字"),
    "keyboard": ("typing", "keyboard", "键盘", "打字"),
    "pages": ("pages", "page", "book", "翻页", "翻书"),
    "stamp": ("stamp", "seal", "印章", "落槌"),
    "heart": ("heart", "heartbeat", "心跳"),
    "step": ("step", "steps", "foot", "脚步"),
    "rain": ("rain", "雨"),
    "wave": ("sea", "wave", "coast", "海浪"),
    "shutter": ("shutter", "camera", "flash", "快门"),
}


def _expand_action_tokens(raw_action: str) -> list[str]:
    s = raw_action.strip().lower()
    if not s:
        return []
    toks = [s]
    if s in ACTION_SYNONYMS:
        toks.extend(ACTION_SYNONYMS[s])
    return list(dict.fromkeys(t.lower() for t in toks if t))

# Controlled pragmatic class transfer matrix (never crosses incompatible polarities)
CLASS_COMPAT: dict[tuple[str, str], float] = {
    ("BGM_TECH", "BGM_EXPLAIN"): 0.84,
    ("BGM_EXPLAIN", "BGM_TECH"): 0.80,
    ("BGM_BIZ_NEWS", "BGM_EXPLAIN"): 0.84,
    ("BGM_BIZ_NEWS", "BGM_TECH"): 0.82,
    ("BGM_EXPLAIN", "BGM_BIZ_NEWS"): 0.80,
    ("BGM_WARM", "BGM_REFLECT"): 0.84,
    ("BGM_REFLECT", "BGM_WARM"): 0.84,
    ("BGM_HISTORY", "BGM_REFLECT"): 0.82,
    ("BGM_HISTORY", "BGM_PROMO"): 0.78,
    ("BGM_UPBEAT", "BGM_WARM"): 0.78,
    ("BGM_UPBEAT", "BGM_EXPLAIN"): 0.80,
    ("BGM_TENSION", "BGM_BIZ_NEWS"): 0.78,
    ("BGM_PROMO", "BGM_TECH"): 0.82,
    ("BGM_PROMO", "BGM_UPBEAT"): 0.80,
    ("BGM_OUTRO", "BGM_WARM"): 0.82,
    ("BGM_OUTRO", "BGM_REFLECT"): 0.82,
    ("SFX_DATA", "SFX_UI"): 0.82,
    ("SFX_UI", "SFX_DATA"): 0.80,
    ("SFX_OFFICE", "SFX_UI"): 0.76,
    ("SFX_MEDIA", "SFX_IMPACT"): 0.78,
    ("SFX_BUILD", "SFX_SWISH"): 0.78,
    ("SFX_REACTION", "SFX_UI"): 0.80,
}

# Symmetric mood compatibility scores (adjacent moods = 0.80-0.88; opposite = 0.0)
_MOOD_PAIRS: dict[tuple[str, str], float] = {
    ("calm", "warm"): 0.88, ("calm", "focused"): 0.86, ("calm", "melancholy"): 0.80,
    ("warm", "upbeat"): 0.80, ("warm", "playful"): 0.82, ("warm", "melancholy"): 0.80, ("warm", "focused"): 0.78,
    ("focused", "serious"): 0.86, ("focused", "upbeat"): 0.76, ("focused", "tense"): 0.72,
    ("upbeat", "playful"): 0.88, ("upbeat", "epic"): 0.76,
    ("serious", "tense"): 0.84, ("serious", "epic"): 0.82, ("serious", "melancholy"): 0.78,
    ("tense", "mysterious"): 0.88, ("tense", "epic"): 0.78,
    ("mysterious", "melancholy"): 0.76, ("mysterious", "serious"): 0.80,
}


def canonical_class(raw: str | None) -> str | None:
    if not raw:
        return None
    s = str(raw).strip()
    if s.upper() in ALL_CLASSES:
        return s.upper()
    return CLASS_ALIASES.get(s.lower()) or CLASS_ALIASES.get(s)


def canonical_mood(raw: str | None) -> str | None:
    if not raw:
        return None
    s = str(raw).strip()
    return MOOD_ALIASES.get(s.lower()) or MOOD_ALIASES.get(s)


def mood_similarity(a: str, b: str) -> float:
    if a == b:
        return 1.0
    return _MOOD_PAIRS.get((a, b)) or _MOOD_PAIRS.get((b, a)) or 0.25


def class_similarity(wanted: str, actual: str) -> float:
    if wanted == actual:
        return 1.0
    return CLASS_COMPAT.get((wanted, actual), 0.0)


def load_catalog(path: Path) -> dict[str, Any]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("schema") != SCHEMA_ID:
        raise ValueError(f"Expected catalog schema {SCHEMA_ID}")
    if not isinstance(data.get("assets"), list):
        raise ValueError("Catalog assets must be an array")
    return data


def resolve_audio(
    catalog: dict[str, Any],
    *,
    kind: str,
    class_id: str | None = None,
    mood: str | None = None,
    energy: int | None = None,
    texture: str | None = None,
    action: str | None = None,
    scene: str | None = None,
    under_dialogue: bool = False,
    event_window_ms: int | None = None,
    project: str = "",
    recent_asset_ids: list[str] | None = None,
    limit: int = 3,
    allow_extended: bool = True,
) -> dict[str, Any]:
    """Resolve an audio cue local-first with strict hard constraints + 10-20% soft tolerance."""
    assets = catalog.get("assets") or []
    if not assets:
        return {
            "status": "gap",
            "match_tier": "none",
            "candidates": [],
            "gap_receipt": {
                "reason": "catalog_empty",
                "fallback_allowed": False,
                "message": "Audio catalog contains zero assets",
            },
        }

    req_class = canonical_class(class_id) if class_id else None
    if class_id and not req_class:
        return {
            "status": "gap",
            "match_tier": "none",
            "candidates": [],
            "gap_receipt": {
                "reason": "unknown_vocabulary",
                "field": "class_id",
                "raw_value": class_id,
                "fallback_allowed": False,
                "message": f"Unrecognized class_id '{class_id}'; fix query term instead of blindly falling back",
            },
        }
    req_mood = canonical_mood(mood) if mood else None
    if mood and not req_mood:
        return {
            "status": "gap",
            "match_tier": "none",
            "candidates": [],
            "gap_receipt": {
                "reason": "unknown_vocabulary",
                "field": "mood",
                "raw_value": mood,
                "fallback_allowed": False,
                "message": f"Unrecognized mood '{mood}'",
            },
        }

    recent = list(recent_asset_ids or [])
    req_action = (action or "").strip().lower()
    req_action_toks = _expand_action_tokens(req_action)
    raw_cls_key = str(class_id or "").strip().lower()
    alias_hint_toks = list(ALIAS_ACTION_HINTS.get(raw_cls_key) or ALIAS_ACTION_HINTS.get(str(class_id or "").strip()) or ())
    req_scene = (scene or "").strip().lower()
    req_texture = (texture or "").strip().lower()

    tiers_order = ["core", "extended"] if allow_extended else ["core"]
    scored: list[dict[str, Any]] = []
    examined_core = 0
    examined_ext = 0

    for a in assets:
        if not isinstance(a, dict):
            continue
        tier = a.get("tier")
        if tier == "legacy_archived":
            continue
        if tier == "project_locked" and (not project or a.get("project_scope") != project):
            continue
        if tier not in tiers_order and tier != "project_locked":
            continue
        ak = a.get("kind")
        if ak != kind:
            if not (kind == "sfx" and ak == "ambience" and req_class and req_class.startswith("AMB_")):
                continue
        if tier == "core":
            examined_core += 1
        else:
            examined_ext += 1

        # ── Hard Constraints (NEVER relaxed by 10-20% tolerance) ──
        if a.get("rights_tier") == "R4":
            continue
        if under_dialogue:
            if a.get("vocals") == "lyrics":
                continue
            if a.get("dialogue_fit") == "clash_avoid":
                continue
        if event_window_ms is not None and kind == "sfx":
            tr = a.get("transient_ms") or {}
            active_ms = int(tr.get("active_duration_ms") or a.get("duration_ms") or 0)
            if active_ms > event_window_ms + 80:
                continue
        if req_action_toks:
            act_pool = [str(x).lower() for x in (a.get("actions") or [])]
            sid = str(a.get("sound_id") or "").lower()
            title = str(a.get("title") or "").lower()
            hay = " ".join([*act_pool, sid, title, str(a.get("asset_id") or "").lower()])
            if not any(tok in hay for tok in req_action_toks):
                continue

        # ── Soft Preference Scoring (Normalized over active dimensions) ──
        weighted_sum = 0.0
        weight_total = 0.0
        notes: list[str] = []

        if req_class:
            cs = class_similarity(req_class, str(a.get("class_id") or ""))
            if cs <= 0.0:
                continue  # Incompatible functional bucket
            weighted_sum += 0.40 * cs
            weight_total += 0.40
            if cs < 1.0:
                notes.append(f"class_substitute:{req_class}->{a.get('class_id')}")

        if req_mood:
            ms = mood_similarity(req_mood, str(a.get("mood") or ""))
            if ms < 0.50:
                continue  # Opposite emotional polarity hard block
            weighted_sum += 0.25 * ms
            weight_total += 0.25
            if ms < 1.0:
                notes.append(f"mood_adjacent:{req_mood}->{a.get('mood')}")

        if energy is not None:
            diff = abs(int(a.get("energy") or 3) - int(energy))
            es = max(0.0, 1.0 - 0.28 * diff)
            weighted_sum += 0.15 * es
            weight_total += 0.15
            if diff > 0:
                notes.append(f"energy_delta:{diff}")

        if under_dialogue:
            ds = 1.0 if a.get("dialogue_fit") == "excellent" else 0.82
            weighted_sum += 0.15 * ds
            weight_total += 0.15

        if req_texture:
            ts = 1.0 if str(a.get("texture") or "").lower() == req_texture else 0.65
            weighted_sum += 0.10 * ts
            weight_total += 0.10

        if req_scene:
            sc_pool = [str(x).lower() for x in (a.get("scenes") or [])]
            ss = 1.0 if any(req_scene in s for s in sc_pool) else 0.60
            weighted_sum += 0.10 * ss
            weight_total += 0.10

        # Physical sound-hint discrimination when caller queries a specific Chinese alias (e.g. "键盘", "印章", "心跳")
        if alias_hint_toks and not req_action_toks:
            act_pool = [str(x).lower() for x in (a.get("actions") or [])]
            title_low = str(a.get("title") or "").lower()
            hay = " ".join([*act_pool, str(a.get("sound_id") or "").lower(), title_low, str(a.get("asset_id") or "").lower()])
            title_direct = (raw_cls_key in title_low) or any(tok.lower() in title_low for tok in alias_hint_toks)
            matched_hint = title_direct or any(tok.lower() in hay for tok in alias_hint_toks)
            hs = 1.0 if title_direct else (0.88 if matched_hint else 0.48)
            weighted_sum += 0.35 * hs
            weight_total += 0.35
            if not matched_hint:
                notes.append(f"action_hint_substitute:{raw_cls_key}")

        base_score = (weighted_sum / weight_total) if weight_total > 0 else 0.90
        # Slight preference for core tier over extended
        if tier == "extended":
            base_score -= 0.03
        # Anti-fatigue decay (exempt brand signature cues)
        aid = str(a["asset_id"])
        if aid in recent and not bool(a.get("signature_cue")):
            recency_idx = recent.index(aid)
            penalty = max(0.06, 0.16 - 0.04 * recency_idx)
            base_score -= penalty
            notes.append(f"fatigue_decay:-{penalty:.2f}")

        score = round(max(0.0, min(1.0, base_score)), 4)
        nudge = None
        if under_dialogue and a.get("dialogue_fit") == "duck_required":
            nudge = {"eq_vocal_pocket": "equalizer=f=1800:t=q:w=1.1:g=-3.5", "duck_db": -15.0}

        scored.append({
            "asset_id": aid,
            "title": a.get("title") or aid,
            "class_id": a.get("class_id"),
            "tier": tier,
            "mood": a.get("mood"),
            "energy": a.get("energy"),
            "dialogue_fit": a.get("dialogue_fit"),
            "texture": a.get("texture"),
            "duration_ms": a.get("duration_ms"),
            "loop_status": a.get("loop_status"),
            "loop_window_ms": a.get("loop_window_ms"),
            "transient_ms": a.get("transient_ms"),
            "rights_tier": a.get("rights_tier"),
            "license_id": a.get("license_id") or "",
            "creator": a.get("creator") or "",
            "source_page": a.get("source_page") or "",
            "attribution_required": bool(a.get("attribution_required")),
            "attribution_placement": a.get("attribution_placement", "none"),
            "file_path": a.get("file_path"),
            "sha256": a.get("sha256"),
            "score": score,
            "match_tier": "exact" if score >= 0.86 else ("pragmatic_substitute" if score >= 0.72 else "below_threshold"),
            "acoustic_nudge": nudge,
            "notes": notes,
        })

    scored.sort(key=lambda x: (-x["score"], x["asset_id"]))
    accepted = [c for c in scored if c["score"] >= 0.72][: max(1, limit)]
    if accepted:
        top = accepted[0]
        return {
            "status": "matched",
            "match_tier": top["match_tier"],
            "selected": top,
            "candidates": accepted,
            "examined": {"core": examined_core, "extended": examined_ext},
        }

    return {
        "status": "gap",
        "match_tier": "none",
        "candidates": scored[:limit],
        "examined": {"core": examined_core, "extended": examined_ext},
        "gap_receipt": {
            "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "reason": "no_eligible_asset",
            "query": {"kind": kind, "class_id": req_class, "mood": req_mood, "energy": energy, "action": action, "under_dialogue": under_dialogue},
            "relaxations_attempted": ["class_compat", "mood_adjacency", "energy_delta", "texture"],
            "fallback_allowed": True,
        },
    }


def coverage_report(catalog: dict[str, Any]) -> dict[str, Any]:
    """Compute core-tier quota coverage and exact deficit map."""
    core_assets = [a for a in (catalog.get("assets") or []) if isinstance(a, dict) and a.get("tier") == "core"]
    bgm_counts = {k: 0 for k in CORE_BGM_QUOTAS}
    sfx_counts = {k: 0 for k in CORE_SFX_QUOTAS}
    vocal_safe_bgm = 0
    for a in core_assets:
        cid = a.get("class_id")
        if cid in bgm_counts:
            bgm_counts[cid] += 1
            if a.get("vocals", "none") == "none" and a.get("dialogue_fit") in ("excellent", "duck_required"):
                vocal_safe_bgm += 1
        elif cid in sfx_counts:
            sfx_counts[cid] += 1

    bgm_gaps = {k: max(0, CORE_BGM_QUOTAS[k] - bgm_counts[k]) for k in CORE_BGM_QUOTAS if bgm_counts[k] < CORE_BGM_QUOTAS[k]}
    sfx_gaps = {k: max(0, CORE_SFX_QUOTAS[k] - sfx_counts[k]) for k in CORE_SFX_QUOTAS if sfx_counts[k] < CORE_SFX_QUOTAS[k]}
    return {
        "core_total": len(core_assets),
        "core_bgm": sum(bgm_counts.values()),
        "core_bgm_target": sum(CORE_BGM_QUOTAS.values()),
        "core_bgm_dialogue_safe": vocal_safe_bgm,
        "core_sfx": sum(sfx_counts.values()),
        "core_sfx_target": sum(CORE_SFX_QUOTAS.values()),
        "bgm_counts": bgm_counts,
        "sfx_counts": sfx_counts,
        "bgm_gaps": bgm_gaps,
        "sfx_gaps": sfx_gaps,
        "complete": (not bgm_gaps) and (not sfx_gaps),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--catalog", required=True, type=Path)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_res = sub.add_parser("resolve", help="Local-first resolve with 10-20%% pragmatic tolerance")
    p_res.add_argument("--kind", choices=("music", "sfx", "ambience"), required=True)
    p_res.add_argument("--class-id", default=None)
    p_res.add_argument("--mood", default=None)
    p_res.add_argument("--energy", type=int, default=None)
    p_res.add_argument("--texture", default=None)
    p_res.add_argument("--action", default=None)
    p_res.add_argument("--scene", default=None)
    p_res.add_argument("--under-dialogue", action="store_true")
    p_res.add_argument("--event-window-ms", type=int, default=None)
    p_res.add_argument("--project", default="")
    p_res.add_argument("--recent", default="", help="Comma-separated recently used asset_ids")
    p_res.add_argument("--limit", type=int, default=3)

    sub.add_parser("coverage", help="Report core 136-asset quota coverage & deficits")

    args = ap.parse_args(argv)
    cat = load_catalog(args.catalog)
    if args.cmd == "coverage":
        print(json.dumps(coverage_report(cat), ensure_ascii=False, indent=2))
        return 0
    recent_ids = [x.strip() for x in args.recent.split(",") if x.strip()]
    res = resolve_audio(
        cat,
        kind=args.kind,
        class_id=args.class_id,
        mood=args.mood,
        energy=args.energy,
        texture=args.texture,
        action=args.action,
        scene=args.scene,
        under_dialogue=args.under_dialogue,
        event_window_ms=args.event_window_ms,
        project=args.project,
        recent_asset_ids=recent_ids,
        limit=args.limit,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0 if res["status"] == "matched" else 1


if __name__ == "__main__":
    raise SystemExit(main())
