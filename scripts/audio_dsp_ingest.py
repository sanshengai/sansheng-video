#!/usr/bin/env python3
"""Pure-local DSP acoustic analyzer for BGM, SFX, and Ambience libraries.

Uses only FFmpeg + Python stdlib + NumPy (zero heavy ML deps, zero network calls)
to eliminate `unknown` metadata holes:
- Measures real duration, LUFS/RMS, true peak, 300Hz-3.5kHz vocal-band energy ratio,
  deterministic `dialogue_fit` and `energy` (1..5).
- For BGM: estimates BPM via onset autocorrelation, computes multi-length usable
  beds (15/30/45/60s), and finds beat-aligned seamless loop points.
- For SFX: extracts 15ms-resolution transient anchors (`onset_ms`, `main_transient_ms`,
  `peak_ms`, `tail_end_ms`, `active_duration_ms`) for frame-accurate sync.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import subprocess
import sys
from typing import Any

import numpy as np

SAMPLE_RATE = 22050


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def decode_mono_pcm(path: Path, sample_rate: int = SAMPLE_RATE) -> np.ndarray:
    """Decode any audio file to normalized float32 mono PCM via ffmpeg."""
    if not path.is_file():
        raise FileNotFoundError(f"Audio file not found: {path}")
    cmd = [
        "ffmpeg", "-v", "error", "-i", str(path),
        "-ac", "1", "-ar", str(sample_rate),
        "-f", "f32le", "-",
    ]
    proc = subprocess.run(cmd, capture_output=True, timeout=60)
    if proc.returncode != 0 or not proc.stdout:
        raise ValueError(f"FFmpeg decode failed for {path.name}: {proc.stderr.decode('utf-8', 'replace')[-240:]}")
    arr = np.frombuffer(proc.stdout, dtype=np.float32)
    if arr.size == 0:
        raise ValueError(f"Empty audio stream: {path.name}")
    return arr


def probe_ebur128(path: Path) -> tuple[float | None, float | None]:
    """Measure integrated LUFS and true peak via ffmpeg ebur128 (fallback to None on ultra-short SFX)."""
    cmd = [
        "ffmpeg", "-nostats", "-i", str(path),
        "-af", "ebur128=peak=true", "-f", "null", "-",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None, None
    err = proc.stderr or ""
    lufs_m = re.findall(r"\bI:\s*(-?\d+(?:\.\d+)?)\s*LUFS", err)
    tp_m = re.findall(r"\bPeak:\s*(-?\d+(?:\.\d+)?)\s*dBFS", err)
    lufs = float(lufs_m[-1]) if lufs_m else None
    tp = float(tp_m[-1]) if tp_m else None
    return lufs, tp


def compute_vocal_band_ratio(samples: np.ndarray, sr: int = SAMPLE_RATE) -> float:
    """Fraction of spectral energy concentrated in human speech core band (300Hz - 3500Hz)."""
    if samples.size < 512:
        return 0.5
    # Analyze up to 60s evenly sampled frames to keep fast even on long tracks
    frame_len = 2048
    hop = max(frame_len, samples.size // 200)
    win = np.hanning(frame_len).astype(np.float32)
    freqs = np.fft.rfftfreq(frame_len, d=1.0 / sr)
    vocal_mask = (freqs >= 300.0) & (freqs <= 3500.0)
    total_power = 0.0
    vocal_power = 0.0
    for start in range(0, samples.size - frame_len + 1, hop):
        seg = samples[start : start + frame_len] * win
        spec = np.abs(np.fft.rfft(seg)) ** 2
        total_power += float(spec.sum())
        vocal_power += float(spec[vocal_mask].sum())
    if total_power <= 1e-12:
        return 0.0
    return round(min(1.0, max(0.0, vocal_power / total_power)), 4)


def estimate_energy(rms_dbfs: float, onset_density: float) -> int:
    """Map acoustic RMS loudness + transient activity into deterministic 1..5 scale."""
    score = 0.0
    # Loudness component (-34dBFS -> 0, -10dBFS -> 3.0)
    score += min(3.0, max(0.0, (rms_dbfs + 34.0) / 8.0))
    # Activity / onset density component (0 -> 0, >=4/s -> 2.0)
    score += min(2.0, max(0.0, onset_density / 2.0))
    level = int(round(1.0 + score * 0.8))
    return max(1, min(5, level))


def classify_dialogue_fit(vocal_ratio: float, bed_swing_db: float, vocals: str = "none") -> str:
    if vocals == "lyrics":
        return "clash_avoid"
    if vocal_ratio <= 0.50 and bed_swing_db <= 9.0:
        return "excellent"
    if vocal_ratio <= 0.88 and bed_swing_db <= 18.0:
        return "duck_required"
    return "clash_avoid"


def estimate_bpm(samples: np.ndarray, sr: int = SAMPLE_RATE) -> float | None:
    """Estimate musical tempo (60-165 BPM) via short-time energy onset autocorrelation."""
    dur_s = samples.size / sr
    if dur_s < 4.0:
        return None
    hop = 512
    n_frames = samples.size // hop
    if n_frames < 64:
        return None
    frames = samples[: n_frames * hop].reshape(n_frames, hop)
    env = np.sqrt(np.mean(frames ** 2, axis=1) + 1e-12)
    onset = np.maximum(0.0, np.diff(env))
    if onset.max() < 1e-5:
        return None
    onset = onset - onset.mean()
    fps = sr / hop
    min_lag = int(round(fps * 60.0 / 165.0))
    max_lag = int(round(fps * 60.0 / 60.0))
    if max_lag >= onset.size // 2:
        return None
    ac = np.correlate(onset, onset, mode="full")[onset.size - 1 :]
    region = ac[min_lag : max_lag + 1]
    if region.size == 0 or float(region.max()) <= 0:
        return None
    best_lag = min_lag + int(np.argmax(region))
    bpm = 60.0 * fps / best_lag
    return round(float(bpm), 1)


def compute_usable_segments(samples: np.ndarray, sr: int = SAMPLE_RATE) -> tuple[list[dict[str, Any]], float]:
    """Find cleanest 15/30/45/60s continuous beds based on 1-second RMS stability & vocal band."""
    sec_n = samples.size // sr
    if sec_n < 1:
        return [], 0.0
    per_sec_rms = []
    for i in range(sec_n):
        seg = samples[i * sr : (i + 1) * sr]
        rms = float(np.sqrt(np.mean(seg ** 2) + 1e-12))
        per_sec_rms.append(20.0 * math.log10(max(rms, 1e-6)))
    active = [db for db in per_sec_rms if db > -55.0]
    overall_swing = round(max(active) - min(active), 2) if len(active) >= 2 else 0.0

    segments: list[dict[str, Any]] = []
    for target in (15, 30, 45, 60):
        if sec_n < target:
            continue
        best_start = 0
        best_swing = 999.0
        # Avoid very start/end fade tails when possible
        lo = 1 if sec_n > target + 2 else 0
        hi = max(lo, sec_n - target - (1 if sec_n > target + 2 else 0))
        for st in range(lo, hi + 1):
            win = per_sec_rms[st : st + target]
            if min(win) < -50.0:
                continue
            swing = max(win) - min(win)
            if swing < best_swing:
                best_swing = swing
                best_start = st
        if best_swing >= 999.0:
            best_start = lo
            win = per_sec_rms[best_start : best_start + target]
            best_swing = max(win) - min(win)
        seg_samples = samples[best_start * sr : (best_start + target) * sr]
        v_ratio = compute_vocal_band_ratio(seg_samples, sr)
        segments.append({
            "target_s": target,
            "start_s": float(best_start),
            "end_s": float(best_start + target),
            "rms_swing_db": round(float(best_swing), 2),
            "vocal_band_ratio": v_ratio,
        })
    return segments, overall_swing


def find_loop_window(samples: np.ndarray, sr: int = SAMPLE_RATE, bpm: float | None = None, kind: str = "music") -> tuple[str, dict[str, Any] | None]:
    """Search beat-aligned spectral self-similarity to find seamless loop points."""
    dur_s = samples.size / sr
    if kind == "sfx" or dur_s < 4.0:
        return "one_shot", None

    # Compute 0.5s spectral fingerprint vectors (32 log-spaced bins)
    step_s = 0.5
    step_n = int(sr * step_s)
    n_blocks = samples.size // step_n
    if n_blocks < 8:
        return "one_shot", None
    fft_n = 2048
    win = np.hanning(fft_n).astype(np.float32)
    vecs = []
    for i in range(n_blocks):
        seg = samples[i * step_n : i * step_n + fft_n]
        if seg.size < fft_n:
            seg = np.pad(seg, (0, fft_n - seg.size))
        mag = np.abs(np.fft.rfft(seg * win))
        # Downsample spectrum to 32 coarse bands for robust timbral matching
        bands = np.array_split(mag[1 : 1 + 512], 32)
        v = np.array([float(np.mean(b)) for b in bands], dtype=np.float32)
        norm = float(np.linalg.norm(v))
        vecs.append(v / norm if norm > 1e-8 else v)
    mat = np.stack(vecs, axis=0)

    i_lo = max(1, int(n_blocks * 0.12))
    i_hi = max(i_lo + 1, int(n_blocks * 0.35))
    j_lo = max(i_hi + 2, int(n_blocks * 0.65))
    j_hi = min(n_blocks - 1, int(n_blocks * 0.92))
    if j_lo >= j_hi:
        return "one_shot", None

    best_sim = -1.0
    best_pair = (i_lo, j_hi)
    bar_s = (240.0 / bpm) if (bpm and bpm >= 55.0) else None

    for i in range(i_lo, i_hi):
        for j in range(j_lo, j_hi):
            if (j - i) * step_s < max(3.0, dur_s * 0.35):
                continue
            sim = float(np.dot(mat[i], mat[j]))
            # Gentle bonus if loop length aligns near integer bars
            if bar_s:
                span = (j - i) * step_s
                rem = abs((span / bar_s) - round(span / bar_s))
                if rem <= 0.12:
                    sim += 0.03
            if sim > best_sim:
                best_sim = sim
                best_pair = (i, j)

    sim_clamped = round(min(1.0, max(0.0, best_sim)), 4)
    in_ms = int(round(best_pair[0] * step_s * 1000))
    out_ms = int(round(best_pair[1] * step_s * 1000))
    xfade_ms = 1200 if kind == "ambience" else 1500
    if (out_ms - in_ms) < xfade_ms * 2:
        xfade_ms = max(250, (out_ms - in_ms) // 4)

    win_obj = {"in_ms": in_ms, "out_ms": out_ms, "xfade_ms": xfade_ms, "similarity": sim_clamped}
    if sim_clamped >= 0.90:
        return "verified_seamless", win_obj
    if sim_clamped >= 0.78:
        return "crossfade_loopable", win_obj
    return "one_shot", None


def analyze_sfx_transients(samples: np.ndarray, sr: int = SAMPLE_RATE, window_ms: int = 15) -> dict[str, int]:
    """High-resolution 15ms transient extraction for frame-accurate SFX hit/riser alignment."""
    win_n = max(16, int(round(sr * window_ms / 1000.0)))
    n_frames = max(1, samples.size // win_n)
    trimmed = samples[: n_frames * win_n].reshape(n_frames, win_n)
    rms = np.sqrt(np.mean(trimmed ** 2, axis=1) + 1e-12)
    peak_idx = int(np.argmax(rms))
    peak_val = float(rms[peak_idx])
    onset_thresh = max(peak_val * 0.08, 1e-4)
    tail_thresh = max(peak_val * 0.04, 1e-4)

    above_onset = np.where(rms >= onset_thresh)[0]
    onset_idx = int(above_onset[0]) if above_onset.size else 0
    above_tail = np.where(rms >= tail_thresh)[0]
    tail_idx = int(above_tail[-1]) + 1 if above_tail.size else n_frames

    # Main transient = largest positive energy jump
    if rms.size >= 2:
        diff = np.diff(rms)
        trans_idx = int(np.argmax(diff)) + 1
    else:
        trans_idx = peak_idx

    onset_ms = onset_idx * window_ms
    tail_end_ms = min(int(round(samples.size * 1000.0 / sr)), tail_idx * window_ms)
    return {
        "onset_ms": onset_ms,
        "main_transient_ms": trans_idx * window_ms,
        "peak_ms": peak_idx * window_ms,
        "tail_end_ms": tail_end_ms,
        "active_duration_ms": max(1, tail_end_ms - onset_ms),
    }


def analyze_audio_file(path: Path, *, kind: str = "music", vocals: str = "none") -> dict[str, Any]:
    """Run complete local DSP analysis on a single audio file."""
    path = Path(path).resolve()
    samples = decode_mono_pcm(path, SAMPLE_RATE)
    dur_ms = max(1, int(round(samples.size * 1000.0 / SAMPLE_RATE)))
    dur_s = dur_ms / 1000.0

    rms = float(np.sqrt(np.mean(samples ** 2) + 1e-12))
    rms_dbfs = round(20.0 * math.log10(max(rms, 1e-6)), 2)
    peak_amp = float(np.max(np.abs(samples)))
    peak_dbfs = round(20.0 * math.log10(max(peak_amp, 1e-6)), 2)

    ebur_lufs, ebur_tp = probe_ebur128(path)
    lufs = round(ebur_lufs, 2) if ebur_lufs is not None else rms_dbfs
    true_peak = round(ebur_tp, 2) if ebur_tp is not None else peak_dbfs

    vocal_ratio = compute_vocal_band_ratio(samples, SAMPLE_RATE)

    # Compute onset density (peaks/sec) for energy estimation
    hop = 512
    nf = max(1, samples.size // hop)
    env = np.sqrt(np.mean(samples[: nf * hop].reshape(nf, hop) ** 2, axis=1) + 1e-12)
    diff = np.maximum(0.0, np.diff(env)) if env.size > 1 else np.zeros(1)
    thresh = float(np.mean(diff) + 1.5 * np.std(diff)) if diff.size > 1 else 1.0
    onset_count = int(np.sum(diff > max(thresh, 1e-4)))
    onset_density = onset_count / max(dur_s, 0.25)

    segments, swing_db = compute_usable_segments(samples, SAMPLE_RATE)
    # Use the cleanest 30s/15s bed segment swing (ignoring intro/outro fades) for dialogue fit
    bed_swing = swing_db
    if segments:
        pref = next((s for s in segments if s["target_s"] == 30), None) or segments[0]
        bed_swing = float(pref["rms_swing_db"])
    energy = estimate_energy(rms_dbfs, onset_density)
    dialogue_fit = classify_dialogue_fit(vocal_ratio, bed_swing, vocals=vocals)

    bpm = estimate_bpm(samples, SAMPLE_RATE) if kind == "music" else None
    loop_status, loop_window = find_loop_window(samples, SAMPLE_RATE, bpm=bpm, kind=kind)
    transients = analyze_sfx_transients(samples, SAMPLE_RATE) if kind == "sfx" else None

    return {
        "file_path": str(path),
        "sha256": sha256_file(path),
        "kind": kind,
        "duration_ms": dur_ms,
        "lufs": lufs,
        "true_peak_dbtp": true_peak,
        "rms_dbfs": rms_dbfs,
        "rms_swing_db": swing_db,
        "vocal_band_ratio": vocal_ratio,
        "energy": energy,
        "dialogue_fit": dialogue_fit,
        "bpm": bpm,
        "loop_status": loop_status,
        "loop_window_ms": loop_window,
        "usable_segments": segments,
        "transient_ms": transients,
    }


def validate_core_record(record: dict[str, Any]) -> list[str]:
    """Strict gate ensuring core-tier audio assets have ZERO `unknown` or missing DSP fields."""
    errs: list[str] = []
    if record.get("tier") != "core":
        return errs
    for k in ("asset_id", "kind", "class_id", "mood", "energy", "dialogue_fit", "texture", "sync_policy", "rights_tier", "duration_ms", "sha256"):
        v = record.get(k)
        if v is None or v == "" or str(v).lower() == "unknown":
            errs.append(f"core_missing_or_unknown:{k}")
    if record.get("rights_tier") == "R4":
        errs.append("core_disallows_r4")
    if record.get("kind") == "sfx" and not isinstance(record.get("transient_ms"), dict):
        errs.append("core_sfx_missing_transients")
    return errs


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("audio", type=Path)
    ap.add_argument("--kind", choices=("music", "sfx", "ambience"), default="music")
    ap.add_argument("--vocals", choices=("none", "vocalise", "lyrics"), default="none")
    ap.add_argument("--out", type=Path, default=None)
    args = ap.parse_args(argv)
    res = analyze_audio_file(args.audio, kind=args.kind, vocals=args.vocals)
    text = json.dumps(res, ensure_ascii=False, indent=2) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text, encoding="utf-8")
    print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
