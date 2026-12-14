#!/usr/bin/env python3
"""Reverse-focused offline G0-G1 shot pre-screen, availability scorer, shot clustering & dry-run quote.

Strategic Focus (Zero wasted stock-scenery hunting):
- Generic nature/scenery/atmosphere/abstract/fictional/character-locked shots -> 0ms direct AI/Code.
- High-value factual/real-world shots (current events/news, historical documentaries/newsreels,
  real archival photos, real products/launches/landmarks, brief commentary film/doc citations)
  -> routed to zero-key archival/editorial providers, clustered across the whole script so
  similar scenes share one bounded search pool.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import production_plan as pp

# Base scores reflecting high-value sourcing focus (NOT generic nature/scenery!)
CATEGORY_BASE_SCORES: dict[str, int] = {
    "historical_archive": 90,      # Archive.org / Prelinger / Wikimedia / NASA
    "space_science": 90,           # NASA / Wikimedia / DVIDS
    "news_event": 86,              # Official news / press / YouTube·B站 editorial
    "tech_launch_product": 85,     # Official Newsroom / EPK / product demos
    "public_figure_speech": 84,    # Public speeches / interviews / Wikimedia real photos
    "real_landmark_city": 80,      # Named landmark / specific historical location
    "documentary_film_quote": 78,  # Short documentary or classic cinema commentary citation
    "industrial_workplace": 68,    # Only high if L1 stock key ready or archive matches
    "nature_scenery": 15,          # Handled cleanly by Muse AI / Flow / Colab H3 -> skip search!
    "generic_mood_broll": 18,      # Handled cleanly by AI -> skip search!
    "abstract_metaphor": 8,        # Direct AI / Code
    "fictional_drama": 5,          # Direct AI
    "chart_formula_ui": 0,         # Direct Code Motion (HyperFrames / ExplainerKit / ManimGX)
}

_NATURE_MOOD_RE = re.compile(
    r"(?:自然风光|山水|森林|海浪|日落|夕阳|星空|云海|花开|晨雾|氛围空镜|情绪空镜|"
    r"\b(?:scenic nature|forest sunlight|mountain sunset|ocean waves|clouds timelapse|generic mood)\b)",
    re.I,
)
_CODE_EXPLAIN_RE = re.compile(
    r"(?:公式|推导|柱状图|折线图|架构图|流程图|时间轴|数据对比|代码终端|UI\s*界面|"
    r"\b(?:formula|equation|bar chart|flowchart|architecture diagram|timeline graphic|terminal code)\b)",
    re.I,
)
_ARCHIVE_HIST_RE = re.compile(
    r"(?:历史|纪录片|档案|老照片|新闻片|年代|世纪|航天|火箭|登月|NASA|二战|改革开放|发明|古迹|"
    r"\b(?:archive|archival|newsreel|historical|documentary|apollo|rocket launch|vintage|19\d\d|18\d\d)\b)",
    re.I,
)
_NEWS_LAUNCH_RE = re.compile(
    r"(?:发布会|新闻|时事|演讲|采访|官方|新品|真机|电影片段|经典镜头|影评|"
    r"\b(?:keynote|press conference|newsroom|speech|interview|launch event|film clip|movie scene)\b)",
    re.I,
)


def infer_category(shot: dict[str, Any]) -> str:
    explicit = str(shot.get("category") or "").strip().lower()
    if explicit in CATEGORY_BASE_SCORES:
        return explicit
    brief = str(shot.get("brief") or "")
    vi = str(shot.get("visual_intent") or "")
    tm = str(shot.get("truth_mode") or "")

    if vi == "explain" or _CODE_EXPLAIN_RE.search(brief):
        return "chart_formula_ui"
    if shot.get("character_locked") or vi == "drama" or tm == "fictional":
        return "fictional_drama"
    if vi == "metaphor":
        return "abstract_metaphor"
    if _ARCHIVE_HIST_RE.search(brief) or shot.get("era"):
        return "historical_archive"
    if _NEWS_LAUNCH_RE.search(brief):
        return "news_event"
    if tm == "exact" or shot.get("entity"):
        return "real_landmark_city"
    if _NATURE_MOOD_RE.search(brief):
        return "nature_scenery"
    return "generic_mood_broll"


def recommended_providers(category: str, capabilities: dict[str, Any] | None = None) -> list[str]:
    """Select exact provider ladder based on shot category and real-time local capability snapshot."""
    sourcing = (capabilities or {}).get("sourcing") or {}
    ytdlp_ready = bool(sourcing.get("ytdlp_ready", True))
    opt_keys = sourcing.get("optional_key_providers") or {}
    has_pixabay = bool(opt_keys.get("pixabay"))
    has_pexels = bool(opt_keys.get("pexels"))

    if category in ("historical_archive", "space_science"):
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
        if has_pixabay:
            provs.append("pixabay")
        if has_pexels:
            provs.append("pexels")
        return provs
    if category == "industrial_workplace":
        provs = ["archive_org"]
        if has_pexels:
            provs.insert(0, "pexels")
        if has_pixabay:
            provs.insert(0, "pixabay")
        return provs
    return []


def fallback_chain_for(truth_mode: str, lane: str) -> list[str]:
    """Truth-aware fallback ladder: `exact` NEVER silently falls back to photorealistic AI."""
    if truth_mode == "exact":
        return ["source_video", "real_archival_photo_kenburns", "code_motion_timeline", "stylized_ai_labeled"]
    if truth_mode == "representative":
        return ["source_video", "real_archival_photo_kenburns", "ai_generated_illustrative"]
    if lane == "code_motion":
        return ["code_motion", "ai_generated"]
    return ["ai_generated", "code_motion"]


def triage_shot(
    shot: dict[str, Any],
    *,
    capabilities: dict[str, Any] | None = None,
    episode_pure_ai: bool = False,
) -> dict[str, Any]:
    """Run G0 hard route + G1 deterministic offline availability scoring for one shot."""
    tm = str(shot.get("truth_mode") or "illustrative")
    vi = str(shot.get("visual_intent") or "context")
    cat = infer_category(shot)

    # ── Gate 0: Hard deterministic route (0ms offline) ──
    if episode_pure_ai:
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
    if shot.get("character_locked") or cat in ("fictional_drama", "abstract_metaphor", "nature_scenery", "generic_mood_broll"):
        return {
            "category": cat,
            "availability_score": CATEGORY_BASE_SCORES.get(cat, 10),
            "lane": "direct_ai",
            "providers": [],
            "fallback_chain": fallback_chain_for(tm, "direct_ai"),
            "reasons": [f"G0:direct_ai_for_{cat}"],
        }

    # ── Gate 1: Offline availability scoring (aware of live local capabilities) ──
    base = CATEGORY_BASE_SCORES.get(cat, 50)
    reasons = [f"base:{cat}={base}"]
    bonus = 0
    penalty = 0

    if shot.get("entity"):
        bonus += 6
        reasons.append("bonus:entity_anchor+6")
    if shot.get("era"):
        bonus += 4
        reasons.append("bonus:era_anchor+4")
    if tm == "exact":
        bonus += 6
        reasons.append("bonus:truth_exact+6")

    provs = recommended_providers(cat, capabilities)
    if not provs:
        return {
            "category": cat,
            "availability_score": 0,
            "lane": "direct_ai" if tm != "exact" else "archival_photo_or_code",
            "providers": [],
            "fallback_chain": fallback_chain_for(tm, "direct_ai"),
            "reasons": [*reasons, "G1:no_ready_provider"],
        }

    # If industrial/modern stock relies on L1 key and none configured, penalize so we don't waste calls
    opt_keys = ((capabilities or {}).get("sourcing") or {}).get("optional_key_providers") or {}
    if cat == "industrial_workplace" and not any(opt_keys.values()):
        penalty += 25
        reasons.append("penalty:no_l1_stock_key-25")

    score = max(0, min(100, base + bonus - penalty))
    if score >= 75:
        lane = "source_first"
    elif score >= 55 and tm == "exact":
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
    cat = triage["category"]
    core = ent or loc or cat
    raw = f"{cat}|{core}|{era}|{loc}"
    return raw


def triage_and_cluster_plan(
    plan: dict[str, Any],
    *,
    capabilities: dict[str, Any] | None = None,
    max_cluster_size: int = 8,
) -> dict[str, Any]:
    """Run G0-G1 across the full plan, clustering all source-eligible shots to cut API calls >=50%."""
    val = pp.validate_plan(plan)
    if not val["ok"]:
        raise ValueError(f"Invalid production plan: {val['errors']}")

    clk = pp.clock_from_plan(plan)
    episode_pure_ai = str(plan.get("continuity_scope") or "group") == "episode"
    clusters_map: dict[str, list[dict[str, Any]]] = {}
    enriched_shots: list[dict[str, Any]] = []

    for sh in plan["shots"]:
        tr = triage_shot(sh, capabilities=capabilities, episode_pure_ai=episode_pure_ai)
        dur_s = round(clk.frames_to_seconds(sh["range"][1] - sh["range"][0]), 3)
        shot_copy = {**sh, "fulfillment": {**(sh.get("fulfillment") or {}), "triage": tr, "lane": tr["lane"], "duration_s": dur_s}}
        if tr["lane"] in ("source_first", "source_probe"):
            ck = _cluster_key(sh, tr)
            clusters_map.setdefault(ck, []).append(shot_copy)
        enriched_shots.append(shot_copy)

    # Emit bounded clusters (split > max_cluster_size sequentially)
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
            clusters.append({
                "cluster_id": cid,
                "cluster_key": ck,
                "category": tr0["category"],
                "truth_mode": "exact" if any(m["truth_mode"] == "exact" for m in chunk) else chunk[0]["truth_mode"],
                "entity": chunk[0].get("entity"),
                "era": chunk[0].get("era"),
                "location": chunk[0].get("location"),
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
    """Pre-execution dry-run budget quote (API calls, AI generation seconds, zero-key readiness)."""
    lane_counts: dict[str, int] = {}
    ai_seconds = 0.0
    source_seconds = 0.0
    code_seconds = 0.0
    for sh in plan.get("shots") or []:
        ff = sh.get("fulfillment") or {}
        lane = str(ff.get("lane") or "unknown")
        dur = float(ff.get("duration_s") or 0.0)
        lane_counts[lane] = lane_counts.get(lane, 0) + 1
        if lane == "direct_ai":
            ai_seconds += dur
        elif lane in ("source_first", "source_probe"):
            source_seconds += dur
        elif lane == "code_motion":
            code_seconds += dur
    source_shots = lane_counts.get("source_first", 0) + lane_counts.get("source_probe", 0)
    return {
        "project": plan.get("project"),
        "total_shots": len(plan.get("shots") or []),
        "lane_counts": lane_counts,
        "source_clusters": len(clusters),
        "estimated_max_api_rounds": len(clusters) * 2,
        "query_reduction_vs_per_shot": (
            round(1.0 - (len(clusters) / source_shots), 3) if source_shots > 0 else 0.0
        ),
        "estimated_sourcing_wall_s": len(clusters) * 18,
        "direct_ai_seconds": round(ai_seconds, 2),
        "source_target_seconds": round(source_seconds, 2),
        "code_motion_seconds": round(code_seconds, 2),
        "fleet_lease_needed_initially": lane_counts.get("direct_ai", 0) > 0,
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
