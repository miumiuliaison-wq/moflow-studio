"""Network scope, crawl politeness, and provenance redaction."""
import asyncio
from contextlib import asynccontextmanager
import ipaddress
import socket
import time
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from urllib.robotparser import RobotFileParser

from .omnicrawler.classifier import status_outcome
from .omnicrawler.config import origin, web_url
from .quality_queue import SIGNED, url_key

USER_AGENT = "MoflowQualityCrawler/1.0"


def safe_url(url: str) -> str:
    parts = urlsplit(url)
    query = parse_qsl(parts.query, keep_blank_values=True)
    if any(SIGNED.fullmatch(key) or key.casefold() in {"key", "password", "code", "credential"} for key, _ in query):
        return urlunsplit((parts.scheme, parts.netloc, parts.path, "", ""))
    try:
        return url_key(url)
    except ValueError:
        return ""


class NetworkScopeError(ValueError):
    pass


class CrawlBlocked(RuntimeError):
    def __init__(self, outcome, reason, retry_after=None):
        super().__init__(reason)
        self.outcome = outcome
        self.retry_after = retry_after


async def check_public_url(url: str, *, allow_loopback=False):
    parts = urlsplit(web_url(url))
    host = parts.hostname
    if not host or "\\" in parts.netloc or "%" in host or parts.username is not None:
        raise ValueError("无效采集地址")
    port = parts.port or (443 if parts.scheme == "https" else 80)
    if not allow_loopback and port not in {80, 443}:
        raise NetworkScopeError("公开采集仅支持标准 HTTP(S) 端口")
    addresses = await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM)
    for address in addresses:
        ip = ipaddress.ip_address(address[4][0])
        effective = getattr(ip, "ipv4_mapped", None) or ip
        if effective.is_loopback and allow_loopback:
            continue
        if not effective.is_global or effective.is_multicast:
            raise NetworkScopeError("采集目标解析为非公开网络地址")


class NetworkPolicy:
    def __init__(self, engine, request_interval, per_host=4):
        self.engine = engine
        self.interval = request_interval
        self.last_request = {}
        self.robots = {}
        self.per_host = per_host
        self.slots = {}
        self.robot_locks = {}
        self.pacing = {}
        self.paused = {}

    async def wait(self, url):
        site = origin(url)
        delay = self.interval
        if site in self.robots:
            delay = max(delay, self.robots[site].crawl_delay(USER_AGENT) or 0)
        async with self.pacing.setdefault(site, asyncio.Lock()):
            await asyncio.sleep(max(0, self.last_request.get(site, 0) + delay - time.monotonic()))
            self.last_request[site] = time.monotonic()

    @asynccontextmanager
    async def media_slot(self, url):
        site = origin(url)
        async with self.slots.setdefault(site[1], asyncio.Semaphore(self.per_host)):
            try:
                await self.permitted(url)
                await self.wait(url)
                if site in self.paused:
                    raise self.paused[site]
                yield
            except CrawlBlocked as exc:
                if exc.outcome in {"BLOCKED", "AUTH_REQUIRED"}:
                    self.paused[site] = exc
                raise

    async def permitted(self, url):
        site = origin(url)
        async with self.robot_locks.setdefault(site, asyncio.Lock()):
            if site in self.paused:
                raise self.paused[site]
            try:
                await self._load_rules(url, site)
            except CrawlBlocked as exc:
                self.paused[site] = exc
                raise
            if not self.robots[site].can_fetch(USER_AGENT, url):
                raise CrawlBlocked("ROBOTS_DENIED", "robots.txt 禁止访问此路径")

    async def _load_rules(self, url, site):
        if site not in self.robots:
            parts = urlsplit(url)
            robots_url = urlunsplit((parts.scheme, parts.netloc, "/robots.txt", "", ""))
            await self.wait(robots_url)
            async with self.engine.stream(robots_url, follow_redirects=False,
                                          headers={"User-Agent": USER_AGENT}) as response:
                rules = RobotFileParser(robots_url)
                terminal = status_outcome(response.status_code, response.headers)
                if terminal and terminal[0] in {"AUTH_REQUIRED", "BLOCKED"}:
                    raise CrawlBlocked(*terminal, response.headers.get("retry-after"))
                if response.status_code in (404, 410):
                    rules.parse([])
                elif response.is_success:
                    body = bytearray()
                    async for chunk in response.aiter_bytes(8192):
                        body.extend(chunk)
                        if len(body) > 512_000:
                            raise CrawlBlocked("BLOCKED", "robots.txt 超过读取上限")
                    if response.headers.get("content-type", "").lower().startswith("text/html"):
                        raise CrawlBlocked("BLOCKED", "robots.txt 返回了 HTML")
                    rules.parse(body.decode("utf-8-sig", errors="replace").splitlines())
                else:
                    raise CrawlBlocked("BLOCKED", f"robots.txt 无法读取 (HTTP {response.status_code})")
                self.robots[site] = rules
        return self.robots[site]
