from __future__ import annotations
import json
from pathlib import Path
from PIL import Image
import pytest
from backend.core import Store, Settings, SecretVault
from backend.engine import Engine
from backend.libreget_adapter import is_douyin_input, is_external_url, LibreGetAdapter
from backend.production_config import ProductionSettings, Preferences, ProductionRequest, Binding
from backend.runninghub_api import FixedPrice
from backend.studio import DraftCreate


def test_url_classification():
    assert is_douyin_input("7123456789012345678")
    assert is_douyin_input("https://www.douyin.com/video/7123456789012345678")
    assert not is_external_url("https://www.douyin.com/video/7123456789012345678")
    assert is_external_url("https://www.bilibili.com/video/BV1xx411c7mD")
    assert is_external_url("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
    assert is_external_url("https://www.xiaohongshu.com/explore/123456")


def test_default_runninghub_apps_and_persona():
    cfg = ProductionSettings()
    assert cfg.image.app_id == "2065651452301078528"
    assert cfg.motion.app_id == "2076539122554019842"
    pref = Preferences()
    assert "女大学生" in pref.appearance
    assert "160cm" in pref.appearance
    assert "D罩杯" in pref.appearance


@pytest.mark.asyncio
async def test_libreget_external_download_and_dedup(tmp_path, monkeypatch):
    db = Store(tmp_path / "studio.sqlite3")
    db.set("settings", Settings(storage_root=str(tmp_path / "media"), reserve_gb=0.05).model_dump())
    eng = Engine(db)

    async def fake_download(url, output_dir, prefix="lg", cookies_file=None):
        output_dir.mkdir(parents=True, exist_ok=True)
        out = output_dir / f"{prefix}_demo.png"
        Image.new("RGB", (64, 64), color=(220, 180, 190)).save(out)
        return {
            "path": out,
            "media": {
                "id": "BV1demo",
                "title": "甜美穿搭参考",
                "author": "bili_up",
                "source": url,
                "platform": "BiliBili",
                "engine": "yt-dlp",
            },
        }

    monkeypatch.setattr(eng.libreget, "download", fake_download)
    j1 = db.job("download", {"input": "https://www.bilibili.com/video/BV1demo", "account": "default"})
    ids1 = await eng.download({"input": "https://www.bilibili.com/video/BV1demo", "account": "default"}, j1)
    assert len(ids1) == 1
    row = db.query("SELECT * FROM assets WHERE id=?", (ids1[0],))[0]
    assert row["kind"] == "image"
    assert row["source_id"].startswith("libreget:")
    assert Path(row["path"]).is_file()

    # Duplicate download returns existing asset ID
    j2 = db.job("download", {"input": "https://www.bilibili.com/video/BV1demo", "account": "default"})
    ids2 = await eng.download({"input": "https://www.bilibili.com/video/BV1demo", "account": "default"}, j2)
    assert ids2 == ids1


def test_studio_runninghub_only_with_character_anchor(tmp_path, monkeypatch):
    db = Store(tmp_path / "studio.sqlite3")
    db.set("settings", Settings(storage_root=str(tmp_path / "media"), reserve_gb=0.05).model_dump())
    db.execute("INSERT INTO accounts VALUES(?,?,?,?,?)", ("default", "主账号", "connected", "{}", "2026-11-25T00:00:00Z"))
    eng = Engine(db)

    # Only RunningHub API key configured (no DeepSeek!)
    monkeypatch.setattr(SecretVault, "get", lambda self, k: "rh-test-key" if k == "runninghub" else "")

    # Seed anchor character image & reference video assets
    char_path = tmp_path / "anchor.png"
    Image.new("RGB", (720, 1280)).save(char_path)
    vid_path = tmp_path / "dance.mp4"
    vid_path.write_bytes(b"fake-mp4")
    db.execute("INSERT INTO assets VALUES(?,?,?,?,?,?,?,?,?)", ("char1", "upload:c1", "image", str(char_path), "c1", 100, "2026-11-25T00:00:00Z", 0, "{}"))
    db.execute("INSERT INTO assets VALUES(?,?,?,?,?,?,?,?,?)", ("vid1", "upload:v1", "video", str(vid_path), "v1", 100, "2026-11-25T00:00:00Z", 0, "{}"))

    # Configure motion app schema & fixed price ONLY (character_asset skips image stage!)
    motion_schema = {
        "app_id": "2076539122554019842",
        "name": "HD Motion Transfer",
        "nodes": [
            {"key": "1:image", "nodeId": "1", "fieldName": "image", "label": "人物图", "type": "IMAGE", "default": "", "options": None, "min": None, "max": None},
            {"key": "2:video", "nodeId": "2", "fieldName": "video", "label": "参考视频", "type": "VIDEO", "default": "", "options": None, "min": None, "max": None},
        ],
        "hash": "hash-motion-1",
    }
    db.set("rh_schema:2076539122554019842", motion_schema)
    eng.production.rh.save_fixed_price(
        "2076539122554019842",
        FixedPrice(
            amount=10,
            unit="RH币",
            source="https://www.runninghub.ai/zh-cn/ai-detail/2076539122554019842",
            confirmed_fixed=True,
            schema_hash="hash-motion-1",
        ),
    )
    cfg = ProductionSettings(
        motion=Binding(
            app_id="2076539122554019842",
            fields={"character": "1:image", "video": "2:video"},
            schema_hash="hash-motion-1",
        )
    )
    db.set("production_settings", cfg.model_dump())

    draft = eng.studio.create(
        DraftCreate(
            request_id="req-rh-only-001",
            title="女大学生热舞测试",
            account="default",
            character_asset="char1",
            reference_asset="vid1",
            ds_budget=0,
            rh_budget=50,
            rh_unit="RH币",
            runninghub_only=True,
        )
    )
    assert draft["issues"] == []
    assert draft["ready"] is True
