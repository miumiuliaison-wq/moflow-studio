"""Programmatic Visual Framing Classifier (Zero Manual Inspection).

Uses locally cached MediaPipe PoseLandmarker (33 anatomical landmarks, pure CPU, 0 API cost)
to classify images and videos into exact framing buckets:
  - full_body     : 全身（头顶至脚踝/脚部完整在画内）
  - three_quarter : 7分（盆骨以下至小腿上半部分，不含脚踝；含 subtag: calf_upper / below_knee / thigh_up）
  - half_body     : 半身（盆骨及以上，不含膝盖；含 subtag: pelvis_up / waist_up）
  - close_up      : 特写/大头（肩线以上）
  - multi_person  : 多人画面
  - no_person     : 无有效人物

Also provides `is_framing_compatible()` to automatically prevent mismatched
portrait + driving-dance pairs before spending generation points.
"""
from __future__ import annotations

import json
import statistics
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from .outfit_qc import _get_pose_landmarker, imread_unicode

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v"}

LABEL_ZH = {
    "full_body": "全身",
    "three_quarter": "7分(小腿上半部分)",
    "half_body": "半身(盆骨以上)",
    "close_up": "特写",
    "multi_person": "多人",
    "no_person": "无人",
    "error": "读取失败",
}

# MediaPipe 33 Pose Landmark indices
IDX_NOSE = 0
IDX_LEFT_EAR = 7
IDX_RIGHT_EAR = 8
IDX_LEFT_SHOULDER = 11
IDX_RIGHT_SHOULDER = 12
IDX_LEFT_HIP = 23
IDX_RIGHT_HIP = 24
IDX_LEFT_KNEE = 25
IDX_RIGHT_KNEE = 26
IDX_LEFT_ANKLE = 27
IDX_RIGHT_ANKLE = 28
IDX_FEET = (29, 30, 31, 32)


@dataclass
class FramingResult:
    path: str = ""
    media_type: str = "image"  # "image" | "video"
    label: str = "no_person"  # full_body | three_quarter | half_body | close_up | multi_person | no_person | error
    label_zh: str = "无人"
    subtag: str = ""  # full_feet | full_ankle | calf_upper | below_knee | thigh_up | pelvis_up | waist_up | headshot
    person_count: int = 0
    confidence: float = 0.0
    width: int = 0
    height: int = 0
    aspect_ratio: float = 0.0
    duration: float = 0.0
    framing_stability: float = 1.0
    landmarks_summary: dict[str, float] = field(default_factory=dict)
    frame_votes: dict[str, int] = field(default_factory=dict)
    reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _lm_xyv(lm: Any) -> tuple[float, float, float]:
    x = float(getattr(lm, "x", -1.0))
    y = float(getattr(lm, "y", -1.0))
    v = float(getattr(lm, "visibility", 0.0) or 0.0)
    return x, y, v


def _in_frame(lm: Any, vis_thresh: float = 0.45, max_y: float = 0.985) -> bool:
    if lm is None:
        return False
    x, y, v = _lm_xyv(lm)
    return v >= vis_thresh and -0.03 <= x <= 1.03 and -0.02 <= y <= max_y


def _valid_points(lms: list[Any], indices: tuple[int, ...], vis_thresh: float = 0.45, max_y: float = 0.985) -> list[tuple[float, float, float]]:
    pts: list[tuple[float, float, float]] = []
    for idx in indices:
        if idx < len(lms) and _in_frame(lms[idx], vis_thresh=vis_thresh, max_y=max_y):
            pts.append(_lm_xyv(lms[idx]))
    return pts


def _pose_span(lms: list[Any]) -> tuple[float, float]:
    xs: list[float] = []
    ys: list[float] = []
    vs: list[float] = []
    for idx in (
        IDX_NOSE,
        IDX_LEFT_EAR,
        IDX_RIGHT_EAR,
        IDX_LEFT_SHOULDER,
        IDX_RIGHT_SHOULDER,
        IDX_LEFT_HIP,
        IDX_RIGHT_HIP,
        IDX_LEFT_KNEE,
        IDX_RIGHT_KNEE,
        IDX_LEFT_ANKLE,
        IDX_RIGHT_ANKLE,
    ):
        if idx < len(lms):
            x, y, v = _lm_xyv(lms[idx])
            if v >= 0.40 and -0.05 <= x <= 1.05 and -0.05 <= y <= 1.05:
                xs.append(x)
                ys.append(y)
                vs.append(v)
    if len(ys) < 2:
        return 0.0, 0.0
    span = max(max(ys) - min(ys), max(xs) - min(xs))
    return span, float(sum(vs) / len(vs))


def classify_pose_landmarks(poses: list[list[Any]]) -> FramingResult:
    """Classify framing strictly from MediaPipe 33-point pose landmarks (pure math, deterministic)."""
    if not poses:
        return FramingResult(label="no_person", label_zh=LABEL_ZH["no_person"], reason="未检测到人体骨骼")

    scored: list[tuple[float, float, list[Any]]] = []
    for p in poses:
        if len(p) < 29:
            continue
        span, mean_v = _pose_span(p)
        if span >= 0.10 and mean_v >= 0.40:
            scored.append((span, mean_v, p))

    if not scored:
        return FramingResult(label="no_person", label_zh=LABEL_ZH["no_person"], reason="骨骼置信度不足")

    scored.sort(key=lambda t: (t[0] * t[1]), reverse=True)
    primary_span, primary_v, lms = scored[0]

    # Multi-person detection: second prominent person with >= 35% of primary height
    significant_others = [t for t in scored[1:] if t[0] >= primary_span * 0.35 and t[1] >= 0.50]
    person_count = 1 + len(significant_others)
    if person_count >= 2:
        return FramingResult(
            label="multi_person",
            label_zh=LABEL_ZH["multi_person"],
            person_count=person_count,
            confidence=round(primary_v, 3),
            reason=f"检测到 {person_count} 名显著人物",
        )

    head_pts = _valid_points(lms, (IDX_NOSE, IDX_LEFT_EAR, IDX_RIGHT_EAR), vis_thresh=0.40, max_y=0.95)
    shoulder_pts = _valid_points(lms, (IDX_LEFT_SHOULDER, IDX_RIGHT_SHOULDER), vis_thresh=0.45, max_y=0.96)
    hip_pts = _valid_points(lms, (IDX_LEFT_HIP, IDX_RIGHT_HIP), vis_thresh=0.45, max_y=0.97)
    knee_pts = _valid_points(lms, (IDX_LEFT_KNEE, IDX_RIGHT_KNEE), vis_thresh=0.45, max_y=0.965)
    ankle_pts = _valid_points(lms, (IDX_LEFT_ANKLE, IDX_RIGHT_ANKLE), vis_thresh=0.45, max_y=0.985)
    foot_pts = _valid_points(lms, IDX_FEET, vis_thresh=0.45, max_y=0.992)

    if not head_pts and not shoulder_pts:
        return FramingResult(label="no_person", label_zh=LABEL_ZH["no_person"], reason="未检测到头部或肩部")

    head_y = min(p[1] for p in head_pts) if head_pts else (min(p[1] for p in shoulder_pts) - 0.08)
    shoulder_y = sum(p[1] for p in shoulder_pts) / len(shoulder_pts) if shoulder_pts else -1.0
    hip_y = sum(p[1] for p in hip_pts) / len(hip_pts) if hip_pts else -1.0
    knee_y = sum(p[1] for p in knee_pts) / len(knee_pts) if knee_pts else -1.0
    ankle_y = sum(p[1] for p in ankle_pts) / len(ankle_pts) if ankle_pts else -1.0
    foot_y = max(p[1] for p in foot_pts) if foot_pts else -1.0

    summary: dict[str, float] = {}
    if len(lms) >= 11:
        summary["face_visibility"] = round(min(_lm_xyv(lms[i])[2] for i in (0, 2, 5, 9, 10)), 4)
    for k, val in (
        ("head_y", head_y),
        ("shoulder_y", shoulder_y),
        ("hip_y", hip_y),
        ("knee_y", knee_y),
        ("ankle_y", ankle_y),
        ("foot_y", foot_y),
    ):
        if val >= 0.0:
            summary[k] = round(val, 4)

    # 1. FULL BODY (全身): knees + ankle or foot visible inside frame with sufficient full-height span
    lowest_lower_y = max(ankle_y, foot_y)
    if shoulder_pts and knee_pts and (ankle_pts or foot_pts) and (lowest_lower_y - head_y) >= 0.40:
        subtag = "full_feet" if foot_pts else "full_ankle"
        conf = sum(p[2] for p in (ankle_pts + foot_pts + knee_pts)) / len(ankle_pts + foot_pts + knee_pts)
        return FramingResult(
            label="full_body",
            label_zh=LABEL_ZH["full_body"],
            subtag=subtag,
            person_count=1,
            confidence=round(conf, 3),
            landmarks_summary=summary,
            reason=f"脚踝/脚部在画内 (lowest_y={lowest_lower_y:.2f}, span={lowest_lower_y - head_y:.2f})",
        )

    # 2. THREE-QUARTER (7分：小腿上半部分 / 盆骨以下至膝下，不含脚踝)
    if shoulder_pts and hip_pts and knee_pts:
        subtag = "calf_upper" if knee_y <= 0.86 else "below_knee"
        conf = sum(p[2] for p in (hip_pts + knee_pts)) / len(hip_pts + knee_pts)
        return FramingResult(
            label="three_quarter",
            label_zh=LABEL_ZH["three_quarter"],
            subtag=subtag,
            person_count=1,
            confidence=round(conf, 3),
            landmarks_summary=summary,
            reason=f"膝盖在画内且截断于小腿上半部分 (knee_y={knee_y:.2f}, 无脚踝)",
        )

    # 2b. Thigh-up (大腿中段，盆骨明显高于画底、膝盖刚好出画框 -> 归入 three_quarter 并标 thigh_up)
    if shoulder_pts and hip_pts and hip_y <= 0.78:
        conf = sum(p[2] for p in (shoulder_pts + hip_pts)) / len(shoulder_pts + hip_pts)
        return FramingResult(
            label="three_quarter",
            label_zh=LABEL_ZH["three_quarter"],
            subtag="thigh_up",
            person_count=1,
            confidence=round(conf, 3),
            landmarks_summary=summary,
            reason=f"盆骨高于画底且露出大腿 (hip_y={hip_y:.2f}, 膝盖出画)",
        )

    # 3. HALF BODY (半身：盆骨以上)
    if shoulder_pts and shoulder_y <= 0.85:
        subtag = "pelvis_up" if (hip_pts and hip_y <= 0.96) else "waist_up"
        pts_used = shoulder_pts + (hip_pts if hip_pts else [])
        conf = sum(p[2] for p in pts_used) / len(pts_used)
        return FramingResult(
            label="half_body",
            label_zh=LABEL_ZH["half_body"],
            subtag=subtag,
            person_count=1,
            confidence=round(conf, 3),
            landmarks_summary=summary,
            reason=f"盆骨及以上构图 (shoulder_y={shoulder_y:.2f}, hip_y={hip_y:.2f})",
        )

    # 4. CLOSE-UP (特写/大头)
    conf = sum(p[2] for p in head_pts) / len(head_pts) if head_pts else primary_v
    return FramingResult(
        label="close_up",
        label_zh=LABEL_ZH["close_up"],
        subtag="headshot",
        person_count=1,
        confidence=round(conf, 3),
        landmarks_summary=summary,
        reason=f"仅头部/肩以上特写 (head_y={head_y:.2f})",
    )


def classify_bgr_frame(bgr: np.ndarray) -> FramingResult:
    """Run MediaPipe PoseLandmarker on an in-memory OpenCV BGR image."""
    import mediapipe as mp

    h, w = bgr.shape[:2]
    # Downscale very large images for fast, consistent pose detection
    max_side = max(h, w)
    if max_side > 1280:
        scale = 1280.0 / max_side
        work = cv2.resize(bgr, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
    else:
        work = bgr
    rgb = cv2.cvtColor(work, cv2.COLOR_BGR2RGB)
    mp_img = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
    landmarker = _get_pose_landmarker()
    det = landmarker.detect(mp_img)
    res = classify_pose_landmarks(list(det.pose_landmarks or []))
    res.width = w
    res.height = h
    res.aspect_ratio = round(w / max(h, 1), 3)
    return res


def classify_image_framing(path: Path | str) -> FramingResult:
    """Classify framing of an image file on disk."""
    p = Path(path)
    bgr = imread_unicode(p)
    if bgr is None or bgr.size == 0:
        return FramingResult(
            path=str(p),
            media_type="image",
            label="error",
            label_zh=LABEL_ZH["error"],
            reason="无法解码图片文件",
        )
    res = classify_bgr_frame(bgr)
    res.path = str(p)
    res.media_type = "image"
    return res


def classify_video_framing(path: Path | str, sample_frames: int = 5) -> FramingResult:
    """Classify framing of a video file by sampling evenly spaced frames and aggregating via majority vote."""
    p = Path(path)
    cap = cv2.VideoCapture(str(p))
    if not cap.isOpened():
        return FramingResult(
            path=str(p),
            media_type="video",
            label="error",
            label_zh=LABEL_ZH["error"],
            reason="无法打开视频文件",
        )

    try:
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        duration = round(total / fps, 2) if total > 0 and fps > 0 else 0.0

        sample_frames = max(1, min(int(sample_frames), 15))
        if total > 0:
            fracs = [0.15 + 0.70 * (i / max(sample_frames - 1, 1)) for i in range(sample_frames)] if sample_frames > 1 else [0.5]
            indices = sorted({max(0, min(total - 1, int(total * f))) for f in fracs})
        else:
            indices = [0]

        frame_results: list[FramingResult] = []
        for idx in indices:
            cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
            ok, frame = cap.read()
            if ok and frame is not None and frame.size > 0:
                frame_results.append(classify_bgr_frame(frame))
    finally:
        cap.release()

    if not frame_results:
        return FramingResult(
            path=str(p),
            media_type="video",
            label="error",
            label_zh=LABEL_ZH["error"],
            width=w,
            height=h,
            aspect_ratio=round(w / max(h, 1), 3),
            duration=duration,
            reason="视频未读取到有效帧",
        )

    votes = Counter(r.label for r in frame_results)
    # Ignore transient no_person frames if at least half the frames have valid person detections
    non_empty = [r for r in frame_results if r.label not in ("no_person", "error")]
    pool = non_empty if len(non_empty) >= max(1, len(frame_results) // 2) else frame_results
    pool_votes = Counter(r.label for r in pool)

    # Tie-breaker priority favors more complete framing when tied
    priority = {"full_body": 4, "three_quarter": 3, "half_body": 2, "close_up": 1, "multi_person": 0, "no_person": -1}
    top_label = max(pool_votes.items(), key=lambda kv: (kv[1], priority.get(kv[0], -2)))[0]
    matching = [r for r in pool if r.label == top_label]

    subtag_votes = Counter(r.subtag for r in matching if r.subtag)
    top_subtag = subtag_votes.most_common(1)[0][0] if subtag_votes else ""

    # Median landmark summary across matching frames
    agg_landmarks: dict[str, float] = {}
    all_keys = {k for r in matching for k in r.landmarks_summary}
    for k in sorted(all_keys):
        vals = [r.landmarks_summary[k] for r in matching if k in r.landmarks_summary]
        if vals:
            agg_landmarks[k] = round(float(statistics.median(vals)), 4)

    stability = round(len(matching) / max(len(frame_results), 1), 3)
    avg_conf = round(sum(r.confidence for r in matching) / max(len(matching), 1), 3)
    max_persons = max((r.person_count for r in matching), default=0)

    return FramingResult(
        path=str(p),
        media_type="video",
        label=top_label,
        label_zh=LABEL_ZH.get(top_label, top_label),
        subtag=top_subtag,
        person_count=max_persons,
        confidence=avg_conf,
        width=w or frame_results[0].width,
        height=h or frame_results[0].height,
        aspect_ratio=round((w or frame_results[0].width) / max(h or frame_results[0].height, 1), 3),
        duration=duration,
        framing_stability=stability,
        landmarks_summary=agg_landmarks,
        frame_votes=dict(votes),
        reason=f"抽检 {len(frame_results)} 帧投票 {dict(votes)}, 稳定度={stability:.0%}",
    )


def classify_media_file(path: Path | str, sample_frames: int = 5) -> FramingResult:
    """Auto-dispatch image or video framing classification based on file suffix."""
    p = Path(path)
    ext = p.suffix.lower()
    if ext in IMAGE_EXTS:
        return classify_image_framing(p)
    if ext in VIDEO_EXTS:
        return classify_video_framing(p, sample_frames=sample_frames)
    return FramingResult(
        path=str(p),
        media_type="unknown",
        label="error",
        label_zh=LABEL_ZH["error"],
        reason=f"不支持的文件格式: {ext}",
    )


def is_framing_compatible(
    portrait_label: str,
    dance_label: str,
    allow_adjacent: bool = False,
) -> tuple[bool, str]:
    """Check whether a portrait image and a driving dance video have compatible framing for motion transfer."""
    valid = {"full_body", "three_quarter", "half_body"}
    if portrait_label not in valid or dance_label not in valid:
        return False, f"非有效单人景别组合: portrait={portrait_label}, dance={dance_label}"
    if portrait_label == dance_label:
        return True, f"景别完全匹配 ({portrait_label})"
    if allow_adjacent and {portrait_label, dance_label} in (
        {"full_body", "three_quarter"},
        {"three_quarter", "half_body"},
    ):
        return True, f"相邻景别兼容 ({portrait_label} <-> {dance_label})"
    return False, f"景别不匹配，易导致肢体畸变: portrait={portrait_label} vs dance={dance_label}"
