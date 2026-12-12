"""Scheduling and per-account receipt endpoints."""
from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import AwareDatetime

from .scheduler_service import PostInput, Schedule, ScheduledPost


def router(service: Schedule) -> APIRouter:
    api = APIRouter(prefix="/api/v1/publish/schedule")

    @api.get("")
    def listing(start: AwareDatetime | None = None, end: AwareDatetime | None = None) -> list[ScheduledPost]:
        return service.list(start, end)

    @api.post("", status_code=201)
    def create(body: PostInput) -> ScheduledPost:
        return service.save(body)

    @api.put("/{identifier}")
    def update(identifier: str, body: PostInput) -> ScheduledPost:
        return service.save(body, identifier)

    @api.delete("/{identifier}", status_code=204)
    def delete(identifier: str) -> None:
        service.delete(identifier)

    @api.post("/{identifier}/run-now")
    def run(identifier: str) -> ScheduledPost:
        service.assert_running()
        return service.run_now(identifier)

    @api.get("/{identifier}/receipt/{account_id}")
    def receipt(identifier: str, account_id: str):
        post = service.read(identifier)
        if not any(d.account_id == account_id and d.screenshot for d in post.deliveries):
            raise HTTPException(404, "截图回执不存在")
        path = service.file(identifier, account_id)
        if not path.is_file():
            raise HTTPException(404, "截图回执文件已移除")
        return FileResponse(path, media_type="image/png")

    return api

