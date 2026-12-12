"""Creator browser sessions. Authentication is completed in a visible window."""
from __future__ import annotations

import asyncio
import json
import re
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit

from fastapi import HTTPException

from .core import SecretVault, now
from .persona_store import Account, Personas, Platform


@dataclass(frozen=True)
class Site:
    upload: str
    works: str
    public_video: str
    success: str


SITES: dict[Platform, Site] = {
    "douyin": Site("https://creator.douyin.com/creator-micro/content/upload",
        "https://creator.douyin.com/creator-micro/content/manage", "https://www.douyin.com/video/",
        r"发布成功|作品已发布|作品已提交审核"),
    "kuaishou": Site("https://cp.kuaishou.com/article/publish/video",
        "https://cp.kuaishou.com/article/manage/video", "https://www.kuaishou.com/short-video/",
        r"发布成功|作品已提交审核"),
    "xiaohongshu": Site("https://creator.xiaohongshu.com/publish/publish?target=video",
        "https://creator.xiaohongshu.com", "https://www.xiaohongshu.com/explore/", r"发布成功|笔记已提交审核"),
}
PLATFORM_ID = re.compile(r"^[A-Za-z0-9_-]{1,96}$")
LOGIN_LABEL = re.compile(r"^(扫码登录|手机号登录|请先登录|立即登录|登录后可发布|APP扫一扫登录)$")
BLOCKED_LABEL = re.compile(r"^(请完成安全验证|安全验证|请输入验证码|需要身份验证|请完成验证)$")


class UnknownReceipt(Exception):
    """A write may have reached the platform. Require manual reconciliation."""


class CreatorBrowser:
    def __init__(self, personas: Personas, vault: SecretVault, legacy=None):
        self.personas, self.vault, self.legacy = personas, vault, legacy
        self.locks: dict[str, asyncio.Lock] = {}
        self.login_tasks: dict[str, asyncio.Task] = {}

    def key(self, account: Account) -> str:
        return f"atelier:{account.platform}:{account.id}:browser"

    @staticmethod
    async def _launch_browser(driver, *, interactive: bool):
        """Launch visible Chrome/Edge on Windows first (zero Playwright download needed), fallback to bundled Chromium."""
        launch_args = ["--start-maximized"] if interactive else []
        attempts = [
            {"channel": "chrome", "headless": not interactive, "args": launch_args},
            {"channel": "msedge", "headless": not interactive, "args": launch_args},
            {"headless": not interactive, "chromium_sandbox": True, "args": launch_args},
        ]
        last_err: Exception | None = None
        for opts in attempts:
            try:
                return await driver.chromium.launch(**opts)
            except Exception as exc:
                last_err = exc
        raise last_err or RuntimeError("无法启动本机 Chrome/Edge 或 Playwright 浏览器")

    @asynccontextmanager
    async def page(self, account: Account, *, interactive: bool = False):
        from playwright.async_api import async_playwright
        async with async_playwright() as driver:
            browser = await self._launch_browser(driver, interactive=interactive)
            try:
                stored = self.vault.get(self.key(account))
                ctx_opts = {
                    "storage_state": json.loads(stored) if stored else None,
                    "locale": "zh-CN",
                    "accept_downloads": False,
                }
                if interactive:
                    ctx_opts["no_viewport"] = True
                context = await browser.new_context(**ctx_opts)
                page = await context.new_page()
                page.set_default_timeout(12000)
                yield context, page
            finally:
                await browser.close()

    async def visit(self, page, url: str) -> None:
        response = await page.goto(url, wait_until="domcontentloaded", timeout=30000)
        if response is None or response.status >= 400:
            raise HTTPException(502, "创作者中心暂不可用")
        if urlsplit(page.url).hostname != urlsplit(url).hostname:
            raise HTTPException(409, "创作者中心跳转到登录或验证页面")

    async def authenticated(self, page) -> bool:
        if await page.get_by_text(BLOCKED_LABEL).filter(visible=True).first.is_visible():
            raise HTTPException(409, "请在可见浏览器内完成平台验证")
        location = urlsplit(page.url)
        if "login" in location.path or await page.get_by_text(LOGIN_LABEL).filter(visible=True).first.is_visible():
            return False
        if location.path in {"", "/"} and location.hostname == "creator.douyin.com":
            return False
        try:
            selector = 'input[type="file"]:not([accept*="image"])'
            if location.hostname == "cp.kuaishou.com":
                selector += ", button[class^='_upload-btn']"
            await page.locator(selector).first.wait_for(state="attached", timeout=3500)
        except Exception:
            return False
        return True

    def update_profile(self, account: Account, **fields) -> None:
        with self.personas.db.conn() as c:
            row = c.execute("SELECT payload FROM accounts WHERE id=?", (account.id,)).fetchone()
            if row:
                c.execute("UPDATE accounts SET payload=?,updated=? WHERE id=?",
                          (json.dumps({**json.loads(row["payload"]), **fields}, ensure_ascii=False), now(), account.id))

    def set_state(self, account: Account, state: str) -> dict[str, str]:
        self.personas.db.execute("UPDATE accounts SET state=?,updated=? WHERE id=?", (state, now(), account.id))
        return {"state": state}

    def login_task_done(self, identifier: str, task: asyncio.Task) -> None:
        if self.login_tasks.get(identifier) is task:
            self.login_tasks.pop(identifier, None)
        if not task.cancelled():
            task.exception()

    async def login(self, account: Account) -> dict[str, str]:
        if account.id not in self.login_tasks:
            task = asyncio.create_task(self.open_login(account))
            self.login_tasks[account.id] = task
            task.add_done_callback(lambda completed: self.login_task_done(account.id, completed))
        return self.set_state(account, "waiting_login")

    async def open_login(self, account: Account) -> None:
        try:
            async with asyncio.timeout(180):
                async with self.locks.setdefault(account.id, asyncio.Lock()):
                    async with self.page(account, interactive=True) as (context, page):
                        await page.goto(SITES[account.platform].upload, wait_until="domcontentloaded")
                        while not page.is_closed():
                            if urlsplit(page.url).hostname == urlsplit(SITES[account.platform].upload).hostname:
                                try:
                                    ready = await self.authenticated(page)
                                except HTTPException:
                                    ready = False
                                if ready:
                                    state = await context.storage_state(indexed_db=True)
                                    if state.get("cookies"):
                                        self.vault.set(self.key(account), json.dumps(state))
                                        self.set_state(account, "connected")
                                        self.personas.db.event("account", account.id, "创作者会话已加密保存")
                                        return
                            await asyncio.sleep(1)
        except Exception:
            self.personas.db.event("account", account.id, "扫码会话未完成，请检查浏览器安装或重新扫码")
        self.set_state(account, "cookie_expired" if self.vault.get(self.key(account)) else "not_logged_in")

    async def close(self) -> None:
        tasks = list(self.login_tasks.values())
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    async def status(self, account: Account) -> dict[str, str]:
        if account.id in self.login_tasks:
            return {"state": "waiting_login"}
        if not self.vault.get(self.key(account)):
            if account.platform == "douyin" and self.legacy is not None:
                result = await self.legacy.status(account.id)
                state = result.get("state") or result.get("status") or self.personas.account(account.id).state
                return {"state": str(state)}
            return self.set_state(account, "not_logged_in")
        try:
            async with asyncio.timeout(45):
                async with self.locks.setdefault(account.id, asyncio.Lock()):
                    async with self.page(account) as (_, page):
                        await page.goto(SITES[account.platform].upload, wait_until="domcontentloaded")
                        valid = (urlsplit(page.url).hostname == urlsplit(SITES[account.platform].upload).hostname
                                 and await self.authenticated(page))
                        return self.set_state(account, "connected" if valid else "cookie_expired")
        except HTTPException as exc:
            if exc.status_code == 409:
                return self.set_state(account, "waiting_login")
            raise
        except Exception:
            raise HTTPException(502, "无法检查创作者会话，请检查网络和 Playwright 浏览器") from None

    async def logout(self, account: Account) -> dict[str, bool]:
        task = self.login_tasks.get(account.id)
        if task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        async with self.locks.setdefault(account.id, asyncio.Lock()):
            self.vault.set(self.key(account), "")
            if account.platform == "douyin" and self.legacy is not None:
                async with self.legacy.lock(account.id):
                    context = await self.legacy.context(account.id)
                    await context.clear_cookies()
            self.set_state(account, "not_logged_in")
        return {"ok": True}

    @asynccontextmanager
    async def signed_page(self, account: Account):
        async with self.locks.setdefault(account.id, asyncio.Lock()):
            if not self.vault.get(self.key(account)):
                raise HTTPException(409, "请先在账号中心扫码连接创作者会话")
            async with self.page(account) as (_, page):
                await self.visit(page, SITES[account.platform].upload)
                if not await self.authenticated(page):
                    self.set_state(account, "cookie_expired")
                    raise HTTPException(409, "创作者会话已过期，请重新扫码")
                yield page

    async def works(self, account: Account, limit: int) -> list[dict[str, str]]:
        if account.platform == "xiaohongshu":
            return []
        site = SITES[account.platform]
        async with self.signed_page(account) as page:
            await self.visit(page, site.works)
            links = page.locator('a[href*="/video/"], a[href*="/short-video/"], [data-photo-id], [data-aweme-id]')
            try:
                await links.first.wait_for(state="attached", timeout=8000)
            except Exception:
                if await page.get_by_text(re.compile(r"^(暂无作品|还没有作品|暂无数据)$")).filter(visible=True).first.is_visible():
                    self.update_profile(account, works=0)
                    return []
                raise HTTPException(502, "作品列表未识别。可在评论雷达中指定作品 ID") from None
            rows: dict[str, dict[str, str]] = {}
            for node in (await links.all())[:limit * 3]:
                href = (await node.get_attribute("href") or "").split("?")[0].rstrip("/")
                identifier = await node.get_attribute("data-photo-id") or await node.get_attribute("data-aweme-id") or href.rsplit("/", 1)[-1]
                if PLATFORM_ID.fullmatch(identifier or ""):
                    rows[identifier] = {"id": identifier, "title": (await node.inner_text()).strip()[:300]}
            return list(rows.values())[:limit]

    def comment_nodes(self, page):
        return page.locator("[data-comment-id], [data-cid]")

    async def comments(self, account: Account, work_id: str, limit: int) -> list[dict]:
        if not PLATFORM_ID.fullmatch(work_id):
            raise HTTPException(422, "作品 ID 无效")
        if account.platform == "douyin" and self.legacy is not None:
            try:
                response = await self.legacy.read_f2("comments", account.id, aweme_id=work_id, cursor=0, count=limit)
                if isinstance(response, dict):
                    response = response.get("comments", response.get("items", response.get("data")))
                if isinstance(response, dict):
                    response = response.get("comments")
                if isinstance(response, list):
                    return [{
                        "id": str(row.get("cid") or row.get("id") or ""),
                        "author": str((row.get("user") or {}).get("nickname") or row.get("author") or ""),
                        "text": str(row.get("text") or ""),
                        "likes": int(row.get("digg_count") or 0),
                        "created": str(row.get("create_time") or ""),
                    } for row in response[:limit] if isinstance(row, dict)]
            except Exception:
                if not self.vault.get(self.key(account)):
                    raise HTTPException(409, "抖音评论连接未就绪，请先扫码连接该账号") from None
        async with self.signed_page(account) as page:
            await self.visit(page, SITES[account.platform].public_video + work_id)
            nodes = self.comment_nodes(page)
            try:
                await nodes.first.wait_for(state="visible", timeout=8000)
            except Exception:
                if await page.get_by_text(re.compile(r"^(暂无评论|还没有评论)$")).first.is_visible():
                    return []
                raise HTTPException(502, "评论区未识别，请检查平台页面") from None
            rows = []
            for node in (await nodes.all())[:limit]:
                identifier = await node.get_attribute("data-comment-id") or await node.get_attribute("data-cid")
                text_node = node.locator('[data-role="comment-text"], [class*="comment-content"]').first
                if identifier and await text_node.count():
                    rows.append({"id": identifier, "text": await text_node.inner_text(),
                                 "author": await node.get_attribute("data-author") or "", "likes": 0})
            if not rows:
                raise HTTPException(502, "评论字段无法识别，请检查平台页面")
            return rows

    async def reply(self, account: Account, work_id: str, comment_id: str, text: str,
                    before_write: Callable[[], Awaitable[None]]) -> str:
        if not PLATFORM_ID.fullmatch(work_id) or not PLATFORM_ID.fullmatch(comment_id):
            raise HTTPException(422, "作品或评论 ID 无效")
        async with self.signed_page(account) as page:
            await self.visit(page, SITES[account.platform].public_video + work_id)
            node = page.locator(f'[data-comment-id="{comment_id}"], [data-cid="{comment_id}"]')
            await node.get_by_text("回复", exact=True).filter(visible=True).click()
            await node.locator('textarea, [contenteditable="true"]').filter(visible=True).fill(text)
            send = node.get_by_role("button", name=re.compile(r"^(发送|回复)$")).filter(visible=True)
            receipt = node.get_by_text(text, exact=True)
            if await receipt.count():
                raise HTTPException(409, "评论区已存在同文回复，请先核对")
            await send.click(trial=True)
            await before_write()
            try:
                await send.click(timeout=2500)
                await receipt.wait_for(state="visible")
            except Exception:
                raise UnknownReceipt("回复回执缺失，请在平台核对") from None
            return "visible_reply"


class KuaishouAdapter(CreatorBrowser):
    """CreatorBrowser includes the Kuaishou creator site configuration."""

