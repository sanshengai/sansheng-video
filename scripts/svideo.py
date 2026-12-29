#!/usr/bin/env python3
"""Unified high-level CLI facade (`svideo.py`) for `sansheng-video`.

Post-audit v2 upgrades (TRUE end-to-end orchestration, ZERO fake closures):
- `svideo capabilities`: public-safe live capability summary.
- `svideo plan`: validate `production_plan.json` + G0-G1 triage/clustering + honest dry-run quote.
- `svideo resolve`:
  - Auto-unwraps `{plan, clusters, quote}` output from `svideo plan --out`.
  - Resolves visual sourcing (`--plan --work-dir [--verdicts]`) AND/OR batch-resolves every cue in
    `plan["audio_cues"]` using auto-discovered `SANSHENG_AUDIO_CATALOG` from `.env` / `profile.json`!
  - Single-cue audio lookup exposes full `--audio-action`, `--audio-scene`, `--audio-texture`,
    `--event-window-ms`, `--recent`, `--project` parameters.
- `svideo build`:
  - Optional `--conform` runs physical batch `conform.conform_plan()` FIRST (per-shot CFR clips,
    real hashes, physical mute, burned badges & AI disclosure metadata).
  - Atomically validates rights + compiles EDL v2 + checks media grammar BEFORE writing files.
  - Optional `--assemble --out-mp4 <path> [--apply-overlays] [--narration <wav>]` executes
    `assemble_edl` -> `render_overlay` -> `bgm_stitcher` + `mix_production_audio` (with timed SFX!)
    to produce an ACTUAL PLAYABLE MP4.
- `svideo verify`:
  - Cross-binds EDL <-> source-ledger <-> real files on disk (`verify_edl_ledger_binding`),
    passes total EDL duration so 12% R3 single-source cap ALWAYS runs, plus optional `--unit-dir`
    and `--video <mp4>` physical decode/canvas/audio-presence verification!
"""
from __future__ import annotations

import argparse
import contextlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import assemble_edl
import export_web_delivery as delivery
import audio_resolver as ar
import bgm_stitcher
import compile_edl
import conform
import mix_production_audio as mpa
import production_plan as pp
from providers.base import probe_has_audio, read_env_var
import render_overlay as ro
import rights
import source_fulfill as sf
import source_ledger as sl
import source_triage as triage
import unitctl
import validate_edl
import audio_events as ae


def _load_setup_mod():
    spec = importlib.util.spec_from_file_location("svideo_setup", ROOT / "setup.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _load_setup_capabilities(profile_dir: str | None = None) -> dict[str, Any]:
    return _load_setup_mod().capabilities(profile_dir)


def _discover_audio_catalog(explicit: Path | None = None, profile_dir: str | None = None) -> Path | None:
    if explicit is not None:
        return Path(explicit).expanduser().resolve()
    env_cat = read_env_var("SANSHENG_AUDIO_CATALOG")
    if env_cat and Path(env_cat).expanduser().is_file():
        return Path(env_cat).expanduser().resolve()
    try:
        prof = _load_setup_mod().profile(profile_dir)
        ml_root = ((prof or {}).get("configuration") or {}).get("media_library", {}).get("root")
        if ml_root:
            cand = Path(ml_root).expanduser() / "catalog_v3.json"
            if cand.is_file():
                return cand.resolve()
    except Exception:
        pass
    return None


def _discover_library_tool(profile_dir: str | None = None) -> Path | None:
    """Profile-owned library that speaks cue protocol 1. It knows usage notes, rejections and history; the generic catalog does not."""
    prof = _load_setup_mod().profile(profile_dir)
    cfg = ((prof or {}).get("configuration") or {}).get("media_library") or {}
    if cfg.get("cue_protocol") != 1 or not cfg.get("tool"):
        return None
    tool = Path(str(cfg["tool"])).expanduser()
    tool = tool if tool.is_absolute() else Path(prof["root"]) / tool
    if not tool.is_file():
        raise SystemExit("profile media_library.tool is declared but missing; fix the profile instead of sourcing elsewhere")
    return tool.resolve()


def _ask_library(tool: Path, cues: list[dict[str, Any]], project: str) -> list[dict[str, Any]]:
    """Cue protocol 1: JSON {project, cues} on stdin -> {results: [...]} shaped like audio_resolver output.

    A broken library is an error, never a silent licence to source or generate elsewhere.
    """
    sent = [{**c, "class_hint": ar.canonical_class(c.get("class_id"))} for c in cues]
    proc = subprocess.run([sys.executable, str(tool), "cue"], input=json.dumps({"project": project, "cues": sent}, ensure_ascii=False),
                          capture_output=True, text=True, timeout=120)
    try:
        results = json.loads(proc.stdout)["results"]
    except (ValueError, KeyError, TypeError):
        raise SystemExit(f"media library tool failed: {(proc.stderr or proc.stdout).strip()[:400]}")
    if proc.returncode or not isinstance(results, list) or len(results) != len(cues):
        raise SystemExit("media library tool returned a mismatched result count")
    if any(c.get("commercial") and r.get("status")=="matched" and
           (r.get("selected") or {}).get("commercial_checked") is not True for c,r in zip(cues, results)):
        raise ValueError("library must explicitly confirm commercial clearance")
    return results


def _live_library(plan, profile_dir, output=None):
    """Resolve rights from the owning catalog. Inputs cannot opt out of commercial checks."""
    active = [(c, c["resolved"]) for c in plan.get("audio_cues", []) if not ae.skipped(c)]
    if not active:
        return
    project = str(plan.get("project") or "").strip()
    tool = _discover_library_tool(profile_dir)
    required = lambda c, sel: bool(plan.get("commercial") or c.get("commercial") or sel.get("library_usage"))
    if any(required(c, sel) for c, sel in active) and (not tool or not project):
        raise ValueError("library or commercial selection requires its original profile and project")
    if output is not None:
        active = [(c, s) for c, s in active if s.get("library_usage") == 1]
    if not active:
        return
    request = [dict(kind=c.get("kind","music"), asset_id=sel["asset_id"],
                    commercial=bool(plan.get("commercial") or c.get("commercial")),
                    under_dialogue=c.get("under_dialogue", False), brief=c.get("brief"), scene=c.get("scene"), action=c.get("action"), material=c.get("material"),
                    lookup_only=output is None, used_in=str(output) if output else None,
                    expected_sha256=sel["sha256"]) for c,sel in active]
    if any(not str(q["asset_id"] or "").strip() for q in request):
        raise ValueError("missing audio asset identifier")
    answers = _ask_library(tool, request, project) if tool else [{} for _ in request]
    for (c, sel), answer in zip(active, answers):
        now = answer.get("selected") or {}
        if answer.get("status") != "matched":
            if required(c,sel) or answer.get("known_asset"):
                raise ValueError("library item changed or no longer available: " + sel["asset_id"])
            sel.update(ae.file_origin(sel, project))
            continue
        keys = ("asset_id","sha256","file_path","rights_tier","license_id","credit","creator",
                "source_page","attribution_placement","attribution_required")
        if any(sel.get(k)!=now.get(k) for k in keys) or not project:
            raise ValueError("library item changed or no longer available: " + sel["asset_id"])
        if plan.get("commercial") or c.get("commercial"):
            ae.require_clearance(now)
        sel.update(library_usage=1, usage_project=project, origin_kind=now.get("origin_kind","library"),
                   ai_generated=now.get("ai_generated"), library_added_at=now.get("library_added_at"),
                   origin_evidence=now.get("origin_evidence", "live_catalog"))


def _unresolved_audio(cues: list[Any]) -> list[str]:
    """Cues that would silently vanish from the mix."""
    bad = []
    for i, c in enumerate(cues):
        if not isinstance(c, dict):
            bad.append(f"cue-{i + 1}: not an object"); continue
        name, sel = str(c.get("id") or f"cue-{i + 1}"), c.get("resolved")
        if ae.skipped(c):
            continue
        if not isinstance(sel, dict) or not sel.get("file_path"):
            bad.append(f"{name}: unresolved")
        elif not Path(str(sel["file_path"])).is_file():
            bad.append(f"{name}: file missing")
        elif c.get("kind", "music") != "music" and c.get("at_s") is None:
            bad.append(f"{name}: no at_s")
    if sum(1 for c in cues if isinstance(c, dict) and c.get("kind", "music") == "music" and not ae.skipped(c)) > 1:
        bad.append("more than one music cue: this command mixes one continuous track; pre-edit the music or mix with mix_production_audio.py")
    return bad


def _unwrap_plan(raw: dict[str, Any]) -> dict[str, Any]:
    if isinstance(raw, dict) and "plan" in raw and isinstance(raw["plan"], dict) and "shots" not in raw:
        return raw["plan"]
    return raw


def _needs_commercial_library(plan):
    cues = plan.get("audio_cues") or []
    return bool(cues and (plan.get("commercial") or any(
        isinstance(c, dict) and c.get("commercial") for c in cues)))


def _resolve_plan_audio_cues(plan: dict[str, Any], catalog_path: Path | None, tool: Path | None = None) -> dict[str, Any]:
    """Batch-resolve every unresolved cue in `plan['audio_cues']` and write results back in place."""
    if tool is not None:
        todo = [(i, c) for i, c in enumerate(plan.get("audio_cues") or []) if isinstance(c, dict) and not c.get("resolved") and not ae.skipped(c)]
        if any(c.get("used_in") for _,c in todo):
            raise ValueError("only a completed mix can register use")
        if any(c.get("locked") and not c.get("asset_id") for _,c in todo):
            raise ValueError("locked sound needs an asset_id")
        answers = _ask_library(tool, [{"under_dialogue": c.get("kind", "music") == "music", **c, "commercial": bool(plan.get("commercial") or c.get("commercial")), "id": str(c.get("id") or f"cue-{i + 1}")} for i, c in todo],
                               str(plan.get("project") or "")) if todo else []
        missing = []
        for (i, cue), ans in zip(todo, answers):
            if ans.get("status") == "matched":
                if cue.get("locked") and ans["selected"].get("asset_id")!=cue.get("asset_id"):
                    raise ValueError("locked item changed; use its full identifier")
                cue["resolved"], cue["match_tier"] = ans["selected"], ans.get("match_tier")
                cue.pop("gap_receipt", None)
            else:
                cue["gap_receipt"] = ans.get("gap_receipt")
                missing.append({"id": cue.get("id") or f"cue-{i + 1}", **(ans.get("gap_receipt") or {})})
        return {"catalog": "profile-library", "matched": len(todo) - len(missing), "gaps": missing}
    if _needs_commercial_library(plan):
        raise ValueError("commercial filtering requires the profile library")
    assert catalog_path is not None
    cat = ar.load_catalog(catalog_path)
    recent: dict[str, list[str]] = {"music": [], "sfx": [], "ambience": []}
    matched = 0
    gaps: list[dict[str, Any]] = []
    project = str(plan.get("project") or "")

    for idx, cue in enumerate(plan.get("audio_cues") or []):
        if not isinstance(cue, dict) or ae.skipped(cue) or cue.get("resolved"):
            continue
        kind = str(cue.get("kind") or "music")
        ares = ar.resolve_audio(
            cat,
            kind=kind,
            class_id=cue.get("class_id"),
            mood=cue.get("mood"),
            energy=cue.get("energy"),
            texture=cue.get("texture"),
            action=cue.get("action"),
            scene=cue.get("scene"),
            under_dialogue=bool(cue.get("under_dialogue", kind == "music")),
            event_window_ms=cue.get("event_window_ms"),
            project=project,
            recent_asset_ids=recent.get(kind, [])[-6:],
        )
        if ares["status"] == "matched":
            sel = ares["selected"]
            cue["resolved"] = sel
            cue["match_tier"] = ares["match_tier"]
            recent.setdefault(kind, []).append(sel["asset_id"])
            matched += 1
        else:
            cue["gap_receipt"] = ares.get("gap_receipt")
            gaps.append({"id": cue.get("id") or f"cue-{idx+1}", "reason": (ares.get("gap_receipt") or {}).get("reason")})

    return {"catalog": str(catalog_path), "matched": matched, "gaps": gaps}


def _mix_events(args, data, tracks, cur_video, out_mp4, duration, source_audio):
    result = {}
    work_root = out_mp4.parent / (out_mp4.stem + ".inputs")
    work_root.mkdir(parents=True, exist_ok=False)
    bgm_cue = next((c for c in data.get("audio_cues", []) if not ae.skipped(c) and c.get("kind","music")=="music"), None)
    sfx_list = [t for t in tracks if t["kind"] != "music"]
    narration = args.narration or work_root / "_no_voice.wav"
    if not args.narration:
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo",
                        "-t", "0.01", str(narration)], check=True)
    if bgm_cue is None:
        # No music is a valid choice; narration and SFX must still reach the film
        stitched_bgm, sel_bgm = work_root / "_no_music.wav", {}
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t",
                        f"{duration + 0.5:.3f}", str(stitched_bgm)], check=True)
    else:
        sel_bgm = bgm_cue["resolved"]
        stitched_bgm = work_root / "_stitched_bgm.wav"
        with contextlib.redirect_stdout(sys.stderr):
            bgm_stitcher.stitch_bgm(
                Path(sel_bgm["file_path"]), stitched_bgm,
                target_duration_s=duration + 0.5,
                loop_window_ms=sel_bgm.get("loop_window_ms"),
            )
    intervals = []
    if args.narration:
        intervals = (json.loads(args.speech_intervals.read_text(encoding="utf-8")) if args.speech_intervals
                     else [[0.0, min(duration,
                                     float(mpa.probe(narration.resolve())["format"]["duration"]))]])
    with contextlib.redirect_stdout(sys.stderr):
        mix_res = mpa.mix(
            cur_video, narration.resolve(), stitched_bgm, out_mp4,
            intervals,
            source_audio=source_audio, parent_receipt=getattr(args, "parent_receipt", None),
            narration_gain=1.0 if args.narration else 0.0, stems_dir=args.stems_dir,
            locked_stems=data.get("locked_stems"), library_tracks=tracks,
            vocal_eq_nudge=(sel_bgm.get("dialogue_fit") == "duck_required"),
            normalize_lufs=args.target_lufs,
            sfx_cues=sfx_list, profile=args.delivery_profile,
        )
    result["output_mp4"] = str(out_mp4)
    result["mix_duration_s"] = mix_res["duration"]
    result["sfx_mixed"] = len(sfx_list)
    result["music_mixed"] = bool(sel_bgm)
    return result


def _mix_existing(args):
    data = _unwrap_plan(json.loads(args.plan.read_text(encoding="utf-8")))
    cues = data.get("audio_cues") or []
    lost = _unresolved_audio(cues)
    if lost:
        raise ValueError(str(lost))
    video = conform.probe_video(args.video)
    duration = float(video["duration_s"])
    if args.source_audio == "preserve" and args.video.with_suffix(".mix.json").exists():
        raise ValueError("input has a mix receipt; use a clean picture or --source-audio replace")
    if data.get("commercial") and video.get("has_audio") and args.source_audio == "preserve":
        raise ValueError("commercial mix needs a clean base or --source-audio replace")
    _live_library(data, args.profile_dir)
    tracks = ae.events(cues, duration)
    if not tracks and not args.narration:
        raise ValueError("nothing to mix; retain the original")
    out = args.out_mp4.resolve()
    if tracks:
        # Existing renders have their own picture ledger. Validate audio independently.
        sound = dict(data, shots=[], clock=dict(fps_num=1000, fps_den=1, audio_hz=48000,
                                               duration_frames=round(duration*1000)))
        check = rights.enforce_plan_rights(sound)
        if not check["ok"]:
            raise ValueError("audio rights check failed: " + str(check.get("blocked_shots") or check.get("errors")))
    result = _mix_events(args, data, tracks, args.video, out, duration, args.source_audio)
    if tracks:
        folder = out.parent / (out.stem + ".inputs")
        (folder/"audio-ledger.json").write_text(json.dumps(check["ledger"],ensure_ascii=False,indent=2),encoding="utf8")
        (folder/"ATTRIBUTION.md").write_text(sl.render_attribution_md(check["ledger"]),encoding="utf8")
        ae.check_mix(out, tracks)
        _live_library(data, args.profile_dir, out)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_cap = sub.add_parser("capabilities", help="Print public-safe live runtime capability snapshot")
    p_cap.add_argument("--profile-dir", default=None)

    p_plan = sub.add_parser("plan", help="Validate production_plan.json + G0-G1 triage & dry-run quote")
    p_plan.add_argument("plan_json", type=Path)
    p_plan.add_argument("--out", type=Path, default=None)
    p_plan.add_argument("--quote-only", action="store_true")
    p_plan.add_argument("--profile-dir", default=None)

    p_res = sub.add_parser("resolve", help="Resolve visual clusters and/or local-first audio cues")
    p_res.add_argument("--plan", type=Path, default=None, help="Production plan JSON to fulfill visually & audio-batch")
    p_res.add_argument("--work-dir", type=Path, default=None)
    p_res.add_argument("--verdicts", type=Path, default=None, help="VLM visual review verdicts JSON")
    p_res.add_argument("--dry-run", action="store_true")
    p_res.add_argument("--audio-catalog", type=Path, default=None, help="Audio catalog_v3.json (auto-discovered if omitted)")
    p_res.add_argument("--audio-only", action="store_true", help="Resolve sounds without calling visual providers")
    p_res.add_argument("--commercial", action="store_true", help="Require commercial clearance from profile")
    p_res.add_argument("--resolve-audio", action="store_true", help="Also resolve plan['audio_cues'] when --plan is given")
    p_res.add_argument("--audio-kind", choices=("music", "sfx", "ambience"), default="music")
    p_res.add_argument("--audio-brief", default=None, help="Plain-language need, e.g. '国风 史诗 60秒' (profile library only)")
    p_res.add_argument("--audio-class", default=None)
    p_res.add_argument("--audio-mood", default=None)
    p_res.add_argument("--audio-action", default=None)
    p_res.add_argument("--audio-scene", default=None)
    p_res.add_argument("--audio-texture", default=None)
    p_res.add_argument("--audio-energy", type=int, default=None)
    p_res.add_argument("--event-window-ms", type=int, default=None)
    p_res.add_argument("--recent", nargs="*", default=None)
    p_res.add_argument("--project", default="")
    p_res.add_argument("--under-dialogue", action="store_true")
    p_res.add_argument("--profile-dir", default=None)

    p_bld = sub.add_parser("build", help="Conform (optional) + verify rights + compile EDL v2 + assemble/mix MP4 (optional)")
    p_bld.add_argument("plan_json", type=Path)
    p_bld.add_argument("--out-edl", required=True, type=Path)
    p_bld.add_argument("--out-ledger", type=Path, default=None)
    p_bld.add_argument("--out-attribution", type=Path, default=None)
    p_bld.add_argument("--conform", action="store_true", help="Physically conform all shots first into out-edl.parent/conformed/")
    p_bld.add_argument("--assemble", action="store_true", help="Physically assemble MP4 via assemble_edl (+ overlays & audio mix)")
    p_bld.add_argument("--out-mp4", type=Path, default=None, help="Final output MP4 path when --assemble is enabled")
    p_bld.add_argument("--delivery-profile", choices=tuple(delivery.PROFILES), default="drama")
    p_bld.add_argument("--apply-overlays", action="store_true", help="Composite EDL overlay_tracks via render_overlay")
    p_bld.add_argument("--narration", type=Path, default=None, help="Narration WAV for final audio mix (with BGM + SFX from audio_cues)")
    p_bld.add_argument("--speech-intervals", type=Path, default=None, help="Optional JSON [[start,end],...] speech ducking windows")
    p_bld.add_argument("--target-lufs", type=float, default=-16.0)
    p_bld.add_argument("--audio-mode", choices=("source", "silent", "external"), default="silent")
    p_bld.add_argument("--audio-file", default=None)
    p_bld.add_argument("--profile-dir")
    p_bld.add_argument("--stems-dir", type=Path)

    p_mix = sub.add_parser("mix", help="Apply resolved audio to a rendered video without re-encoding its picture")
    for name in ("video","plan","out-mp4"):
        p_mix.add_argument("--"+name, type=Path, required=True)
    for name in ("narration","speech-intervals","stems-dir","parent-receipt"):
        p_mix.add_argument("--"+name, type=Path)
    p_mix.add_argument("--profile-dir")
    p_mix.add_argument("--delivery-profile", choices=tuple(k for k in delivery.PROFILES if k!="splash"), default="drama")
    p_mix.add_argument("--source-audio", choices=("preserve","replace","reject"), default="preserve")
    p_mix.add_argument("--target-lufs", type=float, default=-16.0)

    p_ver = sub.add_parser("verify", help="Run cross-bound EDL + grammar + ledger + optional unit & MP4 verification")
    p_ver.add_argument("--profile-dir")
    p_ver.add_argument("--edl", type=Path, default=None)
    p_ver.add_argument("--grammar", action="store_true")
    p_ver.add_argument("--ledger", type=Path, default=None)
    p_ver.add_argument("--video", type=Path, default=None, help="Verify final rendered MP4 decode, dimensions, and audio presence")
    p_ver.add_argument("--plan", type=Path, default=None, help="Optional production_plan.json to check sound_mode against --video")
    p_ver.add_argument("--check-motion", action="store_true", help="Run four-quadrant center-ROI motion smoothness gate on --video")
    p_ver.add_argument("--strict-2pct", action="store_true", help="Enforce <=2%% duplicate-frame ratio threshold when --check-motion is active")
    p_ver.add_argument("--region", choices=("cn", "global"), default="cn")
    p_ver.add_argument("--unit-dir", type=Path, default=None)
    p_ver.add_argument("--dispatch-manifest", type=Path, default=None)

    args = ap.parse_args(argv)

    if args.cmd == "capabilities":
        print(json.dumps(_load_setup_capabilities(args.profile_dir), ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "mix":
        return _mix_existing(args)

    if args.cmd == "plan":
        caps = _load_setup_capabilities(args.profile_dir)
        data = _unwrap_plan(json.loads(args.plan_json.read_text(encoding="utf-8")))
        res = triage.triage_and_cluster_plan(data, capabilities=caps)
        if data.get("audio_cues"):
            active = [c for c in data["audio_cues"] if not ae.skipped(c)]
            if any(c.get("locked") and not c.get("asset_id") for c in active):
                raise ValueError("locked sound needs an asset_id")
            res["audio"] = {"active":len(active), "pending":_unresolved_audio(active),
                            "library_first":bool((caps.get("audio_library") or {}).get("library_first"))}
        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(json.dumps(res, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(res["quote"] if args.quote_only else res, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "resolve":
        if args.audio_catalog and _discover_library_tool(args.profile_dir):
            current = _discover_audio_catalog(None, args.profile_dir)
            if current and args.audio_catalog.resolve() == current:
                # The live library owns its own export, including any newer revocations.
                args.audio_catalog = None
        # Case 1: Plan-level fulfillment (visual sourcing + optional batch audio resolution)
        if args.plan:
            if not args.work_dir:
                raise SystemExit("--work-dir is required when resolving --plan")
            data = _unwrap_plan(json.loads(args.plan.read_text(encoding="utf-8")))
            verdicts = json.loads(args.verdicts.read_text(encoding="utf-8")) if args.verdicts else None
            if args.commercial:
                data["commercial"] = True
            if args.audio_only:
                args.work_dir.mkdir(exist_ok=True, parents=True)
                fres = dict(plan=data, fulfilled_plan_path=str(args.work_dir / "audio_plan.json"))
            else:
                caps = _load_setup_capabilities(args.profile_dir)
                fres = sf.fulfill_plan(data, args.work_dir, capabilities=caps, dry_run=args.dry_run, verdicts=verdicts)
            audio_summary = None
            if (args.audio_only or args.resolve_audio or args.audio_catalog or data.get("audio_cues")) and not args.dry_run:
                tool = None if args.audio_catalog else _discover_library_tool(args.profile_dir)
                cat_path = None if tool else _discover_audio_catalog(args.audio_catalog, args.profile_dir)
                if not tool and _needs_commercial_library(data):
                    raise SystemExit("commercial filtering requires the profile library")
                if args.audio_only and not tool and not cat_path:
                    raise SystemExit("audio library unavailable")
                if (tool or cat_path) and (args.audio_only or fres["plan"].get("audio_cues")):
                    audio_summary = _resolve_plan_audio_cues(fres["plan"], cat_path, tool)
                    Path(fres["fulfilled_plan_path"]).write_text(
                        json.dumps(fres["plan"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
                    )
            out_obj = {k: v for k, v in fres.items() if k != "plan"}
            if audio_summary is not None:
                out_obj["audio_resolution"] = audio_summary
            print(json.dumps(out_obj, ensure_ascii=False, indent=2))
            return 0 if fres.get("ok", True) else 1

        # Case 2: Single-shot local-first audio lookup (auto-discovers catalog_v3.json!)
        tool = None if args.audio_catalog else _discover_library_tool(args.profile_dir)
        if args.commercial and not tool:
            raise SystemExit("commercial filtering requires the profile library")
        if tool:
            ares = _ask_library(tool, [{
                "id": "lookup", "commercial": args.commercial, "kind": args.audio_kind, "brief": args.audio_brief, "class_id": args.audio_class, "mood": args.audio_mood,
                "energy": args.audio_energy, "texture": args.audio_texture, "action": args.audio_action, "scene": args.audio_scene,
                "under_dialogue": args.under_dialogue, "event_window_ms": args.event_window_ms, "lookup_only": True,
            }], args.project)[0]
            print(json.dumps(ares, ensure_ascii=False, indent=2))
            return 0 if ares["status"] == "matched" else 1
        if args.audio_brief:
            raise SystemExit("--audio-brief needs a profile library; use --audio-class/--audio-mood with a catalog")
        cat_path = _discover_audio_catalog(args.audio_catalog, args.profile_dir)
        if not cat_path:
            raise SystemExit("Provide --plan, or --audio-catalog (or set SANSHENG_AUDIO_CATALOG in .env)")
        cat = ar.load_catalog(cat_path)
        ares = ar.resolve_audio(
            cat,
            kind=args.audio_kind,
            class_id=args.audio_class,
            mood=args.audio_mood,
            energy=args.audio_energy,
            texture=args.audio_texture,
            action=args.audio_action,
            scene=args.audio_scene,
            under_dialogue=args.under_dialogue,
            event_window_ms=args.event_window_ms,
            project=args.project,
            recent_asset_ids=args.recent,
        )
        print(json.dumps(ares, ensure_ascii=False, indent=2))
        return 0 if ares["status"] == "matched" else 1

    if args.cmd == "build":
        data = _unwrap_plan(json.loads(args.plan_json.read_text(encoding="utf-8")))
        if (lost := _unresolved_audio(data.get("audio_cues") or [])):
            print(json.dumps({"ok": False, "stage": "audio", "error": "refusing to render while audio cues would be dropped silently",
                              "cues": lost, "fix": "resolve them, pin asset_id, or set skip=true for deliberate silence"}, ensure_ascii=False, indent=2))
            return 1
        if args.narration and not args.narration.is_file():
            raise SystemExit("--narration file not found")
        work_root = args.out_edl.resolve().parent
        work_root.mkdir(parents=True, exist_ok=True)

        if args.conform:
            cres = conform.conform_plan(data, work_root / "conformed")
            if not cres["ok"]:
                print(json.dumps({"ok": False, "stage": "conform", "details": cres}, ensure_ascii=False, indent=2))
                return 1
            # Persist conformed plan alongside EDL for traceability
            (work_root / "conformed_plan.json").write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        try:
            if data.get("commercial") and (args.audio_file or args.audio_mode != "silent"):
                raise ValueError("commercial build requires cleared audio cues and a silent picture base")
            _live_library(data, args.profile_dir)
        except (OSError, KeyError, ValueError, TypeError) as exc:
            print(json.dumps(dict(ok=False,stage="audio",error=str(exc)),ensure_ascii=False))
            return 1
        # Validate rights + compile EDL + verify grammar IN MEMORY BEFORE writing anything (atomic!)
        rres = rights.enforce_plan_rights(data, out_ledger_path=None, out_attribution_path=None)
        if not rres["ok"]:
            print(json.dumps({"ok": False, "stage": "rights", "details": {k: v for k, v in rres.items() if k != "ledger"}}, ensure_ascii=False, indent=2))
            return 1

        ledger_p = (args.out_ledger or (work_root / "source-ledger.json")).resolve()
        attr_p = (args.out_attribution or (work_root / "ATTRIBUTION.md")).resolve()
        try:
            edl = compile_edl.compile_plan_to_edl_v2(
                data, audio_mode=args.audio_mode, audio_file=args.audio_file, source_ledger_rel=ledger_p.name,
            )
        except ValueError as exc:
            print(json.dumps({"ok": False, "stage": "compile_edl", "error": str(exc)}, ensure_ascii=False, indent=2))
            return 1
        if args.assemble or data.get("audio_cues"):
            try:
                tracks = ae.events(data.get("audio_cues") or [], float(edl["metadata"]["total_duration"]))
            except (OSError, KeyError, ValueError, TypeError) as exc:
                print(json.dumps(dict(ok=False,stage="audio",error=str(exc)),ensure_ascii=False))
                return 1
            if args.assemble and data.get("locked_stems") and (not args.stems_dir or not (args.narration or tracks)):
                raise ValueError("locked stems require a mix and --stems-dir")
        if data.get("commercial"):
            edl["metadata"]["audio_commercial"] = True
        if data.get("locked_stems"):
            edl["metadata"]["locked_stems"] = data["locked_stems"]
        gram = compile_edl.check_media_grammar(edl)
        if not gram["ok"]:
            print(json.dumps({"ok": False, "stage": "grammar", "details": gram}, ensure_ascii=False, indent=2))
            return 1

        # Atomic write after all validations succeeded
        ledger_p.parent.mkdir(parents=True, exist_ok=True)
        ledger_p.write_text(json.dumps(rres["ledger"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        attr_p.parent.mkdir(parents=True, exist_ok=True)
        attr_p.write_text(sl.render_attribution_md(rres["ledger"]), encoding="utf-8")
        args.out_edl.parent.mkdir(parents=True, exist_ok=True)
        args.out_edl.write_text(json.dumps(edl, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        result: dict[str, Any] = {
            "ok": True,
            "edl": str(args.out_edl.resolve()),
            "ledger": str(ledger_p),
            "attribution": str(attr_p),
            "scenes": len(edl["scenes"]),
            "overlays": len(edl["overlay_tracks"]),
        }

        # Optional real physical assembly + sparse overlay + multi-track BGM/SFX mix!
        if args.assemble:
            if args.delivery_profile == "splash" and (args.audio_mode != "silent" or args.narration or tracks):
                raise ValueError("Splash requires silent intent")
            if args.narration and not args.narration.is_file():
                raise ValueError("Missing narration")
            out_mp4 = (args.out_mp4 or (work_root / "final_assembled.mp4")).resolve()
            rough_mp4 = work_root / (out_mp4.stem + ".rough.mp4")
            if rough_mp4.exists() or out_mp4.exists() or out_mp4.with_suffix(".mix.json").exists() or out_mp4 == rough_mp4:
                raise ValueError("choose a fresh output for the new mix")
            apply_ovl = bool((args.apply_overlays or edl["overlay_tracks"]) and edl["overlay_tracks"])
            with contextlib.redirect_stdout(sys.stderr):
                assemble_edl.assemble(
                    str(args.out_edl.resolve()),
                    audio_path=args.audio_file,
                    output_path=str(rough_mp4),
                    audio_mode=args.audio_mode,
                    profile=args.delivery_profile,
                    apply_overlays=apply_ovl,
                )
            cur_video = rough_mp4

            if args.narration or tracks:
                result.update(_mix_events(args, data, tracks, cur_video, out_mp4, float(edl["metadata"]["total_duration"]),
                                          "reject" if args.audio_mode == "silent" else "preserve"))
            else:
                cur_video.replace(out_mp4)
                result["output_mp4"] = str(out_mp4)
            meta = edl["metadata"]
            result["delivery"] = delivery.require_delivery(
                out_mp4, args.delivery_profile, silent=args.audio_mode == "silent" and not args.narration and not tracks,
                expected_size=(int(meta["width"]), int(meta["height"])), expected_fps=float(meta["fps"]))
            if tracks:
                ae.check_mix(out_mp4, tracks)
                _live_library(data, args.profile_dir, out_mp4)

        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "verify":
        report: dict[str, Any] = {"ok": True, "checks": {}}
        edl_data = None
        ld = None
        if args.edl:
            edl_data = json.loads(args.edl.read_text(encoding="utf-8"))
            v = validate_edl.validate_edl(edl_data, edl_path=str(args.edl), require_coverage=True, require_source_exists=True)
            report["checks"]["edl"] = {"ok": v["passed"], "summary": v["summary"], "errors": v["errors"]}
            if not v["passed"]:
                report["ok"] = False
            if args.grammar:
                g = compile_edl.check_media_grammar(edl_data)
                report["checks"]["grammar"] = g
                if not g["ok"]:
                    report["ok"] = False
        if args.ledger:
            ld = json.loads(args.ledger.read_text(encoding="utf-8"))
            tot_dur = float(((edl_data or {}).get("metadata") or {}).get("total_duration") or 0.0) or None
            reg = str(((edl_data or {}).get("metadata") or {}).get("region") or args.region)
            lv = sl.validate_ledger(ld, total_duration_s=tot_dur, platform_region=reg)
            report["checks"]["ledger"] = {"ok": lv["ok"], "errors": lv["errors"], "summary": lv["summary"]}
            if not lv["ok"]:
                report["ok"] = False
        # Cross-bind EDL <-> Ledger <-> real files on disk!
        if edl_data is not None and ld is not None:
            bind = sl.verify_edl_ledger_binding(edl_data, ld, edl_path=args.edl, verify_disk_hashes=True)
            report["checks"]["binding"] = bind
            if not bind["ok"]:
                report["ok"] = False
        if args.unit_dir:
            uc = unitctl.check_unit(args.unit_dir, dispatch_manifest=args.dispatch_manifest)
            report["checks"]["unit"] = uc
            if not uc["ok"]:
                report["ok"] = False
        if args.video:
            v_errors: list[str] = []
            if not args.video.is_file():
                v_errors.append(f"output video not found: {args.video}")
                report["checks"]["video"] = dict(ok=False, errors=v_errors)
                report["ok"] = False
            else:
                vinfo = conform.probe_video(args.video)
                if edl_data:
                    meta = edl_data.get("metadata") or {}
                    if meta.get("width") and (vinfo["width"] != int(meta["width"]) or vinfo["height"] != int(meta["height"])):
                        v_errors.append(f"video size {vinfo['width']}x{vinfo['height']} != EDL {meta['width']}x{meta['height']}")
                    if meta.get("fps") and abs(vinfo["fps"] - float(meta["fps"])) > 0.25:
                        v_errors.append(f"video fps {vinfo['fps']} != EDL {meta['fps']}")
                plan_data = _unwrap_plan(json.loads(args.plan.read_text(encoding="utf-8"))) if args.plan else None
                meta = (edl_data or {}).get("metadata") or {}
                audio_plan = plan_data or dict(project=meta.get("project"), commercial=meta.get("audio_commercial"), locked_stems=meta.get("locked_stems"),
                                               audio_cues=(edl_data or {}).get("audio_buses") or [])
                cues = audio_plan.get("audio_cues") or []
                try:
                    if _unresolved_audio(cues):
                        raise ValueError("unresolved cues")
                    if (ld or {}).get("audio_commercial") and not cues:
                        raise ValueError("commercial audio verification requires plan or EDL")
                    if meta.get("audio_commercial") or (ld or {}).get("audio_commercial"):
                        audio_plan["commercial"] = True
                    _live_library(audio_plan, args.profile_dir)
                    if plan_data and edl_data and cues != (edl_data.get("audio_buses") or []):
                        raise ValueError("plan and EDL audio differ")
                    tracks = ae.events(cues, float(meta.get("total_duration") or vinfo.get("duration_s") or vinfo.get("duration") or 0))
                    if ld and tracks:
                        by_id = {e["asset_id"]:e for e in ld.get("entries",[]) if e.get("media_kind")=="audio"}
                        for c in cues:
                            if ae.skipped(c):
                                continue
                            sel = c["resolved"]
                            entry = by_id[rights.audio_entry_id(c, sel)]
                            if (entry.get("source_asset_id") != sel["asset_id"] or entry.get("file_sha256") != sel["sha256"] or
                                    any(entry.get(k) != sel.get(k) for k in
                                        ("origin_kind","ai_generated","origin_evidence","library_added_at","rights_tier")) or
                                    any((entry.get(k) or "") != (sel.get(k) or "").strip()
                                        for k in ("license_id","creator","source_page","credit"))):
                                raise ValueError("audio ledger differs from selection")
                    if tracks or audio_plan.get("locked_stems"):
                        if not vinfo["has_audio"]:
                            raise ValueError("no audio track")
                        receipt = ae.check_mix(args.video, tracks)
                        for role, h in (audio_plan.get("locked_stems") or {}).items():
                            if receipt["stems"][role]["sha256"] != h:
                                raise ValueError("locked stem changed")
                except (OSError, KeyError, TypeError, ValueError) as exc:
                    v_errors.append("audio: " + str(exc))
                if plan_data:
                    modes = {s.get("sound_mode") or "supplement" for s in (plan_data.get("shots") or [])}
                    expects_audio = ("source" in modes or ("supplement" in modes and
                                     (not cues or any(not ae.skipped(c) for c in cues))))
                    if expects_audio and not vinfo["has_audio"]:
                        v_errors.append("plan expects audio (sound_mode != quiet) but output video has NO audio stream")
                report["checks"]["video"] = {"ok": len(v_errors) == 0, "probe": vinfo, "errors": v_errors}
                if v_errors:
                    report["ok"] = False
                if args.check_motion:
                    import qa_motion
                    m_kw = {"max_dup_ratio": 0.02} if args.strict_2pct else {}
                    m_res = qa_motion.audit_video_motion(args.video, timeline=plan_data or edl_data, **m_kw)
                    report["checks"]["motion"] = m_res
                    if not m_res["ok"]:
                        report["ok"] = False
        if not report["checks"]:
            report = {"ok": False, "error": "Provide at least one of --edl, --ledger, --unit-dir, or --video"}
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["ok"] else 1

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
