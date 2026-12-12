from pathlib import Path
import re
from typing import Annotated, Literal
from urllib.parse import urlsplit

import yaml
from pydantic import BaseModel, ConfigDict, Field, PositiveInt, model_validator


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    timeout_seconds: PositiveInt = 30
    browser_channel: Literal["chrome", "chromium", "msedge"] = "chromium"
    headed: bool = False
    metadata_only: bool = False
    curl_tls_fallback: bool = False
    allow_browser: bool = True
    static_max_bytes: PositiveInt = 4 * 1024 * 1024
    skeleton_text_chars: PositiveInt = 100
    skeleton_density: Annotated[float, Field(gt=0, le=1)] = 0.12
    capture_responses: bool = True
    response_url_pattern: str | None = None
    response_content_types: list[str] = Field(default_factory=list)
    response_max_items: PositiveInt = 100
    response_max_bytes: Annotated[int, Field(ge=256, le=16384)] = 2048
    wait_for_css: str | None = None
    ca_bundle: Path | None = None
    storage_state: Path | None = None
    profile_dir: Path | None = None
    auth_probe_url: str | None = None
    auth_probe_css: str | None = None
    auth_probe_timeout_seconds: PositiveInt = 8

    @model_validator(mode="after")
    def validate_options(self):
        if self.storage_state and self.profile_dir:
            raise ValueError("storage_state 和 profile_dir 只能使用一个")
        if (self.storage_state or self.profile_dir) and not (self.auth_probe_url and self.auth_probe_css):
            raise ValueError("授权会话需要 auth_probe_url 和 auth_probe_css")
        if self.auth_probe_url:
            web_url(self.auth_probe_url)
        if self.response_url_pattern is not None:
            try:
                re.compile(self.response_url_pattern)
            except re.error as exc:
                raise ValueError(f"response_url_pattern 无效：{exc}") from exc
        return self

    @classmethod
    def load(cls, path: Path, **overrides) -> "Settings":
        values = yaml.safe_load(path.read_text("utf-8")) or {}
        if not isinstance(values, dict):
            raise ValueError("配置文件需要一个 YAML 映射")
        for name in ("storage_state", "profile_dir", "ca_bundle"):
            if values.get(name):
                values[name] = (path.parent / values[name]).resolve()
        return cls.model_validate(values | overrides)


def web_url(value: str) -> str:
    parts = urlsplit(value)
    if (parts.scheme not in {"http", "https"} or not parts.hostname or parts.username is not None
            or "\\" in parts.netloc or any(ord(c) < 32 for c in value)):
        raise ValueError("请输入不含账号密码的 HTTP(S) URL")
    if parts.port is not None and not 1 <= parts.port <= 65535:
        raise ValueError("请输入不含账号密码的 HTTP(S) URL")
    return value


def origin(url: str) -> tuple[str, str | None, int]:
    parts = urlsplit(url)
    return parts.scheme, parts.hostname, parts.port or (443 if parts.scheme == "https" else 80)
