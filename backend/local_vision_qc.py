"""Zero-Cost Local CPU Video Vision Auditor (Tier 1: OpenCV/MediaPipe <1s, Tier 2: Optional Ollama VLM)."""
from __future__ import annotations
import base64, json, time
from pathlib import Path
from typing import Any
import httpx


def _detect_faces_cv(frame_bgr, cascade) -> int:
    import cv2
    gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
    min_dim = max(60, int(min(frame_bgr.shape[:2]) * 0.09))
    faces = cascade.detectMultiScale(gray, scaleFactor=1.15, minNeighbors=6, minSize=(min_dim, min_dim))
    return len(faces)


def _detect_faces_mp(frame_bgr, mp_detector) -> int:
    import cv2
    rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
    res = mp_detector.process(rgb)
    return len(res.detections) if res and res.detections else 0


def _ollama_semantic_check(jpeg_bytes_list: list[bytes], model: str = "qwen2.5vl:3b", base_url: str = "http://127.0.0.1:11434") -> dict[str, Any]:
    """Optional Tier-2 local VLM check via Ollama (0 API cost). Gracefully skipped if Ollama is offline."""
    try:
        r = httpx.get(f"{base_url}/api/tags", timeout=2.0, trust_env=False)
        if r.status_code != 200:
            return {"used": False, "reason": "ollama_unavailable"}
        models = [m.get("name", "") for m in r.json().get("models", [])]
        chosen = next((m for m in models if m.startswith(model.split(":")[0])), None)
        if not chosen:
            return {"used": False, "reason": f"model_not_installed:{model}"}
        encoded = [base64.b64encode(b).decode("ascii") for b in jpeg_bytes_list[:3]]
        prompt = (
            "你是视频素材审核员。判断这几帧视频画面是否满足以下全部条件："
            "1) 单人年轻女性出镜；2) 正面或微侧清晰可见人脸，无贴纸/遮挡脸部特效；"
            "3) 风格为可爱或性感日常舞蹈/手势舞/穿搭展示。"
            "仅输出JSON：{\"pass\": true/false, \"style\": \"简短标签\", \"reason\": \"一句话理由\"}"
        )
        resp = httpx.post(
            f"{base_url}/api/generate",
            json={"model": chosen, "prompt": prompt, "images": encoded, "stream": False, "format": "json"},
            timeout=90.0,
            trust_env=False,
        )
        resp.raise_for_status()
        parsed = json.loads(resp.json().get("response", "{}"))
        return {"used": True, "model": chosen, **parsed}
    except Exception as e:
        return {"used": False, "reason": f"ollama_error:{type(e).__name__}"}


def frame_sharpness(frame_bgr) -> float:
    import cv2

    gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())


def audit_dance_video(
    video_path: Path | str,
    min_duration: float = 5.0,
    max_duration: float = 20.5,
    require_vertical: bool = True,
    use_ollama: bool = False,
    ollama_model: str = "qwen2.5vl:3b",
    subject_mode: str = "dance_strict",
    target_scene: str = "",
    vlm_base_url: str | None = None,
    min_vlm_quality: int = 6,
) -> dict[str, Any]:
    """Pure-CPU zero-cost visual QC for solo showcase/dance videos + optional local VLM scene filter."""
    import cv2

    started = time.monotonic()
    path = Path(video_path)
    if not path.is_file():
        return {"passed": False, "reasons": [f"文件不存在: {path}"]}

    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        return {"passed": False, "reasons": ["无法解码视频文件"]}

    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
        total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
        duration = round(total_frames / fps, 2) if fps > 0 and total_frames > 0 else 0.0

        reasons: list[str] = []
        if duration < min_duration or duration > max_duration:
            reasons.append(f"时长 {duration}s 不在 {min_duration}~{max_duration}s 范围内")
        if require_vertical and width > height:
            reasons.append(f"非竖屏视频 ({width}x{height})")
        if min(width, height) < 480:
            reasons.append(f"分辨率过低 ({width}x{height})")

        # Initialize detector (prefer MediaPipe FaceDetection if solutions API present, else OpenCV Haar Cascade)
        mp_detector = None
        detector_name = "opencv_haar"
        try:
            import mediapipe as mp
            if hasattr(mp, "solutions") and hasattr(mp.solutions, "face_detection"):
                mp_detector = mp.solutions.face_detection.FaceDetection(model_selection=1, min_detection_confidence=0.5)
                detector_name = "mediapipe_face"
        except Exception:
            mp_detector = None

        import shutil, tempfile
        xml_src = Path(cv2.data.haarcascades) / "haarcascade_frontalface_default.xml"
        xml_ascii = Path(tempfile.gettempdir()) / "moflow_haarcascade_frontalface_default.xml"
        if not xml_ascii.exists():
            shutil.copy2(xml_src, xml_ascii)
        cascade = cv2.CascadeClassifier(str(xml_ascii))

        # Sample 6 frames including near-first frame (index 2) to enforce RunningHub front-face-on-frame-1 rule
        sample_indices = (
            [min(2, max(0, total_frames - 1))]
            + [int(total_frames * frac) for frac in (0.18, 0.36, 0.54, 0.72, 0.88)]
            if total_frames > 6
            else list(range(max(1, total_frames)))
        )

        face_counts: list[int] = []
        blur_scores: list[float] = []

        for idx in sample_indices:
            cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
            ok, frame = cap.read()
            if not ok or frame is None:
                continue
            blur_scores.append(frame_sharpness(frame))
            if mp_detector is not None:
                count = _detect_faces_mp(frame, mp_detector)
            else:
                count = _detect_faces_cv(frame, cascade)
            face_counts.append(count)

        if mp_detector is not None:
            mp_detector.close()

        sampled = len(face_counts)
        first_frame_face = bool(face_counts and face_counts[0] >= 1)
        single_face_ratio = round(sum(1 for c in face_counts if c == 1) / max(1, sampled), 2)
        multi_face_frames = sum(1 for c in face_counts if c > 1)
        max_faces = max(face_counts) if face_counts else 0
        avg_blur = round(sum(blur_scores) / max(1, len(blur_scores)), 1)

        if multi_face_frames >= 2:
            reasons.append(f"多帧检测到多人出镜 (最多 {max_faces} 张人脸)")
        if subject_mode == "dance_strict":
            if not first_frame_face:
                reasons.append("首帧未检测到清晰正面单人面部（不满足动作迁移首帧要求）")
            if single_face_ratio < 0.5:
                reasons.append(f"正面人脸可见帧占比过低 ({single_face_ratio*100:.0f}%)，疑似挡脸/背身")
        else:
            # broad_showcase: solo face-visible showcase / outfit / body / casual clips
            if single_face_ratio < 0.33 and not first_frame_face:
                reasons.append(f"单人露脸帧占比过低 ({single_face_ratio*100:.0f}%)，疑似全程背身或遮脸")
        if avg_blur < 25.0:
            reasons.append(f"画面过于模糊 (清晰度 {avg_blur})")

        tier2: dict[str, Any] = {"used": False}
        if (use_ollama or target_scene.strip()) and not reasons:
            from .scene_vision_filter import verify_media_with_vlm
            tier2 = verify_media_with_vlm(
                path,
                target_scene=target_scene,
                subject_mode="dance_strict" if subject_mode == "dance_strict" else "broad_showcase",
                min_quality_score=min_vlm_quality,
                vlm_base_url=vlm_base_url,
                vlm_model=ollama_model if use_ollama and ollama_model else None,
            )
            if tier2.get("used") and tier2.get("passed") is False:
                reasons.append(f"本地视觉模型复筛未通过: {tier2.get('reason', '')}")

        return {
            "passed": len(reasons) == 0,
            "reasons": reasons,
            "detector": detector_name,
            "subject_mode": subject_mode,
            "target_scene": target_scene,
            "duration": duration,
            "resolution": f"{width}x{height}",
            "fps": round(fps, 1),
            "first_frame_face": first_frame_face,
            "single_face_ratio": single_face_ratio,
            "max_faces": max_faces,
            "sharpness": avg_blur,
            "tier2_vlm": tier2,
            "elapsed_ms": int((time.monotonic() - started) * 1000),
            "cost_points": 0,
        }
    finally:
        cap.release()


def audit_carousel_image(
    image_path: Path | str,
    *,
    min_short_edge: int = 500,
    target_scene: str = "",
    use_vlm: bool = False,
    vlm_base_url: str | None = None,
    vlm_model: str | None = None,
    min_vlm_quality: int = 6,
) -> dict[str, Any]:
    """Zero-cost pure-CPU + optional local VLM QC for social-media fashion/outfit carousel photos."""
    import cv2
    import numpy as np

    path = Path(image_path)
    if not path.is_file():
        return {"passed": False, "reasons": [f"图片不存在: {path}"]}
    raw = np.fromfile(str(path), dtype=np.uint8)
    bgr = cv2.imdecode(raw, cv2.IMREAD_COLOR)
    if bgr is None:
        return {"passed": False, "reasons": ["图片解码失败"]}

    h, w = bgr.shape[:2]
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    sharpness = round(float(cv2.Laplacian(gray, cv2.CV_64F).var()), 1)
    reasons: list[str] = []
    if min(w, h) < min_short_edge:
        reasons.append(f"分辨率过低 ({w}x{h})")
    if sharpness < 20.0:
        reasons.append(f"图片过于模糊 (清晰度 {sharpness})")

    tier2: dict[str, Any] = {"used": False}
    if (use_vlm or target_scene.strip()) and not reasons:
        from .scene_vision_filter import verify_media_with_vlm
        tier2 = verify_media_with_vlm(
            path,
            target_scene=target_scene,
            subject_mode="outfit_carousel",
            min_quality_score=min_vlm_quality,
            vlm_base_url=vlm_base_url,
            vlm_model=vlm_model,
        )
        if tier2.get("used") and tier2.get("passed") is False:
            reasons.append(f"本地视觉模型复筛未通过: {tier2.get('reason', '')}")

    return {
        "passed": len(reasons) == 0,
        "reasons": reasons,
        "resolution": f"{w}x{h}",
        "sharpness": sharpness,
        "tier2_vlm": tier2,
        "cost_points": 0,
    }
