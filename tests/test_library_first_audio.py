"""Profile library is the one selector; missing audio must stop the render instead of vanishing."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import svideo

TOOL = '''import json, sys
assert sys.argv[1] == "cue"
req = json.load(sys.stdin)
out = []
for c in req["cues"]:
    if c.get("brief") == "known":
        out.append({"status": "matched", "match_tier": "exact", "selected": {"asset_id": "a", "file_path": "a.wav"}, "candidates": []})
    else:
        out.append({"status": "gap", "candidates": [], "gap_receipt": {"reason": "needs_menu_review", "fallback_allowed": False}})
print(json.dumps({"protocol": 1, "results": out}))
'''


def make_profile(tmp_path, tool=TOOL, protocol=1):
    p = tmp_path / "profile"; p.mkdir()
    if tool is not None:
        (p / "lib.py").write_text(tool, encoding="utf-8")
    (p / "profile.json").write_text(json.dumps({"context_file": "context.md", "media_library": {"root": "/secret/root", "tool": "lib.py", "usage": "usage.md", "cue_protocol": protocol}}), encoding="utf-8")
    return str(p)


def test_plan_cues_go_to_profile_library(tmp_path):
    tool = svideo._discover_library_tool(make_profile(tmp_path))
    plan = {"project": "p", "audio_cues": [{"id": "m", "brief": "known"}, {"id": "x", "kind": "sfx", "brief": "odd"}, {"id": "s", "skip": True}]}
    res = svideo._resolve_plan_audio_cues(plan, None, tool)
    assert res["matched"] == 1 and [g["id"] for g in res["gaps"]] == ["x"]
    assert plan["audio_cues"][0]["resolved"]["asset_id"] == "a"
    assert plan["audio_cues"][1]["gap_receipt"]["fallback_allowed"] is False


def test_broken_or_missing_library_is_an_error_not_a_fallback(tmp_path):
    tool = svideo._discover_library_tool(make_profile(tmp_path, tool="raise SystemExit('boom')"))
    with pytest.raises(SystemExit, match="media library tool failed"):
        svideo._ask_library(tool, [{"brief": "known"}], "")
    other = tmp_path / "o"; other.mkdir()
    with pytest.raises(SystemExit, match="missing"):
        svideo._discover_library_tool(make_profile(other, tool=None))


def test_profiles_without_protocol_keep_generic_catalog(tmp_path):
    assert svideo._discover_library_tool(make_profile(tmp_path, protocol=None)) is None


def test_capabilities_tell_agents_what_to_read_without_leaking_paths(tmp_path):
    cap = svideo._load_setup_capabilities(make_profile(tmp_path))
    assert cap["read_before_sourcing"] == ["profile/context.md", "profile/usage.md"] and cap["audio_library"]["library_first"] is True
    assert "/secret/root" not in json.dumps(cap)


def test_unresolved_audio_is_listed(tmp_path):
    f = tmp_path / "a.wav"; f.write_bytes(b"x"); ok = {"file_path": str(f)}
    assert svideo._unresolved_audio([{"kind": "music", "resolved": ok}, {"kind": "sfx", "resolved": ok, "at_s": 1}, {"kind": "sfx", "skip": True}]) == []
    bad = svideo._unresolved_audio([{"id": "m"}, {"id": "s", "kind": "sfx", "resolved": ok}, {"id": "g", "kind": "sfx", "at_s": 0, "resolved": {"file_path": "/nope.wav"}}, {"id": "m2", "resolved": ok}])
    assert [b.split(":")[0] for b in bad] == ["m", "s", "g", "more than one music cue"]


def ff(*a):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *a], check=True)


def small_film(tmp_path):
    """Two rendered shots, narration, and one sound: the least that exercises `build` for real."""
    shots = []
    for i, color in enumerate(("steelblue", "seagreen")):
        f = tmp_path / f"s{i}.mp4"
        ff("-f", "lavfi", "-i", f"color=c={color}:s=320x180:r=30:d=3", "-pix_fmt", "yuv420p", str(f))
        shots.append({"text": f"shot {i}", "start": i * 2.0, "end": (i + 1) * 2.0, "brief": f"shot {i}", "file": f})
    n, s = tmp_path / "n.wav", tmp_path / "s.wav"
    ff("-f", "lavfi", "-i", "sine=f=300:d=3:r=48000", "-ac", "2", str(n))
    ff("-f", "lavfi", "-i", "sine=f=900:d=0.3:r=48000", "-ac", "2", str(s))
    plan = {
        "schema": svideo.pp.SCHEMA_ID, "project": "t", "editorial_policy": "auto_neutral", "region": "cn", "continuity_scope": "group", "automation": {},
        "clock": {"fps_num": 30, "fps_den": 1, "audio_hz": 48000, "duration_frames": 120}, "canvas": {"width": 320, "height": 180, "color_space": "bt709"},
        "shots": [{"id": f"s{i}", "range": [i * 60, (i + 1) * 60], "brief": x["brief"], "visual_intent": "context", "modality": "code_motion", "visual_mode": "code_motion", "truth_mode": "illustrative", "sound_mode": "supplement", "continuity_group": "g", "constraints": {},
                   "fulfillment": {"resolved_modality": "code_motion", "rights_tier": "R0", "license_id": "SelfRendered", "local_file": str(x["file"]), "source_in_s": 0.2}} for i, x in enumerate(shots)],
        "audio_cues": [],
    }
    return plan, n, s


def build(tmp_path, plan, narration):
    p = tmp_path / "plan.json"; p.write_text(json.dumps(plan), encoding="utf-8")
    out = tmp_path / "w" / "film.mp4"
    rc = svideo.main(["build", str(p), "--assemble", "--narration", str(narration), "--out-edl", str(tmp_path / "w" / "edl.json"), "--out-mp4", str(out)])
    return rc, out


def level(path, start, dur):
    log = subprocess.run(["ffmpeg", "-hide_banner", "-ss", str(start), "-t", str(dur), "-i", str(path), "-af", "volumedetect", "-f", "null", "-"], capture_output=True, text=True).stderr
    return float(log.split("mean_volume:")[1].split()[0])


def test_narration_and_sfx_survive_without_music(tmp_path, capsys):
    """Regression: with no music cue the build used to ship a silent film and report success."""
    plan, n, s = small_film(tmp_path)
    plan["audio_cues"] = [{"id": "ding", "kind": "sfx", "at_s": 3.4, "resolved": {"asset_id": "ding", "file_path": str(s), "sha256": svideo.rights._real_sha256(s), "rights_tier": "R0", "license_id": "Self"}}]
    rc, out = build(tmp_path, plan, n)
    assert rc == 0, capsys.readouterr().out
    assert level(out, 0.5, 2) > -40 and level(out, 3.4, 0.3) > -50


def test_build_refuses_when_a_cue_is_unresolved(tmp_path, capsys):
    plan, n, _ = small_film(tmp_path)
    plan["audio_cues"] = [{"id": "bgm", "kind": "music", "brief": "x"}]
    rc, out = build(tmp_path, plan, n)
    assert rc == 1 and not out.exists() and "bgm: unresolved" in capsys.readouterr().out


def pinned(s):
    return dict(id="step",kind="sfx",role="foley",asset_id="tick",locked=True,at_s=[.2,.75,1.3,1.85],
                resolved=dict(asset_id="tick",file_path=str(s),sha256=svideo.ae.sha(s),rights_tier="R0",license_id="Self"))


@pytest.mark.parametrize("at", [None, [], -1, [1,1], [True], [4], float("nan")])
def test_invalid_event_times(tmp_path, at):
    s = tmp_path/"s"; s.write_bytes(b"x")
    with pytest.raises(ValueError):
        svideo.ae.events([{**pinned(s),"at_s":at}],4)


def test_skip_and_lock(tmp_path):
    s = tmp_path/"s"; s.write_bytes(b"x")
    c = pinned(s)
    assert svideo.ae.events([dict(c,skip=True),dict(c,sound_mode="source")],4)==[]
    for key,value in [("asset_id","other"),("sha256","stale"),("role","narration")]:
        with pytest.raises(ValueError):
            svideo.ae.events([dict(c,**{key:value})],4)
    s.write_bytes(b"changed")
    with pytest.raises(ValueError):
        svideo.ae.events([c],4)


def test_four_events_without_voice_and_derived_mix(tmp_path):
    import compare_audio
    plan, n, s = small_film(tmp_path)
    c = pinned(s)
    plan["audio_cues"] = [c,dict(c,id="skip",skip=True)]
    p = tmp_path/"plan.json"; p.write_text(json.dumps(plan))
    out,edl = tmp_path/"result.mp4",tmp_path/"edl.json"
    assert not svideo.main(["build",str(p),"--assemble","--out-edl",str(edl),
                            "--out-mp4",str(out),"--stems-dir",str(tmp_path/"stems")])
    verify = ["verify","--plan",str(p),"--edl",str(edl),"--video",str(out)]
    assert not svideo.main(verify)
    receipt = json.loads(out.with_suffix(".mix.json").read_text())
    assert len(receipt["library_tracks"])==4
    assert all(level(out,t,.2)>-42 for t in c["at_s"])
    rerender = tmp_path/"other.mp4"
    plan["locked_stems"] = {"foley":receipt["stems"]["foley"]["sha256"]}
    p.write_text(json.dumps(plan))
    assert not svideo.main(["mix","--video",str(out),"--plan",str(p),"--out-mp4",str(rerender),
                            "--stems-dir",str(tmp_path/"new_stems")])
    assert json.loads(rerender.with_suffix(".mix.json").read_text())["source_audio"]=="preserve"
    comp = compare_audio.compare(n,out,0,2,tmp_path/"ab")
    assert abs(comp["clips"][0]["lufs"]-comp["clips"][1]["lufs"]) <= .3
    with pytest.raises(ValueError):
        compare_audio.compare(n,out,0,0,tmp_path/"bad")
    (tmp_path/"stems"/"foley.wav").write_bytes(b"changed")
    assert svideo.main(verify)==1
    c["at_s"][1] += .1
    p.write_text(json.dumps(plan))
    assert svideo.main(verify)==1


def test_fails_closed_if_library_revokes(tmp_path):
    _,_,s = small_film(tmp_path)
    c = pinned(s)
    c["resolved"]["library_usage"] = 1
    with pytest.raises(ValueError,match="no longer available"):
        svideo._live_library(dict(project="episode",audio_cues=[c]),make_profile(tmp_path))


def test_never_substitute_for_a_locked_cue(tmp_path):
    tool = svideo._discover_library_tool(make_profile(tmp_path))
    for pin in ("","different"):
        with pytest.raises(ValueError,match="locked"):
            svideo._resolve_plan_audio_cues(dict(audio_cues=[dict(brief="known",locked=True,asset_id=pin)]),None,tool)
