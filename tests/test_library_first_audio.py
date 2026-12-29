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
    assert not svideo.main([*verify,"--ledger",str(tmp_path/"source-ledger.json")])
    receipt = json.loads(out.with_suffix(".mix.json").read_text())
    assert len(receipt["audio_tracks"])==4 and receipt["library_tracks"]==[]
    assert {t["origin_kind"] for t in receipt["audio_tracks"]} == {"unknown"}
    assert all(level(out,t,.2)>-42 for t in c["at_s"])
    rerender = tmp_path/"other.mp4"
    plan["locked_stems"] = {"foley":receipt["stems"]["foley"]["sha256"]}
    p.write_text(json.dumps(plan))
    with pytest.raises(ValueError, match="mix receipt"):
        svideo.main(["mix","--video",str(out),"--plan",str(p),"--out-mp4",str(rerender)])
    assert not svideo.main(["mix","--source-audio","replace","--video",str(out),"--plan",str(p),"--out-mp4",str(rerender),
                            "--stems-dir",str(tmp_path/"new_stems")])
    assert json.loads(rerender.with_suffix(".mix.json").read_text())["source_audio"]=="replace"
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


def test_commercial_checks_every_source_against_live_record(tmp_path,monkeypatch):
    path = tmp_path/"hit.wav"
    path.write_bytes(b"sfx")
    cue = pinned(path)
    live = dict(cue["resolved"],license_id="CC BY 4.0",rights_tier="R2",creator="tester",
                credit="Tester / click / CC BY 4.0",attribution_required=True,attribution_placement="credits",
                source_page="https://example.com/click",commercial_checked=True)
    plan = dict(project="show/03",commercial=True,audio_cues=[cue])
    monkeypatch.setattr(svideo,"_discover_library_tool",lambda _:None)
    with pytest.raises(ValueError):
        svideo._live_library(plan,None)
    monkeypatch.setattr(svideo,"_discover_library_tool",lambda _:path)
    def lookup(tool,requests,project):
        assert requests[0]["commercial"] and requests[0]["lookup_only"] and project=="show/03"
        return [dict(status="matched",selected=live)]
    monkeypatch.setattr(svideo,"_ask_library",lookup)
    for k in ("asset_id","sha256","file_path","source_page","creator","credit","license_id","attribution_placement"):
        cue["resolved"] = dict(live,**{k:"changed"})
        with pytest.raises(ValueError):
            svideo._live_library(plan,None)
    for change in (dict(license_id="所有者授权"),dict(creator=""),dict(credit=""),dict(commercial_checked=False)):
        with pytest.raises(ValueError):
            svideo.ae.require_clearance(dict(live,**change))
    cue["resolved"] = dict(live)
    svideo._live_library(plan,None)
    assert cue["resolved"]["usage_project"]=="show/03"
    cue["resolved"].pop("library_usage")
    monkeypatch.setattr(svideo,"_ask_library",lambda *args:[dict(status="gap",known_asset=True)])
    with pytest.raises(ValueError):
        svideo._live_library(plan,None)


def test_local_origin_requires_bound_receipt(tmp_path):
    sound = tmp_path/"sample.wav"
    sound.write_bytes(b"sample")
    sel = pinned(sound)["resolved"]
    assert svideo.ae.file_origin(sel,"demo")["origin_kind"]=="unknown"
    proof = dict(origin_kind="generated",project="demo",asset_id="tick",
                 output_sha256=sel["sha256"],ai_generated=True,engine="test",generated_at="2026-01-01T00:00Z")
    sidecar = tmp_path/"sample.wav.source.json"
    sidecar.write_text(json.dumps(proof))
    assert svideo.ae.file_origin(sel,"demo")["ai_generated"] is True
    for wrong in (dict(output_sha256="bad"),dict(project="demo/01"),dict(asset_id="other"),dict(engine="")):
        sidecar.write_text(json.dumps(dict(proof,**wrong)))
        assert svideo.ae.file_origin(sel,"demo")["origin_kind"]=="unknown"
    sel.update(source_page="https://example.com/work",creator="artist")
    sidecar.write_text(json.dumps(dict(proof,origin_kind="external",creator="artist",
                                       license="Self",source_page=sel["source_page"],ai_generated=False)))
    assert svideo.ae.file_origin(sel,"demo")["origin_kind"]=="external"


def test_static_catalog_cannot_clear_commercial_cue(tmp_path):
    plan = {"audio_cues": [{"kind": "sfx"}, {"commercial": True}]}
    assert svideo._needs_commercial_library(plan)
    assert not svideo._needs_commercial_library({"audio_cues": []})
    with pytest.raises(ValueError, match="commercial"):
        svideo._resolve_plan_audio_cues(plan, tmp_path/"untrusted.json")


def test_repeat_anonymous_cue_one_source_and_two_placements(tmp_path):
    plan, n, s = small_film(tmp_path)
    c = pinned(s)
    c.pop("id")
    plan["audio_cues"] = [dict(c, at_s=0.5), dict(c, at_s=1.8)]
    path = tmp_path / "in.json"
    out = tmp_path / "out.mp4"
    path.write_text(json.dumps(plan))
    assert not svideo.main(["build", str(path), "--assemble", "--out-edl", str(tmp_path/"edl.json"),
                            "--out-mp4", str(out)])
    ledger = tmp_path/"source-ledger.json"
    audio = [e for e in json.loads(ledger.read_text())["entries"] if e.get("media_kind")=="audio"]
    assert len(audio)==1 and audio[0]["source_asset_id"]=="tick"
    assert [e["at_s"] for e in json.loads(out.with_suffix(".mix.json").read_text())["audio_tracks"]]==[.5,1.8]
    assert not svideo.main(["verify","--plan",str(path),"--video",str(out),"--ledger",str(ledger)])
    with pytest.raises(ValueError, match="duplicate"):
        svideo.ae.events([dict(c,at_s=.5),dict(c,at_s=[.5,1.8])],4)
    plan["audio_cues"][1]["resolved"] = dict(c["resolved"],license_id="other")
    assert not svideo.rights.enforce_plan_rights(plan)["ok"]
    plan["audio_cues"] = [dict(c, id="same", at_s=t) for t in (.5,1.8)]
    assert not svideo.rights.enforce_plan_rights(plan)["ok"]


def test_audio_disclosure_explains_action_without_claiming_it(tmp_path):
    plan, n, s = small_film(tmp_path)
    cue = pinned(s)
    cue["resolved"]["ai_generated"] = True
    plan.update(audio_cues=[cue], ai_disclosure_embedded="false")
    result = svideo.rights.enforce_plan_rights(plan)
    assert not result["ok"] and "片尾" in str(result["errors"])
    assert plan["ai_disclosure_embedded"]=="false"
    plan["ai_disclosure_embedded"] = True
    assert svideo.rights.enforce_plan_rights(plan)["ok"]
