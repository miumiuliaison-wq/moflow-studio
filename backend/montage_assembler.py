"""Zero-point local multi-shot beat-sync montage assembler (OpenCV + imageio-ffmpeg).

Converts 3-5 short AI clips (typically 5s each) into a crisp, high-retention 9:16
vertical montage:
1. Automatically selects the steadiest temporal window per clip (skipping drift-prone tails).
2. Applies center aspect-fit + 1.5% micro-crop + subtle optical CMOS luminance grain &
   vignette (reusing backend/realism_post.py) to eliminate plastic smoothness and break
   duplicate visual hashes.
3. Encodes clean H.264 (yuv420p, +faststart) via imageio-ffmpeg and optionally muxes
   a BGM / ambient audio track with smooth fade-out.
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path
from typing import Any, Sequence

import cv2
import numpy as np
from PIL import Image, ImageDraw

from .realism_post import _apply_optical_pass


def get_ffmpeg_exe() -> str:
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        exe = shutil.which("ffmpeg")
        if exe:
            return exe
        raise RuntimeError("未找到 ffmpeg（请安装 imageio-ffmpeg 或配置系统 ffmpeg）")


def probe_video_info(video_path: Path | str) -> dict[str, Any]:
    path = Path(video_path)
    if not path.is_file():
        raise FileNotFoundError(f"视频不存在: {path}")
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        raise ValueError(f"无法打开视频: {path}")
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 24.0)
        frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        return {
            "path": str(path),
            "width": w,
            "height": h,
            "fps": round(fps, 3),
            "frames": frames,
            "duration_sec": round(frames / max(fps, 1.0), 3),
        }
    finally:
        cap.release()


def find_steadiest_window(
    video_path: Path | str,
    window_sec: float = 2.5,
    skip_tail_sec: float = 0.6,
) -> tuple[float, float]:
    """Scan frame-to-frame luminance jitter and return the smoothest (start_sec, duration_sec)."""
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise ValueError(f"无法打开视频: {video_path}")
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 24.0)
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        total_sec = total / max(fps, 1.0)
        if total_sec <= window_sec + 0.15:
            return 0.0, max(0.2, min(window_sec, total_sec))

        usable_end = max(window_sec, total_sec - max(0.0, skip_tail_sec))
        step = max(1, int(round(fps / 6.0)))  # ~6 samples/sec
        sample_times: list[float] = []
        diffs: list[float] = []
        prev_gray: np.ndarray | None = None
        idx = 0
        while True:
            ok, frame = cap.read()
            if not ok or frame is None:
                break
            t = idx / max(fps, 1.0)
            if t > usable_end:
                break
            if idx % step == 0:
                small = cv2.resize(frame, (128, 128), interpolation=cv2.INTER_AREA)
                gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY).astype(np.float32)
                if prev_gray is not None:
                    diffs.append(float(np.mean(np.abs(gray - prev_gray))))
                    sample_times.append(t)
                prev_gray = gray
            idx += 1

        if len(diffs) < 3:
            return 0.0, min(window_sec, usable_end)

        win_samples = max(2, int(round(window_sec * 6.0)))
        if win_samples >= len(diffs):
            return 0.0, min(window_sec, usable_end)

        best_start = 0.0
        best_cost = float("inf")
        arr = np.array(diffs, dtype=np.float32)
        for i in range(0, len(arr) - win_samples + 1):
            seg = arr[i : i + win_samples]
            # Prefer smooth, non-frozen segments: penalize high flicker spikes (std + p90)
            cost = float(np.std(seg) * 2.0 + np.percentile(seg, 90))
            if float(np.mean(seg)) < 0.25:
                cost += 2.0  # slight penalty for completely frozen frames
            if cost < best_cost:
                best_cost = cost
                best_start = max(0.0, sample_times[i] - (1.0 / 6.0))

        best_start = min(best_start, max(0.0, usable_end - window_sec))
        return round(best_start, 3), round(min(window_sec, total_sec - best_start), 3)
    finally:
        cap.release()


def _fit_and_crop(bgr: np.ndarray, target_w: int, target_h: int, crop_ratio: float = 0.015) -> np.ndarray:
    h, w = bgr.shape[:2]
    target_ar = target_w / float(target_h)
    src_ar = w / float(h)
    if src_ar > target_ar:
        new_w = int(round(h * target_ar))
        x0 = max(0, (w - new_w) // 2)
        bgr = bgr[:, x0 : x0 + new_w]
    else:
        new_h = int(round(w / target_ar))
        y0 = max(0, (h - new_h) // 2)
        bgr = bgr[y0 : y0 + new_h, :]

    if crop_ratio > 0:
        ch, cw = bgr.shape[:2]
        dy = int(round(ch * crop_ratio))
        dx = int(round(cw * crop_ratio))
        if ch - 2 * dy > 32 and cw - 2 * dx > 32:
            bgr = bgr[dy : ch - dy, dx : cw - dx]

    return cv2.resize(bgr, (target_w, target_h), interpolation=cv2.INTER_LANCZOS4)


def _sample_clip_frames(
    video_path: Path,
    *,
    start_sec: float,
    duration_sec: float,
    target_fps: int,
    target_w: int,
    target_h: int,
    crop_ratio: float,
    grain_sigma: float,
    vignette: float,
    seed_offset: int,
) -> list[np.ndarray]:
    cap = cv2.VideoCapture(str(video_path))
    if not cap.isOpened():
        raise ValueError(f"无法打开片段视频: {video_path}")
    try:
        src_fps = float(cap.get(cv2.CAP_PROP_FPS) or target_fps)
        total_src = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        start_idx = max(0, int(round(start_sec * src_fps)))
        n_out = max(1, int(round(duration_sec * target_fps)))

        # Read needed source frame range into a small local buffer
        end_idx = min(max(total_src - 1, start_idx), int(round((start_sec + duration_sec) * src_fps)) + 2)
        cap.set(cv2.CAP_PROP_POS_FRAMES, start_idx)
        src_frames: list[np.ndarray] = []
        for _ in range(max(1, end_idx - start_idx + 1)):
            ok, fr = cap.read()
            if not ok or fr is None:
                break
            src_frames.append(fr)
        if not src_frames:
            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
            ok, fr = cap.read()
            if not ok or fr is None:
                raise ValueError(f"片段无可用帧: {video_path}")
            src_frames.append(fr)

        out_frames: list[np.ndarray] = []
        for i in range(n_out):
            rel = (i / max(n_out - 1, 1)) * max(len(src_frames) - 1, 0)
            src_fr = src_frames[min(len(src_frames) - 1, int(round(rel)))]
            fitted = _fit_and_crop(src_fr, target_w, target_h, crop_ratio=crop_ratio)
            if grain_sigma > 0 or vignette > 0:
                fitted = _apply_optical_pass(
                    fitted,
                    grain_sigma=grain_sigma,
                    vignette=vignette,
                    seed=seed_offset + i,
                )
            out_frames.append(fitted)
        return out_frames
    finally:
        cap.release()


def assemble_beat_montage(
    clips: Sequence[Path | str],
    out_path: Path | str,
    *,
    durations: Sequence[float] | None = None,
    bgm_path: Path | str | None = None,
    width: int = 720,
    height: int = 1280,
    fps: int = 30,
    crop_ratio: float = 0.015,
    grain_sigma: float = 1.8,
    vignette: float = 0.04,
    flash_cuts: bool = True,
    auto_steady_window: bool = True,
    crf: int = 18,
) -> dict[str, Any]:
    """Assemble multiple short clips into a polished 9:16 H.264 montage with optional BGM."""
    clip_paths = [Path(c) for c in clips]
    if not clip_paths:
        raise ValueError("至少需要 1 段输入视频 clips")
    for p in clip_paths:
        if not p.is_file():
            raise FileNotFoundError(f"输入片段不存在: {p}")

    if durations is None:
        shot_durs = [2.5] * len(clip_paths)
    else:
        shot_durs = [float(d) for d in durations]
        if len(shot_durs) != len(clip_paths):
            raise ValueError("durations 长度必须与 clips 一致")

    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg = get_ffmpeg_exe()

    all_frames: list[np.ndarray] = []
    shot_meta: list[dict[str, Any]] = []

    for idx, (clip, target_dur) in enumerate(zip(clip_paths, shot_durs)):
        if auto_steady_window:
            start_sec, actual_dur = find_steadiest_window(clip, window_sec=target_dur)
        else:
            info = probe_video_info(clip)
            start_sec, actual_dur = 0.0, min(target_dur, max(0.2, info["duration_sec"]))

        frames = _sample_clip_frames(
            clip,
            start_sec=start_sec,
            duration_sec=actual_dur,
            target_fps=fps,
            target_w=width,
            target_h=height,
            crop_ratio=crop_ratio,
            grain_sigma=grain_sigma,
            vignette=vignette,
            seed_offset=10000 * (idx + 1),
        )

        # Subtle 2-frame warm white flash transition on beat cuts (between shots)
        if flash_cuts and idx > 0 and len(frames) >= 2:
            for k, alpha in enumerate((0.28, 0.12)):
                bright = np.clip(frames[k].astype(np.float32) * (1.0 - alpha) + 255.0 * alpha, 0, 255).astype(np.uint8)
                frames[k] = bright

        all_frames.extend(frames)
        shot_meta.append({
            "shot": idx + 1,
            "source": str(clip),
            "start_sec": start_sec,
            "duration_sec": round(len(frames) / float(fps), 3),
            "frames": len(frames),
        })

    total_duration = len(all_frames) / float(fps)
    cmd: list[str] = [
        ffmpeg,
        "-y",
        "-f", "rawvideo",
        "-vcodec", "rawvideo",
        "-pix_fmt", "bgr24",
        "-s", f"{width}x{height}",
        "-r", str(fps),
        "-i", "pipe:0",
    ]

    has_audio = False
    if bgm_path is not None:
        bgm = Path(bgm_path)
        if not bgm.is_file():
            raise FileNotFoundError(f"背景音乐不存在: {bgm}")
        has_audio = True
        fade_start = max(0.0, total_duration - 0.8)
        cmd.extend([
            "-stream_loop", "-1",
            "-i", str(bgm),
            "-map", "0:v:0",
            "-map", "1:a:0",
            "-af", f"afade=t=out:st={fade_start:.2f}:d=0.8",
            "-c:a", "aac",
            "-b:a", "192k",
            "-shortest",
        ])

    cmd.extend([
        "-c:v", "libx264",
        "-preset", "medium",
        "-crf", str(int(crf)),
        "-pix_fmt", "yuv420p",
        "-movflags", "+faststart",
        str(out),
    ])

    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert proc.stdin is not None
    try:
        for fr in all_frames:
            proc.stdin.write(fr.tobytes())
        proc.stdin.close()
    except BrokenPipeError:
        pass

    _, stderr = proc.communicate(timeout=180)
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg 封装失败 (code={proc.returncode}): {stderr.decode('utf-8', errors='replace')[-600:]}")

    return {
        "output_path": str(out),
        "width": width,
        "height": height,
        "fps": fps,
        "total_frames": len(all_frames),
        "duration_sec": round(total_duration, 3),
        "has_audio": has_audio,
        "size_bytes": out.stat().st_size,
        "shots": shot_meta,
        "cost_points": 0,
    }


def make_verification_strip(
    video_path: Path | str,
    out_image: Path | str,
    *,
    samples: int = 8,
    thumb_w: int = 240,
) -> Path:
    """Create a horizontal/grid contact sheet of evenly sampled frames for visual QC."""
    vpath = Path(video_path)
    out = Path(out_image)
    out.parent.mkdir(parents=True, exist_ok=True)
    cap = cv2.VideoCapture(str(vpath))
    if not cap.isOpened():
        raise ValueError(f"无法打开视频: {vpath}")
    try:
        total = max(1, int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 1))
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
        indices = np.linspace(0, max(0, total - 1), num=max(1, samples), dtype=int)
        tiles: list[Image.Image] = []
        for idx in indices:
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(idx))
            ok, fr = cap.read()
            if not ok or fr is None:
                continue
            rgb = cv2.cvtColor(fr, cv2.COLOR_BGR2RGB)
            im = Image.fromarray(rgb)
            scale = thumb_w / max(im.width, 1)
            im = im.resize((thumb_w, max(1, int(round(im.height * scale)))), Image.Resampling.LANCZOS)
            draw = ImageDraw.Draw(im)
            draw.rectangle([4, 4, 92, 26], fill=(0, 0, 0))
            draw.text((8, 7), f"t={idx / max(fps, 1.0):.2f}s", fill=(255, 255, 255))
            tiles.append(im)
        if not tiles:
            raise ValueError(f"无法从视频抽取检验帧: {vpath}")
        cols = min(4, len(tiles))
        rows = (len(tiles) + cols - 1) // cols
        tw, th = tiles[0].size
        sheet = Image.new("RGB", (cols * tw, rows * th), (18, 18, 18))
        for i, tile in enumerate(tiles):
            sheet.paste(tile, ((i % cols) * tw, (i // cols) * th))
        sheet.save(out, format="JPEG", quality=92)
        return out
    finally:
        cap.release()
