"""Pure-CPU High-Quality Anime Full-Body Image Auditor & Perceptual Deduplicator.

Combines:
  1. Booru human-curated tag intelligence (full_body / solo / highres vs portrait / multi-character / comic / monochrome)
  2. Pure-CPU OpenCV quality verification (high resolution, portrait aspect ratio, sharpness, color richness, non-cosplay)
  3. 64-bit dHash perceptual deduplication across all 5 sources
  4. Composite 0..100 quality ranking score (resolution + community score + full_body confidence + sharpness)
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import cv2
import numpy as np

from .anime_connectors import AnimeCandidate

BANNED_TAGS: set[str] = {
    "2girls", "3girls", "4girls", "5girls", "6+girls", "multiple_girls",
    "2boys", "3boys", "multiple_boys", "multiple_others", "group", "crowd",
    "comic", "4koma", "3koma", "2koma", "manga", "greyscale", "monochrome",
    "sketch", "lineart", "wip", "chibi", "pixel_art", "cosplay", "photo",
    "speech_bubble", "translated", "text_focus", "watermark", "web_address",
    "bad_id", "lowres", "jpeg_artifacts", "meme", "parody_cover", "character_sheet",
}

CROPPED_ONLY_TAGS: set[str] = {
    "close-up", "portrait", "headshot", "face", "bust_shot", "upper_body",
    "cropped_torso", "cropped_legs", "cowboy_shot",
}

FULL_BODY_BOOST_TAGS: set[str] = {
    "full_body", "standing", "feet", "shoes", "boots", "high_heels",
}

CLEAN_BG_TAGS: set[str] = {
    "white_background", "simple_background", "transparent_background",
    "grey_background", "gradient_background", "solid_color_background",
}

BUSY_SCENE_TAGS: set[str] = {
    "outdoors", "scenery", "detailed_background", "city", "cityscape", "forest",
    "beach", "ocean", "bedroom", "classroom", "street", "building", "architecture",
    "fire", "explosion", "particles", "lens_flare", "backlighting",
}

COMPLEX_POSE_BANNED_TAGS: set[str] = {
    "sitting", "lying", "on_back", "on_stomach", "kneeling", "squatting", "crouching",
    "from_behind", "back", "looking_back", "dutch_angle", "foreshortening", "from_above",
    "from_below", "pov", "dynamic_angle", "action", "fighting", "jumping", "flying",
    "multiple_views", "split_screen", "meme", "chibi", "sd", "minigirl", "3d", "cosplay",
}

DESIGN_BOOST_TAGS: set[str] = {
    "official_art", "looking_at_viewer", "standing", "straight-on",
    "arms_at_sides", "outstretched_arms", "open_arms", "a-pose", "t-pose",
    "white_background", "transparent_background", "simple_background", "character_sheet", "reference_sheet",
}


def decode_and_flatten_bg(raw_bytes: bytes) -> tuple[np.ndarray | None, bool]:
    """Decode image bytes; if RGBA with transparency, composite cleanly onto pure white background."""
    arr = np.frombuffer(raw_bytes, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_UNCHANGED)
    if img is None or img.size == 0:
        return None, False
    if img.ndim == 2:
        return cv2.cvtColor(img, cv2.COLOR_GRAY2BGR), False
    if img.shape[2] == 4:
        alpha = img[:, :, 3:4].astype(np.float32) / 255.0
        rgb = img[:, :, :3].astype(np.float32)
        white = np.full_like(rgb, 255.0)
        comp = np.clip(rgb * alpha + white * (1.0 - alpha), 0, 255).astype(np.uint8)
        has_transparency = bool(np.mean(img[:, :, 3] < 245) > 0.08)
        return comp, has_transparency
    return img[:, :, :3], False


def compute_bg_simplicity(bgr: np.ndarray, has_transparency: bool = False) -> float:
    """Measure background cleanliness in [0, 1] from outer border color uniformity & edge sparsity."""
    if has_transparency:
        return 0.98
    small = cv2.resize(bgr, (256, 384), interpolation=cv2.INTER_AREA)
    h, w = small.shape[:2]
    bw, bh = max(12, int(w * 0.11)), max(12, int(h * 0.09))

    left = small[:, :bw]
    right = small[:, w - bw :]
    top = small[:bh, :]
    borders = np.concatenate([left.reshape(-1, 3), right.reshape(-1, 3), top.reshape(-1, 3)], axis=0).astype(np.float32)

    # Low std across border pixels = uniform solid/white/gradient studio backdrop
    color_std = float(np.mean(np.std(borders, axis=0)))
    std_score = float(np.clip(1.0 - (color_std - 8.0) / 52.0, 0.0, 1.0))

    # Low Canny edge density along borders = no busy buildings/foliage/scenery
    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(gray, 60, 150)
    border_edges = np.concatenate([edges[:, :bw].ravel(), edges[:, w - bw :].ravel(), edges[:bh, :].ravel()])
    edge_density = float(np.mean(border_edges > 0))
    edge_score = float(np.clip(1.0 - edge_density / 0.14, 0.0, 1.0))

    return round(float(0.55 * std_score + 0.45 * edge_score), 3)


def compute_dhash(bgr: np.ndarray, hash_size: int = 8) -> int:
    """Compute 64-bit difference hash (dHash) for cross-source near-duplicate detection."""
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    resized = cv2.resize(gray, (hash_size + 1, hash_size), interpolation=cv2.INTER_AREA)
    diff = resized[:, 1:] > resized[:, :-1]
    val = 0
    for bit in diff.flatten():
        val = (val << 1) | int(bit)
    return val


def hamming_distance(a: int, b: int) -> int:
    return (a ^ b).bit_count()


def prefilter_candidate_tags(
    cand: AnimeCandidate,
    *,
    require_full_body: bool = True,
    require_solo: bool = True,
    design_mode: bool = False,
) -> tuple[bool, list[str]]:
    """Fast zero-download metadata filter before spending bandwidth."""
    reasons: list[str] = []
    tags = set(t.lower() for t in cand.tags)

    if cand.width and cand.height:
        if cand.width < 600 or cand.height < 800:
            reasons.append(f"metadata_res_too_low:{cand.width}x{cand.height}")
        ratio = cand.height / max(cand.width, 1)
        min_ratio = 0.72 if design_mode else 0.85
        if require_full_body and ratio < min_ratio:
            reasons.append(f"landscape_ratio:{ratio:.2f}")
        if ratio > 2.8:
            reasons.append(f"strip_ratio:{ratio:.2f}")

    if tags:
        banned = (BANNED_TAGS - {"character_sheet"}) if design_mode else BANNED_TAGS
        hit_bad = sorted(tags & banned)
        if hit_bad:
            reasons.append(f"banned_tags:{','.join(hit_bad[:3])}")
        if require_solo:
            if "solo" not in tags:
                if design_mode or any(t in tags for t in ("2girls", "multiple_girls", "1boy", "2boys")):
                    reasons.append("not_solo")
        if require_full_body:
            has_full = bool(tags & FULL_BODY_BOOST_TAGS)
            has_crop = bool(tags & CROPPED_ONLY_TAGS)
            if has_crop and not has_full:
                reasons.append("cropped_not_full_body")
            if design_mode and "full_body" not in tags:
                reasons.append("missing_full_body_tag")
        if design_mode:
            has_clean_bg = bool(tags & CLEAN_BG_TAGS)
            if not has_clean_bg:
                reasons.append("not_clean_background")
            hit_pose = sorted(tags & COMPLEX_POSE_BANNED_TAGS)
            if hit_pose:
                reasons.append(f"complex_pose:{','.join(hit_pose[:3])}")
            if (tags & BUSY_SCENE_TAGS) and "white_background" not in tags and "transparent_background" not in tags:
                reasons.append("busy_scene_tags")
    return len(reasons) == 0, reasons


def audit_anime_bytes(
    raw_bytes: bytes,
    cand: AnimeCandidate,
    *,
    min_width: int = 650,
    min_height: int = 900,
    require_full_body: bool = True,
    require_color: bool = True,
    design_mode: bool = False,
    min_bg_simplicity: float = 0.62,
    seen_hashes: list[int] | None = None,
    dhash_threshold: int = 7,
) -> dict[str, Any]:
    """Decode image bytes in memory, verify resolution/sharpness/color/clean-bg/dedup, and compute 0-100 quality score."""
    bgr, has_transparency = decode_and_flatten_bg(raw_bytes)
    if bgr is None or bgr.size == 0:
        return {"passed": False, "reasons": ["decode_failed"], "quality_score": 0.0}

    h, w = bgr.shape[:2]
    ratio = h / max(w, 1)
    reasons: list[str] = []

    if w < min_width or h < min_height:
        reasons.append(f"res_too_low:{w}x{h}<{min_width}x{min_height}")
    min_ratio = 0.72 if design_mode else 0.90
    if require_full_body and ratio < min_ratio:
        reasons.append(f"not_portrait_for_full_body:{ratio:.2f}")
    if ratio > 2.75:
        reasons.append(f"strip_aspect:{ratio:.2f}")

    # Background simplicity check (critical in design_mode to guarantee clean character references)
    bg_simplicity = compute_bg_simplicity(bgr, has_transparency=has_transparency)
    if design_mode and bg_simplicity < min_bg_simplicity:
        reasons.append(f"busy_background:simplicity={bg_simplicity:.2f}<{min_bg_simplicity}")

    # Colorfulness check (measure center foreground ROI in design_mode so white bg doesn't dilute saturation)
    if design_mode:
        fg = bgr[int(h * 0.12) : int(h * 0.90), int(w * 0.22) : int(w * 0.78)]
        hsv = cv2.cvtColor(cv2.resize(fg if fg.size else bgr, (192, 192), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2HSV)
    else:
        hsv = cv2.cvtColor(cv2.resize(bgr, (256, 256), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2HSV)
    mean_sat = float(np.mean(hsv[:, :, 1]))
    min_sat = 12.0 if design_mode else 18.0
    if require_color and mean_sat < min_sat:
        reasons.append(f"monochrome_or_lineart:sat={mean_sat:.1f}")

    # Sharpness check (Laplacian variance on normalized 720p scale)
    scale = min(1.0, 900.0 / max(h, w))
    gray = cv2.cvtColor(cv2.resize(bgr, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
    sharpness = float(cv2.Laplacian(gray, cv2.CV_64F).var())
    if sharpness < 16.0:
        reasons.append(f"blurry:{sharpness:.1f}")

    # Perceptual dedup across all sources
    dhash = compute_dhash(bgr)
    if seen_hashes is not None:
        for prev in seen_hashes:
            if hamming_distance(dhash, prev) <= dhash_threshold:
                reasons.append("duplicate_image")
                break

    # Composite quality score (0..100)
    mp = (w * h) / 1_000_000.0
    tags = set(t.lower() for t in cand.tags)
    if design_mode:
        score_bg = bg_simplicity * 30.0
        score_pose = (
            15.0 * (1.0 if "full_body" in tags else 0.5)
            + 8.0 * (1.0 if "looking_at_viewer" in tags else 0.3)
            + 7.0 * (1.0 if ("standing" in tags or "official_art" in tags) else 0.3)
        )
        score_res = min(22.0, mp * 9.0)
        score_pop = min(10.0, np.log1p(max(0, cand.score + cand.favorites)) * 2.5)
        score_clean = 8.0 if (has_transparency or "white_background" in tags or "official_art" in tags) else 4.0
        quality_score = round(float(min(100.0, score_bg + score_pose + score_res + score_pop + score_clean)), 1)
    else:
        score_res = min(35.0, mp * 12.0)
        score_full = 25.0 if "full_body" in tags else (18.0 if (tags & FULL_BODY_BOOST_TAGS) else (14.0 if ratio >= 1.25 else 8.0))
        score_solo = 10.0 if "solo" in tags else 6.0
        score_pop = min(20.0, np.log1p(max(0, cand.score + cand.favorites)) * 4.2)
        score_sharp = min(10.0, (sharpness / 120.0) * 10.0)
        quality_score = round(float(min(100.0, score_res + score_full + score_solo + score_pop + score_sharp)), 1)

    return {
        "passed": len(reasons) == 0,
        "reasons": reasons,
        "width": w,
        "height": h,
        "aspect_ratio": round(ratio, 3),
        "megapixels": round(mp, 2),
        "sharpness": round(sharpness, 1),
        "mean_saturation": round(mean_sat, 1),
        "bg_simplicity": bg_simplicity,
        "has_transparency": has_transparency,
        "dhash": f"{dhash:016x}",
        "dhash_int": dhash,
        "has_full_body_tag": "full_body" in tags,
        "has_solo_tag": "solo" in tags,
        "is_official_art": "official_art" in tags,
        "looking_at_viewer": "looking_at_viewer" in tags,
        "quality_score": quality_score,
    }
