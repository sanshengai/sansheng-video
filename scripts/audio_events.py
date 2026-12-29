"""Compile sound events once for mixing, cue locks and verification."""
import hashlib
import json
import math
import re
from pathlib import Path


def skipped(c):
    return bool(c.get("skip") or c.get("sound_mode") in ("quiet", "source"))


def sha(path):
    with Path(path).open("rb") as f:
        h = hashlib.sha256()
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
        return h.hexdigest()


def require_clearance(live):
    """A commercial proof must come from the configured library, not the plan."""
    license_id = str(live.get("license_id") or "").strip().lower()
    source = str(live.get("source_page") or "").strip()
    if (live.get("commercial_checked") is not True or live.get("rights_tier") not in ("R0","R1","R2")
            or not license_id or not source or not str(live.get("creator") or "").strip()
            or re.search(r"所有者授权|限定授权|非商用|禁止商用|不可商用|待核|未核|仅供|仅限|by[- ]?(nc|nd|sa)|non.?commercial|unknown|unverified|pending",license_id)):
        raise ValueError("commercial license not verified by catalog")
    if license_id == "soundimage" and live.get("attribution_placement") != "on_screen":
        raise ValueError("missing on-screen attribution")
    if (license_id in ("cc by 4.0","by","soundimage") or live.get("credit")
            or live.get("attribution_required") or live.get("attribution_placement") not in (None,"none")):
        if not str(live.get("credit") or "").strip() or live.get("attribution_placement") not in ("credits","on_screen"):
            raise ValueError("missing attribution proof")


def file_origin(sel, project):
    """A local, hash-bound receipt may describe provenance. It cannot grant commercial use."""
    origin = dict(origin_kind="unknown", ai_generated=None, library_added_at=None, origin_evidence=None)
    sidecar = Path(str(sel["file_path"]) + ".source.json")
    if not sidecar.is_file():
        return origin
    proof = json.loads(sidecar.read_text(encoding="utf8"))
    if (proof.get("output_sha256") != sel["sha256"] or not project
            or proof.get("project") != project or proof.get("asset_id") != sel["asset_id"]):
        return origin
    if proof.get("origin_kind") == "generated" and proof.get("engine") and proof.get("generated_at"):
        origin["origin_kind"] = "generated"
    elif (proof.get("origin_kind") == "external" and proof.get("source_page")
          and proof["source_page"] == sel.get("source_page") and proof.get("license") == sel.get("license_id")
          and proof.get("creator") and proof["creator"] == sel.get("creator")):
        origin["origin_kind"] = "external"
    else:
        return origin
    origin.update(origin_evidence=sha(sidecar), ai_generated=proof.get("ai_generated")
                  if type(proof.get("ai_generated")) is bool else None)
    return origin


def events(cues, duration):
    tracks = []
    placements = set()
    sources = {}
    for c in cues:
        if skipped(c):
            continue
        s = c["resolved"]
        kind = c.get("kind", "music")
        role = c.get("role", "design" if kind == "sfx" else kind)
        if (kind, role) not in (("sfx","design"), ("sfx","foley"), ("music","music"), ("ambience","ambience")):
            raise ValueError("invalid audio kind or role")
        if c.get("locked") and (not c.get("asset_id") or c["asset_id"] != s["asset_id"]):
            raise ValueError("locked cue requires the original asset_id")
        if c.get("sha256") and c["sha256"] != s["sha256"]:
            raise ValueError("locked audio hash changed")
        if sha(s["file_path"]) != s["sha256"] or s.get("unreviewed") or s.get("rights_tier") == "R4":
            raise ValueError("audio missing, unreviewed, restricted or changed")
        at = c.get("at_s", 0 if kind == "music" else None)
        times = at if isinstance(at, list) else [at]
        if not times or (kind == "music" and times != [0]):
            raise ValueError("empty event list or unsupported music offset")
        if sources.setdefault(s["asset_id"], s["sha256"]) != s["sha256"]:
            raise ValueError("audio asset ID points to different recordings")
        for t in times:
            if type(t) not in (float,int) or not 0 <= t < duration or (s["sha256"], round(t*1000)) in placements:
                raise ValueError("invalid, duplicate or out-of-range audio time")
            placements.add((s["sha256"], round(t*1000)))
            event = dict(asset_id=s["asset_id"], sha256=s["sha256"], file=s["file_path"],
                         kind=kind, role=role, at_s=t, locked=bool(c.get("locked")))
            event.update(project=s.get("usage_project"), origin_kind=s.get("origin_kind","unknown"), ai_generated=s.get("ai_generated"),
                         library_added_at=s.get("library_added_at"), origin_evidence=s.get("origin_evidence"),
                         in_library=s.get("library_usage")==1)
            if kind != "music":
                event.update(gain_db=float(c.get("gain_db", -6)),
                             trim_onset_ms=float((s.get("transient_ms") or {}).get("onset_ms") or 0),
                             duck_db=float(c.get("duck_db", {"foley":2, "design":3, "ambience":4}[role])))
                if not all(math.isfinite(event[k]) for k in ("gain_db","trim_onset_ms","duck_db")):
                    raise ValueError("invalid audio gain or trim")
            tracks.append(event)
    return tracks


def check_mix(path, tracks):
    r = json.loads(path.with_suffix(".mix.json").read_text(encoding="utf-8"))
    if r.get("output_sha256") != sha(path) or r.get("audio_tracks") != tracks or (
            r.get("library_tracks") != [t for t in tracks if t["in_library"]]):
        raise ValueError("audio receipt differs from film or event plan")
    for event in tracks:
        if r.get("inputs",{}).get(event["file"]) != event["sha256"]:
            raise ValueError("unbound source")
    keys = ("file", "at_s", "gain_db", "trim_onset_ms", "role", "duck_db")
    effects = [{**{k:e[k] for k in keys}, "file":str(Path(e["file"]).resolve())}
               for e in tracks if e["kind"]!="music"]
    if effects != r.get("sfx_cues"):
        raise ValueError("mixed events differ from plan")
    if any(sha(s["file"]) != s["sha256"] for s in r.get("stems", {}).values()):
        raise ValueError("stem changed")
    return r
