import asyncio
import io
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import ModuleType, SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from PIL import Image

from backend import crawler_api
from backend.asset_catalog import AssetCatalog
from backend.atelier_api import install
from backend.comment_service import DraftRequest, Reply
from backend.core import SecretVault, Store, now
from backend.kuaishou_adapter import KuaishouAdapter, UnknownReceipt
from backend.persona_store import Personas


class Vault:
    def __init__(self):
        self.data = {"deepseek": "mock-secret"}

    def get(self, key):
        return self.data.get(key, "")

    def set(self, key, value):
        self.data[key] = value


class Creator:
    def __init__(self):
        self.sent = []
        self.unknown = False
        self.before_write = None

    async def login(self, account):
        return {"state": "waiting_login"}

    async def status(self, account):
        return {"state": "connected"}

    async def logout(self, account):
        return {"ok": True}

    async def works(self, account, limit):
        return [{"id": "work", "title": "开衫"}]

    async def comments(self, account, work_id, limit):
        return [{"id": f"comment{i}", "author": "读者", "text": "真好看", "likes": i} for i in range(4)][:limit]

    async def reply(self, account, work_id, comment, text, guard):
        if self.before_write:
            self.before_write()
        await guard()
        self.sent.append((account.id, comment, text))
        if self.unknown:
            raise UnknownReceipt
        return "ok"

    async def close(self):
        pass


def llm_transport(request):
    assert request.headers.get("authorization") == "Bearer mock-secret"
    assert request.url.host == "api.deepseek.com"
    if request.url.path.endswith("/models"):
        return httpx.Response(200, json={"data": [{"id": "deepseek-flash"}]})
    payload = json.loads(request.content)
    usage = {"prompt_tokens": 12, "completion_tokens": 8}
    if payload.get("stream"):
        data = [{"choices": [{"delta": {"content": "法式画廊"}}]}, {"usage": usage, "choices": []}]
        return httpx.Response(200, text="".join("data: " + json.dumps(row) + "\n\n" for row in data) + "data: [DONE]\n\n")
    if "插件草案" in payload["messages"][0]["content"]:
        content = {"id": "local.demo", "name": "示例", "version": "1.0.0", "description": "",
                   "source": "from mcp.server.fastmcp import FastMCP\nmcp = FastMCP('demo')\n"}
    else:
        content = {"intent": "praise", "risk_flag": False, "candidates": ["谢谢喜欢呀", "总结而言，感谢"]}
    return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(content)}}], "usage": usage})


@pytest.fixture
def stack(tmp_path):
    db = Store(tmp_path / "studio.sqlite3")
    vault, creator = Vault(), Creator()
    app = FastAPI()
    installed = []

    def install_plugin(manifest):
        installed.append(manifest)
        return {"id": manifest["id"], "enabled": 0}

    async def search(*args, **kwargs):
        return [{"id": "BV123", "source": "https://www.bilibili.com/video/BV123", "title": "舞蹈", "duration": 12}]

    async def download(body, job_id):
        db.update_job(job_id, "completed", "已下载", 1)
        return ["video"]

    async def balance():
        return {"remainCoins": 0}

    engine = SimpleNamespace(db=db, chat=SimpleNamespace(plugins=SimpleNamespace(install=install_plugin)),
                             libreget=SimpleNamespace(search=search), download=download,
                             production=SimpleNamespace(rh=SimpleNamespace(check=balance)))
    catalog = AssetCatalog(tmp_path / "library")

    @app.middleware("http")
    async def host(request: Request, call_next):
        if request.url.hostname != "testserver":
            return JSONResponse({"detail": "local only"}, 403)
        response = await call_next(request)
        if request.url.path == "/":
            response.set_cookie("moflow_session", "session", httponly=True, samesite="strict")
        return response

    @app.get("/")
    def root():
        return {}

    services = install(app, engine, vault, "session", root=tmp_path, creator=creator, catalog=catalog,
                       llm_transport=httpx.MockTransport(llm_transport))
    for asset_id, kind, filename in (("video", "video", "fixture.mp4"), ("anchor", "image", "fixture.jpg")):
        media = tmp_path / filename
        media.write_bytes(b"fixture")
        db.execute("INSERT INTO assets VALUES (?,?,?,?,?,?,?,?,?)",
                   (asset_id, asset_id, kind, str(media), "", 7, now(), 0, "{}"))
    with TestClient(app) as client:
        yield SimpleNamespace(client=client, db=db, creator=creator, vault=vault,
                              catalog=catalog, installed=installed, **services)


def post(client, path, body, method="POST"):
    response = client.request(method, "/api/v1" + path, json=body)
    assert response.is_success, response.text
    return response.json() if response.content else None


def read(client, path, **params):
    response = client.get("/api/v1" + path, params=params)
    assert response.is_success, response.text
    return response.json()


def account(client, platform="kuaishou"):
    return post(client, "/accounts", {"name": "测试账号", "platform": platform})


def bind(client, a):
    persona = post(client, "/personas", {"persona_name": "人设", "banned_words": ["总结而言"], "disclosure_mode": "aigc"})
    post(client, f"/accounts/{a['id']}/persona", {"persona_id": persona["id"]}, "PUT")
    return persona


def collect(client, a):
    post(client, "/comments/sync", {"account_id": a["id"], "platform": a["platform"]})
    return read(client, "/comments", account_id=a["id"])


def test_accounts_persona_and_cookie(stack):
    c = stack.client
    assert c.post("/api/v1/accounts", json={"name": "blocked"}, headers={"x-moflow-control": "session"}).status_code == 401
    assert "HttpOnly" in c.get("/").headers["set-cookie"]
    assert c.post("/api/v1/accounts", json={"name": "bad", "platform": "mixed"}).status_code == 422
    ks, dy = account(c), account(c, "douyin")
    profile = bind(c, ks)
    assert c.put(f"/api/v1/accounts/{dy['id']}/persona", json={"persona_id": profile["id"]}).status_code == 409
    assert post(c, f"/personas/{profile['id']}", {"persona_name": "新名称"}, "PUT")["persona_name"] == "新名称"
    assert post(c, f"/accounts/{ks['id']}/login", {})["state"] == "waiting_login"
    assert read(c, f"/accounts/{ks['id']}/status")["state"] == "connected"
    assert post(c, f"/accounts/{ks['id']}/logout", {})["ok"]
    rows = {row["id"]: row for row in read(c, "/accounts")}
    assert rows[ks["id"]]["persona_id"] == profile["id"]
    assert rows[dy["id"]]["persona_id"] is None
    assert c.delete(f"/api/v1/personas/{profile['id']}").status_code == 409
    post(c, f"/accounts/{ks['id']}/persona", {"persona_id": None}, "PUT")
    assert c.delete(f"/api/v1/personas/{profile['id']}").status_code == 204


def test_deepseek_model_usage_streaming(stack):
    c = stack.client
    c.get("/")
    assert read(c, "/deepseek/settings")["configured"]
    assert "mock-secret" not in c.get("/api/v1/deepseek/settings").text
    assert post(c, "/deepseek/check", {})["selected_available"]
    assert read(c, "/atelier/runninghub-balance")["balance"] == 0
    bad = c.put("/api/v1/deepseek/settings", json={"base_url": "https://example.com"})
    assert bad.status_code == 422
    stream = c.post("/api/v1/deepseek/copilot", json={"text": "描述 Atelier Bleu", "context": "工作台"})
    assert stream.is_success and "法式画廊" in stream.text
    assert read(c, "/deepseek/settings")["usage"] == {"input": 12, "output": 8}
    post(c, "/deepseek/settings", {"monthly_token_budget": 1}, "PUT")
    assert c.post("/api/v1/deepseek/polish", json={"text": "测试"}).status_code == 429


def test_draft_confirm_idempotence_and_rate_limit(stack):
    c = stack.client
    c.get("/")
    a = account(c)
    bind(c, a)
    rows = collect(c, a)
    assert len(collect(c, a)) == 4
    identifier, other = (item["id"] for item in rows[:2])
    draft = post(c, f"/comments/{identifier}/draft", {})
    assert draft == {"intent": "praise", "risk_flag": False, "candidates": ["谢谢喜欢呀（AI 虚拟创作）"]}
    post(c, f"/comments/auto-policy/{a['id']}", {"hourly_limit": 1}, "PUT")
    assert c.post(f"/api/v1/comments/{identifier}/reply", json={"text": "好", "confirm": False, "request_id": "denied"}).status_code == 422
    body = {"text": draft["candidates"][0], "confirm": True, "request_id": "same-id"}
    for _ in range(2):
        assert post(c, f"/comments/{identifier}/reply", body)["state"] == "confirmed"
    assert len(stack.creator.sent) == 1
    different = {**body, "request_id": "other"}
    assert c.post(f"/api/v1/comments/{other}/reply", json=different).status_code == 429
    assert post(c, f"/comments/{other}/ignore", {})["status"] == "ignored"


def test_reply_uncertain_and_emergency_guard(stack):
    c = stack.client
    c.get("/")
    a = account(c, "douyin")
    bind(c, a)
    first, second = [row["id"] for row in collect(c, a)][:2]
    stack.creator.before_write = lambda: stack.db.set("automation_paused", True)
    payload = {"text": "谢谢", "request_id": "blocked", "confirm": True}
    assert c.post(f"/api/v1/comments/{first}/reply", json=payload).status_code == 409
    assert not stack.creator.sent
    stack.db.set("automation_paused", False)
    stack.creator.before_write = None
    stack.creator.unknown = True
    assert post(c, f"/comments/{second}/reply", {**payload, "request_id": "uncertain"})["state"] == "uncertain"
    assert read(c, "/comments", status="review")[0]["id"] == second
    assert c.post(f"/api/v1/comments/{second}/reply", json={**payload, "request_id": "new"}).status_code == 409


def test_auto_reply_due_queue(stack):
    c = stack.client
    c.get("/")
    a = account(c)
    bind(c, a)
    first = collect(c, a)[0]
    post(c, f"/comments/auto-policy/{a['id']}", {"enabled": True}, "PUT")
    asyncio.run(stack.comments.draft(first["id"], DraftRequest(), auto=True))
    rows = stack.db.query("SELECT due_at FROM comments WHERE id=?", (first["id"],))
    due = datetime.fromisoformat(rows[0]["due_at"])
    assert 18 <= (due - datetime.now(timezone.utc)).total_seconds() <= 90
    stack.db.execute("UPDATE comments SET due_at=? WHERE id=?", (now(), first["id"]))
    asyncio.run(stack.comments.tick())
    assert stack.comments.read(first["id"]).status == "replied"


def test_multi_target_schedule_dry_run_and_receipts(stack):
    c = stack.client
    c.get("/")
    accounts = [account(c, p)["id"] for p in ("douyin", "kuaishou", "xiaohongshu")]
    body = {"title": "短片", "asset_id": "video", "account_ids": accounts, "dry_run": True,
            "publish_at": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()}
    assert c.post("/api/v1/publish/schedule", json={**body, "publish_at": "2026-12-01T12:00:00"}).status_code == 422
    assert c.post("/api/v1/publish/schedule", json={**body, "dry_run": False}).status_code == 422
    draft = post(c, "/publish/schedule", body)
    post(c, f"/publish/schedule/{draft['id']}", {**body, "title": "更新标题"}, "PUT")
    assert [item["title"] for item in read(c, "/publish/schedule")] == ["更新标题"]
    post(c, f"/publish/schedule/{draft['id']}/run-now", {})
    asyncio.run(stack.schedule.tick())
    saved = read(c, "/publish/schedule")[0]
    assert [d["state"] for d in saved["deliveries"]] == ["simulated"] * 3
    assert c.delete(f"/api/v1/publish/schedule/{draft['id']}").status_code == 409
    untouched = post(c, "/publish/schedule", body)
    assert c.delete(f"/api/v1/publish/schedule/{untouched['id']}").status_code == 204


def patch_module(monkeypatch, name, **members):
    module = ModuleType("backend." + name)
    module.__dict__.update(members)
    monkeypatch.setitem(sys.modules, module.__name__, module)


def test_crawl_catalog_prompts_and_audit(stack, monkeypatch):
    c = stack.client
    c.get("/")
    buffer = io.BytesIO()
    Image.new("RGB", (3, 4)).save(buffer, "PNG")
    png = buffer.getvalue()
    asset = SimpleNamespace(url="https://cdn.shopify.com/test.png", title="开衫", tags=[], style_hint="")
    patch_module(monkeypatch, "outfit_connectors", SHOPIFY_STORES=[], fetch_outfit_candidates=lambda **kwargs: [asset])
    async_client = httpx.AsyncClient
    monkeypatch.setattr(crawler_api.httpx, "AsyncClient", lambda **kwargs:
                        async_client(transport=httpx.MockTransport(lambda request:
                            httpx.Response(200, headers={"content-type": "image/png"}, content=png)), **kwargs))

    def crop(source, destination, ratio):
        Image.new("RGB", (2, 3)).save(destination, "JPEG")
        return True

    patch_module(monkeypatch, "outfit_qc",
                 audit_outfit_image=lambda *a, **kw: {"passed": True, "neck_y_ratio": .2, "dhash": "test"},
                 make_headless_crop=crop)
    patch_module(monkeypatch, "local_vision_qc", audit_dance_video=lambda *a, **kw: {"passed": True})
    patch_module(monkeypatch, "ai_realism_gate", audit_realism=lambda *a, **kw: {"passed": True, "verdict": "PASS", "realism_score": 87})
    assert read(c, "/catalog/outfits") == {"items": []}
    images = post(c, "/crawl/images", {"prompt": "针织开衫"})
    assert read(c, "/atelier/jobs/" + images["job_id"])["id"] == images["job_id"]
    video = {"keyword": "舞蹈", "platform": "bilibili"}
    items = post(c, "/crawl/videos", video)["items"]
    assert len(items) == 1 and items[0]["duration"] == 12
    output = post(c, "/crawl/videos", {**video, "candidate_id": items[0]["id"]})
    for _ in range(10):
        if read(c, "/atelier/jobs/" + output["job_id"])["state"] == "completed":
            break
    dance = read(c, "/catalog/dances")["items"][0]
    assert c.get("/api/v1/catalog/dances/" + dance["id"] + "/file").content == b"fixture"
    outfit = read(c, "/catalog/outfits")["items"][0]
    path = "/api/v1/catalog/outfits/" + outfit["id"] + "/file"
    assert outfit["headless"] and c.get(path).content == png
    assert c.get(path, params={"variant": "headless"}).headers["content-type"] == "image/jpeg"
    assert len(read(c, "/prompts/search", limit=1)["items"]) == 1
    assert post(c, "/prompts/compile", {"scene": "park_walk"})["prompt"]
    assert post(c, "/realism/audit/asset", {"asset_id": "video", "anchor_id": "anchor"})["realism_score"] == 87
    assert read(c, "/realism/reports")["video"]["passed"]
    real = c.post("/api/v1/realism/audit", files={"file": ("demo.png", b"example", "image/png")})
    assert real.is_success and real.json()["passed"]
    assert read(c, "/atelier/overview")["qc_passed"] == 2


def test_automation_and_plugin_draft(stack):
    c = stack.client
    c.get("/")
    body = {"name": "测试规则", "kind": "publish", "enabled": True, "cron": "*/5 * * * *"}
    assert c.post("/api/v1/automation/rules", json={**body, "cron": "bad"}).status_code == 422
    row = post(c, "/automation/rules", body)
    assert read(c, "/automation/rules")[0]["rule"] == body
    post(c, "/automation/rules/" + row["id"], {**body, "enabled": False}, "PUT")
    assert read(c, "/automation/rules/" + row["id"] + "/result") == {"prompt": None, "retry": None}
    assert c.delete("/api/v1/automation/rules/" + row["id"]).status_code == 204
    draft = post(c, "/plugins/draft", {"description": "汇总评论热词"})
    assert post(c, "/plugins/save-draft", {**draft, "confirm": True})["enabled"] == 0
    assert len(stack.installed) == 1
    assert stack.installed[0]["format"] == "moflow-plugin/v1"
    assert Path(stack.installed[0]["args"][0]).is_file()


@pytest.mark.skipif(os.name != "nt", reason="Windows DPAPI")
def test_browser_storage_is_dpapi_and_account_isolated(tmp_path):
    db = Store(tmp_path / "storage.sqlite3")
    personas = Personas(db)
    vault = SecretVault()
    vault.path = tmp_path / "secrets.json"
    adapter = KuaishouAdapter(personas, vault)
    from backend.persona_store import NewAccount
    a = personas.create_account(NewAccount(name="A", platform="kuaishou"))
    b = personas.create_account(NewAccount(name="B", platform="kuaishou"))
    vault.set(adapter.key(a), "cookie-fixture")
    assert vault.get(adapter.key(a)) == "cookie-fixture"
    assert not vault.get(adapter.key(b))
    assert "cookie-fixture" not in vault.path.read_text()

