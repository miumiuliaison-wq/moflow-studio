"""Lightweight REST bridge endpoints for DeepSeek Harness (DSH) native plugin.

Reuses MemoryStore, WorkflowRunner, crawl scripts, and outputs directory with zero rewrites.
"""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import Field

from .core import now, uid
from .memory_store import MemoryStore
from .persona_store import Input, ShortText

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "scripts"
DATA_DIR = REPO_ROOT / "data"
LIBRARY_DIR = DATA_DIR / "library"
OUTPUTS_DIR = DATA_DIR / "outputs"
MEDIA_EXTS = {".mp4", ".mov", ".webm", ".png", ".jpg", ".jpeg", ".webp"}
IMG_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
VID_EXTS = {".mp4", ".mov", ".webm"}


class DedupCheck(Input):
    account_id: str = Field("", max_length=80)
    ref_video: str = Field("", max_length=500)
    outfit_tag: str = Field("", max_length=120)
    scene_tag: str = Field("", max_length=120)
    character_id: str = Field("", max_length=120)
    prompt: str = Field("", max_length=4000)
    cooldown_window: int = Field(5, ge=1, le=50)


class MemoryRecord(Input):
    account_id: str = Field("", max_length=80)
    route: str = Field("dance", max_length=40)
    topic: str = Field("", max_length=200)
    outfit_tag: str = Field("", max_length=120)
    scene_tag: str = Field("", max_length=120)
    character_id: str = Field("", max_length=120)
    reference_video: str = Field("", max_length=500)
    prompt: str = Field("", max_length=4000)
    output_path: str = Field("", max_length=500)
    charged_points: float = Field(0.0, ge=0.0, le=100000.0)
    traffic_notes: str = Field("", max_length=1000)
    published_platform: str = Field("", max_length=40)
    target_id: str = Field("", max_length=500)


class DanceCrawlReq(Input):
    queries: list[ShortText] = Field(min_length=1, max_length=12)
    target: int = Field(10, ge=1, le=30)
    tag: ShortText = "dsh_dance"
    folder: ShortText = "dsh_fresh"


class AnimeCrawlReq(Input):
    character: ShortText
    mode: Literal["design", "fanart"] = "design"
    target: int = Field(6, ge=1, le=20)
    full_body: bool = True


class XCrawlReq(Input):
    urls: list[str] = Field(default_factory=list, max_length=30)
    user: str = Field("", max_length=80)
    query: str = Field("", max_length=200)
    media_type: Literal["all", "image", "video"] = "all"
    max: int = Field(20, ge=1, le=60)
    folder: str = Field("", max_length=80)
    qc: bool = False


class PipelineRunReq(Input):
    pipeline: Literal["anime_to_real", "account1_real", "account2_dance", "custom_script"]
    account_id: str = Field("", max_length=80)
    name: str = Field("", max_length=120)
    design_image: str = Field("", max_length=500)
    ref_video: str = Field("", max_length=500)
    scene: str = Field("park", max_length=80)
    skip_bg_swap: bool = True
    denoise: float = Field(0.55, ge=0.2, le=0.9)
    bounce: float = Field(0.55, ge=0.1, le=1.0)
    script_name: str = Field("", max_length=120)
    script_args: list[str] = Field(default_factory=list, max_length=20)
    allow_duplicate: bool = False


class PromptLintReq(Input):
    prompt: str = Field(min_length=1, max_length=6000)
    model: str = Field("", max_length=60)
    target_framing: str = Field("", max_length=40)
    num_images: int = Field(1, ge=1, le=6)
    duration_sec: float = Field(6, gt=0, le=60)
    first_frame_pose: str = Field("", max_length=40)
    negative_prompt: str = Field("", max_length=6000)
    allow_exaggerated_expression: bool = False


class FramingClassifyReq(Input):
    media_path: str = Field("", max_length=500)
    portrait_path: str = Field("", max_length=500)
    dance_path: str = Field("", max_length=500)
    sample_frames: int = Field(5, ge=1, le=15)
    allow_adjacent: bool = False


class UserMemoryRememberReq(Input):
    rule: str = Field(min_length=4, max_length=1000)
    category: str = Field("prompt_rule", max_length=40)
    evidence: str = Field("", max_length=500)
    importance: int = Field(4, ge=1, le=5)


class UserMemoryForgetReq(Input):
    memory_id: str = Field("", max_length=80)
    keyword: str = Field("", max_length=200)


class PromptLearnReq(Input):
    title: str = Field(min_length=2, max_length=200)
    prompt: str = Field(min_length=20, max_length=6000)
    model: str = Field("qwen21_headswap_scene", max_length=60)
    tags: list[str] = Field(default_factory=list, max_length=20)
    framing: str = Field("", max_length=40)
    notes: str = Field("", max_length=1000)


class ProcessJobs:
    """Tracks background Python script jobs spawned from DSH chat."""

    def __init__(self, log_root: Path):
        self.log_root = log_root / "dsh_jobs"
        self.log_root.mkdir(parents=True, exist_ok=True)
        self.jobs: dict[str, dict[str, Any]] = {}
        self.procs: dict[str, subprocess.Popen[Any]] = {}

    def spawn(self, kind: str, title: str, args: list[str]) -> dict[str, Any]:
        job_id = uid()
        log_path = self.log_root / f"{job_id}.log"
        log_handle = log_path.open("w", encoding="utf-8", buffering=1)
        cmd = [sys.executable, "-u", *args]
        creationflags = 0x08000000 if os.name == "nt" else 0
        proc = subprocess.Popen(
            cmd,
            cwd=str(REPO_ROOT),
            stdout=log_handle,
            stderr=subprocess.STDOUT,
            creationflags=creationflags,
        )
        info = {
            "id": job_id,
            "kind": kind,
            "title": title,
            "pid": proc.pid,
            "state": "running",
            "started_at": now(),
            "log_path": str(log_path),
            "cmd": " ".join(args),
        }
        self.jobs[job_id] = info
        self.procs[job_id] = proc
        return info

    def _refresh(self, job_id: str) -> dict[str, Any]:
        info = self.jobs[job_id]
        proc = self.procs.get(job_id)
        if proc is not None:
            rc = proc.poll()
            if rc is not None:
                info["state"] = "completed" if rc == 0 else "failed"
                info["exit_code"] = rc
        log_path = Path(info["log_path"])
        if log_path.is_file():
            try:
                lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
                info["tail"] = "\n".join(lines[-25:])
            except OSError:
                info["tail"] = ""
        return info

    def list(self) -> list[dict[str, Any]]:
        return [self._refresh(jid) for jid in reversed(list(self.jobs))]

    def get(self, job_id: str) -> dict[str, Any]:
        if job_id not in self.jobs:
            raise HTTPException(404, "后台任务不存在")
        return self._refresh(job_id)

    def stop(self, job_id: str) -> dict[str, Any]:
        if job_id not in self.jobs:
            raise HTTPException(404, "后台任务不存在")
        proc = self.procs.get(job_id)
        if proc is not None and proc.poll() is None:
            proc.terminate()
            time.sleep(0.2)
            if proc.poll() is None:
                proc.kill()
        self.jobs[job_id]["state"] = "cancelled"
        return self._refresh(job_id)

    def stop_all(self) -> None:
        for jid, proc in list(self.procs.items()):
            if proc.poll() is None:
                try:
                    proc.terminate()
                except OSError:
                    pass
                self.jobs[jid]["state"] = "cancelled"


def _safe_script(name: str) -> Path:
    if not name or "/" in name or "\\" in name or ".." in name or not name.endswith(".py"):
        raise HTTPException(422, "仅允许运行 d:/末流/scripts/ 下的 .py 文件")
    path = (SCRIPTS_DIR / name).resolve()
    if not path.is_relative_to(SCRIPTS_DIR.resolve()) or not path.is_file():
        raise HTTPException(404, f"脚本不存在: {name}")
    return path


def _safe_output(rel_or_abs: str) -> Path:
    raw = Path(rel_or_abs)
    path = raw.resolve() if raw.is_absolute() else (OUTPUTS_DIR / raw).resolve()
    if not path.is_relative_to(OUTPUTS_DIR.resolve()) or not path.is_file():
        raise HTTPException(404, "成品文件不存在或超出允许目录")
    if path.suffix.lower() not in MEDIA_EXTS:
        raise HTTPException(422, "不支持的媒体扩展名")
    return path


def _safe_data_media(rel_or_abs: str) -> Path:
    raw = Path(rel_or_abs)
    path = raw.resolve() if raw.is_absolute() else (DATA_DIR / raw).resolve()
    if not path.is_relative_to(DATA_DIR.resolve()) or not path.is_file():
        raise HTTPException(404, "素材文件不存在或超出允许目录")
    if path.suffix.lower() not in MEDIA_EXTS:
        raise HTTPException(422, "不支持的媒体扩展名")
    return path


def router(db, root: Path, memory: MemoryStore | None = None, vault=None) -> tuple[APIRouter, ProcessJobs]:
    from .core import SecretVault
    from .x_crawler import XBrowserSession

    mem = memory or MemoryStore()
    x_session = XBrowserSession(vault=vault or SecretVault())
    jobs = ProcessJobs(root)
    api = APIRouter(prefix="/api/v1/atelier")

    @api.get("/memory/summary")
    def memory_summary(limit: int = Query(20, ge=1, le=100)):
        return mem.summary(limit=limit)

    @api.post("/memory/check-dedup")
    def memory_check_dedup(body: DedupCheck):
        return mem.check_duplicate(**body.model_dump())

    @api.post("/memory/record")
    def memory_record(body: MemoryRecord):
        if body.target_id:
            updated = mem.update_traffic_note(body.target_id, body.traffic_notes, body.published_platform)
            if not updated:
                raise HTTPException(404, "未找到对应的记忆记录")
            return updated
        data = body.model_dump()
        if body.published_platform:
            data["published_platforms"] = [body.published_platform]
        return mem.record_publish(data)

    @api.post("/memory/backfill")
    def memory_backfill():
        return mem.backfill_existing_outputs()

    @api.get("/memory/unused-dances")
    def memory_unused_dances(account_id: str = "", folder: str = "", limit: int = Query(30, ge=1, le=100)):
        return mem.list_unused_dances(account_id=account_id, folder=folder, limit=limit)

    @api.get("/memory/recommend")
    def memory_recommend(remaining_points: float | None = None, preferred_route: str | None = None):
        plan = mem.recommend_next_plan(remaining_points=remaining_points, preferred_route=preferred_route)
        plan["summary"] = mem.summary(limit=5)
        return plan

    @api.post("/crawl/dances", status_code=202)
    def crawl_dances(body: DanceCrawlReq):
        if db.get("automation_paused", False):
            raise HTTPException(409, "自动化已急停")
        out_dir = REPO_ROOT / "data" / "library" / "dances" / body.folder
        args = [
            str(SCRIPTS_DIR / "crawl_and_qc_dances.py"),
            "--target", str(body.target),
            "--tag", body.tag,
            "--out-dir", str(out_dir),
            "--queries", *body.queries,
        ]
        return jobs.spawn("crawl_dances", f"采集舞蹈({body.target}条) -> {body.folder}", args)

    @api.post("/crawl/anime", status_code=202)
    def crawl_anime(body: AnimeCrawlReq):
        if db.get("automation_paused", False):
            raise HTTPException(409, "自动化已急停")
        args = [
            str(SCRIPTS_DIR / "crawl_anime.py"),
            "--character", body.character,
            "--mode", body.mode,
            "--target", str(body.target),
        ]
        if body.full_body:
            args.append("--full-body")
        return jobs.spawn("crawl_anime", f"采集二次元角色({body.character}, {body.mode})", args)

    @api.post("/crawl/x", status_code=202)
    def crawl_x(body: XCrawlReq):
        if db.get("automation_paused", False):
            raise HTTPException(409, "自动化已急停")
        clean_urls = [u.strip() for u in body.urls if u and u.strip()]
        if not clean_urls and not body.user.strip() and not body.query.strip():
            raise HTTPException(422, "请至少提供 urls、user 或 query 之一")
        if (body.user.strip() or body.query.strip()) and not x_session.has_auth_cookie():
            raise HTTPException(409, "抓取 X 博主主页或关键词搜索需要先登录 X 账号，请先调用 POST /api/v1/atelier/x/login 或在侧边栏点击登录 X")
        args = [
            str(SCRIPTS_DIR / "crawl_x.py"),
            "--media-type", body.media_type,
            "--max", str(body.max),
        ]
        if clean_urls:
            args.extend(["--urls", *clean_urls])
        if body.user.strip():
            args.extend(["--user", body.user.strip()])
        if body.query.strip():
            args.extend(["--query", body.query.strip()])
        if body.folder.strip():
            args.extend(["--folder", body.folder.strip()])
        if body.qc:
            args.append("--qc")
        label = body.user.strip() or body.query.strip() or f"{len(clean_urls)}条推文"
        return jobs.spawn("crawl_x", f"采集 X/推特媒体({label}, {body.media_type})", args)

    @api.get("/x/status")
    def x_status():
        return x_session.status()

    @api.post("/x/login")
    async def x_login():
        return x_session.start_login_async()

    @api.post("/pipelines/run", status_code=202)
    def run_pipeline(body: PipelineRunReq):
        if db.get("automation_paused", False):
            raise HTTPException(409, "自动化已急停")
        if body.ref_video and not body.allow_duplicate:
            check = mem.check_duplicate(
                account_id=body.account_id or ("account3_anime" if body.pipeline == "anime_to_real" else "account2_dance"),
                ref_video=body.ref_video,
                character_id=body.name,
            )
            if check["blocked"]:
                raise HTTPException(409, "记忆库防重拦截：" + "；".join(c["message"] for c in check["conflicts"]))

        if body.pipeline == "anime_to_real":
            if not body.name or not body.design_image or not body.ref_video:
                raise HTTPException(422, "anime_to_real 需要 name、design_image、ref_video")
            args = [
                str(SCRIPTS_DIR / "run_anime_to_real_video.py"),
                "--name", body.name,
                "--design", body.design_image,
                "--video", body.ref_video,
                "--scene", body.scene,
                "--denoise", str(body.denoise),
                "--bounce", str(body.bounce),
            ]
            if body.skip_bg_swap:
                args.append("--skip-bg-swap")
            return jobs.spawn("pipeline", f"二次元转真人: {body.name}", args)

        if body.pipeline == "account1_real":
            script = _safe_script(body.script_name or "run_college_10_v2.py")
            return jobs.spawn("pipeline", f"1号素人产线: {script.name}", [str(script), *body.script_args])

        if body.pipeline == "account2_dance":
            script = _safe_script(body.script_name or "run_account2_spicy_batch4_10.py")
            return jobs.spawn("pipeline", f"2号热舞产线: {script.name}", [str(script), *body.script_args])

        script = _safe_script(body.script_name)
        return jobs.spawn("pipeline", f"脚本任务: {script.name}", [str(script), *body.script_args])

    @api.get("/pipelines/jobs")
    def list_jobs():
        return {"items": jobs.list()}

    @api.get("/pipelines/jobs/{job_id}")
    def get_job(job_id: str):
        return jobs.get(job_id)

    @api.post("/pipelines/jobs/{job_id}/stop")
    def stop_job(job_id: str):
        return jobs.stop(job_id)

    @api.get("/outputs/recent")
    def recent_outputs(limit: int = Query(18, ge=1, le=60)):
        items: list[dict[str, Any]] = []
        if OUTPUTS_DIR.is_dir():
            mp4s = sorted(OUTPUTS_DIR.rglob("*.mp4"), key=lambda p: p.stat().st_mtime, reverse=True)
            for p in mp4s[:limit]:
                rel = p.relative_to(OUTPUTS_DIR).as_posix()
                items.append({
                    "name": p.parent.name + "/" + p.name,
                    "rel_path": rel,
                    "path": str(p),
                    "size_mb": round(p.stat().st_size / (1024 * 1024), 2),
                    "mtime": p.stat().st_mtime,
                })
        return {"items": items}

    @api.get("/outputs/file")
    def output_file(path: str = Query(..., min_length=1, max_length=500)):
        target = _safe_output(path)
        return FileResponse(target)

    @api.get("/library/file")
    def library_file(path: str = Query(..., min_length=1, max_length=500)):
        target = _safe_data_media(path)
        return FileResponse(target)

    @api.get("/library/browse")
    def browse_library(
        kind: Literal["anime", "outfits", "dances", "characters", "x_media", "published"] = "anime",
        folder: str = "",
        limit: int = Query(60, ge=1, le=200),
    ):
        from .memory_store import extract_bv

        if kind == "published":
            items: list[dict[str, Any]] = []
            seen: set[str] = set()
            for r in reversed(mem.index_records(limit=300)):
                plats = r.get("published_platforms") or []
                if plats:
                    key = str(r.get("output_path") or r.get("id") or "")
                    seen.add(key.lower())
                    items.append({
                        "id": r.get("id", ""),
                        "title": r.get("topic") or r.get("outfit_tag") or Path(key).name,
                        "platforms": plats,
                        "path": str(r.get("output_path") or ""),
                        "rel_path": Path(r["output_path"]).resolve().relative_to(DATA_DIR.resolve()).as_posix()
                        if r.get("output_path") and Path(r["output_path"]).is_file() and Path(r["output_path"]).resolve().is_relative_to(DATA_DIR.resolve())
                        else "",
                        "at": r.get("at", ""),
                        "traffic_notes": r.get("traffic_notes", ""),
                        "state": "published",
                    })
            try:
                rows = db.query(
                    """SELECT s.id, s.publish_at, s.payload, d.platform, d.state, d.message, d.updated
                       FROM scheduled_posts s JOIN atelier_deliveries d ON d.post_id = s.id
                       WHERE d.state IN ('published', 'simulated', 'queued', 'review')
                       ORDER BY d.updated DESC LIMIT 100"""
                )
                for row in rows:
                    p_data = json.loads(row["payload"])
                    asset_rows = db.query("SELECT path FROM assets WHERE id=?", (p_data.get("asset_id", ""),))
                    apath = str(asset_rows[0]["path"]) if asset_rows else ""
                    if apath and apath.lower() in seen and row["state"] == "published":
                        continue
                    rel = ""
                    if apath and Path(apath).is_file() and Path(apath).resolve().is_relative_to(DATA_DIR.resolve()):
                        rel = Path(apath).resolve().relative_to(DATA_DIR.resolve()).as_posix()
                    items.append({
                        "id": row["id"],
                        "title": p_data.get("title") or "排期作品",
                        "platforms": [row["platform"]],
                        "path": apath,
                        "rel_path": rel,
                        "at": row["updated"] or row["publish_at"],
                        "traffic_notes": row["message"] or "",
                        "state": row["state"],
                    })
            except Exception:
                pass
            return {"kind": kind, "folders": [], "total": len(items), "items": items[:limit]}

        roots_map: dict[str, tuple[list[Path], set[str]]] = {
            "anime": ([LIBRARY_DIR / "anime_designs", LIBRARY_DIR / "anime"], IMG_EXTS),
            "outfits": ([LIBRARY_DIR / "outfits"], IMG_EXTS),
            "dances": ([LIBRARY_DIR / "dances"], VID_EXTS),
            "characters": ([LIBRARY_DIR / "characters"], IMG_EXTS),
            "x_media": ([LIBRARY_DIR / "x_media"], MEDIA_EXTS),
        }
        roots, exts = roots_map[kind]
        used_bvs = {r.get("ref_video_bv") for r in mem.index_records(limit=500) if r.get("ref_video_bv")}

        files: list[Path] = []
        if kind == "characters" and DATA_DIR.is_dir():
            for p in sorted(DATA_DIR.glob("character_anchor*")):
                if p.is_file() and p.suffix.lower() in exts:
                    files.append(p)
        for root in roots:
            if root.is_dir():
                for p in root.rglob("*"):
                    if p.is_file() and p.suffix.lower() in exts and not p.stem.endswith("_upload"):
                        files.append(p)

        folders_set: set[str] = set()
        entries: list[dict[str, Any]] = []
        for p in sorted(files, key=lambda x: x.stat().st_mtime, reverse=True):
            try:
                rel = p.resolve().relative_to(DATA_DIR.resolve()).as_posix()
            except ValueError:
                continue
            parts = rel.split("/")
            sub = parts[2] if len(parts) >= 4 else (parts[1] if len(parts) >= 3 else "root")
            folders_set.add(sub)
            if folder and folder != sub:
                continue
            bv = extract_bv(p.name) if kind == "dances" else ""
            entries.append({
                "name": p.name,
                "folder": sub,
                "path": str(p),
                "rel_path": rel,
                "media_type": "video" if p.suffix.lower() in VID_EXTS else "image",
                "size_mb": round(p.stat().st_size / (1024 * 1024), 2),
                "bv": bv,
                "used": bool(bv and bv in used_bvs),
            })
        return {"kind": kind, "folders": sorted(folders_set), "total": len(entries), "items": entries[:limit]}

    @api.post("/outputs/register-asset")
    def register_output_asset(path: str = Query(..., min_length=1, max_length=500)):
        """Register a local generated MP4 into SQLite `assets` so scheduler_service can publish it to Douyin/Kuaishou."""
        target = _safe_output(path)
        existing = db.query("SELECT id FROM assets WHERE path=?", (str(target),))
        if existing:
            return {"asset_id": existing[0]["id"], "path": str(target), "reused": True}
        asset_id = uid()
        kind = "video" if target.suffix.lower() in {".mp4", ".mov", ".webm"} else "image"
        db.execute(
            "INSERT INTO assets VALUES (?,?,?,?,?,?,?,?,?)",
            (
                asset_id,
                f"atelier:{target.parent.name}/{target.name}",
                kind,
                str(target),
                "",
                target.stat().st_size,
                now(),
                0,
                json.dumps({"title": target.parent.name, "source": "atelier_output"}, ensure_ascii=False),
            ),
        )
        return {"asset_id": asset_id, "path": str(target), "reused": False}

    @api.post("/prompt/lint")
    def prompt_lint(body: PromptLintReq):
        from .prompt_library import PromptCompiler

        return PromptCompiler.lint_and_score(
            body.prompt,
            model=body.model,
            target_framing=body.target_framing,
            num_images=body.num_images,
            duration_sec=body.duration_sec,
            first_frame_pose=body.first_frame_pose,
            negative_prompt=body.negative_prompt,
            allow_exaggerated_expression=body.allow_exaggerated_expression,
        )

    @api.post("/framing/classify")
    async def framing_classify(body: FramingClassifyReq):
        from .framing_classifier import classify_media_file, is_framing_compatible

        if body.portrait_path and body.dance_path:
            p_res = await asyncio.to_thread(classify_media_file, body.portrait_path, 1)
            d_res = await asyncio.to_thread(classify_media_file, body.dance_path, body.sample_frames)
            ok, reason = is_framing_compatible(p_res.label, d_res.label, allow_adjacent=body.allow_adjacent)
            return {
                "compatible": ok,
                "reason": reason,
                "portrait": p_res.to_dict(),
                "dance": d_res.to_dict(),
            }
        if not body.media_path:
            raise HTTPException(422, "请提供 media_path，或同时提供 portrait_path 与 dance_path")
        res = await asyncio.to_thread(classify_media_file, body.media_path, body.sample_frames)
        return res.to_dict()

    @api.get("/user-memory")
    def user_memory_recall(category: str = "", min_importance: int = Query(3, ge=1, le=5), limit: int = Query(30, ge=1, le=100)):
        from .user_memory import UserMemoryStore

        return UserMemoryStore().recall(category=category, min_importance=min_importance, limit=limit)

    @api.post("/user-memory/remember")
    def user_memory_remember(body: UserMemoryRememberReq):
        from .user_memory import UserMemoryStore

        return UserMemoryStore().remember(
            rule=body.rule,
            category=body.category,
            evidence=body.evidence,
            importance=body.importance,
        )

    @api.post("/user-memory/forget")
    def user_memory_forget(body: UserMemoryForgetReq):
        from .user_memory import UserMemoryStore

        return UserMemoryStore().forget(memory_id=body.memory_id, keyword=body.keyword)

    @api.post("/prompt/learn")
    def prompt_learn(body: PromptLearnReq):
        from .prompt_library import record_golden_prompt

        return record_golden_prompt(
            title=body.title,
            prompt=body.prompt,
            model=body.model,
            tags=body.tags,
            framing=body.framing,
            notes=body.notes,
        )

    return api, jobs
