"""Uniform provider contract & shared HTTP/cache/cooldown utilities for video & archival photo sourcing."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import subprocess
import time
from typing import Any
import urllib.parse
import urllib.request

DEFAULT_CACHE_DIR = Path.home() / ".cache" / "sansheng-video" / "sourcing"
USER_AGENT = "sansheng-video-sourcing/1.0 (https://github.com/sanshengai/sansheng-video)"

# Hard R4 watermark/stock-preview domain denylist
WATERMARK_DOMAIN_RE = re.compile(
    r"(?:gettyimages\.|shutterstock\.|istockphoto\.|alamy\.|pond5\.|vcg\.com|visualchina\.|"
    r"123rf\.|dreamstime\.|depositphotos\.|stock\.adobe\.com|vjshi\.com/preview)",
    re.I,
)


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def is_watermarked_url_or_title(url: str = "", title: str = "") -> bool:
    blob = f"{url} {title}"
    if WATERMARK_DOMAIN_RE.search(blob):
        return True
    if re.search(r"\b(?:watermark|preview only|shutterstock|getty images|istock)\b", blob, re.I):
        return True
    return False


def http_get_json(
    url: str,
    *,
    headers: dict[str, str] | None = None,
    timeout: int = 20,
    max_bytes: int = 6 * 1024 * 1024,
    cache_dir: Path | None = None,
    cache_ttl_s: int = 21600,
) -> dict[str, Any]:
    """HTTPS-only JSON GET with content-hashed caching and credential-safe redirect protection."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme != "https":
        raise ValueError(f"HTTPS required: {url}")

    cpath = None
    if cache_dir is not None:
        cpath = Path(cache_dir) / (hashlib.sha256(url.encode("utf-8")).hexdigest() + ".json")
        if cpath.is_file() and (time.time() - cpath.stat().st_mtime) < cache_ttl_s:
            return json.loads(cpath.read_text(encoding="utf-8"))

    req_headers = {"User-Agent": USER_AGENT, **(headers or {})}
    has_auth = any(k.lower() == "authorization" for k in req_headers)

    class _SafeRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, rh, newurl):
            np = urllib.parse.urlsplit(newurl)
            if np.scheme != "https":
                raise ValueError("HTTPS redirect required")
            if has_auth and np.netloc != parts.netloc:
                raise ValueError("Refused credential-bearing cross-origin redirect")
            return super().redirect_request(req, fp, code, msg, rh, newurl)

    opener = urllib.request.build_opener(_SafeRedirect())
    with opener.open(urllib.request.Request(url, headers=req_headers), timeout=timeout) as resp:
        if urllib.parse.urlsplit(resp.url).scheme != "https":
            raise ValueError("HTTPS final URL required")
        raw = resp.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise ValueError("JSON response exceeded size budget")
    data = json.loads(raw.decode("utf-8", errors="replace"))
    if cpath is not None:
        cpath.parent.mkdir(parents=True, exist_ok=True)
        cpath.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return data


def fetch_http_range_video_slice(
    url: str,
    out_path: Path,
    *,
    start_s: float = 0.0,
    duration_s: float = 20.0,
    strip_audio: bool = True,
    timeout: int = 35,
) -> Path:
    """Pull ONLY a bounded time window from a direct HTTPS MP4/WebM URL using FFmpeg seeking (HTTP Range)."""
    if urllib.parse.urlsplit(url).scheme != "https":
        raise ValueError("HTTPS required for remote video fetch")
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-y", "-v", "error",
        "-user_agent", USER_AGENT,
        "-ss", f"{max(0.0, start_s):.3f}",
        "-i", url,
        "-t", f"{max(1.0, duration_s):.3f}",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-pix_fmt", "yuv420p",
    ]
    if strip_audio:
        cmd.append("-an")
    else:
        cmd.extend(["-c:a", "aac", "-ar", "48000", "-ac", "2"])
    cmd.extend(["-movflags", "+faststart", str(out_path)])
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0 or not out_path.is_file() or out_path.stat().st_size < 1024:
        raise RuntimeError(f"FFmpeg partial fetch failed: {proc.stderr[-300:]}")
    return out_path


def download_image_file(url: str, out_path: Path, *, max_bytes: int = 25 * 1024 * 1024, timeout: int = 25) -> Path:
    """Download a verified historical/archival real photo (only used when real video is unavailable)."""
    if urllib.parse.urlsplit(url).scheme != "https":
        raise ValueError("HTTPS required for image fetch")
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    deadline = time.monotonic() + max(5.0, float(timeout))
    chunks = bytearray()
    with urllib.request.urlopen(req, timeout=min(15, timeout)) as resp:
        while True:
            if time.monotonic() > deadline:
                raise TimeoutError(f"Image download exceeded {timeout}s wall-clock deadline")
            blk = resp.read(65536)
            if not blk:
                break
            chunks.extend(blk)
            if len(chunks) > max_bytes:
                raise ValueError("Image size out of valid bounds")
    raw = bytes(chunks)
    if len(raw) < 256:
        raise ValueError("Image size out of valid bounds")
    out_path.write_bytes(raw)
    return out_path


@dataclass
class SourcingCandidate:
    provider: str
    asset_id: str
    media_kind: str  # "video" | "image" (real historical photo only)
    title: str
    page_url: str
    download_url: str
    thumbnail_url: str = ""
    creator: str = ""
    year: str = ""
    duration_s: float = 0.0
    width: int = 0
    height: int = 0
    license_id: str = "unknown"
    license_url: str = ""
    rights_tier: str = "R4"
    attribution_required: bool = False
    chapters: list[dict[str, Any]] = field(default_factory=list)
    subtitle_hints: list[dict[str, Any]] = field(default_factory=list)
    heatmap: list[dict[str, Any]] = field(default_factory=list)
    description: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "asset_id": self.asset_id,
            "media_kind": self.media_kind,
            "title": self.title,
            "page_url": self.page_url,
            "download_url": self.download_url,
            "thumbnail_url": self.thumbnail_url,
            "creator": self.creator,
            "year": self.year,
            "duration_s": self.duration_s,
            "width": self.width,
            "height": self.height,
            "license_id": self.license_id,
            "license_url": self.license_url,
            "rights_tier": self.rights_tier,
            "attribution_required": self.attribution_required,
            "chapters": self.chapters,
            "subtitle_hints": self.subtitle_hints,
            "heatmap": self.heatmap,
            "description": self.description[:500],
        }


class SourceProvider:
    name: str = "base"
    requires_key: bool = False

    def available(self) -> bool:
        return True

    def search(self, query: str, *, limit: int = 5, media_kind: str = "video", cache_dir: Path | None = DEFAULT_CACHE_DIR) -> list[SourcingCandidate]:
        raise NotImplementedError
