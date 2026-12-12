"""Formulaic 3-Route RunningHub International v2 Runner (dance / daily_i2v / photo_set).

All 6 default apps are verified on https://www.runninghub.ai and consume membership points (0 USD wallet needed):
- 2065651452301078528: Full-body anchor character generation (with Z-Breast-Slider LoRA)
- 2012848202482978818: High-consistency virtual try-on (195.2K runs)
- 1938430896678572034: Flux-Kontext single-image scene/pose/selfie edit (53.9K runs)
- 1938438216678834178: Flux-Kontext dual-image character + scene reference merge (21.0K runs)
- 1950219582398185474: Wan2.2 14B Image-to-Video for daily micro-motions (339.9K runs)
- 2076539122554019842: HD Dance Motion Transfer Plus 48G
"""
from __future__ import annotations
import mimetypes, os, time, zipfile
from datetime import datetime
from pathlib import Path
from typing import Any
import httpx
from .core import SecretVault
from .memory_store import MemoryStore

SITE = "https://www.runninghub.ai"

APPS = {
    "character": "2065651452301078528",
    "qwen21_edit": "2102758266219864065",
    "dress": "2021150820246495234",
    "dress_legacy": "2012848202482978818",
    "scene_single": "1938430896678572034",
    "scene_dual": "1938438216678834178",
    "daily_i2v": "2086109153915162626",
    "daily_i2v_wan": "1950219582398185474",
    "video_edit_h3": "2085254849725251585",
    "dance": "2076539122554019842",
    "dance_fast2066": "2066908863349215233",
    "dance_scail2": "2076665141367066626",
}


class WorkflowRunner:
    """Executes multi-step formulaic content recipes on RunningHub v2 OpenAPI."""

    def __init__(self, api_key: str | None = None, memory: MemoryStore | None = None):
        self._api_key = (api_key or os.environ.get("RUNNINGHUB_API_KEY", "")).strip()
        self.memory = memory or MemoryStore()

    def get_key(self) -> str:
        if not self._api_key:
            self._api_key = SecretVault().get("runninghub").strip()
        if not self._api_key:
            raise RuntimeError("未配置 RunningHub API Key（请在 SecretVault 或 RUNNINGHUB_API_KEY 设置）")
        return self._api_key

    def account_status(self) -> dict[str, Any]:
        key = self.get_key()
        with httpx.Client(timeout=30, trust_env=False) as c:
            r = c.post(f"{SITE}/uc/openapi/accountStatus", json={"apiKey": key}, headers={"Authorization": f"Bearer {key}"})
            r.raise_for_status()
            return r.json().get("data") or {}

    def upload(self, client: httpx.Client, path: Path) -> str:
        key = self.get_key()
        mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        for attempt in range(5):
            try:
                with path.open("rb") as f:
                    r = client.post(
                        f"{SITE}/openapi/v2/media/upload/binary",
                        files={"file": (path.name, f, mime)},
                        headers={"Authorization": f"Bearer {key}"},
                    )
                r.raise_for_status()
                body = r.json()
                if str(body.get("code", "0")) != "0":
                    raise RuntimeError(f"Upload failed: {body}")
                data = body.get("data") or body
                return str(data.get("download_url") or data.get("url") or data.get("fileName") or data)
            except httpx.HTTPError:
                if attempt == 4:
                    raise
                time.sleep(2)
        raise RuntimeError("Upload failed after retries")

    def submit(self, client: httpx.Client, app_id: str, nodes: list[dict[str, str]], instance_type: str = "default") -> str:
        key = self.get_key()
        payload = {"nodeInfoList": nodes, "instanceType": instance_type, "usePersonalQueue": "false"}
        for attempt in range(5):
            try:
                r = client.post(
                    f"{SITE}/openapi/v2/run/ai-app/{app_id}",
                    json=payload,
                    headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                )
                r.raise_for_status()
                body = r.json()
                task_id = body.get("taskId") or (body.get("data") or {}).get("taskId")
                if not task_id:
                    raise RuntimeError(f"Submit failed: {body}")
                return str(task_id)
            except httpx.HTTPError:
                if attempt == 4:
                    raise
                time.sleep(2)
        raise RuntimeError("Submit failed after retries")

    def poll_and_download(self, client: httpx.Client, task_id: str, out_path: Path) -> dict[str, Any]:
        key = self.get_key()
        for _ in range(300):
            try:
                r = client.post(
                    f"{SITE}/openapi/v2/query",
                    json={"taskId": task_id},
                    headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                )
                r.raise_for_status()
                body = r.json()
            except httpx.HTTPError:
                time.sleep(5)
                continue
            state = body.get("status") or (body.get("data") or {}).get("status")
            if state in {"SUCCESS", "COMPLETED"}:
                results = body.get("results") or (body.get("data") or {}).get("results") or []
                if not results:
                    raise RuntimeError(f"任务完成但无产物: {body}")
                url = results[0].get("url") or results[0].get("fileUrl")
                out_type = str(results[0].get("outputType") or "").lower()
                out_path.parent.mkdir(parents=True, exist_ok=True)
                target = out_path.with_suffix(".zip") if (out_type == "zip" or ".zip" in url.lower()) else out_path
                for dl_try in range(5):
                    try:
                        with client.stream("GET", url, follow_redirects=True) as resp:
                            resp.raise_for_status()
                            with target.open("wb") as f:
                                for chunk in resp.iter_bytes(256 * 1024):
                                    f.write(chunk)
                        break
                    except httpx.HTTPError:
                        if dl_try == 4:
                            raise
                        time.sleep(3)
                if target.suffix.lower() == ".zip" and out_path.suffix.lower() != ".zip":
                    with zipfile.ZipFile(target) as zf:
                        media = [n for n in zf.namelist() if Path(n).suffix.lower() in {".mp4", ".mov", ".png", ".jpg", ".jpeg", ".webp"}]
                        if media:
                            out_path.write_bytes(zf.read(media[0]))
                usage = body.get("usage") or {}
                charged = float(usage.get("chargedPoint") or 0)
                return {"task_id": task_id, "output_path": str(out_path), "charged_points": charged, "usage": usage}
            if state in {"FAILED", "FAIL", "CANCELLED"}:
                raise RuntimeError(f"云端任务失败: {body.get('errorMessage') or body.get('failedReason') or state}")
            time.sleep(5)
        raise TimeoutError(f"等待超时: taskId={task_id}")

    # ---- Deterministic node builders (unit-testable without spending points) ----

    @staticmethod
    def build_dress_nodes(char_url: str, outfit_url: str, mode_index: str = "1") -> list[dict[str, str]]:
        """2021150820246495234: 万能换衣 (81=无脸服装图, 76=含人脸模特图, 160=模式 0难穿/1人台模特/2平铺)."""
        return [
            {"nodeId": "81", "fieldName": "image", "fieldValue": outfit_url},
            {"nodeId": "76", "fieldName": "image", "fieldValue": char_url},
            {"nodeId": "160", "fieldName": "index", "fieldValue": str(mode_index)},
        ]

    @staticmethod
    def build_scene_single_nodes(char_url: str, prompt: str, aspect_ratio: str = "9:16 (Slim Vertical)") -> list[dict[str, str]]:
        return [
            {"nodeId": "39", "fieldName": "image", "fieldValue": char_url},
            {"nodeId": "141", "fieldName": "aspect_ratio", "fieldValue": aspect_ratio},
            {"nodeId": "141", "fieldName": "divisible_by", "fieldValue": "64"},
            {"nodeId": "52", "fieldName": "prompt", "fieldValue": prompt},
        ]

    @staticmethod
    def build_scene_dual_nodes(char_url: str, scene_url: str, prompt: str, aspect_ratio: str = "9:16 (Slim Vertical)") -> list[dict[str, str]]:
        return [
            {"nodeId": "153", "fieldName": "image", "fieldValue": char_url},
            {"nodeId": "150", "fieldName": "image", "fieldValue": scene_url},
            {"nodeId": "141", "fieldName": "aspect_ratio", "fieldValue": aspect_ratio},
            {"nodeId": "151", "fieldName": "prompt", "fieldValue": prompt},
        ]

    @staticmethod
    def prepare_upload_image(path: Path | str, max_bytes: int = 900_000, quality: int = 92) -> Path:
        """Compress oversized PNG/WebP images to clean JPEG before uploading to RunningHub."""
        src = Path(path)
        if not src.is_file():
            raise FileNotFoundError(f"待上传图片不存在: {src}")
        if src.suffix.lower() not in {".png", ".webp", ".bmp"} or src.stat().st_size <= max_bytes:
            return src
        from PIL import Image
        out = src.with_name(f"{src.stem}_upload.jpg")
        with Image.open(src) as im:
            im.convert("RGB").save(out, format="JPEG", quality=quality, optimize=True)
        return out

    @staticmethod
    def build_qwen21_edit_nodes(
        image_url: str,
        prompt: str,
        aspect_ratio: str = "9:16 (Portrait Widescreen)",
        megapixels: str = "2",
    ) -> list[dict[str, str]]:
        """2102758266219864065: QwenImage2.1 Image Editing (~13-17 pts/img)."""
        return [
            {"nodeId": "470", "fieldName": "image", "fieldValue": image_url},
            {"nodeId": "534", "fieldName": "text", "fieldValue": prompt},
            {"nodeId": "13", "fieldName": "aspect_ratio", "fieldValue": aspect_ratio},
            {"nodeId": "13", "fieldName": "megapixels", "fieldValue": str(megapixels)},
        ]

    @staticmethod
    def build_empty_scene_nodes(
        prompt: str,
        width: int = 1080,
        height: int = 1920,
    ) -> list[dict[str, str]]:
        """2065651452301078528: Original empty complex scene plate (body LoRA forced to 0)."""
        return [
            {"nodeId": "12", "fieldName": "text", "fieldValue": prompt},
            {"nodeId": "111", "fieldName": "value", "fieldValue": "false"},
            {"nodeId": "37", "fieldName": "width", "fieldValue": str(int(width))},
            {"nodeId": "37", "fieldName": "height", "fieldValue": str(int(height))},
            {"nodeId": "37", "fieldName": "batch_size", "fieldValue": "1"},
            {"nodeId": "94", "fieldName": "strength_model", "fieldValue": "0"},
        ]

    @staticmethod
    def build_daily_i2v_nodes(
        image_url: str,
        motion_prompt: str,
        seconds: int = 5,
        optimize_prompt: bool = False,
        passport_urls: list[str] | None = None,
    ) -> list[dict[str, str]]:
        """2086109153915162626: Minimax H3 I2V.

        Default shortened to 5s (anti-artifact window). When `passport_urls` is supplied,
        slots 121..114 distribute the primary scene frame + multi-angle character passport
        anchors instead of repeating one flat image 6 times.
        """
        slots = ["121", "122", "123", "112", "113", "114"]
        pool = [image_url] + [u for u in (passport_urls or []) if u and u != image_url]
        nodes = [
            {"nodeId": sid, "fieldName": "image", "fieldValue": pool[i % len(pool)]}
            for i, sid in enumerate(slots)
        ]
        nodes.extend([
            {"nodeId": "191", "fieldName": "index", "fieldValue": "0" if optimize_prompt else "1"},
            {"nodeId": "196", "fieldName": "value", "fieldValue": motion_prompt},
            {"nodeId": "184", "fieldName": "value", "fieldValue": str(max(3, min(30, int(seconds))))},
            {"nodeId": "29", "fieldName": "aspect_ratio", "fieldValue": "9:16 (Portrait Widescreen)"},
            {"nodeId": "29", "fieldName": "megapixels", "fieldValue": "0.2"},
            {"nodeId": "199", "fieldName": "lora_name", "fieldValue": "MysticXXX_MMH3-V4-GGG.safetensors"},
            {"nodeId": "199", "fieldName": "strength_model", "fieldValue": "0"},
            {"nodeId": "159", "fieldName": "lora_name", "fieldValue": "H3_DR34ML4Y_P1.safetensors"},
            {"nodeId": "159", "fieldName": "strength_model", "fieldValue": "0"},
            {"nodeId": "94", "fieldName": "value", "fieldValue": "0"},
        ])
        return nodes

    @staticmethod
    def build_dance_nodes(image_url: str, video_url: str, seconds: int = 10, bounce: float = 0.35) -> list[dict[str, str]]:
        return [
            {"nodeId": "1031", "fieldName": "image", "fieldValue": image_url},
            {"nodeId": "1055", "fieldName": "video", "fieldValue": video_url},
            {"nodeId": "1048", "fieldName": "value", "fieldValue": "30"},
            {"nodeId": "1049", "fieldName": "value", "fieldValue": "720"},
            {"nodeId": "1050", "fieldName": "value", "fieldValue": "1280"},
            {"nodeId": "1063", "fieldName": "value", "fieldValue": str(int(seconds) * 30 + 1)},
            {"nodeId": "1072", "fieldName": "value", "fieldValue": str(bounce)},
        ]

    @staticmethod
    def build_h3_video_edit_nodes(video_url: str, image_url: str, prompt: str, frames: int = 216, longest_edge: int = 1024) -> list[dict[str, str]]:
        """2085254849725251585: Hailuo H3 High Adherence Video Editing (keeps 4-step realism critic LoRA at 1)."""
        return [
            {"nodeId": "68", "fieldName": "video", "fieldValue": video_url},
            {"nodeId": "68", "fieldName": "frame_load_cap", "fieldValue": str(int(frames))},
            {"nodeId": "46", "fieldName": "value", "fieldValue": str(int(longest_edge))},
            {"nodeId": "59", "fieldName": "value", "fieldValue": prompt},
            {"nodeId": "327", "fieldName": "lora_name", "fieldValue": "dmad_minimax_h3_4step_full_critic_comfyui_real.safetensors"},
            {"nodeId": "327", "fieldName": "strength_model", "fieldValue": "1"},
            {"nodeId": "60", "fieldName": "image", "fieldValue": image_url},
        ]

    def run_recipe(
        self,
        mode: str,
        character_path: Path | str,
        outfit_path: Path | str | None = None,
        scene_path: Path | str | None = None,
        scene_prompt: str = "",
        motion_prompt: str = "",
        reference_video: Path | str | None = None,
        seconds: int = 5,
        bounce: float = 0.35,
        topic: str = "",
        outfit_tag: str = "",
        scene_tag: str = "",
        out_dir: Path | str | None = None,
        wait: bool = True,
    ) -> dict[str, Any]:
        """Run a complete formulaic pipeline: [dress] -> [scene] -> (dance | daily_i2v | photo_set)."""
        if mode not in {"dance", "daily_i2v", "photo_set"}:
            raise ValueError(f"不支持的模式: {mode}，可选 dance / daily_i2v / photo_set")
        if mode == "dance" and not reference_video:
            raise ValueError("dance 模式必须提供通过本地审核的参考舞蹈视频 reference_video")

        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        work_dir = Path(out_dir) if out_dir else Path(__file__).resolve().parent.parent / "data" / "outputs" / f"{stamp}_{mode}"
        work_dir.mkdir(parents=True, exist_ok=True)

        current_image = Path(character_path)
        if not current_image.is_file():
            raise ValueError(f"固定人物母版不存在: {current_image}")

        task_ids: list[str] = []
        total_points = 0.0
        artifacts: dict[str, str] = {"character": str(current_image)}

        with httpx.Client(timeout=180, trust_env=False) as client:
            # Step 1: Optional virtual try-on
            if outfit_path:
                outfit_file = Path(outfit_path)
                char_url = self.upload(client, current_image)
                outfit_url = self.upload(client, outfit_file)
                tid = self.submit(client, APPS["dress"], self.build_dress_nodes(char_url, outfit_url), instance_type="default")
                task_ids.append(tid)
                res = self.poll_and_download(client, tid, work_dir / "01_dressed.png")
                current_image = Path(res["output_path"])
                total_points += res["charged_points"]
                artifacts["dressed"] = str(current_image)

            # Step 2: Optional scene fusion / photo_set generation
            if scene_path or scene_prompt or mode == "photo_set":
                char_url = self.upload(client, current_image)
                if scene_path:
                    scene_url = self.upload(client, Path(scene_path))
                    prompt = scene_prompt or "把图一的人物自然融入图二的真实场景中，保持人物五官、服装、身材比例完全一致，自然手机原相机实拍光影，无AI塑料感。"
                    nodes = self.build_scene_dual_nodes(char_url, scene_url, prompt)
                    app_id = APPS["scene_dual"]
                else:
                    prompt = scene_prompt or "保持图中女孩的五官、身材与穿搭完全一致，自然微调为手机原相机近景日常抓拍视角，真实生活光影，无AI塑料感。"
                    nodes = self.build_scene_single_nodes(char_url, prompt)
                    app_id = APPS["scene_single"]
                tid = self.submit(client, app_id, nodes, instance_type="default")
                task_ids.append(tid)
                if mode == "photo_set" and not wait:
                    return {"status": "submitted", "mode": mode, "task_ids": task_ids, "output_path": str(work_dir / "02_scene.png")}
                res = self.poll_and_download(client, tid, work_dir / "02_scene.png")
                current_image = Path(res["output_path"])
                total_points += res["charged_points"]
                artifacts["scene"] = str(current_image)

            # Step 3: Route dispatch
            final_path = current_image
            if mode == "daily_i2v":
                img_url = self.upload(client, current_image)
                prompt = motion_prompt or "image0: 女孩自然甜美日常造型。以参考图image0为首帧起帧，手机第一人称自拍视角，女孩面对镜头自然微笑并轻轻整理头发。"
                tid = self.submit(client, APPS["daily_i2v"], self.build_daily_i2v_nodes(img_url, prompt, seconds=seconds), instance_type="default")
                task_ids.append(tid)
                final_path = work_dir / "final_daily.mp4"
                if not wait:
                    return {"status": "submitted", "mode": mode, "task_ids": task_ids, "output_path": str(final_path), "artifacts": artifacts}
                res = self.poll_and_download(client, tid, final_path)
                total_points += res["charged_points"]
                artifacts["final"] = str(final_path)

            elif mode == "dance":
                img_url = self.upload(client, current_image)
                vid_url = self.upload(client, Path(reference_video))
                tid = self.submit(client, APPS["dance"], self.build_dance_nodes(img_url, vid_url, seconds=seconds, bounce=bounce), instance_type="plus")
                task_ids.append(tid)
                final_path = work_dir / "final_dance.mp4"
                if not wait:
                    return {"status": "submitted", "mode": mode, "task_ids": task_ids, "output_path": str(final_path), "artifacts": artifacts}
                res = self.poll_and_download(client, tid, final_path)
                total_points += res["charged_points"]
                artifacts["final"] = str(final_path)
            else:
                artifacts["final"] = str(final_path)

        record = self.memory.record_publish({
            "route": mode,
            "topic": topic,
            "outfit_tag": outfit_tag,
            "scene_tag": scene_tag,
            "reference_video": str(reference_video or ""),
            "output_path": str(final_path),
            "charged_points": round(total_points, 2),
            "task_ids": task_ids,
            "notes": motion_prompt or scene_prompt,
        })
        return {"status": "completed", "mode": mode, "output_path": str(final_path), "charged_points": round(total_points, 2), "task_ids": task_ids, "artifacts": artifacts, "memory_record": record}

    def run_with_realism_gate(
        self,
        *,
        mode: str,
        character_path: Path | str,
        max_retries: int = 2,
        max_points_cap: float = 180.0,
        max_ai_prob: float = 0.55,
        min_face_sim: float = 0.45,
        use_local_onnx: bool = True,
        use_sightengine: bool = False,
        polish_photo: bool = False,
        **recipe_kwargs: Any,
    ) -> dict[str, Any]:
        """Generate via run_recipe -> audit via 4-layer AI Realism Gate -> auto-mutate prompt & retry if AI-rate high or face drifts."""
        from .ai_realism_gate import audit_realism
        from .prompt_library import PromptCompiler
        from .realism_post import polish_image_realism

        attempts: list[dict[str, Any]] = []
        spent_points = 0.0
        best_result: dict[str, Any] | None = None
        best_score = -1.0

        prompt_key = "scene_prompt" if mode == "photo_set" else "motion_prompt"
        model_key = "flux_kontext" if mode == "photo_set" else ("hailuo_video_edit" if mode == "dance" else "hailuo_i2v")
        current_prompt = str(recipe_kwargs.get(prompt_key) or "")
        if current_prompt:
            current_prompt, _ = PromptCompiler.sanitize(current_prompt)
            recipe_kwargs[prompt_key] = current_prompt

        base_out = Path(recipe_kwargs["out_dir"]) if recipe_kwargs.get("out_dir") else None

        for attempt in range(1, max(1, max_retries) + 2):
            if attempt > 1 and spent_points >= max_points_cap:
                break
            call_kwargs = dict(recipe_kwargs)
            call_kwargs["wait"] = True
            if base_out:
                call_kwargs["out_dir"] = str(base_out / f"attempt_{attempt}")
            res = self.run_recipe(mode=mode, character_path=character_path, **call_kwargs)
            spent_points += float(res.get("charged_points") or 0.0)
            out_path = Path(res["output_path"])

            if polish_photo and mode == "photo_set" and out_path.is_file():
                polish_image_realism(out_path, out_path)

            audit = audit_realism(
                out_path,
                anchor_path=character_path,
                max_ai_prob=max_ai_prob,
                min_face_sim=min_face_sim,
                use_local_onnx=use_local_onnx,
                use_sightengine=use_sightengine,
            )
            res["realism_audit"] = audit
            res["attempt"] = attempt
            attempts.append({"attempt": attempt, "output_path": str(out_path), "charged_points": res.get("charged_points", 0), "audit": audit})

            score = float(audit.get("realism_score") or 0.0)
            if score > best_score:
                best_score = score
                best_result = res

            if audit.get("passed"):
                break

            if attempt <= max_retries and spent_points < max_points_cap:
                current_prompt = PromptCompiler.mutate_for_retry(
                    current_prompt or "自然手机实拍日常画面",
                    model=model_key,
                    failure_reasons=audit.get("failure_reasons") or [],
                    attempt=attempt,
                )
                recipe_kwargs[prompt_key] = current_prompt

        final = dict(best_result or {})
        final["total_spent_points"] = round(spent_points, 2)
        final["attempts_count"] = len(attempts)
        final["attempts"] = attempts
        final["gate_passed"] = bool((final.get("realism_audit") or {}).get("passed"))
        final["budget_capped"] = spent_points >= max_points_cap and not final["gate_passed"]
        return final
