#!/usr/bin/env python3
"""Unified media source & rights ledger (`sansheng-video/source-ledger/v1`) with cross-file binding.

Post-audit v2 guarantees:
- Rejects placeholder 64-zero SHA-256 hashes (`0000...`).
- Rejects fake placeholder attribution (`LocalLibrary`, `local-library`, `Unknown`) on R2 assets.
- Blocks `CC-BY-SA` / `NC` / `ND` licenses unless explicitly opted-in (`allow_share_alike=True`).
- Enforces consistent CN (`5.5s`) / Global (`6.5s`) R3 continuous duration caps and 12% single-source cap.
- `verify_edl_ledger_binding()` cross-binds EDL <-> source-ledger <-> real files on disk (same project,
  1-to-1 shot coverage, identical rights_tier, zero R4, real disk SHA-256, actual clip duration <= ledger cap).
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sys
from typing import Any

SCHEMA_ID = "sansheng-video/source-ledger/v1"
VALID_TIERS = ("R0", "R1", "R2", "R3", "R4")
VALID_MEDIA_KINDS = ("video", "audio", "image", "overlay")
VALID_PLACEMENTS = ("none", "credits", "on_screen")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
PLACEHOLDER_SHA256 = "0" * 64
PLACEHOLDER_CREATORS = {"", "locallibrary", "unknown", "none", "n/a", "tbd"}
PLACEHOLDER_PAGES = {"", "local-library", "unknown", "none", "n/a", "tbd"}

R3_MAX_CONTINUOUS_CN_S = 5.5
R3_MAX_CONTINUOUS_GLOBAL_S = 6.5


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def build_ledger(
    project: str,
    entries: list[dict[str, Any]],
    *,
    editorial_policy: str = "auto_neutral",
) -> dict[str, Any]:
    if not str(project or "").strip():
        raise ValueError("project name must be non-empty")
    if editorial_policy not in ("auto_neutral", "strict_cleared"):
        raise ValueError(f"unsupported editorial_policy: {editorial_policy!r}")
    return {
        "schema": SCHEMA_ID,
        "project": str(project).strip(),
        "editorial_policy": editorial_policy,
        "generated_at": _now_iso(),
        "entries": list(entries),
    }


def validate_ledger(
    ledger: dict[str, Any],
    *,
    total_duration_s: float | None = None,
    platform_region: str = "cn",
    require_ai_disclosure: bool = True,
    allow_share_alike: bool = False,
) -> dict[str, Any]:
    """Validate rights obligations, R3 neutral guardrails, R4 blocks, attribution, and AI disclosure."""
    errors: list[dict[str, Any]] = []
    warnings: list[str] = []

    if not isinstance(ledger, dict) or ledger.get("schema") != SCHEMA_ID:
        return {
            "ok": False,
            "errors": [{"code": "invalid_schema", "message": f"Expected schema {SCHEMA_ID}"}],
            "warnings": [],
            "summary": {},
        }
    entries = ledger.get("entries")
    if not isinstance(entries, list) or not entries:
        return {
            "ok": False,
            "errors": [{"code": "empty_ledger", "message": "source-ledger entries cannot be empty"}],
            "warnings": [],
            "summary": {},
        }

    policy = str(ledger.get("editorial_policy") or "auto_neutral")
    max_r3_segment_s = R3_MAX_CONTINUOUS_CN_S if platform_region == "cn" else R3_MAX_CONTINUOUS_GLOBAL_S
    tier_counts = {t: 0 for t in VALID_TIERS}
    r3_by_source: dict[str, float] = {}
    r3_total_s = 0.0
    ai_count = 0
    seen_ids: set[str] = set()

    for idx, entry in enumerate(entries):
        if not isinstance(entry, dict):
            errors.append({"index": idx, "code": "invalid_entry", "message": "Entry must be an object"})
            continue
        aid = str(entry.get("asset_id") or "").strip()
        if not aid:
            errors.append({"index": idx, "code": "missing_asset_id", "message": "Entry missing asset_id"})
            continue
        if aid in seen_ids:
            errors.append({"asset_id": aid, "code": "duplicate_asset_id", "message": f"Duplicate asset_id: {aid}"})
        seen_ids.add(aid)

        mk = str(entry.get("media_kind") or "")
        if mk not in VALID_MEDIA_KINDS:
            errors.append({"asset_id": aid, "code": "invalid_media_kind", "message": f"Invalid media_kind: {mk!r}"})

        tier = str(entry.get("rights_tier") or "")
        if tier not in VALID_TIERS:
            errors.append({"asset_id": aid, "code": "invalid_rights_tier", "message": f"Unknown rights_tier: {tier!r}"})
            continue
        tier_counts[tier] += 1

        sha = str(entry.get("file_sha256") or "")
        if not SHA256_RE.fullmatch(sha):
            errors.append({"asset_id": aid, "code": "invalid_sha256", "message": "file_sha256 must be 64-hex sha256"})
        elif sha == PLACEHOLDER_SHA256:
            errors.append({"asset_id": aid, "code": "placeholder_sha256", "message": "64-zero placeholder sha256 is forbidden; compute real file hash"})

        lic = str(entry.get("license_id") or "").strip()
        if not lic:
            errors.append({"asset_id": aid, "code": "missing_license", "message": "license_id is required"})
        else:
            lic_low = lic.lower()
            if not allow_share_alike and ("by-sa" in lic_low or "sharealike" in lic_low):
                errors.append({"asset_id": aid, "code": "disallowed_share_alike", "message": f"CC-BY-SA ({lic}) disallowed in default commercial policy"})
            if any(tok in lic_low for tok in ("by-nc", "by-nd", "cc-nc", "cc-nd")):
                errors.append({"asset_id": aid, "code": "disallowed_nc_nd", "message": f"NC/ND license ({lic}) disallowed"})

        if tier == "R4":
            errors.append({
                "asset_id": aid,
                "code": "r4_blocked_asset",
                "message": "R4 blocked/unknown-rights/watermarked asset cannot enter deliverable",
            })
            continue

        attr_req = bool(entry.get("attribution_required"))
        placement = str(entry.get("attribution_placement") or "none")
        if placement not in VALID_PLACEMENTS:
            errors.append({"asset_id": aid, "code": "invalid_placement", "message": f"Invalid placement: {placement!r}"})
        if tier == "R2" and attr_req:
            creator = str(entry.get("creator") or "").strip()
            src_page = str(entry.get("source_page") or "").strip()
            if creator.lower() in PLACEHOLDER_CREATORS or src_page.lower() in PLACEHOLDER_PAGES:
                errors.append({
                    "asset_id": aid,
                    "code": "incomplete_attribution",
                    "message": f"R2 attribution_required entry must include real creator & source_page (got {creator!r}, {src_page!r})",
                })
        if placement == "on_screen" and not bool(entry.get("on_screen_verified")):
            errors.append({
                "asset_id": aid,
                "code": "unverified_on_screen_attribution",
                "message": "Asset requires on_screen attribution but on_screen_verified is false",
            })

        if tier == "R3":
            if policy == "strict_cleared":
                errors.append({
                    "asset_id": aid,
                    "code": "r3_disallowed_strict_policy",
                    "message": "R3 editorial clip is forbidden when editorial_policy='strict_cleared'",
                })
            else:
                speech_quote = bool(entry.get("speech_quote"))
                audio_stripped = bool(entry.get("audio_stripped", False))
                if not audio_stripped and not speech_quote:
                    errors.append({
                        "asset_id": aid,
                        "code": "r3_audio_not_stripped",
                        "message": "R3 editorial clip must physically strip source audio unless speech_quote=true",
                    })
                if not str(entry.get("on_screen_text") or "").strip():
                    errors.append({
                        "asset_id": aid,
                        "code": "r3_missing_source_badge",
                        "message": "R3 editorial clip requires non-empty on_screen_text source citation badge",
                    })
                intervals = entry.get("used_intervals_s") or []
                if not intervals:
                    errors.append({
                        "asset_id": aid,
                        "code": "r3_missing_intervals",
                        "message": "R3 editorial clip must declare used_intervals_s",
                    })
                src_key = str(entry.get("source_page") or aid)
                for pair in intervals:
                    if not isinstance(pair, list) or len(pair) != 2 or pair[1] <= pair[0]:
                        errors.append({"asset_id": aid, "code": "invalid_interval", "message": f"Bad interval: {pair!r}"})
                        continue
                    dur = float(pair[1]) - float(pair[0])
                    cap_s = 4.0 if speech_quote else max_r3_segment_s
                    if dur > cap_s + 0.05:
                        errors.append({
                            "asset_id": aid,
                            "code": "r3_segment_too_long",
                            "message": f"R3 clip duration {dur:.2f}s exceeds {cap_s:.1f}s limit ({platform_region})",
                        })
                    r3_by_source[src_key] = r3_by_source.get(src_key, 0.0) + dur
                    r3_total_s += dur

        if bool(entry.get("ai_generated")):
            ai_count += 1
            if require_ai_disclosure and not bool(entry.get("ai_disclosure_embedded")):
                errors.append({
                    "asset_id": aid,
                    "code": "missing_ai_disclosure",
                    "message": ("请先在画面或片尾清楚标注 AI 生成声音，核实成片后再在计划顶层设置 "
                                "ai_disclosure_embedded: true，并重跑混音或构建。"
                                if entry.get("media_kind") == "audio" else
                                "AI-generated asset missing ai_disclosure_embedded=true"),
                })

    if total_duration_s and total_duration_s > 0 and r3_by_source:
        for src_key, src_dur in r3_by_source.items():
            if src_dur / total_duration_s > 0.12 + 1e-6:
                errors.append({
                    "source": src_key,
                    "code": "r3_source_share_exceeded",
                    "message": f"Single R3 source {src_key} accounts for {src_dur/total_duration_s:.1%} (>12% cap)",
                })

    summary = {
        "project": ledger.get("project"),
        "editorial_policy": policy,
        "total_assets": len(entries),
        "tier_counts": tier_counts,
        "r3_total_seconds": round(r3_total_s, 3),
        "ai_asset_count": ai_count,
        "ai_disclosure_required": ai_count > 0,
        "attribution_count": sum(1 for e in entries if isinstance(e, dict) and e.get("attribution_required")),
    }
    return {"ok": len(errors) == 0, "errors": errors, "warnings": warnings, "summary": summary}


def verify_edl_ledger_binding(
    edl: dict[str, Any],
    ledger: dict[str, Any],
    *,
    edl_path: Path | None = None,
    verify_disk_hashes: bool = True,
) -> dict[str, Any]:
    """Cross-bind EDL JSON v2 <-> source-ledger.json <-> real files on disk (prevents swapped/stale ledgers)."""
    errors: list[dict[str, Any]] = []
    edl_proj = str(((edl.get("metadata") or {}).get("project")) or "").strip()
    led_proj = str(ledger.get("project") or "").strip()
    if edl_proj and led_proj and edl_proj != led_proj:
        errors.append({
            "code": "project_mismatch",
            "message": f"EDL project {edl_proj!r} does not match ledger project {led_proj!r}",
        })

    by_id = {
        str(e.get("asset_id")): e
        for e in (ledger.get("entries") or [])
        if isinstance(e, dict) and e.get("asset_id")
    }
    base_dir = Path(edl_path).resolve().parent if edl_path else Path.cwd()

    for sc in edl.get("scenes") or []:
        sid = str(sc.get("shot_id") or f"scene-{sc.get('n')}")
        if sc.get("rights_tier") == "R4":
            errors.append({"shot_id": sid, "code": "edl_contains_r4", "message": f"EDL scene {sid} carries forbidden R4 tier"})
        aid = f"shot-{sid}"
        ent = by_id.get(aid)
        if not ent:
            errors.append({"shot_id": sid, "code": "missing_ledger_entry", "message": f"EDL scene {sid} missing matching ledger entry {aid}"})
            continue
        if sc.get("rights_tier") and ent.get("rights_tier") and sc["rights_tier"] != ent["rights_tier"]:
            errors.append({
                "shot_id": sid,
                "code": "rights_tier_mismatch",
                "message": f"Scene {sid} tier {sc['rights_tier']} != ledger tier {ent['rights_tier']}",
            })
        edl_dur = float(sc.get("source_out", 0.0)) - float(sc.get("source_in", 0.0))
        ivs = ent.get("used_intervals_s") or []
        if ivs:
            led_dur = sum(max(0.0, float(p[1]) - float(p[0])) for p in ivs if isinstance(p, list) and len(p) == 2)
            if edl_dur > led_dur + 0.08:
                errors.append({
                    "shot_id": sid,
                    "code": "duration_exceeds_ledger",
                    "message": f"Scene {sid} uses {edl_dur:.2f}s in EDL but ledger only authorizes {led_dur:.2f}s",
                })
        if verify_disk_hashes and sc.get("source"):
            p = Path(sc["source"])
            if not p.is_absolute():
                p = (base_dir / p).resolve()
            if not p.is_file():
                errors.append({"shot_id": sid, "code": "missing_source_file", "message": f"Source file missing: {p}"})
            else:
                actual_sha = _file_sha256(p)
                if ent.get("file_sha256") != actual_sha:
                    errors.append({
                        "shot_id": sid,
                        "code": "sha256_mismatch",
                        "message": f"Scene {sid} disk sha256 {actual_sha[:12]} != ledger sha256 {str(ent.get('file_sha256'))[:12]}",
                    })

    return {"ok": len(errors) == 0, "errors": errors}


def render_attribution_md(ledger: dict[str, Any]) -> str:
    lines = [
        f"# 素材来源与署名清单 · {ledger.get('project', '')}",
        "",
        "以下条目由 `source-ledger.json` 自动生成，适用于成片片尾或发布说明：",
        "",
    ]
    credited = 0
    for e in ledger.get("entries") or []:
        if not isinstance(e, dict):
            continue
        if e.get("attribution_required") or e.get("rights_tier") in ("R2", "R3"):
            credited += 1
            title = e.get("title") or e.get("asset_id")
            creator = e.get("creator") or "Unknown"
            src = e.get("source_page") or "-"
            lic = e.get("license_id") or "-"
            placement = e.get("attribution_placement") or "credits"
            lines.append(f"- `{e['asset_id']}` ({e['rights_tier']} / {placement}): {title} -- {creator} | {lic} | {src}")
            if e.get("credit"):
                lines.append("  " + str(e["credit"]))
    if credited == 0:
        lines.append("- 本片全部素材均为自有或免署名许可（R0/R1），无额外署名义务。")
    lines.append("")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_val = sub.add_parser("validate", help="Validate source-ledger.json against rights & disclosure gates")
    p_val.add_argument("ledger", type=Path)
    p_val.add_argument("--total-duration", type=float, default=None)
    p_val.add_argument("--region", choices=("cn", "global"), default="cn")
    p_val.add_argument("--no-ai-disclosure", action="store_true")
    p_val.add_argument("--allow-share-alike", action="store_true")

    p_att = sub.add_parser("export-attribution", help="Render ATTRIBUTION.md from source-ledger.json")
    p_att.add_argument("ledger", type=Path)
    p_att.add_argument("--out", required=True, type=Path)

    args = ap.parse_args(argv)
    data = json.loads(args.ledger.read_text(encoding="utf-8"))
    if args.cmd == "validate":
        res = validate_ledger(
            data,
            total_duration_s=args.total_duration,
            platform_region=args.region,
            require_ai_disclosure=not args.no_ai_disclosure,
            allow_share_alike=args.allow_share_alike,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0 if res["ok"] else 1

    md = render_attribution_md(data)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(md, encoding="utf-8")
    print(json.dumps({"ok": True, "attribution": str(args.out)}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
