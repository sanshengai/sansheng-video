"""Zero-key NASA Image and Video Library API provider (space, science, Earth, historical missions)."""
from __future__ import annotations

from pathlib import Path
import re
import urllib.parse

from .base import DEFAULT_CACHE_DIR, SourcingCandidate, SourceProvider, http_get_json

NASA_SEARCH = "https://images-api.nasa.gov/search"


class NasaProvider(SourceProvider):
    name = "nasa_dvids"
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
        mtype = "video" if media_kind == "video" else "image"
        params = urllib.parse.urlencode({"q": q_clean, "media_type": mtype, "page_size": str(min(max(1, limit), 8))})
        data = http_get_json(f"{NASA_SEARCH}?{params}", cache_dir=cache_dir, cache_ttl_s=86400)
        items = ((data.get("collection") or {}).get("items")) or []
        results: list[SourcingCandidate] = []
        for item in items[:limit]:
            drows = item.get("data") or []
            if not drows:
                continue
            meta = drows[0]
            nasa_id = str(meta.get("nasa_id") or "").strip()
            manifest_href = str(item.get("href") or "")
            if not nasa_id or not manifest_href.startswith("https://"):
                continue
            try:
                asset_urls = http_get_json(manifest_href.replace(" ", "%20"), cache_dir=cache_dir, cache_ttl_s=86400, timeout=15)
            except Exception:
                continue
            if not isinstance(asset_urls, list):
                continue
            norm_urls = [
                (u.replace("http://images-assets.nasa.gov/", "https://images-assets.nasa.gov/", 1).replace(" ", "%20"))
                for u in asset_urls
                if isinstance(u, str)
            ]
            dl_url = ""
            if media_kind == "video":
                mp4s = [u for u in norm_urls if u.startswith("https://") and u.lower().endswith(".mp4")]
                dl_url = next((u for u in mp4s if "~medium" in u or "~large" in u or "~orig" in u), mp4s[0] if mp4s else "")
            else:
                imgs = [u for u in norm_urls if u.startswith("https://") and u.lower().endswith((".jpg", ".jpeg", ".png"))]
                dl_url = next((u for u in imgs if "~large" in u or "~medium" in u or "~orig" in u), imgs[0] if imgs else "")
            if not dl_url:
                continue
            thumb = ""
            for lnk in item.get("links") or []:
                if lnk.get("rel") == "preview" and str(lnk.get("href") or "").startswith("https://"):
                    thumb = lnk["href"]
                    break
            dc = str(meta.get("date_created") or "")
            year = dc[:4] if len(dc) >= 4 and dc[:4].isdigit() else ""
            results.append(SourcingCandidate(
                provider=self.name,
                asset_id=nasa_id,
                media_kind=media_kind,
                title=str(meta.get("title") or nasa_id),
                page_url=f"https://images.nasa.gov/details/{urllib.parse.quote(nasa_id)}",
                download_url=dl_url,
                thumbnail_url=thumb,
                creator=str(meta.get("center") or "NASA"),
                year=year,
                license_id="NASA-PublicDomain",
                license_url="https://www.nasa.gov/nasa-brand-center/images-and-media/",
                rights_tier="R1",
                attribution_required=False,
                description=str(meta.get("description") or "")[:400],
            ))
        return results
