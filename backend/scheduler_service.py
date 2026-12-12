"""Durable publish queue. Each destination gets its own receipt and retry state."""
from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Literal
from urllib.parse import parse_qs, urlsplit

from fastapi import HTTPException
from pydantic import AwareDatetime, Field, model_validator

from .core import Store, now, uid
from .kuaishou_adapter import SITES, UnknownReceipt
from .persona_store import Account, Input, Personas, Platform, ShortText

Phase = Literal["queued", "running", "published", "simulated", "failed", "review"]


class PostInput(Input):
    account_ids: list[ShortText] = Field(min_length=1, max_length=12)
    asset_id: ShortText
    title: ShortText
    caption: str = Field("", max_length=1000)
    tags: list[ShortText] = Field(default_factory=list, max_length=10)
    cover_seconds: float | None = Field(None, ge=0, le=3600)
    aigc: bool = False
    publish_at: AwareDatetime
    dry_run: bool = True
    confirm: Literal[True] | None = None

    @model_validator(mode="after")
    def validate_targets(self):
        if len(set(self.account_ids)) != len(self.account_ids):
            raise ValueError("发布账号不能重复")
        if not self.dry_run and not self.confirm:
            raise ValueError("实际发布需要明确确认")
        return self


class Delivery(Input):
    account_id: str
    platform: Platform
    state: Phase
    message: str = ""
    receipt: str | None = None
    screenshot: bool = False
    updated: str


class ScheduledPost(PostInput):
    id: str
    deliveries: list[Delivery]


class BasePublisher:
    def __init__(self, creators, root: Path):
        self.creators, self.root = creators, root

    @staticmethod
    def frame(video: Path, seconds: float) -> bytes:
        import cv2
        stream = cv2.VideoCapture(str(video))
        try:
            fps = stream.get(cv2.CAP_PROP_FPS)
            length = stream.get(cv2.CAP_PROP_FRAME_COUNT)
            if fps <= 0 or length <= 0 or seconds >= length / fps:
                raise HTTPException(422, "封面时间超出视频时长，或视频无法解码")
            stream.set(cv2.CAP_PROP_POS_MSEC, seconds * 1000)
            decoded, frame = stream.read()
            if not decoded:
                raise HTTPException(422, "无法读取所选封面帧")
            success, encoded = cv2.imencode(".jpg", frame)
            if not success:
                raise HTTPException(422, "封面帧编码失败")
            return encoded.tobytes()
        finally:
            stream.release()

    async def apply_cover(self, page, cover: bytes) -> None:
        trigger = page.get_by_text(re.compile(r"^(设置封面|编辑封面|上传封面|选择封面)$"))
        await trigger.filter(visible=True).first.click()
        modal_selector, input_selector = self.cover_fields
        modal = page.locator(modal_selector).filter(visible=True).first
        await modal.wait_for(state="visible")
        upload = modal.get_by_text("上传封面", exact=True).filter(visible=True).first
        if await upload.is_visible():
            await upload.click()
        await modal.locator(input_selector).first.set_input_files(
            {"name": "cover.jpg", "mimeType": "image/jpeg", "buffer": cover})
        await modal.get_by_role("button", name=re.compile(r"^(确定|完成|确认)$")).first.click()
        await modal.wait_for(state="hidden")

    def url_receipt(self, url: str) -> bool:
        location = urlsplit(url)
        return location.hostname == "creator.xiaohongshu.com" and location.path.rstrip("/") == "/publish/success"

    async def publish(self, account: Account, post: PostInput, video: Path, receipt_path: Path,
                      before_write: Callable[[], Awaitable[None]]) -> tuple[str, bool]:
        title_selector, caption_selector = self.fields
        body = " ".join(filter(None, (post.caption, " ".join("#" + tag.lstrip("#") for tag in post.tags))))
        cover = await asyncio.to_thread(self.frame, video, post.cover_seconds) if post.cover_seconds is not None else None
        async with self.creators.signed_page(account) as page:
            if self.creators.personas.db.get("automation_paused", False):
                raise HTTPException(409, "急停已启用")
            await page.locator('input[type="file"]:not([accept*="image"])').first.set_input_files(str(video))
            if title_selector:
                await page.locator(title_selector).first.fill(post.title, timeout=120000)
            caption = body if title_selector else "\n".join(filter(None, (post.title, body)))
            if caption:
                await page.locator(caption_selector).first.fill(caption, timeout=120000)
            if cover is not None:
                try:
                    await self.apply_cover(page, cover)
                except Exception:
                    raise HTTPException(422, "创作者中心未确认所选封面，已停止提交") from None
            if post.aigc:
                marker = page.get_by_text(re.compile(r"^(内容由 AI 生成|内容由AI生成|AI生成内容|AI生成标识|人工智能生成内容)$"))
                await marker.click()
            submit = page.get_by_role("button", name=re.compile(r"^(发布|立即发布|确认发布)$")).filter(visible=True)
            success = page.get_by_text(re.compile(SITES[account.platform].success)).first
            if await success.is_visible() or self.url_receipt(page.url):
                raise HTTPException(409, "发布页存在旧回执，请重新进入")
            await submit.click(trial=True, timeout=120000)
            await before_write()
            try:
                await submit.click(timeout=2500)
                async with asyncio.timeout(90):
                    while not self.url_receipt(page.url) and not await success.is_visible():
                        await asyncio.sleep(.5)
            except Exception:
                raise UnknownReceipt("提交后未获得确认，请在创作者中心核对") from None
            screenshot = False
            try:
                receipt_path.parent.mkdir(parents=True, exist_ok=True)
                await success.screenshot(path=str(receipt_path), timeout=3000)
                screenshot = True
            except Exception:
                pass
            return urlsplit(page.url).netloc + urlsplit(page.url).path, screenshot


class DouyinPublisher(BasePublisher):
    fields = ('input[placeholder*="标题"]', '[contenteditable="true"], textarea[placeholder*="作品"]')
    cover_fields = ('.dy-creator-content-modal, [role="dialog"]',
                    '.semi-upload:has(.semi-upload-drag-area-main-text) input[type="file"]')


class KuaishouPublisher(BasePublisher):
    fields = (None, '[contenteditable="true"], textarea[placeholder*="描述"]')
    cover_fields = ('[role="dialog"]', 'input[type="file"][accept*="image"]')

    def url_receipt(self, url: str) -> bool:
        location = urlsplit(url)
        return (location.hostname == "cp.kuaishou.com" and location.path == "/article/manage/video"
                and parse_qs(location.query).get("from") == ["publish"])


class XiaohongshuPublisher(BasePublisher):
    fields = ('input[placeholder*="标题"]', '[contenteditable="true"], textarea')
    cover_fields = ('.d-modal, [role="dialog"]', 'input[type="file"][accept*="image"]')


class Schedule:
    def __init__(self, db: Store, personas: Personas, creators, root: Path):
        self.db, self.personas, self.root = db, personas, root
        self.tick_lock = asyncio.Lock()
        self.publishers = {p: cls(creators, root) for p, cls in (
            ("douyin", DouyinPublisher), ("kuaishou", KuaishouPublisher), ("xiaohongshu", XiaohongshuPublisher))}
        with db.conn() as c:
            c.executescript("""
                CREATE TABLE IF NOT EXISTS scheduled_posts (
                    id TEXT PRIMARY KEY, publish_at TEXT NOT NULL,payload TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS atelier_deliveries (
                    post_id TEXT NOT NULL, account_id TEXT NOT NULL, platform TEXT NOT NULL,
                    state TEXT NOT NULL, message TEXT NOT NULL, receipt TEXT, screenshot INTEGER NOT NULL,
                    updated TEXT NOT NULL, PRIMARY KEY(post_id,account_id)
                );
                CREATE INDEX IF NOT EXISTS atelier_due_posts ON scheduled_posts(publish_at);
            """)

    def asset(self, identifier: str) -> Path:
        rows = self.db.query("SELECT path FROM assets WHERE id=? AND kind='video'", (identifier,))
        if not rows or not (path := Path(rows[0]["path"])).is_file():
            raise HTTPException(422, "所选视频不存在或本地文件不可读")
        return path

    def file(self, identifier: str, account_id: str) -> Path:
        return self.root / "publish_receipts" / identifier / (account_id + ".png")

    def read(self, identifier: str) -> ScheduledPost:
        rows = self.db.query("SELECT payload FROM scheduled_posts WHERE id=?", (identifier,))
        if not rows:
            raise HTTPException(404, "排期不存在")
        deliveries = self.db.query("""SELECT account_id,platform,state,message,receipt,screenshot,updated
                                    FROM atelier_deliveries WHERE post_id=? ORDER BY rowid""", (identifier,))
        return ScheduledPost(id=identifier, deliveries=[Delivery.model_validate(item) for item in deliveries],
                             **json.loads(rows[0]["payload"]))

    def list(self, start: datetime | None, end: datetime | None) -> list[ScheduledPost]:
        low, high = [x.astimezone(timezone.utc).isoformat() if x else None for x in (start, end)]
        rows = self.db.query("""SELECT id FROM scheduled_posts WHERE (? IS NULL OR publish_at>=?)
            AND (? IS NULL OR publish_at<?) ORDER BY publish_at LIMIT 500""", (low, low, high, high))
        return [self.read(row["id"]) for row in rows]

    def save(self, body: PostInput, identifier: str | None = None) -> ScheduledPost:
        self.asset(body.asset_id)
        accounts = [self.personas.account(account_id) for account_id in body.account_ids]
        stamp = body.publish_at.astimezone(timezone.utc)
        if stamp < datetime.now(timezone.utc) - timedelta(minutes=1):
            raise HTTPException(422, "排期时间已过，请重新选择")
        with self.db.conn() as c:
            c.execute("BEGIN IMMEDIATE")
            if identifier:
                if not c.execute("SELECT 1 FROM scheduled_posts WHERE id=?", (identifier,)).fetchone():
                    raise HTTPException(404, "排期不存在")
                if c.execute("SELECT 1 FROM atelier_deliveries WHERE post_id=? AND state!='queued'", (identifier,)).fetchone():
                    raise HTTPException(409, "排期已经执行，无法编辑")
                c.execute("DELETE FROM atelier_deliveries WHERE post_id=?", (identifier,))
            else:
                identifier = uid()
            c.execute("INSERT OR REPLACE INTO scheduled_posts VALUES (?,?,?)",
                      (identifier, stamp.isoformat(), body.model_dump_json()))
            c.executemany("INSERT INTO atelier_deliveries VALUES (?,?,?,'queued','',NULL,0,?)",
                          [(identifier, a.id, a.platform, now()) for a in accounts])
        return self.read(identifier)

    def delete(self, identifier: str) -> None:
        with self.db.conn() as c:
            c.execute("BEGIN IMMEDIATE")
            if c.execute("SELECT 1 FROM atelier_deliveries WHERE post_id=? AND state!='queued'", (identifier,)).fetchone():
                raise HTTPException(409, "已执行的排期保留回执")
            if not c.execute("DELETE FROM scheduled_posts WHERE id=?", (identifier,)).rowcount:
                raise HTTPException(404, "排期不存在")
            c.execute("DELETE FROM atelier_deliveries WHERE post_id=?", (identifier,))

    def run_now(self, identifier: str) -> ScheduledPost:
        with self.db.conn() as c:
            c.execute("BEGIN IMMEDIATE")
            row = c.execute("SELECT payload FROM scheduled_posts WHERE id=?", (identifier,)).fetchone()
            if not row:
                raise HTTPException(404, "排期不存在")
            if not c.execute("SELECT 1 FROM atelier_deliveries WHERE post_id=? AND state IN ('queued','failed')", (identifier,)).fetchone():
                raise HTTPException(409, "暂无可执行项目，请核对现有回执")
            body = PostInput.model_validate_json(row["payload"]).model_copy(update={"publish_at": datetime.now(timezone.utc)})
            c.execute("UPDATE scheduled_posts SET publish_at=?, payload=? WHERE id=?",
                      (body.publish_at.isoformat(), body.model_dump_json(), identifier))
            c.execute("UPDATE atelier_deliveries SET state='queued',message='',updated=? WHERE post_id=? AND state='failed'",
                      (now(), identifier))
        return self.read(identifier)

    def assert_running(self) -> None:
        if self.db.get("automation_paused", False):
            raise HTTPException(409, "自动化已急停，请先恢复")

    async def deliver(self, identifier: str, destination: Delivery) -> None:
        account_id = destination.account_id
        with self.db.conn() as c:
            c.execute("BEGIN IMMEDIATE")
            if not c.execute("""UPDATE atelier_deliveries SET state='running',updated=?
                WHERE post_id=? AND account_id=? AND state='queued'""", (now(), identifier, account_id)).rowcount:
                return
        started = False
        state, message, receipt, screenshot = "failed", "发布准备失败", None, False

        async def before_write():
            nonlocal started
            self.assert_running()
            started = True

        try:
            self.assert_running()
            post = self.read(identifier)
            video = self.asset(post.asset_id)
            account = self.personas.account(account_id)
            if account.platform != destination.platform:
                raise HTTPException(409, "目标账号平台发生变更")
            if post.dry_run:
                state, message = "simulated", "模拟通过：视频和目标账号有效"
            else:
                sent = self.db.query("""SELECT updated FROM atelier_deliveries WHERE account_id=?
                    AND (state IN ('published','review') OR (state='running' AND post_id!=?))
                    AND updated>=? ORDER BY updated DESC""",
                    (account_id, identifier, (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat()))
                if len(sent) >= 3 or (sent and datetime.fromisoformat(sent[0]["updated"]) >= datetime.now(timezone.utc) - timedelta(minutes=2)):
                    raise HTTPException(429, "账号触发发布频率上限，请稍后重试")
                receipt, screenshot = await self.publishers[account.platform].publish(
                    account, post, video, self.file(identifier, account_id), before_write)
                if not started:
                    raise RuntimeError("未进入发布提交阶段")
                state, message = "published", "平台已确认提交"
        except UnknownReceipt as exc:
            state, message = "review", str(exc)
        except HTTPException as exc:
            if not started and self.db.get("automation_paused", False):
                state, message = "queued", "急停，等待恢复"
            elif started:
                state, message = "review", "平台提交状态待核对"
            else:
                message = str(exc.detail)
        except BaseException as exc:
            if started:
                state, message = "review", "提交状态未知，请在创作者中心核对"
            elif isinstance(exc, asyncio.CancelledError):
                state, message = "queued", "调度中断，等待恢复"
            if not isinstance(exc, Exception):
                raise
        finally:
            self.db.execute("""UPDATE atelier_deliveries SET state=?,message=?,receipt=?,screenshot=?,updated=?
                WHERE post_id=? AND account_id=?""", (state, message, receipt, screenshot, now(), identifier, account_id))
            self.db.event("publish", identifier, message)

    def recover(self) -> None:
        self.db.execute("""UPDATE atelier_deliveries SET state='review',message='服务重启，请核对平台回执',updated=?
                         WHERE state='running'""", (now(),))

    async def tick(self) -> None:
        if self.tick_lock.locked() or self.db.get("automation_paused", False):
            return
        async with self.tick_lock:
            rows = self.db.query("""SELECT DISTINCT s.id FROM scheduled_posts s JOIN atelier_deliveries d ON d.post_id=s.id
                WHERE s.publish_at<=? AND d.state='queued' ORDER BY s.publish_at LIMIT 12""", (now(),))
            for row in rows:
                if not self.db.query("SELECT 1 FROM scheduled_posts WHERE id=?", (row["id"],)):
                    continue
                for destination in self.read(row["id"]).deliveries:
                    if destination.state == "queued" and not self.db.get("automation_paused", False):
                        await self.deliver(row["id"], destination)

