"""Tests for Moflow Asset Explorer store, prompt parser, and FastAPI endpoints."""
from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from backend.explorer_api import parse_crawl_prompt, router as explorer_router
from backend.explorer_store import ExplorerStore


def _make_sample_workspace(tmp_path: Path) -> Path:
    lib_scenes = tmp_path / "data" / "library" / "scenes" / "empty_bg"
    out_batch = tmp_path / "data" / "outputs" / "demo_batch"
    lib_scenes.mkdir(parents=True)
    out_batch.mkdir(parents=True)

    Image.new("RGB", (600, 800), (120, 140, 180)).save(lib_scenes / "room_01.png")
    Image.new("RGB", (720, 1280), (200, 160, 140)).save(out_batch / "synth_01.jpg")
    return tmp_path


def test_parse_crawl_prompt_chinese_and_urls():
    p1 = parse_crawl_prompt("去拼多多和淘宝爬 20 张辣妹连衣裙全身和7分模特图")
    assert set(p1["platforms"]) == {"pdd", "taobao"}
    assert p1["limit"] == 20
    assert p1["media"] == "image"
    assert set(p1["framing"]) == {"full_body", "three_quarter"}
    assert p1["model_only"] is True
    assert "连衣裙" in p1["query"]

    p2 = parse_crawl_prompt("帮我爬 https://booth.pm/en/items/5401234 只要全身")
    assert p2["urls"] == ["https://booth.pm/en/items/5401234"]
    assert p2["framing"] == ["full_body"]

    p3 = parse_crawl_prompt("去小红书搜 12 条客厅穿搭视频")
    assert p3["platforms"] == ["xhs"]
    assert p3["media"] == "video"
    assert p3["limit"] == 12


def test_explorer_store_and_api_end_to_end(tmp_path: Path):
    ws = _make_sample_workspace(tmp_path)
    store = ExplorerStore(ws)
    stats = store.scan_workspace()
    assert stats["total"] == 2
    assert stats["added"] == 2

    tree = store.get_tree()
    assert tree["total"] == 2
    assert tree["sources"]["crawled"] == 1
    assert tree["sources"]["generated"] == 1

    app = FastAPI()
    app.include_router(explorer_router(ws))
    client = TestClient(app)

    r_tree = client.get("/api/v1/explorer/tree")
    assert r_tree.status_code == 200
    assert r_tree.json()["total"] == 2

    r_items = client.get("/api/v1/explorer/items?source=crawled")
    assert r_items.status_code == 200
    items = r_items.json()["items"]
    assert len(items) == 1
    aid = items[0]["id"]

    # Thumbnail & media serving
    assert client.get(f"/api/v1/explorer/thumb/{aid}").status_code == 200
    assert client.get(f"/api/v1/explorer/media/{aid}").status_code == 200

    # Batch star & tag
    assert client.post("/api/v1/explorer/batch", json={"action": "star", "asset_ids": [aid]}).json()["count"] == 1
    assert client.post("/api/v1/explorer/batch", json={"action": "tag", "asset_ids": [aid], "tags": ["客厅", "空镜"]}).json()["count"] == 1

    r_starred = client.get("/api/v1/explorer/items?starred=true").json()
    assert r_starred["total"] == 1
    assert "客厅" in r_starred["items"][0]["tags"]

    # Login status & prompt parse endpoints
    r_login = client.get("/api/v1/explorer/login/status")
    assert r_login.status_code == 200
    assert any(p["id"] == "pdd" for p in r_login.json()["platforms"])

    r_parse = client.post("/api/v1/explorer/crawl/parse-prompt", json={"prompt": "淘宝 10 张半身模特图"})
    assert r_parse.status_code == 200
    assert r_parse.json()["platforms"] == ["taobao"]
    assert r_parse.json()["framing"] == ["half_body"]


def test_explorer_today_folder_and_ranked_manifest(tmp_path):
    import json

    library = tmp_path / "data" / "library" / "crawled" / "commute"
    library.mkdir(parents=True)
    score = {"wide": 30, "tall": 130}
    images = {"wide": (960, 520), "tall": (440, 670)}
    for name, dims in images.items():
        Image.new("RGB", dims, "navy").save(library / (name + ".jpg"))
    manifest = library / "manifest.json"
    manifest.write_text(json.dumps({"items": [
        {"path": f"{name}.jpg", "viral_score": value} for name, value in score.items()
    ]}), encoding="utf-8")
    store = ExplorerStore(tmp_path)
    try:
        assert store.scan_workspace()["total"] == 2
        hot = store.query_items(category="crawled", subfolder="commute", today=True, compact=True, sort="viral_desc")
        assert [item["filename"] for item in hot["items"]] == ["tall.jpg", "wide.jpg"]
        pixels = store.query_items(sort="resolution_desc")
        assert pixels["items"][0]["filename"] == "wide.jpg"
        assert store.get_tree()["today"] == 2
        manifest.write_text(json.dumps({"items": [{"path": "wide.jpg", "viral_score": 199}]}), encoding="utf-8")
        store.scan_workspace()
        assert store.query_items(sort="viral_desc")["items"][0]["filename"] == "wide.jpg"
    finally:
        store.close()


def _organizer_client(workspace: Path) -> TestClient:
    app = FastAPI()
    app.include_router(explorer_router(workspace))
    return TestClient(app, base_url="http://testserver/api/v1/explorer/")


def test_folders_move_files_and_undo_across_router_restart(tmp_path, monkeypatch):
    _make_sample_workspace(tmp_path)
    library = tmp_path / "data" / "library"
    original = library / "scenes" / "empty_bg" / "room_01.png"
    second = library / "scenes" / "room_02.png"
    Image.new("RGB", (360, 240), "green").save(second)
    client = _organizer_client(tmp_path)
    ids = client.get("items", params={"folder": "scenes", "ids_only": "true"}).json()["ids"]
    assert len(ids) == 2

    def fail_scan(self):
        raise AssertionError("incremental edits must not rescan the library")

    monkeypatch.setattr(ExplorerStore, "scan_workspace", fail_scan)
    assert client.post("folders", json={"path": "待整理"}).status_code == 201
    assert client.post("folders", json={"path": "待整理/空目录"}).status_code == 201
    assert client.request("DELETE", "folders", json={"path": "待整理/空目录"}).status_code == 200
    assert client.patch("folders", json={"path": "待整理", "destination": "精选"}).status_code == 200
    assert not (library / "待整理").exists()
    assert client.post("batch", json={"action": "star", "asset_ids": ids}).json()["count"] == 2
    assert client.post("batch", json={"action": "tag", "asset_ids": ids, "tags": ["选片"]}).json()["count"] == 2
    original_content = original.read_bytes(), second.read_bytes()

    moved = client.post("move", json={"folder": "精选", "asset_ids": ids + ids})
    assert moved.status_code == 200
    data = moved.json()
    assert data["count"] == 2
    assert {item["id"] for item in data["assets"]} == set(ids)
    assert not original.exists() and not second.exists()
    assert [(library / "精选" / src.name).read_bytes() for src in (original, second)] == list(original_content)
    assert client.get("items", params={"folder": "精选", "tag": "选片", "starred": "true"}).json()["total"] == 2
    assert client.request("DELETE", "folders", json={"path": "精选"}).status_code == 409

    client = _organizer_client(tmp_path)
    undo = client.post("undo", json={"undo_token": data["undo_token"]})
    assert undo.status_code == 200
    assert {item["id"] for item in undo.json()["assets"]} == set(ids)
    assert (original.read_bytes(), second.read_bytes()) == original_content
    assert client.get("items", params={"folder": "精选"}).json()["total"] == 0
    assert client.post("undo", json={"undo_token": data["undo_token"]}).status_code == 404

    renamed = client.patch("folders", json={"path": "scenes", "destination": "精选/背景"})
    assert renamed.status_code == 200
    assert renamed.json()["count"] == 2
    assert (library / "精选" / "背景" / "empty_bg" / original.name).is_file()
    counts = {folder["path"]: folder["count"] for folder in client.get("folders").json()["folders"]}
    assert counts["精选"] == counts["精选/背景"] == 2
    assert client.patch("folders", json={"path": "精选", "destination": "精选/背景/自身"}).status_code == 400
    assert client.post("undo", json={"undo_token": renamed.json()["undo_token"]}).status_code == 200
    assert original.is_file() and second.is_file()


def test_trash_bytes_and_restore_collision(tmp_path):
    _make_sample_workspace(tmp_path)
    client = _organizer_client(tmp_path)
    asset = client.get("items", params={"folder": "scenes"}).json()["items"][0]
    original = tmp_path / "data" / asset["rel_path"]
    payload = original.read_bytes()
    aid = asset["id"]
    trashed = client.post("trash", json={"asset_ids": [aid]})
    assert trashed.status_code == 200
    token = trashed.json()["undo_token"]
    assert trashed.json()["removed_ids"] == [aid]
    assert not original.exists()
    copy = tmp_path / "data" / ".trash" / token / aid / original.name
    assert copy.read_bytes() == payload
    assert client.post("rescan").json()["total"] == 1
    assert client.get(f"media/{aid}").status_code == 404

    Image.new("RGB", (240, 360), "gold").save(original)
    replacement = original.read_bytes()
    assert client.post("undo", json={"undo_token": token}).status_code == 409
    assert original.read_bytes() == replacement and copy.read_bytes() == payload
    original.rename(original.with_name("replacement.png"))
    assert client.post("undo", json={"undo_token": token}).status_code == 200
    assert original.read_bytes() == payload and not copy.exists()
    assert client.get(f"media/{aid}", params={"download": "true"}).headers["content-disposition"].startswith("attachment")


def test_import_nested_media_builds_webp_and_rejects_unsafe_paths(tmp_path):
    _make_sample_workspace(tmp_path)
    client = _organizer_client(tmp_path)
    data = tmp_path / "data"
    original = data / "library" / "scenes" / "empty_bg" / "room_01.png"
    payload = original.read_bytes()

    for candidate in ("../outside", "scenes/../outside", "scenes\\..\\outside", "/absolute", "C:\\absolute", "scenes/NUL.png"):
        assert client.post("folders", json={"path": candidate}).status_code == 400
    asset = client.get("items", params={"folder": "scenes"}).json()["items"][0]
    assert client.post("move", json={"folder": "../", "asset_ids": [asset["id"]]}).status_code == 400
    assert client.post("rename", json={"name": "../name.png", "asset_id": asset["id"]}).status_code == 400
    assert client.post("import", files=[("files", ("image.png", payload, "image/png"))],
                       data={"folder": "scenes", "paths": '["../image.png"]'}).status_code == 400

    upload = client.post("import", files=[
        ("files", ("image.png", payload, "image/png")),
        ("files", ("bad.png", b"invalid file", "image/png")),
    ], data={"folder": "scenes", "paths": '["外部目录/子目录/image.png", "bad.png"]'})
    assert upload.status_code == 200
    result = upload.json()
    assert result["count"] == 1 and result["skipped"] == ["bad.png"]
    assert (data / "library" / "scenes" / "外部目录" / "子目录" / "image.png").read_bytes() == payload
    assert original.read_bytes() == payload
    thumb = client.get(f'thumb/{result["assets"][0]["id"]}')
    assert thumb.status_code == 200 and thumb.headers["content-type"] == "image/webp"
    assert thumb.content[:4] == b"RIFF" and thumb.content[8:12] == b"WEBP"


def test_organizer_rejects_directory_redirects(tmp_path):
    import os
    import subprocess

    _make_sample_workspace(tmp_path)
    client = _organizer_client(tmp_path)
    aid = client.get("items", params={"folder": "scenes"}).json()["items"][0]["id"]
    outside = tmp_path / "outside"
    outside.mkdir()
    redirect = tmp_path / "data" / "library" / "redirect"
    if os.name == "nt":
        subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(redirect), str(outside)],
                       check=True, capture_output=True)
    else:
        redirect.symlink_to(outside, target_is_directory=True)
    assert client.post("move", json={"folder": "redirect", "asset_ids": [aid]}).status_code == 400
    assert client.post("folders", json={"path": "redirect/child"}).status_code == 400
    assert client.get("items", params={"folder": "redirect"}).status_code == 400
    assert not any(outside.iterdir())
