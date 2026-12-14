#!/usr/bin/env python3
"""Cluster sourcing orchestrator with REAL visual review gating, bilingual queries & honest states.

Post-audit v2 guarantees (ZERO fake admissions!):
- Semantic relevance + anti-spam filtering BEFORE resolution ranking.
- Passes real `orientation` (`landscape`/`portrait`) to Pixabay & Pexels; uses dedicated `pixabay`
  query slot and `bilisearch` dual-lane for Chinese editorial queries.
- Inspects real `yt-dlp` anchors (chapters / heatmap / VTT subtitles) on shortlisted candidates.
- Honors `speech_quote=True` (<=4.0s) vs physical FFmpeg mute verification (`audio_stripped_verified`).
- Assigns cluster windows in TIMELINE order (never triggering `validate_edl` source-rewind errors!)
  and aligns CN R3 cap (`5.5s` / global `6.5s`) so normal 4-5s shots never deadlock.
- Mandatory visual review gate:
  - When `verdicts` or `review_fn` is provided, EVERY candidate window is gated by
    `source_review.evaluate_visual_verdict()` (missing contact sheet or failed double-evidence = REJECTED!).
  - When NO verdicts are supplied yet, sourced clips stay in explicit `PENDING_VISUAL_REVIEW`
    (NEVER falsely `ADMITTED`!) and emit `sourcing_montage.png` + `review_packet.json` for
    1-shot multimodal review or yellow-zone exception confirmation (`exception_review_sheet.png`).
- Honest state summary (`ready_for_build` is True ONLY when EVERY shot is `ADMITTED` with a real file!).
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import re
import sys
import time
from typing import Any, Callable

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
    probe_has_audio,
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

R3_MAX_CONTINUOUS_CN_S = 5.5
R3_MAX_CONTINUOUS_GLOBAL_S = 6.5
PHOTO_ELIGIBLE_CATEGORIES = (
    "historical_archive", "space_science", "public_figure_speech", "real_landmark_city", "news_event",
)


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


def _relevance_score(cand: SourcingCandidate, keywords: list[str]) -> float:
    if not keywords:
        return 0.5
    blob = f"{cand.title} {cand.description} {cand.creator} {cand.year}".lower()
    toks = [k.strip().lower() for k in keywords if len(k.strip()) >= 2]
    if not toks:
        return 0.5
    hits = sum(1 for t in toks if t in blob)
    return round(hits / len(toks), 3)


def filter_metadata_candidates(
    candidates: list[SourcingCandidate],
    *,
    min_duration_s: float,
    target_aspect: float = 16.0 / 9.0,
    allow_r3: bool = True,
    max_keep: int = 4,
    keywords: list[str] | None = None,
    anti_spam_keywords: list[str] | None = None,
) -> tuple[list[SourcingCandidate], list[dict[str, str]]]:
    """Gate 2 zero-download metadata triage with anti-spam & semantic relevance ranking."""
    kept: list[tuple[float, SourcingCandidate]] = []
    rejected: list[dict[str, str]] = []
    seen_ids: set[str] = set()
    spam_list = [s.lower() for s in (anti_spam_keywords or qp.ANTI_SPAM_KEYWORDS)]

    for c in candidates:
        key = f"{c.provider}:{c.asset_id}"
        if key in seen_ids:
            continue
        seen_ids.add(key)

        if is_watermarked_url_or_title(c.page_url, c.title) or c.rights_tier == "R4":
            rejected.append({"id": key, "reason": "RIGHTS_BLOCKED"})
            continue
        title_low = f"{c.title} {c.description}".lower()
        if any(sp in title_low for sp in spam_list):
            rejected.append({"id": key, "reason": "SPAM_COMPILATION_BLOCKED"})
            continue
        if c.rights_tier == "R3" and not allow_r3:
            rejected.append({"id": key, "reason": "RIGHTS_BLOCKED"})
            continue
        if c.media_kind == "video":
            if c.duration_s > 0 and c.duration_s < min_duration_s:
                rejected.append({"id": key, "reason": "TOO_SHORT"})
                continue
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
        rel = _relevance_score(c, keywords or [])
        kept.append((rel, c))

    tier_rank = {"R0": 0, "R1": 1, "R2": 2, "R3": 3, "R4": 9}
    # Semantic relevance FIRST, then rights safety, then resolution!
    kept.sort(key=lambda pair: (-pair[0], tier_rank.get(pair[1].rights_tier, 5), -min(pair[1].width, 1920)))
    return [c for _, c in kept[:max_keep]], rejected


def assign_cluster_windows(
    shot_ids: list[str],
    shot_durations: dict[str, float],
    window_pool: list[dict[str, Any]],
    *,
    min_same_source_gap_s: float = 10.0,
    r3_cap_s: float = R3_MAX_CONTINUOUS_CN_S,
) -> dict[str, dict[str, Any]]:
    """Timeline-ordered non-overlapping assignment across shots in a cluster.

    Assigns shots in chronological `shot_ids` order AND advances monotonically on any shared
    source clip (preventing `validate_edl` source-rewind errors!) while enforcing gap & <=40% cap.
    """
    n_shots = len(shot_ids)
    max_per_source = max(1, math.floor(n_shots * 0.40)) if n_shots >= 3 else n_shots
    used_counts: dict[str, int] = {}
    last_out_by_source: dict[str, float] = {}
    assignments: dict[str, dict[str, Any]] = {}

    ranked_pool = sorted(
        window_pool,
        key=lambda w: (-float(w.get("score") or 0.0), float(w.get("in_s") or 0.0), str(w.get("source_key", ""))),
    )

    for sid in shot_ids:
        need = float(shot_durations.get(sid, 3.0))
        for item in ranked_pool:
            skey = str(item["source_key"])
            if used_counts.get(skey, 0) >= max_per_source:
                continue
            cand_d = item.get("candidate") or {}
            if cand_d.get("rights_tier") == "R3" and need > r3_cap_s + 0.05:
                # Never assign an R3 clip to a shot longer than the R3 legal cap!
                continue
            w_in = float(item["in_s"])
            w_out = float(item["out_s"])
            if (w_out - w_in) < need - 0.1:
                continue
            # Monotonic forward ordering + >=min_same_source_gap_s on any shared source
            prev_out = last_out_by_source.get(skey)
            if prev_out is not None and w_in < prev_out + min_same_source_gap_s:
                continue
            assigned_out = round(min(w_out, w_in + need), 3)
            assignments[sid] = {**item, "assigned_in_s": round(w_in, 3), "assigned_out_s": assigned_out}
            used_counts[skey] = used_counts.get(skey, 0) + 1
            last_out_by_source[skey] = assigned_out
            break
    return assignments


def _lookup_verdict(
    verdicts: dict[str, dict[str, Any]] | None,
    *,
    shot_id: str,
    source_key: str,
    in_s: float | None = None,
) -> dict[str, Any] | None:
    if not verdicts:
        return None
    if in_s is not None:
        wk = f"{shot_id}:{source_key}:{round(in_s, 1)}"
        if wk in verdicts:
            return verdicts[wk]
        sk = f"{source_key}:{round(in_s, 1)}"
        if sk in verdicts:
            return verdicts[sk]
    if f"{shot_id}:{source_key}" in verdicts:
        return verdicts[f"{shot_id}:{source_key}"]
    if shot_id in verdicts:
        return verdicts[shot_id]
    if source_key in verdicts:
        return verdicts[source_key]
    return None


def _call_provider_search(
    prov: Any,
    pname: str,
    query: str,
    *,
    limit: int,
    media_kind: str,
    orientation: str,
    allow_share_alike: bool,
    source_prefix: str = "ytsearch",
) -> list[SourcingCandidate]:
    if pname in ("pixabay", "pexels"):
        return prov.search(query, limit=limit, media_kind=media_kind, orientation=orientation)
    if pname == "wikimedia":
        return prov.search(query, limit=limit, media_kind=media_kind, allow_share_alike=allow_share_alike)
    if pname == "ytdlp_editorial":
        return prov.search(query, limit=limit, media_kind=media_kind, source_prefix=source_prefix)
    return prov.search(query, limit=limit, media_kind=media_kind)


def fulfill_plan(
    plan: dict[str, Any],
    work_dir: Path,
    *,
    providers: dict[str, Any] | None = None,
    capabilities: dict[str, Any] | None = None,
    cluster_timeout_s: float = 45.0,
    dry_run: bool = False,
    verdicts: dict[str, dict[str, Any]] | None = None,
    review_fn: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Execute G0-G4 with honest states, mandatory VLM review gate, and zero stale rerun leakage."""
    work_dir = Path(work_dir).resolve()
    work_dir.mkdir(parents=True, exist_ok=True)
    log_path = work_dir / "fulfillment_log.jsonl"
    reg = providers if providers is not None else default_provider_registry()

    triaged = triage.triage_and_cluster_plan(plan, capabilities=capabilities)
    updated_plan = triaged["plan"]
    clusters = triaged["clusters"]
    quote = triaged["quote"]
    if dry_run:
        return {"ok": True, "ready_for_build": False, "dry_run": True, "quote": quote, "clusters": clusters, "plan": updated_plan}

    auto = updated_plan.get("automation") if isinstance(updated_plan.get("automation"), dict) else {}
    allow_r3 = str(updated_plan.get("editorial_policy") or "auto_neutral") != "strict_cleared"
    allow_sa = bool(auto.get("allow_share_alike", False))
    allow_photo = bool(auto.get("allow_archival_photo", True))
    review_mode = str(auto.get("review_mode") or "exceptions_only")
    region = str(updated_plan.get("region") or "cn")
    r3_cap_s = R3_MAX_CONTINUOUS_CN_S if region == "cn" else R3_MAX_CONTINUOUS_GLOBAL_S
    canvas = updated_plan["canvas"]
    target_aspect = canvas["width"] / canvas["height"]
    orientation = "portrait" if canvas["height"] > canvas["width"] else "landscape"
    fps = int(round(updated_plan["clock"]["fps_num"] / updated_plan["clock"]["fps_den"]))
    has_reviewer = (verdicts is not None) or (review_fn is not None)

    shots_by_id = {s["id"]: s for s in updated_plan["shots"]}
    log_path.write_text("", encoding="utf-8")

    def emit(shot_or_cluster: str, gate: str, verdict_lbl: str, reason: str, extra: dict[str, Any] | None = None) -> None:
        row = {"ts": _now_iso(), "id": shot_or_cluster, "gate": gate, "verdict": verdict_lbl, "reason": reason}
        if extra:
            row.update(extra)
        with log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")

    review_items: list[dict[str, Any]] = []
    exception_items: list[dict[str, Any]] = []

    for cl in clusters:
        cid = cl["cluster_id"]
        t0 = time.monotonic()
        qbundle = qp.build_cluster_queries(cl)
        shot_ids = cl["shot_ids"]
        shot_durs = {sid: float(shots_by_id[sid]["fulfillment"]["duration_s"]) for sid in shot_ids}
        min_need = min(shot_durs.values())
        max_need = max(shot_durs.values())
        provs = [p for p in cl["providers"] if p in reg and reg[p].available()]
        kws = [x for x in (cl.get("entity"), cl.get("action"), cl.get("era"), cl.get("location")) if x]
        photo_first_cluster = cl.get("lane") == "archival_photo_first"

        if not provs:
            emit(cid, "G2", "FAILED", "NO_CHANNEL")

        kept: list[SourcingCandidate] = []
        if provs and not photo_first_cluster:
            # ── G2: Bounded 2-round metadata search with early stop once >=3 qualified hits exist ──
            raw_cands: list[SourcingCandidate] = []
            for rname in ("round1", "round2"):
                if time.monotonic() - t0 > cluster_timeout_s * 0.5:
                    emit(cid, "G2", "CIRCUIT_BREAK", "BUDGET_EXHAUSTED")
                    break
                rmap = qbundle["rounds"][rname]
                for pname in provs:
                    qkey = "wikimedia_video" if pname == "wikimedia" else pname
                    qtext = str(rmap.get(qkey) or "").strip()
                    if not qtext:
                        continue
                    try:
                        found = _call_provider_search(
                            reg[pname], pname, qtext, limit=4, media_kind="video",
                            orientation=orientation, allow_share_alike=allow_sa,
                        )
                        raw_cands.extend(found)
                        # Dual-lane Bilibili search for CJK editorial queries
                        if pname == "ytdlp_editorial" and qbundle.get("has_cjk") and rmap.get("ytdlp_bilibili"):
                            bfound = _call_provider_search(
                                reg[pname], pname, rmap["ytdlp_bilibili"], limit=3, media_kind="video",
                                orientation=orientation, allow_share_alike=allow_sa, source_prefix="bilisearch",
                            )
                            raw_cands.extend(bfound)
                    except Exception as exc:
                        emit(cid, "G2", "WARN", "TECHNICAL_FAILURE", {"provider": pname, "error": str(exc)[:120]})

                    kept, _rej = filter_metadata_candidates(
                        raw_cands, min_duration_s=min_need + 0.3, target_aspect=target_aspect,
                        allow_r3=allow_r3, keywords=kws, anti_spam_keywords=qbundle.get("anti_spam_keywords"),
                    )
                    if len(kept) >= 3:
                        break
                if kept:
                    break
            emit(cid, "G2", "PASS" if kept else "EMPTY", "QUALIFIED" if kept else "NO_MATCH", {"kept": len(kept)})

        # ── G3: Deep anchor inspect + surgical partial fetch + signal scan + contact sheet ──
        window_pool: list[dict[str, Any]] = []
        cdir = work_dir / "sourced" / cid
        cdir.mkdir(parents=True, exist_ok=True)
        any_speech_quote = any(bool(shots_by_id[sid].get("speech_quote")) and shot_durs[sid] <= 4.0 for sid in shot_ids)

        for idx, cand in enumerate(kept[:3]):
            if time.monotonic() - t0 > cluster_timeout_s:
                emit(cid, "G3", "CIRCUIT_BREAK", "BUDGET_EXHAUSTED")
                break
            cand_dict = cand.to_dict()
            # Real deep anchor inspection for yt-dlp before slicing!
            if cand.provider == "ytdlp_editorial" and hasattr(reg["ytdlp_editorial"], "inspect_anchors"):
                try:
                    anc = reg["ytdlp_editorial"].inspect_anchors(cand.download_url, timeout=min(20, max(5, int(cluster_timeout_s - (time.monotonic() - t0)))))
                    if anc.get("chapters"):
                        cand_dict["chapters"] = anc["chapters"]
                    if anc.get("heatmap"):
                        cand_dict["heatmap"] = anc["heatmap"]
                    if anc.get("subtitle_hints"):
                        cand_dict["subtitle_hints"] = anc["subtitle_hints"]
                    if anc.get("duration_s"):
                        cand_dict["duration_s"] = anc["duration_s"]
                except Exception:
                    pass

            anchor_st, anchor_en, anchor_mode = sloc.choose_anchor_window(cand_dict, keywords=kws, window_len_s=max(20.0, max_need + 10.0))
            slice_mp4 = cdir / f"cand_{idx:02d}_{cand.provider}_{cand.asset_id[:16]}.mp4"
            strip_audio = not any_speech_quote
            try:
                prov_obj = reg.get(cand.provider)
                if prov_obj is not None and hasattr(prov_obj, "fetch_section"):
                    prov_obj.fetch_section(
                        cand.download_url, slice_mp4, start_s=anchor_st, end_s=anchor_en, strip_audio=strip_audio
                    )
                else:
                    fetch_http_range_video_slice(
                        cand.download_url, slice_mp4, start_s=anchor_st, duration_s=(anchor_en - anchor_st), strip_audio=strip_audio
                    )
                # Real physical audio-stream verification via ffprobe!
                audio_stripped_verified = False
                if strip_audio:
                    try:
                        audio_stripped_verified = not probe_has_audio(slice_mp4)
                    except Exception:
                        audio_stripped_verified = False

                scan = sloc.scan_clip_signals(slice_mp4)
                eff_target = min(max_need, r3_cap_s) if cand.rights_tier == "R3" else max_need
                if eff_target < min_need and cand.rights_tier == "R3":
                    emit(cid, "G3", "SKIP", "R3_CAP_SHORTER_THAN_MIN_SHOT", {"candidate": cand.asset_id})
                    continue
                wins = sloc.select_golden_windows(scan, target_s=min(eff_target, max_need), handle_s=0.3)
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
                        "audio_stripped_verified": audio_stripped_verified,
                        "candidate": cand_dict,
                    })
            except Exception as exc:
                emit(cid, "G3", "WARN", "TECHNICAL_FAILURE", {"candidate": cand.asset_id, "error": str(exc)[:140]})

        # Mandatory visual verdict gate BEFORE assigning windows when reviewer is attached!
        verified_pool: list[dict[str, Any]] = []
        if has_reviewer:
            cl_tm = str(cl.get("truth_mode") or "representative")
            for item in window_pool:
                v_raw = None
                if review_fn is not None:
                    v_raw = review_fn(item)
                else:
                    for sid in shot_ids:
                        v_raw = _lookup_verdict(verdicts, shot_id=sid, source_key=item["source_key"], in_s=item["in_s"])
                        if v_raw is not None:
                            break
                ev = srev.evaluate_visual_verdict(
                    v_raw,
                    truth_mode=cl_tm,
                    require_contact_sheet=True,
                    contact_sheet_path=item.get("contact_sheet"),
                )
                item["review_eval"] = ev
                if ev["accepted"]:
                    verified_pool.append(item)
                else:
                    emit(cid, "G3_VLM", "REJECTED", ",".join(ev["reasons"]), {"source_key": item["source_key"]})
        else:
            # No VLM reviewer attached yet -> require contact sheet to exist and mark PENDING_VISUAL_REVIEW!
            for item in window_pool:
                if item.get("contact_sheet") and Path(item["contact_sheet"]).is_file():
                    verified_pool.append(item)
                else:
                    emit(cid, "G3_VLM", "REJECTED", "missing_contact_sheet", {"source_key": item["source_key"]})

        assigned = assign_cluster_windows(shot_ids, shot_durs, verified_pool, r3_cap_s=r3_cap_s)
        for sid in shot_ids:
            sh = shots_by_id[sid]
            tm = str(sh["truth_mode"])
            if sid in assigned:
                pick = assigned[sid]
                cand_d = pick["candidate"]
                rtier = cand_d["rights_tier"]
                badge = f"资料画面：{cand_d['creator'] or cand_d['provider']}" if rtier in ("R2", "R3") else ""
                ev = pick.get("review_eval")
                if has_reviewer and ev is not None:
                    if ev["band"] == "yellow" and review_mode == "exceptions_only" and tm == "exact":
                        state = "PENDING_EXCEPTION_CONFIRM"
                        exception_items.append({
                            "review_id": f"EX-{sid}",
                            "shot_id": sid,
                            "truth_mode": tm,
                            "provider": cand_d["provider"],
                            "rights_tier": rtier,
                            "title": cand_d["title"],
                            "brief": sh["brief"],
                            "contact_sheet": pick["contact_sheet"],
                            "score": ev["score"],
                            "reasons": ev["reasons"],
                            "default_fallback": auto.get("exact_fallback", "archival_photo"),
                        })
                    else:
                        state = "ADMITTED"
                else:
                    # NEVER mark ADMITTED without actual visual verification!
                    state = "PENDING_VISUAL_REVIEW"
                    review_items.append({
                        "review_id": f"RV-{sid}",
                        "shot_id": sid,
                        "source_key": pick["source_key"],
                        "in_s": pick["assigned_in_s"],
                        "truth_mode": tm,
                        "provider": cand_d["provider"],
                        "rights_tier": rtier,
                        "title": cand_d["title"],
                        "year": cand_d.get("year") or "",
                        "brief": sh["brief"],
                        "contact_sheet": pick["contact_sheet"],
                    })

                sh["fulfillment"].update({
                    "state": state,
                    "resolved_modality": "sourced_video",
                    "provider": cand_d["provider"],
                    "local_file": pick["local_file"],
                    "sha256": pick["sha256"],
                    "source_in_s": pick["assigned_in_s"],
                    "source_out_s": pick["assigned_out_s"],
                    "rights_tier": rtier,
                    "license_id": cand_d["license_id"],
                    "source_page": cand_d["page_url"],
                    "creator": cand_d["creator"],
                    "title": cand_d["title"],
                    "audio_stripped": bool(pick.get("audio_stripped_verified", False)),
                    "audio_stripped_verified": bool(pick.get("audio_stripped_verified", False)),
                    "on_screen_text": badge,
                    "on_screen_verified": False,  # Set True ONLY after conform/overlay physically renders it!
                    "contact_sheet": pick["contact_sheet"],
                    "verified_visual": bool(has_reviewer and state == "ADMITTED"),
                    "verdict": ev,
                })
                emit(sid, "G3", state, "SOURCED_VIDEO", {"provider": cand_d["provider"], "rights_tier": rtier})
            else:
                # ── G4: Truth-aware fallback (archival photo ONLY for factual/historical categories) ──
                photo_done = False
                cat = cl.get("category") or ""
                photo_allowed = allow_photo and (photo_first_cluster or cat in PHOTO_ELIGIBLE_CATEGORIES)
                if photo_allowed and tm in ("exact", "representative") and "wikimedia" in reg and reg["wikimedia"].available():
                    try:
                        pq = qbundle["rounds"]["round1"]["wikimedia_photo"]
                        pcands = _call_provider_search(
                            reg["wikimedia"], "wikimedia", pq, limit=2, media_kind="image",
                            orientation=orientation, allow_share_alike=allow_sa,
                        )
                        if not pcands and "nasa_dvids" in reg and reg["nasa_dvids"].available():
                            pcands = reg["nasa_dvids"].search(qbundle["rounds"]["round1"]["nasa_dvids"], limit=2, media_kind="image")
                        if pcands:
                            pc = pcands[0]
                            img_file = cdir / f"photo_{sid}_{pc.asset_id[:12]}.jpg"
                            download_image_file(pc.download_url, img_file)
                            # Gate archival photo through visual review too!
                            photo_accepted = True
                            photo_ev = None
                            if has_reviewer:
                                v_raw = review_fn({"shot_id": sid, "source_key": f"{pc.provider}:{pc.asset_id}", "contact_sheet": str(img_file), "candidate": pc.to_dict()}) if review_fn else _lookup_verdict(verdicts, shot_id=sid, source_key=f"{pc.provider}:{pc.asset_id}")
                                photo_ev = srev.evaluate_visual_verdict(v_raw, truth_mode=tm, require_contact_sheet=True, contact_sheet_path=img_file)
                                photo_accepted = photo_ev["accepted"]
                            if photo_accepted:
                                kb_mp4 = cdir / f"kenburns_{sid}.mp4"
                                srev.render_photo_ken_burns(
                                    img_file, kb_mp4, duration_s=shot_durs[sid] + 0.5,
                                    width=canvas["width"], height=canvas["height"], fps=fps,
                                )
                                p_state = "ADMITTED" if has_reviewer else "PENDING_VISUAL_REVIEW"
                                if not has_reviewer:
                                    review_items.append({
                                        "review_id": f"RV-{sid}",
                                        "shot_id": sid,
                                        "source_key": f"{pc.provider}:{pc.asset_id}",
                                        "truth_mode": tm,
                                        "provider": pc.provider,
                                        "rights_tier": pc.rights_tier,
                                        "title": pc.title,
                                        "year": pc.year,
                                        "brief": sh["brief"],
                                        "contact_sheet": str(img_file),
                                    })
                                sh["fulfillment"].update({
                                    "state": p_state,
                                    "resolved_modality": "sourced_archival_photo",
                                    "provider": pc.provider,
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
                                    "audio_stripped_verified": True,
                                    "on_screen_text": f"历史资料图：{pc.creator or pc.provider}",
                                    "on_screen_verified": False,
                                    "contact_sheet": str(img_file),
                                    "verified_visual": bool(has_reviewer),
                                    "verdict": photo_ev,
                                })
                                emit(sid, "G4", p_state, "FALLBACK_ARCHIVAL_PHOTO", {"provider": pc.provider})
                                photo_done = True
                            else:
                                emit(sid, "G4_VLM", "REJECTED", ",".join((photo_ev or {}).get("reasons") or ["photo_rejected"]))
                    except Exception as exc:
                        emit(sid, "G4", "WARN", "PHOTO_FALLBACK_FAILED", {"error": str(exc)[:120]})

                if not photo_done:
                    if tm == "exact":
                        sh["fulfillment"].update({
                            "state": "AWAITING_CODE_RENDER",
                            "resolved_modality": "code_motion",
                            "provider": "code_motion",
                            "depiction_label": "资料图解示意",
                            "fallback_reason": "NO_VERIFIED_MATCH_EXACT_FORBIDS_PHOTOREAL_AI",
                        })
                        emit(sid, "G4", "AWAITING_CODE_RENDER", "EXACT_TO_CODE_DIAGRAM")
                    else:
                        sh["fulfillment"].update({
                            "state": "AWAITING_AI_GENERATION",
                            "resolved_modality": "fallback_ai",
                            "provider": "ai_generated",
                            "depiction_label": "AI画面示意",
                            "fallback_reason": "NO_VERIFIED_MATCH_FALLBACK_AI",
                        })
                        emit(sid, "G4", "AWAITING_AI_GENERATION", "REPRESENTATIVE_TO_AI")

    # Mark direct non-sourced lanes with honest AWAITING_* states (NEVER pretend they have video files!)
    for sh in updated_plan["shots"]:
        ff = sh["fulfillment"]
        if "state" not in ff:
            lane = ff.get("lane")
            if lane == "code_motion":
                ff.update({"state": "AWAITING_CODE_RENDER", "resolved_modality": "code_motion", "provider": "code_motion"})
            elif lane == "still_image_kenburns":
                ff.update({"state": "AWAITING_STILL_IMAGE", "resolved_modality": "still_image_kenburns", "provider": "still_image"})
            else:
                ff.update({"state": "AWAITING_AI_GENERATION", "resolved_modality": "direct_ai", "provider": "ai_generated", "depiction_label": "AI生成示意"})

    # Emit single-image review montage & review packet if any shots await visual review or exception confirmation
    review_montage = None
    review_packet_path = None
    if review_items:
        review_montage = srev.build_review_montage(review_items, work_dir / "sourcing_montage.png")
        review_packet_path = work_dir / "review_packet.json"
        review_packet_path.write_text(json.dumps({
            "project": updated_plan["project"],
            "montage": str(review_montage) if review_montage else None,
            "items": review_items,
            "instructions": "Inspect sourcing_montage.png and write structured verdicts JSON keyed by shot_id, then re-run with --verdicts.",
        }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    exception_sheet = None
    exception_packet_path = None
    if exception_items:
        exception_sheet = srev.build_review_montage(exception_items, work_dir / "exception_review_sheet.png")
        exception_packet_path = work_dir / "exceptions.json"
        exception_packet_path.write_text(json.dumps({
            "project": updated_plan["project"],
            "exception_sheet": str(exception_sheet) if exception_sheet else None,
            "items": exception_items,
        }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    state_counts: dict[str, int] = {}
    for sh in updated_plan["shots"]:
        st = str((sh.get("fulfillment") or {}).get("state") or "UNKNOWN")
        state_counts[st] = state_counts.get(st, 0) + 1

    ready_for_build = all(
        (sh.get("fulfillment") or {}).get("state") == "ADMITTED"
        and bool((sh.get("fulfillment") or {}).get("conformed_file") or (sh.get("fulfillment") or {}).get("local_file"))
        for sh in updated_plan["shots"]
    )

    out_plan_path = work_dir / "fulfilled_plan.json"
    out_plan_path.write_text(json.dumps(updated_plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {
        "ok": True,
        "ready_for_build": ready_for_build,
        "state_counts": state_counts,
        "plan": updated_plan,
        "fulfilled_plan_path": str(out_plan_path),
        "log_path": str(log_path),
        "review_montage": str(review_montage) if review_montage else None,
        "review_packet": str(review_packet_path) if review_packet_path else None,
        "exception_sheet": str(exception_sheet) if exception_sheet else None,
        "exception_packet": str(exception_packet_path) if exception_packet_path else None,
        "quote": quote,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("plan", type=Path)
    ap.add_argument("--work-dir", required=True, type=Path)
    ap.add_argument("--verdicts", type=Path, default=None, help="JSON map of VLM review verdicts")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--timeout", type=float, default=45.0)
    args = ap.parse_args(argv)
    raw = json.loads(args.plan.read_text(encoding="utf-8"))
    plan = raw["plan"] if isinstance(raw, dict) and "plan" in raw and "shots" not in raw else raw
    verdicts = json.loads(args.verdicts.read_text(encoding="utf-8")) if args.verdicts else None
    res = fulfill_plan(plan, args.work_dir, cluster_timeout_s=args.timeout, dry_run=args.dry_run, verdicts=verdicts)
    print(json.dumps({
        "ok": res["ok"],
        "ready_for_build": res["ready_for_build"],
        "state_counts": res.get("state_counts"),
        "review_montage": res.get("review_montage"),
        "exception_sheet": res.get("exception_sheet"),
        "fulfilled_plan": res.get("fulfilled_plan_path"),
        "quote": res["quote"],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
