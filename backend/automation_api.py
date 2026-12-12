"""Local automation templates and explicitly reviewed MCP plugin drafts."""
from __future__ import annotations

import ast
import asyncio
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from apscheduler.triggers.cron import CronTrigger
from fastapi import APIRouter, HTTPException
from jsonschema import Draft202012Validator
from pydantic import Field

from .comment_service import DraftRequest, Sync
from .core import now, uid
from .crawler_api import Images
from .persona_store import Input, ShortText


class Trigger(Input):
    name: ShortText
    enabled: bool = False
    cron: str = Field("*/30 * * * *", max_length=100)


class CommentRule(Trigger):
    kind: Literal["comments"]
    account_id: ShortText


class ImageRule(Trigger):
    kind: Literal["images"]
    images: Images


class PublishRule(Trigger):
    kind: Literal["publish"]


class RealismRule(Trigger):
    kind: Literal["realism"]
    asset_id: ShortText
    anchor_id: ShortText
    prompt: str = Field(min_length=1, max_length=3000)
    allow_runninghub_retry: Literal[True] | None = None


Rule = Annotated[CommentRule | ImageRule | PublishRule | RealismRule, Field(discriminator="kind")]


class PluginRequest(Input):
    description: str = Field(min_length=1, max_length=3000)


class PluginDraft(Input):
    id: str = Field(pattern=r"^[a-z][a-z0-9.-]{2,70}$")
    name: ShortText
    version: str = Field("1.0.0", min_length=1, max_length=40)
    description: str = Field("", max_length=2000)
    source: str = Field(min_length=1, max_length=20000)


class PluginSave(PluginDraft):
    confirm: Literal[True]


class Rules:
    def __init__(self, db, comments, schedule, crawl, vault):
        self.db, self.comments, self.schedule, self.crawl, self.vault = db, comments, schedule, crawl, vault
        with db.conn() as c:
            c.executescript("""
                CREATE TABLE IF NOT EXISTS atelier_rules (id TEXT PRIMARY KEY,payload TEXT,next_at TEXT,last_at TEXT);
                CREATE TABLE IF NOT EXISTS atelier_processed (rule_id TEXT,asset_id TEXT,PRIMARY KEY(rule_id,asset_id));
            """)

    def next(self, cron: str, current: datetime) -> str:
        try:
            trigger = CronTrigger.from_crontab(cron, timezone=ZoneInfo("Asia/Shanghai"))
            result = trigger.get_next_fire_time(None, current + timedelta(seconds=1))
            if result is None:
                raise ValueError
            return result.astimezone(timezone.utc).isoformat()
        except ValueError:
            raise HTTPException(422, "Cron 需要填写分、时、日、月、星期五个字段") from None

    def list(self):
        return [{"id": row["id"], "rule": json.loads(row["payload"]), "next_at": row["next_at"],
                 "last_at": row["last_at"]} for row in self.db.query("SELECT * FROM atelier_rules ORDER BY rowid DESC")]

    def save(self, body: Rule, identifier: str | None = None):
        next_at = self.next(body.cron, datetime.now(timezone.utc))
        if isinstance(body, CommentRule):
            self.comments.personas.account(body.account_id)
        if isinstance(body, RealismRule):
            self.crawl.asset_path(body.anchor_id)
        if identifier:
            if not self.db.execute("UPDATE atelier_rules SET payload=?,next_at=? WHERE id=?",
                                   (body.model_dump_json(), next_at, identifier)):
                raise HTTPException(404, "自动化规则不存在")
        else:
            identifier = uid()
            self.db.execute("INSERT INTO atelier_rules VALUES (?,?,?,NULL)",
                            (identifier, body.model_dump_json(), next_at))
        return {"id": identifier}

    async def tick(self) -> None:
        from pydantic import TypeAdapter
        if self.db.get("automation_paused", False):
            return
        rows = self.db.query("SELECT * FROM atelier_rules WHERE next_at<=? ORDER BY next_at LIMIT 12", (now(),))
        for row in rows:
            if self.db.get("automation_paused", False):
                return
            identifier = row["id"]
            rule = TypeAdapter(Rule).validate_json(row["payload"])
            if not self.db.execute("UPDATE atelier_rules SET next_at=? WHERE id=? AND next_at=? AND payload=?",
                                   (self.next(rule.cron, datetime.now(timezone.utc)), identifier, row["next_at"], row["payload"])):
                continue
            if not rule.enabled:
                continue
            try:
                await self.run(identifier, rule)
                self.db.event("automation", identifier, "规则已完成本次检查")
            except (HTTPException, ValueError, OSError) as exc:
                detail = str(exc.detail) if isinstance(exc, HTTPException) else type(exc).__name__
                self.db.event("automation", identifier, "规则中止：" + detail)
            except Exception:
                self.db.event("automation", identifier, "规则执行异常，请检查依赖与本地服务")
            finally:
                self.db.execute("UPDATE atelier_rules SET last_at=? WHERE id=?", (now(), identifier))

    async def run(self, identifier: str, rule: Rule):
        self.crawl.assert_active()
        if isinstance(rule, CommentRule):
            account = self.comments.personas.account(rule.account_id)
            await self.comments.sync(Sync(account_id=account.id, platform=account.platform, limit=30))
            for item in self.comments.list(account.id, account.platform, "pending", None, 10, 0):
                self.crawl.assert_active()
                await self.comments.draft(item.id, DraftRequest(), auto=True)
        elif isinstance(rule, ImageRule):
            self.crawl.start("images", rule.images, self.crawl.images)
        elif isinstance(rule, PublishRule):
            await self.schedule.tick()
        else:
            await self.realism(identifier, rule)

    async def realism(self, identifier: str, rule: RealismRule):
        from .prompt_library import PromptCompiler

        rows = self.db.query("SELECT path FROM assets WHERE id=?", (rule.asset_id,))
        if not rows or not (path := Path(rows[0]["path"])).is_file():
            return
        if not self.db.execute("INSERT OR IGNORE INTO atelier_processed VALUES (?,?)", (identifier, rule.asset_id)):
            return
        anchor = self.crawl.asset_path(rule.anchor_id)
        result = await self.crawl.audit(path, anchor, rule.asset_id)
        reasons = result.get("failure_reasons", [])
        if result.get("passed") or not any(reason.startswith("ai_probability_high") for reason in reasons):
            return
        revised = PromptCompiler.mutate_for_retry(rule.prompt, "hailuo_i2v", reasons)
        self.db.set("atelier_revised_prompt:" + identifier, revised)
        if not rule.allow_runninghub_retry:
            self.db.event("automation", identifier, "已改写提示词，等待人工重做")
            return
        from .workflow_runner import WorkflowRunner
        key = self.vault.get("runninghub")
        if not key:
            raise HTTPException(409, "请先配置 RunningHub 密钥")
        self.crawl.assert_active()
        output = await asyncio.to_thread(WorkflowRunner(api_key=key).run_recipe,
                                         mode="daily_i2v", character_path=anchor, motion_prompt=revised,
                                         out_dir=self.crawl.root / "retry" / uid())
        report = await self.crawl.audit(Path(output["output_path"]), anchor)
        self.db.set("atelier_retry_result:" + identifier, {"audit": report, "points": output.get("charged_points")})
        self.db.event("automation", identifier, "一次 RunningHub 重做已返回并完成质检")


def router(rules: Rules, llm, plugins, root: Path) -> APIRouter:
    api = APIRouter(prefix="/api/v1")

    @api.get("/automation/rules")
    def list_rules():
        return rules.list()

    @api.post("/automation/rules", status_code=201)
    def create(body: Rule):
        return rules.save(body)

    @api.put("/automation/rules/{identifier}")
    def update(identifier: str, body: Rule):
        return rules.save(body, identifier)

    @api.delete("/automation/rules/{identifier}", status_code=204)
    def delete(identifier: str) -> None:
        if not rules.db.execute("DELETE FROM atelier_rules WHERE id=?", (identifier,)):
            raise HTTPException(404, "自动化规则不存在")

    @api.get("/automation/rules/{identifier}/result")
    def result(identifier: str):
        return {"prompt": rules.db.get("atelier_revised_prompt:" + identifier),
                "retry": rules.db.get("atelier_retry_result:" + identifier)}

    @api.post("/plugins/draft")
    async def draft(body: PluginRequest) -> PluginDraft:
        return await llm.json(
            "生成 Python MCP stdio 插件草案。只使用 mcp.server.fastmcp.FastMCP，明确工具权限，"
            "默认只读和不含密钥，入口使用 mcp.run(transport='stdio')。"
            "JSON 字段 id、name、version、description、source。id 使用小写反域名。",
            body.description, PluginDraft, max_tokens=4096)

    @api.post("/plugins/save-draft", status_code=201)
    async def save_draft(body: PluginSave):
        from .plugins import PluginManifest
        if body.id.startswith("moflow.") or not re.fullmatch(r"[a-z0-9.-]+", body.id):
            raise HTTPException(422, "请使用自定义插件 ID")
        try:
            ast.parse(body.source)
        except SyntaxError:
            raise HTTPException(422, "Python 插件源码语法错误") from None
        directory = (root / "atelier_plugins" / uid()).resolve()
        directory.mkdir(parents=True)
        source = directory / "server.py"
        manifest = PluginManifest(id=body.id, name=body.name, description=body.description, version=body.version,
                                  command="python", args=[str(source)], cwd=str(directory))
        Draft202012Validator(PluginManifest.model_json_schema()).validate(manifest.model_dump())
        source.write_text(body.source, encoding="utf-8")
        (directory / "plugin.json").write_text(manifest.model_dump_json(indent=2), encoding="utf-8")
        try:
            return plugins.install(manifest.model_dump())
        except (ValueError, RuntimeError):
            source.unlink(missing_ok=True)
            (directory / "plugin.json").unlink(missing_ok=True)
            directory.rmdir()
            raise HTTPException(409, "插件安装失败，请检查清单和插件 ID 是否已安装") from None

    return api

