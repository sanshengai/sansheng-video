#!/usr/bin/env python3
"""Non-interactive series production. Print JSON; no upload, billing or approval UI."""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path
from uuid import uuid4

import production_timeline as clock
import render_production
import series_render as film
from export_web_delivery import DeliveryError
from runtime_support import utcnow, locate_renderer
from series_revision import atomic, fingerprint, load, revise


def check_take(receipt, signature, key=None):
    take = load(receipt)
    if (take.get("kind") != "series-take/1" or take["signature"] != signature
            or (key is not None and take["key"] != key)):
        raise ValueError("template, engine or episode changed")
    movie = receipt.parent / "master.mp4"
    render = movie.with_suffix(".render.json")
    if (take["render_sha256"] != clock.digest(render) or take["movie_sha256"] != clock.digest(movie)
            or render_production.verify(render)["output"] != str(movie)):
        raise ValueError("stale take")
    return take


def approve(receipt, note, out):
    receipt = receipt.resolve()
    clock.nonempty(note, "actual template confirmation")
    take = load(receipt)
    if take.get("mode") != "sample":
        raise ValueError("confirmation requires a sample")
    signature = film.signature(Path(take["template"]), Path(take["gsap"]))
    check_take(receipt, signature)
    proof = {"kind": "series-approval/1", "signature": signature, "sample": str(receipt),
             "sample_sha256": clock.digest(receipt), "movie_sha256": take["movie_sha256"],
             "confirmation": note, "at": utcnow()}
    atomic(out, {**proof, "checksum": fingerprint(proof)})
    return {"status": "template_confirmed_only", "lock": str(out), "signature": signature}


def approved(lock, signature):
    proof = load(lock)
    checksum = proof.pop("checksum", None)
    if (checksum != fingerprint(proof) or proof.get("kind") != "series-approval/1"
            or proof["signature"] != signature):
        raise ValueError("approval changed or stale")
    clock.nonempty(proof["confirmation"], "confirmation")
    path = Path(proof["sample"])
    if clock.digest(path) != proof["sample_sha256"]:
        raise ValueError("sample evidence changed")
    take = check_take(path, signature)
    if take["mode"] != "sample" or take["movie_sha256"] != proof["movie_sha256"]:
        raise ValueError("wrong sample")
    return checksum


def manifest(path):
    items = load(path)
    if not isinstance(items, list) or not items:
        raise ValueError("expected nonempty episode list")
    jobs, ids = {}, set()
    for row in items:
        if not isinstance(row, dict) or set(row) != {"id", "source"}:
            raise ValueError("expected episode id and source")
        key = clock.nonempty(row["id"], "episode")
        if (not re.fullmatch(r"[\w-][\w.-]{0,95}", key) or key.endswith(".")
                or key.casefold() in ids):
            raise ValueError("unsafe or duplicate episode id")
        ids.add(key.casefold())
        jobs[key] = (path.parent / clock.nonempty(row["source"], "source")).resolve()
    return jobs


def reuse(root, key, signature):
    for path in sorted(root.glob("*/take.json")):
        try:
            check_take(path, signature, key)
        except (OSError, ValueError, KeyError, TypeError, RuntimeError):
            continue
        return path
    return None


def run(mode, jobs, template, gsap, browser, runtime, root, lock=None):
    """All selected episodes are preflighted before the first encoder starts."""
    if mode not in ("preflight", "sample", "batch") or not jobs or (mode == "sample" and len(jobs) != 1):
        raise ValueError("invalid mode or job count")
    template, gsap, browser, runtime, root = [Path(p).resolve() for p in (template, gsap, browser, runtime, root)]
    locate_renderer(runtime)
    if not browser.is_file():
        raise ValueError("missing local browser")
    signature = film.signature(template, gsap)
    confirmation = approved(lock, signature) if mode == "batch" else None
    lock_hash = clock.digest(lock) if confirmation else None
    root.mkdir(parents=True, exist_ok=True)
    rows, ready = {}, []
    run_id = uuid4().hex
    for ident, source in jobs.items():
        row = rows[ident] = {"source": str(source)}
        try:
            job = film.inspect(template, source, gsap)
            key = fingerprint([signature, job[3], mode, confirmation, str(browser), str(runtime)])
            folder = root / ident
            if folder.is_symlink() or folder.resolve().parent != root:
                raise ValueError("unsafe episode directory")
            existing = reuse(folder, key, signature) if mode == "batch" else None
            if existing:
                row.update(status="reused", receipt=str(existing), movie=str(existing.parent/"master.mp4"))
                continue
            project = folder / run_id
            row.update(project=str(project))
            audit = film.prepare(project, source, gsap, browser, job)
            row.update(status="preflight_ok", layout=audit)
            ready.append((row, source, job, key, project))
        except Exception as exc:
            row.update(status="failed", stage="preflight", error=f"{type(exc).__name__}: {exc}")
    blocked = False
    for row, source, job, key, project in ready if mode != "preflight" else ():
        if blocked:
            row.update(status="blocked", stage="delivery", error="Previous episode failed delivery")
            continue
        try:
            if film.signature(template, gsap) != signature or (confirmation and clock.digest(lock) != lock_hash):
                raise ValueError("production policy changed")
            result = film.finish(project, source, runtime, browser, job[0]["style"])
            clock.check(project / "derived/production-build.json")
            if confirmation and clock.digest(lock) != lock_hash:
                raise ValueError("approval changed during render")
            receipt = project / "take.json"
            take = {"kind": "series-take/1", "mode": mode, "key": key, "signature": signature,
                    "template": str(template), "gsap": str(gsap), "confirmation": confirmation,
                    "layout": row["layout"], "render_sha256": clock.digest(result["receipt"]),
                    "movie_sha256": clock.digest(result["output"]), **result}
            atomic(receipt, take)
            row.update(status="rendered_not_reviewed", movie=result["output"], receipt=str(receipt))
        except Exception as exc:
            blocked = isinstance(exc, DeliveryError)
            row.update(status="failed", stage="delivery" if blocked else "render", error=f"{type(exc).__name__}: {exc}")
    report = {"mode": mode, "signature": signature, "episodes": rows,
              "failures": [k for k, v in rows.items() if v["status"] == "failed"]}
    atomic(root / f"run-{run_id}.json", report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="mode", required=True)
    sub.add_parser("hash").add_argument("source", type=Path)
    for action in ("edit", "undo", "redo"):
        cmd = sub.add_parser(action)
        for name in ("source", "patch", "out"):
            cmd.add_argument(name, type=Path)
    cmd = sub.add_parser("confirm")
    cmd.add_argument("take", type=Path)
    cmd.add_argument("out", type=Path)
    cmd.add_argument("--confirmation", required=True)
    for action in ("sample", "batch", "preflight"):
        cmd = sub.add_parser(action)
        for name in ("template", "input", "root"):
            cmd.add_argument(name, type=Path)
        for name in ("runtime", "browser", "gsap"):
            cmd.add_argument("--"+name, required=True, type=Path)
        if action == "batch":
            cmd.add_argument("--lock", type=Path, required=True)
    args = parser.parse_args()
    if args.mode == "hash":
        print(fingerprint(load(args.source)))
        return 0
    if args.mode in ("edit", "undo", "redo"):
        result = revise(args.source, load(args.patch), args.out, args.mode)
    elif args.mode == "confirm":
        result = approve(args.take, args.confirmation, args.out)
    else:
        jobs = {"sample": args.input.resolve()} if args.mode == "sample" else manifest(args.input)
        result = run(args.mode, jobs, args.template, args.gsap, args.browser, args.runtime,
                     args.root, getattr(args, "lock", None))
    print(clock.encoded(result), end="")
    return 1 if result.get("failures") else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        sys.exit(2)
