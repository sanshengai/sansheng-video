#!/usr/bin/env python3
"""Diagnose core dependencies, or configure optional local branding without keys."""
from pathlib import Path
import argparse, importlib.util, json, os, shutil, subprocess, sys
ROOT = Path(__file__).resolve().parent

def profile(path=None):
    value = path or os.environ.get("SANSHENG_VIDEO_PROFILE_DIR") or _read_env("SANSHENG_VIDEO_PROFILE_DIR")
    if not value and (ROOT / "profile").exists():
        value = ROOT / "profile"  # User-created, gitignored local profile/link.
    if not value:
        return None
    root = Path(value).expanduser().resolve()
    data = json.loads((root / "profile.json").read_text())
    if not isinstance(data, dict):
        raise ValueError("profile.json must be an object")
    for key in ("content_rules", "asset_roots"):
        if key in data and not isinstance(data[key], list):
            raise ValueError(key + " must be an array")
    if "brand" in data and not isinstance(data["brand"], dict):
        raise ValueError("brand must be an object")
    if data.get("brand", {}).get("logo"):
        logo = (root / data["brand"]["logo"]).resolve()
        if not logo.is_file():
            raise ValueError("brand logo missing")
    # Accept old profiles, but never expose retired library pointers to agents.
    for key in ("asset_roots", "cold_storage_root"):
        data.pop(key, None)
    return {"root": str(root), "configuration": data}


def _resolve_fleet_manifest(loaded_profile: dict | None) -> Path | None:
    if not loaded_profile:
        return None
    fleet_cfg = (loaded_profile.get("configuration") or {}).get("fleet")
    if not isinstance(fleet_cfg, dict) or not fleet_cfg.get("manifest"):
        return None
    raw = Path(str(fleet_cfg["manifest"])).expanduser()
    if raw.is_absolute():
        return raw.resolve()
    return (Path(loaded_profile["root"]) / raw).resolve()


def _validate_fleet_data(data: dict) -> list[str]:
    errs: list[str] = []
    if not isinstance(data, dict):
        return ["fleet manifest must be a JSON object"]
    if data.get("schema") != "sansheng-video/fleet/v1":
        errs.append(f"unexpected schema: {data.get('schema')!r}")
    if "policies" in data and not isinstance(data["policies"], dict):
        errs.append("policies must be an object")
    instances = data.get("instances")
    if not isinstance(instances, list) or not instances:
        errs.append("instances must be a non-empty array")
    else:
        seen_ids: set[str] = set()
        for idx, inst in enumerate(instances):
            if not isinstance(inst, dict):
                errs.append(f"instances[{idx}] must be an object")
                continue
            iid = str(inst.get("id") or "").strip()
            if not iid:
                errs.append(f"instances[{idx}] missing id")
            elif iid in seen_ids:
                errs.append(f"duplicate instance id: {iid}")
            else:
                seen_ids.add(iid)
            if not str(inst.get("kind") or "").strip():
                errs.append(f"instances[{idx}] missing kind")
    forbidden_secret_keys = {"password", "api_key", "secret", "cookie", "access_token", "refresh_token", "token"}
    def _scan_keys(obj, prefix=""):
        if isinstance(obj, dict):
            for k, v in obj.items():
                if str(k).lower() in forbidden_secret_keys and v:
                    errs.append(f"raw secret key disallowed in fleet.json: {prefix}{k}")
                _scan_keys(v, f"{prefix}{k}.")
        elif isinstance(obj, list):
            for idx, item in enumerate(obj):
                _scan_keys(item, f"{prefix}[{idx}].")
    _scan_keys(data)
    return errs


def check_fleet(profile_dir=None) -> dict:
    """Validate optional private fleet manifest & SQLite WAL ledger writability without echoing secrets."""
    loaded = profile(profile_dir)
    if not loaded:
        return {"ok": False, "configured": False, "errors": ["No private profile configured"]}
    manifest_path = _resolve_fleet_manifest(loaded)
    if not manifest_path:
        return {"ok": False, "configured": False, "errors": ["profile.json has no fleet.manifest configured"]}
    if not manifest_path.is_file():
        return {"ok": False, "configured": True, "errors": ["fleet manifest file not found"]}
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {"ok": False, "configured": True, "errors": [f"fleet manifest unreadable: {exc}"]}

    errors = _validate_fleet_data(data)
    fleet_cfg = (loaded.get("configuration") or {}).get("fleet") or {}
    ledger_raw = fleet_cfg.get("ledger") or data.get("ledger") or "~/.sansheng/fleet/fleet.db"
    ledger_path = Path(str(ledger_raw)).expanduser()
    ledger_ok = False
    if not errors:
        try:
            sys.path.insert(0, str(ROOT / "scripts"))
            import fleet_lease
            ledger = fleet_lease.LeaseLedger(ledger_path)
            ledger.status()
            ledger_ok = True
        except Exception as exc:
            errors.append(f"ledger check failed: {exc}")

    instances = data.get("instances") if isinstance(data.get("instances"), list) else []
    families = sorted({
        str(fam)
        for inst in instances
        if isinstance(inst, dict) and inst.get("mode", "active") == "active"
        for fam in (inst.get("families") or [])
        if str(fam).strip()
    })
    return {
        "ok": len(errors) == 0,
        "configured": True,
        "ledger_ready": ledger_ok,
        "families": families,
        "instance_count": len(instances),
        "errors": errors,
    }


def _read_env(name: str) -> str:
    sys.path.insert(0, str(ROOT / "scripts"))
    try:
        from providers.base import read_env_var
        return read_env_var(name, env_file=ROOT / ".env")
    except Exception:
        return os.environ.get(name, "").strip()


def _read_skill_version() -> str:
    try:
        sys.path.insert(0, str(ROOT / "scripts"))
        import provenance
        ver = provenance.read_skill_version(ROOT).get("version")
        if ver:
            return str(ver)
    except Exception:
        pass
    return "unknown"


def _detect_hw_encoders() -> dict[str, bool]:
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        return {"h264_videotoolbox": False, "hevc_videotoolbox": False}
    try:
        proc = subprocess.run(
            [ffmpeg_bin, "-hide_banner", "-encoders"],
            capture_output=True, text=True, timeout=5,
        )
        out = proc.stdout or ""
    except (OSError, subprocess.SubprocessError):
        out = ""
    return {
        "h264_videotoolbox": "h264_videotoolbox" in out,
        "hevc_videotoolbox": "hevc_videotoolbox" in out,
    }


def capabilities(profile_dir=None) -> dict:
    """Return ONLY a public-safe capability summary (never raw private paths, emails, IPs, or ports)."""
    loaded = None
    try:
        loaded = profile(profile_dir)
    except (ValueError, OSError):
        loaded = None
    cfg = (loaded or {}).get("configuration") or {}
    loud = ((cfg.get("delivery") or {}).get("loudness") or {})
    platforms = sorted(k for k in loud if k not in ("default", "true_peak_max", "normalize_true_peak"))
    fleet_info = {"configured": False, "families": []}
    if loaded and _resolve_fleet_manifest(loaded):
        fc = check_fleet(profile_dir)
        fleet_info = {
            "configured": bool(fc.get("configured")),
            "ready": bool(fc.get("ok")),
            "families": fc.get("families", []),
        }
    media_cfg = cfg.get("media_library") if isinstance(cfg.get("media_library"), dict) else {}
    tools_present = {name: bool(shutil.which(name)) for name in ("node", "ffmpeg", "ffprobe", "yt-dlp", "uv")}
    cat_env = _read_env("SANSHENG_AUDIO_CATALOG")
    cat_from_prof = (Path(str(media_cfg.get("root"))).expanduser() / "catalog_v3.json") if media_cfg.get("root") else None
    cat_exists = bool((cat_env and Path(cat_env).expanduser().is_file()) or (cat_from_prof and cat_from_prof.is_file()))
    return {
        "skill": "sansheng-video",
        "version": _read_skill_version(),
        "has_profile": loaded is not None,
        "brand_name": (cfg.get("brand") or {}).get("name") if loaded else None,
        "delivery_platforms": platforms,
        "tools_present": tools_present,
        "hw_encoders": _detect_hw_encoders(),
        "sourcing": {
            "zero_key_providers": ["archive_org", "wikimedia", "nasa_dvids", "ytdlp_editorial"],
            "ytdlp_ready": tools_present["yt-dlp"],
            "optional_key_providers": {
                "pixabay": bool(_read_env("PIXABAY_API_KEY")),
                "pexels": bool(_read_env("PEXELS_API_KEY")),
            },
        },
        "audio_library": {
            "configured": bool(media_cfg.get("root")) or bool(cat_env),
            "catalog_v3_ready": cat_exists,
            "has_tool": bool(media_cfg.get("tool")),
            # Profile library answers cues itself: `svideo resolve` delegates to it instead of the generic catalog
            "library_first": bool(media_cfg.get("tool")) and media_cfg.get("cue_protocol") == 1,
        },
        # Relative to profile/. Read these before choosing any music, SFX, transition or brand asset.
        "read_before_sourcing": [
            f"profile/{x}" for x in (cfg.get("context_file"), media_cfg.get("usage"))
            if isinstance(x, str) and x and not Path(x).is_absolute() and ".." not in Path(x).parts
        ],
        "fleet": fleet_info,
    }

def check(runtime=None, browser=None, browser_checks=False):
    sys.path.insert(0, str(ROOT / "scripts"))
    from runtime_support import locate_renderer
    report = {"python": sys.version.split()[0], "tools": {}, "errors": []}
    if sys.version_info < (3, 10):
        report["errors"].append("Python >=3.10 required")
    for name in ("node", "ffmpeg", "ffprobe"):
        report["tools"][name] = shutil.which(name)
        if not report["tools"][name]:
            report["errors"].append(name + " missing")
    try:
        report["renderer"] = locate_renderer(runtime or os.environ.get("SANSHENG_VIDEO_RUNTIME"))
    except (ValueError, RuntimeError, OSError) as exc:
        report["errors"].append(str(exc))
    target = browser or os.environ.get("SANSHENG_VIDEO_BROWSER")
    if target and Path(target).expanduser().is_file() and os.access(Path(target).expanduser(), os.X_OK):
        report["browser"] = str(Path(target).expanduser().resolve())
    else:
        report["errors"].append("explicit executable browser path required: --browser")
    # Disabled optional modules are not inspected or reported.
    if browser_checks:
        report["browser_checks"] = bool(importlib.util.find_spec("playwright"))
        if not report["browser_checks"]:
            report["errors"].append("Playwright missing for explicitly enabled browser checks")
    try:
        loaded = profile()
        if loaded:
            report["profile"] = loaded["root"]
    except (ValueError, OSError) as exc:
        report["errors"].append("profile: " + str(exc))
    report["status"] = "ready" if not report["errors"] else "needs_setup"
    return report

def configure():
    if not sys.stdin.isatty():
        print("Interactive configuration: optional brand profile directory; no keys requested. Use --profile-dir for noninteractive validation, --check for core diagnosis.")
        return
    current = os.environ.get("SANSHENG_VIDEO_PROFILE_DIR")
    if current:
        print(json.dumps(profile(), ensure_ascii=False, indent=2))
        return
    answer = input("Enable a private brand/resource profile? [y/N] ").strip().lower()
    if answer not in ("y", "yes"):
        return
    target = Path(input("Profile directory: ").strip()).expanduser().resolve()
    target.mkdir(parents=True, exist_ok=True)
    path = target / "profile.json"
    if not path.exists():
        path.write_text((ROOT / "profile.example/profile.json").read_text())
    profile(target)  # Read back, then record only the pointer locally.
    env = ROOT / ".env"
    if env.exists():
        raise ValueError(".env already exists; keep it and set SANSHENG_VIDEO_PROFILE_DIR manually")
    env.write_text("SANSHENG_VIDEO_PROFILE_DIR=" + json.dumps(str(target)) + "\n")
    print("Saved local profile pointer to .env; load it in your shell before use.")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--runtime")
    parser.add_argument("--browser")
    parser.add_argument("--browser-checks", action="store_true")
    parser.add_argument("--profile-dir")
    parser.add_argument("--show-profile", action="store_true")
    parser.add_argument("--capabilities", action="store_true", help="Print public-safe capability whitelist without private paths or credentials")
    parser.add_argument("--check-fleet", action="store_true", help="Validate configured fleet manifest schema and WAL ledger writability")
    parser.add_argument("--json", action="store_true", dest="as_json")
    args = parser.parse_args()
    try:
        if args.capabilities:
            print(json.dumps(capabilities(args.profile_dir), ensure_ascii=False, indent=2))
        elif args.check_fleet:
            res = check_fleet(args.profile_dir)
            print(json.dumps(res, ensure_ascii=False, indent=2))
            sys.exit(0 if res["ok"] else 1)
        elif args.show_profile:
            print(json.dumps(profile(args.profile_dir), ensure_ascii=False, indent=2))
        elif args.profile_dir:
            print(json.dumps(profile(args.profile_dir), ensure_ascii=False, indent=2))
        elif args.check:
            result = check(args.runtime, args.browser, args.browser_checks)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            sys.exit(bool(result["errors"]))
        else:
            configure()
    except (ValueError, OSError) as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)
