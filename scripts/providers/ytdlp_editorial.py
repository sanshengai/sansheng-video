"""Zero-key yt-dlp editorial/news/documentary discovery & bounded section fetcher.

Post-audit v2 upgrades:
- Real 24h search JSON caching via `cache_dir`.
- Dual-lane YouTube (`ytsearch`) AND Bilibili (`bilisearch`) discovery for Chinese queries.
- Optional `.env` `YTDLP_COOKIES_FROM_BROWSER` & `YTDLP_PROXY` support.
- Real deep anchor inspection (`inspect_anchors`) with optional VTT subtitle timestamp parsing
  so `segment_locator.py` actually receives chapters, heatmaps, and `subtitle_hints`!
- Physical mute guarantee: when `strip_audio=True`, verifies via `ffprobe` and strips fallback
  combined streams with FFmpeg `-c:v copy -an` so `audio_stripped` is NEVER a lie.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
from typing import Any

from .base import (
    DEFAULT_CACHE_DIR,
    SourcingCandidate,
    SourceProvider,
    is_watermarked_url_or_title,
    probe_has_audio,
    read_env_var,
)

_VTT_TS_RE = re.compile(r"(\d{2}):(\d{2}):(\d{2})\.(\d{3})\s+-->\s+(\d{2}):(\d{2}):(\d{2})\.(\d{3})")


def _extra_ytdlp_flags() -> list[str]:
    flags: list[str] = []
    cookies = read_env_var("YTDLP_COOKIES_FROM_BROWSER")
    if cookies:
        flags.extend(["--cookies-from-browser", cookies])
    proxy = read_env_var("YTDLP_PROXY")
    if proxy:
        flags.extend(["--proxy", proxy])
    return flags


def _parse_vtt_hints(vtt_text: str, *, max_hints: int = 200) -> list[dict[str, Any]]:
    hints: list[dict[str, Any]] = []
    lines = vtt_text.splitlines()
    i = 0
    while i < len(lines) and len(hints) < max_hints:
        m = _VTT_TS_RE.search(lines[i])
        if m:
            st = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + int(m.group(3)) + int(m.group(4)) / 1000.0
            i += 1
            txt_parts = []
            while i < len(lines) and lines[i].strip():
                clean = re.sub(r"<[^>]+>", "", lines[i]).strip()
                if clean:
                    txt_parts.append(clean)
                i += 1
            txt = " ".join(txt_parts).strip()
            if txt:
                hints.append({"start_s": round(st, 2), "text": txt[:160]})
        else:
            i += 1
    return hints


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
        search_expr = f"{source_prefix}{n}:{query.strip()}"

        data: dict[str, Any] | None = None
        cpath: Path | None = None
        if cache_dir is not None:
            ck = hashlib.sha256(f"ytdlp:{search_expr}".encode("utf-8")).hexdigest()
            cpath = Path(cache_dir) / f"ytdlp_{ck}.json"
            if cpath.is_file() and (time.time() - cpath.stat().st_mtime) < 86400:
                try:
                    data = json.loads(cpath.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    data = None

        if data is None:
            cmd = [
                "yt-dlp", *_extra_ytdlp_flags(),
                "--dump-single-json", "--flat-playlist", "--no-warnings",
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
            if cpath is not None:
                cpath.parent.mkdir(parents=True, exist_ok=True)
                cpath.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

        entries = data.get("entries") or ([data] if data.get("id") else [])
        out: list[SourcingCandidate] = []
        for e in entries[:limit]:
            if not isinstance(e, dict):
                continue
            vid = str(e.get("id") or "").strip()
            url = str(e.get("webpage_url") or e.get("url") or "").strip()
            if url and not url.startswith("http"):
                if source_prefix == "bilisearch":
                    url = f"https://www.bilibili.com/video/{vid}"
                else:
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

    def inspect_anchors(
        self,
        url: str,
        *,
        timeout: int = 25,
        fetch_subtitles: bool = True,
        cache_dir: Path | None = DEFAULT_CACHE_DIR,
    ) -> dict[str, Any]:
        """Fetch full metadata (chapters, heatmap, duration, real VTT subtitle_hints) with zero video download."""
        if not self.available():
            raise RuntimeError("yt-dlp not installed")
        cpath: Path | None = None
        if cache_dir is not None:
            ck = hashlib.sha256(f"ytdlp_anchor:{url}".encode("utf-8")).hexdigest()
            cpath = Path(cache_dir) / f"ytdlp_anchor_{ck}.json"
            if cpath.is_file() and (time.time() - cpath.stat().st_mtime) < 86400:
                try:
                    return json.loads(cpath.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    pass

        cmd = ["yt-dlp", *_extra_ytdlp_flags(), "--dump-single-json", "--skip-download", "--no-playlist", "--no-warnings", url]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        if proc.returncode != 0 or not proc.stdout.strip():
            raise RuntimeError(f"yt-dlp inspect failed: {proc.stderr[-300:]}")
        info = json.loads(proc.stdout)

        sub_hints: list[dict[str, Any]] = []
        if fetch_subtitles and (info.get("subtitles") or info.get("automatic_captions")):
            try:
                with tempfile.TemporaryDirectory() as tmpd:
                    scmd = [
                        "yt-dlp", *_extra_ytdlp_flags(),
                        "--skip-download", "--no-playlist", "--no-warnings",
                        "--write-sub", "--write-auto-sub",
                        "--sub-langs", "zh.*,zh,en.*,en",
                        "--sub-format", "vtt",
                        "-o", str(Path(tmpd) / "sub.%(ext)s"),
                        url,
                    ]
                    subprocess.run(scmd, capture_output=True, text=True, timeout=min(15, timeout))
                    vtts = sorted(Path(tmpd).glob("*.vtt"))
                    if vtts:
                        sub_hints = _parse_vtt_hints(vtts[0].read_text(encoding="utf-8", errors="ignore"))
            except Exception:
                sub_hints = []

        result = {
            "id": info.get("id"),
            "title": info.get("title"),
            "duration_s": float(info.get("duration") or 0.0),
            "width": int(info.get("width") or 0),
            "height": int(info.get("height") or 0),
            "uploader": info.get("channel") or info.get("uploader") or "",
            "license": info.get("license") or "",
            "chapters": info.get("chapters") or [],
            "heatmap": info.get("heatmap") or [],
            "subtitle_hints": sub_hints,
            "subtitles_langs": sorted((info.get("subtitles") or {}).keys()),
            "auto_caption_langs": sorted((info.get("automatic_captions") or {}).keys()),
        }
        if cpath is not None:
            cpath.parent.mkdir(parents=True, exist_ok=True)
            cpath.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
        return result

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
        """Download ONLY `[start_s, end_s]` bounded section via yt-dlp --download-sections.

        When `strip_audio=True`, physically enforces & ffprobe-verifies 0 audio streams!
        """
        if not self.available():
            raise RuntimeError("yt-dlp not installed")
        if end_s <= start_s:
            raise ValueError("end_s must be > start_s")
        out_path = Path(out_path).resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        fmt = f"bv[height<={max_height}][ext=mp4]/b[height<={max_height}][ext=mp4]/b[height<={max_height}]" if strip_audio else f"bv[height<={max_height}]+ba/b[height<={max_height}]"
        cmd = [
            "yt-dlp", *_extra_ytdlp_flags(),
            "--no-playlist", "--no-warnings",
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

        # Physical mute enforcement: fallback `b` combined streams may carry audio -> strip via FFmpeg!
        if strip_audio and probe_has_audio(out_path):
            tmp_muted = out_path.with_suffix(".muted.mp4")
            mproc = subprocess.run(
                ["ffmpeg", "-y", "-v", "error", "-i", str(out_path), "-c:v", "copy", "-an", "-movflags", "+faststart", str(tmp_muted)],
                capture_output=True, text=True, timeout=30,
            )
            if mproc.returncode != 0 or not tmp_muted.is_file() or probe_has_audio(tmp_muted):
                raise RuntimeError("Failed to physically strip audio stream from downloaded section")
            tmp_muted.replace(out_path)
        return out_path
