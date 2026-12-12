"""Multi-angle & multi-lighting Character Passport asset manager.

Solves single-photo face drift in complex scenes and I2V motion by maintaining a
reusable 6-angle verified reference set per persona using RunningHub QwenImage2.1
Edit (2102758266219864065, ~13-17 membership points/image) gated by pure-CPU
SFace identity similarity before admission.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Callable

import httpx

from .workflow_runner import APPS, WorkflowRunner

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PASSPORTS_ROOT = ROOT / "data" / "passports"

PASSPORT_SPECS: list[dict[str, str]] = [
    {
        "slug": "01_front_daylight",
        "label": "正面自然窗光半身",
        "prompt": (
            "仅以图1为唯一人物参考，严格锁定图1女性的五官骨相、眼型、鼻型、唇形与发型完全一致。"
            "生成正面平视齐胸半身人像，表情自然放松微微含笑，清晰眼神光与真实细腻皮肤毛孔肌理，"
            "柔和均匀的室内自然窗光，干净浅暖灰简约墙面背景，微单原生直出质感，无磨皮无塑料感。"
        ),
    },
    {
        "slug": "02_left45_daylight",
        "label": "左45度侧颜自然光",
        "prompt": (
            "仅以图1为唯一人物参考，严格保持图1女性五官长相、下颌线、鼻梁轮廓与发型发色完全一致。"
            "人物身体与头部自然向左偏转45度呈四分之三侧颜，眼神自然望向镜头一侧，真实自然皮肤肌理与发丝细节，"
            "柔和自然散射日光，简约柔和中性背景，真实人像实拍质感。"
        ),
    },
    {
        "slug": "03_right45_warm",
        "label": "右45度室内暖光",
        "prompt": (
            "仅以图1为唯一人物参考，严格保持图1女性五官长相与发型发色完全一致。"
            "人物头部自然向右偏转45度四分之三侧颜，温和室内暖色台灯侧光照射在脸颊与发梢形成柔和明暗立体过渡，"
            "真实皮肤质感与自然阴影，简约暖调室内背景，手机原生实拍质感。"
        ),
    },
    {
        "slug": "04_fullbody_front",
        "label": "正面完整全身站姿",
        "prompt": (
            "仅以图1为唯一人物参考，严格保持图1女性五官长相、身材比例、发型与服装穿搭完全一致。"
            "镜头平视拉远呈完整正面直立全身站姿，双臂自然垂落或一手轻插兜（避免复杂悬空手势），"
            "从头顶到双脚完整入镜，自然地面接触阴影，真实自然光线，简约干净背景，原相机直出质感。"
        ),
    },
    {
        "slug": "05_side_rimlight",
        "label": "逆光轮廓光氛围近景",
        "prompt": (
            "仅以图1为唯一人物参考，严格保持图1女性五官长相与发型完全一致。"
            "近景半身人像，人物微侧身回眸看向镜头，黄昏或室内侧逆光在发丝与肩颈边缘勾勒出自然金色轮廓光，"
            "面部受柔和反射补光保持清晰立体不死黑，真实电影实拍质感，自然肤质与微弱胶片颗粒。"
        ),
    },
    {
        "slug": "06_closeup_smile",
        "label": "近景情绪眼神特写",
        "prompt": (
            "仅以图1为唯一人物参考，严格保持图1女性五官长相与发型完全一致。"
            "近景肩部以上特写，自然灵动微笑且眼眸带有清晰反光点，微弱自然雀斑与真实皮肤毛孔肌理，"
            "柔和日常光影，浅景深虚化背景，原生人像摄影质感，无美颜塑料感。"
        ),
    },
]


def passport_dir_for(persona_id: str, root: Path | str = DEFAULT_PASSPORTS_ROOT) -> Path:
    safe = "".join(ch for ch in str(persona_id) if ch.isalnum() or ch in {"-", "_"}).strip("_-") or "default"
    return Path(root) / safe


def load_passport_manifest(persona_id: str, root: Path | str = DEFAULT_PASSPORTS_ROOT) -> dict[str, Any]:
    pdir = passport_dir_for(persona_id, root)
    mpath = pdir / "manifest.json"
    if not mpath.is_file():
        return {"persona_id": persona_id, "dir": str(pdir), "items": []}
    return json.loads(mpath.read_text(encoding="utf-8"))


def list_passport_images(
    persona_id: str,
    root: Path | str = DEFAULT_PASSPORTS_ROOT,
    verified_only: bool = True,
) -> list[Path]:
    """Return existing passport image paths for multi-angle H3 / Kontext binding."""
    manifest = load_passport_manifest(persona_id, root)
    items = manifest.get("items") or []
    paths: list[Path] = []
    for item in items:
        if verified_only and item.get("status") not in {"VERIFIED", "REUSED"}:
            continue
        p = Path(str(item.get("path") or ""))
        if p.is_file():
            paths.append(p)
    if not paths:
        pdir = passport_dir_for(persona_id, root)
        if pdir.is_dir():
            paths = sorted(p for p in pdir.glob("*.png") if p.is_file())
    return paths


def generate_passport(
    base_image: Path | str,
    persona_id: str,
    *,
    runner: WorkflowRunner | None = None,
    specs: list[dict[str, str]] | None = None,
    min_face_sim: float = 0.50,
    use_local_onnx: bool = False,
    out_root: Path | str = DEFAULT_PASSPORTS_ROOT,
    audit_fn: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Generate and identity-verify a multi-angle Character Passport set.

    Reuses already-generated images on disk so interrupted runs never double-spend.
    """
    src = Path(base_image)
    if not src.is_file():
        raise FileNotFoundError(f"人物底图不存在: {src}")

    if audit_fn is None:
        from .ai_realism_gate import audit_realism
        audit_fn = audit_realism

    wf = runner or WorkflowRunner()
    pdir = passport_dir_for(persona_id, out_root)
    pdir.mkdir(parents=True, exist_ok=True)
    target_specs = specs or PASSPORT_SPECS

    items: list[dict[str, Any]] = []
    spent_points = 0.0
    upload_src = wf.prepare_upload_image(src)

    with httpx.Client(timeout=240, trust_env=False) as client:
        uploaded_base: str | None = None
        for spec in target_specs:
            slug = spec["slug"]
            out_img = pdir / f"{slug}.png"
            if out_img.is_file() and out_img.stat().st_size > 10_000:
                audit = audit_fn(
                    out_img,
                    anchor_path=src,
                    min_face_sim=min_face_sim,
                    use_local_onnx=use_local_onnx,
                    use_sightengine=False,
                )
                sim = audit.get("face_similarity")
                ok = sim is None or float(sim) >= min_face_sim
                items.append({
                    "slug": slug,
                    "label": spec.get("label", slug),
                    "path": str(out_img),
                    "status": "REUSED" if ok else "REJECTED",
                    "face_similarity": sim,
                    "points": 0.0,
                })
                continue

            if uploaded_base is None:
                uploaded_base = wf.upload(client, upload_src)

            nodes = wf.build_qwen21_edit_nodes(uploaded_base, spec["prompt"])
            task_id = wf.submit(client, APPS["qwen21_edit"], nodes, instance_type="default")
            res = wf.poll_and_download(client, task_id, out_img)
            pts = float(res.get("charged_points") or 0.0)
            spent_points += pts

            audit = audit_fn(
                out_img,
                anchor_path=src,
                min_face_sim=min_face_sim,
                use_local_onnx=use_local_onnx,
                use_sightengine=False,
            )
            sim = audit.get("face_similarity")
            ok = (sim is None and bool(audit.get("passed", True))) or (sim is not None and float(sim) >= min_face_sim)
            items.append({
                "slug": slug,
                "label": spec.get("label", slug),
                "path": str(out_img),
                "task_id": task_id,
                "status": "VERIFIED" if ok else "REJECTED",
                "face_similarity": sim,
                "realism_score": audit.get("realism_score"),
                "points": round(pts, 2),
            })

    verified = [x for x in items if x["status"] in {"VERIFIED", "REUSED"}]
    manifest = {
        "persona_id": persona_id,
        "base_image": str(src),
        "dir": str(pdir),
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "verified_count": len(verified),
        "total_count": len(items),
        "spent_points": round(spent_points, 2),
        "items": items,
    }
    (pdir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest
