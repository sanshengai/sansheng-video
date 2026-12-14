"""Zero-key Internet Archive provider (historical documentaries, Prelinger newsreels, FedFlix, PD classic cinema)."""
from __future__ import annotations

from pathlib import Path
import re
import urllib.parse
from typing import Any

from .base import (
    DEFAULT_CACHE_DIR,
    SourcingCandidate,
    SourceProvider,
    http_get_json,
    is_watermarked_url_or_title,
    strip_exclusion_flags,
)

ADV_SEARCH_API = "https://archive.org/advancedsearch.php"
METADATA_API = "https://archive.org/metadata/"

_PD_NEGATION_RE = re.compile(
    r"(?:not\s+(?:in\s+the\s+)?public\s+domain|no\s+longer\s+public\s+domain|"
    r"all\s+rights\s+reserved|copyright\s+protected|copyrighted|restricted\s+use)",
    re.I,
)


def _classify_archive_license(license_url: str, rights_text: str) -> tuple[str, str, bool]:
    low = f"{license_url} {rights_text}".lower()
    # Check explicit copyright / negation BEFORE matching "public domain"!
    if _PD_NEGATION_RE.search(low):
        return ("ArchiveRestricted", "R3", True)
    if any(k in low for k in ("publicdomain", "public domain", "cc0", "zero/1.0", "mark/1.0", "no known copyright")):
        return ("PublicDomain", "R1", False)
    if "/licenses/by/" in low or "cc-by" in low or "attribution" in low:
        if any(tok in low for tok in ("by-nc", "by-nd", "by-sa", "/nc/", "/nd/", "/sa/", "noncommercial", "noderivs", "sharealike")):
            return ("CC-Restricted", "R3", True)
        return ("CC-BY", "R2", True)
    if license_url:
        return (license_url[:80], "R3", True)
    return ("ArchiveUnspecified", "R3", True)


def _pick_best_mp4(identifier: str, files: list[dict[str, Any]]) -> tuple[str, float, int, int]:
    best_url = ""
    best_score = -1
    best_meta = (0.0, 0, 0)
    for f in files:
        name = str(f.get("name") or "")
        if not name.lower().endswith(".mp4"):
            continue
        fmt = str(f.get("format") or "").lower()
        w = int(float(f.get("width") or 0))
        h = int(float(f.get("height") or 0))
        try:
            dur = float(f.get("length") or 0.0)
        except (ValueError, TypeError):
            dur = 0.0
        score = min(w, 1920) + (200 if "h.264" in fmt or "mpeg4" in fmt else 0)
        if score > best_score:
            best_score = score
            best_url = f"https://archive.org/download/{urllib.parse.quote(identifier)}/{urllib.parse.quote(name)}"
            best_meta = (dur, w, h)
    return best_url, best_meta[0], best_meta[1], best_meta[2]


class ArchiveOrgProvider(SourceProvider):
    name = "archive_org"
    requires_key = False

    def search(
        self,
        query: str,
        *,
        limit: int = 5,
        media_kind: str = "video",
        cache_dir: Path | None = DEFAULT_CACHE_DIR,
    ) -> list[SourcingCandidate]:
        if media_kind != "video" or not query.strip():
            return []
        q_clean = strip_exclusion_flags(query)
        q_expr = f"({q_clean}) AND mediatype:(movies)"
        params = urllib.parse.urlencode([
            ("q", q_expr),
            ("fl[]", "identifier"),
            ("fl[]", "title"),
            ("fl[]", "creator"),
            ("fl[]", "year"),
            ("fl[]", "description"),
            ("fl[]", "licenseurl"),
            ("rows", str(min(max(1, limit), 8))),
            ("page", "1"),
            ("output", "json"),
        ])
        data = http_get_json(f"{ADV_SEARCH_API}?{params}", cache_dir=cache_dir, cache_ttl_s=86400)
        docs = ((data.get("response") or {}).get("docs")) or []
        results: list[SourcingCandidate] = []
        for doc in docs[:limit]:
            ident = str(doc.get("identifier") or "").strip()
            if not ident:
                continue
            title = str(doc.get("title") or ident)
            page_url = f"https://archive.org/details/{urllib.parse.quote(ident)}"
            if is_watermarked_url_or_title(page_url, title):
                continue
            try:
                meta = http_get_json(f"{METADATA_API}{urllib.parse.quote(ident)}", cache_dir=cache_dir, cache_ttl_s=86400, timeout=15)
            except Exception:
                continue
            dl_url, dur, w, h = _pick_best_mp4(ident, meta.get("files") or [])
            if not dl_url:
                continue
            md = meta.get("metadata") or {}
            lic_url = str(md.get("licenseurl") or doc.get("licenseurl") or "")
            rights_txt = str(md.get("rights") or "")
            lic_id, rtier, attr = _classify_archive_license(lic_url, rights_txt)
            creator = doc.get("creator") or md.get("creator") or "Internet Archive"
            if isinstance(creator, list):
                creator = ", ".join(str(x) for x in creator[:2])
            desc = doc.get("description") or md.get("description") or ""
            if isinstance(desc, list):
                desc = " ".join(str(x) for x in desc)
            results.append(SourcingCandidate(
                provider=self.name,
                asset_id=ident,
                media_kind="video",
                title=title,
                page_url=page_url,
                download_url=dl_url,
                thumbnail_url=f"https://archive.org/services/img/{urllib.parse.quote(ident)}",
                creator=str(creator),
                year=str(doc.get("year") or md.get("year") or ""),
                duration_s=round(dur, 2),
                width=w,
                height=h,
                license_id=lic_id,
                license_url=lic_url or page_url,
                rights_tier=rtier,
                attribution_required=attr,
                description=re.sub(r"<[^>]+>", " ", str(desc))[:400],
            ))
        return results
