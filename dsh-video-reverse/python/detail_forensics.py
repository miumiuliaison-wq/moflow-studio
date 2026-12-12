"""Pure-CPU multi-scale visual forensics reusing existing local ONNX & MediaPipe weights.

Zero downloads: uses existing files in models_dir when present:
- smogy_ai_detector_int8.onnx & ai_vs_deepfake_vs_real_int8.onnx -> Real vs AI/CGI domain detection
- face_recognition_sface_2021dec.onnx -> Cross-shot same-person consistency check
- PNG/MP4 embedded prompt metadata scan (ComfyUI / A1111 / RunningHub / SD / MJ)
- Targeted high-res detail crops (Face+Hair, Outfit/Torso, Peak Action) -> detail_sheet.jpg
- Lighting direction & depth-of-field (bokeh) estimation via OpenCV gradients/sharpness
"""
from __future__ import annotations

import json
import re
import shutil
import tempfile
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

_ORT_SESSIONS: dict[str, Any] = {}


def _ascii_copy(src: Path) -> Path:
    tmp_dir = Path(tempfile.gettempdir()) / "vrev_models"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    dst = tmp_dir / src.name
    if not dst.is_file() or dst.stat().st_size != src.stat().st_size:
        shutil.copy2(src, dst)
    return dst


def _softmax(x: np.ndarray) -> np.ndarray:
    e = np.exp(x - np.max(x))
    return e / np.maximum(e.sum(), 1e-9)


def _get_ort_session(onnx_path: Path):
    key = str(onnx_path.resolve())
    if key in _ORT_SESSIONS:
        return _ORT_SESSIONS[key]
    import onnxruntime as ort

    ascii_path = _ascii_copy(onnx_path)
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 4
    opts.log_severity_level = 3
    sess = ort.InferenceSession(str(ascii_path), sess_options=opts, providers=["CPUExecutionProvider"])
    _ORT_SESSIONS[key] = sess
    return sess


def detect_source_domain_onnx(frame_bgr: np.ndarray, models_dir: Path | None) -> dict[str, Any]:
    """Classify whether source media looks like real candid footage vs AI/CGI using local INT8 ONNX."""
    if not models_dir or not models_dir.is_dir():
        return {"available": False, "domain_hint": "unknown"}

    rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
    scores: dict[str, float] = {}
    used: list[str] = []

    smogy_path = models_dir / "smogy_ai_detector_int8.onnx"
    if smogy_path.is_file():
        try:
            sess = _get_ort_session(smogy_path)
            resized = cv2.resize(rgb, (224, 224), interpolation=cv2.INTER_AREA).astype(np.float32) / 255.0
            mean = np.array([0.485, 0.456, 0.406], dtype=np.float32)
            std = np.array([0.229, 0.224, 0.225], dtype=np.float32)
            tensor = np.transpose((resized - mean) / std, (2, 0, 1))[None, ...]
            logits = sess.run(None, {sess.get_inputs()[0].name: tensor})[0][0]
            probs = _softmax(logits)
            scores["smogy_ai_prob"] = round(float(probs[0]), 4)
            used.append("smogy_ai_detector_int8")
        except Exception:
            pass

    vit_path = models_dir / "ai_vs_deepfake_vs_real_int8.onnx"
    if vit_path.is_file():
        try:
            sess = _get_ort_session(vit_path)
            resized = cv2.resize(rgb, (224, 224), interpolation=cv2.INTER_AREA).astype(np.float32) / 255.0
            tensor = np.transpose((resized - 0.5) / 0.5, (2, 0, 1))[None, ...]
            logits = sess.run(None, {sess.get_inputs()[0].name: tensor})[0][0]
            probs = _softmax(logits)
            p_art, p_df, p_real = float(probs[0]), float(probs[1]), float(probs[2])
            scores["vit_ai_prob"] = round(p_art / max(p_art + p_real, 1e-6), 4)
            scores["vit_deepfake_prob"] = round(p_df, 4)
            used.append("ai_vs_deepfake_vs_real_int8")
        except Exception:
            pass

    if not scores:
        return {"available": False, "domain_hint": "unknown"}

    ai_prob = round(
        float(
            max(scores.get("smogy_ai_prob", 0.0), 0.85 * scores.get("vit_ai_prob", 0.0) + 0.15 * scores.get("smogy_ai_prob", 0.0))
            if ("smogy_ai_prob" in scores and "vit_ai_prob" in scores)
            else next(iter(scores.values()))
        ),
        4,
    )
    if ai_prob >= 0.65:
        domain = "ai_or_stylized_render"
    elif ai_prob <= 0.35:
        domain = "real_camera_footage"
    else:
        domain = "hybrid_or_retouched"

    return {
        "available": True,
        "models_used": used,
        "ensemble_ai_prob": ai_prob,
        "domain_hint": domain,
        "breakdown": scores,
    }


def compute_cross_shot_face_consistency(
    frames_bgr: list[np.ndarray],
    models_dir: Path | None,
) -> dict[str, Any]:
    """Check whether detected faces across multiple video shots belong to the same person via SFace."""
    if not models_dir or len(frames_bgr) < 2:
        return {"available": False}
    yunet_src = models_dir / "face_detection_yunet_2023mar.onnx"
    sface_src = models_dir / "face_recognition_sface_2021dec.onnx"
    if not (yunet_src.is_file() and sface_src.is_file() and hasattr(cv2, "FaceDetectorYN") and hasattr(cv2, "FaceRecognizerSF")):
        return {"available": False}

    try:
        yunet_p = str(_ascii_copy(yunet_src))
        sface_p = str(_ascii_copy(sface_src))
        rec = cv2.FaceRecognizerSF.create(sface_p, "")
        feats: list[np.ndarray] = []
        for fr in frames_bgr[:6]:
            h, w = fr.shape[:2]
            scale = min(1.0, 960.0 / max(h, w))
            work = cv2.resize(fr, (int(w * scale), int(h * scale))) if scale < 1.0 else fr
            det = cv2.FaceDetectorYN.create(yunet_p, "", (work.shape[1], work.shape[0]), 0.65, 0.3, 10)
            _, faces = det.detect(work)
            if faces is not None and len(faces) > 0:
                best = max(faces, key=lambda f: float(f[2] * f[3]) * float(f[-1]))
                aligned = rec.alignCrop(work, best)
                feats.append(rec.feature(aligned))
        if len(feats) < 2:
            return {"available": True, "faces_compared": len(feats), "same_person_likely": None}
        sims = [float(rec.match(feats[0], f, cv2.FaceRecognizerSF_FR_COSINE)) for f in feats[1:]]
        min_sim = round(min(sims), 3)
        avg_sim = round(sum(sims) / len(sims), 3)
        return {
            "available": True,
            "faces_compared": len(feats),
            "avg_cosine_sim": avg_sim,
            "min_cosine_sim": min_sim,
            "same_person_likely": avg_sim >= 0.36,
        }
    except Exception:
        return {"available": False}


def estimate_lighting_and_dof(
    frame_bgr: np.ndarray,
    subject_bbox_norm: tuple[float, float, float, float] | None = None,
) -> dict[str, Any]:
    """Estimate key-light direction and depth-of-field (background bokeh) using pure OpenCV."""
    gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
    h, w = gray.shape[:2]
    if max(h, w) > 640:
        scale = 640.0 / max(h, w)
        gray = cv2.resize(gray, (max(1, int(w * scale)), max(1, int(h * scale))))
        h, w = gray.shape[:2]

    # Left / Right / Top / Bottom luminance comparison
    left_luma = float(np.mean(gray[:, : w // 3]))
    right_luma = float(np.mean(gray[:, (2 * w) // 3 :]))
    top_luma = float(np.mean(gray[: h // 3, :]))
    center_luma = float(np.mean(gray[h // 4 : (3 * h) // 4, w // 4 : (3 * w) // 4]))
    border_luma = float(np.mean(np.concatenate([
        gray[: max(1, h // 6), :].ravel(),
        gray[-max(1, h // 6) :, :].ravel(),
    ])))

    lr_diff = left_luma - right_luma
    if border_luma - center_luma > 32.0:
        light_dir = "backlit_rim"
    elif lr_diff > 18.0:
        light_dir = "left_side_lit"
    elif lr_diff < -18.0:
        light_dir = "right_side_lit"
    elif top_luma - center_luma > 22.0:
        light_dir = "top_lit"
    else:
        light_dir = "front_or_diffused"

    # Depth-of-field / bokeh: compare Laplacian sharpness of subject ROI vs border background
    if subject_bbox_norm:
        x0 = max(0, int(subject_bbox_norm[0] * w))
        y0 = max(0, int(subject_bbox_norm[1] * h))
        x1 = min(w, int((subject_bbox_norm[0] + subject_bbox_norm[2]) * w))
        y1 = min(h, int((subject_bbox_norm[1] + subject_bbox_norm[3]) * h))
    else:
        x0, y0, x1, y1 = w // 4, h // 6, (3 * w) // 4, (5 * h) // 6

    subj_roi = gray[y0:y1, x0:x1]
    subj_sharp = float(cv2.Laplacian(subj_roi, cv2.CV_64F).var()) if subj_roi.size > 100 else 0.0

    bg_mask = np.ones_like(gray, dtype=bool)
    bg_mask[y0:y1, x0:x1] = False
    lap = cv2.Laplacian(gray, cv2.CV_64F)
    bg_vals = lap[bg_mask]
    bg_sharp = float(np.var(bg_vals)) if bg_vals.size > 100 else subj_sharp

    ratio = subj_sharp / max(bg_sharp, 1.0)
    if ratio >= 2.2:
        dof = "shallow_dof_bokeh"
    elif ratio >= 1.35:
        dof = "medium_dof"
    else:
        dof = "deep_focus"

    return {
        "key_light_direction": light_dir,
        "depth_of_field": dof,
        "subject_to_bg_sharpness_ratio": round(ratio, 2),
    }


def extract_embedded_metadata(media_path: Path) -> dict[str, Any]:
    """Scan PNG info chunks or MP4 header bytes for embedded AI prompt/workflow metadata."""
    found: dict[str, Any] = {}
    ext = media_path.suffix.lower()
    if ext == ".png":
        try:
            with Image.open(media_path) as im:
                for k, v in (im.info or {}).items():
                    if k.lower() in {"parameters", "prompt", "workflow", "comment", "description"}:
                        text = str(v)
                        found[k] = text[:1200] + ("..." if len(text) > 1200 else "")
        except Exception:
            pass
    elif ext in {".mp4", ".mov", ".m4v"}:
        try:
            head = media_path.read_bytes()[:65536]
            tail = media_path.read_bytes()[-32768:] if media_path.stat().st_size > 65536 else b""
            blob = (head + b"\n" + tail).decode("latin-1", errors="ignore")
            hits = re.findall(r"(comfyui|runninghub|hailuo|minimax|klingai|midjourney|stable diffusion|aigc)", blob, flags=re.I)
            if hits:
                found["generator_signatures"] = sorted(set(h.lower() for h in hits))
        except Exception:
            pass
    return found


def _load_font(size: int = 16) -> ImageFont.ImageFont:
    for fp in ("C:/Windows/Fonts/consola.ttf", "C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/msyh.ttc"):
        if Path(fp).is_file():
            try:
                return ImageFont.truetype(fp, size)
            except Exception:
                pass
    return ImageFont.load_default()


def _crop_norm(frame_bgr: np.ndarray, box: tuple[float, float, float, float]) -> np.ndarray | None:
    h, w = frame_bgr.shape[:2]
    x0 = max(0, min(w - 1, int(box[0] * w)))
    y0 = max(0, min(h - 1, int(box[1] * h)))
    x1 = max(x0 + 1, min(w, int(box[2] * w)))
    y1 = max(y0 + 1, min(h, int(box[3] * h)))
    if (x1 - x0) < 32 or (y1 - y0) < 32:
        return None
    return frame_bgr[y0:y1, x0:x1]


def _classify_hsv_color_name(bgr_pixels: np.ndarray) -> dict[str, Any]:
    """Map median/dominant BGR pixels to a human-readable bilingual color family + HEX."""
    if bgr_pixels.size == 0:
        return {"color_en": "unknown", "color_zh": "未知", "hex": None}
    med_bgr = np.median(bgr_pixels.reshape(-1, 3), axis=0).astype(np.uint8)
    b, g, r = int(med_bgr[0]), int(med_bgr[1]), int(med_bgr[2])
    hex_code = f"#{r:02x}{g:02x}{b:02x}"
    hsv = cv2.cvtColor(med_bgr.reshape(1, 1, 3), cv2.COLOR_BGR2HSV)[0, 0]
    h, s, v = int(hsv[0]), int(hsv[1]), int(hsv[2])

    channel_spread = max(r, g, b) - min(r, g, b)
    if v < 48:
        en, zh = "black", "黑色"
    elif s < 32 or (v < 85 and channel_spread < 24):
        if v >= 210:
            en, zh = "white", "白色"
        elif v >= 150:
            en, zh = "light_grey", "浅灰/米白"
        elif v >= 85:
            en, zh = "grey", "灰色"
        else:
            en, zh = "charcoal_dark", "深灰/炭黑"
    else:
        if h < 10 or h >= 170:
            en, zh = ("pink", "粉色") if (v > 175 and s < 130) else ("red", "红色")
        elif h < 22:
            en, zh = ("beige_tan", "米色/卡其/驼色") if s < 110 else ("orange_brown", "橘棕/焦糖色")
        elif h < 34:
            en, zh = ("cream_yellow", "奶黄/米黄") if s < 120 else ("yellow", "黄色")
        elif h < 78:
            en, zh = "green", "绿色"
        elif h < 102:
            en, zh = "cyan_teal", "青蓝/湖蓝"
        elif h < 130:
            en, zh = ("navy_dark_blue", "藏青/深蓝") if v < 110 else ("blue", "蓝色")
        elif h < 155:
            en, zh = "purple", "紫色"
        else:
            en, zh = "magenta_pink", "玫红/粉紫"

    return {"color_en": en, "color_zh": zh, "hex": hex_code, "hsv": [h, s, v]}


def _texture_complexity(crop_bgr: np.ndarray) -> str:
    gray = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2GRAY)
    lap = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    if lap < 45.0:
        return "solid_smooth"
    if lap < 180.0:
        return "fine_knit_or_subtle_texture"
    return "patterned_or_high_detail"


def analyze_region_forensics(
    frame_bgr: np.ndarray,
    faces: list[dict[str, Any]],
    pose_boxes: dict[str, tuple[float, float, float, float]] | None,
) -> dict[str, Any]:
    """Measure independent color & texture anchors for Hair, Upper Outfit, Lower Outfit, and Background Scene."""
    h, w = frame_bgr.shape[:2]
    out: dict[str, Any] = {}

    # 1. Hair region (top crown strip above face/head)
    hair_crop = None
    if faces:
        fx, fy, fw, fh = faces[0]["bbox_norm"]
        hair_crop = _crop_norm(frame_bgr, (fx + fw * 0.1, max(0.0, fy - fh * 0.45), fx + fw * 0.9, fy + fh * 0.12))
    if hair_crop is not None:
        out["hair_region"] = _classify_hsv_color_name(hair_crop)

    # 2. Upper outfit region
    upper_box = (pose_boxes or {}).get("upper_box") or (pose_boxes or {}).get("outfit_box")
    if upper_box is None and faces:
        fx, fy, fw, fh = faces[0]["bbox_norm"]
        cx = fx + fw / 2.0
        upper_box = (max(0.0, cx - fw * 1.1), min(0.95, fy + fh * 1.15), min(1.0, cx + fw * 1.1), min(1.0, fy + fh * 2.8))
    if upper_box is not None:
        uc = _crop_norm(frame_bgr, upper_box)
        if uc is not None:
            # Sample inner 60% of upper crop to avoid background bleed
            uh, uw = uc.shape[:2]
            inner = uc[uh // 5 : (4 * uh) // 5, uw // 5 : (4 * uw) // 5]
            cinfo = _classify_hsv_color_name(inner if inner.size > 0 else uc)
            cinfo["texture"] = _texture_complexity(uc)
            out["upper_outfit_region"] = cinfo

    # 3. Lower outfit region (if lower body is visible)
    lower_box = (pose_boxes or {}).get("lower_box")
    if lower_box is not None:
        lc = _crop_norm(frame_bgr, lower_box)
        if lc is not None:
            lh, lw = lc.shape[:2]
            inner = lc[lh // 5 : (4 * lh) // 5, lw // 5 : (4 * lw) // 5]
            cinfo = _classify_hsv_color_name(inner if inner.size > 0 else lc)
            cinfo["texture"] = _texture_complexity(lc)
            out["lower_outfit_region"] = cinfo

    # 4. Background scene region (outside subject bbox)
    subj = (pose_boxes or {}).get("subject_box")
    bg_mask = np.ones((h, w), dtype=bool)
    if subj:
        x0, y0 = max(0, int(subj[0] * w)), max(0, int(subj[1] * h))
        x1, y1 = min(w, int(subj[2] * w)), min(h, int(subj[3] * h))
        bg_mask[y0:y1, x0:x1] = False
    else:
        bg_mask[h // 5 : (4 * h) // 5, w // 4 : (3 * w) // 4] = False

    bg_pixels = frame_bgr[bg_mask]
    if bg_pixels.size > 300:
        # Subsample for speed
        stride = max(1, len(bg_pixels) // 4000)
        binfo = _classify_hsv_color_name(bg_pixels[::stride])
        gray_bg = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
        edges = cv2.Canny(gray_bg, 60, 140)
        edge_density = float(np.mean(edges[bg_mask] > 0))
        if edge_density < 0.035:
            complexity = "clean_minimal_wall"
        elif edge_density < 0.11:
            complexity = "structured_indoor_or_street"
        else:
            complexity = "busy_complex_scene"
        binfo["scene_complexity"] = complexity
        binfo["bg_edge_density"] = round(edge_density, 4)
        out["background_scene_region"] = binfo

    return out


def build_detail_zoom_sheet(
    hero_bgr: np.ndarray,
    faces: list[dict[str, Any]],
    pose_boxes: dict[str, tuple[float, float, float, float]] | None,
    out_path: Path,
    peak_motion_bgr: np.ndarray | None = None,
    face_samples: list[tuple[float, np.ndarray]] | None = None,
) -> Path | None:
    """Build a detail sheet from source pixels, retaining scene geometry."""
    panels: list[tuple[str, np.ndarray]] = []

    # Panel 1: Face, Hair & Expression
    if faces:
        fx, fy, fw, fh = faces[0]["bbox_norm"]
        cx, cy = fx + fw / 2.0, fy + fh / 2.0
        half_w = max(fw * 1.35, 0.16)
        half_h = max(fh * 1.45, 0.18)
        crop = _crop_norm(hero_bgr, (cx - half_w, cy - half_h * 1.2, cx + half_w, cy + half_h * 0.95))
        if crop is not None:
            panels.append(("1. PERSON: FACE / HAIR / EXPRESSION", crop))
    elif pose_boxes and "head_box" in pose_boxes:
        crop = _crop_norm(hero_bgr, pose_boxes["head_box"])
        if crop is not None:
            panels.append(("1. PERSON: HEAD & HAIR", crop))

    # Panel 2: Upper Outfit & Fabric
    upper_box = (pose_boxes or {}).get("upper_box") or (pose_boxes or {}).get("outfit_box")
    if upper_box is not None:
        crop = _crop_norm(hero_bgr, upper_box)
        if crop is not None:
            panels.append(("2. UPPER: FABRIC / COLLAR / SLEEVES / ACCESSORIES", crop))
    elif faces:
        fx, fy, fw, fh = faces[0]["bbox_norm"]
        cx = fx + fw / 2.0
        crop = _crop_norm(hero_bgr, (cx - max(fw * 2.0, 0.28), fy + fh * 0.8, cx + max(fw * 2.0, 0.28), min(1.0, fy + fh * 3.6)))
        if crop is not None:
            panels.append(("2. CLOTHING: UPPER GARMENT & FABRIC", crop))

    # Panel 3: Lower Outfit & Footwear (fallback to Peak Motion / Hands)
    lower_box = (pose_boxes or {}).get("lower_box")
    if lower_box is not None:
        crop = _crop_norm(hero_bgr, lower_box)
        if crop is not None:
            panels.append(("3. CLOTHING: LOWER GARMENT / VISIBLE DETAIL", crop))
    elif peak_motion_bgr is not None:
        crop = _crop_norm(peak_motion_bgr, (0.12, 0.12, 0.88, 0.88))
        if crop is not None:
            panels.append(("3. ACTION: PEAK MOTION / HANDS", crop))

    # Panel 4: Background Scene Context (stitch left & right / top background strips around subject)
    h, w = hero_bgr.shape[:2]
    subj = (pose_boxes or {}).get("subject_box")
    if subj:
        left_w = int(max(0, subj[0]) * w)
        right_x = int(min(1.0, subj[2]) * w)
        strips = []
        min_context_width = max(64, round(w * .20))
        if left_w >= min_context_width:
            strips.append(hero_bgr[:, :left_w])
        if (w - right_x) >= min_context_width:
            strips.append(hero_bgr[:, right_x:])
        if strips:
            scene_crop = max(strips, key=lambda strip: strip.shape[1])
            panels.append(("4. SCENE: ONE SIDE OF THE ORIGINAL FRAME", scene_crop))
        else:
            panels.append(("4. SCENE: FULL FRAME CONTEXT", hero_bgr))
    else:
        panels.append(("4. SCENE: FULL ENVIRONMENT CONTEXT", hero_bgr))

    if not panels:
        return None

    cols = 2 if len(panels) >= 2 else 1
    rows = (len(panels) + cols - 1) // cols
    cell_w, cell_h = 680, 600
    banner_h, pad = 30, 12
    sheet_w = cols * cell_w + pad * (cols + 1)
    sheet_h = rows * (cell_h + banner_h) + pad * (rows + 1)
    canvas = Image.new("RGB", (sheet_w, sheet_h), (18, 20, 26))
    draw = ImageDraw.Draw(canvas)
    font = _load_font(15)

    for i, (label, bgr) in enumerate(panels):
        r, c = divmod(i, cols)
        x = pad + c * (cell_w + pad)
        y = pad + r * (cell_h + banner_h + pad)
        draw.rectangle([x, y, x + cell_w, y + banner_h], fill=(34, 42, 60))
        draw.text((x + 8, y + 7), label, fill=(240, 245, 255), font=font)

        rgb = cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)
        im = Image.fromarray(rgb)
        zoom = min(cell_w / im.width, cell_h / im.height, 2.5)
        im = im.resize((max(1, round(im.width * zoom)), max(1, round(im.height * zoom))), Image.Resampling.LANCZOS)
        ox = x + (cell_w - im.width) // 2
        oy = y + banner_h + (cell_h - im.height) // 2
        canvas.paste(im, (ox, oy))

    if face_samples:
        face_cols = min(len(face_samples), 5)
        tile_w = (sheet_w - (face_cols + 1) * pad) // face_cols
        tile_h = 215
        strip_h = ((len(face_samples) + face_cols - 1) // face_cols) * (tile_h + banner_h + pad)
        strip = Image.new("RGB", (sheet_w, sheet_h + strip_h), (18, 20, 26))
        strip.paste(canvas, (0, 0))
        draw = ImageDraw.Draw(strip)
        for i, (seconds, bgr) in enumerate(face_samples):
            row, col = divmod(i, face_cols)
            x, y = pad + col * (tile_w + pad), sheet_h + row * (tile_h + banner_h + pad)
            draw.text((x + 6, y + 6), f"{seconds:.2f}s | EYES / MOUTH", fill=(240, 245, 255), font=font)
            im = Image.fromarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))
            zoom = min(tile_w / im.width, tile_h / im.height)
            im = im.resize((max(1, round(im.width * zoom)), max(1, round(im.height * zoom))), Image.Resampling.LANCZOS)
            strip.paste(im, (x + (tile_w - im.width) // 2, y + banner_h))
        canvas = strip

    out_path.parent.mkdir(parents=True, exist_ok=True)
    canvas.save(out_path, format="JPEG", quality=90, optimize=True)
    return out_path
