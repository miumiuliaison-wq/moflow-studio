"""Tests for MemoryStore V2 anti-duplication & DSH bridge REST endpoints."""
from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.atelier_api import install
from backend.core import Store, now
from backend.memory_store import MemoryStore, extract_bv, prompt_fingerprint


def test_memory_v2_dedup_unused_and_traffic_notes(tmp_path: Path):
    mem = MemoryStore(tmp_path / "memory")
    dances = tmp_path / "dances"
    (dances / "batch_a").mkdir(parents=True)
    d1 = dances / "batch_a" / "01_BV1AAA111AAA_dance1.mp4"
    d2 = dances / "batch_a" / "02_BV1BBB222BBB_dance2.mp4"
    d1.write_bytes(b"mp4-a")
    d2.write_bytes(b"mp4-b")

    assert extract_bv(d1.name) == "BV1AAA111AAA"
    assert len(prompt_fingerprint("  Hello   World ")) == 16

    # Record first generation
    rec = mem.record_publish({
        "account_id": "account2_dance",
        "route": "dance",
        "topic": "测试热舞",
        "outfit_tag": "black_tights",
        "scene_tag": "minimal_indoor",
        "reference_video": str(d1),
        "prompt": "一位22岁中国女生，黑色针织上衣",
        "output_path": str(tmp_path / "out1.mp4"),
        "charged_points": 88.5,
    })
    assert rec["ref_video_bv"] == "BV1AAA111AAA"

    # Hard block on duplicate BV for same account
    chk_same = mem.check_duplicate(account_id="account2_dance", ref_video=str(d1))
    assert chk_same["blocked"] is True
    assert any(c["code"] == "dance_bv_already_used" for c in chk_same["conflicts"])

    # Hard block on identical prompt for same account
    chk_prompt = mem.check_duplicate(account_id="account2_dance", prompt="  一位22岁中国女生，黑色针织上衣 ")
    assert chk_prompt["blocked"] is True
    assert any(c["code"] == "prompt_already_used" for c in chk_prompt["conflicts"])

    # Allowed on different dance + different prompt
    chk_ok = mem.check_duplicate(account_id="account2_dance", ref_video=str(d2), outfit_tag="white_tights", prompt="全新提示词")
    assert chk_ok["allowed"] is True

    # Unused dances filter excludes BV1AAA111AAA and returns BV1BBB222BBB
    unused = mem.list_unused_dances(account_id="account2_dance", dances_root=dances)
    assert unused["unused_count"] == 1
    assert unused["items"][0]["bv"] == "BV1BBB222BBB"

    # Traffic note update by output_path
    updated = mem.update_traffic_note(str(tmp_path / "out1.mp4"), "播放 1.2w，完播率高", "douyin")
    assert updated is not None
    assert "douyin" in updated["published_platforms"]
    assert "1.2w" in updated["traffic_notes"]


def test_memory_backfill_idempotent(tmp_path: Path):
    mem = MemoryStore(tmp_path / "memory")
    out_dir = tmp_path / "outputs" / "ai_account2_spicy_batch4_10"
    item_dir = out_dir / "31_demo"
    item_dir.mkdir(parents=True)
    mp4 = item_dir / "final_dance.mp4"
    mp4.write_bytes(b"video-bytes")
    (out_dir / "batch_summary.json").write_text(
        json.dumps({
            "items": [{
                "id": 31,
                "slug": "31_demo",
                "style": "测试造型",
                "video_path": str(mp4),
                "ref_video": "01_BV1CCC333CCC_test.mp4",
                "total_points": 77.2,
            }]
        }),
        encoding="utf-8",
    )

    first = mem.backfill_existing_outputs(tmp_path / "outputs")
    second = mem.backfill_existing_outputs(tmp_path / "outputs")
    assert first["added"] == 1
    assert second["added"] == 0
    summary = mem.summary()
    assert summary["total_records"] == 1
    assert summary["by_account"]["account2_dance"] == 1
    assert summary["unique_used_bvs"] == 1


def test_dsh_control_token_and_bridge_endpoints(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("MOFLOW_CONTROL_TOKEN", "test-dsh-token")
    db = Store(tmp_path / "studio.sqlite3")
    vault = SimpleNamespace(get=lambda k: "", set=lambda k, v: None)
    engine = SimpleNamespace(
        db=db,
        chat=SimpleNamespace(plugins=SimpleNamespace(install=lambda m: m)),
        libreget=SimpleNamespace(search=lambda *a, **k: []),
        download=lambda *a, **k: [],
        production=SimpleNamespace(rh=SimpleNamespace(check=lambda: {"remainPoint": 1234.5})),
    )

    async def fake_check():
        return {"remainPoint": 1234.5}

    engine.production.rh.check = fake_check

    app = FastAPI()
    install(app, engine, vault, "cookie-secret", root=tmp_path)

    with TestClient(app) as client:
        # Without cookie or control token -> 401
        r_deny = client.post("/api/v1/atelier/memory/check-dedup", json={"account_id": "account2_dance"})
        assert r_deny.status_code == 401

        # With valid X-Moflow-Control token -> 200
        hdr = {"x-moflow-control": "test-dsh-token"}
        r_ok = client.post("/api/v1/atelier/memory/check-dedup", json={"account_id": "account2_dance"}, headers=hdr)
        assert r_ok.status_code == 200 and r_ok.json()["allowed"] is True

        # Balance picks remainPoint first
        r_bal = client.get("/api/v1/atelier/runninghub-balance")
        assert r_bal.status_code == 200 and r_bal.json()["balance"] == 1234.5

        # Memory summary & jobs endpoints respond cleanly
        assert client.get("/api/v1/atelier/memory/summary").status_code == 200
        assert client.get("/api/v1/atelier/pipelines/jobs").status_code == 200
        assert client.get("/api/v1/atelier/outputs/recent").status_code == 200
