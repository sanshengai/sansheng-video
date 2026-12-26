"""镜头表外层格式：手册里的例子能直接编译，写错时报错说清怎么改。"""
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/assemble_shot_requests.py"


def handbook_table():
    text = (ROOT / "references/shot-card.md").read_text(encoding="utf-8")
    return json.loads(re.search(r"```json\n(.*?)```", text, re.S).group(1))


def compile_table(tmp_path, data):
    table = tmp_path / "shots.json"
    table.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return subprocess.run([sys.executable, str(SCRIPT), str(table), "--out", str(tmp_path / "out"), "--lint"],
                          capture_output=True, text=True)


@pytest.mark.parametrize("style", ["classic", "card"])
def test_handbook_example_compiles(tmp_path, style):
    data = handbook_table()
    data["shots"][0]["prompt_style"] = style
    result = compile_table(tmp_path, data)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("change, hint", [
    (lambda d: d["locks"].update(style="warm light"), "locks.style"),
    (lambda d: d["locks"].update(worlds="a room"), "locks.worlds"),
    (lambda d: d["locks"]["worlds"].update(house={"desc": "a room"}), "locks.worlds.house"),
    (lambda d: d["locks"]["characters"].update(he={"desc": "a woman"}), "locks.characters.he"),
    (lambda d: d["shots"][0].update(camera={"move": "static shot"}), "camera 直接写在镜头上时须为文字"),
    (lambda d: d["shots"][0].update(action={"move": "pushes door"}), "action 直接写在镜头上时须为文字"),
    (lambda d: d.pop("locks"), "缺 locks"),
    (lambda d: d.update(shots=[]), "缺 shots"),
    (lambda d: d.update(shots=["S01"]), "镜头对象"),
    (lambda d: d.clear(), "缺 shots"),
])
def test_wrong_shape_says_how_to_fix(tmp_path, change, hint):
    data = handbook_table()
    change(data)
    result = compile_table(tmp_path, data)
    assert result.returncode != 0
    assert hint in result.stderr and "Traceback" not in result.stderr


def test_structured_style_dict_remains_legal(tmp_path):
    data = handbook_table()
    data["locks"]["style"]["default"] = {"anchor": "Live-action", "light": "soft natural light"}
    data["locks"]["worlds"]["empty_stub"] = {}
    result = compile_table(tmp_path, data)
    assert result.returncode == 0, result.stdout + result.stderr
