#!/usr/bin/env python3
"""Neutral build provenance stamper & A/B generation classifier (`sansheng-video/build-meta/v1`).

Records the actual Skill versions, visual policies, and measured stage/framing features
used when building a deliverable, enabling read-only A/B board comparison against
legacy deliverables without modifying or re-rendering historical videos.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
from typing import Any

SCHEMA_ID = "sansheng-video/build-meta/v1"


def read_skill_version(skill_root: Path) -> dict[str, Any]:
    """Read `metadata.version` from SKILL.md and optional short git HEAD hash."""
    info: dict[str, Any] = {"name": skill_root.name, "version": None}
    md = skill_root / "SKILL.md"
    if md.is_file():
        txt = md.read_text(encoding="utf-8", errors="replace")[:2000]
        # The folder may be a worktree or a renamed clone; the frontmatter name is the identity.
        named = re.search(r"^name:\s*[\"']?([\w-]+)", txt, re.M)
        if named:
            info["name"] = named.group(1)
        m = re.search(r"^\s*version:\s*[\"']?([0-9]+\.[0-9]+\.[0-9]+(?:[-+][A-Za-z0-9.]+)?)[\"']?", txt, re.M)
        if m:
            info["version"] = m.group(1)
    try:
        proc = subprocess.run(
            ["git", "-C", str(skill_root), "rev-parse", "--short=12", "HEAD"],
            capture_output=True, text=True, timeout=5,
        )
        if proc.returncode == 0 and proc.stdout.strip():
            info["git"] = proc.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    return info


def file_sha256(path: Path) -> str | None:
    if not path.is_file():
        return None
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return "sha256:" + h.hexdigest()


def build_meta_payload(
    *,
    visual_rev: str,
    skill_roots: list[Path] | None = None,
    contracts: list[str] | None = None,
    features: dict[str, Any] | None = None,
    lighting_policy: str | None = None,
    framing_policy: str | None = None,
    diagram_engine: str | None = None,
    media_files: dict[str, Path] | None = None,
) -> dict[str, Any]:
    """Construct a neutral `sansheng-video/build-meta/v1` dictionary."""
    skills: dict[str, Any] = {}
    for root in (skill_roots or []):
        info = read_skill_version(Path(root))
        key = info.pop("name")
        skills[key] = info

    proof: dict[str, str] = {}
    for label, fpath in (media_files or {}).items():
        digest = file_sha256(Path(fpath))
        if digest:
            proof[label] = digest

    payload: dict[str, Any] = {
        "schema": SCHEMA_ID,
        "visual_rev": str(visual_rev or "").strip(),
        "contracts": list(contracts or []),
        "skill_versions": skills,
        "policies": {
            "lighting": lighting_policy or "neutral",
            "framing": framing_policy or "neutral",
            "diagram_engine": diagram_engine or "legacy",
        },
        "features": dict(features or {}),
        "built_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    if proof:
        payload["proof"] = proof
    return payload


def stamp_build_meta(out_path: Path, payload: dict[str, Any]) -> Path:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return out_path


def read_build_meta(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def classify_generation(meta: dict[str, Any] | None) -> dict[str, Any]:
    """Read-only classifier mapping `build_meta.json` (or absence) to an honest A/B badge."""
    if not isinstance(meta, dict) or not meta:
        return {
            "gen_id": "legacy",
            "label": "旧版 Skill",
            "detail": "历史成片未记录升级版构建戳（零返工冻结基线）",
            "source": "inferred",
            "hollow": False,
        }
    if meta.get("schema") != SCHEMA_ID and not meta.get("visual_rev"):
        return {
            "gen_id": "invalid",
            "label": "版本待核",
            "detail": "构建戳格式无法识别或缺少 visual_rev",
            "source": "stamped",
            "hollow": False,
        }

    policies = meta.get("policies") if isinstance(meta.get("policies"), dict) else {}
    feats = meta.get("features") if isinstance(meta.get("features"), dict) else {}
    sv = ((meta.get("skill_versions") or {}).get("sansheng-video") or {}).get("version") or ""
    lighting = str(policies.get("lighting") or meta.get("lighting_policy") or "neutral")
    diag = str(policies.get("diagram_engine") or meta.get("diagram_engine") or "legacy")
    stages = int(feats.get("stages") or feats.get("arc_scene_count") or 0)
    has_bright = lighting.startswith("bright_clear")
    has_stage = diag in ("stage_arc_v2", "explainer_kit_v1") or stages > 0

    ver_tag = f" v{sv}" if sv else ""
    if has_bright and has_stage:
        hollow = diag in ("stage_arc_v2", "explainer_kit_v1") and stages == 0
        return {
            "gen_id": "upgraded",
            "label": f"升级版 Skill{ver_tag}" + ("（未用舞台）" if hollow else ""),
            "detail": f"visual_rev={meta.get('visual_rev')} | 光影:{lighting} | 图解:{diag} (舞台={stages})",
            "source": "stamped",
            "hollow": hollow,
        }
    if has_bright or has_stage:
        part = "明亮宽景" if has_bright else "段落舞台图解"
        return {
            "gen_id": "partial",
            "label": f"升级版{ver_tag} · {part}",
            "detail": f"visual_rev={meta.get('visual_rev')} | 光影:{lighting} | 图解:{diag} (舞台={stages})",
            "source": "stamped",
            "hollow": False,
        }
    return {
        "gen_id": "legacy",
        "label": f"旧版 Skill{ver_tag}",
        "detail": f"visual_rev={meta.get('visual_rev') or 'legacy'} | 未启用新版光影或舞台契约",
        "source": "stamped",
        "hollow": False,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Stamp or inspect neutral sansheng-video/build-meta/v1 provenance.")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_st = sub.add_parser("stamp", help="Write build_meta.json.")
    p_st.add_argument("--out", required=True, type=Path)
    p_st.add_argument("--visual-rev", required=True)
    p_st.add_argument("--skill-root", action="append", default=[], type=Path)
    p_st.add_argument("--contract", action="append", default=[])
    p_st.add_argument("--lighting-policy", default="neutral")
    p_st.add_argument("--framing-policy", default="neutral")
    p_st.add_argument("--diagram-engine", default="legacy")
    p_st.add_argument("--features-json", default="{}")

    p_in = sub.add_parser("inspect", help="Classify a build_meta.json file (or missing path).")
    p_in.add_argument("path", type=Path)

    args = ap.parse_args(argv)
    if args.cmd == "stamp":
        feats = json.loads(args.features_json) if args.features_json else {}
        payload = build_meta_payload(
            visual_rev=args.visual_rev,
            skill_roots=args.skill_root,
            contracts=args.contract,
            features=feats,
            lighting_policy=args.lighting_policy,
            framing_policy=args.framing_policy,
            diagram_engine=args.diagram_engine,
        )
        stamp_build_meta(args.out, payload)
        print(json.dumps(payload, ensure_ascii=False))
        return 0

    meta = read_build_meta(args.path)
    print(json.dumps(classify_generation(meta), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
