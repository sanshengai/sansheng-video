"""Continuity: real mistakes are caught, ordinary editing is not, and empty input never passes as clean."""
import copy
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import continuity as c  # noqa: E402
import lint_video_prompt as lint  # noqa: E402


def table(*shots):
    return {"locks": {"worlds": {}, "characters": {}}, "shots": [{"id": f"S{i:02d}", "segment": "x", **s} for i, s in enumerate(shots, 1)]}


def person(**kw):
    return {"people": {"wang": kw}}


def levels(data, actual=None):
    return [(f["shot"], f["level"]) for f in c.compare(data, actual)]


# --- what must be caught -------------------------------------------------

def test_look_changes_are_conflicts_even_after_a_cutaway():
    data = table({"state": {"start": person(look="straw hat")}}, {}, {"state": {"start": person(look="grey cap")}})
    assert levels(data) == [("S03", "conflict")]


def test_object_turns_into_another_object():
    data = table({"state": {"end": {"props": {"pen": "wooden pencil"}}}}, {}, {"state": {"start": {"props": {"pen": "black fountain pen"}}}})
    assert levels(data) == [("S03", "conflict")]


def test_hand_swap_is_reported_once():
    data = table({"state": {"end": person(left="red umbrella", right="empty")}}, {"state": {"start": person(left="empty", right="red umbrella")}})
    found = c.compare(data)
    assert len(found) == 1 and found[0]["level"] == "conflict" and "换了手" in found[0]["message"]


def test_clip_overrides_plan():
    data = table({"state": {"end": person(right="red umbrella")}}, {"state": {"start": person(right="red umbrella")}})
    assert levels(data) == []
    actual = {"S01": {"end": person(right="empty")}}
    assert levels(data, actual) == [("S02", "conflict")]
    assert "成片" in c.compare(data, actual)[0]["message"]


# --- what must not be blocked --------------------------------------------

@pytest.mark.parametrize("a, b", [
    ("navy jacket", "a navy cotton jacket"), ("two cups", "two cup"), ("米色长袍", "米色宽袖长袍"), ("empty", "nothing"), ("空", ""), ("夜", "雪夜"),
])
def test_more_detail_is_not_a_change(a, b):
    assert c.same(a, b)


@pytest.mark.parametrize("a, b", [("navy jacket", "red jacket"), ("empty", "a cup"), ("草帽", "鸭舌帽"), ("wooden pencil", "black pen")])
def test_real_differences_are_not_smoothed_over(a, b):
    assert not c.same(a, b)


def test_stated_gap_becomes_a_note():
    data = table({"state": {"start": person(wears="winter coat")}}, {"gap": "years later", "state": {"start": person(wears="school uniform")}})
    assert levels(data) == [("S02", "note")]


def test_things_may_move_while_off_screen_but_not_across_a_direct_cut():
    before, after = {"props": {"phone": {"is": "black phone", "at": "on the notebook"}}}, {"props": {"phone": {"is": "black phone", "at": "in her hand"}}}
    assert levels(table({"state": {"end": before}}, {}, {"state": {"start": after}})) == [("S03", "note")]
    assert levels(table({"state": {"end": before}}, {"state": {"start": after}})) == [("S02", "conflict")]


def test_change_inside_one_shot_and_cutting_between_places_are_fine():
    data = table({"state": {"start": {**person(left="cup"), "place": "yard"}, "end": person(left="phone")}},
                 {"state": {"start": {**person(left="phone"), "place": "street"}}})
    assert levels(data) == []


# --- empty and malformed input -------------------------------------------

def test_no_state_is_said_out_loud():
    assert levels(table({}, {})) == [(None, "note")]


@pytest.mark.parametrize("shot, message", [
    ({"state": {}}, "只能写 start 和 end"), ({"state": {"start": {}}}, "至少一项"), ({"state": {"start": {"weather": "rain"}}}, "不认识"),
    ({"state": {"start": person(mood="sad")}}, "只能写"), ({"state": {"start": {"props": {"cup": {}}}}}, "道具"), ({"gap": " "}, "gap"),
])
def test_malformed_state(shot, message):
    with pytest.raises(ValueError, match=message):
        c.compare(table(shot))


def test_unknown_shot_in_actual():
    with pytest.raises(ValueError, match="不在镜头表"):
        c.compare(table({}), {"S99": {"end": person(left="cup")}})


# --- impact ---------------------------------------------------------------

@pytest.fixture
def story():
    return json.loads((ROOT / "evals/fixtures/revision-shots.json").read_text(encoding="utf-8"))


def groups(old, new, **kw):
    return {k: set(v) for k, v in c.impact(old, new, **kw).items()}


def test_wardrobe_change(story):
    new = copy.deepcopy(story)
    new["locks"]["characters"]["he"] = "a woman with a short bob in a mustard coat"
    assert groups(story, new) == {"redo": {"S01"}, "review": {"S03", "S05"}, "keep": {"S02", "S04"}, "removed": set()}


def test_nothing_changed_and_notes_do_not_count(story):
    new = copy.deepcopy(story)
    new["shots"][0]["note"] = "for the editor"
    assert groups(story, new)["keep"] == {"S01", "S02", "S03", "S04", "S05"}


def test_sound_only_change_keeps_the_picture(story):
    new = copy.deepcopy(story)
    new["shots"][3]["ambience"] = "distant thunder"
    out = c.impact(story, new)
    assert set(out["review"]) == {"S04"} and not out["redo"] and "声音" in out["review"]["S04"]


def test_unknown_field_is_never_ignored(story):
    new = copy.deepcopy(story)
    new["shots"][1]["brand_new_option"] = 1
    assert groups(story, new)["redo"] == {"S02"}


def test_replaced_file_added_and_removed_shots(story):
    old = copy.deepcopy(story)
    old["shots"][1]["frame_image"] = "frames/S02.png"
    new = copy.deepcopy(old)
    new["shots"] = [*new["shots"][:4], {**new["shots"][4], "id": "S06"}]
    out = groups(old, new, changed_files=["elsewhere/S02.png"])
    assert out["redo"] == {"S02", "S06"} and out["removed"] == {"S05"}


def test_changed_ending_asks_to_look_at_the_next_shot(story):
    new = copy.deepcopy(story)
    new["shots"][0]["end_state"] = "she has already left the frame"
    out = groups(story, new)
    assert out["redo"] == {"S01"} and "S02" in out["review"]


def test_pronouns_are_not_names():
    locks = {"names": {"he": "HE"}}
    assert not c._mentions({"action": "he and the dog run"}, "he", locks) and c._mentions({"action": "HE runs"}, "he", locks)


# --- judging and repairs --------------------------------------------------

def clean():
    return {k: False for k in c.VETOES}


def test_one_veto_rejects_and_silence_is_not_a_pass():
    out = c.judge({"a": clean(), "b": {**clean(), "face_or_hand": True}, "c": {"physics": False}})
    assert [out[k]["result"] for k in "abc"] == ["accept", "reject", "unjudged"]


@pytest.mark.parametrize("bad, message", [({}, "没有审片记录"), ({"a": {"score": 9}}, "不打分"), ({"a": {"physics": 0.2}}, "true 或 false")])
def test_scores_and_empty_reviews_are_refused(bad, message):
    with pytest.raises(ValueError, match=message):
        c.judge(bad)


def test_rewrite_changes_exactly_one_factor(story, tmp_path):
    log = tmp_path / "rework.jsonl"
    entry = {"shot": "S01", "kind": "rewrite", "factor": "camera", "why": "camera drifted"}
    new = copy.deepcopy(story)
    new["shots"][0]["camera"] = "the camera pushes in"
    c.rework(log, entry, story, new)
    new["shots"][0]["action"] = "AHE turns around"
    with pytest.raises(ValueError, match="一次只改一个因素"):
        c.rework(log, entry, story, new)
    with pytest.raises(ValueError, match="没有改动"):
        c.rework(log, entry, story, story)
    with pytest.raises(ValueError, match="改前、改后"):
        c.rework(log, entry)
    assert len(log.read_text(encoding="utf-8").splitlines()) == 1


def test_reroll_keeps_the_prompt_and_stops_after_two(story, tmp_path):
    log = tmp_path / "rework.jsonl"
    entry = {"shot": "S01", "kind": "reroll", "why": "extra finger"}
    changed = copy.deepcopy(story)
    changed["shots"][0]["camera"] = "pan left"
    with pytest.raises(ValueError, match="运镜"):
        c.rework(log, entry, story, changed)
    c.rework(log, entry)
    c.rework(log, entry)
    with pytest.raises(ValueError, match="换一条路"):
        c.rework(log, entry)
    c.rework(log, {**entry, "switch": "split into two shots"})
    c.rework(log, {"shot": "S02", "kind": "post", "why": "add a sound"})


# --- command line ---------------------------------------------------------

def cli(*args):
    return subprocess.run([sys.executable, str(ROOT / "scripts/continuity.py"), *map(str, args)], capture_output=True, text=True)


def test_observe_then_next(tmp_path):
    shots, clip, seen = tmp_path / "shots.json", tmp_path / "a.mp4", tmp_path / "actual.json"
    data = table({"state": {"end": person(right="umbrella")}}, {"state": {"start": person(right="umbrella")}})
    shots.write_text(json.dumps(data), encoding="utf-8")
    clip.write_bytes(b"clip")
    before = shots.read_bytes()
    out = cli("observe", shots, "S01", "--actual", seen, "--clip", clip, "--state", json.dumps({"end": person(right="empty")}))
    assert out.returncode == 0 and "S02" in out.stdout and shots.read_bytes() == before
    got = json.loads(cli("next", shots, "S02", "--actual", seen).stdout)["start_from"]
    assert got[0]["value"] == "empty" and got[0]["seen_in_clip"] is True
    assert cli("check", shots, "--actual", seen).returncode == 1
    bad = cli("observe", shots, "S01", "--actual", seen, "--clip", tmp_path / "none.mp4", "--state", '{"end": {"time": "night"}}')
    assert bad.returncode != 0 and "找不到成片" in bad.stderr


def test_board_quotes_known_models_only_and_asks_once_per_look(tmp_path):
    Image.new("RGB", (320, 180), "teal").save(tmp_path / "a.png")
    data = table({"seconds": 6, "flow_model": "omni-1.2", "frame_image": "a.png"}, {"seconds": 6, "profile": "unlisted", "frame_image": "a.png"})
    data["locks"]["style"] = {"default": "ink"}
    shots, sheet, looks = tmp_path / "shots.json", tmp_path / "board.jpg", tmp_path / "looks.json"
    shots.write_text(json.dumps(data), encoding="utf-8")
    out = cli("board", shots, "--out", sheet, "--takes", 2, "--looks", looks)
    assert out.returncode == 0 and "预计 36 积分" in out.stdout and "S02" in out.stdout and "给作者看一次" in out.stdout
    assert cli("approve", shots, "--looks", looks, "--words", "可以，就这样", "--board", sheet).returncode == 0
    assert "可以直接生成" in cli("board", shots, "--out", sheet, "--looks", looks).stdout
    data["locks"]["style"] = {"default": "oil paint"}
    shots.write_text(json.dumps(data), encoding="utf-8")
    assert "新画风" in cli("board", shots, "--out", sheet, "--looks", looks).stdout
    data["shots"][1].pop("frame_image")
    shots.write_text(json.dumps(data), encoding="utf-8")
    missing = cli("board", shots, "--out", sheet)
    assert missing.returncode == 1 and "还缺画面：S02" in missing.stdout


@pytest.mark.parametrize("sec, res, want", [(6, "720p", 18), (10, "720p", 30), (12, "720p", 42), (15, "360p", 20)])
def test_only_the_extra_seconds_cost_more(sec, res, want):
    assert c.estimate(table({"seconds": sec, "resolution": res, "flow_model": "omni-1.2"})) == (want, [])


@pytest.mark.parametrize("shot", [{"seconds": 16, "flow_model": "omni-1.2"}, {"flow_model": "omni-1.2"}, {"seconds": 6}, {"seconds": 6, "flow_model": "omni-1.2", "resolution": "4K"}])
def test_unknown_price_is_reported_not_guessed(shot):
    assert c.estimate(table(shot)) == (0, ["S01"])


def test_model_facts_carry_source_and_date():
    facts = json.loads((ROOT / "references/model-facts.json").read_text(encoding="utf-8"))
    assert facts["models"]
    for name, row in facts["models"].items():
        assert "checked" in row and "sources" in row, name
        assert not row["checked"] or (re.fullmatch(r"\d{4}-\d\d-\d\d", row["checked"]) and all(u.startswith("https://") for u in row["sources"]) and row["sources"]), name


def test_empty_table(tmp_path):
    shots = tmp_path / "shots.json"
    shots.write_text('{"locks": {}, "shots": []}', encoding="utf-8")
    out = cli("check", shots)
    assert out.returncode != 0 and "没有镜头" in out.stderr


# --- prompt hints ---------------------------------------------------------

def hints(text="", camera="", mode="flow-i2v"):
    return {i["code"] for i in lint._check_prompt_hints(" ".join((text, camera)), camera, mode)}


@pytest.mark.parametrize("text, code", [
    ("The same woman walks on", "back_reference"), ("lit as in the previous shot", "back_reference"), ("continues from S03", "back_reference"), ("服装同上", "back_reference"),
    ("warm light at 3200K", "color_value"), ("a wall in #FFAA00", "color_value"), ("camera on a tripod", "tripod_word"),
])
def test_hints_fire_and_never_block(text, code):
    found = lint.lint_shot_prompt({"action": text, "camera": "static shot"}, mode="flow-i2v")
    assert [i["severity"] for i in found if i["code"] == code] == ["warning"]


@pytest.mark.parametrize("text", [
    "", "her clothes stay the same throughout", "the same woman as in the first image", "the same man throughout", "a 4K screen on the desk",
    "locked-off camera", "no tripod in view", "the last person leaves", "He weighs 5000 kg",
])
def test_ordinary_wording_gets_no_hint(text):
    assert hints(text) == set()


def test_stacked_moves():
    assert "stacked_camera_moves" in hints(camera="pan left while tilting up and zooming in")
    for one in ("slow push in", "the camera pushes in, no pan or tilt", "static shot, zero pan, tilt, zoom or dolly", "handheld, gentle"):
        assert hints(camera=one) == set(), one
