#!/usr/bin/env python3
"""Reverse-focused offline G0-G1 shot triage, action-aware clustering & honest budget quote.

Design principles (post-audit v2):
- LLM director fields (`category`, `entity_type`, `action`, `preferred_modality`, `search_queries`)
  take top priority; regex inference is strictly a fallback heuristic when director fields are omitted.
- `truth_mode="exact"` is a HARD constraint: neither `episode_pure_ai` nor `character_locked`
  may silently override an exact factual evidence shot into unverified photorealistic AI.
- Explicit 4th modality (`still_image_kenburns`) handles ancient pre-1880 history & low-motion
  illustrations without burning video-model credits or searching video archives for 49 BC footage.
- Re-triaging ALWAYS clears stale media fields unless a shot matches its locked `input_fingerprint`.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import production_plan as pp

CATEGORY_BASE_SCORES: dict[str, int] = {
    "historical_archive": 84,      # 1880-2015 video archives / newsreels
    "space_science": 88,           # NASA / Wikimedia / Archive
    "news_event": 80,              # Current events / press / YouTube·Bilibili
    "tech_launch_product": 82,     # Keynotes / EPK / product demos
    "public_figure_speech": 78,    # Public speeches / interviews / real portraits
    "real_landmark_city": 78,      # Named real landmarks & cities
    "documentary_film_quote": 74,  # Brief documentary / classic film citations
    "industrial_workplace": 68,    # Boosted +10 when Pixabay/Pexels key ready & generic stock allowed
    "ancient_history_art": 0,      # Pre-photography (<1880 / BC) -> still_image_kenburns (never video search!)
    "nature_scenery": 15,          # Handled cleanly by AI video / still image -> skip web search
    "generic_mood_broll": 18,      # Handled cleanly by AI -> skip web search
    "abstract_metaphor": 8,        # Direct AI / still image / Code
    "fictional_drama": 5,          # Direct AI
    "chart_formula_ui": 0,         # Direct Code Motion
}

_ANCIENT_RE = re.compile(
    r"(?:公元前|\bB\.?C\.?\b|古代|古罗马|古希腊|汉朝|唐朝|宋朝|明朝|秦朝|三国|春秋|战国|中世纪|"
    r"\b(?:ancient|medieval|roman empire|caesar|dynasty|century bc)\b)",
    re.I,
)
_NATURE_MOOD_RE = re.compile(
    r"(?:自然风光|山水|森林|海浪|日落|夕阳|星空|云海|花开|晨雾|氛围空镜|情绪空镜|"
    r"\b(?:scenic nature|forest sunlight|mountain sunset|ocean waves|clouds timelapse|generic mood)\b)",
    re.I,
)
_CODE_EXPLAIN_RE = re.compile(
    r"(?:公式|推导|柱状图|折线图|架构图|流程图|时间轴|数据对比|代码终端|如何工作|工作原理|机制图解|"
    r"\b(?:formula|equation|bar chart|flowchart|architecture diagram|timeline graphic|terminal code|how it works)\b)",
    re.I,
)
_SPACE_SCI_RE = re.compile(
    r"(?:航天|登月|阿波罗|空间站|火箭发射|卫星发射|NASA|Apollo|Saturn\s*V|\bISS\b|rocket launch|moon landing)",
    re.I,
)
_TECH_LAUNCH_RE = re.compile(
    r"(?:发布会|新品|真机|实测|车机|开箱|演示|展示|芯片|手机|笔记本|"
    r"\b(?:keynote|launch event|unveil|product demo|hands-on|benchmark|smartphone|macbook)\b)",
    re.I,
)
_PUBLIC_FIGURE_RE = re.compile(
    r"(?:演讲|讲话|致辞|采访|专访|视察|走进|发言|对话|"
    r"\b(?:speech|interview|press briefing|public address|ceo speaking)\b)",
    re.I,
)
_FILM_QUOTE_RE = re.compile(
    r"(?:电影片段|经典镜头|纪录片片段|影评|剧集片段|\b(?:film clip|movie scene|documentary clip)\b)",
    re.I,
)
_WORKPLACE_RE = re.compile(
    r"(?:工厂|车间|生产线|产线|办公室|写字楼|会议室|实验室|超市排队|工位|"
    r"\b(?:factory|workshop|assembly line|modern office|workplace|coworking|laboratory)\b)",
    re.I,
)
_NEWS_EVENT_RE = re.compile(
    r"(?:新闻|时事|暴雨|停运|热点|现场|实况|财报|政策|危机|突发|抗议|"
    r"\b(?:news|breaking|newsroom|press conference|flood|subway|current event)\b)",
    re.I,
)
_ARCHIVE_HIST_RE = re.compile(
    r"(?:历史|纪录片|档案|老照片|历史照片|新闻片|年代|世纪|二战|改革开放|冷战|柏林墙|"
    r"\b(?:archive|archival|newsreel|historical|vintage|berlin wall|world war)\b)",
    re.I,
)
_PHOTO_PREF_RE = re.compile(r"(?:老照片|历史照片|黑白照片|肖像照|\b(?:archival photo|historical photo|old photograph)\b)", re.I)

STALE_FULFILLMENT_KEYS = (
    "local_file", "conformed_file", "conformed_in_s", "sha256",
    "source_in_s", "source_out_s", "contact_sheet", "state",
    "verdict", "verified_visual", "on_screen_verified", "audio_stripped",
    "audio_stripped_verified", "ai_disclosure_embedded", "resolved_modality",
    "rights_tier", "license_id", "source_page", "creator", "title", "provider",
    "on_screen_text", "depiction_label", "fallback_reason",
)


def _extract_year(text: str) -> int | None:
    s = str(text or "")
    if re.search(r"公元前|\bB\.?C\.?\b", s, re.I):
        return -1
    m_ad = re.search(r"(?:公元|AD\s*|A\.D\.\s*)(\d{1,4})\s*年?", s, re.I)
    if m_ad:
        return int(m_ad.group(1))
    m = re.search(r"(?<!\d)(1[0-9]{3}|20[0-3][0-9])(?!\d)", s)
    return int(m.group(1)) if m else None


def infer_category(shot: dict[str, Any]) -> str:
    explicit = str(shot.get("category") or "").strip().lower()
    if explicit in CATEGORY_BASE_SCORES:
        return explicit

    brief = str(shot.get("brief") or "")
    era = str(shot.get("era") or "")
    ent = str(shot.get("entity") or "")
    etype = str(shot.get("entity_type") or "").strip().lower()
    vi = str(shot.get("visual_intent") or "")
    tm = str(shot.get("truth_mode") or "")
    pm = str(shot.get("preferred_modality") or "").strip().lower()

    if pm == "code_motion":
        return "chart_formula_ui"
    if pm == "still_image_kenburns":
        return "ancient_history_art"

    # Check ancient pre-photography era BEFORE video archive search (no 1080p cameras in 49 BC!)
    year = _extract_year(era) or _extract_year(brief)
    if _ANCIENT_RE.search(f"{era} {brief}") or (year is not None and year < 1880):
        return "ancient_history_art"

    # Principle/diagram explanation (unless exact real product demo / evidence overrides pure diagram)
    if (vi == "explain" or _CODE_EXPLAIN_RE.search(brief)) and not (tm == "exact" and _TECH_LAUNCH_RE.search(brief)):
        return "chart_formula_ui"

    # Pure fictional drama / metaphor (NEVER overrides `truth_mode="exact"`!)
    if tm != "exact":
        if shot.get("character_locked") or vi == "drama" or tm == "fictional":
            return "fictional_drama"
        if vi == "metaphor":
            return "abstract_metaphor"

    # Nature scenery -> AI (even if a mountain name is given, unless exact evidence demands real footage)
    if _NATURE_MOOD_RE.search(brief) and tm != "exact" and vi != "evidence":
        return "nature_scenery"

    # Space & science footage
    if _SPACE_SCI_RE.search(f"{ent} {brief}"):
        return "space_science"

    # Brief documentary / film commentary clip
    if _FILM_QUOTE_RE.search(brief):
        return "documentary_film_quote"

    # Tech launch / real product demo
    if etype == "product" or _TECH_LAUNCH_RE.search(brief):
        return "tech_launch_product"

    # Current / modern news events (modern years >= 2018 stay news, NOT historical_archive!)
    if _NEWS_EVENT_RE.search(brief) or (year is not None and year >= 2018 and (ent or vi == "evidence")):
        return "news_event"

    # Historical archive (1880..2017 or explicit historical keywords)
    if _ARCHIVE_HIST_RE.search(f"{era} {brief}") or (year is not None and 1880 <= year <= 2017):
        return "historical_archive"

    # Public figure / business person speech or appearance
    if etype == "person" or _PUBLIC_FIGURE_RE.search(brief):
        return "public_figure_speech"

    # Industrial / modern workplace scenes
    if etype == "company" or _WORKPLACE_RE.search(brief):
        return "industrial_workplace"

    if etype == "landmark" or tm == "exact" or ent:
        return "real_landmark_city"

    return "generic_mood_broll"


def recommended_providers(
    category: str,
    capabilities: dict[str, Any] | None = None,
    *,
    allow_generic_stock: bool = True,
    truth_mode: str = "representative",
    photo_first: bool = False,
) -> list[str]:
    """Select ordered provider ladder based on shot category, truth_mode, and real local capabilities."""
    sourcing = (capabilities or {}).get("sourcing") or {}
    ytdlp_ready = bool(sourcing.get("ytdlp_ready", True))
    opt_keys = sourcing.get("optional_key_providers") or {}
    has_pixabay = bool(opt_keys.get("pixabay"))
    has_pexels = bool(opt_keys.get("pexels"))

    if photo_first:
        return ["wikimedia", "nasa_dvids"]

    if category == "space_science":
        provs = ["nasa_dvids", "wikimedia", "archive_org"]
        if ytdlp_ready:
            provs.append("ytdlp_editorial")
        return provs
    if category == "historical_archive":
        provs = ["archive_org", "wikimedia", "nasa_dvids"]
        if ytdlp_ready:
            provs.append("ytdlp_editorial")
        return provs
    if category in ("news_event", "tech_launch_product", "public_figure_speech", "documentary_film_quote"):
        provs = []
        if ytdlp_ready:
            provs.append("ytdlp_editorial")
        provs.extend(["archive_org", "wikimedia"])
        return provs
    if category == "real_landmark_city":
        provs = ["wikimedia", "archive_org"]
        if ytdlp_ready:
            provs.append("ytdlp_editorial")
        if allow_generic_stock and truth_mode != "exact":
            if has_pixabay:
                provs.append("pixabay")
            if has_pexels:
                provs.append("pexels")
        return provs
    if category == "industrial_workplace":
        provs: list[str] = []
        # Generic stock (Pixabay/Pexels) ONLY allowed when NOT exact factual proof of a named factory!
        if allow_generic_stock and truth_mode != "exact":
            if has_pixabay:
                provs.append("pixabay")
            if has_pexels:
                provs.append("pexels")
        if ytdlp_ready:
            provs.append("ytdlp_editorial")
        provs.append("archive_org")
        return provs
    return []


def fallback_chain_for(truth_mode: str, lane: str) -> list[str]:
    """Truth-aware fallback ladder: `exact` NEVER silently falls back to photorealistic AI."""
    if truth_mode == "exact":
        return ["source_video", "real_archival_photo_kenburns", "code_motion_timeline", "stylized_ai_labeled"]
    if truth_mode == "representative":
        return ["source_video", "real_archival_photo_kenburns", "still_image_kenburns", "ai_generated_illustrative"]
    if lane == "code_motion":
        return ["code_motion", "still_image_kenburns", "ai_generated"]
    if lane == "still_image_kenburns":
        return ["still_image_kenburns", "code_motion", "ai_generated"]
    return ["ai_generated", "still_image_kenburns", "code_motion"]


def triage_shot(
    shot: dict[str, Any],
    *,
    capabilities: dict[str, Any] | None = None,
    episode_pure_ai: bool = False,
    automation: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run G0 hard route + G1 deterministic offline availability scoring for one shot."""
    tm = str(shot.get("truth_mode") or "illustrative")
    pm = str(shot.get("preferred_modality") or "").strip().lower()
    brief = str(shot.get("brief") or "")
    cat = infer_category(shot)
    auto = automation or {}
    allow_generic_stock = bool(auto.get("allow_generic_stock", True))

    # ── Gate 0: Hard deterministic routes (0ms offline) ──
    # CRITICAL: `truth_mode="exact"` is NEVER overridden by episode_pure_ai or character_locked!
    if episode_pure_ai and tm != "exact":
        return {
            "category": cat,
            "availability_score": 0,
            "lane": "direct_ai",
            "providers": [],
            "fallback_chain": ["ai_generated"],
            "reasons": ["G0:episode_pure_ai"],
        }
    if cat == "chart_formula_ui":
        return {
            "category": cat,
            "availability_score": 0,
            "lane": "code_motion",
            "providers": [],
            "fallback_chain": fallback_chain_for(tm, "code_motion"),
            "reasons": ["G0:must_code_explain"],
        }
    if cat == "ancient_history_art" or pm == "still_image_kenburns":
        return {
            "category": cat,
            "availability_score": 0,
            "lane": "still_image_kenburns",
            "providers": [],
            "fallback_chain": fallback_chain_for(tm, "still_image_kenburns"),
            "reasons": [f"G0:still_image_kenburns_for_{cat}"],
        }
    if pm == "direct_ai" and tm != "exact":
        return {
            "category": cat,
            "availability_score": 10,
            "lane": "direct_ai",
            "providers": [],
            "fallback_chain": fallback_chain_for(tm, "direct_ai"),
            "reasons": ["G0:director_preferred_ai"],
        }
    if tm != "exact" and (
        shot.get("character_locked")
        or cat in ("fictional_drama", "abstract_metaphor", "nature_scenery", "generic_mood_broll")
    ):
        return {
            "category": cat,
            "availability_score": CATEGORY_BASE_SCORES.get(cat, 10),
            "lane": "direct_ai",
            "providers": [],
            "fallback_chain": fallback_chain_for(tm, "direct_ai"),
            "reasons": [f"G0:direct_ai_for_{cat}"],
        }

    # Explicit archival photo preference (skip video search directly to Wikimedia/NASA real photos)
    photo_first = (pm == "sourced_archival_photo") or bool(_PHOTO_PREF_RE.search(brief))
    provs = recommended_providers(
        cat, capabilities,
        allow_generic_stock=allow_generic_stock,
        truth_mode=tm,
        photo_first=photo_first,
    )
    if photo_first and provs:
        return {
            "category": cat,
            "availability_score": 82,
            "lane": "archival_photo_first",
            "providers": provs,
            "fallback_chain": ["real_archival_photo_kenburns", "code_motion_timeline", "stylized_ai_labeled"],
            "reasons": ["G0:explicit_archival_photo_first"],
        }

    # ── Gate 1: Honest offline availability scoring ──
    base = CATEGORY_BASE_SCORES.get(cat, 50)
    reasons = [f"base:{cat}={base}"]
    if episode_pure_ai and tm == "exact":
        reasons.append("G0:exact_overrides_episode_ai")
    if shot.get("character_locked") and tm == "exact":
        reasons.append("G0:exact_overrides_character_lock")

    bonus = 0
    penalty = 0
    if shot.get("entity"):
        bonus += 4
        reasons.append("bonus:entity_anchor+4")
    if (shot.get("search_queries") or {}).get("en") or (shot.get("search_queries") or {}).get("zh"):
        bonus += 6
        reasons.append("bonus:director_queries+6")
    # Honest constraint: `exact` imposes STRICTER matching constraints, not higher hit odds!
    if tm == "exact":
        penalty += 4
        reasons.append("constraint:truth_exact_stricter-4")

    if not provs:
        return {
            "category": cat,
            "availability_score": 0,
            "lane": "direct_ai" if tm != "exact" else "archival_photo_or_code",
            "providers": [],
            "fallback_chain": fallback_chain_for(tm, "direct_ai"),
            "reasons": [*reasons, "G1:no_ready_provider"],
        }

    opt_keys = ((capabilities or {}).get("sourcing") or {}).get("optional_key_providers") or {}
    has_stock_key = bool(opt_keys.get("pixabay") or opt_keys.get("pexels"))
    if cat == "industrial_workplace":
        if has_stock_key and allow_generic_stock and tm != "exact":
            bonus += 10
            reasons.append("bonus:stock_key_ready+10")
        elif not has_stock_key and tm != "exact":
            penalty += 18
            reasons.append("penalty:no_stock_key-18")

    score = max(0, min(100, base + bonus - penalty))
    if score >= 74:
        lane = "source_first"
    elif score >= 52 and tm == "exact":
        lane = "source_probe"
    else:
        lane = "direct_ai" if tm != "exact" else "archival_photo_or_code"

    return {
        "category": cat,
        "availability_score": score,
        "lane": lane,
        "providers": provs if lane in ("source_first", "source_probe") else [],
        "fallback_chain": fallback_chain_for(tm, lane),
        "reasons": reasons,
    }


def _cluster_key(shot: dict[str, Any], triage: dict[str, Any]) -> str:
    ent = str(shot.get("entity") or "").strip().lower()
    era = str(shot.get("era") or "").strip().lower()
    loc = str(shot.get("location") or "").strip().lower()
    act = str(shot.get("action") or "").strip().lower()
    tm = str(shot.get("truth_mode") or "representative").strip().lower()
    cat = triage["category"]
    core = ent or loc or cat
    return f"{cat}|{tm}|{core}|{era}|{loc}|{act}"


def _clean_stale_fulfillment(shot: dict[str, Any], new_fp: str) -> dict[str, Any]:
    """Strip stale fulfillment media fields unless shot fingerprint matches an explicitly verified reuse."""
    old_ff = dict(shot.get("fulfillment") or {})
    if old_ff.get("reuse_verified") and old_ff.get("input_fingerprint") == new_fp and old_ff.get("state") == "ADMITTED":
        return old_ff
    for k in STALE_FULFILLMENT_KEYS:
        old_ff.pop(k, None)
    return old_ff


def triage_and_cluster_plan(
    plan: dict[str, Any],
    *,
    capabilities: dict[str, Any] | None = None,
    max_cluster_size: int = 8,
) -> dict[str, Any]:
    """Run G0-G1 across the full plan, preserving action specificity and preventing stale rerun pollution."""
    val = pp.validate_plan(plan)
    if not val["ok"]:
        raise ValueError(f"Invalid production plan: {val['errors']}")

    clk = pp.clock_from_plan(plan)
    episode_pure_ai = str(plan.get("continuity_scope") or "group") == "episode"
    automation = plan.get("automation") if isinstance(plan.get("automation"), dict) else {}
    clusters_map: dict[str, list[dict[str, Any]]] = {}
    enriched_shots: list[dict[str, Any]] = []

    for sh in plan["shots"]:
        tr = triage_shot(sh, capabilities=capabilities, episode_pure_ai=episode_pure_ai, automation=automation)
        dur_s = round(clk.frames_to_seconds(sh["range"][1] - sh["range"][0]), 3)
        fp = pp.shot_input_fingerprint(sh)
        clean_ff = _clean_stale_fulfillment(sh, fp)
        clean_ff.update({"triage": tr, "lane": tr["lane"], "duration_s": dur_s, "input_fingerprint": fp})
        shot_copy = {**sh, "fulfillment": clean_ff}
        if tr["lane"] in ("source_first", "source_probe", "archival_photo_first"):
            ck = _cluster_key(sh, tr)
            clusters_map.setdefault(ck, []).append(shot_copy)
        enriched_shots.append(shot_copy)

    clusters: list[dict[str, Any]] = []
    cid_idx = 0
    for ck, members in clusters_map.items():
        for offset in range(0, len(members), max_cluster_size):
            chunk = members[offset : offset + max_cluster_size]
            cid_idx += 1
            cid = f"C{cid_idx:02d}"
            for m in chunk:
                m["fulfillment"]["cluster_id"] = cid
            tr0 = chunk[0]["fulfillment"]["triage"]
            # Aggregate any LLM-director search queries from member shots
            merged_sq: dict[str, str] = {}
            for m in chunk:
                sq = m.get("search_queries") or {}
                if isinstance(sq, dict):
                    for lang in ("en", "zh"):
                        if not merged_sq.get(lang) and str(sq.get(lang) or "").strip():
                            merged_sq[lang] = str(sq[lang]).strip()
            clusters.append({
                "cluster_id": cid,
                "cluster_key": ck,
                "lane": tr0["lane"],
                "category": tr0["category"],
                "truth_mode": "exact" if any(m["truth_mode"] == "exact" for m in chunk) else chunk[0]["truth_mode"],
                "entity": chunk[0].get("entity"),
                "entity_type": chunk[0].get("entity_type"),
                "action": chunk[0].get("action"),
                "era": chunk[0].get("era"),
                "location": chunk[0].get("location"),
                "search_queries": merged_sq,
                "providers": tr0["providers"],
                "shot_ids": [m["id"] for m in chunk],
                "total_needed_s": round(sum(m["fulfillment"]["duration_s"] for m in chunk), 3),
                "max_shot_s": round(max(m["fulfillment"]["duration_s"] for m in chunk), 3),
                "briefs": [m["brief"] for m in chunk],
            })

    updated_plan = {**plan, "shots": enriched_shots}
    quote = build_dry_run_quote(updated_plan, clusters)
    return {"plan": updated_plan, "clusters": clusters, "quote": quote}


def build_dry_run_quote(plan: dict[str, Any], clusters: list[dict[str, Any]]) -> dict[str, Any]:
    """Honest pre-execution dry-run budget quote (upper-bound provider calls & modality durations)."""
    lane_counts: dict[str, int] = {}
    ai_seconds = 0.0
    still_seconds = 0.0
    source_seconds = 0.0
    code_seconds = 0.0
    for sh in plan.get("shots") or []:
        ff = sh.get("fulfillment") or {}
        lane = str(ff.get("lane") or "unknown")
        dur = float(ff.get("duration_s") or 0.0)
        lane_counts[lane] = lane_counts.get(lane, 0) + 1
        if lane == "direct_ai":
            ai_seconds += dur
        elif lane == "still_image_kenburns":
            still_seconds += dur
        elif lane in ("source_first", "source_probe", "archival_photo_first"):
            source_seconds += dur
        elif lane == "code_motion":
            code_seconds += dur
    source_shots = sum(lane_counts.get(k, 0) for k in ("source_first", "source_probe", "archival_photo_first"))
    max_provider_calls = sum(len(c.get("providers") or []) * 2 for c in clusters)
    return {
        "project": plan.get("project"),
        "total_shots": len(plan.get("shots") or []),
        "lane_counts": lane_counts,
        "source_clusters": len(clusters),
        "estimated_max_api_rounds": len(clusters) * 2,
        "estimated_max_provider_calls": max_provider_calls,
        "cluster_compression_ratio": (
            round(1.0 - (len(clusters) / source_shots), 3) if source_shots > 0 else 0.0
        ),
        "query_reduction_vs_per_shot": (
            round(1.0 - (len(clusters) / source_shots), 3) if source_shots > 0 else 0.0
        ),
        "direct_ai_seconds": round(ai_seconds, 2),
        "still_image_seconds": round(still_seconds, 2),
        "source_target_seconds": round(source_seconds, 2),
        "code_motion_seconds": round(code_seconds, 2),
        "fleet_lease_needed_initially": lane_counts.get("direct_ai", 0) > 0,
        "quote_note": "Offline upper-bound estimate before live provider latency, downloads, or fallback retries.",
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("plan", type=Path)
    ap.add_argument("--out", type=Path, default=None, help="Write triaged plan + clusters JSON")
    ap.add_argument("--quote-only", action="store_true")
    args = ap.parse_args(argv)
    plan = json.loads(args.plan.read_text(encoding="utf-8"))
    res = triage_and_cluster_plan(plan)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(res, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(res["quote"] if args.quote_only else res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
