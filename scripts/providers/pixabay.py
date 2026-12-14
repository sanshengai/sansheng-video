"""Optional Pixabay Video API stock B-roll adapter (free commercial Pixabay License, 24h cache)."""
from __future__ import annotations

from pathlib import Path
import urllib.parse

from .base import DEFAULT_CACHE_DIR, SourcingCandidate, SourceProvider, http_get_json, read_env_var

PIXABAY_VIDEOS_API = "https://pixabay.com/api/videos/"
PIXABAY_LICENSE_URL = "https://pixabay.com/service/license-summary/"


class PixabayOptionalProvider(SourceProvider):
    name = "pixabay"
    requires_key = True

    def __init__(self, *, env_file: Path | None = None) -> None:
        self._env_file = env_file

    def available(self) -> bool:
        return bool(read_env_var("PIXABAY_API_KEY", env_file=self._env_file))

    def search(
        self,
        query: str,
        *,
        limit: int = 3,
        media_kind: str = "video",
        cache_dir: Path | None = DEFAULT_CACHE_DIR,
        orientation: str = "landscape",
    ) -> list[SourcingCandidate]:
        key = read_env_var("PIXABAY_API_KEY", env_file=self._env_file)
        q_clean = query.strip()[:100]
        if not key or media_kind != "video" or not q_clean:
            return []

        per_page = min(max(3, limit * 2), 10)
        url = PIXABAY_VIDEOS_API + "?" + urllib.parse.urlencode({
            "key": key,
            "q": q_clean,
            "per_page": per_page,
            "safesearch": "true",
        })
        # Pixabay API terms require >=24h caching of search responses; cache key excludes API key.
        cache_key = f"pixabay:videos:v1:{q_clean.lower()}:{orientation}:{per_page}"
        try:
            raw = http_get_json(url, cache_dir=cache_dir, cache_ttl_s=86400, cache_key=cache_key)
        except Exception:
            # Never leak credential-bearing query string exceptions
            return []

        rows: list[SourcingCandidate] = []
        for hit in raw.get("hits") or []:
            videos = hit.get("videos") or {}
            # Prefer HD <=1080p variants (`large` / `medium` / `small`) to avoid unnecessary 4K fetches
            ordered_variants = []
            for slot in ("large", "medium", "small", "tiny"):
                v = videos.get(slot)
                if isinstance(v, dict) and v.get("url") and int(v.get("width") or 0) > 0:
                    ordered_variants.append(v)
            if not ordered_variants:
                continue
            hd_ok = [v for v in ordered_variants if min(int(v["width"]), int(v["height"])) <= 1080]
            best = max(hd_ok or ordered_variants, key=lambda v: min(int(v["width"]), int(v["height"])))
            bw, bh = int(best["width"]), int(best["height"])
            ratio = bw / max(1, bh)
            if orientation == "landscape" and ratio < 0.9:
                continue
            if orientation == "portrait" and ratio > 1.3:
                continue

            tags = str(hit.get("tags") or q_clean)
            rows.append(SourcingCandidate(
                provider=self.name,
                asset_id=str(hit.get("id") or ""),
                media_kind="video",
                title=tags[:120],
                page_url=str(hit.get("pageURL") or ""),
                download_url=str(best["url"]),
                thumbnail_url=str(best.get("thumbnail") or ""),
                creator=str(hit.get("user") or "Pixabay Creator"),
                duration_s=float(hit.get("duration") or 0.0),
                width=bw,
                height=bh,
                license_id="Pixabay-Free",
                license_url=PIXABAY_LICENSE_URL,
                rights_tier="R1",
                attribution_required=False,
                description=tags[:200],
            ))
            if len(rows) >= limit:
                break
        return rows
