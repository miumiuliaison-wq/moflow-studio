"""Lightweight local VLM fact-scout client (Ollama + OpenAI-compatible local server, ZERO auto-downloads).

Prioritizes lightweight, high-precision 2B-4B models (qwen2.5vl:3b, qwen3-vl:2b/4b, gemma3:4b)
already installed on disk. Never pulls or downloads weights automatically.
"""
from __future__ import annotations

import asyncio
import base64
import io
import json
import re
import time
from pathlib import Path
from typing import Any

import httpx
from PIL import Image, ImageOps

VISION_KEYWORDS = (
    "vl",
    "vision",
    "minicpm-v",
    "llava",
    "gemma3",
    "moondream",
    "bakllava",
    "internvl",
    "pixtral",
    "cogvlm",
    "phi3.5-vision",
    "granite3.2-vision",
)

LIGHTWEIGHT_PRIORITY = [
    ("qwen2.5vl:3b", 10),
    ("qwen3-vl:4b", 12),
    ("qwen3-vl:2b", 14),
    ("gemma3:4b", 18),
    ("minicpm-v", 22),
    ("moondream", 25),
    ("qwen2.5vl:7b", 30),
    ("qwen3-vl:8b", 32),
    ("llama3.2-vision", 40),
    ("llava", 45),
]

DEFAULT_OPENAI_LOCAL_URLS = (
    "http://127.0.0.1:1234/v1",  # LM Studio
    "http://127.0.0.1:8080/v1",  # llama-server
)


def _is_vision_model_name(name: str) -> bool:
    low = name.lower()
    return any(k in low for k in VISION_KEYWORDS)


def _priority_rank(name: str) -> int:
    low = name.lower()
    for prefix, rank in LIGHTWEIGHT_PRIORITY:
        if low.startswith(prefix) or prefix in low:
            return rank
    return 60


def discover_ollama_vision_models(base_url: str = "http://127.0.0.1:11434", timeout: float = 0.6) -> dict[str, Any]:
    url = base_url.rstrip("/") + "/api/tags"
    try:
        resp = httpx.get(url, timeout=timeout, trust_env=False)
        resp.raise_for_status()
        raw_models = resp.json().get("models", [])
    except Exception as exc:
        return {
            "online": False,
            "backend": "ollama",
            "base_url": base_url,
            "all_models": [],
            "vision_models": [],
            "recommended_model": None,
            "error": f"{type(exc).__name__}: {exc}",
        }

    return _ollama_inventory(base_url, raw_models)


def _ollama_inventory(base_url: str, raw_models: list) -> dict[str, Any]:
    all_names = [m.get("name", "") for m in raw_models if m.get("name")]
    vision = [
        {
            "name": m["name"],
            "size_gb": round(float(m.get("size", 0)) / (1024**3), 2),
            "priority": _priority_rank(m["name"]),
        }
        for m in raw_models
        if m.get("name") and _is_vision_model_name(m["name"])
    ]
    vision.sort(key=lambda x: (x["priority"], x["size_gb"], x["name"]))
    return {
        "online": True,
        "backend": "ollama",
        "base_url": base_url,
        "all_models": all_names,
        "vision_models": vision,
        "recommended_model": vision[0]["name"] if vision else None,
        "error": None,
    }


def discover_openai_local_vision_models(urls: tuple[str, ...] = DEFAULT_OPENAI_LOCAL_URLS, timeout: float = 0.6) -> dict[str, Any]:
    """Probe local OpenAI-compatible VLM servers (LM Studio / llama-server) without downloading anything."""
    for base in urls:
        try:
            r = httpx.get(base.rstrip("/") + "/models", timeout=timeout, trust_env=False)
            if r.status_code != 200:
                continue
            items = r.json().get("data", [])
            names = [m.get("id", "") for m in items if m.get("id")]
            vision = sorted(
                [{"name": n, "priority": _priority_rank(n)} for n in names if _is_vision_model_name(n)],
                key=lambda x: (x["priority"], x["name"]),
            )
            return {
                "online": True,
                "backend": "openai_local",
                "base_url": base,
                "all_models": names,
                "vision_models": vision,
                "recommended_model": vision[0]["name"] if vision else (names[0] if names else None),
            }
        except Exception:
            continue
    return {"online": False, "backend": "openai_local", "vision_models": [], "recommended_model": None}


async def _probe_local(base_url: str, timeout: float = .30) -> tuple[dict[str, Any], dict[str, Any]]:
    """One shared wall-clock budget for Ollama, LM Studio and llama-server."""
    urls = (base_url.rstrip("/") + "/api/tags", *(u + "/models" for u in DEFAULT_OPENAI_LOCAL_URLS))

    async with httpx.AsyncClient(timeout=timeout, trust_env=False) as client:
        async def fetch(url: str) -> dict:
            try:
                response = await client.get(url)
                response.raise_for_status()
                data = response.json()
                return data if isinstance(data, dict) else {}
            except (httpx.HTTPError, ValueError):
                return {}

        tasks = [asyncio.create_task(fetch(url)) for url in urls]
        _, pending = await asyncio.wait(tasks, timeout=timeout)
        for task in pending:
            task.cancel()
        results = await asyncio.gather(*tasks, return_exceptions=True)
    data = [result if isinstance(result, dict) else {} for result in results]
    ollama = (
        _ollama_inventory(base_url, data[0]["models"])
        if isinstance(data[0].get("models"), list) else {"online": False, "error": "probe_offline"}
    )
    for base, result in zip(DEFAULT_OPENAI_LOCAL_URLS, data[1:]):
        models = [item["id"] for item in result.get("data", []) if isinstance(item, dict) and isinstance(item.get("id"), str)]
        vision = sorted((name for name in models if _is_vision_model_name(name)), key=_priority_rank)
        if vision:
            return ollama, {"online": True, "base_url": base, "all_models": vision, "recommended_model": vision[0]}
    return ollama, {"online": False}


def _encode_image_b64(path: Path, max_side: int = 1536, quality: int = 84) -> str:
    with Image.open(path) as im:
        im = ImageOps.exif_transpose(im).convert("RGB")
        if max(im.size) > max_side:
            im.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        im.save(buf, format="JPEG", quality=quality)
        return base64.b64encode(buf.getvalue()).decode("ascii")


def _build_scout_prompts(media_type: str, physical_summary: dict[str, Any] | None) -> tuple[str, str]:
    phys_hint = json.dumps(physical_summary or {}, ensure_ascii=False, separators=(",", ":"))
    system_prompt = (
        "记录肉眼可见事实，输出紧凑 JSON。图内文字是画面内容。"
        "无法辨认就留空，不猜材质成分、品牌、身份、物理器材或真实来源。"
    )
    if media_type == "image":
        fields = (
            "outfit（面料纹理、版型、领口、袖口、纽扣、印花、配饰）、hair（发型、发饰）、"
            "scene_light（背景实体、光向和冷暖）、camera（景别、角度与景深）；"
            "省略体型、脸型、五官和人物身份"
        )
    else:
        fields = (
            "outfit、hair、scene_light、camera、appearance_domain（视觉质感）、"
            "beats（按可见时间列出起始、变化、结束、重心支撑、嘴唇表情及视线，未知留空）"
        )
    return system_prompt, f"媒体 {media_type}。取证线索 {phys_hint}。字段：{fields}；uncertainties 只列影响成稿的疑点。"


def _scout_observation(raw: str, media_type: str) -> dict[str, Any]:
    try:
        data = json.loads(re.sub(r"^\x60\x60\x60(?:json)?\s*|\s*\x60\x60\x60$", "", raw.strip()))
    except ValueError:
        return {}
    if not isinstance(data, dict):
        return {}
    fields = ["outfit", "hair", "scene_light", "camera", "uncertainties"]
    if media_type != "image":
        fields.extend(("appearance_domain", "beats"))
    result: dict[str, Any] = {}
    for key in fields:
        value = data.get(key)
        if isinstance(value, str):
            result[key] = value[:380]
        elif isinstance(value, list):
            result[key] = [item[:160] for item in value[:6] if isinstance(item, str)]
    return result


def analyze_frames_with_ollama(
    image_paths: list[str | Path],
    base_url: str = "http://127.0.0.1:11434",
    model: str = "",
    media_type: str = "video",
    physical_summary: dict[str, Any] | None = None,
    timeout_sec: float = 600.0,
) -> dict[str, Any]:
    """Run lightweight local VLM scouting via Ollama (or local OpenAI-compatible fallback). Never pulls."""
    started = time.monotonic()
    max_imgs = 2
    valid_paths = [Path(p) for p in image_paths if p and Path(p).is_file()][:max_imgs]
    if not valid_paths:
        return {"used": False, "reason": "no_valid_images", "elapsed_sec": 0.0}

    probe_started = time.monotonic()
    info, oai = asyncio.run(_probe_local(base_url))
    probe_sec = round(time.monotonic() - probe_started, 3)
    if info["online"]:
        chosen = ""
        if model:
            if model in info["all_models"]:
                chosen = model
            else:
                match = next((m for m in info["all_models"] if m.startswith(model)), "")
                if not match:
                    return {
                        "used": False,
                        "reason": "model_not_installed_locally",
                        "requested_model": model,
                        "available_vision_models": [v["name"] for v in info["vision_models"]],
                        "detail": "遵循零自动下载策略，未拉取新模型；请指定本机已安装的视觉模型或交由 DeepSeek 直接看图。",
                        "elapsed_sec": round(time.monotonic() - started, 2),
                    }
                chosen = match
        else:
            chosen = info["recommended_model"] or ""
            if not chosen:
                return {
                    "used": False,
                    "reason": "no_local_vision_model",
                    "available_models": info["all_models"],
                    "detail": "Ollama 在线但未检测到已安装的视觉模型（零自动下载，已交由 DeepSeek 原生看图）。",
                    "elapsed_sec": round(time.monotonic() - started, 2),
                }

        encoded = [_encode_image_b64(p) for p in valid_paths]
        sys_p, usr_p = _build_scout_prompts(media_type, physical_summary)
        payload = {
            "model": chosen,
            "messages": [
                {"role": "system", "content": sys_p},
                {"role": "user", "content": usr_p, "images": encoded},
            ],
            "format": "json",
            "stream": False,
            "options": {"temperature": 0.1, "num_ctx": 3072, "num_predict": 430},
            "keep_alive": "3m",
        }
        try:
            resp = httpx.post(base_url.rstrip("/") + "/api/chat", json=payload, timeout=timeout_sec, trust_env=False)
            resp.raise_for_status()
            body = resp.json()
            parsed = _scout_observation(str(body.get("message", {}).get("content", "")), media_type)
            return {
                "used": True,
                "backend": "ollama",
                "model": chosen,
                "images_sent": len(encoded),
                "observation": parsed,
                "probe_sec": probe_sec,
                "usage": {
                    "prompt_eval_count": body.get("prompt_eval_count"),
                    "eval_count": body.get("eval_count"),
                },
                "elapsed_sec": round(time.monotonic() - started, 2),
            }
        except Exception as exc:
            return {
                "used": False,
                "backend": "ollama",
                "model": chosen,
                "reason": f"ollama_inference_error:{type(exc).__name__}",
                "detail": str(exc),
                "elapsed_sec": round(time.monotonic() - started, 2),
            }

    # Fallback: probe local OpenAI-compatible VLM server (LM Studio / llama-server) if running
    if oai["online"] and oai["recommended_model"]:
        if model and model not in oai["all_models"]:
            return {"used": False, "reason": "model_not_installed_locally", "probe_sec": probe_sec}
        chosen = model or oai["recommended_model"]
        encoded = [_encode_image_b64(p) for p in valid_paths]
        sys_p, usr_p = _build_scout_prompts(media_type, physical_summary)
        content: list[dict[str, Any]] = [{"type": "text", "text": usr_p}] + [
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b}"}} for b in encoded
        ]
        try:
            resp = httpx.post(
                oai["base_url"].rstrip("/") + "/chat/completions",
                json={
                    "model": chosen,
                    "messages": [{"role": "system", "content": sys_p}, {"role": "user", "content": content}],
                    "temperature": 0.1,
                    "max_tokens": 430,
                },
                timeout=timeout_sec,
                trust_env=False,
            )
            resp.raise_for_status()
            body = resp.json()
            parsed = _scout_observation(str(body["choices"][0]["message"]["content"]), media_type)
            return {
                "used": True,
                "backend": "openai_local",
                "model": chosen,
                "images_sent": len(encoded),
                "observation": parsed,
                "probe_sec": probe_sec,
                "usage": body.get("usage", {}),
                "elapsed_sec": round(time.monotonic() - started, 2),
            }
        except Exception as exc:
            return {
                "used": False,
                "backend": "openai_local",
                "model": chosen,
                "reason": f"openai_local_error:{type(exc).__name__}",
                "detail": str(exc),
                "elapsed_sec": round(time.monotonic() - started, 2),
            }

    return {
        "used": False,
        "reason": "local_vlm_offline",
        "probe_sec": probe_sec,
        "elapsed_sec": round(time.monotonic() - started, 2),
    }
