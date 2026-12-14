"""Four-quadrant unit tests for bright-clear exposure, wide-first framing, and keyframe exposure gates."""
from __future__ import annotations

import json
from pathlib import Path
import sys

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import assemble_shot_requests as asr  # noqa: E402
import audit_clip_stability as acs  # noqa: E402
import lint_video_prompt as lvp  # noqa: E402


def test_light_conflict_fixes_negation_and_cross_field():
    # Negated night must NOT false-flag light_conflict
    assert lvp.lint_keyframe_prompt({"first_frame": "no night, bright daylight kitchen"}) == []
    # Cross-field night in first_frame vs bright daylight in light MUST flag light_conflict
    issues = lvp.lint_keyframe_prompt({"first_frame": "dark midnight alley", "light": "bright morning daylight"})
    assert any(i["code"] == "light_conflict" for i in issues)


def test_visual_policy_lighting_and_sequence_four_quadrants():
    pol = {"exposure": "bright_clear", "framing": "wide_first", "max_close_ratio": 0.30}

    # Empty inputs
    assert lvp.lint_shot_lighting({}, policy="bright_clear") == []
    assert lvp.lint_shot_sequence([], visual_policy=pol) == []

    # Legal stopwords & exemptions (should PASS with 0 errors/warnings)
    legal_shots = [
        {"id": "S1", "shot_size": "extreme-close", "hook_insert": True, "framing_reason": "cold open ice crystal",
         "first_frame": "bright sunlit laboratory, dark blue cup beside clean notebook, no dark shadows"},
        {"id": "S2", "shot_size": "wide", "first_frame": "bright planetarium lobby displaying dark matter map"},
        {"id": "S3", "shot_size": "medium-wide", "first_frame": "sunny kitchen counter with dark chocolate bar"},
        {"id": "S4", "shot_size": "wide", "exposure_intent": "low_key", "exposure_reason": "astronomical night sky",
         "first_frame": "observatory dome under starlight, moonlight illuminates the dome clearly"},
        {"id": "S5", "shot_size": "wide", "first_frame": "bright coastal harbor walkway"},
    ]
    assert lvp.lint_shot_sequence(legal_shots, visual_policy=pol, locked=True) == []

    # Negative counterexamples: unexempted dim, low_key missing key light, excessive close-ups, consecutive close-ups
    bad_shots = [
        {"id": "B1", "shot_size": "close", "first_frame": "dim gloomy control room with deep blacks"},
        {"id": "B2", "shot_size": "macro", "first_frame": "tight macro of switch"},
        {"id": "B3", "shot_size": "wide", "exposure_intent": "low_key", "exposure_reason": "night room",
         "first_frame": "dark black room"},
    ]
    bad_codes = {i["code"] for i in lvp.lint_shot_sequence(bad_shots, visual_policy=pol, locked=True)}
    assert {
        "exposure_dark_cue",
        "exposure_lowkey_no_key_light",
        "framing_close_ratio",
        "framing_close_no_reason",
        "framing_consecutive_close",
        "framing_no_establishing",
    }.issubset(bad_codes)


def test_lint_cli_supports_whole_shots_table_wrapper(tmp_path: Path):
    table = {
        "locks": {"visual_policy": {"exposure": "bright_clear", "framing": "wide_first", "strict": True}},
        "shots": [
            {"id": "S1", "shot_size": "wide", "first_frame": "dim murky room with heavy shadows"},
        ],
    }
    p = tmp_path / "shots.json"
    p.write_text(json.dumps(table), encoding="utf-8")
    rc = lvp.main([str(p), "--mode", "keyframe"])
    assert rc == 1


def test_assemble_visual_policy_opt_in_and_legacy_unchanged():
    locks_legacy = {
        "style": {"default": {"light": "soft window light", "composition": "clean frame"}},
        "worlds": {"lab": "clean sunlit lab"},
        "characters": {},
    }
    shot = {"id": "S1", "segment": "lab", "shot_size": "wide", "first_frame": "wooden bench by window"}
    base_kf = asr.compile_request(shot, locks_legacy, {}, profile="keyframe")
    assert "open shadow detail" not in base_kf

    locks_bright = {**locks_legacy, "visual_policy": {"exposure": "bright_clear", "framing": "wide_first"}}
    bright_kf = asr.compile_request(shot, locks_bright, {}, profile="keyframe")
    assert "open shadow detail" in bright_kf and "Wide establishing view" in bright_kf

    # Low-key exemption MUST NOT inject daylight into a night shot
    night_shot = {**shot, "exposure_intent": "low_key", "exposure_reason": "observatory night"}
    night_kf = asr.compile_request(night_shot, locks_bright, {}, profile="keyframe")
    assert "natural daylight" not in night_kf and "key/rim fill light" in night_kf


def test_keyframe_exposure_and_min_median_luma(tmp_path: Path):
    assert acs.judge_exposure({})["status"] == "UNMEASURED"
    assert acs.judge_exposure({"mean": 0.58, "p95": 0.88, "dark_frac": 0.08, "clip_frac": 0.02})["status"] == "OK"
    assert acs.judge_exposure({"mean": 0.18, "p95": 0.45, "dark_frac": 0.65, "clip_frac": 0.0})["status"] == "UNDEREXPOSED"
    assert acs.judge_exposure({"mean": 0.42, "p95": 0.55, "dark_frac": 0.10, "clip_frac": 0.0})["status"] == "MUDDY"
    assert acs.judge_exposure({"mean": 0.85, "p95": 0.99, "dark_frac": 0.01, "clip_frac": 0.30})["status"] == "CLIPPED"
    assert acs.judge_exposure({"mean": 0.12, "p95": 0.30}, intent="low_key")["status"] == "LOWKEY_NO_KEY"
    assert acs.judge_exposure({"mean": 0.18, "p95": 0.72}, intent="low_key")["status"] == "OK"

    # Clip median luma floor
    dark_clip = acs.analyze_clip_metrics(lums=[22.0, 23.0, 22.5, 23.1, 22.8], maes=[0, 0.2, 0.3, 0.3, 0.3], min_median_luma=55.0)
    assert dark_clip["status"] == "UNDEREXPOSED_CLIP" and not dark_clip["usable"]
    bright_clip = acs.analyze_clip_metrics(lums=[132.0, 133.0, 132.5, 133.1, 132.8], maes=[0, 0.2, 0.3, 0.3, 0.3], min_median_luma=55.0)
    assert bright_clip["status"] == "PASS" and bright_clip["usable"]


def test_transition_intent_choreography_and_kinematic_gates():
    # Empty input returns cleanly
    assert lvp.lint_shot_transitions([]) == []

    # Legal interleaved sequence: match cut -> heavy transition -> steady wide hold -> FLF2V time_lapse with end_frame
    good_seq = [
        {"id": "S1", "shot_size": "wide", "transition_intent": "shape_match",
         "first_frame": "bright sunlit wooden table with round ceramic cup centered"},
        {"id": "S2", "shot_size": "wide", "transition_intent": "push_to_black",
         "first_frame": "bright hallway leading into dark coat shoulder, crisp key light illuminates doorway"},
        {"id": "S3", "shot_size": "wide",
         "first_frame": "bright open courtyard hold after transition"},
        {"id": "S4", "shot_size": "wide", "transition_intent": "time_lapse", "end_frame": "S4-end.png",
         "first_frame": "locked-off street view shifting from morning daylight to warm dusk",
         "camera": "locked-off tripod, zero camera movement"},
    ]
    pol = {"exposure": "bright_clear", "framing": "wide_first", "max_close_ratio": 0.30, "max_dark_ratio": 0.30}
    assert lvp.lint_shot_sequence(good_seq, visual_policy=pol, locked=True) == []

    # Negative counterexamples: stacked heavy transitions + FLF2V missing end_frame + unknown intent
    bad_seq = [
        {"id": "B1", "transition_intent": "whip_pan"},
        {"id": "B2", "transition_intent": "flash_white"},
        {"id": "B3", "transition_intent": "flf2v_morph"},
        {"id": "B4", "transition_intent": "nonexistent_fx"},
    ]
    bad_codes = {i["code"] for i in lvp.lint_shot_transitions(bad_seq, locked=True)}
    assert {"consecutive_heavy_transition", "transition_requires_end_frame", "transition_intent_unknown"}.issubset(bad_codes)

    # Single-shot kinematic conflicts: time_lapse + camera pan, whip_pan + locked-off tripod
    tl_bad = lvp.lint_shot_prompt({
        "id": "T1",
        "transition_intent": "time_lapse",
        "first_frame": "wide city street",
        "camera": "slow pan right across buildings",
    })
    assert any(i["code"] == "timelapse_camera_movement" and i["severity"] == "error" for i in tl_bad)

    wp_bad = lvp.lint_shot_prompt({
        "id": "T2",
        "transition_intent": "whip_pan",
        "first_frame": "wide street",
        "camera": "locked-off static tripod",
    })
    assert any(i["code"] == "whip_pan_locked_camera" and i["severity"] == "error" for i in wp_bad)
