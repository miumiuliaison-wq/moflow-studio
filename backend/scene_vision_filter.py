"""Scene-aware query expansion & Dual-Tier local small-VLM visual verification.

Supports:
1. Expanding arbitrary target background scenes (e.g. "客厅", "农村泥土地", "卧室",
   "街头", "咖啡馆", "健身房") into high-recall platform search queries covering
   broad solo female showcase content (outfits, OOTD, body showcase, casual clips, dance).
2. Auto-discovering the user's local small vision model (configured Store settings,
   LOCAL_VLM_URL/MODEL env vars, Ollama 11434, or LM Studio / OpenAI-compatible 1234).
3. Verifying sampled video frames or carousel images against target background scene,
   clear unblocked solo face, broad showcase category, outfit tags, and visual quality.
"""
from __future__ import annotations

import base64
import json
import os
import re
from pathlib import Path
from typing import Any, Literal

import cv2
import httpx

SubjectMode = Literal["broad_showcase", "dance_strict", "outfit_carousel"]
VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".avi"}

# Scene synonyms for high-recall natural platform titles
SCENE_SYNONYMS: dict[str, list[str]] = {
    "客厅": ["客厅", "居家客厅", "家里客厅", "客厅沙发", "在家"],
    "农村泥土地": ["农村", "回村", "村口", "农村院子", "老家院子", "乡下", "村里", "泥土地"],
    "农村": ["农村", "回村", "村口", "乡下", "村里", "农村小院", "老家"],
    "卧室": ["卧室", "房间", "闺房", "床边", "宿舍"],
    "街头": ["街头", "街拍", "压马路", "步行街", "城市街角"],
    "咖啡馆": ["咖啡馆", "咖啡店", "下午茶", "探店"],
    "健身房": ["健身房", "瑜伽室", "普拉提", "撸铁"],
    "海边": ["海边", "沙滩", "日落海边"],
    "试衣间": ["试衣间", "更衣室", "逛街试穿"],
}

SCENE_REQUIRED_TOKENS: dict[str, tuple[str, ...]] = {
    "客厅": ("客厅", "沙发", "茶几", "电视", "家里", "居家"),
    "农村泥土地": ("农村", "乡下", "村里", "村口", "回村", "泥土", "土路", "院子", "老家", "村姑", "田间", "乡村"),
    "农村": ("农村", "乡下", "村里", "村口", "回村", "泥土", "院子", "老家", "乡村"),
    "卧室": ("卧室", "房间", "床", "宿舍", "闺房"),
    "街头": ("街头", "街拍", "马路", "大街", "路边", "街角"),
    "咖啡馆": ("咖啡", "探店", "下午茶"),
    "健身房": ("健身", "瑜伽", "普拉提", "撸铁"),
    "海边": ("海边", "沙滩", "海滩", "大海"),
    "试衣间": ("试衣间", "更衣室", "试穿"),
}


def scene_required_tokens(scene: str) -> tuple[str, ...]:
    sc = scene.strip()
    if not sc:
        return ()
    if sc in SCENE_REQUIRED_TOKENS:
        return SCENE_REQUIRED_TOKENS[sc]
    for k, toks in SCENE_REQUIRED_TOKENS.items():
        if k in sc or sc in k:
            return toks
    return (sc,)

MODE_SUFFIXES: dict[SubjectMode, list[str]] = {
    "broad_showcase": [
        "穿搭 女生",
        "秀身材 女生",
        "辣妹 穿搭",
        "跳舞 竖屏",
        "OOTD 穿搭",
        "日常 随拍 甜妹",
    ],
    "dance_strict": [
        "美女 单人 跳舞 竖屏",
        "辣妹 热舞",
        "甜妹 手势舞",
    ],
    "outfit_carousel": [
        "流行穿搭 OOTD 女生",
        "今日穿搭 女生",
        "显身材 穿搭 分享",
        "纯欲 穿搭 图文",
        "显瘦 穿搭 女",
    ],
}

# Broadened exclusion list: filters tutorials/men/groups/anime/AI/pets without rejecting lifestyle/outfit/rural/home clips
BROAD_EXCLUDE_WORDS = (
    "教程", "教学", "分解", "合集", "混剪", "男", "帅哥", "双人", "多人", "齐舞",
    "影视剪辑", "电影", "解说", "二次元", "动漫", "手书", "mmd", "游戏",
    "猫", "狗", "萌宠", "ai", "虚拟", "新闻", "搞笑段子", "测评开箱", "装修", "房产", "卖房",
)


def expand_scene_queries(
    scene: str = "",
    *,
    topic: str = "",
    subject_mode: SubjectMode = "broad_showcase",
    max_queries: int = 8,
) -> list[str]:
    """Expand a user scene (e.g. '客厅', '农村泥土地') + broad showcase topic into platform queries."""
    scene_clean = scene.strip()
    topic_clean = topic.strip()
    suffixes = MODE_SUFFIXES.get(subject_mode, MODE_SUFFIXES["broad_showcase"])
    queries: list[str] = []

    if scene_clean:
        syns = SCENE_SYNONYMS.get(scene_clean)
        if not syns:
            # Match partial key if user wrote a compound scene like "农村泥土地院子"
            matched = next((v for k, v in SCENE_SYNONYMS.items() if k in scene_clean), None)
            syns = [scene_clean] + ([s for s in matched if s != scene_clean] if matched else [])
        if topic_clean:
            for s in syns[:4]:
                queries.append(f"{s} {topic_clean}")
        for idx, s in enumerate(syns):
            suf = suffixes[idx % len(suffixes)]
            queries.append(f"{s} {suf}")
        # Also combine primary scene with remaining suffixes
        for suf in suffixes:
            queries.append(f"{scene_clean} {suf}")
    else:
        if topic_clean:
            queries.append(topic_clean)
            for suf in suffixes[:4]:
                if suf.split()[0] not in topic_clean:
                    queries.append(f"{topic_clean} {suf}")
        else:
            queries.extend(suffixes)

    deduped = list(dict.fromkeys(q.strip() for q in queries if q.strip()))
    return deduped[:max_queries]


def discover_local_vlm(
    *,
    base_url: str | None = None,
    model: str | None = None,
    provider: str | None = None,
) -> dict[str, str] | None:
    """Resolve an active local small vision model endpoint (explicit -> env -> Store -> Ollama/LMStudio probe)."""
    explicit_url = (base_url or os.environ.get("LOCAL_VLM_URL", "")).strip()
    explicit_model = (model or os.environ.get("LOCAL_VLM_MODEL", "")).strip()
    explicit_prov = (provider or os.environ.get("LOCAL_VLM_PROVIDER", "")).strip().lower()

    if explicit_url and explicit_model:
        return {"provider": explicit_prov or "ollama", "base_url": explicit_url.rstrip("/"), "model": explicit_model}

    # Check configured Store vision_model if present
    try:
        from .core import Store
        vcfg = Store().settings().vision_model
        if vcfg.model and vcfg.base_url:
            return {"provider": vcfg.provider, "base_url": vcfg.base_url.rstrip("/"), "model": vcfg.model}
    except Exception:
        pass

    # Probe Ollama on localhost:11434
    ollama_url = (explicit_url if explicit_prov in {"", "ollama"} and explicit_url else "http://127.0.0.1:11434").rstrip("/")
    try:
        r = httpx.get(f"{ollama_url}/api/tags", timeout=1.5, trust_env=False)
        if r.status_code == 200:
            names = [str(m.get("name") or "") for m in (r.json().get("models") or [])]
            vision_pref = ("vl", "vision", "llava", "minicpm", "qwen2.5vl", "qwen3-vl", "internvl", "gemma3")
            chosen = explicit_model if (explicit_model and explicit_model in names) else next(
                (n for n in names if any(k in n.lower() for k in vision_pref)),
                names[0] if names else "",
            )
            if chosen:
                return {"provider": "ollama", "base_url": ollama_url, "model": chosen}
    except Exception:
        pass

    # Probe OpenAI-compatible local servers (LM Studio 1234 / vLLM 8000)
    for port in (1234, 8000):
        url = f"http://127.0.0.1:{port}"
        try:
            r = httpx.get(f"{url}/v1/models", timeout=1.2, trust_env=False)
            if r.status_code == 200:
                items = r.json().get("data") or []
                if items:
                    chosen = explicit_model or str(items[0].get("id") or "")
                    if chosen:
                        return {"provider": "compatible", "base_url": url, "model": chosen}
        except Exception:
            continue

    return None


def _sample_jpegs_b64(media_path: Path, max_frames: int = 3, max_edge: int = 640) -> list[str]:
    frames: list[Any] = []
    if media_path.suffix.lower() in VIDEO_EXTS:
        cap = cv2.VideoCapture(str(media_path))
        if not cap.isOpened():
            return []
        try:
            total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            fracs = (0.20, 0.50, 0.80)[:max_frames]
            idxs = [max(0, int(total * f)) for f in fracs] if total > 4 else [0]
            for idx in idxs:
                cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
                ok, fr = cap.read()
                if ok and fr is not None:
                    frames.append(fr)
        finally:
            cap.release()
    else:
        import numpy as np
        raw = np.fromfile(str(media_path), dtype=np.uint8)
        bgr = cv2.imdecode(raw, cv2.IMREAD_COLOR)
        if bgr is not None:
            frames.append(bgr)

    out: list[str] = []
    for bgr in frames:
        h, w = bgr.shape[:2]
        scale = min(1.0, max_edge / max(h, w, 1))
        if scale < 1.0:
            bgr = cv2.resize(bgr, (max(1, int(w * scale)), max(1, int(h * scale))), interpolation=cv2.INTER_AREA)
        ok, buf = cv2.imencode(".jpg", bgr, [int(cv2.IMWRITE_JPEG_QUALITY), 82])
        if ok:
            out.append(base64.b64encode(buf.tobytes()).decode("ascii"))
    return out


def _parse_json_response(text: str) -> dict[str, Any]:
    raw = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", raw, flags=re.S)
    if fence:
        raw = fence.group(1)
    else:
        s, e = raw.find("{"), raw.rfind("}")
        if s != -1 and e > s:
            raw = raw[s : e + 1]
    return json.loads(raw)


def _build_vlm_prompt(target_scene: str, subject_mode: SubjectMode) -> str:
    scene_rule = (
        f"背景环境必须明确符合目标场景「{target_scene}」（如要求客厅则必须可见客厅沙发/茶几/居家客厅结构，"
        f"要求农村泥土地则必须可见真实乡村泥土/砖瓦院子或乡间土路；白墙/摄影棚/不相关场景一律判 scene_match=false）。"
        if target_scene.strip()
        else "准确识别画面的真实背景环境填入 detected_scene，并将 scene_match 设为 true。"
    )
    if subject_mode == "dance_strict":
        subject_rule = "人物为单人年轻女性，正面或微侧清晰露脸（无贴纸/大字/马赛克挡脸），正在做单人舞蹈或手势舞动作。"
    elif subject_mode == "outfit_carousel":
        subject_rule = "人物为单人年轻女性，展示流行时尚穿搭/OOTD/身材线条，画面干净高质量，无杂乱大面积文字水印。"
    else:
        subject_rule = (
            "题材广泛不局限舞蹈：只要是单人年轻女性、清晰露脸（无贴纸/大字/马赛克挡脸）、"
            "属于流行穿搭展示/OOTD/秀身材/变装/舞蹈/日常氛围感随拍且画质清晰即可判 subject_ok=true。"
        )
    return (
        f"你是高精度短视频与图文素材视觉审核员。请根据画面严格判断：\n"
        f"1) 人物与题材：{subject_rule}\n"
        f"2) 背景场景：{scene_rule}\n"
        "仅输出合法 JSON，字段必须包含：\n"
        '{"scene_match": true/false, "detected_scene": "简短准确背景描述", '
        '"subject_ok": true/false, "face_clear_no_sticker": true/false, '
        '"content_category": "穿搭展示|秀身材|舞蹈|变装|日常随拍|其他", '
        '"outfit_tags": ["穿搭关键词1", "穿搭关键词2"], '
        '"visual_quality_score": 1-10整数, "reason": "一句话判断理由"}'
    )


def verify_media_with_vlm(
    media_path: Path | str,
    *,
    target_scene: str = "",
    subject_mode: SubjectMode = "broad_showcase",
    min_quality_score: int = 6,
    vlm_base_url: str | None = None,
    vlm_model: str | None = None,
    vlm_provider: str | None = None,
    timeout: float = 90.0,
) -> dict[str, Any]:
    """Run local small vision model to verify background scene, broad subject, and outfit tags."""
    path = Path(media_path)
    if not path.is_file():
        return {"used": False, "passed": False, "reason": f"文件不存在: {path}"}

    cfg = discover_local_vlm(base_url=vlm_base_url, model=vlm_model, provider=vlm_provider)
    if not cfg:
        return {"used": False, "passed": True, "reason": "local_vlm_offline"}

    imgs = _sample_jpegs_b64(path, max_frames=3)
    if not imgs:
        return {"used": False, "passed": False, "reason": "无法抽取画面帧"}

    prompt = _build_vlm_prompt(target_scene, subject_mode)
    prov = cfg["provider"]
    url = cfg["base_url"]
    model = cfg["model"]

    try:
        with httpx.Client(timeout=timeout, trust_env=False) as client:
            if prov == "ollama":
                resp = client.post(
                    f"{url}/api/chat",
                    json={
                        "model": model,
                        "stream": False,
                        "format": "json",
                        "messages": [{"role": "user", "content": prompt, "images": imgs}],
                    },
                )
                resp.raise_for_status()
                raw_text = (resp.json().get("message") or {}).get("content") or ""
            else:
                endpoint = f"{url}/chat/completions" if url.endswith("/v1") else f"{url}/v1/chat/completions"
                content: list[dict[str, Any]] = [{"type": "text", "text": prompt}]
                for b64 in imgs:
                    content.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}})
                resp = client.post(
                    endpoint,
                    json={"model": model, "temperature": 0.1, "messages": [{"role": "user", "content": content}]},
                )
                resp.raise_for_status()
                choices = resp.json().get("choices") or []
                raw_text = ((choices[0].get("message") or {}).get("content") or "") if choices else ""

        parsed = _parse_json_response(raw_text)
        scene_ok = bool(parsed.get("scene_match", True)) if target_scene.strip() else True
        subject_ok = bool(parsed.get("subject_ok", False))
        face_ok = bool(parsed.get("face_clear_no_sticker", True)) if subject_mode != "outfit_carousel" else True
        qscore = int(parsed.get("visual_quality_score") or 0)
        passed = scene_ok and subject_ok and face_ok and (qscore >= min_quality_score)

        fail_reasons: list[str] = []
        if target_scene.strip() and not scene_ok:
            fail_reasons.append(f"背景场景不符目标「{target_scene}」（识别为：{parsed.get('detected_scene', '未知')}）")
        if not subject_ok:
            fail_reasons.append("人物/题材不符合要求")
        if not face_ok:
            fail_reasons.append("检测到贴纸/遮脸/人脸不清晰")
        if qscore < min_quality_score:
            fail_reasons.append(f"画质构图评分过低 ({qscore}/{min_quality_score})")

        return {
            "used": True,
            "model": f"{prov}:{model}",
            "passed": passed,
            "scene_match": scene_ok,
            "detected_scene": str(parsed.get("detected_scene") or ""),
            "subject_ok": subject_ok,
            "face_clear_no_sticker": face_ok,
            "content_category": str(parsed.get("content_category") or ""),
            "outfit_tags": list(parsed.get("outfit_tags") or []),
            "visual_quality_score": qscore,
            "reason": "；".join(fail_reasons) if fail_reasons else str(parsed.get("reason") or "通过"),
        }
    except Exception as exc:
        return {"used": False, "passed": True, "reason": f"vlm_error:{type(exc).__name__}"}
