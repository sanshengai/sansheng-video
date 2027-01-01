"""Title assets use the file next to the EDL, never a machine-specific fallback."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import assemble_edl as ae
import compile_edl
import production_plan as pp
import render_overlay as ro


@pytest.fixture
def title_font(tmp_path):
    candidates = ("/System/Library/Fonts/Supplemental/Arial.ttf",
                  "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", "C:/Windows/Fonts/arial.ttf")
    source = next((Path(p) for p in candidates if Path(p).is_file()), None)
    if source is None:
        pytest.skip("No system fixture face available")
    target = tmp_path / "type/title.ttf"
    target.parent.mkdir()
    target.write_bytes(source.read_bytes())
    return target


def card(text="Five", path="type/title.ttf"):
    return {"template": "chapter_card", "props": {"text": text, "font_file": path}}


def test_title_and_badge_are_independent(tmp_path, title_font):
    plan = pp.build_plan_from_narration("demo", [
        {"id": "clip", "duration_s": 2.0, "visual_intent": "metaphor",
         "truth_mode": "illustrative", "brief": "sky"}], width=640, height=360)
    shot = plan["shots"][0]
    shot["overlay"] = card()
    shot["fulfillment"] = dict(resolved_modality="direct_ai", conformed_file="clip.mp4",
                               on_screen_text="Source", on_screen_verified=False)
    for verified in (False, True):
        shot["fulfillment"]["on_screen_verified"] = verified
        tracks = compile_edl.compile_plan_to_edl_v2(plan, audio_mode="silent")["overlay_tracks"]
        assert tracks[0]["spec"] == card()
        assert len(tracks) == (1 if verified else 2)
        if not verified:
            assert tracks[1]["spec"] == {"template": "corner_citation", "props": {"text": "Source"}}
    fonts = []
    ro.render_card_png(card(), tmp_path / "title.png", asset_root=tmp_path, fonts=fonts)
    assert fonts[0]["sha256"] == hashlib.sha256(title_font.read_bytes()).hexdigest()


def test_title_rejects_invalid_requests(tmp_path, title_font):
    out = tmp_path / "out.png"
    for spec in (card(""), card("x\U0010ffff"), card(path="../x.ttf"), card(path="absent.ttf"),
                 card(path=""), card(path=str(title_font)), card(text="Wide" * 80)):
        with pytest.raises(ValueError):
            ro.render_card_png(spec, out, asset_root=tmp_path)
        assert not out.exists()
    title_font.write_bytes(b"bad font")
    with pytest.raises(ValueError):
        ro.render_card_png(card(), out, asset_root=tmp_path)
    assert not out.exists()


def test_image_overlay_duration_and_wrong_media(tmp_path):
    title = tmp_path / "title.png"
    Image.new("RGBA", (80, 80), "white").save(title)
    source = tmp_path / "clip.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=black:s=640x360:r=25:d=2.5",
                    "-c:v", "libx264", str(source)], check=True, timeout=30)
    doc = tmp_path / "edl.json"
    output = tmp_path / "out.mp4"

    def make(spec, apply=True):
        doc.write_text(json.dumps({
            "metadata": {"fps": 25, "width": 640, "height": 360, "total_duration": 2},
            "audio_mode": "silent",
            "scenes": [dict(id="a", source=source.name, source_in=.2, source_out=2.2,
                            timeline_start=0, timeline_end=2)],
            "overlay_tracks": [dict(timeline_start=0, timeline_end=2, spec=spec)]}))
        ae.assemble(str(doc), output_path=str(output), profile="master", apply_overlays=apply)

    renamed = tmp_path / "hidden.mov"
    renamed.write_bytes(title.read_bytes())
    for bad in ({"alpha_video": title.name}, {"alpha_video": renamed.name},
                {"image": title.name, "alpha_video": source.name}, {"image": "../escape.png"},
                {"image": ""}, {"image": source.name}, card(path="missing.ttf")):
        with pytest.raises((ValueError, OSError)):
            make(bad)
        assert not output.exists()
    with pytest.raises(ValueError, match="apply-overlays"):
        make({"image": title.name}, False)
    assert not output.exists()
    make({"image": title.name})
    pixels = subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(output), "-vf",
                                     "crop=2:2:16:16,format=gray", "-f", "rawvideo", "-"], timeout=30)
    assert len(pixels) == 4 * 50 and min(pixels) > 230
