"""DeepSeek client, with structured results and local usage accounting."""
from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from typing import Literal, TypeVar
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field, ValidationError, field_validator

from .core import SecretVault, Store, now
from .persona_store import Input

T = TypeVar("T", bound=BaseModel)


class DeepSeekSettings(Input):
    model: Literal["deepseek-chat", "deepseek-reasoner", "deepseek-flash", "deepseek-v4-pro"] = "deepseek-flash"
    base_url: str = "https://api.deepseek.com"
    monthly_token_budget: int = Field(0, ge=0, le=1_000_000_000)

    @field_validator("base_url")
    @classmethod
    def validate_url(cls, value: str) -> str:
        url = urlsplit(value)
        if url.scheme != "https" or not url.hostname or url.username or url.password or url.query or url.fragment:
            raise ValueError("Base URL 必须为 HTTPS 地址")
        return value.rstrip("/")


class SettingsUpdate(DeepSeekSettings):
    confirm_custom_endpoint: Literal[True] | None = None


class TextRequest(Input):
    text: str = Field(min_length=1, max_length=6000)
    context: str = Field("", max_length=300)


class DeepSeek:
    def __init__(self, db: Store, vault: SecretVault, transport: httpx.AsyncBaseTransport | None = None):
        self.db, self.vault, self.transport = db, vault, transport
        self.lock = asyncio.Lock()
        db.execute("CREATE TABLE IF NOT EXISTS atelier_token_usage(at TEXT, input INTEGER, output INTEGER)")

    def settings(self) -> DeepSeekSettings:
        return DeepSeekSettings.model_validate(self.db.get("atelier_deepseek", {}))

    def usage(self) -> dict[str, int]:
        return self.db.query("""SELECT coalesce(sum(input),0) input,coalesce(sum(output),0) output
                               FROM atelier_token_usage WHERE at>=?""", (now()[:7],))[0]

    def request(self, system: str, user: str, stream: bool, structured: bool, max_tokens: int = 768):
        settings = self.settings()
        key = self.vault.get("deepseek")
        if not key:
            raise HTTPException(409, "请先配置 DeepSeek API 密钥")
        budget = settings.monthly_token_budget
        used = sum(self.usage().values())
        if budget and used + len(system.encode()) + len(user.encode()) + max_tokens + 256 > budget:
            raise HTTPException(429, "DeepSeek 月度 Token 预算不足")
        body = {"model": settings.model, "messages": [{"role": "system", "content": system},
            {"role": "user", "content": user}], "max_tokens": max_tokens, "stream": stream}
        if settings.model in {"deepseek-flash", "deepseek-v4-pro"}:
            body["thinking"] = {"type": "disabled"}
        if structured:
            body["response_format"] = {"type": "json_object"}
        if stream:
            body["stream_options"] = {"include_usage": True}
        headers = {"Authorization": "Bearer " + key}
        return settings.base_url + "/chat/completions", headers, body

    def record(self, usage: dict) -> None:
        counts = [usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0)]
        if all(type(count) is int and count >= 0 for count in counts):
            self.db.execute("INSERT INTO atelier_token_usage VALUES (?,?,?)", (now(), *counts))

    async def complete(self, system: str, user: str, *, structured: bool = False, max_tokens: int = 768) -> str:
        async with self.lock:
            url, headers, body = self.request(system, user, False, structured, max_tokens)
            try:
                async with httpx.AsyncClient(transport=self.transport, timeout=45, trust_env=False) as client:
                    response = await client.post(url, headers=headers, json=body)
                    response.raise_for_status()
                    data = response.json()
                    self.record(data.get("usage") or {})
                    text = data["choices"][0]["message"]["content"]
                    if isinstance(text, str) and text.strip():
                        return text.strip()
            except httpx.HTTPStatusError as exc:
                raise HTTPException(502, f"DeepSeek 返回 HTTP {exc.response.status_code}") from None
            except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError, AttributeError):
                raise HTTPException(502, "DeepSeek 连接失败或响应格式异常") from None
        raise HTTPException(502, "DeepSeek 返回空内容")

    async def json(self, system: str, user: str, schema: type[T], *, max_tokens: int = 768) -> T:
        text = await self.complete(system + "\n只输出 JSON 对象。", user, structured=True, max_tokens=max_tokens)
        try:
            return schema.model_validate_json(text)
        except ValidationError:
            raise HTTPException(502, "DeepSeek 返回的 JSON 未通过格式校验") from None

    async def stream(self, system: str, user: str) -> AsyncIterator[str]:
        async with self.lock:
            url, headers, body = self.request(system, user, True, False)
            async with httpx.AsyncClient(transport=self.transport, timeout=45, trust_env=False) as client:
                async with client.stream("POST", url, headers=headers, json=body) as response:
                    response.raise_for_status()
                    async for line in response.aiter_lines():
                        if not line.startswith("data: "):
                            continue
                        if line[6:] == "[DONE]":
                            return
                        chunk = json.loads(line[6:])
                        if chunk.get("usage"):
                            self.record(chunk["usage"])
                        if chunk.get("choices"):
                            text = chunk["choices"][0].get("delta", {}).get("content")
                            if text:
                                yield text
                    raise HTTPException(502, "DeepSeek 流式响应提前结束")


def router(client: DeepSeek) -> APIRouter:
    api = APIRouter(prefix="/api/v1/deepseek")

    @api.get("/settings")
    def settings():
        return {"settings": client.settings(), "configured": bool(client.vault.get("deepseek")), "usage": client.usage()}

    @api.put("/settings")
    async def update(body: SettingsUpdate) -> DeepSeekSettings:
        if body.base_url != "https://api.deepseek.com" and not body.confirm_custom_endpoint:
            raise HTTPException(422, "请确认允许向此服务发送 DeepSeek 密钥")
        settings = DeepSeekSettings.model_validate(body.model_dump(exclude={"confirm_custom_endpoint"}))
        client.db.set("atelier_deepseek", settings.model_dump())
        return settings

    @api.post("/check")
    async def check():
        settings = client.settings()
        key = client.vault.get("deepseek")
        if not key:
            raise HTTPException(409, "请先配置 DeepSeek API 密钥")
        try:
            async with httpx.AsyncClient(transport=client.transport, timeout=15, trust_env=False) as http:
                response = await http.get(settings.base_url + "/models", headers={"Authorization": "Bearer " + key})
                response.raise_for_status()
                models = response.json()["data"]
                available = any(row.get("id") == settings.model for row in models)
        except (httpx.HTTPError, ValueError, TypeError, KeyError, AttributeError):
            raise HTTPException(502, "无法连接选定的 DeepSeek 服务") from None
        return {"connected": True, "selected_available": available}

    @api.post("/polish")
    async def polish(body: TextRequest):
        return {"text": await client.complete(
            "润色创作者的中文发布文案。保留事实，短句，口语化，输出改好的正文。",
            body.text,
        )}

    @api.post("/copilot")
    async def copilot(body: TextRequest):
        async def events():
            try:
                async for text in client.stream("你是 Atelier Bleu 创作副驾驶。给出简练、可执行的中文建议。",
                    json.dumps(body.model_dump(), ensure_ascii=False)):
                    yield "data: " + json.dumps({"text": text}, ensure_ascii=False) + "\n\n"
            except HTTPException as exc:
                yield "data: " + json.dumps({"error": str(exc.detail)}, ensure_ascii=False) + "\n\n"
            except (httpx.HTTPError, ValueError, TypeError, KeyError):
                yield 'data: {"error":"DeepSeek 流式连接中断"}\n\n'
        return StreamingResponse(events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})

    return api

