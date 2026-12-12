"""Single-page smart router. Run with python -m omnicrawler.engine."""

import argparse
import asyncio
import json
import sys
from collections.abc import Iterable
from contextlib import AsyncExitStack, asynccontextmanager, redirect_stdout
from pathlib import Path
from typing import Literal
from urllib.parse import urljoin, urlsplit

import httpx
from playwright.async_api import Error as PlaywrightError, async_playwright
from pydantic import BaseModel, Field, JsonValue
from selectolax.lexbor import LexborHTMLParser

from .capture import NetworkResponse, ResponseCapture, mime_type
from .classifier import BLOCK_PATH, LOGIN_PATH, classify, status_outcome
from .config import Settings, origin, web_url
from .session_helper import load_state
from .transport import curl_stream, decode_text, tls_context


class SessionError(RuntimeError):
    def __init__(self, outcome: str, reason: str):
        self.outcome = outcome
        super().__init__(f"{outcome}：{reason}")


class PageResult(BaseModel):
    url: str
    route: Literal["http", "curl", "browser", "profile"]
    fallback_from: str = ""
    html: str = Field("", exclude=True)
    payloads: list[JsonValue] = Field(default_factory=list, exclude=True)
    status: int
    content_type: str
    outcome: Literal["OK", "JS_REQUIRED", "AUTH_REQUIRED", "BLOCKED", "NOT_FOUND"] = "OK"
    reason: str = ""
    retry_after: str | None = None
    markdown: str = ""
    data: JsonValue = None
    links: list[str] = Field(default_factory=list)
    media: list[str] = Field(default_factory=list)
    responses: list[NetworkResponse] = Field(default_factory=list)


def urls(base: str, values: Iterable[str | None]) -> list[str]:
    found = {}
    for value in values:
        if value and value.strip() and not value.strip().startswith("#"):
            target = urljoin(base, value.strip())
            if urlsplit(target).scheme in {"http", "https"}:
                found[target] = None
    return list(found)


def parse_html(result: PageResult, html: str, settings: Settings, *, export: bool) -> PageResult:
    result.html = html
    tree = LexborHTMLParser(html)
    base_tag = tree.css_first("base[href]")
    base = urljoin(result.url, base_tag.attributes["href"]) if base_tag else result.url
    links_values = [node.attributes["href"] for node in tree.css("a[href]")] if export else []
    media_values = [node.attributes["src"] for node in tree.css("img[src], video[src], audio[src], source[src]")] if export else []
    outcome, reason = classify(tree, result.url, settings.skeleton_text_chars, settings.skeleton_density)
    result.outcome, result.reason = outcome, reason
    if export and outcome == "OK":
        # Nodes in removed layout may also contain useful discovery links.
        result.links = urls(base, links_values)
        result.media = urls(base, media_values)
        body = tree.body or tree.root
        if body is not None:
            if settings.metadata_only:
                result.markdown = body.text(separator=" ", strip=True)[:16000]
                return result
            from crawl4ai import DefaultMarkdownGenerator

            result.markdown = DefaultMarkdownGenerator().generate_markdown(
                body.html, base_url=base, citations=False
            ).raw_markdown
    return result


def apply_status(result: PageResult, headers) -> bool:
    outcome = status_outcome(result.status, headers)
    if outcome:
        result.outcome, result.reason = outcome
        result.retry_after = headers.get("retry-after")
    return outcome is not None


class Engine:
    def __init__(self, settings: Settings, *, transport: httpx.AsyncBaseTransport | None = None, check_url=None):
        Settings.model_validate(settings.model_dump())
        self.settings = settings
        self.transport = transport
        self.check_url = check_url
        self.before_page_redirect = None
        self.scroll_public_search = False
        self.state = load_state(self.settings.storage_state) if self.settings.storage_state else None
        self.stack = AsyncExitStack()
        self.browser_lock = asyncio.Lock()
        self.probe_lock = asyncio.Lock()
        self.probed_context = None
        self.last_cookies = []
        self.session_error = None
        self.crawler = None
        self.profile = None

    async def __aenter__(self):
        self.client = await self.stack.enter_async_context(httpx.AsyncClient(
            follow_redirects=True, timeout=self.settings.timeout_seconds, trust_env=not self.check_url,
            event_hooks={"request": [self._check_request]} if self.check_url else None,
            verify=tls_context(self.settings.ca_bundle), transport=self.transport,
            headers={"User-Agent": "MoflowQualityCrawler/1.0"} if self.settings.metadata_only else None,
        ))
        return self

    async def __aexit__(self, *exc):
        await self.stack.aclose()
        self.crawler = self.profile = self.probed_context = None
        self.session_error = None

    async def _check_request(self, request):
        await self.check_url(str(request.url))

    @asynccontextmanager
    async def stream(self, url, **kwargs):
        async with AsyncExitStack() as stack:
            try:
                response = await stack.enter_async_context(self.client.stream("GET", url, **kwargs))
            except httpx.ConnectError as exc:
                message = str(exc).lower()
                if not self.settings.curl_tls_fallback or urlsplit(url).scheme != "https" or not any(
                    word in message for word in ("ssl", "tls", "10054", "connection reset", "eof occurred")
                ) or "certificate" in message:
                    raise
                if self.check_url:
                    await self.check_url(url)
                response = await stack.enter_async_context(curl_stream(url, self.settings, kwargs))
            yield response

    async def fetch(self, url: str, *, deep: bool = False) -> PageResult:
        web_url(url)
        if self.state is not None or self.settings.profile_dir:
            if origin(url) != origin(self.settings.auth_probe_url):
                raise ValueError("授权采集地址应与 auth_probe_url 同源")
            if self.session_error is not None:
                raise self.session_error
            result = await self._render(url)
            if result.outcome == "AUTH_REQUIRED":
                self.session_error = SessionError("AUTH_REQUIRED", "目标页面要求登录，请手动重新登录")
            return result
        if deep:
            return await self._render(url)

        result = await self._static(url)
        render_search = result.outcome == "OK" and self._is_public_search(result.url)
        if (result.outcome == "JS_REQUIRED" or render_search) and self.settings.allow_browser:
            try:
                rendered = await self._render(result.url)
            except SessionError:
                raise
            except Exception as exc:
                return result.model_copy(update={"route": "browser", "fallback_from": result.route,
                                                 "outcome": "JS_REQUIRED",
                                                 "reason": f"浏览器回退失败 ({type(exc).__name__})"})
            rendered.fallback_from = result.route
            rendered.responses = (result.responses + rendered.responses)[:self.settings.response_max_items]
            return rendered
        return result

    async def _static(self, url: str) -> PageResult:
        capture = ResponseCapture(self.settings)
        async with AsyncExitStack() as stack:
            for _ in range(8):
                response = await stack.enter_async_context(self.stream(url, follow_redirects=False))
                capture.add(str(response.url), response.status_code, response.headers)
                location = response.headers.get("location")
                if not response.is_redirect or not location:
                    break
                url = urljoin(url, location)
                web_url(url)
                await stack.aclose()
                if self.settings.metadata_only:
                    path = urlsplit(url).path
                    if BLOCK_PATH.search(path) or LOGIN_PATH.search(path):
                        blocked = bool(BLOCK_PATH.search(path))
                        return PageResult(url=url, route=response.extensions.get("crawl_route", "http"),
                                          status=response.status_code,
                                          content_type=mime_type(response.headers), responses=capture.events,
                                          outcome="BLOCKED" if blocked else "AUTH_REQUIRED",
                                          reason="页面重定向到验证入口" if blocked else "页面重定向到登录入口")
                if self.before_page_redirect:
                    await self.before_page_redirect(url)
            else:
                raise ValueError("页面重定向次数超限")
            mime = mime_type(response.headers)
            result = PageResult(url=str(response.url), route=response.extensions.get("crawl_route", "http"), status=response.status_code,
                                content_type=mime, responses=capture.events)
            if apply_status(result, response.headers):
                return result
            response.raise_for_status()
            is_html = mime in {"text/html", "application/xhtml+xml"}
            is_json = mime == "application/json" or mime.endswith("+json")
            if not (is_html or is_json or mime.startswith("text/")):
                return result
            body = bytearray()
            async for chunk in response.aiter_bytes(65536):
                if len(body) + len(chunk) > self.settings.static_max_bytes:
                    raise ValueError("静态响应超过 static_max_bytes 限制")
                body.extend(chunk)
            if is_json:
                result.data = json.loads(body)
                return result
            source = decode_text(bytes(body), response.charset_encoding, html=is_html)
        if not is_html:
            result.markdown = source
            return result
        await asyncio.to_thread(parse_html, result, source, self.settings, export=True)
        return result

    async def _route_request(self, route):
        request = route.request
        if self.settings.metadata_only and request.resource_type in {"image", "media", "font", "websocket"}:
            return await route.abort()
        if self.settings.metadata_only and request.method not in {"GET", "HEAD"}:
            return await route.abort()
        try:
            if self.check_url:
                await self.check_url(request.url)
        except (ValueError, OSError):
            return await route.abort()
        await route.continue_()

    async def _guard_page(self, page):
        if self.check_url or self.settings.metadata_only:
            await page.route("**/*", self._route_request)

    async def browser_cookies(self):
        if self.profile:
            return await self.profile.cookies()
        if self.probed_context:
            try:
                return await self.probed_context.cookies()
            except PlaywrightError:
                pass
        return self.last_cookies or (self.state or {}).get("cookies", [])

    async def _probe(self, context):
        async with self.probe_lock:
            if self.session_error is not None:
                raise self.session_error
            if context is self.probed_context:
                return
            settings = self.settings
            tab = await context.new_page()
            await self._guard_page(tab)
            timeout = settings.auth_probe_timeout_seconds
            try:
                async with asyncio.timeout(timeout):
                    response = await tab.goto(settings.auth_probe_url, wait_until="domcontentloaded",
                                              timeout=timeout * 1000)
                    outcome = status_outcome(response.status, response.headers) if response else None
                    if outcome and outcome[0] == "BLOCKED":
                        raise SessionError(*outcome)
                    if not response or not response.ok or origin(tab.url) != origin(settings.auth_probe_url):
                        raise SessionError("AUTH_REQUIRED", "探活地址未返回受保护页面，请手动重新登录")
                    early = await self._check_navigation(tab, response, ResponseCapture(settings), inspect_html=True)
                    if early and early.outcome in {"BLOCKED", "AUTH_REQUIRED"}:
                        raise SessionError(early.outcome, early.reason)
                    await tab.locator(settings.auth_probe_css).first.wait_for(state="visible", timeout=timeout * 1000)
                    if (origin(tab.url) != origin(settings.auth_probe_url)
                            or LOGIN_PATH.search(urlsplit(tab.url).path)):
                        raise SessionError("AUTH_REQUIRED", "探活已跳转，请手动重新登录")
            except SessionError as exc:
                self.session_error = exc
                raise
            except (TimeoutError, PlaywrightError) as exc:
                self.session_error = SessionError("AUTH_REQUIRED", "探活未找到登录标记，请检查探活配置或手动重新登录")
                raise self.session_error from exc
            finally:
                await tab.close()
            self.probed_context = context

    async def _check_navigation(self, tab, response, capture, *, inspect_html):
        if not response:
            return None
        result = PageResult(url=tab.url, route="profile" if self.profile else "browser", status=response.status,
                            content_type=mime_type(response.headers), responses=capture.events)
        if apply_status(result, response.headers):
            return result
        if ((self.state is not None or self.profile) and origin(tab.url) != origin(self.settings.auth_probe_url)):
            result.outcome, result.reason = "AUTH_REQUIRED", "授权导航离开探活站点，请检查登录状态"
            return result
        if inspect_html and result.content_type in {"text/html", "application/xhtml+xml"}:
            await asyncio.to_thread(parse_html, result, await tab.content(), self.settings, export=False)
            if result.outcome in {"AUTH_REQUIRED", "BLOCKED", "NOT_FOUND"}:
                return result
        return None

    async def _configure_browser(self):
        from crawl4ai import AsyncLogger, AsyncWebCrawler, BrowserConfig
        from crawl4ai.async_crawler_strategy import AsyncPlaywrightCrawlerStrategy
        from crawl4ai.browser_manager import BrowserManager

        class StandardBrowserManager(BrowserManager):
            def _build_browser_args(self):
                options = super()._build_browser_args()
                # Crawl4AI 0.9.6 adds these flags even when enable_stealth is false.
                options["args"] = [arg for arg in options["args"] if
                                   arg not in {"--disable-blink-features=AutomationControlled", "--no-sandbox"}]
                options["chromium_sandbox"] = True
                return options

        settings = self.settings
        async with self.browser_lock:
            if settings.profile_dir and self.profile is None:
                if not settings.profile_dir.is_dir():
                    raise ValueError("Profile 目录不存在，请先运行 session_helper 完成登录")
                pw = await self.stack.enter_async_context(async_playwright())
                self.profile = await pw.chromium.launch_persistent_context(
                    settings.profile_dir, channel=settings.browser_channel, headless=not settings.headed,
                    accept_downloads=False, service_workers="block", chromium_sandbox=True,
                )
                self.stack.push_async_callback(self.profile.close)
            elif not settings.profile_dir and self.crawler is None:
                browser = BrowserConfig(
                    headless=not settings.headed, storage_state=self.state,
                    chrome_channel=settings.browser_channel, create_isolated_context=True,
                    ignore_https_errors=False, verbose=False, enable_stealth=False,
                    user_agent="MoflowQualityCrawler/1.0",
                )
                logger = AsyncLogger(verbose=False)
                strategy = AsyncPlaywrightCrawlerStrategy(browser_config=browser, logger=logger)
                strategy.browser_manager = StandardBrowserManager(browser_config=browser, logger=logger)
                crawler = AsyncWebCrawler(config=browser, logger=logger, crawler_strategy=strategy)
                crawler.crawler_strategy.set_hook("on_page_context_created", self._page_created)
                crawler.crawler_strategy.set_hook("after_goto", self._after_goto)
                self.crawler = await self.stack.enter_async_context(crawler)

    async def _page_created(self, page, context, config):
        await self._guard_page(page)
        if self.state is not None:
            try:
                await self._probe(context)
            except SessionError as exc:
                config.shared_data["probe_error"] = exc
                raise
        config.shared_data["capture"].listen(page)
        return page

    def _is_public_search(self, url):
        parts = urlsplit(url)
        return (self.scroll_public_search and parts.hostname in {"douyin.com", "www.douyin.com"}
                and parts.path.startswith("/search/"))

    async def _scroll_public_search(self, page, response, capture):
        if not self._is_public_search(page.url):
            return None
        for index in range(3):
            terminal = await self._check_navigation(page, response, capture, inspect_html=True)
            if terminal:
                return terminal
            for event in capture.events:
                parts = urlsplit(event.url)
                if parts.hostname == "www.douyin.com" and parts.path.startswith("/aweme/"):
                    outcome = status_outcome(event.status, {})
                    if outcome and outcome[0] in {"BLOCKED", "AUTH_REQUIRED"}:
                        return PageResult(url=page.url, route="profile" if self.profile else "browser",
                                          status=event.status, content_type="application/json",
                                          outcome=outcome[0], reason=outcome[1], responses=capture.events)
            if index < 2:
                viewport = page.viewport_size or {"width": 1080, "height": 600}
                await page.mouse.move(viewport["width"] * .6, viewport["height"] * .65)
                await page.mouse.wheel(0, viewport["height"] * 1.5)
                await page.wait_for_timeout(650)
        return None

    async def _after_goto(self, page, context, url, response, config):
        result = await self._check_navigation(
            page, response, config.shared_data["capture"], inspect_html=True
        )
        if result:
            config.shared_data["terminal"] = result
            raise RuntimeError(result.outcome)
        terminal = await self._scroll_public_search(page, response, config.shared_data["capture"])
        if terminal:
            config.shared_data["terminal"] = terminal
            raise RuntimeError(terminal.outcome)
        if self.state is not None:
            self.last_cookies = await context.cookies()
        return page

    async def _render_profile(self, url, capture):
        await self._probe(self.profile)
        tab = await self.profile.new_page()
        await self._guard_page(tab)
        capture.listen(tab)
        timeout = self.settings.timeout_seconds * 1000
        try:
            response = await tab.goto(url, wait_until="domcontentloaded", timeout=timeout)
            terminal = await self._check_navigation(
                tab, response, capture, inspect_html=True
            )
            if terminal:
                return terminal
            terminal = await self._scroll_public_search(tab, response, capture)
            if terminal:
                return terminal
            if not response or not response.ok:
                raise RuntimeError(f"浏览器采集失败 (HTTP {response.status if response else '未知'})")
            if self.settings.wait_for_css:
                await tab.locator(self.settings.wait_for_css).first.wait_for(state="visible", timeout=timeout)
            result = PageResult(url=tab.url, route="profile" if self.profile else "browser", status=response.status,
                                content_type=mime_type(response.headers), responses=capture.events)
            await capture.collect()
            result.payloads = capture.payloads
            return await asyncio.to_thread(parse_html, result, await tab.content(), self.settings, export=True)
        finally:
            await tab.close()

    async def _render(self, url: str) -> PageResult:
        if not self.settings.allow_browser:
            raise ValueError("此任务未启用浏览器渲染")
        if self.check_url:
            await self.check_url(url)
        from crawl4ai import CacheMode, CrawlerRunConfig

        await self._configure_browser()
        capture = ResponseCapture(self.settings)
        if self.profile:
            return await self._render_profile(url, capture)
        shared = {"capture": capture}
        config = CrawlerRunConfig(
            cache_mode=CacheMode.BYPASS, verbose=False, shared_data=shared,
            magic=False, simulate_user=False, override_navigator=False,
            excluded_tags=["nav", "footer"], word_count_threshold=0,
            page_timeout=self.settings.timeout_seconds * 1000,
            wait_for=f"css:{self.settings.wait_for_css}" if self.settings.wait_for_css else None,
        )
        page = await self.crawler.arun(url=url, config=config)
        await capture.collect()
        if "probe_error" in shared:
            raise shared["probe_error"]
        if "terminal" in shared:
            return shared["terminal"]
        status = page.redirected_status_code or page.status_code
        if status is None:
            raise RuntimeError(f"浏览器采集失败 {page.error_message or ''}")
        headers = page.response_headers or {}
        base = page.redirected_url or page.url
        result = PageResult(url=base, route="browser", status=status, content_type=mime_type(headers),
                            responses=capture.events)
        if apply_status(result, headers):
            return result
        result.payloads = capture.payloads
        if page.html:
            await asyncio.to_thread(parse_html, result, page.html, self.settings, export=self.settings.metadata_only)
        if result.outcome != "OK":
            return result
        if not page.success or status >= 400:
            failure = page.error_message or ""
            if failure.startswith("Blocked by anti-bot protection:"):
                if failure.startswith("Blocked by anti-bot protection: Structural: minimal_text") and result.html:
                    # The independent DOM classifier confirmed normal content in the rendered page.
                    return result
                result.outcome, result.reason = "BLOCKED", "浏览器检测到访问控制"
                return result
            raise RuntimeError(f"浏览器采集失败 (HTTP {status})")
        if result.html and self.settings.metadata_only:
            return result
        result.markdown = page.markdown.raw_markdown if page.markdown else ""
        result.links = urls(base, (link.get("href") for group in (page.links or {}).values() for link in group))
        result.media = urls(base, (item.get("src") for group in ("images", "videos", "audios")
                                   for item in (page.media or {}).get(group, [])))
        return result


async def run(args) -> int:
    overrides = {}
    if args.state:
        overrides.update(storage_state=args.state, profile_dir=None)
    if args.profile:
        overrides.update(profile_dir=args.profile, storage_state=None)
    for key in ("auth_probe_url", "auth_probe_css", "headed"):
        if getattr(args, key) is not None:
            overrides[key] = getattr(args, key)
    settings = Settings.load(args.config, **overrides)
    with redirect_stdout(sys.stderr):
        async with Engine(settings) as engine:
            page = await engine.fetch(args.url, deep=args.deep)
    output = page.model_dump_json(indent=2)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(output + "\n", encoding="utf-8")
    else:
        print(output)
    return 0 if page.outcome == "OK" else 2


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url", type=web_url)
    parser.add_argument("--config", type=Path, default=Path("config.yaml"))
    sources = parser.add_mutually_exclusive_group()
    sources.add_argument("--state", type=Path, help="授权登录快照")
    sources.add_argument("--profile", type=Path, help="授权专用浏览器资料目录")
    parser.add_argument("--auth-probe-url", type=web_url)
    parser.add_argument("--auth-probe-css")
    parser.add_argument("--headed", action=argparse.BooleanOptionalAction, default=None)
    parser.add_argument("--deep", action="store_true", help="强制浏览器渲染当前页面")
    parser.add_argument("--output", type=Path, help="将结果写入 UTF-8 JSON 文件")
    try:
        raise SystemExit(asyncio.run(run(parser.parse_args())))
    except SessionError as exc:
        print(str(exc), file=sys.stderr)
        raise SystemExit(2) from None


if __name__ == "__main__":
    main()
