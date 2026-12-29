#!/usr/bin/env python3
"""Explicit local narration/music mix; interval ducking, never human approval.

Uses FFmpeg and the existing normalize_loudness optional consumer. Speech
intervals are caller-supplied block anchors, not detected/word-aligned speech.
A production parent can produce a compatible *derived* render receipt without
modifying its original receipt or claiming that another visual render occurred.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

_SCRIPT_DIR = str(Path(__file__).resolve().parent)
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)
import export_web_delivery as delivery  # noqa: E402

QUIET_BGM_REL_THRESHOLD_DB = -28.0


def measure_lufs(path):
    """Measure integrated EBU R128 loudness (LUFS); returns None if silent or unmeasurable."""
    result = subprocess.run(
        ['ffmpeg', '-v', 'info', '-nostdin', '-i', str(path), '-af', 'ebur128', '-f', 'null', '-'],
        capture_output=True, text=True,
    )
    matches = re.findall(r'I:\s*(-?[0-9]+(?:\.[0-9]+)?)\s*LUFS', result.stderr or '')
    if not matches:
        return None
    val = float(matches[-1])
    return val if math.isfinite(val) and val > -70.0 else None


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def run(command):
    result = subprocess.run(command, capture_output=True, text=True)
    if result.returncode:
        raise ValueError('media command failed: ' + result.stderr[-1800:])
    return result.stdout


def probe(path):
    return json.loads(run(['ffprobe', '-v', 'error', '-show_format', '-show_streams',
                           '-of', 'json', str(path)]))


def video_hash(path):
    """Hash copied compressed video packets, excluding container metadata."""
    return run(['ffmpeg', '-v', 'error', '-i', str(path), '-map', '0:v:0',
                '-c:v', 'copy', '-f', 'hash', '-hash', 'sha256', '-']).strip()


def finite(value, label):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(label + ' must be finite')
    return float(value)


def mix(video, narration, music, output, speech_intervals, *, source_audio='reject',
        music_gain=.15, duck_gain=.03, narration_gain=1., normalize_lufs=None,
        pre_normalize_music_lufs=None,
        parent_receipt=None, attack=.1, release=.25, narration_offset=0.,
        vocal_eq_nudge=False, sfx_cues=None, profile="drama", stems_dir=None, library_tracks=None,
        locked_stems=None):
    """Mix music at t=0, narration at its explicit offset; never truncate.

    source_audio: reject (default), preserve (add original lane), or replace
    (explicit discard). Intervals are [start,end] seconds in the video timeline.
    No looping, inferred alignment, automatic approval or source overwrites.
    """
    video, narration, music, output = (Path(p).resolve() for p in (video, narration, music, output))
    if source_audio not in {'reject', 'preserve', 'replace'}:
        raise ValueError('unknown source_audio policy')
    for label, value in [('music_gain', music_gain), ('duck_gain', duck_gain), ('narration_gain', narration_gain)]:
        if not 0 <= finite(value, label) <= 2:
            raise ValueError(label + ' outside 0..2')
    if duck_gain >= music_gain:
        raise ValueError('duck gain must be lower than music gain')
    attack, release = finite(attack, 'attack'), finite(release, 'release')
    if attack <= 0 or release <= 0:
        raise ValueError('attack and release must be positive seconds')
    narration_offset = finite(narration_offset, 'narration_offset')
    if narration_offset < 0:
        raise ValueError('narration_offset must be nonnegative seconds')
    receipt_path = output.with_suffix('.mix.json')
    render_path = output.with_suffix('.render.json')
    inputs = {str(p): digest(p) for p in (video, narration, music, Path(__file__).resolve())}
    if output in (video, narration, music) or output.exists() or receipt_path.exists() or render_path.exists():
        raise ValueError('use a new output; never overwrite sources or receipts')
    if output.suffix != '.mp4':
        raise ValueError('output must be MP4')
    infos = [probe(p) for p in (video, narration, music)]
    videos = [s for s in infos[0]['streams'] if s['codec_type'] == 'video']
    if len(videos) != 1:
        raise ValueError('exactly one video stream required')
    duration = finite(float(videos[0].get('duration', infos[0]['format']['duration'])), 'video duration')
    if duration <= 0:
        raise ValueError('empty video')
    source_tracks = [s for s in infos[0]['streams'] if s['codec_type'] == 'audio']
    if len(source_tracks) > 1:
        raise ValueError('multiple original audio streams require explicit prior selection')
    if source_tracks and source_audio == 'reject':
        raise ValueError('source has audio: explicitly preserve or replace it')
    for label, info in zip(('narration', 'music'), infos[1:]):
        tracks = [s for s in info['streams'] if s['codec_type'] == 'audio']
        if len(tracks) != 1:
            raise ValueError(label + ' requires exactly one audio stream')
        if abs(float(tracks[0].get('start_time', 0))) > .001:
            raise ValueError(label + ' must start at zero')
    voice_duration = float(infos[1]['format']['duration'])
    if narration_offset + voice_duration > duration + .05 or float(infos[2]['format']['duration']) < duration - .001:
        raise ValueError('narration exceeds video or music does not cover video; no implicit truncation/loop')
    intervals, previous = [], 0.
    if not isinstance(speech_intervals, list) or (not speech_intervals and narration_gain > 0):
        raise ValueError('nonempty explicit speech intervals required')
    for pair in speech_intervals:
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise ValueError('speech interval must be [start,end]')
        start, end = (finite(v, 'speech interval') for v in pair)
        if start < max(previous, narration_offset) or end <= start or end > min(duration, narration_offset + voice_duration) + .001:
            raise ValueError('speech intervals overlap or exceed narration/video')
        intervals.append([start, end]); previous = end
    parent, event_ducks = None, []
    if parent_receipt:
        from render_production import verify
        parent_receipt = Path(parent_receipt).resolve()
        verify(parent_receipt)
        parent = json.loads(parent_receipt.read_text())
        if Path(parent['output']).resolve() != video:
            raise ValueError('parent render must bind the input video')
        inputs[str(parent_receipt)] = digest(parent_receipt)
        from production_sound_review import current_plan
        sound_plan, _ = current_plan(parent['build_path'])
        event_ducks = [{'id': item['id'], 'start': item['start'], 'end': item['end'], **item['music_duck']}
                       for item in sound_plan['items'] if 'music_duck' in item]
        if any(item['start'] < 0 or item['end'] > duration + .001 for item in event_ducks):
            raise ValueError('event music duck exceeds actual video; repair the source timeline')
        helper = Path(__file__).with_name('production_sound_review.py').resolve()
        inputs[str(helper)] = digest(helper)
    if normalize_lufs is not None or pre_normalize_music_lufs is not None:
        from normalize_loudness import _validate_target_lufs
        if normalize_lufs is not None:
            _validate_target_lufs(normalize_lufs)
        if pre_normalize_music_lufs is not None:
            _validate_target_lufs(pre_normalize_music_lufs)
        inputs[str(Path(__file__).with_name('normalize_loudness.py').resolve())] = digest(Path(__file__).with_name('normalize_loudness.py'))
    # Sample-wise linear envelopes: pre-duck before each known start, then
    # release after its end. The lowest envelope wins when ramps overlap.
    # Anchors remain caller-supplied blocks, never inferred word timings.
    gain = str(music_gain)
    windows = [(start, end, duck_gain, attack, release) for start, end in intervals]
    windows += [(item['start'], item['end'], music_gain * item['factor'], item['attack'], item['release'])
                for item in event_ducks]
    for start, end, low, fade_in, fade_out in windows:
        delta = music_gain - low
        envelope = (f'if(lt(t,{start}),{music_gain}-{delta}*'
                    f'clip((t-({start}-{fade_in}))/{fade_in},0,1),'
                    f'{low}+{delta}*clip((t-{end})/{fade_out},0,1))')
        gain = f'min({gain},{envelope})'
    channels = next(s['channels'] for s in infos[2]['streams'] if s['codec_type'] == 'audio')
    expressions = '|'.join(f'val({channel})*({gain})' for channel in range(channels))
    eq_chain = ",equalizer=f=1800:t=q:w=1.1:g=-3.5" if vocal_eq_nudge else ""
    filters = [f"[1:a:0]adelay={narration_offset*1000}:all=1,volume={narration_gain},apad=whole_dur={duration},atrim=duration={duration}[voice]",
               f"[2:a:0]aeval='{expressions}'{eq_chain},atrim=duration={duration}[bed]"]
    buses = {"narration": ["voice"], "music": ["bed"]}
    stems = {}
    if stems_dir:
        stems_dir = Path(stems_dir).resolve()
        if stems_dir.exists():
            raise ValueError("use a fresh directory for stems")
    elif locked_stems:
        raise ValueError("checking locked stems requires stems_dir")
    if source_tracks and source_audio == 'preserve':
        filters.append(f'[0:a:0]apad=whole_dur={duration},atrim=duration={duration}[original]')
        buses["original"] = ["original"]
    sfx_inputs: list[str] = []
    valid_sfx: list[dict] = []
    for s_idx, sc in enumerate(sfx_cues or []):
        sp = Path(sc['file']).resolve()
        if not sp.is_file():
            raise ValueError(f'sfx file missing: {sp}')
        at_s = finite(sc.get('at_s', 0.0), 'sfx at_s')
        if at_s < 0 or at_s >= duration:
            raise ValueError("sfx outside video")
        role = sc.get("role", "design")
        if role not in ("design", "foley", "ambience"):
            raise ValueError("invalid effect role")
        duck = finite(sc.get("duck_db", 0), "sfx duck_db")
        if not 0 <= duck <= 36:
            raise ValueError("sfx duck_db outside 0..36")
        # Apply the minimum envelope on the video clock after delay.
        attenuation = ""
        if duck and intervals:
            low = 10 ** (-duck/20)
            env = "1"
            for start,end in intervals:
                ramp = (f"min(clip((t-{start}+{attack})/{attack},0,1),"
                        f"clip(({end}+{release}-t)/{release},0,1))")
                env = f"min({env},1-{1-low}*{ramp})"
            attenuation = f",aeval='val(0)*{env}|val(1)*{env}'"
        gain_db = finite(sc.get('gain_db', -6.0), 'sfx gain_db')
        trim_ms = max(0.0, finite(sc.get('trim_onset_ms', 0.0), 'sfx trim_onset_ms'))
        in_idx = 3 + len(valid_sfx)
        sfx_inputs.extend(['-i', str(sp)])
        inputs[str(sp)] = digest(sp)
        lbl = f'sfx{s_idx}'
        delay_ms = int(round(at_s * 1000.0))
        trim_clause = f'atrim=start={trim_ms/1000.0:.4f},asetpts=PTS-STARTPTS,' if trim_ms > 0 else ''
        filters.append(
            f'[{in_idx}:a:0]aformat=sample_rates=48000:channel_layouts=stereo,{trim_clause}'
            f'volume={gain_db:.2f}dB,adelay={delay_ms}:all=1,apad=whole_dur={duration},atrim=duration={duration}{attenuation}[{lbl}]'
        )
        buses.setdefault(role, []).append(lbl)
        valid_sfx.append(dict(file=str(sp), at_s=at_s, gain_db=gain_db, trim_onset_ms=trim_ms,
                              role=role, duck_db=duck))
    if locked_stems and not set(locked_stems).issubset(buses):
        raise ValueError("missing locked stem")
    lanes = ""
    for role, labels in buses.items():
        group = "".join(f"[{label}]" for label in labels)
        chain = "anull" if len(labels)==1 else f"amix=inputs={len(labels)}:normalize=0"
        split = f",asplit=2[stem_{role}]" if stems_dir else ""
        filters.append(f"{group}{chain}{split}[bus_{role}]")
        lanes += f"[bus_{role}]"
    filters.append(f'{lanes}amix=inputs={len(buses)}:duration=longest:normalize=0[mix]')
    for track in library_tracks or []:
        if digest(track["file"]) != track["sha256"]:
            raise ValueError("audio source changed")
        inputs[track["file"]] = track["sha256"]
    commands = []
    narration_lufs = measure_lufs(narration) if narration_gain > 0 else None
    music_input_lufs = measure_lufs(music)
    music_effective_lufs = music_input_lufs
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='audio-mix-', dir=output.parent) as temp:
        music_input_path = music
        if pre_normalize_music_lufs is not None:
            music_norm = Path(temp) / 'music_prenorm.wav'
            p1 = subprocess.run(
                ['ffmpeg', '-v', 'info', '-nostdin', '-i', str(music),
                 '-af', f'loudnorm=I={pre_normalize_music_lufs}:TP=-1.5:LRA=11:print_format=json', '-f', 'null', '-'],
                capture_output=True, text=True,
            )
            jm = re.search(r'\{[^{}]*"input_i"[^{}]*\}', p1.stderr or '', re.S)
            if jm:
                st = json.loads(jm.group(0))
                ln = (f'loudnorm=I={pre_normalize_music_lufs}:TP=-1.5:LRA=11:linear=true:'
                      f'measured_I={st["input_i"]}:measured_TP={st["input_tp"]}:'
                      f'measured_LRA={st["input_lra"]}:measured_thresh={st["input_thresh"]}:'
                      f'offset={st["target_offset"]}')
            else:
                ln = f'loudnorm=I={pre_normalize_music_lufs}:TP=-1.5:LRA=11'
            prenorm_cmd = ['ffmpeg', '-v', 'error', '-nostdin', '-y', '-i', str(music),
                           '-af', ln, '-ar', '48000', '-ac', str(channels), '-c:a', 'pcm_s16le', str(music_norm)]
            run(prenorm_cmd)
            commands.append(prenorm_cmd)
            music_input_path = music_norm
            music_effective_lufs = measure_lufs(music_norm)
        candidate = Path(temp) / 'mixed.mp4'
        vid_fps = delivery._detect_fps(videos[0]) or 30.0
        mix_ch = 2 if (channels >= 2 or valid_sfx) else 1
        mux = delivery.mux_args(duration, vid_fps)
        # Keep the temporary mix lossless until loudness normalization.
        codec = delivery.audio_args(profile, channels=mix_ch) if normalize_lufs is None else ['-c:a', 'alac', '-ar', '48000']
        command = ['ffmpeg', '-v', 'error', '-nostdin', '-i', str(video), '-i', str(narration), '-i', str(music_input_path),
                   *sfx_inputs,
                   '-filter_complex', ';'.join(filters), '-map', '0:v:0', '-map', '[mix]', '-c:v', 'copy',
                   *codec, '-t', str(duration), *mux, str(candidate)]
        if stems_dir:
            for role in buses:
                command.extend(["-map", f"[stem_{role}]", "-ar", "48000", "-ac", "2",
                                "-c:a", "pcm_f32le", str(Path(temp)/(role+".wav"))])
        run(command); commands.append(command)
        if normalize_lufs is not None:
            from normalize_loudness import normalize_loudness
            normalized = Path(temp) / 'normalized.mp4'
            normalize_loudness(str(candidate), normalize_lufs, output_path=str(normalized), profile=profile)
            commands.append(['ffmpeg', '-hide_banner', '-y', '-i', str(candidate), '-c:v', 'copy',
                             '-af', f'loudnorm=I={normalize_lufs}:TP=-1.5:LRA=11.0',
                             *delivery.audio_args(profile, channels=mix_ch), *mux, '-shortest', str(normalized)])
            candidate = normalized
        result = probe(candidate)
        if abs(float(result['format']['duration']) - duration) > .06:
            raise ValueError('mixed output duration changed')
        run(['ffmpeg', '-v', 'error', '-xerror', '-i', str(candidate), '-f', 'null', '-'])
        before_video, after_video = video_hash(video), video_hash(candidate)
        if before_video != after_video:
            raise ValueError('video packets changed')
        if any(digest(p) != sha for p, sha in inputs.items()):
            raise ValueError('mix input changed')
        if parent_receipt:
            verify(parent_receipt)
        if stems_dir:
            for role in buses:
                name = role + ".wav"
                h = digest(Path(temp)/name)
                if role in (locked_stems or {}) and h != locked_stems[role]:
                    raise ValueError("locked stem changed: " + role)
                stems[role] = dict(file=str(stems_dir/name), sha256=h)
            stems_dir.mkdir(parents=True)
            for role, stem in stems.items():
                shutil.move(Path(temp)/(role+".wav"), stem["file"])
        shutil.move(candidate, output)
    estimated_rel_db = None
    bgm_warning = None
    if music_gain > 0 and duck_gain > 0 and narration_gain > 0 and narration_lufs is not None and music_effective_lufs is not None:
        ducked_music_db = music_effective_lufs + 20.0 * math.log10(duck_gain)
        voice_db = narration_lufs + 20.0 * math.log10(narration_gain)
        estimated_rel_db = round(ducked_music_db - voice_db, 1)
        if estimated_rel_db < QUIET_BGM_REL_THRESHOLD_DB:
            bgm_warning = (
                f'ducked BGM estimated at {estimated_rel_db:+.1f} dB relative to narration '
                f'(below {QUIET_BGM_REL_THRESHOLD_DB:g} dB; may sound nearly silent). '
                f'Consider pre_normalize_music_lufs or a higher duck_gain.'
            )
    audio_balance = {
        'narration_lufs': round(narration_lufs, 1) if narration_lufs is not None else None,
        'music_input_lufs': round(music_input_lufs, 1) if music_input_lufs is not None else None,
        'music_effective_lufs': round(music_effective_lufs, 1) if music_effective_lufs is not None else None,
        'pre_normalize_music_lufs': pre_normalize_music_lufs,
        'estimated_ducked_bgm_rel_db': estimated_rel_db,
        'bgm_warning': bgm_warning,
    }
    receipt = {'kind': 'production-audio-mix/1', 'status': 'mixed_not_reviewed',
               'inputs': inputs, 'output': str(output), 'output_sha256': digest(output),
               'commands': commands, 'source_audio': source_audio, 'speech_intervals': intervals,
               'music_gain': music_gain, 'duck_gain': duck_gain, 'narration_gain': narration_gain,
               'attack': attack, 'release': release, 'duck_envelope': 'sample_linear_minimum',
               'event_music_ducks': event_ducks,
               'sfx_cues': valid_sfx, 'stems': stems, 'audio_tracks': library_tracks or [],
               'library_tracks': [t for t in library_tracks or [] if t.get('in_library')],
               'narration_offset': narration_offset,
               'normalize_lufs': normalize_lufs,
               'pre_normalize_music_lufs': pre_normalize_music_lufs,
               'audio_balance': audio_balance,
               'video_packets_sha256': after_video,
               'duration': duration, 'anchor_basis': 'caller_supplied_block_intervals_not_word_alignment'}
    receipt_path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + '\n')
    if parent:
        # The existing verifier accepts postproduction-derived output when the
        # actual parent build/runtime and all new inputs remain bound.
        parent_command = parent.get('command')
        parent.update(operation='audio-mix', status='mixed_not_reviewed', output=str(output),
                      output_sha256=digest(output), command=commands,
                      parent_receipt=str(parent_receipt), parent_receipt_sha256=inputs[str(parent_receipt)],
                      parent_command=parent_command, mix_receipt=str(receipt_path))
        parent['runtime_files'].update(inputs)
        parent['runtime_files'][str(receipt_path)] = digest(receipt_path)
        parent['verification'] = {'duration': float(result['format']['duration']), 'full_decode': True,
                                  'has_audio': True, 'width': videos[0]['width'], 'height': videos[0]['height'],
                                  'video_packets_unchanged': True}
        render_path.write_text(json.dumps(parent, ensure_ascii=False, indent=2) + '\n')
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('video', 'narration', 'music', 'output', 'intervals'):
        parser.add_argument('--' + name, required=True, type=Path)
    parser.add_argument('--source-audio', choices=('reject', 'preserve', 'replace'), default='reject')
    parser.add_argument('--music-gain', type=float, default=.15)
    parser.add_argument('--duck-gain', type=float, default=.03)
    parser.add_argument('--narration-gain', type=float, default=1.)
    parser.add_argument('--attack', type=float, default=.1)
    parser.add_argument('--release', type=float, default=.25)
    parser.add_argument('--narration-offset', type=float, default=0.)
    parser.add_argument('--normalize-lufs', type=float)
    parser.add_argument('--pre-normalize-music-lufs', type=float, default=None,
                        help='Optional target LUFS to pre-normalize music before applying music_gain/duck_gain')
    parser.add_argument('--parent-receipt', type=Path)
    parser.add_argument('--vocal-eq-nudge', action='store_true', help='Carve gentle -3.5dB pocket at 1.8kHz on BGM under dialogue')
    parser.add_argument('--stems-dir', type=Path)
    parser.add_argument('--sfx-cues', type=Path, default=None, help='Optional JSON array of timed SFX cues [{file, at_s, gain_db, trim_onset_ms}]')
    parser.add_argument('--_worker', action='store_true', help=argparse.SUPPRESS)
    args = vars(parser.parse_args())
    if not args.pop('_worker'):
        from runtime_support import managed_command
        # Only the outer CLI acquires the managed slot. API callers own theirs.
        command = [sys.executable, '-B', str(Path(__file__).resolve()), *sys.argv[1:], '--_worker']
        return subprocess.run(managed_command(command)).returncode
    args['speech_intervals'] = json.loads(args.pop('intervals').read_text())
    sfx_path = args.pop('sfx_cues')
    args['sfx_cues'] = json.loads(sfx_path.read_text()) if sfx_path else None
    print(json.dumps(mix(**args), ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main())
