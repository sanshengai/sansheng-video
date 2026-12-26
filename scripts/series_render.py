"""Local render-only bridge to production_timeline and render_production."""
from __future__ import annotations

import json
import io
import math
from pathlib import Path
import shutil
import subprocess

import production_sound
import production_timeline as clock
from qa_delivery import judge_loudness, DEFAULT_TRUE_PEAK_MAX
import render_production
from series_director import direct
from series_revision import load, fingerprint

HERE = Path(__file__).resolve().parent
CODE = [HERE / name for name in (
    "series.py", "series_director.py", "series_render.py", "series_revision.py",
    "series.js", "series.css", "series_layout.js", "production_timeline.py", "check_readability.py",
    "render_production.py", "export_web_delivery.py", "runtime_support.py", "production_sound.py", "qa_delivery.py",
    "production_sound_review.py", "motion_review_schedule.py", "generate_sfx_tags.py",
)]


def media(source, ref, allowed):
    path = (source.parent / clock.nonempty(ref, "media")).resolve()
    if not path.is_file() or path.suffix.lower() not in allowed:
        raise ValueError(f"missing or unsupported local media {ref}")
    return path


def inspect(template, source, gsap):
    style, timeline = load(template), load(source)
    _, narration, promotion, selection = clock.resolve(source, timeline)
    decisions = direct(style, timeline)
    assets = {}
    visuals = {e["id"]: e["visual"] for e in timeline["events"] if "visual" in e}
    for i, row in enumerate(decisions):
        if row["component"] == "evidence":
            path = media(source, visuals[row["id"]]["image"], {".png", ".webp", ".jpg", ".jpeg"})
            row["image"] = f"image-{i}{path.suffix.lower()}"
            assets[row["image"]] = path
    if style["audio"]:
        mix = media(source, timeline["mix"], {".wav", ".m4a", ".mp3", ".aac", ".flac"})
        if abs(production_sound.probe_audio(mix) - timeline["duration"]) > .001:
            raise ValueError("supply the complete mix with the exact timeline duration")
        assets["mix" + mix.suffix.lower()] = mix
    inputs = {str(p): clock.digest(p) for p in (template, source, gsap, *CODE, *assets.values())}
    inputs.update({**narration, **promotion, **selection})
    return {"style": style, "decisions": decisions}, timeline, assets, inputs


def signature(template, gsap):
    return fingerprint({p.name: clock.digest(p) for p in CODE} |
                       {"template_digest": clock.digest(template), "gsap_digest": clock.digest(gsap)})


def html(style, duration, mix):
    w, h = style["canvas"]
    orientation = "portrait" if h > w else "landscape"
    font = min(w, h) * (.047 if h > w else .052) * style["scale"]
    css = ";".join("--" + k + ":" + style[k] for k in ("ink", "paper", "accent"))
    audio = (f'<audio id="mix" src="{mix}" data-start="0" data-duration="{duration}" '
             'data-track-index="1"></audio>') if mix else ""
    return f"""<!doctype html><html><head><meta charset="utf-8">
<link rel="stylesheet" href="series.css"></head><body>
<main data-composition-id="main" data-start="0" data-duration="{duration}" data-width="{w}"
 data-height="{h}" class="{orientation}" style="width:{w}px;height:{h}px;font-size:{font}px;{css}">
{audio}</main><script src="gsap.min.js"></script><script src="derived/events.js"></script>
<script src="plan.js"></script><script src="series.js"></script></body></html>"""


def compare_pixels(expected, actual):
    """Check the decoded film against the intended frame, including quiet slides."""
    if not expected or len(expected) != len(actual):
        raise ValueError("missing or malformed frame")
    contrast = max(expected) - min(expected)
    if contrast < 12:
        raise ValueError("empty reference frame")
    # Thumbnail correlation removes uniform differences in conversion range.
    a, b = sum(expected)/len(expected), sum(actual)/len(actual)
    x = [v-a for v in expected]
    y = [v-b for v in actual]
    norm = math.sqrt(sum(v*v for v in x) * sum(v*v for v in y))
    score = sum(v*w for v,w in zip(x,y))/norm if norm else 0
    if score < .85 or abs(a-b) > 12:
        raise ValueError(f"decoded frame differs from composition ({score:.3f})")
    return round(score, 4)


def check_pixels(project, movie, browser, canvas, events):
    from PIL import Image
    from playwright.sync_api import sync_playwright
    ordered = sorted((e for e in events if "visual" in e), key=lambda e: e["start"])
    anchors = [ordered[0], ordered[len(ordered)//2], ordered[-1]]
    frames = {0, *(math.floor(15*(e["start"]+e["end"])) for e in anchors)}
    scores = {}
    with sync_playwright() as pw:
        chrome = pw.chromium.launch(executable_path=str(browser), headless=True)
        try:
            page = chrome.new_page(viewport={"width": canvas[0], "height": canvas[1]}, offline=True)
            page.goto((project/"index.html").as_uri())
            page.evaluate("async()=>{await document.fonts.ready;await Promise.all([...document.images].map(i=>i.decode()))}")
            for f in sorted(frames):
                page.evaluate("t=>{window.__timelines.main.seek(t)}", f/30)
                with Image.open(io.BytesIO(page.screenshot())) as frame:
                    ref = frame.convert("L").resize((128, 96), Image.Resampling.BOX).tobytes()
                raw = subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-ss", f"{f/30:.9f}",
                    "-i", str(movie), "-frames:v", "1", "-vf", "scale=128:96:flags=area",
                    "-pix_fmt", "gray", "-f", "rawvideo", "-"], capture_output=True, check=True).stdout
                scores[str(f)] = compare_pixels(ref, raw)
        finally:
            chrome.close()
    return scores


def layout(project, browser, canvas):
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        chrome = pw.chromium.launch(executable_path=str(browser), headless=True)
        try:
            page = chrome.new_page(viewport={"width": canvas[0], "height": canvas[1]}, offline=True)
            errors = []
            page.on("pageerror", lambda err: errors.append(str(err)))
            page.goto((project / "index.html").as_uri())
            audit = page.evaluate((HERE / "series_layout.js").read_text())
            if errors:
                raise ValueError("; ".join(errors))
            return audit
        finally:
            chrome.close()


def prepare(project, source, gsap, browser, job):
    plan, timeline, assets, inputs = job
    project.mkdir(parents=True, exist_ok=False)
    dependencies = [Path(p) for p in inputs]
    files = {**assets, "gsap.min.js": gsap, "series.js": HERE/"series.js", "series.css": HERE/"series.css"}
    for name, path in files.items():
        dest = project / name
        shutil.copyfile(path, dest)
        if clock.digest(dest) != inputs[str(path)]:
            raise ValueError("media changed during staging")
        dependencies.append(dest)
    index, script = project / "index.html", project / "plan.js"
    mix = next((name for name in assets if name.startswith("mix.")), None)
    index.write_text(html(plan["style"], timeline["duration"], mix), encoding="utf-8")
    script.write_text("window.seriesPlan = " + clock.encoded(plan).replace("<", "\\u003c") + ";\n", encoding="utf-8")
    build = clock.export(source, project / "derived", dependencies + [index, script])
    if any(build["inputs"].get(k) != v for k, v in inputs.items()):
        raise ValueError("input changed during preparation")
    production_sound.preflight(project, timeline, build)
    return layout(project, browser, timeline["canvas"])


def loudness(movie, target):
    proc = subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-i", str(movie), "-vn",
                           "-af", "loudnorm=print_format=json", "-f", "null", "-"],
                          capture_output=True, text=True, check=True)
    measured, _ = json.JSONDecoder().raw_decode(proc.stderr[proc.stderr.rindex("{"):])
    lufs, tp = float(measured["input_i"]), float(measured["input_tp"])
    ok, reasons = judge_loudness(lufs, tp, target, DEFAULT_TRUE_PEAK_MAX)
    if not ok or not math.isfinite(tp):
        raise ValueError("audio QA: " + ", ".join(reasons))
    return {"lufs": lufs, "true_peak": tp}


def finish(project, source, runtime, browser, style):
    movie = project / "master.mp4"
    result = render_production.render(project, source, runtime, browser, movie, quality="high")
    result["frame_checks"] = check_pixels(project, movie, browser, style["canvas"], load(source)["events"])
    if style["audio"]:
        result["loudness"] = loudness(movie, style["target_lufs"])
    return result
