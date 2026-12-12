"""HTTP API for comment review and automatic reply rules."""
from fastapi import APIRouter, Query

from .comment_service import Comment, Comments, Draft, DraftRequest, Intent, Policy, Reply, State, Sync
from .persona_store import Platform


def router(service: Comments) -> APIRouter:
    api = APIRouter(prefix="/api/v1/comments")

    @api.post("/sync")
    async def sync(body: Sync):
        return await service.sync(body)

    @api.get("")
    def list_comments(account_id: str | None = None, platform: Platform | None = None,
                      status: State | None = None, intent: Intent | None = None,
                      limit: int = Query(40, ge=1, le=100), offset: int = Query(0, ge=0, le=10000)) -> list[Comment]:
        return service.list(account_id, platform, status, intent, limit, offset)

    @api.get("/auto-policy/{account_id}")
    def policy(account_id: str) -> Policy:
        service.personas.account(account_id)
        return service.policy(account_id)

    @api.put("/auto-policy/{account_id}")
    def set_policy(account_id: str, body: Policy) -> Policy:
        return service.set_policy(account_id, body)

    @api.post("/{identifier}/draft")
    async def draft(identifier: str, body: DraftRequest) -> Draft:
        return await service.draft(identifier, body)

    @api.post("/{identifier}/ignore")
    def ignore(identifier: str) -> Comment:
        return service.ignore(identifier)

    @api.post("/{identifier}/reply")
    async def reply(identifier: str, body: Reply):
        return await service.reply(identifier, body)

    return api

