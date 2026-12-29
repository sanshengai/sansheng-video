"""Compile sound events once for mixing, cue locks and verification."""
import hashlib
import json
import math
from pathlib import Path


def skipped(c):
    return bool(c.get("skip") or c.get("sound_mode") in ("quiet", "source"))


def sha(path):
    with Path(path).open("rb") as f:
        h = hashlib.sha256()
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
        return h.hexdigest()


def events(cues, duration):
    tracks = []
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
        seen = set()
        for t in times:
            if type(t) not in (float,int) or not 0 <= t < duration or round(t*1000) in seen:
                raise ValueError("invalid, duplicate or out-of-range audio time")
            seen.add(round(t*1000))
            event = dict(asset_id=s["asset_id"], sha256=s["sha256"], file=s["file_path"],
                         kind=kind, role=role, at_s=t, locked=bool(c.get("locked")))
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
    if r.get("output_sha256") != sha(path) or r.get("library_tracks") != tracks:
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
