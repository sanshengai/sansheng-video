"""流媒体秒开导出脚本 export_web_delivery.py 的正反例与空输入单测。"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))
import export_web_delivery as ewd  # noqa: E402


def _make_sample(path: Path, *, faststart: bool = True, gop: int = 48, crf: int = 16, audio_kbps: str = "192k", tag: str | None = None) -> Path:
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=24:duration=4",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=4",
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", str(crf),
        "-g", str(gop), "-keyint_min", str(gop), "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", audio_kbps, "-ar", "48000", "-ac", "2",
    ]
    if tag:
        cmd += ["-metadata", f"AIGC={tag}"]
    if faststart:
        cmd += ["-movflags", "+faststart+use_metadata_tags"]
    else:
        cmd += ["-movflags", "+use_metadata_tags"]
    cmd.append(str(path))
    subprocess.run(cmd, check=True)
    return path


def test_export_web_delivery_shrinks_master_and_preserves_metadata(tmp_path: Path):
    tag = '{"Label":"1","ContentProducer":"studio-demo"}'
    src = _make_sample(tmp_path / "master.mp4", faststart=False, gop=240, crf=10, audio_kbps="256k", tag=tag)
    dst = tmp_path / "web.mp4"

    # 母版未开 faststart、音频超标且低于 1080p，check-only 必须拒绝
    bad_errs, _ = ewd.check_delivery_spec(src, profile_name="drama")
    assert any("faststart" in e for e in bad_errs)
    assert any("Audio bitrate" in e for e in bad_errs)
    assert any("1080p minimum" in e for e in bad_errs)

    # 显式 allow_sub1080=True 适配存量小尺寸母版后，通过全部容器/GOP/码率检查并保真分辨率与元数据
    report = ewd.export_delivery(src, dst, profile_name="drama", preset="fast", threads=2, allow_sub1080=True)
    assert dst.is_file()
    assert report["dst_bytes"] < report["src_bytes"]
    ok_errs, metrics = ewd.check_delivery_spec(
        dst, profile_name="drama", expected_tags={"AIGC": tag}, allow_sub1080=True
    )
    assert ok_errs == []
    assert metrics["moov_before_mdat"] is True
    assert metrics["width"] == 640 and metrics["height"] == 360
    assert metrics["max_gop_seconds"] is not None and metrics["max_gop_seconds"] <= 3.5


def test_splash_profile_strips_audio_and_enforces_short_gop(tmp_path: Path):
    src = _make_sample(tmp_path / "splash_src.mp4", faststart=False, gop=120, crf=12, audio_kbps="192k")
    dst = tmp_path / "splash_web.mp4"
    ewd.export_delivery(src, dst, profile_name="splash", preset="fast", threads=2)
    errs, metrics = ewd.check_delivery_spec(dst, profile_name="splash")
    assert errs == []
    assert metrics["audio_codec"] is None
    assert metrics["moov_before_mdat"] is True


def test_check_delivery_spec_rejects_long_gop_missing_and_empty_files(tmp_path: Path):
    # 长 GOP 反例（6 秒视频仅 1 个关键帧）
    long_gop = tmp_path / "long_gop.mp4"
    subprocess.run([
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", "color=c=navy:size=320x180:rate=24:duration=6",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=6",
        "-c:v", "libx264", "-preset", "ultrafast", "-crf", "28",
        "-g", "250", "-keyint_min", "250", "-sc_threshold", "0", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "64k", "-ar", "48000", "-ac", "1",
        "-movflags", "+faststart", str(long_gop),
    ], check=True)
    errs, _ = ewd.check_delivery_spec(long_gop, profile_name="drama")
    assert any("GOP" in e for e in errs)

    # 空文件与不存在文件必须拒绝
    empty = tmp_path / "empty.mp4"
    empty.write_bytes(b"")
    for bad in (empty, tmp_path / "missing.mp4"):
        e, _ = ewd.check_delivery_spec(bad, profile_name="drama")
        assert e
    with pytest.raises(ValueError):
        ewd.export_delivery(empty, tmp_path / "out.mp4")
    with pytest.raises(ValueError):
        ewd.check_delivery_spec(long_gop, profile_name="nonexistent")


@pytest.mark.parametrize("fps,profile,gop", [(24, "drama", 48), (30, "drama", 60),
                                            (29.97, "drama", 60), (25, "speech", 50),
                                            (24, "documentary", 72), (30, "splash", 60)])
def test_timeline(fps, profile, gop):
    args = ewd.video_args(profile, fps)
    spec = ewd.PROFILES[profile]
    assert args[args.index("-g") + 1] == args[args.index("-keyint_min") + 1] == str(gop)
    assert args[args.index("-maxrate") + 1] == f"{spec.maxrate_kbps}k"
    assert args[args.index("-bufsize") + 1] == f"{spec.bufsize_kbps}k"
    assert "-r" not in args
    assert ("-an" in ewd.audio_args(profile)) == (profile == "splash")


@pytest.mark.parametrize("fps", [0, -24, float("nan"), float("inf")])
def test_invalid_clock(fps):
    with pytest.raises(ValueError):
        ewd.video_args("drama", fps)


@pytest.mark.parametrize("silent", [True, False])
def test_encode_once_and_reuse(tmp_path, monkeypatch, silent):
    src, dst = tmp_path / "episode.mp4", tmp_path / "copy.mp4"
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                    "testsrc2=s=320x180:r=30:d=4.3", "-f", "lavfi", "-i",
                    "sine=sample_rate=48000:duration=4.3",
                    *ewd.video_args(fps=30, duration=4.3), *ewd.audio_args(silent=silent),
                    "-metadata", "AIGC=sample", *ewd.MUX_ARGS, str(src)], check=True)
    flags = ["--check-only", str(src)] + (["--silent"] if silent else [])
    # 不带 --size 或 --allow-sub1080 时，320x180 在 drama 档默认被 min_short_side=1080 拦截
    assert ewd.main([*flags, "--fps", "30", "--require-aigc"]) == 1
    assert ewd.main([*flags, "--fps", "30", "--size", "320", "180", "--require-aigc"]) == 0
    assert ewd.main([*flags, "--fps", "30", "--allow-sub1080", "--require-aigc"]) == 0
    assert ewd.main([*flags, "--fps", "24", "--size", "320", "180"]) == 1
    assert ewd.main([*flags, "--size", "180", "320"]) == 1
    assert ewd.require_delivery(src, silent=silent, expected_size=(320, 180))["max_gop_seconds"] == 2.0
    with pytest.raises(ewd.DeliveryError):
        ewd.require_delivery(src, silent=not silent, expected_size=(320, 180))
    monkeypatch.setattr(ewd, "build_ffmpeg_command", lambda *a, **kw: pytest.fail("unexpected encode"))
    before = src.read_bytes()
    assert ewd.export_delivery(src, src, silent=silent, allow_sub1080=True)["mode"] == "reuse"
    assert ewd.export_delivery(src, dst, silent=silent, allow_sub1080=True)["mode"] == "reuse"
    assert src.read_bytes() == dst.read_bytes() == before


def test_metadata_and_empty_rejection(tmp_path):
    path = tmp_path / "sample.mp4"
    path.touch()
    with pytest.raises(ewd.DeliveryError):
        ewd.require_delivery(path)
    _make_sample(path)
    errors, _ = ewd.check_delivery_spec(path, require_aigc=True)
    assert any("AIGC" in err for err in errors)
    with pytest.raises(ValueError, match="In-place"):
        ewd.export_delivery(path, path)


def test_rejects_baseline_and_1080p_zero_bframe_hardware_degradation(tmp_path: Path):
    # 反例 1：Constrained Baseline 必须被拒
    base = tmp_path / "baseline.mp4"
    subprocess.run([
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=3",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=3",
        "-c:v", "libx264", "-preset", "veryfast", "-profile:v", "baseline", "-bf", "0", "-crf", "23",
        "-g", "60", "-keyint_min", "60", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "96k", "-ar", "48000", "-ac", "2",
        "-movflags", "+faststart", str(base),
    ], check=True)
    errs_base, _ = ewd.check_delivery_spec(base, profile_name="drama")
    assert any("High" in e for e in errs_base)

    # 反例 2：1080p High@4.2 但无 B 帧（has_b_frames=0，>= 700 kbps）的低码硬件劣化流必须被拒
    hw_0bf = tmp_path / "hw_1080p_0bf.mp4"
    subprocess.run([
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", "testsrc2=size=1920x1080:rate=30:duration=3",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=3",
        "-vf", "noise=alls=14:allf=t",
        "-c:v", "libx264", "-preset", "veryfast", "-profile:v", "high", "-level:v", "4.2",
        "-bf", "0", "-b:v", "1450k", "-maxrate", "1600k", "-bufsize", "3200k",
        "-g", "60", "-keyint_min", "60", "-sc_threshold", "0", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "96k", "-ar", "48000", "-ac", "2",
        "-movflags", "+faststart", str(hw_0bf),
    ], check=True)
    errs_0bf, _ = ewd.check_delivery_spec(hw_0bf, profile_name="drama")
    assert any("0 B-frames" in e for e in errs_0bf)

    # 正例：纯静态矢量 1080p（< 700 kbps）命中白名单正常通过
    static_1080 = tmp_path / "static_1080p.mp4"
    subprocess.run([
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", "color=c=white:size=1920x1080:rate=24:duration=3",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=3",
        "-c:v", "libx264", "-preset", "veryfast", "-profile:v", "high", "-level:v", "4.2",
        "-bf", "0", "-crf", "24", "-g", "48", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "64k", "-ar", "48000", "-ac", "1",
        "-movflags", "+faststart", str(static_1080),
    ], check=True)
    errs_static, m_static = ewd.check_delivery_spec(static_1080, profile_name="speech")
    assert m_static["total_kbps"] < 700.0
    assert errs_static == []

    # 反例 3：720p High@4.2 无 B 帧（>= 700 kbps）即使传 expected_size=(720, 1280) 也必须被 720p+ 0-B帧规则拒绝
    hw_720p_0bf = tmp_path / "hw_720p_0bf.mp4"
    subprocess.run([
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", "testsrc2=size=720x1280:rate=30:duration=3",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=3",
        "-vf", "noise=alls=16:allf=t",
        "-c:v", "libx264", "-preset", "veryfast", "-profile:v", "high", "-level:v", "4.2",
        "-bf", "0", "-b:v", "1100k", "-maxrate", "1300k", "-bufsize", "2600k",
        "-g", "60", "-keyint_min", "60", "-sc_threshold", "0", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "64k", "-ar", "48000", "-ac", "1",
        "-movflags", "+faststart", str(hw_720p_0bf),
    ], check=True)
    errs_720_0bf, _ = ewd.check_delivery_spec(hw_720p_0bf, profile_name="speech", expected_size=(720, 1280))
    assert any("0 B-frames" in e for e in errs_720_0bf)


def test_long_video_three_tier_moov_protection_and_speech_stereo_and_draft_gate(tmp_path: Path):
    # 1) duration<=0 emits RuntimeWarning
    with pytest.warns(RuntimeWarning, match="duration <= 0"):
        a0 = ewd.video_args("drama", 30, duration=0)
    assert a0[a0.index("-bf") + 1] == "3"

    # 2) <=420s normal movie uses -bf 3 and 500ms chunk_duration
    a_norm = ewd.video_args("drama", 30, duration=180.0)
    assert a_norm[a_norm.index("-bf") + 1] == "3"
    assert "b-pyramid=none" not in " ".join(a_norm)
    assert ewd.mux_args(180.0, 30) == ("-chunk_duration", "500000", "-movflags", "+faststart+use_metadata_tags")

    # 3) >420s (e.g. 430s @ 30fps or 430s @ 24fps) uses -bf 6 + b-pyramid=none:bframes=6:b-adapt=0 + 1s chunk_duration
    for fps in (30, 24):
        a_430 = ewd.video_args("drama", fps, duration=430.0)
        assert a_430[a_430.index("-bf") + 1] == "6"
        x264_p = a_430[a_430.index("-x264-params") + 1]
        assert "b-pyramid=none:bframes=6:b-adapt=0" in x264_p
        assert ewd.mux_args(430.0, fps)[1] == "1000000"

    # 4) >600s (e.g. 620s) uses -bf 8 + b-pyramid=none:bframes=8:b-adapt=0 + 1s chunk_duration
    a_620 = ewd.video_args("documentary", 30, duration=620.0)
    assert a_620[a_620.index("-bf") + 1] == "8"
    assert "b-pyramid=none:bframes=8:b-adapt=0" in a_620[a_620.index("-x264-params") + 1]

    # 5a) Verify 1920x1080 @ preset=slow with >420s (bf=6) and >600s (bf=8) params strictly keeps High@<=4.2
    for tag_dur in (430.0, 620.0):
        hi_chk = tmp_path / f"hi1080_{int(tag_dur)}.mp4"
        subprocess.run([
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-f", "lavfi", "-i", "color=c=0x1e293b:size=1920x1080:rate=30:duration=2.0",
            "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", "2.0",
            *ewd.video_args("drama", 30, preset="fast", threads=2, duration=tag_dur),
            *ewd.audio_args("drama"),
            *ewd.mux_args(tag_dur, 30),
            str(hi_chk),
        ], check=True)
        e_hi, m_hi = ewd.check_delivery_spec(hi_chk, profile_name="drama")
        assert e_hi == [], f"1080p bf6/bf8 failed delivery spec: {e_hi}"
        assert m_hi["video_profile"] == "High" and int(m_hi["video_level"]) <= 42

    # 5b) Full 430s @ 30fps (12,900 video frames + 430s stereo AAC packets) verifies physical moov <= 512 KB!
    long_mp4 = tmp_path / "long_430s.mp4"
    subprocess.run([
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30:duration=430",
        "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", "430",
        *ewd.video_args("drama", 30, preset="veryfast", threads=4, duration=430.0),
        *ewd.audio_args("drama"),
        *ewd.mux_args(430.0, 30),
        str(long_mp4),
    ], check=True)
    errs_long, m_long = ewd.check_delivery_spec(long_mp4, profile_name="drama", expected_size=(320, 180))
    assert errs_long == [], f"430s movie failed delivery spec: {errs_long}"
    assert m_long["moov_kb"] <= 512.0

    # 6) speech audio_args: mono 64k default vs stereo 96k (<=104k max_audio_kbps)
    assert ewd.audio_args("speech") == ["-c:a", "aac", "-b:a", "64k", "-ar", "48000", "-ac", "1"]
    assert ewd.audio_args("speech", channels=2) == ["-c:a", "aac", "-b:a", "96k", "-ar", "48000", "-ac", "2"]
    with pytest.raises(ValueError):
        ewd.audio_args("speech", channels=6)

    sp_stereo = tmp_path / "speech_stereo.mp4"
    subprocess.run([
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", "color=c=0xf8fafc:size=1920x1080:rate=30:duration=2",
        "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=2",
        "-af", "pan=stereo|c0=c0|c1=c0",
        *ewd.video_args("speech", 30, preset="veryfast", duration=2.0),
        *ewd.audio_args("speech", channels=2),
        *ewd.mux_args(2.0, 30),
        str(sp_stereo),
    ], check=True)
    errs_sp, m_sp = ewd.check_delivery_spec(sp_stereo, profile_name="speech")
    assert errs_sp == []
    assert m_sp["audio_channels"] == 2 and m_sp["audio_kbps"] <= 104.0

    # 7) draft_preview_only=1 tag is deterministically rejected by check_delivery_spec
    draft_mp4 = tmp_path / "draft.mp4"
    subprocess.run([
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-f", "lavfi", "-i", "color=c=black:size=1920x1080:rate=30:duration=2",
        "-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo", "-t", "2",
        *ewd.video_args("drama", 30, preset="veryfast", duration=2.0),
        *ewd.audio_args("drama"),
        "-metadata", "draft_preview_only=1",
        *ewd.mux_args(2.0, 30),
        str(draft_mp4),
    ], check=True)
    errs_draft, _ = ewd.check_delivery_spec(draft_mp4, profile_name="drama")
    assert any("draft_preview_only=1" in e for e in errs_draft)
