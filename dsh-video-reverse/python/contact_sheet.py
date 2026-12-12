"""Render clean annotated storyboard contact sheets for DeepSeek & local VLM inspection."""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont


def _load_font(size: int = 18) -> ImageFont.ImageFont:
    candidates = [
        "C:/Windows/Fonts/consola.ttf",
        "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/msyh.ttc",
    ]
    for fp in candidates:
        if Path(fp).is_file():
            try:
                return ImageFont.truetype(fp, size)
            except Exception:
                pass
    return ImageFont.load_default()


def build_contact_sheet(
    entries: list[dict[str, Any]],
    out_path: Path,
    max_sheet_side: int = 1920,
    quality: int = 88,
) -> Path:
    if not entries:
        raise ValueError("build_contact_sheet: entries is empty")

    n = len(entries)
    cols = min(3, n) if n <= 6 else min(4, math.ceil(math.sqrt(n)))
    rows = math.ceil(n / cols)

    with Image.open(entries[0]["path"]) as first:
        fw, fh = first.size
    aspect = fh / max(fw, 1)

    pad = 12
    banner_h = 30
    cell_w = min(580, max(320, (max_sheet_side - pad * (cols + 1)) // cols))
    cell_h = int(cell_w * aspect)
    if (cell_h + banner_h) * rows + pad * (rows + 1) > max_sheet_side:
        avail_h = max(240, (max_sheet_side - pad * (rows + 1)) // rows - banner_h)
        cell_h = avail_h
        cell_w = max(200, int(cell_h / max(aspect, 0.25)))

    sheet_w = cols * cell_w + pad * (cols + 1)
    sheet_h = rows * (cell_h + banner_h) + pad * (rows + 1)

    canvas = Image.new("RGB", (sheet_w, sheet_h), (18, 20, 26))
    draw = ImageDraw.Draw(canvas)
    font = _load_font(16)

    for i, item in enumerate(entries):
        r, c = divmod(i, cols)
        x = pad + c * (cell_w + pad)
        y = pad + r * (cell_h + banner_h + pad)

        # Top badge bar
        draw.rectangle([x, y, x + cell_w, y + banner_h], fill=(30, 35, 48))
        label = str(item.get("label", f"#{i + 1}"))
        draw.text((x + 8, y + 6), label, fill=(240, 244, 255), font=font)

        with Image.open(item["path"]) as im:
            im = im.convert("RGB")
            im.thumbnail((cell_w, cell_h), Image.Resampling.LANCZOS)
            canvas.paste(im, (x + (cell_w - im.width) // 2, y + banner_h + (cell_h - im.height) // 2))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path, format="JPEG", quality=quality, optimize=True)
    return out_path
