"""Tests for Phase 1A public audio engine: DSP ingest, orthogonal resolver, coverage & BGM stitcher."""
from __future__ import annotations

import json
import math
from pathlib import Path
import struct
import sys
import wave

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import audio_dsp_ingest as dsp
import audio_resolver as ar
import bgm_stitcher as stitcher


def _write_synth_wav(path: Path, samples: list[float], sr: int = 22050) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        raw = b"".join(struct.pack("<h", max(-32767, min(32767, int(s * 32767)))) for s in samples)
        wf.writeframes(raw)
    return path


def test_dsp_ingest_analyzes_synthetic_bgm_and_sfx(tmp_path):
    sr = 22050
    # 1. Synthetic 6s low-frequency rhythmic pulse (120 BPM = 2 beats/sec, sub-vocal 180Hz)
    bgm_samples = []
    for i in range(sr * 6):
        t = i / sr
        beat_env = 0.25 + 0.20 * math.exp(-((t % 0.5) * 8.0))
        bgm_samples.append(beat_env * math.sin(2.0 * math.pi * 180.0 * t))
    bgm_wav = _write_synth_wav(tmp_path / "pulse.wav", bgm_samples, sr)
    info = dsp.analyze_audio_file(bgm_wav, kind="music", vocals="none")
    assert 5900 <= info["duration_ms"] <= 6100
    assert info["vocal_band_ratio"] < 0.25
    assert info["dialogue_fit"] == "excellent"
    assert 1 <= info["energy"] <= 5
    assert info["loop_status"] in ("verified_seamless", "crossfade_loopable")
    assert info["loop_window_ms"] is not None

    # 2. Synthetic 0.8s SFX click starting at 120ms
    sfx_samples = []
    for i in range(int(sr * 0.8)):
        t = i / sr
        if 0.12 <= t <= 0.28:
            env = math.exp(-((t - 0.12) * 28.0))
            sfx_samples.append(0.7 * env * math.sin(2.0 * math.pi * 1200.0 * t))
        else:
            sfx_samples.append(0.0)
    sfx_wav = _write_synth_wav(tmp_path / "click.wav", sfx_samples, sr)
    sinfo = dsp.analyze_audio_file(sfx_wav, kind="sfx")
    assert sinfo["transient_ms"] is not None
    assert 90 <= sinfo["transient_ms"]["onset_ms"] <= 150
    assert sinfo["transient_ms"]["active_duration_ms"] <= 350

    # Core record validation rejects unknown fields & R4
    bad_core = {"asset_id": "a1", "kind": "music", "class_id": "BGM_TECH", "tier": "core", "mood": "unknown", "energy": None, "rights_tier": "R4"}
    errs = dsp.validate_core_record(bad_core)
    assert any("mood" in e for e in errs)
    assert any("r4" in e for e in errs)


def test_bgm_stitcher_extends_short_loop_cleanly(tmp_path):
    sr = 22050
    samples = [0.25 * math.sin(2.0 * math.pi * 220.0 * (i / sr)) for i in range(sr * 6)]
    src = _write_synth_wav(tmp_path / "short_bgm.wav", samples, sr)
    out = tmp_path / "long_bgm.wav"
    res = stitcher.stitch_bgm(
        src, out, target_duration_s=15.0,
        loop_window_ms={"in_ms": 1000, "out_ms": 5000, "xfade_ms": 500},
    )
    assert res["mode"] == "stitched_loop"
    assert res["loops"] >= 2
    assert abs(res["actual_duration_s"] - 15.0) <= 0.15


def test_audio_resolver_local_first_tolerance_fatigue_and_gap_receipts():
    # Empty catalog rejected cleanly (fallback_allowed=False)
    empty = ar.resolve_audio({"schema": ar.SCHEMA_ID, "assets": []}, kind="music", class_id="BGM_TECH")
    assert empty["status"] == "gap"
    assert empty["gap_receipt"]["reason"] == "catalog_empty"
    assert empty["gap_receipt"]["fallback_allowed"] is False

    sha = "b" * 64
    catalog = {
        "schema": ar.SCHEMA_ID,
        "assets": [
            {
                "asset_id": "bgm-explain-01",
                "title": "Clean Pulse",
                "kind": "music",
                "class_id": "BGM_EXPLAIN",
                "tier": "core",
                "mood": "focused",
                "energy": 3,
                "dialogue_fit": "excellent",
                "vocals": "none",
                "texture": "electronic",
                "sync_policy": "bed",
                "rights_tier": "R0",
                "duration_ms": 60000,
                "file_path": "clean.mp3",
                "sha256": sha,
            },
            {
                "asset_id": "bgm-explain-02",
                "title": "Clean Pulse Alt",
                "kind": "music",
                "class_id": "BGM_EXPLAIN",
                "tier": "core",
                "mood": "focused",
                "energy": 3,
                "dialogue_fit": "duck_required",
                "vocals": "none",
                "texture": "synth_pad",
                "sync_policy": "bed",
                "rights_tier": "R0",
                "duration_ms": 60000,
                "file_path": "clean2.mp3",
                "sha256": sha,
            },
            {
                "asset_id": "bgm-lyrics-bad",
                "title": "Pop Song",
                "kind": "music",
                "class_id": "BGM_TECH",
                "tier": "core",
                "mood": "focused",
                "energy": 3,
                "dialogue_fit": "clash_avoid",
                "vocals": "lyrics",
                "texture": "electronic",
                "sync_policy": "bed",
                "rights_tier": "R0",
                "duration_ms": 60000,
                "file_path": "lyrics.mp3",
                "sha256": sha,
            },
            {
                "asset_id": "sfx-whoosh-01",
                "title": "Air Swish",
                "kind": "sfx",
                "class_id": "SFX_SWISH",
                "sound_id": "swish.air.01",
                "tier": "core",
                "mood": "focused",
                "energy": 2,
                "dialogue_fit": "excellent",
                "texture": "airy",
                "sync_policy": "edit_point",
                "actions": ["transition", "slide"],
                "rights_tier": "R1",
                "duration_ms": 480,
                "transient_ms": {"onset_ms": 15, "main_transient_ms": 120, "peak_ms": 140, "tail_end_ms": 450, "active_duration_ms": 435},
                "file_path": "whoosh.mp3",
                "sha256": sha,
            },
        ],
    }

    # 1. Unknown vocabulary MUST NOT trigger external fallback
    unk = ar.resolve_audio(catalog, kind="music", class_id="火星科幻不存在")
    assert unk["status"] == "gap"
    assert unk["gap_receipt"]["reason"] == "unknown_vocabulary"
    assert unk["gap_receipt"]["fallback_allowed"] is False

    # 2. Exact match in Chinese alias + dialogue safety filters out lyrics track
    hit = ar.resolve_audio(catalog, kind="music", class_id="理性科普", mood="专注", energy=3, under_dialogue=True)
    assert hit["status"] == "matched"
    assert hit["selected"]["asset_id"] == "bgm-explain-01"
    assert hit["match_tier"] == "exact"

    # 3. Anti-fatigue decay rotates to second track when first was just used
    rot = ar.resolve_audio(catalog, kind="music", class_id="BGM_EXPLAIN", mood="focused", energy=3, under_dialogue=True, recent_asset_ids=["bgm-explain-01"])
    assert rot["selected"]["asset_id"] == "bgm-explain-02"
    assert rot["selected"]["acoustic_nudge"] is not None

    # 4. Pragmatic 10-20% substitute: BGM_TECH under dialogue falls smoothly to BGM_EXPLAIN (never lyrics track)
    sub = ar.resolve_audio(catalog, kind="music", class_id="科技脉冲", mood="理性", energy=3, under_dialogue=True)
    assert sub["status"] == "matched"
    assert sub["selected"]["asset_id"] == "bgm-explain-01"
    assert sub["selected"]["match_tier"] in ("exact", "pragmatic_substitute")

    # 5. Opposite polarity / missing foley action triggers honest gap_receipt with fallback_allowed=True
    miss = ar.resolve_audio(catalog, kind="sfx", class_id="SFX_FOLEY", action="subway_door_close")
    assert miss["status"] == "gap"
    assert miss["gap_receipt"]["reason"] == "no_eligible_asset"
    assert miss["gap_receipt"]["fallback_allowed"] is True

    # 6. Event window hard constraint rejects SFX longer than window
    too_long = ar.resolve_audio(catalog, kind="sfx", class_id="SFX_SWISH", event_window_ms=200)
    assert too_long["status"] == "gap"

    # 7. Coverage report detects gaps accurately
    cov = ar.coverage_report(catalog)
    assert cov["core_bgm"] == 3
    assert cov["core_sfx"] == 1
    assert cov["complete"] is False
    assert cov["bgm_gaps"]["BGM_TENSION"] == 4


@pytest.mark.parametrize("args", [["--help"], ["--catalog", "missing.json", "resolve", "--help"]])
def test_audio_resolver_cli_help_starts(args):
    """Unescaped `%` in argparse help aborts the whole CLI on Python 3.14."""
    import subprocess
    script = Path(ar.__file__).resolve()
    res = subprocess.run([sys.executable, str(script), *args], capture_output=True, text=True)
    assert res.returncode == 0, res.stderr[-400:]
