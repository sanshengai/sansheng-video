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
        "camera": "Locked-off tripod low-angle medium shot; zero pan, tilt, zoom or dolly; frame edges identical 0-10s.",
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
    assert {"camera_action_conflict", "blank_carrier_read_conflict", "no_speech_vocal_trigger", "cuts_to_leak"} <= codes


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
        "camera": "Locked-off tripod wide shot.",
        "action": "Hold courtyard static; gentle ripple shimmers softly across the still water surface inside the trough.",
        "audio": "Quiet wind only; no music, no speech.",
    }
    issues = lvp.lint_shot_prompt(bad_water, mode="i2v-still")
    assert any(x["code"] == "locked_still_drift_trigger" and x["severity"] == "error" for x in issues), issues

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
        "camera": "Locked-off tripod wide shot; zero camera drift.",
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
            "S02 (2.50s-5.00s): Hard cut; Camera: Locked-off tripod macro; hand steadies lid (@image2)."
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




