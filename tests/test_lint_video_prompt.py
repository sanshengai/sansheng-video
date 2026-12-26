import re
import sys
from pathlib import Path
from unittest import mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import lint_video_prompt as lvp


def clean_still():
    return {
        "id": "1083-2",
        "start": "Exact start image as frame 1; 1 figure right of center (Zhang Jue, late 40s, gray-streaked beard, cloth headband, brown robe, wooden staff).",
        "camera": "Locked-off low-angle medium shot; zero pan, tilt, zoom or dolly; frame edges identical 0-10s.",
        "action": "0-10s: figure holds exact start pose with subtle breathing, mouth closed.",
        "ambient": "Torch flames flickering; robe hem stirring in evening wind.",
        "guard": "Single continuous shot; no readable writing; held staff stays in hand.",
        "audio": "Soft evening wind and faint cloth rustle only; no music, no speech, no human vocalizations.",
        "indoor": False,
    }


def test_clean_prompts_pass_with_zero_issues():
    assert lvp.lint_shot_prompt(clean_still(), mode="i2v-still") == []
    t2v = {
        "id": "EB07-M07",
        "raw_prompt": (
            "Landscape 16:9. Photorealistic historical cinema. Calm sunlit modern library window seat in late afternoon golden light. "
            "Medium close-up: a junior-high student turns a page of a clean cloth-bound book, looks up thoughtfully through the tall window "
            "at wide blue sky and clouds, and writes a confident note in a plain cream notebook with NO readable text. "
            "Single continuous shot. Natural crisp page turn only; NO MUSIC, NO SPEECH, NO NARRATION."
        ),
    }
    assert lvp.lint_shot_prompt(t2v, mode="t2v") == []
    assert lvp.lint_shot_prompt({}, mode="i2v-action") == []


def test_catches_1084_light_and_indoor_bleed_and_vocal_trigger():
    shot = {
        "id": "1084-1",
        "start": "In 184 AD, dry gray winter fields near a county town, dirt roads, wooden carts. Inside a dim lamplit room, men sit close around a table, all speaking in low voices.",
        "light": "Night, dim lamplight indoors; bright daylight in government hall.",
        "camera": "Locked-off medium shot, no push-in.",
        "action": "Seated men keep their postures.",
        "guard": "No readable writing; no new people, villages or huts appear.",
        "audio": "choose from: low room tone, flame flicker.",
        "voice": "No speech; at most a gasp or sigh.",
    }
    codes = {x["code"] for x in lvp.lint_shot_prompt(shot, mode="i2v-still")}
    assert {"light_conflict", "indoor_outdoor_bleed", "no_speech_vocal_trigger", "menu_choice_audio"} <= codes


def test_catches_1085_static_camera_vs_gallop_away_and_blank_read_and_cuts_to():
    shot = {
        "id": "1085-1",
        "camera": "Locked-off wide shot. Camera remains still. No push, no zoom.",
        "action": "Static wide shot, distant riders gallop away into the distance while an officer reads from a scroll.",
        "guard": "No readable writing anywhere; CUTS TO: next shot starts at the city gate.",
        "audio": "Hoofbeats and distant orders only; no music, no speech.",
    }
    issues = lvp.lint_shot_prompt(shot, mode="i2v-action")
    codes = {x["code"] for x in issues}
    assert {"subject_leaves_static_frame", "blank_carrier_read_conflict", "no_speech_vocal_trigger", "cuts_to_leak"} <= codes


def test_word_budget_warning_and_negation_stripping():
    s = clean_still()
    s["raw_prompt"] = " ".join(["word"] * 105)
    issues = lvp.lint_shot_prompt(s, mode="i2v-still")
    assert [(x["code"], x["severity"]) for x in issues] == [("word_budget_exceeded", "warning")]
    # Cloth map pointing is allowed even with blank lock
    s2 = clean_still()
    s2["action"] = "0-4s: one hand points at a marked spot on a plain cloth map; 4-10s: holds still."
    assert lvp.lint_shot_prompt(s2, mode="i2v-action") == []


def test_mutations_stop_rejecting_defects():
    never = re.compile(r"(?!x)x")
    bad_light = {"light": "Night, dim lamplight indoors; bright daylight in government hall."}
    with mock.patch.object(lvp, "DAY_LIGHT_RE", never):
        assert "light_conflict" not in {x["code"] for x in lvp.lint_shot_prompt(bad_light)}
    bad_cam = {"camera": "Locked-off tripod.", "action": "Slow push-in toward the gate."}
    with mock.patch.object(lvp, "CAM_MOVE_RE", never):
        assert "camera_action_conflict" not in {x["code"] for x in lvp.lint_shot_prompt(bad_cam)}
    bad_vocal = {"action": "Crowd cheers.", "audio": "Wind only; no speech."}
    with mock.patch.object(lvp, "VOCAL_TRIGGER_RE", never):
        assert "no_speech_vocal_trigger" not in {x["code"] for x in lvp.lint_shot_prompt(bad_vocal)}


def test_nobody_speaks_is_negated_while_positive_vocal_still_triggers():
    clean_silent = {
        "action": "Action: Real-time continuous take. Maya closes the cardboard tube quietly.",
        "voice": "Speech: Nobody speaks; all lips stay closed.",
        "audio": "Audio: Quiet sea breeze and cardboard rustle only. No music, no speech, no human vocalizations.",
        "no_speech": True,
    }
    assert lvp.lint_shot_prompt(clean_silent, mode="i2v-action") == []
    bad_silent = dict(
        clean_silent,
        action="Action: Real-time continuous take. Everyone in the circle talks and smiles at once.",
    )
    assert "no_speech_vocal_trigger" in {x["code"] for x in lvp.lint_shot_prompt(bad_silent, mode="i2v-action")}


def test_cinematography_lint_warnings_and_mutations():
    # 1. Vague buzzwords without concrete light/optics warn in keyframe & t2v modes
    vague_kf = {
        "id": "KF01",
        "raw_prompt": "Photorealistic cinematic film still, natural light, a merchant standing by a wooden gate.",
    }
    assert "vague_style_without_optics" in {x["code"] for x in lvp.lint_keyframe_prompt(vague_kf)}

    concrete_kf = {
        "id": "KF02",
        "raw_prompt": (
            "Photorealistic cinematic film still, warm late-afternoon side sunlight through timber eaves, "
            "subtle 35mm film grain, light airborne dust, 35mm medium shot of a merchant by a wooden gate."
        ),
    }
    assert lvp.lint_keyframe_prompt(concrete_kf) == []

    # 2. Close-up paired with ultra-wide lens warns
    bad_lens = {"id": "KF03", "raw_prompt": "Close-up portrait of a general, shot on 14mm ultra-wide lens, side light."}
    assert "closeup_ultrawide_conflict" in {x["code"] for x in lvp.lint_keyframe_prompt(bad_lens)}

    # 3. Dynamic camera move paired with static composition lock warns
    bad_move_lock = {
        "id": "V01",
        "start": "Exact start image as frame 1, keep exact composition and lighting.",
        "camera": "Single slow dolly-in from frame 1 through second 10.",
        "action": "0-7s: officer raises one hand steadily.",
        "audio": "Soft wind only; no music, no speech, no human vocalizations.",
    }
    assert "static_composition_vs_camera_move" in {x["code"] for x in lvp.lint_shot_prompt(bad_move_lock, mode="i2v-continuous")}

    clean_continuous = dict(
        bad_move_lock,
        start="Exact start image as frame 1, keep scene, subjects and lighting consistent.",
    )
    assert lvp.lint_shot_prompt(clean_continuous, mode="i2v-continuous") == []

    # Mutation tests prove each new detector actually rejects defects
    never = re.compile(r"(?!x)x")
    with mock.patch.object(lvp, "VAGUE_STYLE_BUZZ_RE", never):
        assert "vague_style_without_optics" not in {x["code"] for x in lvp.lint_keyframe_prompt(vague_kf)}
    with mock.patch.object(lvp, "ULTRAWIDE_LENS_RE", never):
        assert "closeup_ultrawide_conflict" not in {x["code"] for x in lvp.lint_keyframe_prompt(bad_lens)}
    with mock.patch.object(lvp, "STATIC_COMPOSITION_LOCK_RE", never):
        assert "static_composition_vs_camera_move" not in {
            x["code"] for x in lvp.lint_shot_prompt(bad_move_lock, mode="i2v-continuous")
        }


def test_locked_still_drift_trigger_catches_bad_allows_negated_and_mutates():
    bad_water = {
        "id": "S01",
        "architectural_lock": True,
        "camera": "Locked-off wide shot.",
        "action": "Hold courtyard static; gentle ripple shimmers softly across the still water surface inside the trough.",
        "audio": "Quiet wind only; no music, no speech.",
    }
    issues = lvp.lint_shot_prompt(bad_water, mode="i2v-still")
    assert any(x["code"] == "locked_still_drift_trigger" and x["severity"] == "warning" for x in issues), issues

    bad_light = {
        "id": "S02",
        "locked_still": True,
        "action": "Keep desk static; soft light breathing and gentle shadows shift across the paper.",
        "audio": "Quiet room tone only; no music, no speech.",
    }
    assert "locked_still_drift_trigger" in {x["code"] for x in lvp.lint_shot_prompt(bad_light, mode="i2v-still")}

    # Negated drift cues + clean dust motes MUST pass
    clean_locked = {
        "id": "S03",
        "architectural_lock": True,
        "camera": "Locked-off wide shot; zero camera drift.",
        "action": "Keep dry courtyard static with zero water ripples, zero sunbeams, zero sunset shift; only two tiny faint airborne dust specks drift slowly.",
        "audio": "Quiet air stillness only; no music, no speech.",
    }
    assert lvp.lint_shot_prompt(clean_locked, mode="i2v-still") == []

    # Without architectural_lock / locked_still, natural water shimmer is NOT flagged
    unlocked = {k: v for k, v in bad_water.items() if k != "architectural_lock"}
    assert "locked_still_drift_trigger" not in {x["code"] for x in lvp.lint_shot_prompt(unlocked, mode="i2v-still")}

    # Mutation proof: disabling LOCKED_STILL_DRIFT_RE stops catching the defect
    never = re.compile(r"(?!x)x")
    with mock.patch.object(lvp, "LOCKED_STILL_DRIFT_RE", never):
        assert "locked_still_drift_trigger" not in {x["code"] for x in lvp.lint_shot_prompt(bad_water, mode="i2v-still")}


def test_omni_ref_remake_gates_and_mutations():
    # 1. Source brand/copy leak is caught (both ASCII word and CJK phrase)
    leaked = {
        "id": "P01",
        "raw_prompt": "Hard cut; ceramic bottle replaces AcmeBrand bottle on wooden block (@image1). No 原片商标字样.",
        "forbidden_source_terms": ["AcmeBrand", "原片商标字样"],
        "ref_count": 1,
        "no_speech": False,
    }
    issues = lvp.lint_shot_prompt(leaked, mode="omni-ref")
    assert any(x["code"] == "source_brand_leak" and x["severity"] == "error" for x in issues)

    # 2. @imageN out-of-range and unreferenced upload slots are both caught
    bad_oob = {
        "id": "P02",
        "raw_prompt": "Product swapped to @image1 and talent swapped to @image3.",
        "ref_count": 2,
        "no_speech": False,
    }
    assert "ref_index_mismatch" in {x["code"] for x in lvp.lint_shot_prompt(bad_oob, mode="omni-ref")}

    bad_missing = {
        "id": "P03",
        "raw_prompt": "Only @image1 is mentioned even though two images are uploaded.",
        "ref_count": 2,
        "no_speech": False,
    }
    assert "ref_index_mismatch" in {x["code"] for x in lvp.lint_shot_prompt(bad_missing, mode="omni-ref")}

    # 3. Segment duration exceeding platform limit is caught
    bad_dur = {
        "id": "P04",
        "raw_prompt": "Opening; steady macro glide on ceramic flask (@image1).",
        "ref_count": 1,
        "segment_duration_s": 12.4,
        "max_duration_s": 10.0,
        "no_speech": False,
    }
    assert "segment_duration_exceeded" in {x["code"] for x in lvp.lint_shot_prompt(bad_dur, mode="omni-ref")}

    # Clean omni-ref multi-shot prompt (mixing moving S01 and locked-off S02 across a hard cut) passes
    clean_omni = {
        "id": "P05",
        "raw_prompt": (
            "S01 (0.00s-2.50s): Opening; Camera: Slow push-in on ceramic flask (@image1).\n"
            "S02 (2.50s-5.00s): Hard cut; Camera: Locked-off macro; hand steadies lid (@image2)."
        ),
        "forbidden_source_terms": ["AcmeBrand", "原片商标字样"],
        "ref_count": 2,
        "segment_duration_s": 9.5,
        "max_duration_s": 10.0,
        "no_speech": False,
    }
    assert lvp.lint_shot_prompt(clean_omni, mode="omni-ref") == []

    # Intra-shot conflict inside an omni-ref multi-shot prompt MUST still be caught
    bad_intra_shot = {
        "id": "P06",
        "raw_prompt": "S01 (0.00s-2.50s): Opening; Locked-off tripod shot with slow push-in toward flask (@image1).",
        "ref_count": 1,
        "no_speech": False,
    }
    assert "camera_action_conflict" in {x["code"] for x in lvp.lint_shot_prompt(bad_intra_shot, mode="omni-ref")}

    # Mutation proofs: disabling REF_TAG_RE or _term_pattern stops rejecting respective defects
    never = re.compile(r"(?!x)x")
    bad_dangling = {
        "id": "P07",
        "raw_prompt": "Opening; ceramic flask (@image1) on wooden block.",
        "ref_count": 0,
        "no_speech": False,
    }
    assert "ref_index_mismatch" in {x["code"] for x in lvp.lint_shot_prompt(bad_dangling, mode="omni-ref")}
    with mock.patch.object(lvp, "REF_TAG_RE", never):
        assert "ref_index_mismatch" not in {x["code"] for x in lvp.lint_shot_prompt(bad_dangling, mode="omni-ref")}
    with mock.patch.object(lvp, "_term_pattern", return_value=never):
        assert "source_brand_leak" not in {x["code"] for x in lvp.lint_shot_prompt(leaked, mode="omni-ref")}


def test_locked_still_cavity_hardware_and_i2v_orbit_morph_checks():
    # Pure-flat matte overhead prompt with negated cavity/hardware list MUST pass with 0 issues
    pure_flat = {
        "id": "DV01",
        "locked_still": True,
        "raw_prompt": (
            "Strict 90-degree flat vertical overhead top-down photograph on dark charcoal matte slate, "
            "dim shadowless vault key light, subtle 35mm film grain. "
            "Four small flat solid dark matte objects centered with wide margin: a flat nephrite jade bi disc, "
            "a flat plain dark wood strip without writing, a patinated dull-bronze solid disc, and a smooth matte dark pebble. "
            "Zero trays/inkstones/bowls/dishes, zero chains/buckles/clasps/hinges/calipers, zero shiny glare."
        ),
    }
    assert lvp.lint_keyframe_prompt(pure_flat) == []

    # Positive cavity / chain / caliper / glare in locked_still MUST fail
    bad_cavity = {
        "id": "DV02",
        "locked_still": True,
        "raw_prompt": (
            "Overhead top-down dark slate flat-lay in dim side light: a carved inkstone with recessed well, "
            "bronze calipers, and hinged clasps with specular highlights."
        ),
    }
    codes = {x["code"] for x in lvp.lint_keyframe_prompt(bad_cavity)}
    assert "locked_still_cavity_hardware_risk" in codes

    # Single-image I2V orbit / whip pan / folding fan opening warns, while negated whip pan passes
    risky_i2v = clean_still()
    risky_i2v["camera"] = "Camera orbits around the scholar in a dramatic 360-degree orbit."
    risky_i2v["action"] = "0-4s: scholar opens a folding fan briskly."
    warn_codes = {x["code"] for x in lvp.lint_shot_prompt(risky_i2v, mode="i2v-continuous")}
    assert "i2v_orbit_or_morph_prop" in warn_codes

    safe_no_whip = clean_still()
    safe_no_whip["camera"] = "Slow steady dolly-in; no whip pan, no orbit around subject."
    safe_no_whip["start"] = "Medium 35mm shot; keep scene and lighting consistent."
    assert "i2v_orbit_or_morph_prop" not in {x["code"] for x in lvp.lint_shot_prompt(safe_no_whip, mode="i2v-continuous")}

    # Mutation proof: disabling regexes stops catching the defects
    never = re.compile(r"(?!x)x")
    with mock.patch.object(lvp, "LOCKED_STILL_CAVITY_HARDWARE_RE", never):
        assert "locked_still_cavity_hardware_risk" not in {x["code"] for x in lvp.lint_keyframe_prompt(bad_cavity)}
    with mock.patch.object(lvp, "I2V_ORBIT_OR_MORPH_PROP_RE", never):
        assert "i2v_orbit_or_morph_prop" not in {x["code"] for x in lvp.lint_shot_prompt(risky_i2v, mode="i2v-continuous")}


def test_flow_gates_reject_violations_allow_clean_handle_empty_and_mutate():
    # Empty input must not crash or emit false positives
    for m in ("flow-i2v", "flow-r2v", "flow-t2v"):
        assert lvp.lint_shot_prompt({}, mode=m) == []
        assert lvp.lint_shot_prompt({"raw_prompt": "   "}, mode=m) == []

    # Clean flow-r2v with 1 character entity, colon dialogue, and optical description passes with 0 issues
    clean_r2v = {
        "id": "F01",
        "raw_prompt": (
            "Character Entity: @Mina. Image Refs: lab_wide (room geometry). "
            "Scene: Bright sunlit studio bench with glass prism on left. "
            "Subjects & Wardrobe: Mina in plain navy cardigan, calm posture. "
            "Camera: Full-frame 16:9 edge to edge, shallow depth of field, gentle steady push-in. "
            "Action: Mina tilts the prism gently toward the beam. "
            "Audio: Soft room tone; Mina says: Watch the spectrum split cleanly; no background music."
        ),
        "character_entities": ["Mina"],
        "refs": ["lab_wide"],
        "flow_model": "omni-1.2",
    }
    assert lvp.lint_shot_prompt(clean_r2v, mode="flow-r2v") == []

    # 1. Age / minor term is rejected (both English and Chinese)
    bad_age_en = dict(clean_r2v, raw_prompt="A 13-year-old middle school student enters the hallway.")
    age_issues = lvp.lint_shot_prompt(bad_age_en, mode="flow-r2v")
    assert any(x["code"] == "flow_age_or_minor_term" and x["severity"] == "error" for x in age_issues)

    bad_age_zh = dict(clean_r2v, raw_prompt="一名初中生走进实验室。")
    assert "flow_age_or_minor_term" in {x["code"] for x in lvp.lint_shot_prompt(bad_age_zh, mode="flow-r2v")}

    # 2. flow-i2v forbids character_entities
    bad_i2v_ent = {
        "id": "F02",
        "raw_prompt": "Start frame locked as frame 1; gentle steady push-in.",
        "character_entities": ["Mina"],
    }
    assert any(
        x["code"] == "flow_i2v_entity_forbidden" and x["severity"] == "error"
        for x in lvp.lint_shot_prompt(bad_i2v_ent, mode="flow-i2v")
    )

    # 3. Multiple face-bearing references rejected
    bad_faces = dict(clean_r2v, character_entities=["Mina", "Chen"])
    assert any(
        x["code"] == "flow_multi_face_ref" and x["severity"] == "error"
        for x in lvp.lint_shot_prompt(bad_faces, mode="flow-r2v")
    )
    bad_mixed_faces = dict(clean_r2v, character_entities=["Mina"], face_ref_count=1)
    assert "flow_multi_face_ref" in {x["code"] for x in lvp.lint_shot_prompt(bad_mixed_faces, mode="flow-r2v")}

    # 4. Per-model reference cap enforced (veo-lite <= 3, omni-1.2 <= 7, veo-quality == 0)
    bad_cap_veo = dict(clean_r2v, flow_model="veo-lite", character_entities=["Mina"], refs=["p1", "p2", "p3"])
    assert any(
        x["code"] == "flow_ref_cap_exceeded" and x["severity"] == "error"
        for x in lvp.lint_shot_prompt(bad_cap_veo, mode="flow-r2v")
    )
    ok_cap_omni = dict(clean_r2v, flow_model="omni-1.2", character_entities=["Mina"], refs=["p1", "p2", "p3"])
    assert "flow_ref_cap_exceeded" not in {x["code"] for x in lvp.lint_shot_prompt(ok_cap_omni, mode="flow-r2v")}

    # 5. Film stock border warning & quoted dialogue warning (while optical focal length '35mm lens' is allowed)
    ok_lens = dict(
        clean_r2v,
        raw_prompt="Captured on a 35mm lens with shallow depth of field, full-frame 16:9 edge to edge. Mina says: Watch closely.",
    )
    assert "flow_film_stock_border_risk" not in {x["code"] for x in lvp.lint_shot_prompt(ok_lens, mode="flow-r2v")}

    warn_shot = dict(
        clean_r2v,
        raw_prompt='Shot on 35mm film grain. Mina says: "Watch the beam bend." Soft room tone.',
    )
    warn_codes = {x["code"] for x in lvp.lint_shot_prompt(warn_shot, mode="flow-r2v")}
    assert "flow_film_stock_border_risk" in warn_codes
    assert "flow_dialogue_quotes_risk" in warn_codes

    # Non-flow modes must NOT trigger flow-specific rules
    assert "flow_age_or_minor_term" not in {x["code"] for x in lvp.lint_shot_prompt(bad_age_en, mode="r2v-dialogue")}

    # Mutation proofs: disabling Flow regexes stops catching the defects
    never = re.compile(r"(?!x)x")
    with mock.patch.object(lvp, "FLOW_AGE_OR_MINOR_RE", never):
        assert "flow_age_or_minor_term" not in {x["code"] for x in lvp.lint_shot_prompt(bad_age_en, mode="flow-r2v")}
    with mock.patch.object(lvp, "FLOW_FILM_STOCK_BORDER_RE", never):
        assert "flow_film_stock_border_risk" not in {x["code"] for x in lvp.lint_shot_prompt(warn_shot, mode="flow-r2v")}
    with mock.patch.object(lvp, "FLOW_DIALOGUE_QUOTES_RE", never):
        assert "flow_dialogue_quotes_risk" not in {x["code"] for x in lvp.lint_shot_prompt(warn_shot, mode="flow-r2v")}


def test_flow_secondary_minor_and_literal_fx_warnings_with_mutations():
    # Empty & clean neutral anime/realistic prompts produce zero warnings
    assert lvp.lint_shot_prompt({}, mode="flow-i2v") == []
    clean = {
        "id": "F10",
        "raw_prompt": (
            "Start frame locked as frame 1; 2D cel-shaded anime animation of young adult classmates on a sunny field. "
            "The runner raises an empty left wrist with no watch; the soccer ball flies in a clean high parabolic trajectory "
            "through plain clear sky. Audio: light outdoor breeze only; no music, no speech."
        ),
    }
    assert lvp.lint_shot_prompt(clean, mode="flow-i2v") == []

    # F7a: "bare wrist" triggers flow_minor_false_positive_risk
    bad_bare = dict(clean, raw_prompt="Start frame locked as frame 1. The runner holds up a bare left wrist in bright sunlight.")
    assert any(
        x["code"] == "flow_minor_false_positive_risk" and x["severity"] == "warning"
        for x in lvp.lint_shot_prompt(bad_bare, mode="flow-i2v")
    )

    # F7b: repeated "girl"/"boy" or single "girl" paired with school/uniform/tracksuit triggers warning
    bad_pair = dict(clean, raw_prompt="Start frame locked as frame 1. The tall girl hands a baton to the second girl on the track.")
    assert "flow_minor_false_positive_risk" in {x["code"] for x in lvp.lint_shot_prompt(bad_pair, mode="flow-i2v")}

    bad_uniform = dict(clean, raw_prompt="Start frame locked as frame 1. A girl in a blue tracksuit jogs across the campus.")
    assert "flow_minor_false_positive_risk" in {x["code"] for x in lvp.lint_shot_prompt(bad_uniform, mode="flow-i2v")}

    # Counterexample: non-flow mode does NOT trigger flow_minor_false_positive_risk
    assert "flow_minor_false_positive_risk" not in {x["code"] for x in lvp.lint_shot_prompt(bad_bare, mode="r2v-dialogue")}

    # F8: figurative FX metaphor ("rainbow arc") warns unless allow_vfx=True
    bad_fx = dict(clean, raw_prompt="Start frame locked as frame 1. The ball rises in a high rainbow arc across the yard.")
    assert any(
        x["code"] == "flow_literal_fx_metaphor_risk" and x["severity"] == "warning"
        for x in lvp.lint_shot_prompt(bad_fx, mode="flow-i2v")
    )
    allowed_fx = dict(bad_fx, allow_vfx=True)
    assert "flow_literal_fx_metaphor_risk" not in {x["code"] for x in lvp.lint_shot_prompt(allowed_fx, mode="flow-i2v")}

    # Mutation proofs: disabling regexes stops emitting each warning
    never = re.compile(r"(?!x)x")
    with mock.patch.object(lvp, "FLOW_BARE_BODY_RE", never):
        assert "flow_minor_false_positive_risk" not in {x["code"] for x in lvp.lint_shot_prompt(bad_bare, mode="flow-i2v")}
    with mock.patch.object(lvp, "FLOW_YOUTH_WORD_RE", never):
        assert "flow_minor_false_positive_risk" not in {x["code"] for x in lvp.lint_shot_prompt(bad_pair, mode="flow-i2v")}
    with mock.patch.object(lvp, "FLOW_LITERAL_FX_METAPHOR_RE", never):
        assert "flow_literal_fx_metaphor_risk" not in {x["code"] for x in lvp.lint_shot_prompt(bad_fx, mode="flow-i2v")}


def test_flow_short_dialogue_pauses_and_literal_sign_date_warnings_with_mutations():
    # Empty input remains empty
    assert lvp.lint_shot_prompt({}, mode="flow-i2v") == []

    # F7 extended: "new student" + uniform triggers warning; neutral "arriving classmate" + blazer does not
    bad_new_student = {
        "raw_prompt": "Start frame locked as frame 1. In her new uniform, New student A turns toward Ling and asks: Which way is the school?",
    }
    assert any(
        x["code"] == "flow_minor_false_positive_risk" and x["severity"] == "warning"
        for x in lvp.lint_shot_prompt(bad_new_student, mode="flow-i2v")
    )
    ok_classmate = {
        "raw_prompt": "Start frame locked as frame 1. In a crisp dark blazer, the arriving classmate turns toward Ling and asks: Which way is the school?",
    }
    assert "flow_minor_false_positive_risk" not in {x["code"] for x in lvp.lint_shot_prompt(ok_classmate, mode="flow-i2v")}

    # F9: <=4.5s clip with >=3 sentence-ending pauses in dialogue warns; comma-connected 4s and 6s multi-sentence pass cleanly
    bad_4s_choppy = {
        "segment_duration_s": 4,
        "raw_prompt": (
            "Start frame locked as frame 1. Yu glances toward Bo off-frame right. "
            "Dialogue: Yu (warm female voice) says: Yu. Checked. Short. But true. "
            "Only Yu moves lips; Lu stays silent. Audio: light breeze; no music."
        ),
    }
    assert any(
        x["code"] == "flow_short_dialogue_pause_risk" and x["severity"] == "warning"
        for x in lvp.lint_shot_prompt(bad_4s_choppy, mode="flow-i2v")
    )
    ok_4s_comma = dict(
        bad_4s_choppy,
        raw_prompt=(
            "Start frame locked as frame 1. Yu glances toward Bo off-frame right. "
            "Dialogue: Yu (warm female voice) says: Yu, checked, short, but true! "
            "Only Yu moves lips; Lu stays silent. Audio: light breeze; no music."
        ),
    )
    assert "flow_short_dialogue_pause_risk" not in {x["code"] for x in lvp.lint_shot_prompt(ok_4s_comma, mode="flow-i2v")}
    ok_6s_multi = dict(bad_4s_choppy, segment_duration_s=6)
    assert "flow_short_dialogue_pause_risk" not in {x["code"] for x in lvp.lint_shot_prompt(ok_6s_multi, mode="flow-i2v")}
    # Honorifics like "Ms." must not inflate pause count on a 4s clip
    ok_4s_honorific = {
        "segment_duration_s": 4,
        "raw_prompt": "Start frame locked as frame 1. Dialogue: Maya says: Ms. Chen called. Ready! Only Maya moves lips.",
    }
    assert "flow_short_dialogue_pause_risk" not in {x["code"] for x in lvp.lint_shot_prompt(ok_4s_honorific, mode="flow-i2v")}

    # F10: literal sign number or calendar date in visual action warns; inside dialogue or with allow_text=True does NOT warn
    bad_sign = {
        "raw_prompt": "Start frame locked as frame 1. Bo leans near the Station 5 signpost as sunlight breaks across the promenade.",
    }
    bad_date = {
        "raw_prompt": "Start frame locked as frame 1. Early sunlight glints across the record shop glass on September 1 while Ling jogs past.",
    }
    assert any(
        x["code"] == "flow_literal_sign_or_date_risk" and x["severity"] == "warning"
        for x in lvp.lint_shot_prompt(bad_sign, mode="flow-i2v")
    )
    assert any(
        x["code"] == "flow_literal_sign_or_date_risk" and x["severity"] == "warning"
        for x in lvp.lint_shot_prompt(bad_date, mode="flow-i2v")
    )
    ok_spoken_date = {
        "raw_prompt": (
            "Start frame locked as frame 1. Standing beside a plain blank metal signpost, Bo looks at Lu. "
            "Dialogue: Bo says: Meet at Station 5 on September 1. Only Bo moves lips."
        ),
    }
    assert "flow_literal_sign_or_date_risk" not in {x["code"] for x in lvp.lint_shot_prompt(ok_spoken_date, mode="flow-i2v")}
    assert "flow_literal_sign_or_date_risk" not in {
        x["code"] for x in lvp.lint_shot_prompt(dict(bad_sign, allow_text=True), mode="flow-i2v")
    }
    # Non-flow mode must not trigger F9/F10
    assert "flow_short_dialogue_pause_risk" not in {x["code"] for x in lvp.lint_shot_prompt(bad_4s_choppy, mode="r2v-dialogue")}
    assert "flow_literal_sign_or_date_risk" not in {x["code"] for x in lvp.lint_shot_prompt(bad_sign, mode="i2v-action")}

    # Mutation proofs
    never = re.compile(r"(?!x)x")
    with mock.patch.object(lvp, "FLOW_SENTENCE_PAUSE_RE", never):
        assert "flow_short_dialogue_pause_risk" not in {x["code"] for x in lvp.lint_shot_prompt(bad_4s_choppy, mode="flow-i2v")}
    with mock.patch.object(lvp, "FLOW_LITERAL_SIGN_OR_DATE_RE", never):
        assert "flow_literal_sign_or_date_risk" not in {x["code"] for x in lvp.lint_shot_prompt(bad_sign, mode="flow-i2v")}


def test_openweights_h3_budget_and_multishot_opt_in():
    # Default single-shot rejects CUTS TO even in openweights-h3 mode
    shot_cut = {
        "raw_prompt": "integrated_multimodal_description: Opening wide courtyard. CUTS TO: close-up of lantern.",
    }
    codes_default = {x["code"] for x in lvp.lint_shot_prompt(shot_cut, mode="openweights-h3")}
    assert "cuts_to_leak" in codes_default

    # Explicit multi_shot=True opts out of cuts_to_leak (for H3/native multi-shot scripts)
    codes_multi = {x["code"] for x in lvp.lint_shot_prompt(dict(shot_cut, multi_shot=True), mode="openweights-h3")}
    assert "cuts_to_leak" not in codes_multi

    # Word budget: 230 words passes openweights-h3 (260 cap), warns on flow-i2v & openweights-i2v (120 cap)
    words_230 = " ".join(["gentle"] * 230)
    assert "word_budget_exceeded" not in {x["code"] for x in lvp.lint_shot_prompt({"raw_prompt": words_230}, mode="openweights-h3")}
    assert "word_budget_exceeded" in {x["code"] for x in lvp.lint_shot_prompt({"raw_prompt": words_230}, mode="flow-i2v")}
    assert "word_budget_exceeded" in {x["code"] for x in lvp.lint_shot_prompt({"raw_prompt": words_230}, mode="openweights-i2v")}

    # Rule 9b restored for openweights-i2v (single-image LTX/Wan must still catch 360-orbit / whip-pan)
    orbit_shot = {"camera": "Fast 360-degree orbit around the scholar", "action": ["holds a scroll"]}
    assert "i2v_orbit_or_morph_prop" in {x["code"] for x in lvp.lint_shot_prompt(orbit_shot, mode="openweights-i2v")}










def test_only_certain_mistakes_block():
    """Two levels: contradictions block, risks are hints."""
    def level(shot, code, mode="i2v-action"):
        return next((x["severity"] for x in lvp.lint_shot_prompt(shot, mode=mode) if x["code"] == code), None)
    assert level({"camera": "static shot", "action": "slow push-in"}, "camera_action_conflict") == "error"
    assert level({"light": "night, bright daylight"}, "light_conflict") == "error"
    walk_out = {"camera": "static shot", "action": "he walks out of frame"}
    assert level(walk_out, "camera_action_conflict") is None and level(walk_out, "subject_leaves_static_frame") == "warning"
    raw = {"raw_prompt": "Static camera. He walks out of frame."}
    assert level(raw, "camera_action_conflict") is None and level(raw, "subject_leaves_static_frame") == "warning"
    assert level({"indoor": True, "first_frame": "a room", "ambient": "carts pass in the villages outside"}, "indoor_outdoor_bleed") == "warning"
    # Wording the shot-card translators use must be seen by the same check.
    assert level({"raw_prompt": "Static camera. The camera pushes in to her hand."}, "camera_action_conflict") == "error"
    assert level({"raw_prompt": "The camera pushes in to her hand."}, "camera_action_conflict") is None
    assert level({"raw_prompt": "Static camera. She pushes in the drawer and pans for gold."}, "camera_action_conflict") is None
