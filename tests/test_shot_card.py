"""Shot cards: refused inputs, easily misjudged legal inputs, empty inputs, and per-model translation."""
import copy
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import assemble_shot_requests as asm  # noqa: E402
import shot_card  # noqa: E402

LOCKS = {
    "style": {"default": "Live-action documentary"}, "worlds": {"house": "An old timber house"},
    "characters": {"woman": "a woman in a grey apron"}, "names": {"woman": "The woman"},
    "refs": {"face": {"file": "face.png", "use": "face of the cook"}, "room": {"file": "room.png", "use": "shop interior"}},
}
CARD = {
    "purpose": "INTERNAL NOTE", "start": "The woman stands at a closed door", "end": "the door is half open",
    "action": {"who": "the woman", "move": "pushes the door", "amount": "until it is half open", "result": "daylight crosses the floor"},
    "camera": {"move": "the camera pushes in", "from": "a wide view", "to": "her hand"},
    "sound": {"sfx": "wood creaks", "ambience": "room tone"},
}


def table(card=CARD, **fields):
    shot = {"id": "S01", "segment": "house", "seconds": 6, "characters": ["woman"], **fields}
    if card is not None:
        shot["card"] = copy.deepcopy(card)
    return {"locks": copy.deepcopy(LOCKS), "shots": [shot]}


def build(tmp_path, data, profile, style="card"):
    path = tmp_path / "shots.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    loaded = asm.load(path, profile)
    shot = loaded["shots"][0]
    shot.setdefault("prompt_style", style)
    return asm.compile_request(shot, loaded["locks"], loaded.get("segments", {}), profile=profile)


@pytest.mark.parametrize("change, message", [
    ({"actoin": "typo"}, "不认识的字段"),
    ({"action": None}, "缺主要动作"),
    ({"action": {"who": "the woman"}}, "缺主要动作"),
    ({"action": {"verb": "push"}}, "action 须为文字"),
    ({"ending": "fade"}, "ending 须为"),
    ({"ending": "land_on_end_frame"}, "没有 end_frame"),
    ({"keep": ["The door"], "change": ["the door"]}, "同时写进 keep 和 change"),
    ({"refs": [{"id": "ghost", "take": "face"}]}, "未定义的参考图"),
    ({"refs": [{"id": "face"}]}, "id 和 take"),
    ({"refs": [{"id": "face", "take": "face"}, {"id": "face", "take": "hair"}]}, "出现两次"),
])
def test_bad_cards_are_refused(change, message):
    with pytest.raises(ValueError, match=message):
        shot_card.validate({"id": "S01", "card": {**CARD, **change}}, LOCKS)


@pytest.mark.parametrize("empty", [{}, None, [], ""])
def test_empty_card_is_refused_but_no_card_is_fine(empty):
    with pytest.raises(ValueError, match="为空"):
        shot_card.validate({"id": "S01", "card": empty}, LOCKS)
    assert shot_card.validate({"id": "S01"}, LOCKS) is None


def test_end_frame_conflicts_with_moving_ending():
    with pytest.raises(ValueError, match="有尾帧"):
        shot_card.validate({"id": "S01", "end_frame": "b.png", "card": {**CARD, "ending": "cut_in_motion"}}, LOCKS)


def test_ref_order_must_match_upload_order():
    refs = [{"id": "room", "take": "the counter"}, {"id": "face", "take": "her face"}]
    with pytest.raises(ValueError, match="顺序"):
        shot_card.validate({"id": "S01", "refs": ["face", "room"], "card": {**CARD, "refs": refs}}, LOCKS)
    shot_card.validate({"id": "S01", "refs": ["room", "face"], "card": {**CARD, "refs": refs}}, LOCKS)


def test_plain_text_values_are_legal():
    card = {"action": "rain runs down the glass", "camera": "static shot", "sound": "rain", "keep": "the window"}
    shot_card.validate({"id": "S01", "card": card}, LOCKS)


@pytest.mark.parametrize("profile", sorted(asm.CARD_PROFILES))
def test_every_profile_translates_without_leaks(tmp_path, profile):
    refs = {"refs": ["face", "room"]} if profile in ("flow-r2v", "omni-ref", "grok-r2v") else {}
    text = build(tmp_path, table(**refs), profile)
    assert "pushes the door" in text and "wood creaks" in text.lower()
    assert "INTERNAL NOTE" not in text
    assert not re.search(r"\.\.|  |\bNone\b|\{\}|: \.", text), text


def test_image_to_video_does_not_describe_the_picture_again(tmp_path):
    data = table(frame_image="door.png")
    assert "stands at a closed door" not in build(tmp_path, data, "flow-i2v")
    assert "stands at a closed door" in build(tmp_path, data, "flow-t2v")


@pytest.mark.parametrize("ending, wanted, unwanted", [
    ("settle", "By the end, the door is half open", "mid-motion"),
    ("cut_in_motion", "ends mid-motion", "By the end"),
    ("continue", "still going", "By the end"),
])
def test_ending_never_contradicts_itself(tmp_path, ending, wanted, unwanted):
    text = build(tmp_path, table({**CARD, "ending": ending}), "flow-i2v")
    assert wanted in text and unwanted not in text


def test_both_frames_keep_and_change(tmp_path):
    card = {"steps": ["shadows lengthen", "the sky turns blue", "the lantern lights"], "keep": ["the yard"], "change": ["daylight"]}
    text = build(tmp_path, table(card, frame_image="a.png", end_frame="b.png"), "flow-i2v")
    assert "end exactly on the last frame" in text
    assert text.index("shadows lengthen") < text.index("sky turns blue") < text.index("lantern lights")


def test_reference_numbering_per_model(tmp_path):
    refs = [{"id": "face", "take": "her face", "ignore": "the red sweater"}, {"id": "room", "take": "the counter"}]
    data = table({**CARD, "refs": refs})
    assert "From the first image" in build(tmp_path, data, "flow-r2v")
    omni = build(tmp_path, data, "omni-ref")
    assert "@image1" in omni and "@image2" in omni and "@image0" not in omni
    grok = build(tmp_path, data, "grok-r2v")
    assert "<IMAGE_0>" in grok and "<IMAGE_1>" in grok and "<IMAGE_2>" not in grok
    pinned = build(tmp_path, table({**CARD, "refs": refs}, frame_image="door.png"), "grok-r2v")
    assert "Use <IMAGE_1> only for her face" in pinned and "Use <IMAGE_2> only for the counter" in pinned


def test_h3_keeps_the_sections_runners_look_for(tmp_path):
    text = build(tmp_path, table(), "openweights-h3")
    for part in ("integrated_multimodal_description: [Shot 1]", "overall_soundscape: ", "non_diegetic_music: N/A"):
        assert part in text


def test_card_only_table_compiles_with_the_default_style(tmp_path):
    assert "pushes the door" in build(tmp_path, table(), "flow-i2v", style="classic")


def test_old_table_without_card_accepts_the_new_style(tmp_path):
    old = table(None, first_frame="A cup on a table", action="Steam rises", camera="static shot", ambient="dust drifts",
                end_state="the steam thins", ambience="room tone", foley="none")
    text = build(tmp_path, old, "flow-t2v")
    assert "A cup on a table" in text and "Steam rises" in text and "none" not in text.lower().split("audio:")[1]


def test_unknown_prompt_style_is_refused(tmp_path):
    with pytest.raises(ValueError, match="prompt_style"):
        build(tmp_path, table(prompt_style="fancy"), "flow-i2v")


def test_default_output_is_unchanged_by_the_option(tmp_path):
    src = ROOT / "evals/fixtures/legacy-shots.json"
    for name, extra in (("a", []), ("b", ["--prompt-style", "classic"])):
        subprocess.run([sys.executable, str(ROOT / "scripts/assemble_shot_requests.py"), str(src), "--profile", "muse-i2v-action",
                        *extra, "--out", str(tmp_path / name)], check=True, capture_output=True)
    assert (tmp_path / "a/all.txt").read_bytes() == (tmp_path / "b/all.txt").read_bytes()
