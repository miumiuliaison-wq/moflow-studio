"""Configuration shared by the quality crawl stages."""
from pathlib import Path
import re
from typing import Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, PositiveInt, StringConstraints, model_validator
from typing_extensions import Annotated

from .omnicrawler.config import Settings, web_url

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = Path(__file__).with_name("quality_crawl.json")
RunID = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{0,63}$")]


class VisionEndpoint(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: Literal["ollama", "openai"]
    url: str
    model: str = ""

    @model_validator(mode="after")
    def local_only(self):
        from urllib.parse import urlsplit

        parts = urlsplit(web_url(self.url))
        if parts.hostname not in {"localhost", "127.0.0.1", "::1"} or parts.query or parts.fragment:
            raise ValueError("视觉模型地址应为本机 HTTP(S) 服务")
        return self


class QualityConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    weights: dict[str, dict[str, float]]
    min_age_hours: PositiveInt
    max_age_hours: PositiveInt
    min_score: float = Field(ge=0, le=100)
    max_per_author: int = Field(ge=1, le=2)
    simhash_distance: int = Field(ge=0, le=16)
    max_depth: int = Field(ge=0, le=10)
    max_pages: int = Field(ge=1, le=1000)
    max_path_pages: PositiveInt
    max_retries: int = Field(ge=0, le=5)
    request_interval: float = Field(ge=0, le=60)
    max_media_per_post: int = Field(ge=1, le=20)
    max_file_bytes: PositiveInt
    disk_quota_bytes: PositiveInt
    min_short_edge: PositiveInt
    min_sharpness: float = Field(ge=0)
    min_subject_span: float = Field(gt=0, le=1)
    max_video_frames: PositiveInt
    semantic_model: str
    vision_mode: Literal["fast_cpu", "hybrid", "strict_vlm"] = "hybrid"
    vlm_endpoints: list[VisionEndpoint] = Field(default_factory=list, max_length=8)
    download_concurrency: int = Field(4, ge=1, le=8)
    per_host_concurrency: int = Field(4, ge=1, le=8)
    require_unoccluded_face: bool = True
    dhash_distance: int = Field(6, ge=0, le=16)
    video_mode: Literal["keep_video", "best_frame"] = "keep_video"
    douyin_profile_limit: int = Field(4, ge=0, le=12)
    douyin_search_limit: int = Field(2, ge=1, le=4)
    max_semantic_frames: int = Field(48, ge=2, le=120)
    bait_pattern: str
    commerce_style_terms: list[str]
    commerce_reject_pattern: str
    cdn_rules: dict[str, Literal["ecom", "x_original"]]
    engine: Settings = Field(default_factory=lambda: Settings(browser_channel="chrome"))
    allow_loopback: bool = False

    @model_validator(mode="after")
    def validate_thresholds(self):
        if self.min_age_hours >= self.max_age_hours or not self.weights.get("default"):
            raise ValueError("请设置有效的发布时间区间与 default 权重")
        if any(not (0 <= v <= 100) for group in self.weights.values() for v in group.values()):
            raise ValueError("信号权重须在 0 到 100 之间")
        re.compile(self.bait_pattern)
        re.compile(self.commerce_reject_pattern)
        return self

    @classmethod
    def load(cls, path: Path | None = None):
        defaults = cls.model_validate_json(DEFAULT_CONFIG.read_text(encoding="utf-8"))
        if path is None:
            return defaults
        import json

        custom = json.loads(path.read_text(encoding="utf-8-sig"))
        values = defaults.model_dump()
        engine = dict(custom.pop("engine", {}))
        for key in ("storage_state", "profile_dir", "ca_bundle"):
            if engine.get(key):
                engine[key] = (path.parent / engine[key]).resolve()
        custom["engine"] = values["engine"] | engine
        if "weights" in custom:
            custom["weights"] = values["weights"] | custom["weights"]
        return cls.model_validate(values | custom)


class QualityRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    theme: str = Field(min_length=1, max_length=200)
    seeds: list[str] = Field(min_length=1, max_length=30)
    account_id: str = Field("", max_length=80)
    limit: int = Field(12, ge=1, le=100)
    run_id: RunID | None = None
    resume_blocked: bool = False
    confirm_reuse_rights: bool = False

    @model_validator(mode="after")
    def validate_seeds(self):
        for url in self.seeds:
            web_url(url)
            if len(url) > 4096:
                raise ValueError("种子 URL 超过 4096 字符")
        return self


class PublishFeedback(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    platform: str = Field(min_length=1, max_length=40)
    post_id: str = Field(min_length=1, max_length=200)
    reference_platform: str = Field(min_length=1, max_length=40)
    reference_post_id: str = Field(min_length=1, max_length=200)
    account_id: str = Field(min_length=1, max_length=80)
    observed_at: AwareDatetime
    views: int | None = Field(None, ge=0)
    engagements: int | None = Field(None, ge=0)
    completion_rate: float | None = Field(None, ge=0, le=1)

    @model_validator(mode="after")
    def require_observation(self):
        if self.views is None and self.engagements is None and self.completion_rate is None:
            raise ValueError("至少提供一项实际测得的发布指标")
        return self
