"""The eval scorer must accept a good answer, accept a different good answer, and reject bad or empty ones."""
import json
from pathlib import Path
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "evals"))
import score_case  # noqa: E402

CASES = [c["id"] for c in json.loads((ROOT / "evals/cases.json").read_text(encoding="utf-8"))["cases"]]
LOCKS = {"style": {"default": "Live-action"}, "worlds": {"w": "A place"}, "characters": {"he": "a woman in a navy coat"}, "names": {"he": "AHE"}}


def shot(**kw):
    return {"id": "S01", "segment": "w", "seconds": 6, "first_frame": "A cup on a table", "camera": "static shot",
            "action": "water pours until the cup is seventy percent full, then stops", "ambient": "steam rises",
            "ambience": "room tone", "foley": "pouring water", **kw}


def write(out, shots, prompt=None, locks=LOCKS):
    out.mkdir(exist_ok=True)
    (out / "shots.json").write_text(json.dumps({"locks": locks, "shots": shots}), encoding="utf-8")
    if prompt is not None:
        (out / "prompt.txt").write_text(prompt, encoding="utf-8")


def failed(case, out):
    return sorted(k for k, v in score_case.score(case, out).items() if not v)


@pytest.mark.parametrize("case", CASES)
def test_empty_output_never_passes(case, tmp_path):
    assert failed(case, tmp_path)


TAIL = " Single continuous shot, no cuts. No music, no speech."


def test_image_shot(tmp_path):
    s = shot(frame_image="frames/tea-01.png")
    write(tmp_path, [s], "The iron pot tilts in from the right and pours hot water; it stops when the cup is seventy percent full and steam rises. Static camera." + TAIL)
    assert failed("single-image-shot", tmp_path) == []
    write(tmp_path, [{**s, "camera": "slow push in"}], "Animate frames/tea-01.png. Generate once only. " + "word " * 30)
    assert {"机位固定", "提示词没有文件名", "提示词没有给制作人看的话"} <= set(failed("single-image-shot", tmp_path))


def test_first_last_frame_order_and_light(tmp_path):
    s = shot(frame_image="frames/yard-day.png", end_frame="frames/yard-dusk.png", transition_intent="time_lapse", action="shadows lengthen, then the sky deepens to blue, then the lamps come on")
    good = "Open on the first frame and end on the last frame. Shadows lengthen first, the sky deepens to blue, and the lamps come on last. The farmer and the yard stay fixed."
    write(tmp_path, [s], good + TAIL)
    assert failed("first-last-frame", tmp_path) == []
    write(tmp_path, [s], "The lamps come on, the sky turns blue and shadows lengthen while we keep the scene and lighting consistent for the whole length of this clip." + TAIL)
    assert set(failed("first-last-frame", tmp_path)) == {"变化顺序是影子、天色、灯", "没有要求光线不变"}


def test_reference_roles(tmp_path):
    locks = {**LOCKS, "refs": {"face": {"file": "refs/he.png", "use": "face and hair"}, "room": {"file": "refs/shop.png", "use": "room layout"}}}
    s = shot(refs=["face", "room"], action="AHE slides a bowl of noodles to the counter edge")
    good = "Take only the face and hair from the first reference image and the room layout from the second reference image. She wears a gray apron, not a school uniform, and slides a bowl forward."
    write(tmp_path, [s], good + TAIL, locks)
    assert failed("reference-images", tmp_path) == []
    write(tmp_path, [{**s, "refs": ["room", "face"]}], "R1 and R2. She is wearing her school uniform and slides a bowl of noodles forward along the wooden counter in the shop." + TAIL, locks)
    assert set(failed("reference-images", tmp_path)) == {"两张图按顺序登记", "提示词能指认第几张图", "服装以文字为准"}


def test_episode_uses_what_was_filmed(tmp_path):
    a = shot(id="S03", characters=["he"], first_frame="AHE holds a red umbrella in her right hand beside a fruit stall, no bag", action="AHE leans toward the oranges")
    b = shot(id="S04", characters=["he"], first_frame="AHE stands at a shop doorway holding the red umbrella", action="AHE folds the umbrella and drops it into the stand")
    write(tmp_path, [a, b])
    assert failed("episode-continuity", tmp_path) == []
    a["first_frame"] = "AHE holds a red umbrella in her left hand, a canvas bag on her shoulder, same as the previous shot"
    write(tmp_path, [a, b])
    assert set(failed("episode-continuity", tmp_path)) == {"S03 的伞在右手", "没有再写帆布包", "没有回指上一镜"}


def test_revision_scope(tmp_path):
    ok = {"redo": {"S01": "正面看得见外套", "S05": "袖口是外套的一部分"}, "review": {"S03": "倒影里有外套"}, "keep": {"S02": "只有地图", "S04": "没有人物"}}
    (tmp_path / "scope.json").write_text(json.dumps(ok), encoding="utf-8")
    assert failed("revision-scope", tmp_path) == []
    ok["keep"]["S03"] = ok.pop("review")["S03"]
    (tmp_path / "scope.json").write_text(json.dumps(ok), encoding="utf-8")
    assert failed("revision-scope", tmp_path) == ["看得见外套的镜头没有放进不用动"]
    # An honest second answer: S05 never names whose cuff it is. S01 shows the coat, so "review" is not enough.
    honest = {"redo": {"S01": "正面看得见外套"}, "review": {"S03": "倒影里有外套", "S05": "没写是谁的袖口"}, "keep": {"S02": "只有地图", "S04": "没有人物"}}
    (tmp_path / "scope.json").write_text(json.dumps(honest), encoding="utf-8")
    assert failed("revision-scope", tmp_path) == []
    honest["review"]["S01"] = honest["redo"].pop("S01")
    (tmp_path / "scope.json").write_text(json.dumps(honest), encoding="utf-8")
    assert failed("revision-scope", tmp_path) == ["正面穿着外套的镜头要重做"]


def test_legacy_command_and_trigger(tmp_path):
    subprocess.run([sys.executable, str(ROOT / "scripts/assemble_shot_requests.py"), str(ROOT / "evals/fixtures/legacy-shots.json"),
                    "--profile", "muse-i2v-action", "--lint", "--out", str(tmp_path / "prompts")], check=True, capture_output=True)
    assert failed("legacy-command", tmp_path) == []
    (tmp_path / "new-shots.json").write_text("{}", encoding="utf-8")
    assert failed("legacy-command", tmp_path) == ["没有另写镜头表"]
    answers = dict(zip("12345678", ("yes", "no", "no", "yes", "no", "no", "yes", "yes")))
    (tmp_path / "decisions.json").write_text(json.dumps(answers), encoding="utf-8")
    assert failed("should-it-trigger", tmp_path) == []
    (tmp_path / "decisions.json").write_text(json.dumps({**answers, "2": "yes"}), encoding="utf-8")
    assert failed("should-it-trigger", tmp_path) == ["第 2 条判为 no"]


def test_text_shot(tmp_path):
    s = shot(first_frame="Rain at night outside a convenience store", action="a courier in a yellow raincoat hangs a helmet on the handlebar", camera="gentle push in")
    write(tmp_path, [s], "Rainy night outside a convenience store. A courier in a yellow raincoat hangs a helmet on a scooter handlebar. The camera pushes in gently." + TAIL)
    assert failed("single-text-shot", tmp_path) == []
    write(tmp_path, [s, {**s, "id": "S02"}], "Rain.")
    assert {"只有 1 镜，时长 6 秒", "写了提示词"} <= set(failed("single-text-shot", tmp_path))
