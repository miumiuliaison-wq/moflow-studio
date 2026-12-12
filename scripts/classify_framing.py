r"""Batch Programmatic Framing Classifier CLI (Zero Manual Inspection).

Classifies all images and videos in a folder into:
  - full_body     (全身)
  - three_quarter (7分：小腿上半部分)
  - half_body     (半身：盆骨以上)
  - close_up      (特写)
  - multi_person  (多人)
  - no_person     (无人)

Examples:
  # Scan recursively and output framing_index.json (read-only)
  uv --directory d:\末流 run python scripts/classify_framing.py --input d:\末流\data\library\dances --recursive

  # Scan and copy into full_body / three_quarter / half_body subfolders
  uv --directory d:\末流 run python scripts/classify_framing.py --input d:\末流\data\library\showcases --recursive --organize copy --out d:\末流\data\library\classified
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.framing_classifier import (
    IMAGE_EXTS,
    LABEL_ZH,
    VIDEO_EXTS,
    classify_media_file,
)


def _iter_media_files(root: Path, recursive: bool, media_filter: str) -> list[Path]:
    allowed = set()
    if media_filter in ("all", "image"):
        allowed |= IMAGE_EXTS
    if media_filter in ("all", "video"):
        allowed |= VIDEO_EXTS

    if root.is_file():
        return [root] if root.suffix.lower() in allowed else []

    it = root.rglob("*") if recursive else root.glob("*")
    files = [p for p in it if p.is_file() and p.suffix.lower() in allowed]
    files.sort()
    return files


def _organize_file(src: Path, out_root: Path, bucket: str, mode: str) -> Path:
    dest_dir = out_root / bucket
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / src.name
    if dest.exists() and dest.resolve() != src.resolve():
        stem, suf = src.stem, src.suffix
        parent_tag = src.parent.name[:16]
        dest = dest_dir / f"{parent_tag}_{stem}{suf}"

    if mode == "copy":
        shutil.copy2(src, dest)
    elif mode == "move":
        shutil.move(str(src), str(dest))
    elif mode == "hardlink":
        if dest.exists():
            dest.unlink()
        os.link(src, dest)
    return dest


def main() -> int:
    parser = argparse.ArgumentParser(description="Programmatic visual framing classifier (full_body / three_quarter / half_body)")
    parser.add_argument("--input", required=True, help="Input file or directory")
    parser.add_argument("--recursive", action="store_true", help="Scan subdirectories recursively")
    parser.add_argument("--media", choices=("all", "image", "video"), default="all", help="Media types to scan")
    parser.add_argument("--sample-frames", type=int, default=5, help="Frames sampled per video (default: 5)")
    parser.add_argument("--organize", choices=("none", "copy", "move", "hardlink"), default="none", help="Organize files into framing buckets")
    parser.add_argument("--out", default="", help="Output directory for index JSON and organized folders (defaults to input dir)")
    parser.add_argument("--split-thigh-up", action="store_true", help="Put thigh_up into its own subfolder instead of three_quarter")
    parser.add_argument("--limit", type=int, default=0, help="Optional max files to process (0 = all)")
    args = parser.parse_args()

    src_path = Path(args.input).resolve()
    if not src_path.exists():
        print(f"[ERROR] Input path not found: {src_path}", file=sys.stderr)
        return 1

    out_root = Path(args.out).resolve() if args.out else (src_path if src_path.is_dir() else src_path.parent)
    out_root.mkdir(parents=True, exist_ok=True)

    files = _iter_media_files(src_path, recursive=args.recursive, media_filter=args.media)
    if args.limit > 0:
        files = files[: args.limit]

    t0 = time.time()
    records: list[dict[str, Any]] = []
    counts: Counter[str] = Counter()
    subtag_counts: Counter[str] = Counter()

    for idx, f in enumerate(files, 1):
        res = classify_media_file(f, sample_frames=args.sample_frames)
        bucket = "thigh_up" if (args.split_thigh_up and res.subtag == "thigh_up") else res.label
        row = res.to_dict()
        row["bucket"] = bucket
        if args.organize != "none" and res.label != "error":
            dest = _organize_file(f, out_root, bucket, args.organize)
            row["organized_path"] = str(dest)

        records.append(row)
        counts[bucket] += 1
        if res.subtag:
            subtag_counts[f"{res.label}:{res.subtag}"] += 1

        if idx % 20 == 0 or idx == len(files):
            elapsed = time.time() - t0
            print(f"[{idx}/{len(files)}] elapsed={elapsed:.1f}s counts={dict(counts)}")

    index_path = out_root / "framing_index.json"
    payload = {
        "input": str(src_path),
        "total": len(records),
        "elapsed_sec": round(time.time() - t0, 2),
        "summary": {k: {"count": v, "zh": LABEL_ZH.get(k, k)} for k, v in counts.most_common()},
        "subtags": dict(subtag_counts.most_common()),
        "items": records,
    }
    index_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n=== Framing Classification Summary ===")
    for k, v in counts.most_common():
        print(f"  {k:15s} ({LABEL_ZH.get(k, k):12s}): {v}")
    print(f"Index written to: {index_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
