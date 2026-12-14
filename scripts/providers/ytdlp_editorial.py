"""Zero-key yt-dlp editorial/news/documentary discovery & bounded section fetcher.

Supports YouTube/Bilibili/official newsroom pages with:
- Metadata-only discovery (`--dump-single-json --skip-download`) extracting chapters,
  subtitles/captions, and replay heatmap BEFORE downloading a single byte of video.
- Bounded section fetch (`--download-sections *start-end`) so long documentaries/keynotes
  never download full multi-hour files.
"""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
from typing import Any

from .base import DEFAULT_CACHE_DIR, SourcingCandidate, SourceProvider, is_watermarked_url_or_title


class YtdlpEditorialProvider(SourceProvider):
    name = "ytdlp_editorial"
    requires_key = False

    def available(self) -> bool:
        return bool(shutil.which("yt-dlp"))

    def search(
        self,
        query: str,
        *,
        limit: int = 3,
        media_kind: str = "video",
        cache_dir: Path | None = DEFAULT_CACHE_DIR,
        source_prefix: str = "ytsearch",
        timeout: int = 30,
    ) -> list[SourcingCandidate]:
        if media_kind != "video" or not query.strip() or not self.available():
            return []
        n = min(max(1, limit), 5)
        search_expr = f"{source_prefix}{n}:{query}"
        cmd = [
            "yt-dlp", "--dump-single-json", "--flat-playlist", "--no-warnings",
            "--skip-download", search_expr,
        ]
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        except (OSError, subprocess.SubprocessError):
            return []
        if proc.returncode != 0 or not proc.stdout.strip():
            return []
        try:
            data = json.loads(proc.stdout)
        except json.JSONDecodeError:
            return []

        entries = data.get("entries") or ([data] if data.get("id") else [])
        out: list[SourcingCandidate] = []
        for e in entries[:limit]:
            if not isinstance(e, dict):
                continue
            vid = str(e.get("id") or "").strip()
            url = str(e.get("webpage_url") or e.get("url") or "").strip()
            if url and not url.startswith("http"):
                url = f"https://www.youtube.com/watch?v={vid}"
            title = str(e.get("title") or vid)
            if not url or is_watermarked_url_or_title(url, title):
                continue
            dur = float(e.get("duration") or 0.0)
            lic = str(e.get("license") or "")
            is_cc = "creative commons" in lic.lower()
            out.append(SourcingCandidate(
                provider=self.name,
                asset_id=vid or url[-16:],
                media_kind="video",
                title=title,
                page_url=url,
                download_url=url,
                thumbnail_url=str(e.get("thumbnail") or ""),
                creator=str(e.get("channel") or e.get("uploader") or ""),
                year=str(e.get("upload_date") or "")[:4],
                duration_s=round(dur, 2),
                width=int(e.get("width") or 0),
                height=int(e.get("height") or 0),
                license_id="CC-BY" if is_cc else "EditorialCitation",
                license_url="https://creativecommons.org/licenses/by/3.0/" if is_cc else url,
                rights_tier="R2" if is_cc else "R3",
                attribution_required=True,
                chapters=list(e.get("chapters") or []),
                heatmap=list(e.get("heatmap") or []),
                description=str(e.get("description") or "")[:400],
            ))
        return out

    def inspect_anchors(self, url: str, *, timeout: int = 25) -> dict[str, Any]:
        """Fetch full metadata (chapters, heatmap, duration, available subtitles) with zero video download."""
        if not self.available():
            raise RuntimeError("yt-dlp not installed")
        cmd = ["yt-dlp", "--dump-single-json", "--skip-download", "--no-playlist", "--no-warnings", url]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        if proc.returncode != 0 or not proc.stdout.strip():
            raise RuntimeError(f"yt-dlp inspect failed: {proc.stderr[-300:]}")
        info = json.loads(proc.stdout)
        return {
            "id": info.get("id"),
            "title": info.get("title"),
            "duration_s": float(info.get("duration") or 0.0),
            "width": int(info.get("width") or 0),
            "height": int(info.get("height") or 0),
            "uploader": info.get("channel") or info.get("uploader") or "",
            "license": info.get("license") or "",
            "chapters": info.get("chapters") or [],
            "heatmap": info.get("heatmap") or [],
            "subtitles_langs": sorted((info.get("subtitles") or {}).keys()),
            "auto_caption_langs": sorted((info.get("automatic_captions") or {}).keys()),
        }

    def fetch_section(
        self,
        url: str,
        out_path: Path,
        *,
        start_s: float,
        end_s: float,
        max_height: int = 1080,
        strip_audio: bool = True,
        timeout: int = 45,
    ) -> Path:
        """Download ONLY `[start_s, end_s]` bounded section via yt-dlp --download-sections."""
        if not self.available():
            raise RuntimeError("yt-dlp not installed")
        if end_s <= start_s:
            raise ValueError("end_s must be > start_s")
        out_path = Path(out_path).resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        fmt = f"bv[height<={max_height}][ext=mp4]/b[height<={max_height}][ext=mp4]/b[height<={max_height}]" if strip_audio else f"bv[height<={max_height}]+ba/b[height<={max_height}]"
        cmd = [
            "yt-dlp", "--no-playlist", "--no-warnings",
            "--download-sections", f"*{start_s:.2f}-{end_s:.2f}",
            "--force-keyframes-at-cuts",
            "-f", fmt,
            "--merge-output-format", "mp4",
            "-o", str(out_path),
            url,
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        if proc.returncode != 0 or not out_path.is_file() or out_path.stat().st_size < 1024:
            raise RuntimeError(f"yt-dlp section download failed: {proc.stderr[-300:]}")
        return out_path
