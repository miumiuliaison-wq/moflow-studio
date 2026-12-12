"""Resolution, image similarity and geometry gates before optional local semantics."""
from io import BytesIO
from pathlib import Path

import cv2
import httpx
import numpy as np
from PIL import Image

from .ecom_crawler import is_allowed_female_complete_title
from .framing_classifier import classify_bgr_frame, VIDEO_EXTS
from .local_vision_qc import frame_sharpness
from .outfit_qc import _get_face_cascade, compute_dhash, STRICT_OUTFIT_FIELDS, verify_outfit_frame

FRAMING_LABELS = {"full_body", "three_quarter", "half_body"}
VIDEO_SAMPLE_RATIOS = (.18, .35, .52, .70, .82)


def passes_semantics(evidence):
    missing = [field for field in STRICT_OUTFIT_FIELDS if evidence.get(field) is not True]
    return not missing, missing


def select_endpoint(config):
    if config.vision_mode == "fast_cpu":
        return None
    for endpoint in config.vlm_endpoints:
        try:
            with httpx.Client(base_url=endpoint.url, timeout=.75, trust_env=False) as client:
                path, key, field = ("/api/tags", "models", "name") if endpoint.provider == "ollama" else (
                    "/models", "data", "id")
                response = client.get(path)
                response.raise_for_status()
                models = [row.get(field) for row in response.json().get(key, []) if isinstance(row, dict)]
            preferred = endpoint.model or config.semantic_model
            if preferred in models:
                return endpoint, preferred
            if not endpoint.model and endpoint.provider == "openai" and models and models[0]:
                return endpoint, models[0]
        except (httpx.HTTPError, ValueError, AttributeError, TypeError):
            continue
    return None


def metadata_rejection(post):
    if str(getattr(post, "author_gender", "")).lower() in {"1", "male", "男"}:
        return "male_or_incomplete_metadata"
    if not is_allowed_female_complete_title(post.title):
        return "male_or_incomplete_metadata"
    return ""


def detect_collage(gray):
    # A long straight seam between panels survives downsampling and has
    # consistent polarity. Ignore borders and isolated foreground edges.
    sample = cv2.resize(gray, (160, 160), interpolation=cv2.INTER_AREA).astype(np.int16)
    def seams(axis):
        differences = np.diff(sample.T if axis == 1 else sample, axis=0)[23:136, 10:150]
        hits = np.flatnonzero(np.maximum((differences >= 22).mean(1), (differences <= -22).mean(1)) >= .86)
        return sum(i == 0 or pos - hits[i - 1] > 7 for i, pos in enumerate(hits))
    horizontal, vertical = seams(0), seams(1)
    return horizontal + vertical >= 2


def resized(frame, edge=1280):
    h, w = frame.shape[:2]
    if max(h, w) <= edge:
        return frame
    scale = edge / max(h, w)
    return cv2.resize(frame, (max(1, round(w * scale)), max(1, round(h * scale))), interpolation=cv2.INTER_AREA)


def count_faces(gray):
    top = gray[: max(1, round(gray.shape[0] * .55))]
    cascade = _get_face_cascade()
    if cascade.empty():
        raise ValueError("OpenCV 正脸模型不可用")
    return len(cascade.detectMultiScale(top, scaleFactor=1.12, minNeighbors=5, minSize=(20, 20)))


def near_duplicate(fingerprint, known, distance):
    return any((fingerprint ^ value).bit_count() <= distance for value in known)


def video_frames(path, config):
    capture = cv2.VideoCapture(str(path))
    try:
        count = int(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        fps = capture.get(cv2.CAP_PROP_FPS) or 0
        width, height = (int(capture.get(key) or 0) for key in (cv2.CAP_PROP_FRAME_WIDTH, cv2.CAP_PROP_FRAME_HEIGHT))
        if not capture.isOpened() or not 0 < count <= config.max_video_frames or not 1 <= fps <= 240:
            raise ValueError("video_decode_or_frame_limit")
        if min(width, height) < config.min_short_edge or width * height > 16_000_000:
            raise ValueError("video_resolution_limit")
        frames = []
        for index in dict.fromkeys(min(count - 1, int(count * ratio)) for ratio in VIDEO_SAMPLE_RATIOS):
            capture.set(cv2.CAP_PROP_POS_FRAMES, index)
            ok, frame = capture.read()
            if ok and frame is not None:
                frames.append((index, frame))
            elif config.video_mode == "keep_video":
                raise ValueError("video_frame_decode_failed")
        if not frames:
            raise ValueError("video_frame_decode_failed")
        return frames, count / fps
    finally:
        capture.release()


def image_frame(source, config):
    try:
        with Image.open(BytesIO(source) if isinstance(source, (bytes, bytearray)) else source) as image:
            width, height = image.size
            if min(width, height) < config.min_short_edge:
                raise ValueError("decode_or_low_resolution")
            if width * height > 36_000_000:
                raise ValueError("image_resolution_limit")
        raw = np.frombuffer(source, dtype=np.uint8) if isinstance(source, (bytes, bytearray)) else np.fromfile(source, dtype=np.uint8)
        decoded = cv2.imdecode(raw, cv2.IMREAD_COLOR)
        if decoded is not None:
            return decoded
    except (OSError, Image.DecompressionBombError, cv2.error):
        pass
    raise ValueError("image_decode_failed")


def audit_quality_media(source, post, config, *, endpoint=None, fingerprints=()):
    if reason := metadata_rejection(post):
        return {"passed": False, "reason": reason}
    is_video = isinstance(source, Path) and source.suffix.lower() in VIDEO_EXTS
    extract = is_video and config.video_mode == "best_frame"
    try:
        frames, duration = video_frames(source, config) if is_video else ([(0, image_frame(source, config))], 0)
    except ValueError as exc:
        return {"passed": False, "reason": str(exc)}
    require_face = config.require_unoccluded_face or extract
    prepared = []
    rejection = {"passed": False, "reason": "no_eligible_frame"}
    for position, original in frames:
        frame = resized(original)
        fingerprint = int(compute_dhash(frame), 16)
        if not is_video and near_duplicate(fingerprint, fingerprints, config.dhash_distance):
            return {"passed": False, "reason": "perceptual_duplicate", "vision_checked": False}
        small = resized(frame, 480)
        gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
        sharpness = round(frame_sharpness(frame), 2)
        reason = "blur" if sharpness < config.min_sharpness else "collage" if detect_collage(gray) else ""
        if not reason:
            try:
                faces = count_faces(gray)
            except (ValueError, cv2.error):
                return {"passed": False, "reason": "cpu_face_unavailable"}
            reason = "multi_person" if faces > 1 else "face_not_clear" if require_face and faces != 1 else ""
        if reason:
            rejection = {"passed": False, "reason": reason, "frame": position, "sharpness": sharpness}
            if not extract:
                return rejection
            continue
        prepared.append((sharpness, position, original, frame, fingerprint))
    if extract:
        prepared.sort(key=lambda item: (-item[0], item[1]))
    passed = []
    for sharpness, position, original, frame, fingerprint in prepared:
        try:
            framing = classify_bgr_frame(frame)
        except Exception as exc:
            return {"passed": False, "reason": "cpu_pose_unavailable", "detail": type(exc).__name__}
        points = framing.landmarks_summary
        span = max((value for key, value in points.items() if key.endswith("_y")), default=0) - points.get("head_y", 1)
        reason = ("multi_person" if framing.person_count > 1 else
                  framing.label if framing.person_count != 1 or framing.label not in FRAMING_LABELS else
                  "not_full_body" if extract and framing.label != "full_body" else
                  "face_not_clear" if require_face and points.get("face_visibility", 0) < .5 else
                  "subject_too_small" if span < config.min_subject_span else "")
        if reason:
            rejection = {"passed": False, "reason": reason, "frame": position}
            if not extract:
                return rejection
            continue
        if extract and near_duplicate(fingerprint, fingerprints, config.dhash_distance):
            rejection = {"passed": False, "reason": "perceptual_duplicate", "frame": position}
            continue
        passed.append((sharpness, position, original, frame, fingerprint, framing, span))
        if extract:
            break
    if not passed:
        return rejection

    best = max(passed, key=lambda item: (item[5].label == "full_body", item[0]))
    mode = "fast_cpu"
    style_tags = []
    if endpoint:
        destination, model_name = endpoint
        semantic_frames = passed if config.vision_mode == "strict_vlm" else [best]
        with httpx.Client(base_url=destination.url, timeout=60, trust_env=False) as client:
            for item in semantic_frames:
                evidence = verify_outfit_frame(item[3], model_name, client, destination.provider)
                accepted, failures = passes_semantics(evidence)
                if evidence and not accepted:
                    return {"passed": False, "reason": "semantic_rejected", "frame": item[1],
                            "semantic_fields": failures, "semantic_mode_used": config.vision_mode}
                if not evidence:
                    if config.vision_mode == "strict_vlm":
                        return {"passed": False, "reason": "semantic_unavailable", "semantic_mode_used": "strict_vlm"}
                    break
                mode = config.vision_mode
                tags = evidence.get("style_tags", [])
                if isinstance(tags, list):
                    style_tags.extend(tag.strip()[:40] for tag in tags[:12] if isinstance(tag, str) and tag.strip())
    elif config.vision_mode == "strict_vlm":
        return {"passed": False, "reason": "semantic_unavailable", "semantic_mode_used": "strict_vlm"}

    sharpness, position, original, _, fingerprint, framing, span = best
    height, width = original.shape[:2]
    result = {
        "passed": True, "width": width, "height": height, "duration": round(0 if extract else duration, 2),
        "sharpness": round(sharpness, 2), "subject_span": round(span, 3),
        "framing_label": framing.label, "framing_subtag": framing.subtag, "framing_confidence": framing.confidence,
        "style_tags": list(dict.fromkeys(style_tags)), "checked_frames": len(passed), "sampled_frames": len(frames),
        "semantic_mode_used": mode, "dhash": f"{fingerprint:016x}" if not is_video or extract else "",
    }
    if extract:
        ok, image = cv2.imencode(".jpg", original, [cv2.IMWRITE_JPEG_QUALITY, 95])
        if not ok:
            return {"passed": False, "reason": "video_frame_encode_failed"}
        result.update(frame_index=position, source_duration=round(duration, 2), frame_bytes=image.tobytes())
    return result
