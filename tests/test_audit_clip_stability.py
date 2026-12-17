import json
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_clip_stability as acs

CLI = Path(__file__).resolve().parents[1] / "scripts" / "audit_clip_stability.py"


def test_auto_reject_early_scene_cut():
    res = acs.analyze_clip_metrics(
        lums=[40.0] * 7,
        maes=[0.0, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0],
        cuts_s=[4.8],
        min_duration_s=6.5,
        cap_s=9.0,
    )
    assert res["status"] == "AUTO_REJECT_CUT"
    assert res["usable"] is False
    assert res["recommended_start"] is None


def test_early_settle_rescues_locked_still_with_initial_jump():
    # Frame 0 is 38.1, then 1.5s..9.0s locks flat at ~35.3 with constant MAE ~3.75 vs frame 0
    res = acs.analyze_clip_metrics(
        lums=[38.1, 35.4, 35.4, 35.3, 35.2, 35.2, 35.2],
        maes=[0.0, 3.73, 3.73, 3.78, 3.82, 3.83, 3.85],
        sample_times_s=[0.0, 1.5, 3.0, 4.5, 6.0, 7.5, 9.0],
        min_duration_s=6.96,
        cap_s=9.0,
        max_lum_drift=2.0,
        locked_still=True,
    )
    assert res["usable"] is True
    assert res["status"] == "EARLY_SETTLE_RESCUE"
    assert res["recommended_start"] == 1.5
    assert res["recommended_end"] == 9.0
    assert res["usable_duration"] == 7.5


def test_rejects_progressive_tail_exposure_collapse():
    # Continuous luminance collapse (33.8 -> 22.9) cannot hold a steady >= 6.5s window
    res = acs.analyze_clip_metrics(
        lums=[33.8, 33.0, 31.9, 28.0, 24.9, 22.9, 22.9],
        maes=[0.0, 2.53, 3.04, 6.14, 9.10, 11.08, 11.07],
        sample_times_s=[0.0, 1.5, 3.0, 4.5, 6.0, 7.5, 9.0],
        min_duration_s=6.5,
        cap_s=9.0,
        max_lum_drift=3.0,
        locked_still=True,
    )
    assert res["usable"] is False
    assert res["status"] == "EXPOSURE_DRIFT"


def test_empty_and_cli_json_roundtrip():
    # Empty lums must NOT pass silently; requires manual review or re-probe
    res = acs.analyze_clip_metrics(lums=[], maes=[], cuts_s=[], min_duration_s=5.0, cap_s=9.0)
    assert res["status"] == "UNMEASURED"
    assert res["usable"] is False
    assert res["needs_review"] is True
    assert res["recommended_start"] is None

    with tempfile.TemporaryDirectory() as td:
        p_ok = Path(td) / "steady.json"
        p_ok.write_text(json.dumps({
            "lums": [33.2, 33.3, 33.3, 33.3, 33.2, 33.4, 33.3],
            "maes": [0.0, 0.57, 0.59, 0.60, 0.61, 0.62, 0.61],
            "sample_times_s": [0.0, 1.5, 3.0, 4.5, 6.0, 7.5, 9.0],
        }), encoding="utf-8")
        r1 = subprocess.run([sys.executable, str(CLI), str(p_ok), "--min-duration", "6.0", "--json"], capture_output=True, text=True)
        assert r1.returncode == 0
        assert json.loads(r1.stdout)["usable"] is True

        p_bad = Path(td) / "collapse.json"
        p_bad.write_text(json.dumps({
            "lums": [34.0, 32.0, 28.0, 24.0, 21.0, 19.0, 18.0],
            "maes": [0.0, 2.0, 6.0, 10.0, 13.0, 15.0, 16.0],
            "sample_times_s": [0.0, 1.5, 3.0, 4.5, 6.0, 7.5, 9.0],
        }), encoding="utf-8")
        r2 = subprocess.run([sys.executable, str(CLI), str(p_bad), "--min-duration", "6.5", "--max-lum-drift", "3.0"], capture_output=True, text=True)
        assert r2.returncode == 1


def test_short_clip_clamps_recommended_end_to_actual_duration():
    # Positive case: 5.042s clip with default cap=9.0 must clamp recommended_end <= 5.042s
    res = acs.analyze_clip_metrics(
        lums=[42.0, 42.1, 41.9, 42.0, 42.2],
        maes=[0.0, 1.1, 1.3, 1.2, 1.4],
        sample_times_s=[0.0, 1.2, 2.4, 3.6, 4.9],
        min_duration_s=4.5,
        cap_s=9.0,
        actual_duration_s=5.042,
    )
    assert res["usable"] is True
    assert res["recommended_end"] == 5.0
    assert res["usable_duration"] == 5.0

    # Counterexample: 4.2s clip with default cap=9.0 must be REJECTED when min_duration_s=5.0
    bad = acs.analyze_clip_metrics(
        lums=[42.0, 42.0, 42.0, 42.0],
        maes=[0.0, 0.5, 0.6, 0.7],
        sample_times_s=[0.0, 1.3, 2.6, 4.0],
        min_duration_s=5.0,
        cap_s=9.0,
        actual_duration_s=4.2,
    )
    assert bad["usable"] is False
    assert bad["status"] == "AUTO_REJECT_CUT"
    assert bad["recommended_end"] is None

    # Empty / zero-duration edge case must reject cleanly without crashing
    zero = acs.analyze_clip_metrics(
        lums=[],
        maes=[],
        min_duration_s=1.0,
        cap_s=9.0,
        actual_duration_s=0.0,
    )
    assert zero["usable"] is False
    assert zero["usable_duration"] == 0.0


def test_long_14s_clip_preserves_full_duration_and_dynamic_tail_rescue():
    # Default cap_s="auto" WITHOUT openweights family preserves backward-compatible 9.0s cap (protects Muse 10s tail collapse!)
    muse_times = [0.0, 2.0, 4.0, 6.0, 8.0, 9.0, 10.0]
    muse_res = acs.analyze_clip_metrics(
        lums=[45.0, 45.1, 44.9, 45.0, 45.1, 45.0, 20.0],
        maes=[0.0, 0.8, 0.9, 1.0, 1.1, 1.0, 18.0],
        sample_times_s=muse_times,
        min_duration_s=5.0,
        actual_duration_s=10.0,
    )
    assert muse_res["usable"] is True
    assert muse_res["recommended_end"] == 9.0

    # With family="openweights-h3" (or cap_s=0), cap_s="auto" follows full actual_duration_s (14.5s)
    times = [0.0, 2.0, 4.0, 6.0, 8.0, 10.0, 12.0, 14.0]
    res = acs.analyze_clip_metrics(
        lums=[45.0] * len(times),
        maes=[0.0, 0.8, 0.9, 1.0, 1.1, 1.0, 1.1, 1.0],
        sample_times_s=times,
        min_duration_s=11.0,
        actual_duration_s=14.5,
        family="openweights-h3",
    )
    assert res["usable"] is True
    assert res["status"] == "PASS"
    assert res["recommended_end"] == 14.5
    assert res["usable_duration"] == 14.5

    # Tail exposure drift in final 1.5s of a 14.5s openweights-h3 clip rescues [0.0, 13.0]
    res_tail = acs.analyze_clip_metrics(
        lums=[45.0, 45.1, 44.9, 45.0, 45.1, 45.0, 44.9, 32.0],
        maes=[0.0, 0.9, 1.0, 1.0, 1.1, 1.0, 1.0, 9.5],
        sample_times_s=times,
        min_duration_s=11.0,
        max_lum_drift=3.0,
        actual_duration_s=14.5,
        family="openweights-h3",
    )
    assert res_tail["usable"] is True
    assert res_tail["status"] == "TAIL_TRIM_RESCUE"
    assert res_tail["recommended_end"] == 13.0

    # Rejecting counterexample: 14.5s clip with mid-clip hard cut at 7.0s cannot satisfy min_duration_s=11.0
    bad_cut = acs.analyze_clip_metrics(
        lums=[45.0] * len(times),
        maes=[0.0] + [1.0] * (len(times) - 1),
        cuts_s=[7.0],
        sample_times_s=times,
        min_duration_s=11.0,
        actual_duration_s=14.5,
        family="openweights-h3",
    )
    assert bad_cut["usable"] is False
    assert bad_cut["status"] == "AUTO_REJECT_CUT"


