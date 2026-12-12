"""Lightweight Pure-CPU Optical Camera Realism Polish (OpenCV + Pillow).

Adds authentic smartphone optical characteristics to reduce CGI/plastic smoothness:
- Fine luminance-only CMOS sensor grain (zero harsh chroma noise)
- Very mild natural lens corner vignette
- Clean metadata re-encoding (removes generator JSON/workflow PNG chunks)
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image


def _apply_optical_pass(bgr: np.ndarray, grain_sigma: float = 2.6, vignette: float = 0.06, seed: int | None = None) -> np.ndarray:
    """Apply subtle natural camera luminance grain and mild optical vignette to a BGR image."""
    h, w = bgr.shape[:2]
    rng = np.random.default_rng(seed)

    out = bgr.astype(np.float32)

    # 1. Mild radial lens vignette
    if vignette > 0:
        yy, xx = np.ogrid[:h, :w]
        cy, cx = h / 2.0, w / 2.0
        dist2 = ((xx - cx) / max(cx, 1.0)) ** 2 + ((yy - cy) / max(cy, 1.0)) ** 2
        mask = np.clip(1.0 - vignette * np.clip(dist2, 0.0, 1.6), 0.78, 1.0).astype(np.float32)
        out *= mask[:, :, None]

    # 2. Luminance-weighted fine sensor grain (slightly stronger in shadows like real CMOS sensors)
    if grain_sigma > 0:
        luma = cv2.cvtColor(np.clip(out, 0, 255).astype(np.uint8), cv2.COLOR_BGR2GRAY).astype(np.float32) / 255.0
        shadow_weight = 1.2 - 0.45 * luma
        noise = rng.normal(0.0, grain_sigma, size=(h, w)).astype(np.float32) * shadow_weight
        out += noise[:, :, None]

    return np.clip(out, 0, 255).astype(np.uint8)


def polish_image_realism(
    src_path: Path | str,
    dst_path: Path | str | None = None,
    grain_sigma: float = 2.6,
    vignette: float = 0.06,
    jpeg_quality: int = 93,
    seed: int = 42,
) -> dict[str, Any]:
    """Apply subtle optical smartphone realism polish and clean generator metadata chunks."""
    src = Path(src_path)
    if not src.is_file():
        raise FileNotFoundError(f"源文件不存在: {src}")
    dst = Path(dst_path) if dst_path else src.with_name(f"{src.stem}_polished{src.suffix}")
    dst.parent.mkdir(parents=True, exist_ok=True)

    raw = np.fromfile(str(src), dtype=np.uint8)
    bgr = cv2.imdecode(raw, cv2.IMREAD_COLOR)
    if bgr is None:
        raise ValueError(f"无法解码图片: {src}")

    polished = _apply_optical_pass(bgr, grain_sigma=grain_sigma, vignette=vignette, seed=seed)
    rgb = cv2.cvtColor(polished, cv2.COLOR_BGR2RGB)
    img = Image.fromarray(rgb)

    # Save without PNG text/workflow metadata chunks
    if dst.suffix.lower() in {".jpg", ".jpeg"}:
        img.save(dst, format="JPEG", quality=jpeg_quality, subsampling=1, optimize=True)
    else:
        img.save(dst, format="PNG", optimize=True)

    return {
        "src": str(src),
        "dst": str(dst),
        "grain_sigma": grain_sigma,
        "vignette": vignette,
        "size_bytes": dst.stat().st_size,
    }


def polish_video_realism(
    src_path: Path | str,
    dst_path: Path | str | None = None,
    grain_sigma: float = 2.0,
    vignette: float = 0.05,
) -> dict[str, Any]:
    """Apply subtle optical grain + vignette to a silent video clip via pure OpenCV (note: outputs silent MP4)."""
    src = Path(src_path)
    if not src.is_file():
        raise FileNotFoundError(f"源视频不存在: {src}")
    dst = Path(dst_path) if dst_path else src.with_name(f"{src.stem}_polished.mp4")
    dst.parent.mkdir(parents=True, exist_ok=True)

    cap = cv2.VideoCapture(str(src))
    if not cap.isOpened():
        raise ValueError(f"无法打开视频: {src}")

    fps = float(cap.get(cv2.CAP_PROP_FPS) or 24.0)
    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
    writer = cv2.VideoWriter(str(dst), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))

    frame_idx = 0
    try:
        while True:
            ok, frame = cap.read()
            if not ok or frame is None:
                break
            polished = _apply_optical_pass(frame, grain_sigma=grain_sigma, vignette=vignette, seed=1000 + frame_idx)
            writer.write(polished)
            frame_idx += 1
    finally:
        cap.release()
        writer.release()

    return {
        "src": str(src),
        "dst": str(dst),
        "frames": frame_idx,
        "fps": round(fps, 2),
        "size_bytes": dst.stat().st_size if dst.is_file() else 0,
    }
