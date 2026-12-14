#!/usr/bin/env python3
"""De-rhetoricized bilingual query planner for archival video, real historical photos & editorial clips.

Produces max 2 bounded query rounds per sourcing cluster:
- Round 1: Exact canonical entity + era/year + provider dialect keywords.
- Round 2: Broadened parent context / visual nouns while keeping exactness constraints intact.
Automatically strips Chinese poetic rhetoric and excludes compilation/reaction spam.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
from typing import Any

# Common Chinese rhetorical filler words that poison stock/archive search
_RHETORIC_RE = re.compile(
    r"(?:浪潮澎湃|风起云涌|波澜壮阔|震撼人心|历史长河|时代巨轮|飞速发展|悄然兴起|拉开序幕|"
    r"极具视觉冲击力|电影感|史诗级|宏大视角|缓缓推进|特写镜头|空镜|画面)"
)

ANTI_SPAM_TERMS = ("-reaction", "-compilation", "-amv", "-remix", "-top10", "-tiktok")


def _clean_text(text: str) -> str:
    s = _RHETORIC_RE.sub(" ", str(text or ""))
    s = re.sub(r"[，。！？、；：“”‘’（）()《》【】\[\]]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _ascii_tokens(text: str) -> list[str]:
    return re.findall(r"[A-Za-z0-9][A-Za-z0-9._-]{1,}", str(text or ""))


def build_cluster_queries(cluster: dict[str, Any]) -> dict[str, Any]:
    """Generate provider-tailored Round 1 (exact) and Round 2 (broadened) queries for a cluster."""
    entity = _clean_text(cluster.get("entity") or "")
    era = _clean_text(cluster.get("era") or "")
    loc = _clean_text(cluster.get("location") or "")
    category = str(cluster.get("category") or "historical_archive")
    briefs = [_clean_text(b) for b in (cluster.get("briefs") or []) if str(b).strip()]
    primary_brief = briefs[0] if briefs else entity or loc

    # Extract concise visual tokens
    ascii_toks = _ascii_tokens(" ".join([entity, era, loc, primary_brief]))
    en_core = " ".join(dict.fromkeys(ascii_toks[:6]))

    round1_base = " ".join(x for x in (entity, era, loc) if x).strip() or primary_brief
    round2_base = " ".join(x for x in (entity or loc, era) if x).strip() or en_core or primary_brief

    archive_r1 = f"{en_core or round1_base} archival footage".strip()
    archive_r2 = f"{en_core or round2_base} documentary newsreel".strip()

    wiki_video_r1 = f"{en_core or round1_base}".strip()
    wiki_photo_r1 = f"{en_core or round1_base} photograph".strip()

    nasa_r1 = f"{en_core or round1_base}".strip()

    editorial_suffix = "official footage" if category == "tech_launch_product" else ("documentary" if category == "documentary_film_quote" else "news footage")
    editorial_r1 = f"{round1_base} {editorial_suffix}".strip()
    editorial_r2 = f"{round2_base} interview report".strip()

    return {
        "cluster_id": cluster.get("cluster_id"),
        "category": category,
        "truth_mode": cluster.get("truth_mode", "representative"),
        "anti_spam_terms": list(ANTI_SPAM_TERMS),
        "rounds": {
            "round1": {
                "archive_org": archive_r1,
                "wikimedia_video": wiki_video_r1,
                "wikimedia_photo": wiki_photo_r1,
                "nasa_dvids": nasa_r1,
                "ytdlp_editorial": editorial_r1,
                "pexels": en_core or round1_base,
            },
            "round2": {
                "archive_org": archive_r2,
                "wikimedia_video": round2_base,
                "wikimedia_photo": f"{round2_base} historical",
                "nasa_dvids": round2_base,
                "ytdlp_editorial": editorial_r2,
                "pexels": round2_base,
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
