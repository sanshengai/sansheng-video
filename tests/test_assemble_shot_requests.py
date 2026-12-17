import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import assemble_shot_requests as asr

LOCKS = {
    "style": {"default": "STYLE-A"},
    "characters": {"girl": "GIRL-LOCK"},
    "worlds": {"field": "FIELD-LOCK", "house": "HOUSE-LOCK"},
    "format": "FMT", "music": {"calm": "MUSIC-LOCK"},
    "voice": "no dialogue.", "mix": "MIX", "continuity": "KEEP",
}


def shot(**kw):
    base = {"id": "S01", "segment": "field", "first_frame": "ff", "action": ["a", "b", "c"],
            "camera": "cam", "ambient": "amb", "end_state": "end", "music_dynamic": "swell",
            "ambience": "wind", "foley": "none", "characters": ["girl"]}
    base.update(kw)
    return base


def table(tmp_path, shots, segments=None):
    p = tmp_path / "t.json"
    p.write_text(json.dumps({"locks": LOCKS, "segments": segments or {"field": {"world": "field", "music": "calm"}},
                             "shots": shots}))
    return p


def test_request_repeats_locks_verbatim_and_drops_none_foley(tmp_path):
    data = asr.load(table(tmp_path, [shot(), shot(id="S02", world="house")]))
    a, b = (asr.request(s, LOCKS, data["segments"]) for s in data["shots"])
    for text in (a, b):
        assert "STYLE: STYLE-A" in text and "CHARACTER GIRL: GIRL-LOCK" in text
        assert f"Music: {asr.MUSIC_NONE}" in text and "Foley" not in text
    assert "WORLD: FIELD-LOCK" in a and "WORLD: HOUSE-LOCK" in b
    assert "0-3s a / 3-7s b / 7-10s c" in a


def test_cast_lock_opens_request_and_closes_end_state(tmp_path):
    locks = dict(LOCKS, names={"girl": "HEHE"})
    text = asr.request(shot(extras=["one old woman"]), locks, {"field": {"world": "field"}})
    assert text.startswith("CAST: EXACTLY 2 CHARACTERS, NO DUPLICATES: HEHE, one old woman. No other people.")
    assert "END STATE (10s): end. Exactly 2 characters in frame: HEHE, one old woman." in text
    empty = asr.request(shot(characters=[]), LOCKS, {"field": {"world": "field"}})
    assert empty.startswith("CAST: NO PEOPLE IN FRAME") and "CONTINUITY" not in empty


def test_native_music_mode_uses_segment_lock_and_requires_dynamic(tmp_path):
    locks = dict(LOCKS, native_music=True)
    text = asr.request(shot(), locks, {"field": {"world": "field", "music": "calm"}})
    assert "Music: MUSIC-LOCK; swell" in text
    p = tmp_path / "n.json"
    p.write_text(json.dumps({"locks": locks, "segments": {"field": {"world": "field", "music": "calm"}},
                             "shots": [shot(music_dynamic="")]}))
    with pytest.raises(ValueError, match="music_dynamic"):
        asr.load(p)


def test_references_are_bound_to_roles_in_order(tmp_path):
    locks = dict(LOCKS, refs={"kf": {"file": "k.png", "use": "first frame"}, "girl": {"file": "g.png", "use": "identity only"}})
    text = asr.request(shot(refs=["kf", "girl"]), locks, {"field": {"world": "field"}})
    assert "REFERENCES: image 1 = kf (first frame); image 2 = girl (identity only)" in text


@pytest.mark.parametrize("bad, message", [
    ({"world": "missing"}, "场景锁"),
    ({"characters": ["ghost"]}, "角色锁"),
    ({"action": ["only one"]}, "action"),
    ({"camera": ""}, "缺字段"),
    ({"refs": ["nope"]}, "参考图"),
])
def test_load_rejects_broken_references(tmp_path, bad, message):
    with pytest.raises(ValueError, match=message):
        asr.load(table(tmp_path, [shot(**bad)]))


def test_load_rejects_duplicate_ids(tmp_path):
    with pytest.raises(ValueError, match="重复"):
        asr.load(table(tmp_path, [shot(), shot()]))


def test_batch_file_lists_references_once_in_order(tmp_path):
    locks = dict(LOCKS, refs={"girl": {"file": "g.png", "use": "identity"}, "field": {"file": "f.png", "use": "scene"}})
    p = tmp_path / "t.json"
    p.write_text(json.dumps({"locks": locks, "segments": {"field": {"world": "field", "music": "calm"}},
                             "shots": [shot(refs=["girl", "field"], batch="B1"), shot(id="S02", refs=["field"], batch="B1")]}))
    out = tmp_path / "out"
    sys.argv = ["x", str(p), "--out", str(out), "--profile", "legacy"]
    asr.main()
    text = (out / "B1.txt").read_text()
    assert text.startswith("REFERENCES (attach in this order):\n- girl: g.png | identity\n- field: f.png | scene\n")
    assert "===== S02 (?s) refs: field =====" in text

    # Default CLI profile is now modern i2v-continuous (no 15-block STYLE/WORLD wall)
    out_def = tmp_path / "out_default"
    sys.argv = ["x", str(p), "--out", str(out_def)]
    asr.main()
    def_text = (out_def / "B1.txt").read_text()
    assert "STYLE:" not in def_text and "WORLD:" not in def_text
    assert "Exact start image as frame 1" in def_text



def test_distilled_muse_i2v_profiles_omit_style_world_and_cuts_to(tmp_path):
    locks = dict(LOCKS, names={"girl": "MINA"}, video_characters={"girl": "girl in blue overalls, red ribbon"})
    s_still = shot(
        id="S10",
        first_frame="standing left of well",
        action="",
        camera="Locked-off tripod medium shot, zero pan, tilt, zoom or dolly",
        ambient="hair and grass stirring lightly",
        end_state="",
        ambience="soft evening wind",
        foley="none",
        next="next shot starts inside the well",
        indoor=False,
    )
    still_txt = asr.compile_request(s_still, locks, {"field": {"world": "field"}}, profile="muse-i2v-still")
    assert still_txt.startswith("Ref Lock: Exact start image as frame 1")
    assert "MINA (girl in blue overalls, red ribbon)" in still_txt
    assert "0-10s all figures hold exact start poses" in still_txt
    assert "CUTS TO" not in still_txt and "STYLE:" not in still_txt and "WORLD:" not in still_txt and "FIELD-LOCK" not in still_txt
    assert "no music, no speech, no human vocalizations" in still_txt

    s_act = shot(
        id="S11",
        first_frame="leaning over well rim",
        action=["MINA lowers the red spool gently", "holds the lowered hand still"],
        camera="Slow steady dolly-in (~15% scale increase) 0-4s, stops and holds 4-10s",
        ambient="leaves drifting across lane",
        end_state="hand steady over rim",
        ambience="light wind",
        foley="rope creak at 2s",
        next="next shot inside well",
    )
    act_txt = asr.compile_request(s_act, locks, {"field": {"world": "field"}}, profile="muse-i2v-action")
    assert "Timeline: 0-4s MINA lowers the red spool gently; 4-10s hand steady over rim." in act_txt
    assert "CUTS TO" not in act_txt


def test_grok_r2v_rejects_slow_and_cli_lint_blocks_conflicts(tmp_path):
    s_slow = shot(
        id="G01",
        camera="Slow push-in toward desk",
        action="walks forward",
        end_state="stops at desk",
        dialogue="MINA: Good morning.",
    )
    with pytest.raises(ValueError, match="slow"):
        asr.compile_request(s_slow, LOCKS, {"field": {"world": "field"}}, profile="grok-r2v")

    bad_shot = shot(
        id="B01",
        camera="Locked-off tripod medium shot",
        action="Slow push-in while riders gallop away",
        end_state="empty road",
        ambience="wind",
        foley="none",
    )
    p = table(tmp_path, [bad_shot])
    out = tmp_path / "lint_out"
    sys.argv = ["x", str(p), "--out", str(out), "--profile", "muse-i2v-action", "--lint"]
    with pytest.raises(SystemExit) as exc:
        asr.main()
    assert exc.value.code == 1


def test_structured_style_splits_keyframe_composition_from_video_motion():
    structured_locks = dict(
        LOCKS,
        style={
            "default": {
                "anchor": "Oriental historical realism",
                "light": "Directional warm oil-lamp side light with cool ambient shadows",
                "color": "Restrained low-saturation earth and indigo",
                "texture": "Subtle 35mm film grain and light airborne dust",
                "composition": "35mm medium framing with timber pillar foreground frame",
                "motion": "Measured steady camera motion",
                "mood": "Quiet historical tension",
            }
        },
        names={"girl": "MINA"},
        video_characters={"girl": "young woman in blue linen coat"},
    )
    s = shot(
        id="S20",
        first_frame="MINA stands beside a timber table inside a lamplit hall",
        camera="Single slow dolly-in from frame 1 through second 10, even pace",
        action=["MINA gently places the sealed letter on the table"],
        ambient="oil lamp flame swaying softly in draft",
        end_state="hand resting beside letter",
        ambience="quiet indoor room tone",
        foley="soft paper contact",
    )
    kf = asr.compile_request(s, structured_locks, {"field": {"world": "field"}}, profile="keyframe")
    assert "timber pillar foreground frame" in kf
    assert "Subtle 35mm film grain" in kf
    assert "Measured steady camera motion" not in kf

    t2v = asr.compile_request(s, structured_locks, {"field": {"world": "field"}}, profile="muse-t2v")
    assert "timber pillar foreground frame" not in t2v
    assert "Measured steady camera motion" in t2v

    cont = asr.compile_request(s, structured_locks, {"field": {"world": "field"}}, profile="muse-i2v-continuous")
    assert "keep scene, subjects and lighting consistent" in cont
    assert "keep exact composition" not in cont
    assert "0-7s starting at frame 1" in cont
    assert asr.lint_shot_prompt(
        asr.shot_dict_for_lint(s, structured_locks, {"field": {"world": "field"}}, profile="muse-i2v-continuous"),
        mode="i2v-continuous",
    ) == []


def test_omni_ref_profile_compiles_depth_video_numbered_refs_and_lints_brand_leak():
    omni_locks = dict(
        LOCKS,
        depth_video="depth_ref.mp4",
        forbidden_source_terms=["SourceBrandX"],
        refs={
            "flask": {"file": "flask.png", "use": "replacement product"},
            "hand": {"file": "hand.png", "use": "presenter hand"},
        },
    )
    s_clean = shot(
        id="O01",
        first_frame="Ceramic flask (@image1) on timber table with presenter hand (@image2)",
        camera="Slow push-in from frame 1",
        action=["hand turns lid steadily"],
        ambient="light airborne dust",
        end_state="lid rests beside flask",
        ambience="quiet room tone",
        foley="soft ceramic tap",
        refs=["flask", "hand"],
        keep_source_slots=["Scene & Surface", "Lighting"],
    )
    compiled = asr.compile_request(s_clean, omni_locks, {"field": {"world": "field"}}, profile="omni-ref")
    assert "Video Ref: depth_ref.mp4" in compiled
    assert "@image1 = flask (replacement product); @image2 = hand (presenter hand)" in compiled
    assert "Keep from source reference: Scene & Surface, Lighting." in compiled
    assert asr.lint_shot_prompt(
        asr.shot_dict_for_lint(s_clean, omni_locks, {"field": {"world": "field"}}, profile="omni-ref"),
        mode="omni-ref",
    ) == []

    s_leaked = dict(s_clean, first_frame="Bottle with SourceBrandX logo (@image1) and hand (@image2)")
    leaked_issues = asr.lint_shot_prompt(
        asr.shot_dict_for_lint(s_leaked, omni_locks, {"field": {"world": "field"}}, profile="omni-ref"),
        mode="omni-ref",
    )
    assert "source_brand_leak" in {x["code"] for x in leaked_issues}


def test_flow_profiles_compile_and_lint_clean_vs_violations():
    flow_locks = dict(
        LOCKS,
        flow_model="omni-1.2",
        names={"girl": "MINA"},
        video_characters={"girl": "plain navy cardigan, dark hair"},
        refs={"room": {"file": "room_wide.png", "use": "environment geometry"}},
    )
    s_i2v = shot(
        id="FL01",
        first_frame="water droplet floating inside bright lab bay",
        end_frame="droplet_end.png",
        camera="Slow steady push-in, full-frame edge to edge",
        action=["droplet oscillates gently in microgravity"],
        ambient="soft instrument indicators steady",
        end_state="droplet centered in frame",
        ambience="quiet cabin hum",
        foley="none",
        characters=[],
    )
    compiled_i2v = asr.compile_request(s_i2v, flow_locks, {"field": {"world": "field"}}, profile="flow-i2v")
    assert "Start frame locked as frame 1; end frame locked to droplet_end.png" in compiled_i2v
    assert "Full-frame edge to edge" in compiled_i2v
    assert asr.lint_shot_prompt(
        asr.shot_dict_for_lint(s_i2v, flow_locks, {"field": {"world": "field"}}, profile="flow-i2v"),
        mode="flow-i2v",
    ) == []

    # flow-i2v with character_entities must fail lint
    bad_i2v = dict(s_i2v, character_entities=["Mina"])
    bad_codes = {
        x["code"]
        for x in asr.lint_shot_prompt(
            asr.shot_dict_for_lint(bad_i2v, flow_locks, {"field": {"world": "field"}}, profile="flow-i2v"),
            mode="flow-i2v",
        )
    }
    assert "flow_i2v_entity_forbidden" in bad_codes

    # flow-r2v clean shot with 1 entity + 1 room plate + colon dialogue passes
    s_r2v = shot(
        id="FL02",
        first_frame="bright workshop bench on left, glass window on right",
        camera="Medium shot, steady tripod hold",
        action=["MINA raises the glass prism steadily"],
        ambient="light dust drifting in sunlit air",
        end_state="prism held steady in beam",
        ambience="quiet indoor room tone",
        foley="soft glass touch",
        dialogue="MINA says: Notice how the angle bends the beam",
        character_entities=["Mina"],
        refs=["room"],
    )
    compiled_r2v = asr.compile_request(s_r2v, flow_locks, {"field": {"world": "field"}}, profile="flow-r2v")
    assert "Character Entity: @Mina." in compiled_r2v
    assert "Image Refs: room (environment geometry)." in compiled_r2v
    assert "Dialogue: MINA says: Notice how the angle bends the beam" in compiled_r2v
    assert asr.lint_shot_prompt(
        asr.shot_dict_for_lint(s_r2v, flow_locks, {"field": {"world": "field"}}, profile="flow-r2v"),
        mode="flow-r2v",
    ) == []

    # flow-r2v with minor word must fail lint
    bad_r2v = dict(s_r2v, first_frame="a 14-year-old middle school student at the bench")
    r2v_codes = {
        x["code"]
        for x in asr.lint_shot_prompt(
            asr.shot_dict_for_lint(bad_r2v, flow_locks, {"field": {"world": "field"}}, profile="flow-r2v"),
            mode="flow-r2v",
        )
    }
    assert "flow_age_or_minor_term" in r2v_codes


def test_per_shot_multi_backend_switching_manifest_and_capability_guard(tmp_path):
    locks = dict(
        LOCKS,
        names={"girl": "MINA"},
        video_characters={"girl": "plain navy cardigan, dark hair"},
    )
    # Mix all 3 backends in ONE episode shots.json: Flow dialogue + Muse silent B-roll + Grok dialogue fallback
    s_flow = shot(
        id="M01",
        seconds=6,
        backend="flow",
        first_frame="bright sunlit desk with glass prism",
        camera="Steady medium shot, full-frame edge to edge",
        action=["MINA tilts the glass prism gently"],
        ambient="light dust drifting in sunlit air",
        end_state="prism held steady",
        ambience="quiet indoor room tone",
        foley="soft glass touch",
        dialogue="MINA says: Notice the angle change",
        batch="E1",
    )
    s_muse = shot(
        id="M02",
        seconds=8,
        profile="muse-i2v-continuous",
        first_frame="sunlit courtyard trees swaying softly",
        camera="Steady gentle dolly-in from frame 1",
        action=["leaves drift across stone path"],
        ambient="morning breeze stirring leaves",
        end_state="calm courtyard framing",
        ambience="soft outdoor breeze",
        foley="none",
        characters=[],
        batch="E1",
    )
    s_grok = shot(
        id="M03",
        seconds=5,
        backend="grok",
        first_frame="MINA standing beside chalkboard",
        camera="Steady medium close-up, even framing",
        action=["MINA points cleanly at the diagram"],
        ambient="quiet classroom air",
        end_state="arm lowered calmly",
        ambience="quiet classroom tone",
        foley="none",
        dialogue="MINA: Look at the second line.",
        batch="E1",
    )
    p = tmp_path / "mixed.json"
    p.write_text(
        json.dumps({"locks": locks, "segments": {"field": {"world": "field", "music": "calm"}}, "shots": [s_flow, s_muse, s_grok]}),
        encoding="utf-8",
    )
    out = tmp_path / "out_mixed"
    manifest_path = tmp_path / "out_mixed/dispatch.json"
    sys.argv = [
        "x", str(p), "--out", str(out), "--profile", "flow-i2v", "--lint", "--manifest-json", str(manifest_path),
    ]
    asr.main()

    txt = (out / "E1.txt").read_text(encoding="utf-8")
    assert "===== M01 (6s) =====" in txt
    assert "===== M02 (8s) [profile: muse-i2v-continuous] =====" in txt
    assert "===== M03 (5s) [profile: grok-r2v] =====" in txt
    assert "Start frame locked as frame 1" in txt
    assert "Exact start image as frame 1" in txt
    assert "CAST: EXACTLY 1 CHARACTER" in txt

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert [(r["id"], r["profile"], r["backend_family"], r["has_dialogue"]) for r in manifest] == [
        ("M01", "flow-i2v", "flow", True),
        ("M02", "muse-i2v-continuous", "muse", False),
        ("M03", "grok-r2v", "grok", True),
    ]
    assert manifest[0]["expected_output"] == "raw/M01/v1/video.mp4"

    # Empty input check on capability guard
    assert asr.check_backend_capability({}, "muse-i2v-continuous") == []

    # Counterexample 1: routing a dialogue shot to silent-only Muse backend is blocked by --lint
    bad_dialogue_muse = dict(s_flow, id="M04", backend="muse")
    p_bad = tmp_path / "bad_cap.json"
    p_bad.write_text(
        json.dumps({"locks": locks, "segments": {"field": {"world": "field", "music": "calm"}}, "shots": [bad_dialogue_muse]}),
        encoding="utf-8",
    )
    sys.argv = ["x", str(p_bad), "--out", str(tmp_path / "out_bad"), "--profile", "flow-i2v", "--lint"]
    with pytest.raises(SystemExit) as exc:
        asr.main()
    assert exc.value.code == 1

    # Counterexample 2: unknown per-shot backend alias raises ValueError on load()
    bad_alias = dict(s_flow, id="M05", backend="unknown-engine")
    p_unk = tmp_path / "bad_alias.json"
    p_unk.write_text(
        json.dumps({"locks": locks, "segments": {"field": {"world": "field", "music": "calm"}}, "shots": [bad_alias]}),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="未知编译 profile"):
        asr.load(p_unk, profile="flow-i2v")


def test_unit_flag_enforces_whole_unit_pin_before_shots_filter_and_openweights_i2v(tmp_path):
    import unitctl

    udir = tmp_path / "unit_ep"
    unitctl.pin_unit(udir, unit_id="ep120", mode="exclusive", family="openweights-h3")
    s1 = shot(
        id="H01",
        first_frame="droplet resting on lotus leaf",
        camera="Locked-off macro tripod shot",
        action=["droplet rolls gently across leaf surface"],
        ambient="subtle leaf sway",
        end_state="droplet balanced near center",
        ambience="soft garden air",
        foley="light water roll",
        characters=[],
    )
    s2_bad_backend = dict(s1, id="H02", backend="muse")
    p_mix = table(tmp_path, [s1, s2_bad_backend])

    # Even when --shots H01 only requests the clean shot, Gate 1 validates ALL shots in table and blocks mixing!
    sys.argv = [
        "x", str(p_mix), "--out", str(tmp_path / "out_mix"),
        "--profile", "openweights-i2v", "--unit", str(udir), "--shots", "H01", "--lint",
    ]
    with pytest.raises(SystemExit) as exc:
        asr.main()
    assert exc.value.code == 1

    # Dialogue shot on openweights-i2v must be blocked by unit gate
    s_dlg = dict(s1, id="H03", dialogue="MINA says: Look closely.")
    p_dlg = table(tmp_path, [s_dlg])
    sys.argv = [
        "x", str(p_dlg), "--out", str(tmp_path / "out_dlg"),
        "--profile", "openweights-i2v", "--unit", str(udir), "--lint",
    ]
    with pytest.raises(SystemExit) as exc2:
        asr.main()
    assert exc2.value.code == 1

    # Clean pure openweights-i2v unit passes and writes video-request/v1 metadata to manifest
    p_ok = table(tmp_path, [s1])
    manifest_path = tmp_path / "out_ok/dispatch.json"
    sys.argv = [
        "x", str(p_ok), "--out", str(tmp_path / "out_ok"),
        "--profile", "openweights-i2v", "--unit", str(udir), "--lint", "--manifest-json", str(manifest_path),
    ]
    asr.main()
    rows = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert len(rows) == 1
    assert rows[0]["schema"] == "sansheng-video/video-request/v1"
    assert rows[0]["unit_id"] == "ep120"
    assert rows[0]["family"] == "openweights-h3"
    assert rows[0]["binding_hash"].startswith("sha256:")
    assert rows[0]["request_hash"].startswith("sha256:")


def test_openweights_h3_three_section_prompt_and_fl2v_ref2va_metadata(tmp_path):
    locks = dict(
        LOCKS,
        refs={
            "char_a": {"file": "refs/char_a.png", "use": "identity only"},
            "char_b": {"file": "refs/char_b.png", "use": "identity only"},
        },
    )
    s_h3 = shot(
        id="H10",
        backend="openweights-h3",
        first_frame="courtyard gateway under warm afternoon sunlight",
        end_frame="frames/H10_end.png",
        refs=["char_a", "char_b"],
        depth_video="ctrl/H10_depth.mp4",
        camera="Slow gentle push-in",
        action=["two figures walk steadily through the wooden gateway"],
        ambient="bamboo leaves swaying gently",
        end_state="both figures framed in medium shot inside the courtyard",
        ambience="quiet courtyard air and distant bird calls",
        foley="soft footsteps on stone flagstones",
        characters=[],
    )
    p = tmp_path / "t_h3.json"
    p.write_text(
        json.dumps({"locks": locks, "segments": {"field": {"world": "field", "music": "calm"}}, "shots": [s_h3]}),
        encoding="utf-8",
    )
    manifest_path = tmp_path / "out_h3/dispatch.json"
    sys.argv = [
        "x", str(p), "--out", str(tmp_path / "out_h3"),
        "--profile", "openweights-h3", "--lint", "--manifest-json", str(manifest_path),
    ]
    asr.main()
    rows = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert len(rows) == 1
    row = rows[0]
    prompt = row["prompt"]
    assert "integrated_multimodal_description:" in prompt
    assert "overall_soundscape:" in prompt
    assert "non_diegetic_music: N/A" in prompt
    # Raw control-video path stays strictly in metadata, NEVER leaked into prompt prose
    assert "ctrl/H10_depth.mp4" not in prompt
    # Picture numbering aligns 1:1 with start frame (<Picture 1>) + refs (<Picture 2>, <Picture 3>)
    assert "<Picture 1> = start frame" in prompt
    assert "<Picture 2> = char_a" in prompt
    assert "<Picture 3> = char_b" in prompt
    assert row["end_frame"] == "frames/H10_end.png"
    assert row["refs"] == ["char_a", "char_b"]
    assert row["ref_roles"] == ["char_a (identity only)", "char_b (identity only)"]
    assert row["depth_video"] == "ctrl/H10_depth.mp4"
    assert row["profile"] == "openweights-h3"
    assert row["backend_family"] == "openweights"

    # FL2V (without refs) uses 17k+5 snapped duration (6.0s -> 158f -> 6.58s)
    s_fl2v = dict(s_h3, id="H11", refs=[], duration=6.0)
    p_fl2v = asr.compile_request(s_fl2v, locks, {"field": {"world": "field", "music": "calm"}}, "default", profile="openweights-h3")
    assert "6.58-second mark" in p_fl2v
    assert "ctrl/H10_depth.mp4" not in p_fl2v






