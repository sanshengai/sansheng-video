#!/usr/bin/env python3
"""把封面母版图（PNG/JPG）导出为网页与 App 用的 WebP 封面和缩略图，或只读校验已导出的文件。

用法：
  python3 scripts/export_covers.py cover-16x9.png --out-dir web/covers --stem ep07
  python3 scripts/export_covers.py --check-only web/covers/ep07-1a2b3c4d.webp

规则：
  - 按母版宽高比选规格：横版 16:9 出 1200×675 封面 + 640×360 缩略图，竖版 9:16 出 720×1280 + 360×640；
    profile 的 delivery.covers.<landscape|portrait> 可覆盖，每项为 [宽, 高, 体积上限 KB]。
  - 宽高比与目标相差超过 2% 直接拒绝（先回到封面设计改构图，不擅自裁掉人脸或标题）；更小的差异居中裁齐。
  - WebP 质量从 82 起逐步下调到 60，仍超体积上限就失败，不把超限文件交出去。
  - 文件名带内容 SHA-256 前 8 位（<stem>[-thumb]-<sha8>.webp），可按不可变长缓存发布；同名旧文件不覆盖。
  - 母版图本身不上云；输出回执 covers.json 列出每个文件的尺寸、体积与 SHA-256。
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import sys
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_SPECS = {
    "landscape": [[1200, 675, 350], [640, 360, 120]],
    "portrait": [[720, 1280, 350], [360, 640, 120]],
}
QUALITIES = (82, 78, 74, 70, 66, 62, 60)
ASPECT_TOLERANCE = 0.02


def load_specs(profile_dir: str | None = None) -> dict:
    """profile 的 delivery.covers 覆盖默认规格；没有 profile 时用默认值。"""
    specs = {k: [list(x) for x in v] for k, v in DEFAULT_SPECS.items()}
    sys.path.insert(0, str(ROOT))
    from setup import profile  # setup.py 的 main 受 __name__ 保护
    prof = profile(profile_dir)
    covers = ((prof or {}).get("configuration", {}).get("delivery") or {}).get("covers") or {}
    for key in ("landscape", "portrait"):
        rows = covers.get(key)
        if rows is None:
            continue
        if not (isinstance(rows, list) and rows and all(
                isinstance(r, list) and len(r) == 3 and all(isinstance(n, int) and n > 0 for n in r) for r in rows)):
            raise ValueError(f"delivery.covers.{key} 须为 [[宽, 高, 体积上限KB], ...]")
        specs[key] = rows
    return specs


def orientation(width: int, height: int) -> str:
    return "portrait" if height > width else "landscape"


def fit(image: Image.Image, width: int, height: int) -> Image.Image:
    src = image.width / image.height
    dst = width / height
    if abs(src - dst) / dst > ASPECT_TOLERANCE:
        raise ValueError(f"母版宽高比 {image.width}×{image.height} 与目标 {width}×{height} 相差超过 2%，先改封面构图")
    if src > dst:  # 略宽：左右居中裁齐
        w = round(image.height * dst)
        x = (image.width - w) // 2
        image = image.crop((x, 0, x + w, image.height))
    elif src < dst:
        h = round(image.width / dst)
        y = (image.height - h) // 2
        image = image.crop((0, y, image.width, y + h))
    return image.resize((width, height), Image.LANCZOS)


def encode(image: Image.Image, limit_kb: int) -> tuple[bytes, int]:
    has_alpha = image.mode in ("RGBA", "LA") or (image.mode == "P" and "transparency" in image.info)
    image = image.convert("RGBA" if has_alpha else "RGB")
    for q in QUALITIES:
        buf = io.BytesIO()
        image.save(buf, "WEBP", quality=q, method=6)
        if buf.tell() <= limit_kb * 1024:
            return buf.getvalue(), q
    raise ValueError(f"质量降到 {QUALITIES[-1]} 仍超过 {limit_kb} KB，先简化封面画面")


def export(master: Path, out_dir: Path, stem: str, specs: dict) -> list[dict]:
    if not stem or "/" in stem or stem.startswith("."):
        raise ValueError("stem 不能为空，也不能含路径")
    image = Image.open(master)
    image.load()
    rows = specs[orientation(image.width, image.height)]
    out_dir.mkdir(parents=True, exist_ok=True)
    receipt = []
    for i, (w, h, limit) in enumerate(rows):
        data, q = encode(fit(image, w, h), limit)
        sha = hashlib.sha256(data).hexdigest()
        name = f"{stem}{'' if i == 0 else '-thumb' if i == 1 else f'-s{i}'}-{sha[:8]}.webp"
        target = out_dir / name
        if not target.exists():
            target.write_bytes(data)
        elif hashlib.sha256(target.read_bytes()).hexdigest() != sha:
            raise ValueError(f"{target} 已存在且内容不同，拒绝覆盖")
        receipt.append({"name": name, "width": w, "height": h, "bytes": len(data), "limit_kb": limit,
                        "quality": q, "sha256": sha, "source": master.name})
    (out_dir / f"{stem}.covers.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
    return receipt


def check(path: Path, specs: dict) -> list[str]:
    errors = []
    try:
        image = Image.open(path)
        image.load()
    except Exception as exc:  # noqa: BLE001 - 读不出就是不合格
        return [f"读不出图片：{exc}"]
    if image.format != "WEBP":
        errors.append(f"格式是 {image.format}，应为 WEBP")
    sizes = {(w, h): limit for rows in specs.values() for w, h, limit in rows}
    limit = sizes.get((image.width, image.height))
    if limit is None:
        errors.append(f"尺寸 {image.width}×{image.height} 不在规格内")
    elif path.stat().st_size > limit * 1024:
        errors.append(f"体积 {path.stat().st_size // 1024} KB 超过上限 {limit} KB")
    sha8 = hashlib.sha256(path.read_bytes()).hexdigest()[:8]
    if not path.stem.endswith("-" + sha8):
        errors.append("文件名没有以内容 SHA-256 前 8 位结尾，不能按不可变长缓存发布")
    return errors


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("inputs", nargs="+", type=Path)
    ap.add_argument("--out-dir", type=Path)
    ap.add_argument("--stem", help="输出文件名前缀，例如集号 ep07")
    ap.add_argument("--check-only", action="store_true")
    ap.add_argument("--profile-dir")
    a = ap.parse_args(argv)
    try:
        specs = load_specs(a.profile_dir)
    except (OSError, ValueError) as exc:
        print(f"profile 读取失败：{exc}", file=sys.stderr)
        return 2
    if a.check_only:
        bad = 0
        for p in a.inputs:
            errs = check(p, specs)
            print(json.dumps({"file": str(p), "ok": not errs, "errors": errs}, ensure_ascii=False))
            bad += bool(errs)
        return 1 if bad else 0
    if len(a.inputs) != 1 or not a.out_dir or not a.stem:
        ap.error("导出时给一张母版图，并指定 --out-dir 与 --stem")
    try:
        receipt = export(a.inputs[0], a.out_dir, a.stem, specs)
    except (OSError, ValueError) as exc:
        print(f"导出失败：{exc}", file=sys.stderr)
        return 1
    print(json.dumps(receipt, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
