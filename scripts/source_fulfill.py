#!/usr/bin/env python3
"""Hands-free cluster sourcing orchestrator (G2 metadata triage -> G3 fetch/locate/assign -> G4 fallback).

Designed for 100% automated execution (zero mid-pipeline human pauses):
- Queries per cluster (max 2 rounds, bounded budget & wall-clock timeout).
- Enforces global non-overlapping allocation across shots in a cluster (min 10s gap on same source,
  <=40% single-source share when cluster has >=3 shots).
- Logs every gate verdict cleanly to `fulfillment_log.jsonl` with explicit failure taxonomy.
- Applies truth-aware fallback: `exact` tries real historical photo Ken Burns before code/labeled AI;
  `representative` falls back seamlessly to the locked AI continuity group.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import sys
import time
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from providers.archive_org import ArchiveOrgProvider
from providers.base import (
    DEFAULT_CACHE_DIR,
    SourcingCandidate,
    download_image_file,
    fetch_http_range_video_slice,
    is_watermarked_url_or_title,
)
from providers.nasa_dvids import NasaProvider
from providers.pexels import PexelsOptionalProvider
from providers.pixabay import PixabayOptionalProvider
from providers.wikimedia import WikimediaProvider
from providers.ytdlp_editorial import YtdlpEditorialProvider
import query_planner as qp
import segment_locator as sloc
import source_review as srev
import source_triage as triage


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def default_provider_registry() -> dict[str, Any]:
    return {
        "archive_org": ArchiveOrgProvider(),
        "wikimedia": WikimediaProvider(),
        "nasa_dvids": NasaProvider(),
        "ytdlp_editorial": YtdlpEditorialProvider(),
        "pixabay": PixabayOptionalProvider(),
        "pexels": PexelsOptionalProvider(),
    }


def filter_metadata_candidates(
    candidates: list[SourcingCandidate],
    *,
    min_duration_s: float,
    target_aspect: float = 16.0 / 9.0,
    allow_r3: bool = True,
    max_keep: int = 4,
) -> tuple[list[SourcingCandidate], list[dict[str, str]]]:
    """Gate 2 zero-download metadata triage."""
    kept: list[SourcingCandidate] = []
    rejected: list[dict[str, str]] = []
    seen_ids: set[str] = set()

    for c in candidates:
        key = f"{c.provider}:{c.asset_id}"
        if key in seen_ids:
            continue
        seen_ids.add(key)

        if is_watermarked_url_or_title(c.page_url, c.title) or c.rights_tier == "R4":
            rejected.append({"id": key, "reason": "RIGHTS_BLOCKED"})
            continue
        if c.rights_tier == "R3" and not allow_r3:
            rejected.append({"id": key, "reason": "RIGHTS_BLOCKED"})
            continue
        if c.media_kind == "video":
            # Reject known ultra-short clips (duration==0 allowed when provider metadata omits length)
            if c.duration_s > 0 and c.duration_s < min_duration_s:
                rejected.append({"id": key, "reason": "TOO_SHORT"})
                continue
            # Reject extreme orientation mismatch if dimensions known (allow archival 4:3 pillarbox!)
            if c.width > 0 and c.height > 0:
                min_edge = min(c.width, c.height)
                min_req = 480 if c.provider in ("archive_org", "wikimedia") else 720
                if min_edge < min_req:
                    rejected.append({"id": key, "reason": "LOW_RESOLUTION"})
                    continue
                ratio = c.width / c.height
                if target_aspect >= 1.3 and ratio < 0.85:
                    rejected.append({"id": key, "reason": "ORIENTATION_MISMATCH"})
                    continue
                if target_aspect <= 0.75 and ratio > 1.9:
                    rejected.append({"id": key, "reason": "ORIENTATION_MISMATCH"})
                    continue
        kept.append(c)

    # Prefer R1 > R2 > R3, then higher resolution
    tier_rank = {"R0": 0, "R1": 1, "R2": 2, "R3": 3, "R4": 9}
    kept.sort(key=lambda c: (tier_rank.get(c.rights_tier, 5), -min(c.width, 1920)))
    return kept[:max_keep], rejected


def assign_cluster_windows(
    shot_ids: list[str],
    shot_durations: dict[str, float],
    window_pool: list[dict[str, Any]],
    *,
    min_same_source_gap_s: float = 10.0,
) -> dict[str, dict[str, Any]]:
    """Global non-overlapping assignment across shots in a cluster (enforces gap & <=40% single-source cap)."""
    n_shots = len(shot_ids)
    max_per_source = max(1, math.floor(n_shots * 0.40)) if n_shots >= 3 else n_shots
    used_counts: dict[str, int] = {}
    used_intervals: dict[str, list[tuple[float, float]]] = {}
    assignments: dict[str, dict[str, Any]] = {}

    # Sort longest shots first for best placement
    ordered_shots = sorted(shot_ids, key=lambda sid: -shot_durations.get(sid, 0.0))
    ranked_pool = sorted(window_pool, key=lambda w: (-float(w.get("score") or 0.0), w.get("source_key", "")))

    for sid in ordered_shots:
        need = shot_durations.get(sid, 3.0)
        for item in ranked_pool:
            skey = str(item["source_key"])
            if used_counts.get(skey, 0) >= max_per_source:
                continue
            w_in = float(item["in_s"])
            w_out = float(item["out_s"])
            if (w_out - w_in) < need - 0.1:
                continue
            # Check >=10s gap from any previously allocated window on the same source
            conflict = False
            for u_in, u_out in used_intervals.get(skey, []):
                if not (w_out + min_same_source_gap_s <= u_in or w_in >= u_out + min_same_source_gap_s):
                    conflict = True
                    break
            if conflict:
                continue
            assigned_out = round(min(w_out, w_in + need), 3)
            assignments[sid] = {**item, "assigned_in_s": round(w_in, 3), "assigned_out_s": assigned_out}
            used_counts[skey] = used_counts.get(skey, 0) + 1
            used_intervals.setdefault(skey, []).append((w_in, assigned_out))
            break
    return assignments


def fulfill_plan(
    plan: dict[str, Any],
    work_dir: Path,
    *,
    providers: dict[str, Any] | None = None,
    capabilities: dict[str, Any] | None = None,
    cluster_timeout_s: float = 45.0,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Execute G0-G4 end-to-end across a production plan with zero mid-pipeline human pauses."""
    work_dir = Path(work_dir).resolve()
    work_dir.mkdir(parents=True, exist_ok=True)
    log_path = work_dir / "fulfillment_log.jsonl"
    reg = providers if providers is not None else default_provider_registry()

    triaged = triage.triage_and_cluster_plan(plan, capabilities=capabilities)
    updated_plan = triaged["plan"]
    clusters = triaged["clusters"]
    quote = triaged["quote"]
    if dry_run:
        return {"dry_run": True, "quote": quote, "clusters": clusters, "plan": updated_plan}

    allow_r3 = str(updated_plan.get("editorial_policy") or "auto_neutral") != "strict_cleared"
    region = str(updated_plan.get("region") or "cn")
    r3_cap_s = 3.8 if region == "cn" else 5.0
    canvas = updated_plan["canvas"]
    target_aspect = canvas["width"] / canvas["height"]
    fps = int(round(updated_plan["clock"]["fps_num"] / updated_plan["clock"]["fps_den"]))

    shots_by_id = {s["id"]: s for s in updated_plan["shots"]}
    log_rows: list[dict[str, Any]] = []

    def emit(shot_or_cluster: str, gate: str, verdict: str, reason: str, extra: dict[str, Any] | None = None) -> None:
        row = {"ts": _now_iso(), "id": shot_or_cluster, "gate": gate, "verdict": verdict, "reason": reason}
        if extra:
            row.update(extra)
        log_rows.append(row)

    for cl in clusters:
        cid = cl["cluster_id"]
        t0 = time.monotonic()
        qbundle = qp.build_cluster_queries(cl)
        shot_ids = cl["shot_ids"]
        shot_durs = {sid: float(shots_by_id[sid]["fulfillment"]["duration_s"]) for sid in shot_ids}
        max_need = max(shot_durs.values())
        provs = [p for p in cl["providers"] if p in reg and reg[p].available()]

        if not provs:
            emit(cid, "G2", "FAILED", "NO_CHANNEL")
            continue

        # ── G2: Bounded 2-round metadata search ──
        raw_cands: list[SourcingCandidate] = []
        for rname in ("round1", "round2"):
            if time.monotonic() - t0 > cluster_timeout_s * 0.5:
                emit(cid, "G2", "CIRCUIT_BREAK", "BUDGET_EXHAUSTED")
                break
            rmap = qbundle["rounds"][rname]
            for pname in provs[:3]:
                qtext = rmap.get("wikimedia_video" if pname == "wikimedia" else pname) or rmap["archive_org"]
                try:
                    found = reg[pname].search(qtext, limit=4, media_kind="video")
                    raw_cands.extend(found)
                except Exception as exc:
                    emit(cid, "G2", "WARN", "TECHNICAL_FAILURE", {"provider": pname, "error": str(exc)[:120]})
            kept, _rej = filter_metadata_candidates(
                raw_cands, min_duration_s=max_need + 0.5, target_aspect=target_aspect, allow_r3=allow_r3
            )
            if kept:
                break
        else:
            kept, _rej = filter_metadata_candidates(
                raw_cands, min_duration_s=max_need + 0.5, target_aspect=target_aspect, allow_r3=allow_r3
            )

        emit(cid, "G2", "PASS" if kept else "EMPTY", "QUALIFIED" if kept else "NO_MATCH", {"kept": len(kept)})

        # ── G3: Surgical partial fetch + native FFmpeg scan + window pool ──
        window_pool: list[dict[str, Any]] = []
        cdir = work_dir / "sourced" / cid
        cdir.mkdir(parents=True, exist_ok=True)
        kws = [x for x in (cl.get("entity"), cl.get("era"), cl.get("location")) if x]

        for idx, cand in enumerate(kept[:3]):
            if time.monotonic() - t0 > cluster_timeout_s:
                emit(cid, "G3", "CIRCUIT_BREAK", "BUDGET_EXHAUSTED")
                break
            anchor_st, anchor_en, anchor_mode = sloc.choose_anchor_window(cand.to_dict(), keywords=kws, window_len_s=max(20.0, max_need + 10.0))
            slice_mp4 = cdir / f"cand_{idx:02d}_{cand.provider}_{cand.asset_id[:16]}.mp4"
            strip_audio = True  # Neutral default: always strip source audio unless explicit speech_quote
            try:
                if cand.provider == "ytdlp_editorial":
                    reg["ytdlp_editorial"].fetch_section(
                        cand.download_url, slice_mp4, start_s=anchor_st, end_s=anchor_en, strip_audio=strip_audio
                    )
                else:
                    fetch_http_range_video_slice(
                        cand.download_url, slice_mp4, start_s=anchor_st, duration_s=(anchor_en - anchor_st), strip_audio=strip_audio
                    )
                scan = sloc.scan_clip_signals(slice_mp4)
                eff_target = min(max_need, r3_cap_s) if cand.rights_tier == "R3" else max_need
                wins = sloc.select_golden_windows(scan, target_s=eff_target, handle_s=0.3)
                for w in wins:
                    sheet = cdir / f"sheet_{idx:02d}_{int(w['in_s']*10)}.png"
                    try:
                        srev.build_window_contact_sheet(slice_mp4, sheet, in_s=w["in_s"], out_s=w["out_s"])
                    except Exception:
                        sheet = None
                    window_pool.append({
                        "source_key": f"{cand.provider}:{cand.asset_id}",
                        "local_file": str(slice_mp4),
                        "sha256": _sha256(slice_mp4),
                        "contact_sheet": str(sheet) if sheet else None,
                        "anchor_mode": anchor_mode,
                        "anchor_offset_s": anchor_st,
                        "in_s": w["in_s"],
                        "out_s": w["out_s"],
                        "score": w["score"],
                        "candidate": cand.to_dict(),
                    })
            except Exception as exc:
                emit(cid, "G3", "WARN", "TECHNICAL_FAILURE", {"candidate": cand.asset_id, "error": str(exc)[:140]})

        assigned = assign_cluster_windows(shot_ids, shot_durs, window_pool)
        for sid in shot_ids:
            sh = shots_by_id[sid]
            if sid in assigned:
                pick = assigned[sid]
                cand_d = pick["candidate"]
                rtier = cand_d["rights_tier"]
                badge = f"资料画面：{cand_d['creator'] or cand_d['provider']}" if rtier in ("R2", "R3") else ""
                sh["fulfillment"].update({
                    "state": "ADMITTED",
                    "resolved_modality": "sourced_video",
                    "local_file": pick["local_file"],
                    "sha256": pick["sha256"],
                    "source_in_s": pick["assigned_in_s"],
                    "source_out_s": pick["assigned_out_s"],
                    "rights_tier": rtier,
                    "license_id": cand_d["license_id"],
                    "source_page": cand_d["page_url"],
                    "creator": cand_d["creator"],
                    "title": cand_d["title"],
                    "audio_stripped": True,
                    "on_screen_text": badge,
                    "contact_sheet": pick["contact_sheet"],
                })
                emit(sid, "G3", "ADMITTED", "SOURCED_VIDEO", {"provider": cand_d["provider"], "rights_tier": rtier})
            else:
                # ── G4: Truth-aware fallback (real historical photo Ken Burns for exact/representative before AI) ──
                tm = sh["truth_mode"]
                photo_done = False
                if tm in ("exact", "representative") and "wikimedia" in reg and reg["wikimedia"].available():
                    try:
                        pq = qbundle["rounds"]["round1"]["wikimedia_photo"]
                        pcands = reg["wikimedia"].search(pq, limit=2, media_kind="image")
                        if not pcands and "nasa_dvids" in reg:
                            pcands = reg["nasa_dvids"].search(qbundle["rounds"]["round1"]["nasa_dvids"], limit=2, media_kind="image")
                        if pcands:
                            pc = pcands[0]
                            img_file = cdir / f"photo_{sid}_{pc.asset_id[:12]}.jpg"
                            kb_mp4 = cdir / f"kenburns_{sid}.mp4"
                            download_image_file(pc.download_url, img_file)
                            srev.render_photo_ken_burns(
                                img_file, kb_mp4, duration_s=shot_durs[sid] + 0.5,
                                width=canvas["width"], height=canvas["height"], fps=fps,
                            )
                            sh["fulfillment"].update({
                                "state": "ADMITTED",
                                "resolved_modality": "sourced_archival_photo",
                                "local_file": str(kb_mp4),
                                "sha256": _sha256(kb_mp4),
                                "source_in_s": 0.1,
                                "source_out_s": round(0.1 + shot_durs[sid], 3),
                                "rights_tier": pc.rights_tier,
                                "license_id": pc.license_id,
                                "source_page": pc.page_url,
                                "creator": pc.creator,
                                "title": pc.title,
                                "audio_stripped": True,
                                "on_screen_text": f"历史资料图：{pc.creator or pc.provider}",
                            })
                            emit(sid, "G4", "ADMITTED", "FALLBACK_ARCHIVAL_PHOTO", {"provider": pc.provider})
                            photo_done = True
                    except Exception as exc:
                        emit(sid, "G4", "WARN", "PHOTO_FALLBACK_FAILED", {"error": str(exc)[:120]})

                if not photo_done:
                    if tm == "exact":
                        sh["fulfillment"].update({
                            "state": "FALLBACK_CODE",
                            "resolved_modality": "code_motion",
                            "depiction_label": "资料图解",
                            "fallback_reason": "NO_MATCH_EXACT_FORBIDS_PHOTOREAL_AI",
                        })
                        emit(sid, "G4", "FALLBACK", "EXACT_TO_CODE_DIAGRAM")
                    else:
                        sh["fulfillment"].update({
                            "state": "FALLBACK_AI",
                            "resolved_modality": "fallback_ai",
                            "depiction_label": "画面示意",
                            "fallback_reason": "NO_MATCH_FALLBACK_AI",
                        })
                        emit(sid, "G4", "FALLBACK", "REPRESENTATIVE_TO_AI")

    # Mark non-sourced direct lanes cleanly
    for sh in updated_plan["shots"]:
        ff = sh["fulfillment"]
        if "resolved_modality" not in ff:
            if ff["lane"] == "code_motion":
                ff.update({"state": "ROUTED_CODE", "resolved_modality": "code_motion"})
            else:
                ff.update({"state": "ROUTED_AI", "resolved_modality": "direct_ai", "depiction_label": "AI生成"})

    with log_path.open("w", encoding="utf-8") as fh:
        for r in log_rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")

    out_plan_path = work_dir / "fulfilled_plan.json"
    out_plan_path.write_text(json.dumps(updated_plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {
        "ok": True,
        "plan": updated_plan,
        "fulfilled_plan_path": str(out_plan_path),
        "log_path": str(log_path),
        "quote": quote,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("plan", type=Path)
    ap.add_argument("--work-dir", required=True, type=Path)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--timeout", type=float, default=45.0)
    args = ap.parse_args(argv)
    plan = json.loads(args.plan.read_text(encoding="utf-8"))
    res = fulfill_plan(plan, args.work_dir, cluster_timeout_s=args.timeout, dry_run=args.dry_run)
    print(json.dumps({"ok": res.get("ok", True), "quote": res["quote"], "fulfilled_plan": res.get("fulfilled_plan_path")}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
