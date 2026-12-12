"""Account metadata and per-account persona cards."""
from __future__ import annotations

import json
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from typing_extensions import Annotated

from .core import Store, now, uid

Platform = Literal["douyin", "kuaishou", "xiaohongshu"]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class PersonaInput(Input):
    persona_name: ShortText
    age_style: str = Field("", max_length=120)
    tone: str = Field("", max_length=300)
    catchphrases: list[ShortText] = Field(default_factory=list, max_length=20)
    banned_words: list[ShortText] = Field(default_factory=list, max_length=50)
    disclosure_mode: Literal["off", "aigc"] = "off"
    reply_boundaries: str = Field("", max_length=1000)
    passport_dir: str = Field("", max_length=400)
    hook_style: str = Field("", max_length=200)
    style_tags: list[ShortText] = Field(default_factory=list, max_length=25)
    audience_tags: list[ShortText] = Field(default_factory=list, max_length=25)


class Persona(PersonaInput):
    id: str


class NewAccount(Input):
    name: ShortText = "新账号"
    platform: Platform = "douyin"


class Binding(Input):
    persona_id: str | None


class Account(Input):
    id: str
    name: str
    platform: Platform
    state: str
    updated: str
    persona_id: str | None
    avatar_url: str | None = None
    followers: int | None = None
    works: int | None = None
    replies_today: int = 0


class Personas:
    def __init__(self, db: Store):
        self.db = db
        with db.conn() as c:
            c.executescript("""
                CREATE TABLE IF NOT EXISTS atelier_personas(id TEXT PRIMARY KEY, payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS atelier_accounts(id TEXT PRIMARY KEY, platform TEXT NOT NULL, persona_id TEXT);
            """)

    def list(self) -> list[Persona]:
        return [Persona(id=r["id"], **json.loads(r["payload"])) for r in self.db.query(
            "SELECT * FROM atelier_personas ORDER BY rowid DESC"
        )]

    def get(self, identifier: str) -> Persona:
        rows = self.db.query("SELECT payload FROM atelier_personas WHERE id=?", (identifier,))
        if not rows:
            raise HTTPException(404, "人设卡不存在")
        return Persona(id=identifier, **json.loads(rows[0]["payload"]))

    def save(self, data: PersonaInput, identifier: str | None = None) -> Persona:
        if identifier is None:
            identifier = uid()
            self.db.execute("INSERT INTO atelier_personas VALUES (?,?)", (identifier, data.model_dump_json()))
        elif not self.db.execute("UPDATE atelier_personas SET payload=? WHERE id=?", (data.model_dump_json(), identifier)):
            raise HTTPException(404, "人设卡不存在")
        return Persona(id=identifier, **data.model_dump())

    def delete(self, identifier: str) -> None:
        with self.db.conn() as c:
            c.execute("BEGIN IMMEDIATE")
            if c.execute("""SELECT 1 FROM atelier_accounts m JOIN accounts a ON a.id=m.id
                           WHERE m.persona_id=?""", (identifier,)).fetchone():
                raise HTTPException(409, "请先解除账号的人设绑定")
            if not c.execute("DELETE FROM atelier_personas WHERE id=?", (identifier,)).rowcount:
                raise HTTPException(404, "人设卡不存在")
            c.execute("UPDATE atelier_accounts SET persona_id=NULL WHERE persona_id=?", (identifier,))

    def accounts(self, identifier: str | None = None) -> list[Account]:
        sql = """SELECT a.*,COALESCE(m.platform,'douyin') platform,m.persona_id
                 FROM accounts a LEFT JOIN atelier_accounts m ON a.id=m.id"""
        rows = self.db.query(sql + (" WHERE a.id=?" if identifier else " ORDER BY a.rowid DESC"),
                             (identifier,) if identifier else ())
        result = []
        for row in rows:
            data = json.loads(row["payload"])
            avatar = data.get("avatar_url") or data.get("avatar")
            replies = self.db.query(
                "SELECT count(*) n FROM actions WHERE account=? AND action='atelier_comment' AND state='confirmed' AND updated>=?",
                (row["id"], now()[:10]),
            )[0]["n"]
            result.append(Account(id=row["id"], name=row["name"], platform=row["platform"],
                state=row["state"], updated=row["updated"], persona_id=row["persona_id"],
                avatar_url=avatar if isinstance(avatar, str) and avatar.startswith("https://") else None,
                followers=data.get("followers") if isinstance(data.get("followers"), int) else None,
                works=data.get("works") if isinstance(data.get("works"), int) else None, replies_today=replies))
        return result

    def account(self, identifier: str) -> Account:
        items = self.accounts(identifier)
        if not items:
            raise HTTPException(404, "账号不存在")
        return items[0]

    def create_account(self, data: NewAccount) -> Account:
        identifier = uid()
        with self.db.conn() as c:
            c.execute("INSERT INTO accounts VALUES (?,?,?,?,?)", (identifier, data.name, "not_logged_in", "{}", now()))
            c.execute("INSERT INTO atelier_accounts VALUES (?,?,NULL)", (identifier, data.platform))
        return self.account(identifier)

    def bind(self, identifier: str, body: Binding) -> Account:
        account = self.account(identifier)
        with self.db.conn() as c:
            c.execute("BEGIN IMMEDIATE")
            if not c.execute("SELECT 1 FROM accounts WHERE id=?", (identifier,)).fetchone():
                raise HTTPException(404, "账号不存在")
            if body.persona_id and not c.execute("SELECT 1 FROM atelier_personas WHERE id=?", (body.persona_id,)).fetchone():
                raise HTTPException(404, "人设卡不存在")
            if body.persona_id and c.execute("""SELECT 1 FROM atelier_accounts m JOIN accounts a ON a.id=m.id
                      WHERE m.persona_id=? AND m.id!=?""", (body.persona_id, identifier)).fetchone():
                raise HTTPException(409, "人设卡已绑定其他账号，请为此账号创建独立人设卡")
            c.execute("""INSERT INTO atelier_accounts VALUES (?,?,?)
                         ON CONFLICT(id) DO UPDATE SET persona_id=excluded.persona_id""",
                      (identifier, account.platform, body.persona_id))
        return self.account(identifier)


def router(store: Personas, creators) -> APIRouter:
    api = APIRouter(prefix="/api/v1")

    @api.get("/personas")
    def list_personas() -> list[Persona]:
        return store.list()

    @api.post("/personas", status_code=201)
    def create_persona(body: PersonaInput) -> Persona:
        return store.save(body)

    @api.put("/personas/{identifier}")
    def update_persona(identifier: str, body: PersonaInput) -> Persona:
        return store.save(body, identifier)

    @api.delete("/personas/{identifier}", status_code=204)
    def delete_persona(identifier: str) -> None:
        store.delete(identifier)

    @api.get("/accounts")
    def accounts() -> list[Account]:
        return store.accounts()

    @api.post("/accounts", status_code=201)
    def create_account(body: NewAccount) -> Account:
        return store.create_account(body)

    @api.put("/accounts/{identifier}/persona")
    def bind(identifier: str, body: Binding) -> Account:
        return store.bind(identifier, body)

    @api.post("/accounts/{identifier}/login")
    async def login(identifier: str):
        return await creators.login(store.account(identifier))

    @api.get("/accounts/{identifier}/status")
    async def status(identifier: str):
        return await creators.status(store.account(identifier))

    @api.post("/accounts/{identifier}/logout")
    async def logout(identifier: str):
        return await creators.logout(store.account(identifier))

    return api

