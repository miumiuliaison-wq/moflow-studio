"""Unified FastAPI Router for Moflow Asset Explorer, Prompt-Driven Crawler, and Synthesis Studio."""
from __future__ import annotations

import asyncio
import json
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from .ecom_crawler import EcomLoginRequired, login_ecom, normalize_ecom_platform
from .explorer_store import ExplorerStore
from .framing_classifier import classify_media_file, is_framing_compatible
from .universal_crawler import UniversalCrawler
from .xhs_crawler import login_xhs

URL_RE = re.compile(r"https?://[^\s<>\"']+", re.IGNORECASE)

PLATFORM_PATTERNS: list[tuple[str, str]] = [
    ("douyin_mall", r"抖音商城|抖音小店|\bdymall\b|\bdouyin_mall\b|jinritemai"),
    ("pdd", r"拼多多|\bpdd\b|pinduoduo|yangkeduo"),
    ("taobao", r"淘宝|天猫|\btaobao\b|\btmall\b"),
    ("jd", r"京东|\bjd\b"),
    ("1688", r"\b1688\b|阿里巴巴"),
    ("xhs", r"小红书|\bxhs\b|redbook|rednote"),
    ("booth", r"\bbooth\b"),
    ("x", r"推特|\btwitter\b|\bx上\b|\bx平台\b|\bx\.com\b"),
    ("bilibili", r"b站|哔哩哔哩|\bbilibili\b"),
    ("douyin", r"抖音|\bdouyin\b"),
    ("kuaishou", r"快手|\bkuaishou\b"),
]

LOGIN_PLATFORMS = [
    {"id": "taobao", "label": "淘宝/天猫", "profile": "taobao"},
    {"id": "pdd", "label": "拼多多", "profile": "pdd"},
    {"id": "douyin_mall", "label": "抖音商城", "profile": "douyin_mall"},
    {"id": "jd", "label": "京东", "profile": "jd"},
    {"id": "1688", "label": "1688", "profile": "1688"},
    {"id": "xhs", "label": "小红书", "profile": "xhs"},
    {"id": "douyin", "label": "抖音", "profile": "default"},
    {"id": "kuaishou", "label": "快手", "profile": "kuaishou"},
    {"id": "x", "label": "X / Twitter", "profile": "x"},
]


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def parse_crawl_prompt(prompt: str) -> dict[str, Any]:
    """Deterministically parse a Chinese/English natural-language crawl prompt into structured params."""
    text = (prompt or "").strip()
    urls = URL_RE.findall(text)
    cleaned = URL_RE.sub(" ", text)

    platforms: list[str] = []
    for plat, pat in PLATFORM_PATTERNS:
        if re.search(pat, cleaned, re.IGNORECASE):
            platforms.append(plat)
            cleaned = re.sub(pat, " ", cleaned, flags=re.IGNORECASE)

    # Quantity extraction: "20张", "15条", "10个", "limit 30"
    limit = 15
    m_num = re.search(r"(\d{1,3})\s*(?:张|条|个|份|套|幅)", cleaned)
    if not m_num:
        m_num = re.search(r"(?:limit|数量)\s*[=:：]?\s*(\d{1,3})", cleaned, re.IGNORECASE)
    if m_num:
        limit = max(1, min(80, int(m_num.group(1))))
        cleaned = cleaned[: m_num.start()] + " " + cleaned[m_num.end() :]

    # Media type
    media = "all"
    has_video = bool(re.search(r"视频|舞蹈|短片|vlog|reel|mp4", cleaned, re.IGNORECASE))
    has_image = bool(re.search(r"图片|照片|模特图|穿搭图|人像|写真|图集|预览图", cleaned, re.IGNORECASE))
    if has_video and not has_image:
        media = "video"
    elif has_image and not has_video:
        media = "image"

    # Framing filter
    framing: list[str] = []
    if re.search(r"全身", cleaned):
        framing.append("full_body")
    if re.search(r"7分|七分|小腿", cleaned):
        framing.append("three_quarter")
    if re.search(r"半身|盆骨", cleaned):
        framing.append("half_body")

    model_only = bool(re.search(r"模特", cleaned)) or any(p in ("taobao", "pdd", "jd", "1688", "douyin_mall") for p in platforms)

    # Strip boilerplate intent verbs to leave clean search query
    boilerplate = r"帮我|请你|请|去|到|在|爬取|抓取|爬一下|爬|搜一下|搜索|找一下|找|下载|整理|分类|自动|只要|仅要|以及|和|的|一些|一批|全身|7分|七分|半身|图片|视频|模特图|图"
    query = re.sub(boilerplate, " ", cleaned)
    query = re.sub(r"[，。、；！？,!?;]+", " ", query)
    query = re.sub(r"\s+", " ", query).strip()
    if model_only and query and "模特" not in query and any(p in ("taobao", "pdd", "jd", "1688", "douyin_mall") for p in platforms):
        query = f"{query} 模特"

    return {
        "prompt": text,
        "urls": urls,
        "platforms": platforms or (["booth"] if not urls else []),
        "query": query,
        "media": media,
        "limit": limit,
        "framing": framing,
        "model_only": model_only,
    }


class ClassifyReq(BaseModel):
    asset_ids: list[str] = Field(default_factory=list)
    category: str = ""
    unclassified_only: bool = True
    limit: int = Field(default=200, ge=1, le=2000)


class BatchReq(BaseModel):
    action: str  # star | unstar | tag | move | delete | reveal
    asset_ids: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    target_category: str = ""
    target_subfolder: str = ""


class FolderReq(BaseModel):
    path: str = Field(max_length=1024)


class FolderMoveReq(FolderReq):
    destination: str = Field(max_length=1024)


class AssetReq(BaseModel):
    asset_ids: list[str] = Field(min_length=1, max_length=20000)


class AssetMoveReq(AssetReq):
    folder: str = Field(max_length=1024)


class AssetNameReq(BaseModel):
    asset_id: str
    name: str = Field(min_length=1, max_length=240)


class RevealReq(BaseModel):
    asset_id: str


class UndoReq(BaseModel):
    undo_token: str = Field(pattern=r"^[a-f0-9]{32}$")


class ParsePromptReq(BaseModel):
    prompt: str = Field(min_length=1, max_length=2000)


class CrawlStartReq(BaseModel):
    prompt: str = ""
    urls: list[str] = Field(default_factory=list)
    platforms: list[str] = Field(default_factory=list)
    query: str = ""
    media: str = "all"
    limit: int = Field(default=15, ge=1, le=100)
    framing: list[str] = Field(default_factory=list)
    model_only: bool = False
    classify: bool = True
    organize: str = "none"
    headed: bool = False


class CompatReq(BaseModel):
    portrait_id: str
    dance_id: str
    allow_adjacent: bool = False


class SynthEmptyBgReq(BaseModel):
    asset_id: str
    prompt: str = "Remove the person, all text, watermarks, and UI icons cleanly. Preserve the exact room/background architecture, natural lighting, floor texture, and camera perspective as an empty real photograph."


class SynthComposeReq(BaseModel):
    face_asset_id: str
    body_asset_id: str = ""
    scene_asset_id: str = ""
    prompt: str = Field(min_length=1, max_length=2000)
    aspect_ratio: str = "9:16"


class SynthMotionReq(BaseModel):
    portrait_asset_id: str
    dance_asset_id: str
    width: int = 720
    height: int = 1280
    fps: int = 30
    force: bool = False


def router(root: Path | None = None) -> APIRouter:
    store = ExplorerStore(root)
    api = APIRouter(prefix="/api/v1/explorer", tags=["explorer"])
    jobs: dict[str, dict[str, Any]] = {}
    tasks: set[asyncio.Task[Any]] = set()

    # Initial lightweight scan on startup (non-blocking if already populated)
    try:
        if not store.has_assets():
            store.scan_workspace()
    except Exception:
        pass

    def _new_job(kind: str, title: str, total: int = 0) -> dict[str, Any]:
        jid = uuid.uuid4().hex[:12]
        job = {
            "id": jid,
            "kind": kind,
            "title": title,
            "state": "running",
            "progress": 0,
            "total": total,
            "message": "启动中...",
            "login_platform": "",
            "result": {},
            "created_at": _now_iso(),
            "updated_at": _now_iso(),
        }
        jobs[jid] = job
        return job

    def _spawn(coro) -> None:
        t = asyncio.create_task(coro)
        tasks.add(t)
        t.add_done_callback(tasks.discard)

    async def filesystem(action, *args):
        try:
            return await asyncio.to_thread(action, *args)
        except FileNotFoundError as error:
            raise HTTPException(404, str(error)) from error
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        except OSError as error:
            raise HTTPException(409, "文件操作冲突，请检查同名、目录内容或文件占用") from error

    @api.get("/folders")
    async def list_folders():
        return await filesystem(store.folders)

    @api.post("/folders", status_code=201)
    async def create_folder(req: FolderReq):
        await filesystem(store.create_folder, req.path)
        return {"path": req.path}

    @api.patch("/folders")
    async def move_folder(req: FolderMoveReq):
        return await filesystem(store.relocate_folder, req.path, req.destination)

    @api.delete("/folders")
    async def delete_folder(req: FolderReq):
        await filesystem(store.remove_empty_folder, req.path)
        return {"path": req.path}

    @api.post("/move")
    async def move_media(req: AssetMoveReq):
        return await filesystem(store.relocate_assets, req.asset_ids, req.folder)

    @api.post("/trash")
    async def trash_media(req: AssetReq):
        return await filesystem(store.trash_assets, req.asset_ids)

    @api.post("/rename")
    async def rename_media(req: AssetNameReq):
        return await filesystem(store.rename_asset, req.asset_id, req.name)

    @api.post("/undo")
    async def undo_media(req: UndoReq):
        return await filesystem(store.undo, req.undo_token)

    @api.post("/import")
    async def import_media(files: list[UploadFile] = File(), folder: str = Form(""), paths: str = Form("[]")):
        try:
            relatives = json.loads(paths)
        except ValueError as error:
            raise HTTPException(400, "导入路径格式无效") from error
        if (len(files) > 256 or len(folder) > 1024 or not isinstance(relatives, list)
                or (relatives and len(relatives) != len(files))
                or any(not isinstance(path, str) or len(path) > 1024 for path in relatives)):
            raise HTTPException(400, "导入文件数量或相对路径无效")
        items = [(relatives[i] if relatives else file.filename or "", file.file) for i, file in enumerate(files)]
        return await filesystem(store.import_assets, folder, items)

    @api.post("/reveal")
    async def reveal_media(req: RevealReq):
        if not await filesystem(store.reveal_in_os, req.asset_id):
            raise HTTPException(404, "素材不存在或系统无法定位")
        return {"ok": True}

    @api.get("/tree")
    async def get_tree():
        return await asyncio.to_thread(store.get_tree)

    @api.get("/items")
    async def get_items(
        source: str = "",
        category: str = "",
        subfolder: str = "",
        media_type: str = "",
        framing: str = "",
        starred: bool | None = None,
        q: str = "",
        sort: str = "mtime_desc",
        page: int = 1,
        page_size: int = 60,
        today: bool = False,
        compact: bool = False,
        folder: str | None = None,
        tag: str = "",
        ids_only: bool = False,
    ):
        try:
            return await asyncio.to_thread(
                store.query_items,
                source=source,
                category=category,
                subfolder=subfolder,
                media_type=media_type,
                framing=framing,
                starred=starred,
                q=q,
                sort=sort,
                page=page,
                page_size=page_size,
                today=today,
                compact=compact, folder=folder, tag=tag, ids_only=ids_only,
            )
        except FileNotFoundError as error:
            raise HTTPException(404, str(error)) from error
        except ValueError as error:
            raise HTTPException(400, str(error)) from error

    @api.get("/thumb/{asset_id}")
    async def get_thumb(asset_id: str):
        p = await asyncio.to_thread(store.get_or_create_thumb, asset_id)
        if not p or not p.is_file():
            raise HTTPException(404, "缩略图不可用")
        return FileResponse(str(p), media_type="image/webp", headers={"Cache-Control": "public, max-age=86400"})

    @api.get("/media/{asset_id}")
    async def get_media(asset_id: str, download: bool = False):
        asset = await asyncio.to_thread(store.get_asset, asset_id)
        if not asset:
            raise HTTPException(404, "资源不存在")
        p = await filesystem(store.local_asset_path, asset["abs_path"])
        if not p.is_file():
            raise HTTPException(404, "本地文件已移除")
        return FileResponse(str(p), filename=asset["filename"] if download else None)

    @api.post("/rescan")
    async def rescan():
        stats = await asyncio.to_thread(store.scan_workspace)
        return {"ok": True, **stats}

    @api.post("/classify")
    async def start_classify(req: ClassifyReq):
        targets: list[dict[str, Any]] = []
        if req.asset_ids:
            for aid in req.asset_ids[: req.limit]:
                a = store.get_asset(aid)
                if a:
                    targets.append(a)
        else:
            res = store.query_items(
                category=req.category,
                framing="unclassified" if req.unclassified_only else "",
                page=1,
                page_size=req.limit,
            )
            targets = res["items"]

        job = _new_job("classify", f"自动景别分类 ({len(targets)} 项)", total=len(targets))

        async def _worker():
            counts: dict[str, int] = {}
            try:
                for idx, item in enumerate(targets, 1):
                    r = await asyncio.to_thread(classify_media_file, item["abs_path"], 5)
                    store.update_framing(item["id"], r.label, r.subtag, r.confidence)
                    counts[r.label] = counts.get(r.label, 0) + 1
                    job["progress"] = idx
                    job["message"] = f"已分类 {idx}/{len(targets)} ({item['filename']} -> {r.label_zh})"
                    job["updated_at"] = _now_iso()
                job["state"] = "done"
                job["result"] = {"counts": counts}
                job["message"] = f"完成 {len(targets)} 项景别分类"
            except Exception as exc:
                job["state"] = "failed"
                job["message"] = str(exc)
            job["updated_at"] = _now_iso()

        _spawn(_worker())
        return {"job_id": job["id"], "total": len(targets)}

    @api.post("/batch")
    async def batch_action(req: BatchReq):
        act = req.action.strip().lower()
        if act == "star":
            return {"ok": True, "count": await asyncio.to_thread(store.set_starred, req.asset_ids, True)}
        if act == "unstar":
            return {"ok": True, "count": await asyncio.to_thread(store.set_starred, req.asset_ids, False)}
        if act == "tag":
            return {"ok": True, "count": await asyncio.to_thread(store.add_tags, req.asset_ids, req.tags)}
        if act == "move":
            moved = await asyncio.to_thread(store.move_assets, req.asset_ids, req.target_category, req.target_subfolder)
            return {"ok": True, "count": moved}
        if act == "delete":
            return {"ok": True, **await filesystem(store.trash_assets, req.asset_ids)}
        if act == "reveal":
            if not req.asset_ids:
                raise HTTPException(400, "缺少 asset_id")
            return {"ok": store.reveal_in_os(req.asset_ids[0])}
        raise HTTPException(400, f"不支持的批量操作: {req.action}")

    @api.post("/crawl/parse-prompt")
    async def api_parse_prompt(req: ParsePromptReq):
        return parse_crawl_prompt(req.prompt)

    @api.post("/crawl/start")
    async def start_crawl(req: CrawlStartReq):
        parsed = parse_crawl_prompt(req.prompt) if req.prompt and not (req.urls or req.query) else {}
        urls = req.urls or parsed.get("urls") or []
        platforms = req.platforms or parsed.get("platforms") or []
        query = req.query or parsed.get("query") or ""
        media = req.media or parsed.get("media") or "all"
        limit = req.limit or parsed.get("limit") or 15
        framing_list = req.framing or parsed.get("framing") or []
        framing_filter = set(framing_list) if framing_list else None
        model_only = req.model_only or bool(parsed.get("model_only"))

        if not urls and not (platforms and query):
            raise HTTPException(400, "请提供目标链接 URL 或「平台 + 搜索词/提示词」")

        slug = re.sub(r'[<>:"/\\|?*\s]+', "_", (query or (platforms[0] if platforms else "url")))[:28].strip("_") or "crawl"
        out_dir = store.library_dir / "crawled" / f"{slug}_{int(time.time())}"
        title = f"爬取: {query or (urls[0][:36] if urls else '任务')}"
        job = _new_job("crawl", title, total=max(len(urls), len(platforms), 1))

        async def _worker():
            crawler = UniversalCrawler()
            all_recs: list[dict[str, Any]] = []
            try:
                step = 0
                if urls:
                    for u in urls:
                        step += 1
                        job["message"] = f"正在抓取链接 ({step}/{len(urls)}): {u[:60]}"
                        job["updated_at"] = _now_iso()
                        recs = await crawler.crawl_url(
                            url=u,
                            out_dir=out_dir,
                            limit=limit,
                            media=media,
                            classify=req.classify or bool(framing_filter) or model_only,
                            framing_filter=framing_filter,
                            organize=req.organize,
                            headed=req.headed,
                            model_only=model_only,
                        )
                        all_recs.extend([r.to_dict() for r in recs])
                        job["progress"] = step
                else:
                    for plat in platforms:
                        step += 1
                        job["message"] = f"正在搜索 {plat}: {query}"
                        job["updated_at"] = _now_iso()
                        recs = await crawler.search_platform(
                            platform=plat,
                            query=query,
                            out_dir=out_dir,
                            limit=limit,
                            media=media,
                            classify=req.classify or bool(framing_filter) or model_only,
                            framing_filter=framing_filter,
                            organize=req.organize,
                            headed=req.headed,
                            model_only=model_only,
                        )
                        all_recs.extend([r.to_dict() for r in recs])
                        job["progress"] = step

                kept = [r for r in all_recs if r.get("kept", True)]
                if out_dir.exists():
                    (out_dir / "crawl_manifest.json").write_text(
                        json.dumps({"out_dir": str(out_dir), "items": all_recs}, ensure_ascii=False, indent=2),
                        encoding="utf-8",
                    )
                scan_stats = await asyncio.to_thread(store.scan_workspace)
                job["state"] = "done"
                job["result"] = {
                    "out_dir": str(out_dir),
                    "subfolder": out_dir.name,
                    "downloaded": len(all_recs),
                    "kept": len(kept),
                    "scan": scan_stats,
                }
                job["message"] = f"完成：保留 {len(kept)} / 下载 {len(all_recs)} 项，已自动入库分类"
            except EcomLoginRequired as exc:
                job["state"] = "login_required"
                job["login_platform"] = exc.platform
                job["message"] = str(exc)
            except Exception as exc:
                job["state"] = "failed"
                job["message"] = f"爬取失败: {exc}"
            job["updated_at"] = _now_iso()

        _spawn(_worker())
        return {"job_id": job["id"], "out_dir": str(out_dir)}

    @api.get("/jobs")
    async def list_jobs():
        ordered = sorted(jobs.values(), key=lambda j: j["created_at"], reverse=True)
        return {"jobs": ordered[:50]}

    @api.get("/login/status")
    async def login_status():
        profiles_root = store.data_dir / "profiles"
        out = []
        for p in LOGIN_PLATFORMS:
            pdir = profiles_root / p["profile"]
            logged = pdir.is_dir() and any(pdir.iterdir())
            out.append({**p, "has_profile": logged})
        return {"platforms": out}

    @api.post("/login/{platform}")
    async def trigger_login(platform: str):
        plat = platform.strip().lower()
        job = _new_job("login", f"登录 {plat}", total=1)

        async def _worker():
            try:
                job["message"] = f"已弹出 {plat} 浏览器登录窗口，请扫码完成后关闭窗口"
                if plat in ("xhs", "xiaohongshu", "redbook"):
                    await login_xhs()
                elif normalize_ecom_platform(plat):
                    await login_ecom(normalize_ecom_platform(plat))
                else:
                    job["state"] = "failed"
                    job["message"] = f"请通过终端脚本登录 {plat}（如 scripts/crawl_smart.py --login {plat}）"
                    job["updated_at"] = _now_iso()
                    return
                job["state"] = "done"
                job["progress"] = 1
                job["message"] = f"{plat} 登录会话已持久化保存"
            except Exception as exc:
                job["state"] = "failed"
                job["message"] = str(exc)
            job["updated_at"] = _now_iso()

        _spawn(_worker())
        return {"job_id": job["id"], "platform": plat}

    @api.post("/check-compat")
    async def check_compat(req: CompatReq):
        p = store.get_asset(req.portrait_id)
        d = store.get_asset(req.dance_id)
        if not p or not d:
            raise HTTPException(404, "请先选择有效的人物图与舞蹈视频")
        p_label = p["framing_label"]
        d_label = d["framing_label"]
        if not p_label:
            r = await asyncio.to_thread(classify_media_file, p["abs_path"], 1)
            p_label = r.label
            store.update_framing(p["id"], r.label, r.subtag, r.confidence)
        if not d_label:
            r = await asyncio.to_thread(classify_media_file, d["abs_path"], 5)
            d_label = r.label
            store.update_framing(d["id"], r.label, r.subtag, r.confidence)
        ok, reason = is_framing_compatible(p_label, d_label, allow_adjacent=req.allow_adjacent)
        return {
            "compatible": ok,
            "reason": reason,
            "portrait_framing": p_label,
            "dance_framing": d_label,
        }

    @api.post("/synthesize/empty-bg")
    async def synth_empty_bg(req: SynthEmptyBgReq):
        asset = store.get_asset(req.asset_id)
        if not asset:
            raise HTTPException(404, "源素材不存在")
        job = _new_job("synthesize_bg", f"提取空镜: {asset['filename']}", total=1)

        async def _worker():
            try:
                from .workflow_runner import WorkflowRunner

                src_path = Path(asset["abs_path"])
                # If video, extract mid-frame first
                if asset["media_type"] == "video":
                    import cv2

                    cap = cv2.VideoCapture(str(src_path))
                    total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
                    cap.set(cv2.CAP_PROP_POS_FRAMES, max(0, total // 2))
                    ok, frame = cap.read()
                    cap.release()
                    if not ok or frame is None:
                        raise RuntimeError("视频抽帧失败")
                    tmp_frame = store.data_dir / "cache" / f"bg_frame_{asset['id']}.png"
                    cv2.imwrite(str(tmp_frame), frame)
                    src_path = tmp_frame

                out_dir = store.library_dir / "scenes" / "explorer_empty_bg"
                out_dir.mkdir(parents=True, exist_ok=True)
                runner = WorkflowRunner()
                job["message"] = "正在上传至 RunningHub (QwenImage2.1) 去人提取空镜..."
                res = await asyncio.to_thread(runner.run_empty_scene, src_path, req.prompt, out_dir)
                await asyncio.to_thread(store.scan_workspace)
                job["state"] = "done"
                job["progress"] = 1
                job["result"] = res if isinstance(res, dict) else {"output": str(res)}
                job["message"] = "空镜背景已生成并入库 scenes/explorer_empty_bg"
            except Exception as exc:
                job["state"] = "failed"
                job["message"] = str(exc)
            job["updated_at"] = _now_iso()

        _spawn(_worker())
        return {"job_id": job["id"]}

    @api.post("/synthesize/compose")
    async def synth_compose(req: SynthComposeReq):
        face = store.get_asset(req.face_asset_id)
        if not face:
            raise HTTPException(404, "人物脸图不存在")
        body = store.get_asset(req.body_asset_id) if req.body_asset_id else None
        scene = store.get_asset(req.scene_asset_id) if req.scene_asset_id else None
        job = _new_job("synthesize_compose", f"融图生图: {face['filename']}", total=1)

        async def _worker():
            try:
                from .workflow_runner import WorkflowRunner

                imgs = [Path(face["abs_path"])]
                if body:
                    imgs.append(Path(body["abs_path"]))
                if scene:
                    imgs.append(Path(scene["abs_path"]))
                out_dir = store.outputs_dir / "explorer_synth"
                out_dir.mkdir(parents=True, exist_ok=True)
                runner = WorkflowRunner()
                job["message"] = "正在提交 RunningHub (2102758266219864065) 融图生图..."
                res = await asyncio.to_thread(
                    runner.run_qwen21_edit,
                    imgs,
                    req.prompt,
                    out_dir,
                    aspect_ratio=req.aspect_ratio,
                )
                await asyncio.to_thread(store.scan_workspace)
                job["state"] = "done"
                job["progress"] = 1
                job["result"] = res if isinstance(res, dict) else {"output": str(res)}
                job["message"] = "融图已生成并入库 outputs/explorer_synth，请在资源库预览确认"
            except Exception as exc:
                job["state"] = "failed"
                job["message"] = str(exc)
            job["updated_at"] = _now_iso()

        _spawn(_worker())
        return {"job_id": job["id"]}

    @api.post("/synthesize/motion")
    async def synth_motion(req: SynthMotionReq):
        portrait = store.get_asset(req.portrait_asset_id)
        dance = store.get_asset(req.dance_asset_id)
        if not portrait or not dance:
            raise HTTPException(404, "请选择有效的人物图与驱动舞蹈视频")

        if not req.force:
            p_lbl = portrait["framing_label"]
            d_lbl = dance["framing_label"]
            if p_lbl and d_lbl:
                ok, reason = is_framing_compatible(p_lbl, d_lbl)
                if not ok:
                    raise HTTPException(400, f"景别不匹配已拦截：{reason}（如确认强制生成请勾选强制执行）")

        job = _new_job("synthesize_motion", f"动作迁移: {portrait['filename']}", total=1)

        async def _worker():
            try:
                from .workflow_runner import WorkflowRunner

                out_dir = store.outputs_dir / "explorer_synth"
                out_dir.mkdir(parents=True, exist_ok=True)
                runner = WorkflowRunner()
                job["message"] = "正在提交 RunningHub SCAIL2-V3 (2076665141367066626) 动作迁移..."
                res = await asyncio.to_thread(
                    runner.run_dance_scail2,
                    Path(portrait["abs_path"]),
                    Path(dance["abs_path"]),
                    out_dir,
                    width=req.width,
                    height=req.height,
                    fps=req.fps,
                )
                await asyncio.to_thread(store.scan_workspace)
                job["state"] = "done"
                job["progress"] = 1
                job["result"] = res if isinstance(res, dict) else {"output": str(res)}
                job["message"] = "动作迁移视频已生成并自动入库 outputs/explorer_synth"
            except Exception as exc:
                job["state"] = "failed"
                job["message"] = str(exc)
            job["updated_at"] = _now_iso()

        _spawn(_worker())
        return {"job_id": job["id"]}

    @api.get("/copywriting")
    async def list_copywriting(q: str = "", limit: int = 30):
        corpus = store.library_dir / "copywriting_corpus.jsonl"
        if not corpus.is_file():
            return {"items": []}
        items: list[dict[str, Any]] = []
        ql = q.strip().lower()
        for line in corpus.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                obj = json.loads(line)
            except Exception:
                continue
            if ql and ql not in json.dumps(obj, ensure_ascii=False).lower():
                continue
            items.append(obj)
        items.sort(key=lambda x: float(x.get("viral_score") or 0), reverse=True)
        return {"items": items[: max(1, min(limit, 100))]}

    return api
