#!/usr/bin/env python3
"""Unified high-level CLI facade (`svideo.py`) for `sansheng-video`.

Collapses the cognitive surface of 45+ specialized scripts into 5 clear verbs while keeping
every underlying script 100% intact for backward compatibility & surgical edits:
- `svideo capabilities`: live public-safe runtime & sourcing/audio capability snapshot.
- `svideo plan`: validate `production_plan.json` + offline G0-G1 triage/clustering & dry-run quote.
- `svideo resolve`: hands-free visual sourcing (`--plan`) and/or local-first audio resolution (`--audio-catalog`).
- `svideo build`: rights enforcement + EDL v2 compilation + sparse overlay / EDL assembly.
- `svideo verify`: EDL structural+grammar gate + source-ledger rights gate + unit provenance gate.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path
import sys
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import audio_resolver as ar
import compile_edl
import production_plan as pp
import rights
import source_fulfill as sf
import source_ledger as sl
import source_triage as triage
import unitctl
import validate_edl


def _load_setup_capabilities(profile_dir: str | None = None) -> dict[str, Any]:
    spec = importlib.util.spec_from_file_location("svideo_setup", ROOT / "setup.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.capabilities(profile_dir)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_cap = sub.add_parser("capabilities", help="Print public-safe live runtime capability snapshot")
    p_cap.add_argument("--profile-dir", default=None)

    p_plan = sub.add_parser("plan", help="Validate production_plan.json + G0-G1 triage & dry-run quote")
    p_plan.add_argument("plan_json", type=Path)
    p_plan.add_argument("--out", type=Path, default=None)
    p_plan.add_argument("--quote-only", action="store_true")

    p_res = sub.add_parser("resolve", help="Resolve visual clusters (zero-key archival/editorial) or local-first audio")
    p_res.add_argument("--plan", type=Path, default=None, help="Production plan JSON to fulfill visually")
    p_res.add_argument("--work-dir", type=Path, default=None)
    p_res.add_argument("--dry-run", action="store_true")
    p_res.add_argument("--audio-catalog", type=Path, default=None, help="Audio catalog_v3.json for local-first resolve")
    p_res.add_argument("--audio-kind", choices=("music", "sfx", "ambience"), default="music")
    p_res.add_argument("--audio-class", default=None)
    p_res.add_argument("--audio-mood", default=None)
    p_res.add_argument("--under-dialogue", action="store_true")

    p_bld = sub.add_parser("build", help="Enforce neutral rights + compile fulfilled plan to EDL JSON v2")
    p_bld.add_argument("plan_json", type=Path)
    p_bld.add_argument("--out-edl", required=True, type=Path)
    p_bld.add_argument("--out-ledger", type=Path, default=None)
    p_bld.add_argument("--out-attribution", type=Path, default=None)
    p_bld.add_argument("--audio-mode", choices=("source", "silent", "external"), default="silent")
    p_bld.add_argument("--audio-file", default=None)

    p_ver = sub.add_parser("verify", help="Run EDL + grammar + source-ledger + optional unit check")
    p_ver.add_argument("--edl", type=Path, default=None)
    p_ver.add_argument("--grammar", action="store_true")
    p_ver.add_argument("--ledger", type=Path, default=None)
    p_ver.add_argument("--region", choices=("cn", "global"), default="cn")
    p_ver.add_argument("--unit-dir", type=Path, default=None)
    p_ver.add_argument("--dispatch-manifest", type=Path, default=None)

    args = ap.parse_args(argv)

    if args.cmd == "capabilities":
        print(json.dumps(_load_setup_capabilities(args.profile_dir), ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "plan":
        caps = _load_setup_capabilities()
        data = json.loads(args.plan_json.read_text(encoding="utf-8"))
        res = triage.triage_and_cluster_plan(data, capabilities=caps)
        if args.out:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(json.dumps(res, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(res["quote"] if args.quote_only else res, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "resolve":
        if args.audio_catalog:
            cat = ar.load_catalog(args.audio_catalog)
            ares = ar.resolve_audio(
                cat, kind=args.audio_kind, class_id=args.audio_class,
                mood=args.audio_mood, under_dialogue=args.under_dialogue,
            )
            print(json.dumps(ares, ensure_ascii=False, indent=2))
            return 0 if ares["status"] == "matched" else 1
        if args.plan:
            if not args.work_dir:
                raise SystemExit("--work-dir is required when resolving --plan")
            caps = _load_setup_capabilities()
            data = json.loads(args.plan.read_text(encoding="utf-8"))
            fres = sf.fulfill_plan(data, args.work_dir, capabilities=caps, dry_run=args.dry_run)
            print(json.dumps({k: v for k, v in fres.items() if k != "plan"}, ensure_ascii=False, indent=2))
            return 0 if fres.get("ok", True) else 1
        raise SystemExit("Provide either --plan or --audio-catalog")

    if args.cmd == "build":
        data = json.loads(args.plan_json.read_text(encoding="utf-8"))
        ledger_p = args.out_ledger or (args.out_edl.parent / "source-ledger.json")
        attr_p = args.out_attribution or (args.out_edl.parent / "ATTRIBUTION.md")
        rres = rights.enforce_plan_rights(data, out_ledger_path=ledger_p, out_attribution_path=attr_p)
        if not rres["ok"]:
            print(json.dumps({"ok": False, "stage": "rights", "details": {k: v for k, v in rres.items() if k != "ledger"}}, ensure_ascii=False, indent=2))
            return 1
        edl = compile_edl.compile_plan_to_edl_v2(
            data, audio_mode=args.audio_mode, audio_file=args.audio_file, source_ledger_rel=ledger_p.name,
        )
        gram = compile_edl.check_media_grammar(edl)
        if not gram["ok"]:
            print(json.dumps({"ok": False, "stage": "grammar", "details": gram}, ensure_ascii=False, indent=2))
            return 1
        args.out_edl.parent.mkdir(parents=True, exist_ok=True)
        args.out_edl.write_text(json.dumps(edl, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"ok": True, "edl": str(args.out_edl), "ledger": str(ledger_p), "scenes": len(edl["scenes"])}, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "verify":
        report: dict[str, Any] = {"ok": True, "checks": {}}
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
            lv = sl.validate_ledger(ld, platform_region=args.region)
            report["checks"]["ledger"] = {"ok": lv["ok"], "errors": lv["errors"], "summary": lv["summary"]}
            if not lv["ok"]:
                report["ok"] = False
        if args.unit_dir:
            uc = unitctl.check_unit(args.unit_dir, dispatch_manifest=args.dispatch_manifest)
            report["checks"]["unit"] = uc
            if not uc["ok"]:
                report["ok"] = False
        if not report["checks"]:
            report = {"ok": False, "error": "Provide at least one of --edl, --ledger, or --unit-dir"}
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0 if report["ok"] else 1

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
