"""Pure-CPU deterministic video & image forensic analyzer (v2.0).

Reuses all existing local weights in models_dir with ZERO downloads:
- pose_landmarker_lite.task -> shot scale, body facing angle, headroom, framing, pose crops
- face_detection_yunet_2023mar.onnx -> face visibility & high-res face zoom crop
- face_recognition_sface_2021dec.onnx -> cross-shot same-person identity consistency
- smogy_ai_detector_int8.onnx & ai_vs_deepfake_vs_real_int8.onnx -> Real vs AI/CGI domain hint
"""
from __future__ import annotations

import hashlib
import math
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageOps

from .detail_forensics import (
    analyze_region_forensics,
    build_detail_zoom_sheet,
    compute_cross_shot_face_consistency,
    detect_source_domain_onnx,
    estimate_lighting_and_dof,
    extract_embedded_metadata,
)

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".tif", ".tiff"}
VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".flv"}


def is_image_path(path: Path) -> bool:
    return path.suffix.lower() in IMAGE_EXTS


def is_video_path(path: Path) -> bool:
    return path.suffix.lower() in VIDEO_EXTS


def _save_bgr_jpeg(frame_bgr: np.ndarray, out_path: Path, max_side: int = 1280, quality: int = 88) -> tuple[int, int]:
    rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
    img = Image.fromarray(rgb)
    if max(img.size) > max_side:
        img.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    img.save(out_path, format="JPEG", quality=quality, optimize=True)
    return img.size


def _load_image_bgr(path: Path) -> np.ndarray:
    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
        rgb = np.array(im)
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)


def _laplacian_sharpness(frame_bgr: np.ndarray) -> float:
    gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
    h, w = gray.shape[:2]
    if max(h, w) > 640:
        scale = 640.0 / max(h, w)
        gray = cv2.resize(gray, (max(1, int(w * scale)), max(1, int(h * scale))))
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())


def _hsv_hist(frame_bgr: np.ndarray) -> np.ndarray:
    small = cv2.resize(frame_bgr, (160, 160))
    hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
    hist = cv2.calcHist([hsv], [0, 1], None, [24, 16], [0, 180, 0, 256])
    cv2.normalize(hist, hist, alpha=0, beta=1, norm_type=cv2.NORM_MINMAX)
    return hist


def _locate_cut(cap: cv2.VideoCapture, start: int, stop: int) -> int | None:
    """Find an abrupt decoded-frame boundary inside a coarse scan interval."""
    cap.set(cv2.CAP_PROP_POS_FRAMES, start)
    previous = None
    peak_score, boundary = 0.0, None
    for index in range(start, stop + 1):
        ok, frame = cap.read()
        if not ok:
            break
        small = cv2.resize(frame, (96, 64), interpolation=cv2.INTER_AREA)
        if previous is not None:
            diff = cv2.absdiff(previous, small).mean(axis=2)
            changed = float(np.mean(diff > 35))
            score = float(diff.mean())
            if changed >= .42 and score >= 31 and score > peak_score:
                peak_score, boundary = score, index
        previous = small
    return boundary


def _color_and_lighting_stats(frame_bgr: np.ndarray, palette_needed: bool = True) -> dict[str, Any]:
    small = cv2.resize(frame_bgr, (128, 128))
    hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
    v = hsv[:, :, 2].astype(np.float32)
    s = hsv[:, :, 1].astype(np.float32)

    brightness = float(np.mean(v) / 255.0)
    contrast = float(np.std(v) / 255.0)
    saturation = float(np.mean(s) / 255.0)

    b_mean, g_mean, r_mean = [float(x) for x in cv2.mean(small)[:3]]
    warmth = (r_mean - b_mean) / 255.0
    if warmth > 0.06:
        color_temp = "warm"
    elif warmth < -0.06:
        color_temp = "cool"
    else:
        color_temp = "neutral"

    if brightness > 0.65:
        key_tone = "high_key"
    elif brightness < 0.35:
        key_tone = "low_key"
    else:
        key_tone = "mid_key"

    palette = []
    if palette_needed:
        rgb = cv2.cvtColor(small, cv2.COLOR_BGR2RGB).reshape(-1, 3).astype(np.float32)
        criteria = (cv2.TERM_CRITERIA_EPS + cv2.TERM_CRITERIA_MAX_ITER, 12, 1.0)
        _, labels, centers = cv2.kmeans(rgb, 5, None, criteria, 3, cv2.KMEANS_PP_CENTERS)
        counts = np.bincount(labels.flatten(), minlength=5)
        order = np.argsort(-counts)
        palette = [
            f"#{int(centers[i][0]):02x}{int(centers[i][1]):02x}{int(centers[i][2]):02x}"
            for i in order
        ]

    return {
        "brightness": round(brightness, 3),
        "contrast": round(contrast, 3),
        "saturation": round(saturation, 3),
        "key_tone": key_tone,
        "color_temperature": color_temp,
        "dominant_colors": palette,
    }


# These describe how to imitate the visible transform. A single image plane
# cannot disambiguate a pan from a truck, or a zoom from dolly parallax.
MINIMAX_CAMERA = {
    "static": "[Static shot]", "push_in": "[Push in]", "pull_out": "[Pull out]",
    "pan_left": "[Pan left]", "pan_right": "[Pan right]", "tilt_up": "[Tilt up]",
    "tilt_down": "[Tilt down]", "tracking": "[Tracking shot]", "handheld": "[Shake]",
}


def _estimate_camera_motion(
    prev_bgr: np.ndarray, curr_bgr: np.ndarray,
    subject_box: tuple[float, float, float, float] | None = None,
) -> dict[str, Any]:
    """Track peripheral features and estimate a robust global transform."""
    h, w = prev_bgr.shape[:2]
    factor = 360 / max(h, w)
    size = (max(2, round(w * factor)), max(2, round(h * factor)))
    first, second = (
        cv2.cvtColor(cv2.resize(frame, size, interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
        for frame in (prev_bgr, curr_bgr)
    )
    w, h = size
    mask = np.full(first.shape, 255, dtype=np.uint8)
    x1, y1, x2, y2 = subject_box or (0.26, 0.17, 0.74, 0.86)
    mask[max(0, round((y1 - .05) * h)):min(h, round((y2 + .05) * h)),
         max(0, round((x1 - .05) * w)):min(w, round((x2 + .05) * w))] = 0
    unknown = {"motion_type": "unknown", "confidence": 0.0, "intensity": 0.0}
    points = cv2.goodFeaturesToTrack(first, 140, 0.012, 5, mask=mask)
    if points is None:
        return unknown
    tracked, valid, _ = cv2.calcOpticalFlowPyrLK(first, second, points, None)
    if tracked is None:
        return unknown
    returned, back_valid, _ = cv2.calcOpticalFlowPyrLK(second, first, tracked, None)
    if returned is None:
        return unknown
    keep = valid.ravel().astype(bool) & back_valid.ravel().astype(bool)
    keep &= np.linalg.norm((returned - points).reshape(-1, 2), axis=1) < 1.4
    source, target = points[keep].reshape(-1, 2), tracked[keep].reshape(-1, 2)
    if len(source) < 9:
        return unknown
    matrix, inliers = cv2.estimateAffinePartial2D(source, target, method=cv2.RANSAC, ransacReprojThreshold=1.4)
    if matrix is None:
        return unknown
    supports = source[inliers.ravel().astype(bool)]
    if len(supports) < 8 or max(np.ptp(supports[:, 0]) / w, np.ptp(supports[:, 1]) / h) < .32:
        return unknown
    shift_x, shift_y = matrix @ np.array([w / 2, h / 2, 1]) - [w / 2, h / 2]
    radial = (math.hypot(matrix[0, 0], matrix[1, 0]) - 1) * max(w, h) / 3
    angle = math.degrees(math.atan2(matrix[1, 0], matrix[0, 0]))
    displacement = math.hypot(shift_x, shift_y)
    if displacement < .65 and abs(radial) < .55 and abs(angle) < .35:
        label = "static"
    elif abs(radial) >= max(.65, displacement * .72):
        label = "push_in" if radial > 0 else "pull_out"
    elif abs(shift_x) > max(.7, abs(shift_y) * 1.4):
        label = "pan_right" if shift_x < 0 else "pan_left"
    elif abs(shift_y) > max(.7, abs(shift_x) * 1.4):
        label = "tilt_down" if shift_y < 0 else "tilt_up"
    else:
        label = "mixed"
    return {
        "motion_type": label, "confidence": round(len(supports) / len(source), 2),
        "intensity": round(min(1., max(displacement, abs(radial), abs(angle)) / 18), 3),
        "bg_dx": round(float(shift_x), 2), "bg_dy": round(float(shift_y), 2),
        "radial_div": round(radial, 2),
    }


def _summarize_motion(samples: list[dict[str, Any]], pose_samples: list[dict[str, Any]]) -> dict[str, Any]:
    from collections import Counter

    reliable = [sample for sample in samples if sample["confidence"] >= .6]
    if not reliable:
        return {"motion_type": "unknown", "confidence": 0., "intensity": 0.}
    counts = Counter(sample["motion_type"] for sample in reliable)
    label, count = counts.most_common(1)[0]
    opposed = (
        {"pan_left", "pan_right"}, {"tilt_up", "tilt_down"}, {"push_in", "pull_out"},
    )
    axes = set(counts) - {"static", "mixed"}
    if any(pair <= axes for pair in opposed):
        # A reversing image shift is only a shake candidate, not camera metadata.
        label = "handheld" if len(reliable) >= 3 and max(s["intensity"] for s in reliable) < .40 else "mixed"
    elif len(axes) > 1 or (label == "static" and axes):
        label = "mixed"
    elif label in {"pan_left", "pan_right"} and len(pose_samples) >= 3:
        centers = [sample.get("subject_center_x") for sample in pose_samples]
        if all(center is not None for center in centers) and max(centers) - min(centers) < .035:
            label = "tracking"
    confidence = round(sum(s["confidence"] for s in reliable) / len(samples) * (count / len(reliable)), 2)
    return {
        "motion_type": label,
        "minimax_camera": MINIMAX_CAMERA.get(label) if confidence >= .6 else None,
        "confidence": confidence,
        "intensity": round(max(s["intensity"] for s in reliable), 3),
        "samples_reliable": len(reliable),
        "sample_motion": [s["motion_type"] for s in samples],
    }


def _aspect_ratio(width: int, height: int) -> str:
    divisor = math.gcd(width, height) or 1
    return f"{width // divisor}:{height // divisor}"


class _LocalCVDetectors:
    """Lazy wrapper around local YuNet and MediaPipe Pose weights (zero downloads)."""

    def __init__(self, models_dir: Path | None):
        self.models_dir = models_dir
        self._yunet_path: Path | None = None
        self._pose_landmarker = None
        self._pose_attempted = False
        self._haar = None
        self.active_detectors: list[str] = []

        if models_dir and models_dir.is_dir():
            yunet_src = models_dir / "face_detection_yunet_2023mar.onnx"
            if yunet_src.is_file():
                ascii_dst = Path(tempfile.gettempdir()) / "vrev_face_detection_yunet_2023mar.onnx"
                if not ascii_dst.exists() or ascii_dst.stat().st_size != yunet_src.stat().st_size:
                    shutil.copy2(yunet_src, ascii_dst)
                self._yunet_path = ascii_dst
                self.active_detectors.append("yunet_onnx")

    def _get_pose(self):
        if self._pose_attempted:
            return self._pose_landmarker
        self._pose_attempted = True
        if not self.models_dir:
            return None
        pose_file = self.models_dir / "pose_landmarker_lite.task"
        if not pose_file.is_file():
            return None
        try:
            from mediapipe.tasks import python as mp_python
            from mediapipe.tasks.python import vision as mp_vision

            opts = mp_vision.PoseLandmarkerOptions(
                base_options=mp_python.BaseOptions(model_asset_buffer=pose_file.read_bytes()),
                running_mode=mp_vision.RunningMode.IMAGE,
                num_poses=2,
            )
            self._pose_landmarker = mp_vision.PoseLandmarker.create_from_options(opts)
            self.active_detectors.append("mediapipe_pose_lite")
        except Exception:
            self._pose_landmarker = None
        return self._pose_landmarker

    def _get_haar(self):
        if self._haar is not None:
            return self._haar
        xml_src = Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"
        xml_ascii = Path(tempfile.gettempdir()) / "vrev_haarcascade_frontalface_default.xml"
        if xml_src.is_file() and not xml_ascii.exists():
            shutil.copy2(xml_src, xml_ascii)
        if xml_ascii.is_file():
            self._haar = cv2.CascadeClassifier(str(xml_ascii))
        return self._haar

    def detect_faces(self, frame_bgr: np.ndarray) -> list[dict[str, Any]]:
        h, w = frame_bgr.shape[:2]
        scale = 1.0
        work = frame_bgr
        if max(h, w) > 960:
            scale = 960.0 / max(h, w)
            work = cv2.resize(frame_bgr, (int(w * scale), int(h * scale)))
        wh, ww = work.shape[:2]

        if self._yunet_path and hasattr(cv2, "FaceDetectorYN"):
            try:
                det = cv2.FaceDetectorYN.create(str(self._yunet_path), "", (ww, wh), 0.72, 0.3, 10)
                _, faces = det.detect(work)
                if faces is not None and len(faces) > 0:
                    out = []
                    for f in faces:
                        x, y, bw, bh = [float(v) / scale for v in f[:4]]
                        out.append({
                            "bbox_norm": [round(x / w, 3), round(y / h, 3), round(bw / w, 3), round(bh / h, 3)],
                            "score": round(float(f[14]), 3),
                        })
                    out.sort(key=lambda r: r["bbox_norm"][2] * r["bbox_norm"][3], reverse=True)
                    return out
                return []
            except Exception:
                pass

        haar = self._get_haar()
        if haar is None:
            return []
        gray = cv2.cvtColor(work, cv2.COLOR_BGR2GRAY)
        min_dim = max(48, int(min(wh, ww) * 0.08))
        rects = haar.detectMultiScale(gray, scaleFactor=1.15, minNeighbors=5, minSize=(min_dim, min_dim))
        out = []
        for (x, y, bw, bh) in rects:
            out.append({
                "bbox_norm": [round(x / ww, 3), round(y / wh, 3), round(bw / ww, 3), round(bh / wh, 3)],
                "score": 0.75,
            })
        return out

    def analyze_pose_geometry(
        self, frame_bgr: np.ndarray, faces: list[dict[str, Any]]
    ) -> tuple[dict[str, Any], dict[str, tuple[float, float, float, float]]]:
        """Return shot scale, facing angle, framing position, headroom, posture cues, and crop boxes."""
        pose = self._get_pose()
        boxes: dict[str, tuple[float, float, float, float]] = {}

        if pose is not None:
            try:
                import mediapipe as mp

                rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
                mp_img = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
                res = pose.detect(mp_img)
                if res.pose_landmarks:
                    if faces:
                        fx, fy, fw, fh = faces[0]["bbox_norm"]
                        lm = min(
                            res.pose_landmarks,
                            key=lambda points: math.hypot(points[0].x - fx - fw / 2, points[0].y - fy - fh / 2),
                        )
                    else:
                        lm = res.pose_landmarks[0]
                    vis = lambda idx: lm[idx].visibility > 0.45 and 0 <= lm[idx].y <= 1 and 0 <= lm[idx].x <= 1
                    has_feet = any(vis(idx) and 0.02 <= lm[idx].y <= 0.98 for idx in (29, 30, 31, 32))
                    has_knees = vis(25) or vis(26)
                    has_hips = vis(23) or vis(24)
                    has_shoulders = vis(11) or vis(12)

                    pts = [p for p in lm if p.visibility > 0.45]
                    xs = [p.x for p in pts]
                    ys = [p.y for p in pts]
                    min_x, max_x = (min(xs), max(xs)) if xs else (0.2, 0.8)
                    min_y, max_y = (min(ys), max(ys)) if ys else (0.1, 0.9)
                    span_y = max(0.0, min(1.0, max_y - min_y))
                    center_x = (min_x + max_x) / 2.0

                    if has_feet:
                        scale = "full_body"
                    elif has_knees:
                        scale = "three_quarter"
                    elif has_hips:
                        scale = "waist_up"
                    elif has_shoulders:
                        scale = "chest_up"
                    else:
                        scale = "close_up"

                    # Facing orientation from nose & shoulders
                    facing = "front"
                    if vis(11) and vis(12):
                        sh_span = abs(lm[11].x - lm[12].x)
                        sh_mid_x = (lm[11].x + lm[12].x) / 2.0
                        if sh_span < 0.08:
                            facing = "side_profile"
                        elif vis(0):
                            nose_off = (lm[0].x - sh_mid_x) / max(sh_span, 0.05)
                            if nose_off > 0.35:
                                facing = "three_quarter_right"
                            elif nose_off < -0.35:
                                facing = "three_quarter_left"
                            else:
                                facing = "front"
                        elif not faces:
                            facing = "back_or_turned"

                    # Horizontal framing placement
                    if center_x < 0.38:
                        placement = "left_third"
                    elif center_x > 0.62:
                        placement = "right_third"
                    else:
                        placement = "centered"

                    # Posture / limb cues
                    cues: list[str] = []
                    if vis(15) and vis(11) and lm[15].y < lm[11].y - 0.05:
                        cues.append("left_arm_raised")
                    if vis(16) and vis(12) and lm[16].y < lm[12].y - 0.05:
                        cues.append("right_arm_raised")
                    for side, elbow, wrist in (("left", 13, 15), ("right", 14, 16)):
                        if vis(wrist) and vis(elbow) and lm[elbow].y - lm[wrist].y >= .045:
                            cues.append(f"{side}_forearm_lifted")
                    if vis(0) and ((vis(15) and math.hypot(lm[15].x - lm[0].x, lm[15].y - lm[0].y) < 0.16) or
                                   (vis(16) and math.hypot(lm[16].x - lm[0].x, lm[16].y - lm[0].y) < 0.16)):
                        cues.append("hand_near_face")

                    # Compute precise crop boxes for detail_sheet.jpg
                    boxes["subject_box"] = (max(0.0, min_x - 0.05), max(0.0, min_y - 0.05), min(1.0, max_x + 0.05), min(1.0, max_y + 0.05))
                    if vis(0):
                        boxes["head_box"] = (max(0.0, lm[0].x - 0.20), max(0.0, lm[0].y - 0.16), min(1.0, lm[0].x + 0.20), min(1.0, lm[0].y + 0.22))
                    if has_shoulders:
                        s_top = min(lm[11].y, lm[12].y) - 0.04
                        s_hip = max(lm[23].y, lm[24].y) if has_hips else min(1.0, s_top + 0.36)
                        s_left = min(lm[11].x, lm[12].x) - 0.14
                        s_right = max(lm[11].x, lm[12].x) + 0.14
                        boxes["upper_box"] = (max(0.0, s_left), max(0.0, s_top), min(1.0, s_right), min(1.0, s_hip + 0.06))
                        boxes["outfit_box"] = (max(0.0, s_left), max(0.0, s_top), min(1.0, s_right), min(1.0, s_hip + 0.18))
                    if has_hips and (has_knees or has_feet):
                        l_top = min(lm[23].y, lm[24].y) - 0.03
                        l_bot = min(1.0, max_y + 0.04)
                        l_left = min(lm[23].x, lm[24].x) - 0.18
                        l_right = max(lm[23].x, lm[24].x) + 0.18
                        boxes["lower_box"] = (max(0.0, l_left), max(0.0, l_top), min(1.0, l_right), l_bot)

                    return (
                        {
                            "shot_scale": scale,
                            "pose_detected": True,
                            "facing_direction": facing,
                            "framing_placement": placement,
                            "headroom_ratio": round(max(0.0, min(1.0, min_y)), 3),
                            "subject_height_ratio": round(span_y, 3),
                            "posture_cues": cues,
                            "subject_center_x": round((lm[11].x + lm[12].x) / 2, 3) if vis(11) and vis(12) else None,
                            "shoulder_span": round(abs(lm[11].x - lm[12].x), 3) if vis(11) and vis(12) else None,
                            "motion_points": {i: (lm[i].x, lm[i].y) for i in (0, 11, 12, 13, 14, 15, 16, 23, 24, 25, 26, 29, 30) if vis(i)},
                            "people_detected": max(len(res.pose_landmarks), len(faces)),
                        },
                        boxes,
                    )
            except Exception:
                pass

        if faces:
            fx, fy, fw, fh = faces[0]["bbox_norm"]
            max_fh = max(f["bbox_norm"][3] for f in faces)
            scale = "close_up" if max_fh >= 0.30 else ("chest_up" if max_fh >= 0.16 else ("waist_up" if max_fh >= 0.10 else "full_body"))
            cx = fx + fw / 2.0
            placement = "left_third" if cx < 0.38 else ("right_third" if cx > 0.62 else "centered")
            return (
                {
                    "shot_scale": scale,
                    "pose_detected": False,
                    "facing_direction": "front",
                    "framing_placement": placement,
                    "headroom_ratio": round(max(0.0, fy), 3),
                    "subject_height_ratio": None,
                    "posture_cues": [],
                    "people_detected": len(faces),
                },
                boxes,
            )

        return (
            {
                "shot_scale": "scene_or_object",
                "pose_detected": False,
                "facing_direction": "none",
                "framing_placement": "centered",
                "headroom_ratio": None,
                "subject_height_ratio": None,
                "posture_cues": [],
                "people_detected": 0,
            },
            boxes,
        )

    def close(self):
        if self._pose_landmarker is not None:
            try:
                self._pose_landmarker.close()
            except Exception:
                pass
            self._pose_landmarker = None


def _second_timeline(
    cap: cv2.VideoCapture, detectors: _LocalCVDetectors, fps: float, boundaries: list[int],
) -> tuple[list[dict[str, Any]], list[tuple[float, np.ndarray]]]:
    """Sample each beat inside its original shot, keeping measurements in image coordinates."""
    timeline = []
    face_samples: list[tuple[float, np.ndarray]] = []
    cached: dict[int, tuple] = {}

    def load(index: int) -> tuple | None:
        if index not in cached:
            cap.set(cv2.CAP_PROP_POS_FRAMES, index)
            ok, frame = cap.read()
            if not ok or frame is None:
                return None
            faces = detectors.detect_faces(frame)
            pose, boxes = detectors.analyze_pose_geometry(frame, faces)
            gray = cv2.cvtColor(cv2.resize(frame, (96, 96), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
            cached[index] = (frame, pose, boxes, faces, gray)
        return cached[index]

    step = max(1, round(fps if boundaries[-1] / fps <= 15 else 2 * fps))
    face_stride = max(1, math.ceil(boundaries[-1] / step / 14))
    for start, stop in zip(boundaries, boundaries[1:]):
        for left in range(start, stop, step):
            right = min(left + step, stop)
            indices = sorted({left, (left + right - 1) // 2, right if right < stop else right - 1})
            samples = [(i, value) for i in indices if (value := load(i)) is not None]
            camera = {"motion_type": "unknown", "confidence": 0.0, "intensity": 0.0}
            position, scale, magnitude = "unknown", "unknown", "unknown"
            scene = {"background_luma_delta": None, "background_change": None}
            if samples:
                idx, (frame, pose, boxes, faces, _) = samples[0]
                position = pose["framing_placement"] if pose["people_detected"] else "unknown"
                scale = pose["shot_scale"] if pose["people_detected"] else "unknown"
                if len(timeline) % face_stride == 0 or right == boundaries[-1]:
                    chosen = samples[:2] if boundaries[-1] / fps <= 8 else samples[:1]
                    if right == boundaries[-1]:
                        chosen.append(samples[-1])
                    for frame_index, (fbgr, _, fboxes, ffaces, _) in chosen:
                        if not ffaces and "head_box" not in fboxes:
                            continue
                        if face_samples and face_samples[-1][0] == round(frame_index / fps, 2):
                            continue
                        if ffaces:
                            x, y, w, h = ffaces[0]["bbox_norm"]
                            face_box = (x - w * .25, y - h * .16, x + w * 1.25, y + h * 1.21)
                        else:
                            face_box = fboxes["head_box"]
                        ih, iw = fbgr.shape[:2]
                        x1, y1, x2, y2 = face_box
                        crop = fbgr[max(0, round(y1 * ih)):min(ih, round(y2 * ih)),
                                    max(0, round(x1 * iw)):min(iw, round(x2 * iw))]
                        if crop.size:
                            face_samples.append((round(frame_index / fps, 2), crop.copy()))
            if len(samples) >= 2:
                flows = []
                background = np.ones((96, 96), dtype=bool)
                for _, (_, _, boxes, _, _) in samples:
                    if box := boxes.get("subject_box"):
                        x1, y1, x2, y2 = [max(0, min(96, round(x * 96))) for x in box]
                        background[y1:y2, x1:x2] = False
                for (i, (frame, _, boxes, _, _)), (j, (other, *rest)) in zip(samples, samples[1:]):
                    flow = _estimate_camera_motion(frame, other, boxes.get("subject_box"))
                    if flow["confidence"] >= .6:
                        flow["speed"] = math.hypot(flow["bg_dx"], flow["bg_dy"]) * fps / (j - i)
                    flows.append(flow)
                poses = [sample[1][1] for sample in samples]
                motion = _summarize_motion(flows, poses)
                camera = {key: motion[key] for key in ("motion_type", "confidence", "intensity")}
                speeds = [flow["speed"] for flow in flows if "speed" in flow]
                if speeds:
                    camera["image_px_per_sec_360"] = round(float(np.median(speeds)), 1)
                first, last = poses[0], poses[-1]
                end_scale = last["shot_scale"] if last["people_detected"] else "unknown"
                if scale != end_scale:
                    scale += "->" + end_scale
                x0, x1 = first.get("subject_center_x"), last.get("subject_center_x")
                if x0 is not None and x1 is not None:
                    dx = x1 - x0
                    depth = (last.get("shoulder_span") or 0) - (first.get("shoulder_span") or 0)
                    shift = "left" if dx < -.035 else "right" if dx > .035 else "steady"
                    if camera["motion_type"] == "static" and abs(depth) > .042 and first["facing_direction"] == last["facing_direction"]:
                        shift += "+approach_hint" if depth > 0 else "+recede_hint"
                    if first["facing_direction"] != last["facing_direction"]:
                        shift += "+turn_hint"
                    position = f"{position}:{shift} ({x0:.2f}->{x1:.2f})"
                shifts = [
                    math.dist(a, b)
                    for pose0, pose1 in zip(poses, poses[1:])
                    for name, a in pose0.get("motion_points", {}).items()
                    if (b := pose1.get("motion_points", {}).get(name)) is not None
                ]
                if shifts:
                    peak = max(shifts)
                    magnitude = "large" if peak >= .17 else "medium" if peak >= .075 else "slight" if peak >= .018 else "still"
                if background.sum() >= 300 and any(sample[1][2].get("subject_box") for sample in samples):
                    change = samples[-1][1][-1].astype(np.float32) - samples[0][1][-1]
                    scene = {"background_luma_delta": round(float(np.median(change[background])), 1),
                             "background_change": round(float(np.mean(np.abs(change[background]))), 1)}
            timeline.append({
                "t_range": f"{left / fps:.2f}-{right / fps:.2f}s",
                "shot_scale": scale, "camera_motion": camera,
                "subject_position_and_shift": position, "motion_intensity": magnitude,
                "lighting_or_scene_shift": scene,
            })
            cached = {i: data for i, data in cached.items() if i >= right}
    if len(face_samples) > 14:
        face_samples = [face_samples[i] for i in np.linspace(0, len(face_samples)-1, 14, dtype=int)]
    return timeline, face_samples


def _run_dir_for(media_path: Path, work_dir: Path) -> Path:
    st = media_path.stat()
    key = hashlib.sha1(f"{media_path.resolve()}|{st.st_size}|{st.st_mtime_ns}".encode("utf-8")).hexdigest()[:12]
    out = work_dir / f"{media_path.stem[:32]}_{key}"
    out.mkdir(parents=True, exist_ok=True)
    return out


def analyze_media(
    media_path: str | Path,
    work_dir: str | Path,
    models_dir: str | Path | None = None,
    max_shots: int = 8,
    max_hero_frames: int = 2,
    compact: bool = False,
) -> dict[str, Any]:
    """Extract deterministic physical, pose, lighting/DoF, ONNX domain, and multi-scale visual crops."""
    from .contact_sheet import build_contact_sheet

    started = time.monotonic()
    path = Path(media_path)
    if not path.is_file():
        raise FileNotFoundError(f"媒体文件不存在: {path}")

    wdir = _run_dir_for(path, Path(work_dir))
    mdir = Path(models_dir) if models_dir else None
    detectors = _LocalCVDetectors(mdir)
    embedded_meta = extract_embedded_metadata(path)

    try:
        if is_image_path(path):
            frame = _load_image_bgr(path)
            h, w = frame.shape[:2]
            faces = detectors.detect_faces(frame)
            pose_info, pose_boxes = detectors.analyze_pose_geometry(frame, faces)
            color_info = _color_and_lighting_stats(frame, palette_needed=not compact)
            subj_box = pose_boxes.get("subject_box")
            dof_box = (subj_box[0], subj_box[1], subj_box[2] - subj_box[0], subj_box[3] - subj_box[1]) if subj_box else None
            lighting_dof = estimate_lighting_and_dof(frame, dof_box)
            domain_info = {} if compact else detect_source_domain_onnx(frame, mdir)
            sharp = round(_laplacian_sharpness(frame), 1)

            norm_path = wdir / "image_normalized.jpg"
            sw, sh = _save_bgr_jpeg(frame, norm_path, max_side=1536, quality=90)
            detail_path = build_detail_zoom_sheet(frame, faces, pose_boxes, wdir / "detail_sheet.jpg")
            region_forensics = analyze_region_forensics(frame, faces, pose_boxes)

            return {
                "media_type": "image",
                "source_path": str(path.resolve()),
                "work_dir": str(wdir.resolve()),
                "width": w,
                "height": h,
                "aspect_ratio": _aspect_ratio(w, h),
                "orientation": "vertical" if h > w else ("horizontal" if w > h else "square"),
                "sharpness": sharp,
                "faces": faces,
                **pose_info,
                "lighting_color": {**color_info, **lighting_dof},
                "region_forensics": region_forensics,
                "source_domain": domain_info,
                "embedded_metadata": embedded_meta,
                "detectors_used": detectors.active_detectors + domain_info.get("models_used", []),
                "contact_sheet_path": None,
                "detail_sheet_path": str(detail_path.resolve()) if detail_path else None,
                "hero_frame_paths": [str(norm_path.resolve())],
                "all_keyframe_paths": [str(norm_path.resolve())],
                "normalized_size": [sw, sh],
                "elapsed_sec": round(time.monotonic() - started, 2),
            }

        if not is_video_path(path):
            raise ValueError(f"不支持的媒体格式: {path.suffix}")

        cap = cv2.VideoCapture(str(path))
        if not cap.isOpened():
            raise RuntimeError(f"OpenCV 无法解码视频文件: {path}")

        try:
            fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
            total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
            height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
            duration = round(total_frames / fps, 2) if fps > 0 and total_frames > 0 else 0.0

            target_probes = max(12, min(120, int(max(duration, 1.0) * 2.0)))
            step = max(1, total_frames // target_probes) if total_frames > 0 else 1

            probes: list[dict[str, Any]] = []
            prev_hist = None
            previous_small = None
            cut_indices: list[int] = [0]

            idx = 0
            decoder_pos = 0
            sequential_scan = 0 < total_frames <= 600 and duration <= 20
            while idx < max(total_frames, 1):
                if sequential_scan:
                    for _ in range(decoder_pos, idx):
                        if not cap.grab():
                            break
                else:
                    cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
                ok, frame = cap.read()
                if not ok or frame is None:
                    break
                decoder_pos = idx + 1
                hist = _hsv_hist(frame)
                small = cv2.resize(frame, (96, 64), interpolation=cv2.INTER_AREA)
                sharp = _laplacian_sharpness(frame)
                if prev_hist is not None:
                    corr = float(cv2.compareHist(prev_hist, hist, cv2.HISTCMP_CORREL))
                    change = float(cv2.absdiff(previous_small, small).mean())
                    if corr < .65 or change > 34:
                        cut = _locate_cut(cap, probes[-1]["frame_idx"], idx)
                        if sequential_scan:
                            cap.set(cv2.CAP_PROP_POS_FRAMES, decoder_pos)
                        if cut is not None and cut > cut_indices[-1]:
                            cut_indices.append(cut)
                probes.append({"frame_idx": idx, "time_sec": round(idx / fps, 2), "sharpness": sharp})
                prev_hist = hist
                previous_small = small
                if idx >= total_frames - 1:
                    break
                idx = min(idx + step, total_frames - 1)

            if not probes:
                raise RuntimeError("未能从视频中读取到有效帧")

            max_shots = max(1, min(12, int(max_shots)))
            span = max(total_frames, probes[-1]["frame_idx"] + 1)
            boundaries = cut_indices + [span]
            raw_shots = [(i + 1, start, stop - 1) for i, (start, stop) in enumerate(zip(boundaries, boundaries[1:]))]
            shot_count = len(raw_shots)
            shot_mode = "detected_cuts" if shot_count > 1 else "continuous"
            if shot_count > max_shots:
                picks = np.linspace(0, shot_count - 1, max_shots, dtype=int).tolist()
                raw_shots = [raw_shots[i] for i in picks]

            shots_out: list[dict[str, Any]] = []
            sheet_entries: list[dict[str, Any]] = []
            sheet_times: list[float] = []
            all_kf_paths: list[str] = []
            kf_bgrs: list[np.ndarray] = []
            hero_faces: list[dict[str, Any]] = []
            hero_pose_boxes: dict[str, tuple[float, float, float, float]] = {}
            comparison_frames: list[np.ndarray] = []

            for s_idx, f_start, f_end in raw_shots:
                seg_probes = [p for p in probes if f_start <= p["frame_idx"] <= f_end]
                kf_idx = max(seg_probes, key=lambda p: p["sharpness"])["frame_idx"] if seg_probes else (f_start + f_end) // 2
                indices = sorted({f_start, (f_start + f_end) // 2, f_end})
                if shot_count == 1 and duration <= 15:
                    selected = sorted({f_start, f_end, *(min(f_end, round(t * fps)) for t in range(1, math.ceil(duration)))})
                elif len(raw_shots) == 1:
                    selected = indices
                elif len(raw_shots) <= 3:
                    selected = [f_start, f_end]
                else:
                    selected = [kf_idx]
                frames: dict[int, np.ndarray] = {}
                for frame_idx in sorted({kf_idx, *indices, *selected}):
                    cap.set(cv2.CAP_PROP_POS_FRAMES, frame_idx)
                    read_ok, decoded = cap.read()
                    if read_ok and decoded is not None:
                        frames[frame_idx] = decoded
                if not frames:
                    continue
                if kf_idx not in frames:
                    kf_idx = next(iter(frames))
                kf_bgr = frames[kf_idx]
                if not compact and shot_count == 1:
                    comparison_frames = [frames[idx] for idx in indices if idx in frames]
                faces = detectors.detect_faces(kf_bgr)
                pose_info, pose_boxes = detectors.analyze_pose_geometry(kf_bgr, faces)
                pose_samples = []
                for frame_idx in indices:
                    if frame_idx not in frames:
                        continue
                    if frame_idx == kf_idx:
                        pose = pose_info
                    else:
                        pose, _ = detectors.analyze_pose_geometry(frames[frame_idx], [])
                    pose_samples.append({
                        "t": round(frame_idx / fps, 2), "scale": pose["shot_scale"] if pose["pose_detected"] else "unknown",
                        "head_direction": pose["facing_direction"] if pose["pose_detected"] else "unknown",
                        "limbs": pose["posture_cues"], "subject_center_x": pose.get("subject_center_x"),
                    })
                # A pair sampled near each beat keeps displacement in Lucas-Kanade range.
                flow_samples = []
                last_flow_pair = None
                for frame_idx in indices:
                    near = max(1, round(fps * .16))
                    first, second = max(f_start, frame_idx - near), min(f_end, frame_idx + near)
                    if first >= second or (first, second) == last_flow_pair:
                        continue
                    last_flow_pair = first, second
                    pair = []
                    for idx in (first, second):
                        if idx in frames:
                            pair.append(frames[idx])
                        else:
                            cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
                            read_ok, decoded = cap.read()
                            if read_ok and decoded is not None:
                                pair.append(decoded)
                    if len(pair) == 2:
                        flow_samples.append(_estimate_camera_motion(*pair, pose_boxes.get("subject_box")))
                motion_info = _summarize_motion(flow_samples, pose_samples)
                color_info = _color_and_lighting_stats(kf_bgr, palette_needed=not compact)
                subj_box = pose_boxes.get("subject_box")
                dof_box = (subj_box[0], subj_box[1], subj_box[2] - subj_box[0], subj_box[3] - subj_box[1]) if subj_box else None
                lighting_dof = estimate_lighting_and_dof(kf_bgr, dof_box)

                kf_path = wdir / f"shot_{s_idx:02d}_f{kf_idx:05d}.jpg"
                _save_bgr_jpeg(kf_bgr, kf_path, max_side=1280, quality=88)
                all_kf_paths.append(str(kf_path.resolve()))
                kf_bgrs.append(kf_bgr)

                if s_idx == 1:
                    hero_faces = faces
                    hero_pose_boxes = pose_boxes

                t_start = round(f_start / fps, 2)
                t_end = round((f_end + 1) / fps, 2)
                t_kf = round(kf_idx / fps, 2)

                shots_out.append({
                    "shot_index": s_idx,
                    "start_sec": t_start,
                    "end_sec": t_end,
                    "keyframe_sec": t_kf,
                    "keyframe_idx": kf_idx,
                    "keyframe_path": str(kf_path.resolve()),
                    "sharpness": round(_laplacian_sharpness(kf_bgr), 1),
                    "camera_motion": motion_info,
                    "action_samples": pose_samples,
                    "faces_count": len(faces),
                    "face_visible": len(faces) > 0,
                    **pose_info,
                    "lighting_color": {**color_info, **lighting_dof},
                })
                for frame_idx in dict.fromkeys(selected):
                    if frame_idx not in frames:
                        continue
                    path_out = kf_path
                    if frame_idx != kf_idx:
                        path_out = wdir / f"shot_{s_idx:02d}_f{frame_idx:05d}.jpg"
                        _save_bgr_jpeg(frames[frame_idx], path_out, max_side=1280, quality=88)
                    time_sec = round(frame_idx / fps, 2)
                    sheet_times.append(time_sec)
                    sheet_entries.append({
                        "path": path_out,
                        "label": f"S{s_idx} {time_sec:g}s | {pose_info['shot_scale']} | {motion_info['motion_type']}",
                    })

            contact_sheet_path = wdir / "contact_sheet.jpg"
            build_contact_sheet(sheet_entries, contact_sheet_path)

            timeline, face_samples = _second_timeline(cap, detectors, fps, boundaries)

            # High-res detail zoom sheet (Face+Hair | Outfit | Peak Motion)
            peak_bgr = None
            if len(shots_out) >= 2:
                peak_i = max(range(len(shots_out)), key=lambda i: shots_out[i]["camera_motion"]["intensity"])
                peak_bgr = kf_bgrs[peak_i]
            detail_path = (
                build_detail_zoom_sheet(kf_bgrs[0], hero_faces, hero_pose_boxes, wdir / "detail_sheet.jpg", peak_motion_bgr=peak_bgr, face_samples=face_samples)
                if kf_bgrs else None
            )

            # ONNX domain, region forensics (Hair / Upper / Lower / Background), & cross-shot face consistency
            domain_info = detect_source_domain_onnx(kf_bgrs[0], mdir) if kf_bgrs else {"available": False, "domain_hint": "unknown"}
            region_forensics = analyze_region_forensics(kf_bgrs[0], hero_faces, hero_pose_boxes) if kf_bgrs else {}
            face_consistency = (
                compute_cross_shot_face_consistency(comparison_frames or kf_bgrs, mdir)
                if not compact else {"available": False}
            )

            # Hero frames (Shot 1 + Peak Motion / End)
            hero_paths: list[str] = []
            if shots_out:
                chosen = [0]
                if len(shots_out) >= 2:
                    peak_i = max(range(1, len(shots_out)), key=lambda i: shots_out[i]["camera_motion"]["intensity"])
                    if peak_i not in chosen:
                        chosen.append(peak_i)
                if len(shots_out) >= 3 and (len(shots_out) - 1) not in chosen:
                    chosen.append(len(shots_out) - 1)
                for i in chosen[: max(1, int(max_hero_frames))]:
                    hero_paths.append(shots_out[i]["keyframe_path"])

            return {
                "media_type": "video",
                "source_path": str(path.resolve()),
                "work_dir": str(wdir.resolve()),
                "width": width,
                "height": height,
                "aspect_ratio": _aspect_ratio(width, height),
                "orientation": "vertical" if height > width else ("horizontal" if width > height else "square"),
                "fps": round(fps, 2),
                "total_frames": total_frames,
                "duration_sec": duration,
                "shot_mode": shot_mode,
                "shot_count": shot_count,
                "sampled_shot_count": len(shots_out),
                "cut_sample_interval_sec": round(step / fps, 3),
                "source_domain": domain_info,
                "region_forensics": region_forensics,
                "face_consistency": face_consistency,
                "embedded_metadata": embedded_meta,
                "detectors_used": detectors.active_detectors + domain_info.get("models_used", []) + (["sface_onnx"] if face_consistency.get("available") else []),
                "shots": shots_out,
                "timeline_by_second": timeline,
                "contact_sheet_path": str(contact_sheet_path.resolve()),
                "contact_sheet_times_sec": sheet_times,
                "detail_sheet_path": str(detail_path.resolve()) if detail_path else None,
                "hero_frame_paths": hero_paths,
                "all_keyframe_paths": all_kf_paths,
                "elapsed_sec": round(time.monotonic() - started, 2),
            }
        finally:
            cap.release()
    finally:
        detectors.close()
