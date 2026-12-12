"""Passive HTTP response metadata with per-record and per-page limits."""

import asyncio
import json
import re
from urllib.parse import urlsplit

from pydantic import BaseModel

from .config import Settings


def mime_type(headers) -> str:
    return headers.get("content-type", "").partition(";")[0].strip().lower()


class NetworkResponse(BaseModel):
    url: str
    status: int
    content_type: str
    truncated: bool = False


class ResponseCapture:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.pattern = re.compile(settings.response_url_pattern) if settings.response_url_pattern else None
        self.allowed = {mime.strip().lower() for mime in settings.response_content_types}
        self.events: list[NetworkResponse] = []
        self.payloads = []
        self.tasks = []

    def add(self, url, status, headers):
        mime = mime_type(headers)
        if (not self.settings.capture_responses or len(self.events) >= self.settings.response_max_items
                or (self.pattern and not self.pattern.search(url)) or (self.allowed and mime not in self.allowed)):
            return
        limit = self.settings.response_max_bytes
        event = NetworkResponse(url=url, status=status, content_type=mime)
        if len(event.model_dump_json().encode("utf-8")) > limit:
            event.truncated = True
            event.content_type = mime[:64]
            event.url = url.encode("utf-8")[:limit - 160].decode("utf-8", errors="ignore")
            while len(event.model_dump_json().encode("utf-8")) > limit:
                event.url = event.url[:len(event.url) // 2]
        self.events.append(event)

    async def _read_json(self, response):
        try:
            async with asyncio.timeout(2):
                body = await response.body()
            if len(body) <= 512_000:
                self.payloads.append(json.loads(body))
        except Exception:
            return

    async def collect(self):
        if self.tasks:
            await asyncio.gather(*self.tasks)

    def listen(self, page):
        def received(response):
            self.add(response.url, response.status, response.headers)
            if not self.settings.metadata_only or len(self.tasks) >= 12:
                return
            headers = response.headers
            length = headers.get("content-length", "")
            url = urlsplit(response.url)
            # The browser has already received the first-party response. Apply
            # both its advertised wire limit and the decoded cap in _read_json.
            known_feed = url.hostname == "www.douyin.com" and url.path.startswith("/aweme/")
            if (response.ok and response.request.resource_type in {"xhr", "fetch"}
                    and mime_type(headers) == "application/json" and length.isdecimal()
                    and 0 < int(length) <= 512_000 and (known_feed or not headers.get("content-encoding"))
                    and url.netloc == urlsplit(page.url).netloc):
                self.tasks.append(asyncio.create_task(self._read_json(response)))

        if self.settings.capture_responses:
            page.on("response", received)
