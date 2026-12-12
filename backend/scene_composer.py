"""Copyright-safe reference blueprint extraction & Scene-First complex scene composer.

Designed for local small vision / video-prompt reverse models (Ollama or OpenAI-compatible
endpoints) with a zero-dependency pure-CPU OpenCV photographic fallback:
1. Extract ONLY non-copyrightable structural parameters (shot scale, camera angle,
   lighting direction, color temperature, pose rhythm, original scene atmosphere).
   Third-party reference pixels/faces are NEVER passed to downstream image editing.
2. Generate an original empty complex scene plate (zero people, high spatial accuracy).
3. Inject our own Character Passport into the empty scene plate with matched lighting
   direction and ambient occlusion, then enforce Clean Still Gate before any video spend.
"""
from __future__ import annotations

import base64
import json
import os
import re
from pathlib import Path
from typing import Any, Callable

import cv2
import httpx
import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from .realism_post import polish_image_realism
from .workflow_runner import APPS, WorkflowRunner

VIDEO_EXTS = {".mp4", ".mov", ".mkv", ".webm", ".avi"}

DEIDENTIFY_SYSTEM_PROMPT = (
    "你是专业摄影与分镜拆解助手。请分析输入参考画面，仅提取不受版权保护的抽象摄影与构图参数，"
    "严禁描述任何真实人物姓名、网红/明星特征、水印文字、商标Logo或具体可识别的私人房间细节。"
    "你必须重新构思一个100%原创的同氛围空场景概念（original_scene_concept），确保与原图背景视觉完全不同。"
    "仅输出合法 JSON，字段必须包含："
    "shot_scale（景别：特写/近景/中景/七分身/全身）, "
    "camera_angle（机位与焦段：如平视35mm微单街拍/微仰拍85mm浅景深）, "
    "lighting_direction（主光方向与轮廓光：如左侧45度柔和窗光/右侧暖光轮廓逆光）, "
    "color_temp（色温与影调：如冷蓝夜色配暖黄路灯/柔和暖日光）, "
    "pose_action（防穿帮安全姿态，避免悬空复杂手指动作，如单手轻搭栏杆微侧身回眸/手捧咖啡杯自然微笑）, "
    "original_scene_concept（100%原创重新设计的复杂空景描述，不含人物）, "
    "motion_beat_hint（适合3-5秒短镜头的克制微动作与缓运镜描述）。"
)


class ReferenceBlueprint(BaseModel):
    model_config = ConfigDict(extra="ignore")
    shot_scale: str = Field("七分身中景", max_length=120)
    camera_angle: str = Field("平视自然手机微单抓拍视角，柔和浅景深", max_length=200)
    lighting_direction: str = Field("左侧45度柔和自然主光，面部与发丝带自然层次过渡", max_length=240)
    color_temp: str = Field("自然中性偏暖真实胶片影调", max_length=160)
    pose_action: str = Field("自然放松站姿，一手轻插兜或轻搭栏杆，微微侧身面向镜头自然微笑", max_length=240)
    original_scene_concept: str = Field("现代都市临窗咖啡馆或林荫街角，层次丰富的虚化前景与背景环境", max_length=400)
    motion_beat_hint: str = Field("镜头极轻微缓推，微风轻拂发丝，人物自然呼吸眨眼并缓缓转向镜头微笑", max_length=300)
    extractor: str = Field("opencv_fallback", max_length=64)
    source_kind: str = Field("image", max_length=16)


def _load_sample_bgr(media_path: Path) -> tuple[np.ndarray, str]:
    if not media_path.is_file():
        raise FileNotFoundError(f"参考素材不存在: {media_path}")
    if media_path.suffix.lower() in VIDEO_EXTS:
        cap = cv2.VideoCapture(str(media_path))
        if not cap.isOpened():
            raise ValueError(f"无法打开参考视频: {media_path}")
        try:
            total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            if total > 2:
                cap.set(cv2.CAP_PROP_POS_FRAMES, total // 2)
            ok, frame = cap.read()
            if not ok or frame is None:
                cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                ok, frame = cap.read()
            if not ok or frame is None:
                raise ValueError(f"无法读取参考视频帧: {media_path}")
            return frame, "video"
        finally:
            cap.release()
    raw = np.fromfile(str(media_path), dtype=np.uint8)
    bgr = cv2.imdecode(raw, cv2.IMREAD_COLOR)
    if bgr is None:
        raise ValueError(f"无法解码参考图片: {media_path}")
    return bgr, "image"


def _encode_bgr_jpeg_b64(bgr: np.ndarray, max_edge: int = 768) -> str:
    h, w = bgr.shape[:2]
    scale = min(1.0, max_edge / max(h, w, 1))
    if scale < 1.0:
        bgr = cv2.resize(bgr, (max(1, int(w * scale)), max(1, int(h * scale))), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", bgr, [int(cv2.IMWRITE_JPEG_QUALITY), 85])
    if not ok:
        raise RuntimeError("参考帧 JPEG 编码失败")
    return base64.b64encode(buf.tobytes()).decode("ascii")


def _extract_json_block(text: str) -> dict[str, Any]:
    raw = text.strip()
    fence = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", raw, flags=re.S)
    if fence:
        raw = fence.group(1)
    else:
        start = raw.find("{")
        end = raw.rfind("}")
        if start != -1 and end > start:
            raw = raw[start : end + 1]
    return json.loads(raw)


def _opencv_blueprint_fallback(bgr: np.ndarray, source_kind: str) -> ReferenceBlueprint:
    h, w = bgr.shape[:2]
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY).astype(np.float32)
    mean_luma = float(gray.mean())
    left_luma = float(gray[:, : max(1, w // 2)].mean())
    right_luma = float(gray[:, max(1, w // 2) :].mean())
    top_luma = float(gray[: max(1, h // 2), :].mean())

    b_mean, g_mean, r_mean = [float(bgr[:, :, i].mean()) for i in range(3)]
    warmth = r_mean - b_mean

    if left_luma - right_luma > 14:
        light_dir = "左侧45度柔和主光，右侧保留自然暗部轮廓与反射补光"
    elif right_luma - left_luma > 14:
        light_dir = "右侧45度柔和主光，左侧保留自然暗部层次与柔和轮廓光"
    elif top_luma > mean_luma + 18:
        light_dir = "上方自然天光与柔和漫射环境光，发丝顶光清晰"
    else:
        light_dir = "均匀柔和漫射环境光，保留自然立体明暗过渡"

    if mean_luma < 85:
        if warmth > 12:
            color_temp = "暗调暖光夜景氛围，低饱和电影感明暗对比"
            scene_concept = "夜晚都市暖色霓虹与玻璃橱窗街角，微湿路面倒映散景灯光，无行人杂乱干扰"
        else:
            color_temp = "冷调蓝调夜色氛围，清冷高反差都市光影"
            scene_concept = "蓝调时刻城市天桥或临江步道，远处冷暖交织的城市虚化灯光背景"
    elif warmth > 15:
        color_temp = "午后暖阳金色胶片影调，自然通透暖色调"
        scene_concept = "午后斜阳洒入的欧式复古临窗咖啡馆木质吧台与绿植窗景"
    elif warmth < -10:
        color_temp = "清透冷调日系胶片影调，干净低饱和自然光"
        scene_concept = "阴天微风下的海滨木栈道或极简美术馆落地窗走廊"
    else:
        color_temp = "自然真实日常色温，原相机直出干净影调"
        scene_concept = "阳光斑驳的城市林荫街道转角，质感砖墙与柔和浅景深街景"

    shot_scale = "竖屏七分身或全身中景" if h >= w else "电影感中近景"
    return ReferenceBlueprint(
        shot_scale=shot_scale,
        camera_angle="平视35mm自然手持抓拍视角，柔和自然浅景深",
        lighting_direction=light_dir,
        color_temp=color_temp,
        pose_action="自然放松站姿或微倚栏杆，单手轻插兜或轻提挎包，避免复杂悬空手势，眼神自然望向镜头",
        original_scene_concept=scene_concept,
        motion_beat_hint="极轻微自然呼吸与发丝微动，人物缓缓转头露出自然浅笑，镜头平滑微推",
        extractor="opencv_fallback",
        source_kind=source_kind,
    )


def _call_local_vlm(
    img_b64: str,
    *,
    base_url: str,
    model: str,
    provider: str = "ollama",
    api_key: str = "",
    timeout: float = 45.0,
) -> dict[str, Any]:
    url = base_url.rstrip("/")
    headers = {"Content-Type": "application/json"}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    with httpx.Client(timeout=timeout, trust_env=False) as client:
        if provider == "ollama":
            payload = {
                "model": model,
                "stream": False,
                "format": "json",
                "messages": [
                    {"role": "system", "content": DEIDENTIFY_SYSTEM_PROMPT},
                    {
                        "role": "user",
                        "content": "请按要求仅提取去侵权摄影与光影蓝图 JSON，并原创构思一个不同的高质感空景。",
                        "images": [img_b64],
                    },
                ],
            }
            resp = client.post(f"{url}/api/chat", json=payload, headers=headers)
            resp.raise_for_status()
            content = (resp.json().get("message") or {}).get("content") or ""
        else:
            endpoint = f"{url}/chat/completions" if url.endswith("/v1") else f"{url}/v1/chat/completions"
            payload = {
                "model": model,
                "temperature": 0.3,
                "messages": [
                    {"role": "system", "content": DEIDENTIFY_SYSTEM_PROMPT},
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": "请仅输出去侵权结构化 JSON 蓝图。"},
                            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{img_b64}"}},
                        ],
                    },
                ],
            }
            resp = client.post(endpoint, json=payload, headers=headers)
            resp.raise_for_status()
            choices = resp.json().get("choices") or []
            content = ((choices[0].get("message") or {}).get("content") or "") if choices else ""
    return _extract_json_block(content)


def extract_reference_blueprint(
    ref_media: Path | str,
    *,
    vlm_base_url: str | None = None,
    vlm_model: str | None = None,
    provider: str | None = None,
    api_key: str = "",
) -> ReferenceBlueprint:
    """Extract a copyright-safe photography/lighting/pose blueprint from an image or video.

    Uses the user's local small vision / reverse model when configured (via explicit args
    or LOCAL_VLM_URL + LOCAL_VLM_MODEL env vars), and falls back cleanly to pure-CPU
    OpenCV photographic analysis when offline.
    """
    media = Path(ref_media)
    bgr, source_kind = _load_sample_bgr(media)

    base_url = (vlm_base_url or os.environ.get("LOCAL_VLM_URL", "")).strip()
    model = (vlm_model or os.environ.get("LOCAL_VLM_MODEL", "")).strip()
    prov = (provider or os.environ.get("LOCAL_VLM_PROVIDER", "ollama")).strip().lower()

    if base_url and model:
        try:
            img_b64 = _encode_bgr_jpeg_b64(bgr)
            parsed = _call_local_vlm(
                img_b64,
                base_url=base_url,
                model=model,
                provider=prov,
                api_key=api_key,
            )
            parsed["extractor"] = f"local_vlm:{prov}:{model}"
            parsed["source_kind"] = source_kind
            return ReferenceBlueprint.model_validate(parsed)
        except Exception:
            pass

    return _opencv_blueprint_fallback(bgr, source_kind=source_kind)


def compile_original_prompts(
    blueprint: ReferenceBlueprint,
    *,
    outfit_desc: str = "",
    allow_complex_motion: bool = False,
) -> dict[str, str]:
    """Compile zero-copyright-pixel prompts for Empty Scene Plate -> Character Merge -> 5s I2V."""
    empty_scene_prompt = (
        f"空场景实拍照片，画面中完全没有任何人物或路人。场景：{blueprint.original_scene_concept}。"
        f"机位与构图：{blueprint.camera_angle}，预留清晰自然的地面与主体站位空间。"
        f"光线：{blueprint.lighting_direction}，影调：{blueprint.color_temp}。"
        "真实微单原相机直出质感，准确空间透视与物理反射，无文字水印，无塑料CGI感。"
    )

    outfit_clause = f"保持穿搭风格自然贴合（{outfit_desc}），" if outfit_desc.strip() else "保持图1人物原有服装穿搭与身材比例完全一致，"
    character_merge_prompt = (
        f"将图1中的女性人物自然融入图2的原创空场景中，严格保持图1人物五官长相、发型与骨相100%一致。"
        f"{outfit_clause}景别：{blueprint.shot_scale}，姿势：{blueprint.pose_action}。"
        f"严格匹配图2环境的光源方向（{blueprint.lighting_direction}）与色温（{blueprint.color_temp}），"
        "在人物边缘生成真实环境轮廓光与脚部/身体自然接触阴影（ambient occlusion），绝不出现贴图浮空感。"
        "真实皮肤毛孔肌理、自然眼神反光、自然手部比例，手机/微单原相机直出，无AI磨皮塑料感。"
    )

    if allow_complex_motion:
        short_i2v_prompt = (
            f"image0: 人物处于真实自然光影场景中。严格锁死人物五官与背景空间稳定不畸变，"
            f"{blueprint.motion_beat_hint}，节奏流畅自然，真实摄影机轻微手持呼吸感。"
        )
    else:
        short_i2v_prompt = (
            f"image0: 人物处于复杂真实场景中。严格保持人物五官、手部结构与复杂背景建筑透视完全稳定不动摇，"
            f"仅执行克制真实的微动作：{blueprint.motion_beat_hint}。避免大幅度挥手或剧烈转身，真实电影实拍质感。"
        )

    return {
        "empty_scene_prompt": empty_scene_prompt,
        "character_merge_prompt": character_merge_prompt,
        "short_i2v_prompt": short_i2v_prompt,
    }


def compose_complex_scene(
    character_image: Path | str,
    blueprint: ReferenceBlueprint,
    *,
    out_dir: Path | str,
    scene_plate_path: Path | str | None = None,
    outfit_desc: str = "",
    runner: WorkflowRunner | None = None,
    min_face_sim: float = 0.45,
    max_ai_prob: float = 0.55,
    use_local_onnx: bool = True,
    max_retries: int = 1,
    polish_output: bool = True,
    audit_fn: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Execute Scene-First Compositing + Clean Still Gate (fails fast before video spend)."""
    char_path = Path(character_image)
    if not char_path.is_file():
        raise FileNotFoundError(f"角色护照图不存在: {char_path}")

    if audit_fn is None:
        from .ai_realism_gate import audit_realism
        audit_fn = audit_realism

    wf = runner or WorkflowRunner()
    work = Path(out_dir)
    work.mkdir(parents=True, exist_ok=True)
    prompts = compile_original_prompts(blueprint, outfit_desc=outfit_desc)

    total_points = 0.0
    task_ids: list[str] = []
    plate_path = Path(scene_plate_path) if scene_plate_path else (work / "01_empty_scene_plate.png")

    with httpx.Client(timeout=240, trust_env=False) as client:
        # Stage A: Generate original empty scene plate if none provided
        if not plate_path.is_file():
            plate_tid = wf.submit(
                client,
                APPS["character"],
                wf.build_empty_scene_nodes(prompts["empty_scene_prompt"]),
                instance_type="default",
            )
            task_ids.append(plate_tid)
            plate_res = wf.poll_and_download(client, plate_tid, plate_path)
            total_points += float(plate_res.get("charged_points") or 0.0)

        char_url = wf.upload(client, wf.prepare_upload_image(char_path))
        plate_url = wf.upload(client, wf.prepare_upload_image(plate_path))

        # Stage B + C: Character injection into empty plate + Clean Still Gate
        best: dict[str, Any] | None = None
        best_score = -1.0
        attempts: list[dict[str, Any]] = []

        for attempt in range(1, max(0, max_retries) + 2):
            merged_path = work / f"02_scene_composed_try{attempt}.png"
            merge_prompt = prompts["character_merge_prompt"]
            if attempt > 1:
                merge_prompt += " 严格保持原人物面部清晰无变形，双手自然遮挡或垂放不畸形，加强真实皮肤纹理与环境接触阴影。"
            nodes = wf.build_scene_dual_nodes(char_url, plate_url, merge_prompt)
            tid = wf.submit(client, APPS["scene_dual"], nodes, instance_type="default")
            task_ids.append(tid)
            res = wf.poll_and_download(client, tid, merged_path)
            pts = float(res.get("charged_points") or 0.0)
            total_points += pts

            if polish_output and merged_path.is_file():
                polish_image_realism(merged_path, merged_path)

            audit = audit_fn(
                merged_path,
                anchor_path=char_path,
                max_ai_prob=max_ai_prob,
                min_face_sim=min_face_sim,
                use_local_onnx=use_local_onnx,
                use_sightengine=False,
            )
            score = float(audit.get("realism_score") or 0.0)
            record = {
                "attempt": attempt,
                "task_id": tid,
                "output_path": str(merged_path),
                "charged_points": round(pts, 2),
                "audit": audit,
            }
            attempts.append(record)
            if score > best_score:
                best_score = score
                best = record
            if audit.get("passed"):
                break

    chosen = best or attempts[-1]
    approved = bool((chosen.get("audit") or {}).get("passed"))
    return {
        "approved_for_video": approved,
        "output_path": chosen["output_path"],
        "scene_plate_path": str(plate_path),
        "blueprint": blueprint.model_dump(),
        "prompts": prompts,
        "charged_points": round(total_points, 2),
        "task_ids": task_ids,
        "attempts": attempts,
    }
