"""Zero-key Wikimedia Commons MediaWiki API provider (historical/public videos AND real archival photos)."""
from __future__ import annotations

from pathlib import Path
import re
import urllib.parse
from typing import Any

from .base import DEFAULT_CACHE_DIR, SourcingCandidate, SourceProvider, http_get_json, is_watermarked_url_or_title

WIKI_API = "https://commons.wikimedia.org/w/api.php"


def _parse_wiki_license(ext: dict[str, Any]) -> tuple[str, str, str, bool]:
    short = str(((ext.get("LicenseShortName") or {}).get("value")) or "").strip()
    lurl = str(((ext.get("LicenseUrl") or {}).get("value")) or "").strip()
    low = f"{short} {lurl}".lower()
    if any(k in low for k in ("public domain", "pd-", "cc0", "cc-zero", "pdm")):
        return (short or "PublicDomain", lurl, "R1", False)
    if "cc by" in low or "cc-by" in low:
        if "nc" in low or "nd" in low:
            return (short or "CC-NC/ND", lurl, "R4", True)
        if "sa" in low:
            # ShareAlike kept at R2 with explicit license tag; strict_cleared commercial users can filter SA
            return (short or "CC-BY-SA", lurl, "R2", True)
        return (short or "CC-BY", lurl, "R2", True)
    return (short or "Unknown", lurl, "R4", True)


def _strip_html(val: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", str(val or ""))).strip()


class WikimediaProvider(SourceProvider):
    name = "wikimedia"
    requires_key = False

    def search(
        self,
        query: str,
        *,
        limit: int = 5,
        media_kind: str = "video",
        cache_dir: Path | None = DEFAULT_CACHE_DIR,
    ) -> list[SourcingCandidate]:
        q_clean = re.sub(r"-\w+", "", query).strip()
        if not q_clean:
            return []
        ftype = "video" if media_kind == "video" else "bitmap"
        params = urllib.parse.urlencode({
            "action": "query",
            "format": "json",
            "generator": "search",
            "gsrnamespace": "6",  # File: namespace
            "gsrsearch": f"{q_clean} filetype:{ftype}",
            "gsrlimit": str(min(max(1, limit * 2), 12)),
            "prop": "imageinfo",
            "iiprop": "url|size|mime|extmetadata",
            "iiurlwidth": "1920",
        })
        data = http_get_json(f"{WIKI_API}?{params}", cache_dir=cache_dir, cache_ttl_s=86400)
        pages = ((data.get("query") or {}).get("pages")) or {}
        out: list[SourcingCandidate] = []
        for pid, page in sorted(pages.items(), key=lambda kv: int(kv[1].get("index") or 999)):
            infos = page.get("imageinfo") or []
            if not infos:
                continue
            ii = infos[0]
            mime = str(ii.get("mime") or "").lower()
            if media_kind == "video" and not mime.startswith("video/"):
                continue
            if media_kind == "image" and not mime.startswith("image/"):
                continue
            title = str(page.get("title") or "").replace("File:", "")
            dl_url = str(ii.get("url") or "")
            thumb_url = str(ii.get("thumburl") or "")
            orig_w = int(ii.get("width") or 0)
            if media_kind == "image" and thumb_url and orig_w > 1920:
                dl_url = thumb_url
            desc_url = str(ii.get("descriptionurl") or dl_url)
            if not dl_url or is_watermarked_url_or_title(desc_url, title):
                continue
            ext = ii.get("extmetadata") or {}
            lic_id, lic_url, rtier, attr = _parse_wiki_license(ext)
            if rtier == "R4":
                continue
            artist = _strip_html(((ext.get("Artist") or {}).get("value")) or "Wikimedia Contributor")
            date_raw = _strip_html(((ext.get("DateTimeOriginal") or {}).get("value")) or "")
            ym = re.search(r"(18\d\d|19\d\d|20\d\d)", date_raw)
            desc = _strip_html(((ext.get("ImageDescription") or {}).get("value")) or "")
            out.append(SourcingCandidate(
                provider=self.name,
                asset_id=f"wm-{pid}",
                media_kind=media_kind,
                title=title,
                page_url=desc_url,
                download_url=dl_url,
                thumbnail_url=thumb_url,
                creator=artist[:120],
                year=ym.group(1) if ym else "",
                duration_s=float(ii.get("duration") or 0.0),
                width=int(ii.get("width") or 0),
                height=int(ii.get("height") or 0),
                license_id=lic_id,
                license_url=lic_url or desc_url,
                rights_tier=rtier,
                attribution_required=attr,
                description=desc[:400],
            ))
            if len(out) >= limit:
                break
        return out
