"""Exercise the public CLI on small, locally generated media."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

CLI = Path(__file__).resolve().parents[1] / "scripts" / "muse_review.py"


def clip(root, seconds=4, audio=None, source="testsrc2", vf=None):
    if not all(shutil.which(tool) for tool in ("ffprobe", "ffmpeg")):
        pytest.skip("ffmpeg and ffprobe required")
    video = root / "test clip.mp4"
    cmd = ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"{source}=s=96x64:r=8:d={seconds}"]
    if audio:
        cmd += ["-f", "lavfi", "-i", audio, "-c:a", "aac"]
    if vf:
        cmd += ["-vf", vf, "-fps_mode", "vfr"]
    subprocess.run([*cmd, "-c:v", "mpeg4", "-movflags", "+faststart", str(video)], check=True)
    return video


def review(video, *options, seconds=4, audio="mute", ok=True):
    output = video.parent / "results" / "report.json"
    output.unlink(missing_ok=True)
    result = subprocess.run([sys.executable, str(CLI), "--video", str(video), "--out", str(output),
                             "--audio", audio, "--requested-seconds", str(seconds), *options],
                            capture_output=True, text=True)
    assert result.returncode == (0 if ok else 1), (result.stdout, result.stderr)
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["ok"] is ok
    assert report["status"] == ("needs_review" if ok else "rejected")
    assert bool(report["errors"]) != ok
    return report


def test_ambient_full_decode_and_hash(tmp_path):
    # Opposite-polarity channels would cancel if measured through a mono downmix.
    video = clip(tmp_path, seconds=18, audio="aevalsrc=0.1*sin(440*2*PI*t)|-0.1*sin(440*2*PI*t):d=18")
    digest = hashlib.sha256(video.read_bytes()).hexdigest()
    sheet = tmp_path / "contact.jpg"
    report = review(video, "--sha256", digest.upper(), "--sheet", str(sheet), seconds=18, audio="ambient")
    assert report["sha256"] == digest
    assert report["video"]["seconds"] == 18
    assert report["video"]["frames"] == 144
    assert report["audio"]["audible"]
    assert report["manual_review"]
    assert report["sample_times_s"][0] == 0
    assert report["sample_times_s"][-1] == 17.875
    assert {9.875, 10, 10.125} <= set(report["sample_times_s"])
    assert sheet.read_bytes().startswith(b"\xff\xd8")
    assert str(tmp_path) not in json.dumps(report)


def test_audio_tail_does_not_extend_video(tmp_path):
    video = clip(tmp_path, seconds=3, audio="sine=d=4")
    report = review(video, audio="ambient", ok=False)
    assert "duration_mismatch" in report["errors"]
    assert "audio_duration_mismatch" in report["errors"]
    assert report["video"]["seconds"] == 3
    assert report["audio"]["tracks"][0]["seconds"] == pytest.approx(4, abs=0.04)


def test_wrong_hash_and_unwanted_audio(tmp_path):
    video = clip(tmp_path, audio="sine=d=4")
    report = review(video, "--sha256", "0" * 64, ok=False)
    assert set(report["errors"]) == {"sha256_mismatch", "unexpected_audio"}


@pytest.mark.parametrize("audio,reason", [(None, "missing_audio"), ("anullsrc=d=4", "silent_audio")])
def test_planned_silence_and_missing_ambient(tmp_path, audio, reason):
    video = clip(tmp_path, audio=audio)
    report = review(video)
    assert report["audio"]["has_audio"] == bool(audio)
    assert not report["audio"]["audible"]
    assert reason in review(video, audio="ambient", ok=False)["errors"]


def test_vfr_uses_timestamps_instead_of_nominal_fps(tmp_path):
    video = clip(tmp_path, vf="select='gte(t,2)+not(mod(n,2))'")
    report = review(video)
    assert report["video"]["seconds"] == 4
    assert report["video"]["frames"] == 24


def test_repeated_holds_are_cues_only_and_both_boundaries_are_sampled(tmp_path):
    video = clip(tmp_path, seconds=30, source="color", vf="negate=enable='mod(floor(t),2)'")
    report = review(video, seconds=30)
    assert report["motion"]["still_ranges_s"]
    assert report["motion"]["possible_repeat_starts_s"]
    assert {10, 20} <= set(report["motion"]["possible_cuts_s"])
    assert {9.875, 10, 10.125, 19.875, 20, 20.125, 29.875} <= set(report["sample_times_s"])


def test_damaged_payload_with_valid_header(tmp_path):
    video = clip(tmp_path)
    data = video.read_bytes()
    video.write_bytes(data[:len(data) // 2])
    assert review(video, ok=False)["errors"]


def test_output_cannot_overwrite_the_source(tmp_path):
    video = tmp_path / "input.mp4"
    video.write_bytes(b"original")
    result = subprocess.run([sys.executable, str(CLI), "--video", str(video), "--out", str(video),
                             "--audio", "mute", "--requested-seconds", "4"], capture_output=True)
    assert result.returncode != 0
    assert video.read_bytes() == b"original"


def test_empty_invalid_missing_and_out_of_range(tmp_path):
    video = tmp_path / "missing.mp4"
    assert "missing_or_empty_input" in review(video, ok=False)["errors"]
    video.touch()
    assert "missing_or_empty_input" in review(video, ok=False)["errors"]
    for seconds in (3, 31):
        assert "invalid_requested_seconds" in review(video, seconds=seconds, ok=False)["errors"]
    video.write_bytes(b"not a movie")
    assert "invalid_sha256" in review(video, "--sha256", "", ok=False)["errors"]
    assert review(video, ok=False)["errors"]
