"""Optional Pexels/Pixabay stock B-roll adapter (silently skipped when API keys are unconfigured)."""
from __future__ import annotations

from pathlib import Path
import urllib.parse

from .base import DEFAULT_CACHE_DIR, SourcingCandidate, SourceProvider, http_get_json, read_env_var


class PexelsOptionalProvider(SourceProvider):
    name = "pexels"
    requires_key = True

    def __init__(self, *, env_file: Path | None = None) -> None:
        self._env_file = env_file

    def available(self) -> bool:
        return bool(read_env_var("PEXELS_API_KEY", env_file=self._env_file))

    def search(
        self,
        query: str,
        *,
        limit: int = 3,
        media_kind: str = "video",
        cache_dir: Path | None = DEFAULT_CACHE_DIR,
        orientation: str = "landscape",
    ) -> list[SourcingCandidate]:
        key = read_env_var("PEXELS_API_KEY", env_file=self._env_file)
        if not key or media_kind != "video" or not query.strip():
            return []
        url = "https://api.pexels.com/videos/search?" + urllib.parse.urlencode({
            "query": query,
            "orientation": orientation,
            "per_page": min(max(1, limit), 5),
        })
        try:
            raw = http_get_json(url, headers={"Authorization": key}, cache_dir=cache_dir, cache_ttl_s=21600)
        except Exception:
            # Never leak credential-bearing exception strings
            return []
        rows: list[SourcingCandidate] = []
        for v in (raw.get("videos") or [])[:limit]:
            variants = [
                f for f in (v.get("video_files") or [])
                if f.get("file_type") == "video/mp4" and f.get("width") and f.get("height")
            ]
            if not variants:
                continue
            suitable = [f for f in variants if min(f["width"], f["height"]) <= 1080] or variants
            best = max(suitable, key=lambda f: min(f["width"], f["height"]))
            rows.append(SourcingCandidate(
                provider=self.name,
                asset_id=str(v["id"]),
                media_kind="video",
                title=query,
                page_url=str(v.get("url") or ""),
                download_url=str(best["link"]),
                thumbnail_url=str(v.get("image") or ""),
                creator=str((v.get("user") or {}).get("name") or "Pexels Creator"),
                duration_s=float(v.get("duration") or 0.0),
                width=int(best["width"]),
                height=int(best["height"]),
                license_id="Pexels-Free",
                license_url="https://www.pexels.com/license/",
                rights_tier="R1",
                attribution_required=False,
            ))
        return rows
