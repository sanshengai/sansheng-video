"""v5.0.1 regressions: each compile defect has a rejected case, a legal look-alike and an empty input."""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import assemble_shot_requests as asr
import lint_video_prompt as lvp

LOCKS = {
    "style": {"default": "Live-action documentary, soft natural light"},
    "worlds": {"yard": "A farmhouse courtyard"},
    "characters": {"li": "an elderly farmer in a navy jacket"},
    "names": {"li": "LI"},
    "refs": {"R1": {"use": "face and jacket of LI", "file": "li.png"}, "R2": {"use": "courtyard layout", "file": "yard.png"}},
}
ALL = [p for p in asr.PROFILES if p not in ("legacy", "keyframe")]
LOCKED = ["flow-i2v", "muse-i2v-action", "muse-i2v-still", "muse-i2v-continuous", "openweights-i2v"]


def shot(**kw):
    base = {"id": "S01", "segment": "yard", "seconds": 6, "characters": ["li"], "first_frame": "LI stands in the courtyard",
            "camera": "static shot", "action": "LI pushes the door halfway open", "ambient": "leaves sway",
            "ambience": "evening insects", "foley": "none"}
    base.update(kw)
    return base


def build(s, profile):
    return asr.compile_request(s, LOCKS, {}, profile=profile)


def codes(s, profile):
    row = asr.shot_dict_for_lint(s, LOCKS, {}, profile=profile)
    return {i["code"]: i["severity"] for i in asr.lint_shot_prompt(row, mode=asr._lint_mode_for(profile))}


# --- end frame -------------------------------------------------------------
@pytest.mark.parametrize("profile", ALL)
@pytest.mark.parametrize("key", ["end_frame", "last_frame"])
def test_end_frame_path_never_reaches_the_prompt(profile, key):
    text = build(shot(**{key: "frames/S01-end.png"}), profile)
    assert "S01-end" not in text and ".png" not in text


def test_flow_names_the_final_frame_only_when_there_is_one():
    assert "end frame locked as final frame" in build(shot(end_frame="e.png"), "flow-i2v")
    assert "end frame" not in build(shot(), "flow-i2v")
    assert "end frame" not in build(shot(end_frame=""), "flow-i2v")


def test_h3_keeps_the_end_frame_next_to_references():
    both = build(shot(refs=["R1", "R2"], end_frame="e.png"), "openweights-h3")
    assert "<Picture 2> = R1" in both and "<Picture 3> = R2" in both
    assert "<Picture 4> = end frame (6.58 seconds)" in both
    assert "end frame" not in build(shot(refs=["R1", "R2"]), "openweights-h3")


# --- light change ----------------------------------------------------------
@pytest.mark.parametrize("profile", LOCKED)
@pytest.mark.parametrize("ask", [
    {"transition_intent": "time_lapse", "end_frame": "e.png", "action": "daylight shifts to dusk"},
    {"action": "The sky slowly fades from bright blue to deep dusk"},
    {"light_change": True},
])
def test_light_change_is_not_pinned(profile, ask):
    s = shot(**ask)
    text = build(s, profile)
    assert not lvp.LIGHTING_LOCK_RE.search(text)
    assert "while the light changes as described" in text or "while only the light changes as described" in text
    assert ". Nothing else moves" not in text
    assert "light_change_vs_lock" not in codes(s, profile)


@pytest.mark.parametrize("profile", LOCKED)
@pytest.mark.parametrize("legal", [
    {"action": "LI turns toward the night market"},
    {"action": "LI lifts a light basket and moves to the door"},
    {"action": "LI walks on, daylight never shifts to dusk"},
    {"light_change": False, "transition_intent": "time_lapse", "action": "clouds race past"},
    {"action": ""},
])
def test_ordinary_shots_keep_the_light_lock(profile, legal):
    assert "lighting" in build(shot(**legal), profile)


def test_lint_rejects_light_lock_on_light_change():
    s = shot(transition_intent="time_lapse", end_frame="e.png", guard="keep the lighting consistent")
    assert codes(s, "flow-i2v")["light_change_vs_lock"] == "error"
    raw = {"raw_prompt": "Daylight shifts to dusk. Keep scene, subjects and lighting consistent."}
    assert "light_change_vs_lock" in {i["code"] for i in lvp.lint_shot_prompt(raw, mode="flow-i2v")}
    fine = {"raw_prompt": "Daylight shifts to dusk. Keep the farmer and the framing consistent."}
    assert "light_change_vs_lock" not in {i["code"] for i in lvp.lint_shot_prompt(fine, mode="flow-i2v")}
    assert lvp.shot_changes_light({}) is False


# --- endings ---------------------------------------------------------------
@pytest.mark.parametrize("profile", [p for p in ALL if p not in ("muse-i2v-still", "muse-i2v-continuous", "i2v-continuous")])
def test_action_match_is_not_frozen_by_default(profile):
    text = build(shot(transition_intent="action_match"), profile)
    assert "holds the exact end pose" not in text and "still in progress" in text
    assert "holds the exact end pose" in build(shot(), profile)
    assert "holds the exact end pose" in build(shot(transition_intent=""), profile)
    explicit = build(shot(transition_intent="action_match", end_state="hand on the half-open door"), profile)
    assert "hand on the half-open door" in explicit and "still in progress" not in explicit


def test_action_match_lint_flags_a_settled_ending_only():
    settled = shot(transition_intent="action_match", end_state="LI holds the pose")
    assert codes(settled, "flow-i2v")["action_match_settled_end"] == "warning"
    for ok in ("LI is still holding the latch", "the door never settles", ""):
        assert "action_match_settled_end" not in codes(shot(transition_intent="action_match", end_state=ok), "flow-i2v")
    assert "action_match_settled_end" not in codes(shot(end_state="LI holds the pose"), "flow-i2v")


# --- H3 fields -------------------------------------------------------------
def test_h3_soundscape_and_opening():
    text = build(shot(), "openweights-h3")
    assert "overall_soundscape: evening insects." in text and "none" not in text
    assert "[Shot 1] Live-action documentary, soft natural light. LI stands in the courtyard." in text
    assert "Very quiet" in build(shot(ambience="none", foley=""), "openweights-h3")
    # A real sound that merely contains the word stays.
    assert "nonexistent traffic" in build(shot(foley="nonexistent traffic"), "openweights-h3")


# --- references ------------------------------------------------------------
def test_flow_r2v_points_at_images_by_order():
    text = build(shot(refs=["R1", "R2"]), "flow-r2v")
    assert "Take face and jacket of LI from the first reference image; take courtyard layout from the second reference image." in text
    assert "R1" not in text and "R2" not in text
    assert "Image Refs" not in build(shot(refs=[]), "flow-r2v")


@pytest.mark.parametrize("entry", [{"use": "face"}, {"use": "face", "file": " "}, {"file": "a.png"}, "a.png", {}])
def test_incomplete_reference_is_explained(tmp_path, monkeypatch, entry):
    p = tmp_path / "shots.json"
    p.write_text(json.dumps({"locks": {**LOCKS, "refs": {"R1": entry}}, "shots": [shot(refs=["R1"])]}), encoding="utf-8")
    with pytest.raises(ValueError, match=r"S01 的参考图 R1 缺少"):
        asr.load(p, profile="flow-r2v")
    monkeypatch.setattr(sys, "argv", ["x", str(p), "--out", str(tmp_path / "o"), "--profile", "flow-r2v"])
    with pytest.raises(SystemExit, match="镜头表有误"):
        asr.main()


def test_unused_incomplete_reference_does_not_block(tmp_path):
    p = tmp_path / "shots.json"
    p.write_text(json.dumps({"locks": {**LOCKS, "refs": {"spare": {"use": "later"}}}, "shots": [shot()]}), encoding="utf-8")
    asr.load(p, profile="flow-r2v")


# --- Muse tables without a muse object --------------------------------------
@pytest.mark.parametrize("seconds,expected", [
    (6, ("0-2.4s", "2.4-6s")), (8.5, ("0-3.4s", "3.4-8.5s")), (10, ("0-4s", "4-10s")),
    (3, ("0-1.6s", "1.6-4s")), (None, ("0-4s", "4-10s")), ("6", ("0-4s", "4-10s")), (True, ("0-4s", "4-10s")),
])
def test_muse_template_follows_the_shot_length(seconds, expected):
    for profile in ("muse-i2v-action", "muse-t2v"):
        text = build(shot(seconds=seconds), profile)
        assert all(part in text for part in expected)
    still = build(shot(seconds=seconds), "muse-i2v-still")
    assert f"Timeline: 0-{expected[1].split('-')[1]} all figures" in still


# --- Grok, Flow sound -------------------------------------------------------
def test_grok_waits_after_a_line_only_when_there_is_one():
    assert "after final word" not in build(shot(), "grok-r2v")
    assert "after final word" not in build(shot(dialogue="  "), "grok-r2v")
    assert "after final word" in build(shot(dialogue="LI: Come in."), "grok-r2v")


def test_flow_sound_uses_the_documented_labels():
    text = build(shot(foley="wood creaks"), "flow-i2v")
    assert "Audio: SFX: wood creaks. Ambient noise: evening insects. No music, no speech, no human vocalizations." in text
    assert "SFX" not in build(shot(foley="none"), "flow-i2v")
    spoken = build(shot(dialogue="LI says: Come in."), "flow-i2v")
    assert "Dialogue: LI says: Come in." in spoken and "No music." in spoken and "no speech" not in spoken


# --- operator notes ---------------------------------------------------------
@pytest.mark.parametrize("note", ["Generate once only", "Submit only once.", "Do not retry", "只生成一次", "Generate one output only"])
def test_operator_notes_are_rejected_and_stripped(note):
    raw = f"Camera: static shot.\nGuard: No people, no loops. {note}\nAudio: wind."
    hits = {i["code"]: i["severity"] for i in lvp.lint_shot_prompt({"raw_prompt": raw}, mode="t2v")}
    assert hits["producer_directive_leak"] == "error"
    assert "producer_directive_leak" in {i["code"] for i in lvp.lint_shot_prompt({"action": "wind blows", "guard": note})}
    text = build(shot(guard=f"No people, no loops. {note}"), "muse-t2v")
    assert note.rstrip(".") not in text and "No people, no loops.\nAudio:" in text
    assert "producer_directive_leak" not in codes(shot(guard=note), "muse-t2v")


@pytest.mark.parametrize("legal", [
    "The turbine generates once and stops", "The geyser erupts once only", "LI does not retry the latch",
    "Generate a warm glow behind the window", "Render one side of the wall in shadow", "Submit to the wind",
    "Single take, one version of the farmer", "",
])
def test_narrative_that_sounds_like_a_note_is_kept(legal):
    assert lvp.strip_producer_directives(legal) == legal
    assert "producer_directive_leak" not in {i["code"] for i in lvp.lint_shot_prompt({"action": legal or " ", "camera": "static"})}


# --- handbook ---------------------------------------------------------------
def test_transition_handbook_keeps_locked_off_without_tripod():
    text = (Path(__file__).resolve().parents[1] / "references" / "transitions.md").read_text(encoding="utf-8")
    assert "tripod" not in text and "locked-off" in text
