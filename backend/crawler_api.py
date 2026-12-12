"""Assets, asynchronous media collection, and the existing CPU quality engines."""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from PIL import Image
from pydantic import Field

from .asset_catalog import AssetCatalog
from .quality_config import PublishFeedback, QualityRequest, RunID
from .core import Store, now, uid
from .persona_store import Input, ShortText

Category = Literal["characters", "outfits", "scenes", "dances"]
VideoPlatform = Literal["douyin", "bilibili", "kuaishou", "x"]
VIDEO_HOSTS = {
    "douyin": ("douyin.com",),
    "bilibili": ("bilibili.com", "b23.tv"),
    "kuaishou": ("kuaishou.com", "gifshow.com"),
    "x": ("x.com", "twitter.com"),
}
IMAGE_HOSTS = ("alicdn.com", "360buyimg.com", "pddpic.com", "yangkeduo.com", "huaban.com", "hbimg.huabanimg.com",
               "shopify.com", "shopee.com", "shopeemobile.com", "temu.com", "pbs.twimg.com")
EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".mp4", ".mov", ".webm", ".mkv"}
MAX_IMAGE = 16 * 1024 * 1024
MAX_MEDIA = 128 * 1024 * 1024


def allowed(url: str, domains: tuple[str, ...]) -> bool:
    parsed = urlsplit(url)
    return (parsed.scheme == "https" and not parsed.username and not parsed.password and
            parsed.port in {None, 443} and any(parsed.hostname == root or (parsed.hostname or "").endswith("." + root)
                                               for root in domains))


class Images(Input):
    prompt: str = Field(min_length=1, max_length=300)
    region: Literal["domestic", "intl", "all"] = "all"
    count: int = Field(8, ge=1, le=30)
    exclude_words: list[ShortText] = Field(default_factory=list, max_length=30)


class Videos(Input):
    keyword: str = Field(min_length=1, max_length=200)
    platform: VideoPlatform
    account_id: ShortText = "default"
    max_duration: float = Field(20, ge=5, le=120)
    count: int = Field(16, ge=1, le=30)
    candidate_id: ShortText | None = None
    scene: str = Field("", max_length=120)
    subject_mode: Literal["broad_showcase", "dance_strict"] = "broad_showcase"
    media_type: Literal["video", "carousel", "all"] = "video"
    sort_by_viral: bool = False
    use_vlm: bool = False


class Compile(Input):
    model: ShortText = "hailuo_i2v"
    scene: ShortText = "park_walk"
    hairstyle: ShortText = "ponytail"
    outfit_desc: str = Field("", max_length=1000)
    action_beats: str = Field("", max_length=3000)
    silent: bool = True
    extra_notes: str = Field("", max_length=2000)
    framing: ShortText = ""
    scene_detail: str = Field("", max_length=1000)
    lighting_detail: str = Field("", max_length=1000)
    duration_sec: float = Field(6, gt=0, le=60)
    first_frame_pose: str = Field("", max_length=40)
    negative_prompt: str = Field("", max_length=6000)
    allow_exaggerated_expression: bool = False


class AssetAudit(Input):
    asset_id: ShortText
    anchor_id: ShortText | None = None


class Crawlers:
    def __init__(self, db: Store, engine, root: Path, catalog: AssetCatalog | None = None):
        self.db, self.engine, self.root = db, engine, root
        self.catalog = catalog or AssetCatalog()
        self.tasks: set[asyncio.Task] = set()
        self.catalog_lock = asyncio.Lock()
        self.work = asyncio.Semaphore(2)
        db.execute("""CREATE TABLE IF NOT EXISTS atelier_candidates
                   (id TEXT PRIMARY KEY, platform TEXT, account TEXT, source TEXT, title TEXT, created TEXT)""")
        db.execute("""CREATE TABLE IF NOT EXISTS atelier_realism
                   (asset_id TEXT PRIMARY KEY,payload TEXT NOT NULL,checked_at TEXT NOT NULL)""")

    def progress(self, identifier: str, stage: str, progress: float, state: str = "running"):
        self.db.update_job(identifier, state, stage, progress)
        self.db.event("crawl", identifier, stage)

    def start(self, kind: str, body: Input, execute) -> str:
        if self.db.get("automation_paused", False):
            raise HTTPException(409, "自动化已急停")
        if len(self.tasks) >= 8:
            raise HTTPException(429, "采集队列繁忙，请等待现有任务")
        identifier = self.db.job("atelier_" + kind, body.model_dump(mode="json"))

        async def run():
            try:
                async with self.work:
                    self.assert_active()
                    await execute(identifier, body)
            except asyncio.CancelledError:
                self.progress(identifier, "采集已中断", 0, "paused")
                raise
            except HTTPException as exc:
                self.progress(identifier, str(exc.detail), 1, "failed")
            except Exception:
                self.progress(identifier, "采集失败，请检查网络、依赖或下载目录", 1, "failed")

        task = asyncio.create_task(run())
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)
        return identifier

    async def close(self):
        tasks = list(self.tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    def assert_active(self):
        if self.db.get("automation_paused", False):
            raise HTTPException(409, "采集已急停")

    async def quality_theme(self, identifier: str, body: QualityRequest):
        from .persona_store import Personas
        from .quality_config import QualityConfig, ROOT as workspace
        from .universal_crawler import UniversalCrawler
        import os

        config_path = os.environ.get("MOFLOW_QUALITY_CONFIG")
        config = QualityConfig.load(Path(config_path) if config_path else None)
        config.allow_loopback = False
        self.progress(identifier, "采集主题候选与 CPU 质检", .05)
        report = await UniversalCrawler().crawl_quality_theme(
            body, root=workspace, config=config, personas=Personas(self.db),
            should_continue=self.assert_active,
        )
        if report["status"] in {"completed", "completed_with_errors"}:
            state = "completed"
        else:
            state = "failed" if report["status"] == "FAILED" else "paused"
        self.progress(identifier, f"{report['status']} · 已入库 {report['indexed_assets']} 个素材", 1, state)

    async def images(self, identifier: str, body: Images):
        from .outfit_connectors import SHOPIFY_STORES, fetch_outfit_candidates
        from .outfit_qc import audit_outfit_image, make_headless_crop

        self.progress(identifier, "搜索公开服装图片", .05)
        candidates = await asyncio.to_thread(fetch_outfit_candidates, prompt=body.prompt, region=body.region,
                                             exclude_words=body.exclude_words, limit=min(100, body.count * 5))
        hosts = IMAGE_HOSTS + tuple(store["domain"] for store in SHOPIFY_STORES)
        added = 0
        self.root.mkdir(parents=True, exist_ok=True)
        async with httpx.AsyncClient(timeout=15, trust_env=False, follow_redirects=False) as client:
            with tempfile.TemporaryDirectory(dir=self.root) as staging:
                for index, item in enumerate(candidates):
                    self.assert_active()
                    if added >= body.count:
                        break
                    try:
                        if not allowed(item.url, hosts):
                            continue
                        key = hashlib.sha256(item.url.split("?")[0].encode()).hexdigest()[:20]
                        raw = Path(staging) / (key + ".download")
                        async with client.stream("GET", item.url) as response:
                            if response.status_code != 200 or not response.headers.get("content-type", "").startswith("image/"):
                                continue
                            size = 0
                            with raw.open("wb") as output:
                                async for chunk in response.aiter_bytes():
                                    size += len(chunk)
                                    if size > MAX_IMAGE:
                                        raise ValueError("图像文件过大")
                                    output.write(chunk)
                        with Image.open(raw) as image:
                            if image.width * image.height > 24_000_000:
                                continue
                            suffix = {"JPEG": ".jpg", "PNG": ".png", "WEBP": ".webp"}.get(image.format or "")
                            if not suffix:
                                continue
                            image.verify()
                        raw = raw.rename(raw.with_suffix(suffix))
                        self.progress(identifier, "CPU 骨骼审核与无头裁切", .2 + .70 * index / max(len(candidates), 1))
                        report = await asyncio.to_thread(audit_outfit_image, raw, title=item.title,
                                                        tags=item.tags, style_hint=item.style_hint, prompt=body.prompt)
                        if not report.get("passed") or report.get("neck_y_ratio") is None:
                            continue
                        crop = Path(staging) / (key + "-crop.jpg")
                        if not await asyncio.to_thread(make_headless_crop, raw, crop, report["neck_y_ratio"]):
                            continue
                        self.assert_active()
                        async with self.catalog_lock:
                            existing = self.catalog.list_items("outfits")
                            if any(i["path"].endswith(raw.name) or (report.get("dhash") and
                                    i.get("qc", {}).get("dhash") == report["dhash"]) for i in existing):
                                continue
                            target = self.catalog.root / "outfits" / "fashion" / crop.name
                            target.parent.mkdir(parents=True, exist_ok=True)
                            target.write_bytes(crop.read_bytes())
                            self.catalog.register(raw, "outfits", "fashion", title=item.title,
                                prompt_hint=body.prompt, qc_report={**report, "headless": str(target.resolve())})
                        added += 1
                    except (httpx.HTTPError, ValueError, OSError, Image.DecompressionBombError):
                        continue
        self.progress(identifier, f"服装图已入库 {added} 张", 1, "completed")

    async def search(self, body: Videos) -> list[dict]:
        self.assert_active()
        if body.account_id != "default":
            accounts = self.db.query("""SELECT coalesce(m.platform,'douyin') platform FROM accounts a
                LEFT JOIN atelier_accounts m ON a.id=m.id WHERE a.id=?""", (body.account_id,))
            if not accounts or accounts[0]["platform"] != body.platform:
                raise HTTPException(422, "选择的账号不属于这个视频平台")
        if body.platform == "douyin":
            if body.sort_by_viral or body.media_type != "video":
                if hasattr(self.engine.platform, "smart_search"):
                    rows = await self.engine.platform.smart_search(
                        body.keyword, body.account_id, media_type=body.media_type, count=body.count,
                    )
                else:
                    rows = await self.engine.platform.search(body.keyword, body.account_id, count=body.count)
            else:
                rows = await self.engine.platform.search(body.keyword, body.account_id, count=body.count)
        elif body.platform == "kuaishou":
            from .kuaishou_crawler import KuaishouBrowserCrawler
            ks = getattr(self, "_kuaishou_crawler", None)
            if ks is None:
                ks = KuaishouBrowserCrawler()
                self._kuaishou_crawler = ks
            posts = await ks.search(body.keyword, account=body.account_id, media_type=body.media_type, count=body.count)
            rows = [{
                "id": p.post_id, "title": p.title, "caption_full": p.caption_full,
                "duration": p.duration, "source": p.source_url, "cover": p.cover_url,
                "media_type": p.media_type, "viral_score": p.viral_score, "stats": p.stats,
                "images": p.image_urls, "hashtags": p.hashtags,
            } for p in posts]
        elif body.platform == "bilibili" and (body.sort_by_viral or body.media_type != "video"):
            from .bili_crawler import build_bili_session, search_bili_articles, search_bili_videos
            def _bili_fetch():
                s = build_bili_session()
                out_posts = []
                if body.media_type in {"video", "all"}:
                    out_posts.extend(search_bili_videos(s, body.keyword, max_duration=body.max_duration, enrich_top=min(16, body.count)))
                if body.media_type in {"carousel", "all"}:
                    out_posts.extend(search_bili_articles(s, body.keyword, max_articles=min(12, body.count)))
                return [{
                    "id": p.post_id, "title": p.title, "caption_full": p.caption_full,
                    "duration": p.duration, "source": p.source_url, "cover": p.cover_url,
                    "media_type": p.media_type, "viral_score": p.viral_score, "stats": p.stats,
                    "images": p.image_urls, "hashtags": p.hashtags,
                } for p in out_posts[:body.count]]
            rows = await asyncio.to_thread(_bili_fetch)
        else:
            rows = await self.engine.libreget.search(body.keyword, body.platform, body.count)
        if not isinstance(rows, list):
            raise HTTPException(502, "视频搜索结果格式无法识别")
        entries = []
        self.db.execute("DELETE FROM atelier_candidates WHERE created<?",
                        ((datetime.now(timezone.utc) - timedelta(days=1)).isoformat(),))
        for row in rows[:body.count]:
            if not isinstance(row, dict):
                continue
            value = row.get("duration")
            try:
                duration = float(value) if value else None
            except (TypeError, ValueError):
                duration = None
            if duration is not None and not 5 <= duration <= body.max_duration:
                continue
            source = str(row.get("source") or row.get("url") or row.get("webpage_url") or "")
            external_id = str(row.get("id") or "")
            if not source and re.fullmatch(r"[A-Za-z0-9_-]{1,96}", external_id):
                source = {"douyin": "https://www.douyin.com/video/", "kuaishou": "https://www.kuaishou.com/short-video/",
                          "bilibili": "https://www.bilibili.com/video/"}[body.platform] + external_id
            try:
                if not allowed(source, VIDEO_HOSTS[body.platform]):
                    continue
            except ValueError:
                continue
            identifier = uid()
            title = str(row.get("title") or "未命名作品")[:200]
            self.db.execute("INSERT INTO atelier_candidates VALUES (?,?,?,?,?,?)",
                            (identifier, body.platform, body.account_id, source, title, now()))
            cover = str(row.get("cover") or row.get("thumbnail") or "")
            entries.append({"id": identifier, "title": title, "duration": duration,
                            "source": source, "cover": cover if cover.startswith("https://") else ""})
        return entries

    def candidate(self, body: Videos) -> dict:
        rows = self.db.query("SELECT * FROM atelier_candidates WHERE id=? AND platform=? AND account=?",
                             (body.candidate_id, body.platform, body.account_id))
        if not rows:
            raise HTTPException(404, "候选已失效，请重新搜索")
        return rows[0]

    async def video(self, identifier: str, body: Videos):
        from .local_vision_qc import audit_dance_video
        row = self.candidate(body)
        self.progress(identifier, "下载平台候选视频", .15)
        download_id = self.db.job("download", {"input": row["source"], "account": body.account_id})
        self.db.update_job(download_id, "running", "下载质检候选")
        try:
            asset_ids = await self.engine.download({"input": row["source"], "account": body.account_id}, download_id)
        except BaseException as exc:
            self.db.update_job(download_id, "paused" if isinstance(exc, asyncio.CancelledError) else "failed", "视频下载中止")
            raise
        self.db.update_job(download_id, "completed", "候选视频已下载", 1)
        self.progress(identifier, "CPU 检查单人、首帧与清晰度", .65)
        added = 0
        for asset_id in asset_ids or []:
            rows = self.db.query("SELECT path FROM assets WHERE id=? AND kind='video'", (asset_id,))
            if not rows:
                continue
            path = Path(rows[0]["path"])
            report = await asyncio.to_thread(
                audit_dance_video,
                path,
                max_duration=body.max_duration,
                subject_mode=body.subject_mode,
                target_scene=body.scene,
                use_ollama=body.use_vlm,
            )
            self.assert_active()
            if report.get("passed"):
                async with self.catalog_lock:
                    self.catalog.register(path, "dances", "gesture", title=row["title"], prompt_hint=body.keyword,
                                          qc_report=report, copy_file=False)
                added += 1
            else:
                self.db.event("crawl_qc", identifier, "；".join(report.get("reasons", [])) or "舞蹈未通过质检")
        self.progress(identifier, f"舞蹈库已入库 {added} 条", 1, "completed")

    async def audit(self, path: Path, anchor: Path | None = None, asset_id: str | None = None):
        from .ai_realism_gate import audit_realism
        kwargs = {"anchor_path": anchor} if anchor else {}
        async with self.work:
            result = await asyncio.to_thread(audit_realism, path, **kwargs)
        if asset_id:
            self.db.execute("INSERT OR REPLACE INTO atelier_realism VALUES (?,?,?)",
                            (asset_id, json.dumps(result, ensure_ascii=False), now()))
        self.db.event("realism", path.name if re.fullmatch(r"[0-9a-f]{32}", path.stem) else "media",
                      "真实度通过" if result.get("passed") else "真实度需复核")
        return result

    def asset_path(self, identifier: str) -> Path:
        rows = self.db.query("SELECT path FROM assets WHERE id=?", (identifier,))
        if not rows or not (path := Path(rows[0]["path"])).is_file():
            raise HTTPException(404, "素材不存在")
        return path


def router(service: Crawlers) -> APIRouter:
    api = APIRouter(prefix="/api/v1")

    @api.get("/catalog/{category}")
    async def catalog(category: Category):
        async with service.catalog_lock:
            rows = service.catalog.list_items(category)
        return {"items": [{"id": row["id"], "category": row["category"], "tag": row["tag"], "title": row["title"],
                          "added_at": row["added_at"], "headless": bool(row["qc"].get("headless")),
                          "prompt_hint": row["prompt_hint"]} for row in reversed(rows)]}

    @api.get("/catalog/{category}/{identifier}/file")
    async def media(category: Category, identifier: str, variant: Literal["original", "headless"] = "original"):
        async with service.catalog_lock:
            rows = service.catalog.list_items(category)
        row = next((row for row in rows if row["id"] == identifier), None)
        if not row:
            raise HTTPException(404, "素材不存在")
        value = row["qc"].get("headless") if variant == "headless" else row["path"]
        if not value or not (path := Path(value).resolve()).is_file() or path.suffix.lower() not in EXTENSIONS:
            raise HTTPException(404, "素材文件不可用")
        if variant == "headless" and not path.is_relative_to(service.catalog.root.resolve() / "outfits"):
            raise HTTPException(404, "裁切素材不可用")
        return FileResponse(path)

    @api.post("/crawl/images", status_code=202)
    async def images(body: Images):
        return {"job_id": service.start("images", body, service.images)}

    @api.post("/crawl/videos")
    async def videos(body: Videos):
        if body.candidate_id:
            service.candidate(body)
            return {"job_id": service.start("video", body, service.video)}
        return {"items": await service.search(body)}

    @api.post("/crawl/quality", status_code=202)
    async def quality_theme(body: QualityRequest):
        body = body.model_copy(update={"run_id": body.run_id or uid()})
        return {"job_id": service.start("quality", body, service.quality_theme), "run_id": body.run_id}

    @api.get("/crawl/quality/{run_id}")
    def quality_report(run_id: RunID):
        from .quality_config import ROOT
        from .quality_pipeline import load_report

        report = load_report(ROOT, run_id)
        if report is None:
            raise HTTPException(404, "采集报告尚未生成")
        return report

    @api.post("/crawl/quality/feedback")
    def quality_feedback(body: PublishFeedback):
        from .quality_config import ROOT
        from .quality_feedback import save_feedback

        return {"saved": save_feedback(ROOT / "data" / "quality_crawl", body)}

    @api.post("/crawl/kuaishou/login")
    async def kuaishou_login(account_id: str = Query("default", max_length=80)):
        from .kuaishou_crawler import KuaishouBrowserCrawler
        ks = getattr(service, "_kuaishou_crawler", None)
        if ks is None:
            ks = KuaishouBrowserCrawler()
            service._kuaishou_crawler = ks
        return await ks.open_login(account_id)

    @api.get("/copywriting")
    async def search_copywriting(
        query: str = Query("", max_length=200),
        platform: str = Query("", max_length=32),
        scene: str = Query("", max_length=120),
        media_type: str = Query("", max_length=32),
        limit: int = Query(30, ge=1, le=200),
    ):
        from .viral_ranker import CopywritingCorpus
        corpus = CopywritingCorpus()
        return {"items": await asyncio.to_thread(
            corpus.search, query=query, platform=platform, scene=scene, media_type=media_type, limit=limit,
        )}

    @api.get("/prompts/search")
    async def search_prompts(query: str = Query("", max_length=200), model: str = "", limit: int = Query(20, ge=1, le=50)):
        from .prompt_library import search_prompts as search
        return {"items": await asyncio.to_thread(search, query, model, limit)}

    @api.post("/prompts/sync")
    async def sync_prompts():
        from .prompt_library import sync_community_prompts
        async with service.catalog_lock:
            return await asyncio.to_thread(sync_community_prompts)

    @api.post("/prompts/compile")
    async def compile_prompt(body: Compile):
        from .prompt_library import PromptCompiler
        return PromptCompiler.compile(**body.model_dump(exclude_unset=True))

    @api.post("/realism/audit")
    async def audit(file: UploadFile = File(...), anchor_id: str | None = Query(None)):
        suffix = Path(file.filename or "").suffix.lower()
        if suffix not in EXTENSIONS:
            raise HTTPException(422, "请选择支持的图片或视频")
        anchor = service.asset_path(anchor_id) if anchor_id else None
        service.root.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=service.root) as staging:
            path = Path(staging) / (uid() + suffix)
            with path.open("wb") as output:
                total = 0
                while chunk := await file.read(1024 * 1024):
                    total += len(chunk)
                    if total > MAX_MEDIA:
                        raise HTTPException(413, "质检文件上限为 128 MB")
                    output.write(chunk)
            return await service.audit(path, anchor)

    @api.post("/realism/audit/asset")
    async def audit_asset(body: AssetAudit):
        path = service.asset_path(body.asset_id)
        anchor = service.asset_path(body.anchor_id) if body.anchor_id else None
        return await service.audit(path, anchor, body.asset_id)

    @api.get("/realism/reports")
    def reports():
        return {row["asset_id"]: json.loads(row["payload"]) for row in service.db.query(
            "SELECT asset_id,payload FROM atelier_realism ORDER BY checked_at DESC LIMIT 200")}

    @api.get("/atelier/jobs/{identifier}")
    def job(identifier: str):
        rows = service.db.query("SELECT id,state,message,progress FROM jobs WHERE id=? AND kind LIKE 'atelier_%'",
                                (identifier,))
        if not rows:
            raise HTTPException(404, "采集任务不存在")
        return rows[0]

    return api

