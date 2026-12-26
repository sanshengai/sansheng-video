import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import series
from series_director import CHOICES, direct, validate_style, treatment
from series_revision import apply, atomic, fingerprint, load, revise
from validate_edl import validate_edl


def example():
    return load(ROOT/"examples/series-style.json"), load(ROOT/"examples/series-episode.json")


def test_director_separates_math_and_captions():
    style, timeline = example()
    before = fingerprint(timeline)
    a, b = direct(style, timeline)
    assert a["motion"] > 0 and b["reason"] == "rest"
    assert b["data"]["points"] == [["起初", 30], ["调整后", 5]]
    assert fingerprint(timeline) == before
    style["layout"] = {"rank": "table"}
    assert direct(style, timeline)[1]["component"] == "table"


@pytest.mark.parametrize("change", [
    lambda t: t["facts"].clear(),
    lambda t: t["facts"]["delay"].update(source=""),
    lambda t: t["facts"]["delay"].update(points=[["a", 2], ["a", 8]]),
    lambda t: t["facts"]["delay"].update(points=[["a", 1], ["b", float("nan")]]),
    lambda t: t["facts"]["delay"].update(points=[["a", True], ["b", 1]]),
    lambda t: t["events"][-1].update(start=4.1),
    lambda t: t["events"][1].update(caption="字"*50),
    lambda t: t["events"][0]["visual"].update(title="读"*42),
    lambda t: t["events"][0].update(timing_basis="estimated"),
    lambda t: t.update(events=[]), lambda t: t.update(canvas=[720, 1280]),
    lambda t: t.update(mix="undeclared.wav"),
])
def test_director_refuses_bad_inputs(change):
    style, t = example()
    change(t)
    with pytest.raises(ValueError):
        direct(style, t)


def test_every_treatment():
    style, t = example()
    t["facts"]["one"] = {"unit": "m", "source": "test", "points": [["x", 3]]}
    kinds = set()
    for intent in CHOICES:
        v = {"intent": intent, "title": "Title"}
        if intent in ("compare", "process", "sequence", "verify", "cause", "conclude"):
            v["items"] = ["A", "B"]
        elif intent in ("answer", "explain"):
            v["body"] = "body"
        elif intent in ("cite", "show"):
            v["source"] = "source"
            if intent == "show":
                v["image"] = "test.png"
        elif intent in ("measure", "trend", "rank", "lookup"):
            v["fact"] = "one" if intent == "measure" else "delay"
        kinds.add(treatment(v, style, t["facts"])["component"])
    assert len(kinds) == 17


@pytest.mark.parametrize("bad", [{"accent": "#f8f6ef"}, {"layout": {"ask": "bars"}},
                                  {"gap": -1}, {"bookends": []}, {"scale": 0}])
def test_template_refuses(bad):
    with pytest.raises(ValueError):
        validate_style({**example()[0], **bad})


def change(data):
    return {"route": "B", "reason": "more concise", "base": fingerprint(data), "changes": [
        {"path": ["events", "@hook", "visual", "title"], "before": "时间花在哪儿了？", "after": "谁在等？"}]}


def test_roundtrip_and_no_replace(tmp_path):
    _, t = example()
    src, new, old, redo = [tmp_path/(x+".json") for x in ("s", "n", "o", "r")]
    atomic(src, t)
    patch = change(t)
    history = revise(src, patch, new)
    assert load(new)["events"][1:] == t["events"][1:]
    revise(new, history, old, "undo")
    revise(old, history, redo, "redo")
    assert old.read_bytes() == src.read_bytes() and redo.read_bytes() == new.read_bytes()
    with pytest.raises(FileExistsError):
        revise(src, patch, new)
    with pytest.raises(ValueError, match="stale"):
        revise(new, patch, tmp_path/"missing.json")
    assert not (tmp_path/"missing.json").exists()


def test_revision_transaction(tmp_path):
    _, t = example()
    src, out = tmp_path/"src.json", tmp_path/"out.json"
    atomic(src, t)
    patch = change(t)
    patch["changes"].append({"path": ["events", "@words", "end"], "before": 6, "after": 99})
    with pytest.raises(ValueError):
        revise(src, patch, out)
    assert not out.exists() and load(src) == t
    for ops in ([], [{"path": ["events"], "before": [], "after": [1]}]):
        with pytest.raises(ValueError):
            apply(t, ops)


def test_style_and_native_edits(tmp_path):
    style, _ = example()
    edl = load(ROOT/"examples/edl.json")
    (tmp_path/"assets").mkdir()
    (tmp_path/"assets/input.mp4").write_bytes(b"structure only")
    a = {"locks": {"worlds": {"intro": {}}}, "shots": [
        {"id": "a", "segment": "intro", "first_frame": "lake"}]}
    for route, doc, target, old, new in [
        ("C", edl, ["scenes", "0", "source"], "assets/input.mp4", "./assets/input.mp4"),
        ("A", a, ["shots", "@a", "first_frame"], "lake", "hill"),
        ("style", style, ["version"], "1", "2")
    ]:
        src, out = tmp_path/(route+".json"), tmp_path/(route+"2.json")
        atomic(src, doc)
        patch = {"route": route, "base": fingerprint(doc), "reason": "refine", "profile": "keyframe",
                 "changes": [{"path": target, "before": old, "after": new}]}
        revise(src, patch, out)
        assert load(out) != doc


@pytest.mark.parametrize("data", [None, [], {}, {"scenes": []}, {"clips": [{"in_s": 1}]},
                                  {"scenes": [{}]}, {"scenes": [None]}])
def test_empty_edl(data):
    assert not validate_edl(data)["passed"]


def test_alias_and_incomplete_edl():
    edl = load(ROOT/"examples/edl.json")
    scenes = edl.pop("scenes")
    row = scenes[0]
    row["source_file"] = row.pop("source")
    edl["cuts"] = scenes
    assert validate_edl(edl)["passed"] and "source" not in row
    row["timeline_end"] = float("inf")
    assert not validate_edl(edl)["passed"]
    del row["timeline_end"]
    assert not validate_edl(edl)["passed"]


@pytest.mark.parametrize("data", [[], [{}], [{"id": "../x", "source": "x"}],
                                  [{"id": "a", "source": "a"}, {"id": "A", "source": "b"}]])
def test_manifest(tmp_path, data):
    p = tmp_path/"list.json"
    atomic(p, data)
    with pytest.raises(ValueError):
        series.manifest(p)


def test_batch_preflight_retry_and_lock(monkeypatch, tmp_path):
    style, t = example()
    template, source, lock = [tmp_path/f"{k}.json" for k in ("theme", "ep", "lock")]
    atomic(template, style)
    atomic(source, t)
    fake = tmp_path/"fixture"
    fake.write_bytes(b"fixture")
    calls = []
    def prepare(project, *args):
        project.mkdir(parents=True)
        calls.append("plan-"+project.parent.name)
        if project.parent.name == "bad":
            raise ValueError("deliberate failure")
        return {"events": 3}
    def finish(project, *args):
        calls.append("render-"+project.parent.name)
        (project/"master.mp4").write_bytes(b"fixture")
        atomic(project/"master.render.json", {})
        return {"receipt": str(project/"master.render.json"), "output": str(project/"master.mp4")}
    monkeypatch.setattr(series.clock, "check", lambda _: True)
    monkeypatch.setattr(series, "locate_renderer", lambda _: True)
    monkeypatch.setattr(series.film, "prepare", prepare)
    monkeypatch.setattr(series.film, "finish", finish)
    monkeypatch.setattr(series.render_production, "verify", lambda path: {"output": str(path.parent/"master.mp4")})
    args = (template, fake, fake, fake, tmp_path/"runs")
    sample = series.run("sample", {"pilot": source}, *args)
    receipt = Path(sample["episodes"]["pilot"]["receipt"])
    with pytest.raises(ValueError):
        series.approve(receipt, " ", lock)
    series.approve(receipt, "test fixture", lock)
    calls.clear()
    jobs = {"good": source, "bad": source}
    report = series.run("batch", jobs, *args, lock)
    assert report["failures"] == ["bad"] and calls == ["plan-good", "plan-bad", "render-good"]
    r = series.run("batch", jobs, *args, lock)
    assert r["episodes"]["good"]["status"] == "reused"
    Path(report["episodes"]["good"]["movie"]).write_bytes(b"stale")
    assert series.run("batch", jobs, *args, lock)["episodes"]["good"]["status"] == "rendered_not_reviewed"
    def fail_gate(project, *args):
        calls.append("render-" + project.parent.name)
        raise series.DeliveryError("bad GOP")
    calls.clear()
    monkeypatch.setattr(series.film, "finish", fail_gate)
    stop = series.run("batch", {"first": source, "next": source}, *args, lock)
    assert stop["failures"] == ["first"]
    assert stop["episodes"]["next"]["status"] == "blocked"
    assert calls == ["plan-first", "plan-next", "render-first"]
    template.write_text(json.dumps({**style, "version": "2"}))
    with pytest.raises(ValueError, match="stale"):
        series.run("batch", jobs, *args, lock)


def test_pixels_and_sequence():
    compare = series.film.compare_pixels
    assert compare(b"\x00\xff", b"\x02\xfe") == 1
    for a, b in [(b"", b""), (b"\x00\xff", b"\xff\x00"), (b"\x00\xff", b"\x00\x00")]:
        with pytest.raises(ValueError):
            compare(a, b)
    s, t = example()
    s.update(sequence=["open", "rank"], quiet_intents=["open"])
    assert direct(s, t)[0]["motion"] == 0
    s["sequence"].insert(1, "explain")
    with pytest.raises(ValueError, match="sequence"):
        direct(s, t)


def test_audio_report_with_ffmpeg_trailer(monkeypatch):
    import subprocess

    def meter(*args, **kwargs):
        return subprocess.CompletedProcess([], 0, stderr='log\n{"input_i":"-16","input_tp":"-2"}\nfooter')
    monkeypatch.setattr(series.film.subprocess, "run", meter)
    assert series.film.loudness("fixture.mp4", -16)["true_peak"] == -2
    with pytest.raises(ValueError, match="audio QA"):
        series.film.loudness("fixture.mp4", -14)
