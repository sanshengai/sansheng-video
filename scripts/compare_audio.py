"""Export a local A/B excerpt at the quieter integrated loudness, with constant gain."""
import argparse
import json
import math
from pathlib import Path
import tempfile

from mix_production_audio import digest, measure_lufs, probe, run


def compare(first, second, start, duration, out):
    if not (math.isfinite(start) and math.isfinite(duration) and start >= 0 and duration >= .4):
        raise ValueError("need a finite excerpt of at least 400 ms")
    out = Path(out)
    if out.exists():
        raise ValueError("use a new comparison directory")
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=out.parent) as folder:
        result = {"start":start, "duration":duration, "status":"not_reviewed", "clips":[]}
        for name,source in zip(("A","B"), (first,second)):
            path = Path(folder)/(name+".wav")
            run(["ffmpeg","-v","error","-nostdin","-i",str(source),"-ss",str(start),"-t",str(duration),
                 "-map","0:a:0","-ar","48000","-ac","2","-c:a","pcm_f32le",str(path)])
            level = measure_lufs(path)
            if level is None or abs(float(probe(path)["format"]["duration"]) - duration) > .02:
                raise ValueError("silent or incomplete excerpt")
            result["clips"].append(dict(name=path.name, source_sha256=digest(source), input_lufs=level))
        target = min(r["input_lufs"] for r in result["clips"])
        for clip in result["clips"]:
            path = Path(folder)/clip["name"]
            clip["gain_db"] = round(target - clip["input_lufs"], 2)
            if clip["gain_db"]:
                temp = path.with_name("scaled.wav")
                run(["ffmpeg","-v","error","-nostdin","-i",str(path),"-af",f"volume={clip['gain_db']}dB",
                     "-c:a","pcm_f32le",str(temp)])
                temp.replace(path)
            clip["lufs"] = measure_lufs(path)
            if clip["lufs"] is None or abs(clip["lufs"]-target) > .3:
                raise ValueError("loudness discrepancy exceeds 0.3 LU")
            clip["sha256"] = digest(path)
        (Path(folder)/"comparison.json").write_text(json.dumps(result,indent=2), encoding="utf8")
        Path(folder).rename(out)
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("first",type=Path)
    parser.add_argument("second",type=Path)
    parser.add_argument("--start",type=float,required=True)
    parser.add_argument("--duration",type=float,required=True)
    parser.add_argument("--out",type=Path,required=True)
    print(json.dumps(compare(**vars(parser.parse_args())),indent=2))
