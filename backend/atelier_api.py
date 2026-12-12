"""Composition point. Mount after the legacy API routes and before static files."""
from __future__ import annotations

from contextlib import asynccontextmanager
from hmac import compare_digest
import asyncio
import os
from pathlib import Path

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.routing import APIRoute

from . import automation_api, comment_api, crawler_api, deepseek_client, dsh_bridge_api, persona_store, publish_api
from .comment_service import Comments
from .core import ROOT
from .crawler_api import Crawlers
from .deepseek_client import DeepSeek
from .kuaishou_adapter import KuaishouAdapter
from .persona_store import Personas
from .scheduler_service import Schedule


def install(app: FastAPI, engine, vault, session: str, *, root: Path = ROOT, creator=None, catalog=None,
            llm_transport=None):
    db = engine.db
    personas = Personas(db)
    creators = creator or KuaishouAdapter(personas, vault, getattr(engine, "platform", None))
    llm = DeepSeek(db, vault, llm_transport)
    comments = Comments(db, personas, creators, llm)
    schedule = Schedule(db, personas, creators, root)
    crawl = Crawlers(db, engine, root, catalog)
    rules = automation_api.Rules(db, comments, schedule, crawl, vault)
    plugins = engine.chat.plugins

    def require_session(request: Request):
        if request.method in {"GET", "HEAD", "OPTIONS"}:
            return
        control = os.environ.get("MOFLOW_CONTROL_TOKEN", "")
        if control and compare_digest(request.headers.get("x-moflow-control", "").encode(), control.encode()):
            return
        if not compare_digest(request.cookies.get("moflow_session", "").encode(), session.encode()):
            raise HTTPException(401, "请重新打开 Atelier Bleu 建立本地会话")

    dsh_router, dsh_jobs = dsh_bridge_api.router(db, root, vault=vault)

    @asynccontextmanager
    async def lifespan(_):
        comments.recover()
        schedule.recover()
        scheduler = AsyncIOScheduler(timezone="UTC")
        for job, seconds in [(schedule.tick, 5), (comments.tick, 5), (rules.tick, 20)]:
            scheduler.add_job(job, "interval", seconds=seconds, id=job.__qualname__, coalesce=True, max_instances=1)
        scheduler.start()
        try:
            yield
        finally:
            scheduler.shutdown(wait=False)
            dsh_jobs.stop_all()
            await crawl.close()
            await creators.close()

    api = APIRouter(dependencies=[Depends(require_session)], lifespan=lifespan)
    for group in (persona_store.router(personas, creators), comment_api.router(comments),
                  publish_api.router(schedule), crawler_api.router(crawl), deepseek_client.router(llm),
                  automation_api.router(rules, llm, plugins, root), dsh_router):
        api.include_router(group)

    @api.get("/api/v1/atelier/overview")
    async def overview():
        usage = llm.usage()
        counts = db.query("SELECT count(*) n FROM comments WHERE status IN ('pending','drafted','review')")[0]
        qc = db.query("""SELECT count(*) n,sum(CASE WHEN message='真实度通过' THEN 1 ELSE 0 END) passed
                         FROM events WHERE kind='realism'""")[0]
        return {"pending_comments": counts["n"], "qc_total": qc["n"], "qc_passed": qc["passed"] or 0,
                "deepseek_configured": bool(vault.get("deepseek")), "deepseek_tokens": sum(usage.values())}

    @api.get("/api/v1/atelier/runninghub-balance")
    async def balance():
        raw = None
        try:
            summary = await engine.production.rh.check()
            raw = next((summary[key] for key in ("remainPoint", "balance", "remainCoins", "remainCredits", "coins")
                        if summary.get(key) is not None), None)
            if raw is None and isinstance(summary.get("data"), dict):
                raw = summary["data"].get("remainPoint") or summary["data"].get("remainCoins")
            if raw is not None:
                return {"balance": float(raw), "unit": "points"}
        except Exception:
            raw = None
        try:
            from .workflow_runner import WorkflowRunner
            st = await asyncio.to_thread(WorkflowRunner().account_status)
            pts = st.get("remainPoint") if isinstance(st, dict) else None
            if pts is not None:
                return {"balance": float(pts), "unit": "points"}
        except Exception:
            pass
        return {"balance": None, "unit": "points"}

    replaced = {("/api/v1/accounts", "GET"), ("/api/v1/accounts", "POST"),
                ("/api/v1/accounts/{identifier}/login", "POST"), ("/api/v1/accounts/{identifier}/status", "GET"),
                ("/api/v1/accounts/{identifier}/logout", "POST")}
    app.router.routes[:] = [
        route for route in app.router.routes if not isinstance(route, APIRoute) or
        not any((route.path, method) in replaced for method in route.methods or ())
    ]
    app.include_router(api)
    return {"comments": comments, "schedule": schedule, "crawlers": crawl, "rules": rules}

