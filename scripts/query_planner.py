#!/usr/bin/env python3
"""Bilingual provider-tailored query planner for archival video, real historical photos & stock B-roll.

Post-audit v2 guarantees:
- First-class LLM-director `search_queries: {en, zh}` support (never drops Chinese entities!).
- Pure numeric tokens (`1989`, `2025`) are NEVER mistaken for English entity names (eliminates
  blind `"1989 archival footage"` queries when English translation is absent).
- Preserves shot `action` verbs alongside `entity + era + location`.
- Dedicated `pixabay` and `pexels` slots (clean visual descriptors, ZERO `"archival footage"` pollution).
- Keeps `ANTI_SPAM_TERMS` cleanly separated so hyphenated proper nouns (`Apollo-11`) are never mangled.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
from typing import Any

_RHETORIC_RE = re.compile(
    r"(?:浪潮澎湃|风起云涌|波澜壮阔|震撼人心|历史长河|时代巨轮|飞速发展|悄然兴起|拉开序幕|"
    r"极具视觉冲击力|电影感|史诗级|宏大视角|缓缓推进|特写镜头|空镜|画面)"
)

ANTI_SPAM_TERMS = ("-reaction", "-compilation", "-amv", "-remix", "-top10", "-tiktok")
ANTI_SPAM_KEYWORDS = ("reaction", "compilation", "amv", "remix", "top 10", "top10", "tiktok", "shorts compilation", "reaction video")

_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def _clean_text(text: str) -> str:
    s = _RHETORIC_RE.sub(" ", str(text or ""))
    s = re.sub(r"[，。！？、；：“”‘’（）()《》【】\[\]]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _has_cjk(text: str) -> bool:
    return bool(_CJK_RE.search(str(text or "")))


def _real_english_tokens(text: str) -> list[str]:
    """Extract alphabetic English/model tokens (preserving `Apollo 11`, `iPhone 16`, `Apollo-11`), NEVER bare years."""
    raw = str(text or "")
    # Match alphabetic words/identifiers, optionally carrying short mission/model numbers right after (e.g., "Apollo 11")
    toks = re.findall(r"[A-Za-z][A-Za-z0-9._-]*(?:\s+\d{1,3}(?![0-9]))?", raw)
    cleaned = [re.sub(r"\s+", " ", t).strip() for t in toks if t.strip()]
    return list(dict.fromkeys(cleaned))


def _year_tokens(text: str) -> list[str]:
    return list(dict.fromkeys(re.findall(r"\b(?:1[89]\d\d|20[0-3]\d)\b", str(text or ""))))


def build_cluster_queries(cluster: dict[str, Any]) -> dict[str, Any]:
    """Generate provider-tailored Round 1 (focused) and Round 2 (broadened) queries for a cluster."""
    entity = _clean_text(cluster.get("entity") or "")
    action = _clean_text(cluster.get("action") or "")
    era = _clean_text(cluster.get("era") or "")
    loc = _clean_text(cluster.get("location") or "")
    category = str(cluster.get("category") or "historical_archive")
    briefs = [_clean_text(b) for b in (cluster.get("briefs") or []) if str(b).strip()]
    primary_brief = briefs[0] if briefs else entity or loc

    sq = cluster.get("search_queries") if isinstance(cluster.get("search_queries"), dict) else {}
    dir_en = _clean_text(sq.get("en") or "")
    dir_zh = _clean_text(sq.get("zh") or "")

    joined = " ".join(x for x in (entity, action, era, loc, primary_brief) if x)
    en_alpha = _real_english_tokens(joined)
    years = _year_tokens(f"{era} {primary_brief}")

    # Build English core ONLY from explicit director `search_queries.en` OR real alphabetic English tokens
    if dir_en:
        en_core = dir_en
    elif en_alpha:
        en_core = " ".join(dict.fromkeys([*en_alpha[:6], *years[:1]])).strip()
    else:
        en_core = ""

    # Build native/ZH core preserving entity + action + era + location (never drops Chinese!)
    if dir_zh:
        native_r1 = dir_zh
    else:
        parts_r1 = [x for x in (entity, action, era, loc) if x]
        # If structured fields exist without action, pull short phrase from primary_brief if not redundant
        if parts_r1 and not action and primary_brief and len(primary_brief) <= 28 and primary_brief not in " ".join(parts_r1):
            parts_r1 = [primary_brief] if entity in primary_brief else [*parts_r1, primary_brief[:16]]
        native_r1 = " ".join(dict.fromkeys(parts_r1)).strip() or primary_brief

    native_r2 = " ".join(dict.fromkeys(x for x in (entity or loc, era) if x)).strip() or native_r1

    en_query_missing = (not en_core) and _has_cjk(native_r1)
    # For English-indexed archives: use `en_core` when available; NEVER strip Chinese to bare year digits!
    archive_base_r1 = en_core if en_core else native_r1
    archive_base_r2 = en_core if en_core else native_r2

    archive_r1 = f"{archive_base_r1} archival footage".strip() if en_core else archive_base_r1
    archive_r2 = f"{archive_base_r2} documentary newsreel".strip() if en_core else native_r2

    wiki_video_r1 = archive_base_r1
    wiki_photo_r1 = f"{archive_base_r1} photograph".strip() if en_core else f"{native_r1} 照片".strip()
    nasa_r1 = archive_base_r1

    # Modern stock (Pixabay / Pexels): clean visual descriptors ONLY — NEVER archival/newsreel suffixes!
    stock_r1 = en_core if en_core else native_r1
    stock_r2 = " ".join(en_alpha[:3]) if en_alpha else (entity or loc or native_r2)

    # Editorial (YouTube / Bilibili): keep Chinese clean without English suffix pollution!
    if _has_cjk(native_r1) and not dir_en:
        ed_suffix_zh = "发布会" if category == "tech_launch_product" else ("纪录片" if category == "documentary_film_quote" else "现场")
        editorial_r1 = native_r1 if any(k in native_r1 for k in ("现场", "发布会", "演讲", "采访", "纪录片", "新闻")) else f"{native_r1} {ed_suffix_zh}".strip()
        editorial_r2 = f"{native_r2} 采访 实拍".strip()
    else:
        ed_suffix_en = "official keynote" if category == "tech_launch_product" else ("documentary clip" if category == "documentary_film_quote" else "news footage")
        ed_base1 = en_core or native_r1
        ed_base2 = en_core or native_r2
        editorial_r1 = f"{ed_base1} {ed_suffix_en}".strip()
        editorial_r2 = f"{ed_base2} interview report".strip()

    return {
        "cluster_id": cluster.get("cluster_id"),
        "category": category,
        "truth_mode": cluster.get("truth_mode", "representative"),
        "has_cjk": _has_cjk(native_r1),
        "en_query_missing": en_query_missing,
        "anti_spam_terms": list(ANTI_SPAM_TERMS),
        "anti_spam_keywords": list(ANTI_SPAM_KEYWORDS),
        "rounds": {
            "round1": {
                "archive_org": archive_r1,
                "wikimedia_video": wiki_video_r1,
                "wikimedia_photo": wiki_photo_r1,
                "nasa_dvids": nasa_r1,
                "ytdlp_editorial": editorial_r1,
                "ytdlp_bilibili": native_r1 if _has_cjk(native_r1) else "",
                "pixabay": stock_r1,
                "pexels": stock_r1,
            },
            "round2": {
                "archive_org": archive_r2,
                "wikimedia_video": archive_base_r2,
                "wikimedia_photo": f"{archive_base_r2} historical".strip() if en_core else native_r2,
                "nasa_dvids": archive_base_r2,
                "ytdlp_editorial": editorial_r2,
                "ytdlp_bilibili": native_r2 if _has_cjk(native_r2) else "",
                "pixabay": stock_r2,
                "pexels": stock_r2,
            },
        },
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("cluster_json", type=Path)
    args = ap.parse_args(argv)
    data = json.loads(args.cluster_json.read_text(encoding="utf-8"))
    clusters = data.get("clusters", [data]) if isinstance(data, dict) else data
    out = [build_cluster_queries(c) for c in clusters]
    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
