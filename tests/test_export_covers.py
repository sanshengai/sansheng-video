import json
import sys
from pathlib import Path

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import export_covers as E  # noqa: E402


@pytest.fixture(autouse=True)
def no_profile(monkeypatch, tmp_path):
    monkeypatch.delenv("SANSHENG_VIDEO_PROFILE_DIR", raising=False)
    monkeypatch.setattr(E, "load_specs", lambda profile_dir=None: {k: [list(r) for r in v] for k, v in E.DEFAULT_SPECS.items()})


def master(tmp_path, size, name="m.png"):
    p = tmp_path / name
    img = Image.new("RGB", size)
    for x in range(0, size[0], 40):  # 有细节的画面，避免空图体积失真
        for y in range(0, size[1], 40):
            img.putpixel((x, y), (x % 255, y % 255, (x + y) % 255))
    img.save(p)
    return p


def test_landscape_exports_cover_and_thumb_with_hash_names(tmp_path):
    out = tmp_path / "out"
    assert E.main([str(master(tmp_path, (1920, 1080))), "--out-dir", str(out), "--stem", "ep07"]) == 0
    rec = json.loads((out / "ep07.covers.json").read_text())
    assert [(r["width"], r["height"]) for r in rec] == [(1200, 675), (640, 360)]
    for r in rec:
        f = out / r["name"]
        assert f.stat().st_size <= r["limit_kb"] * 1024
        assert E.check(f, E.DEFAULT_SPECS) == []
    assert rec[1]["name"].startswith("ep07-thumb-")


def test_portrait_uses_portrait_specs(tmp_path):
    out = tmp_path / "o"
    rec = E.export(master(tmp_path, (1080, 1920)), out, "ep01", E.DEFAULT_SPECS)
    assert (rec[0]["width"], rec[0]["height"]) == (720, 1280)


def test_rejects_wrong_aspect_instead_of_cropping_faces(tmp_path):
    with pytest.raises(ValueError, match="2%"):
        E.export(master(tmp_path, (1000, 1000)), tmp_path / "o", "x", E.DEFAULT_SPECS)


def test_check_rejects_png_oversize_and_unhashed_names(tmp_path):
    bad = tmp_path / "cover.webp"
    Image.new("RGB", (800, 800)).save(bad, "WEBP")
    errs = E.check(bad, E.DEFAULT_SPECS)
    assert any("尺寸" in e for e in errs) and any("SHA-256" in e for e in errs)
    png = tmp_path / "c.png"
    Image.new("RGB", (1200, 675)).save(png)
    assert any("WEBP" in e for e in E.check(png, E.DEFAULT_SPECS))


def test_refuses_to_overwrite_different_content(tmp_path):
    out = tmp_path / "o"
    rec = E.export(master(tmp_path, (1920, 1080)), out, "ep", E.DEFAULT_SPECS)
    (out / rec[0]["name"]).write_bytes(b"other")
    with pytest.raises(ValueError, match="拒绝覆盖"):
        E.export(master(tmp_path, (1920, 1080)), out, "ep", E.DEFAULT_SPECS)


def test_empty_stem_and_missing_args(tmp_path):
    with pytest.raises(ValueError):
        E.export(master(tmp_path, (1920, 1080)), tmp_path, "", E.DEFAULT_SPECS)
    with pytest.raises(SystemExit):
        E.main([str(master(tmp_path, (1920, 1080)))])


def test_profile_override_validated(tmp_path, monkeypatch):
    monkeypatch.undo()
    prof = tmp_path / "p"
    prof.mkdir()
    (prof / "profile.json").write_text(json.dumps({"delivery": {"covers": {"landscape": [[960, 540, 200]]}}}))
    assert E.load_specs(str(prof))["landscape"] == [[960, 540, 200]]
    (prof / "profile.json").write_text(json.dumps({"delivery": {"covers": {"landscape": [[960, "540"]]}}}))
    with pytest.raises(ValueError):
        E.load_specs(str(prof))
