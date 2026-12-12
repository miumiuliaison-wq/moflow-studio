from __future__ import annotations
import json, subprocess, sys
from pathlib import Path
from PIL import Image
from backend.asset_catalog import AssetCatalog
from backend.local_vision_qc import audit_dance_video
from backend.memory_store import MemoryStore
from backend.workflow_runner import WorkflowRunner, APPS


def test_memory_store_cadence_and_dedup(tmp_path):
    mem = MemoryStore(tmp_path / "memory")
    p1 = mem.recommend_next_plan(remaining_points=5000)
    assert p1["recommended_route"] in {"dance", "daily_i2v", "photo_set"}

    mem.record_publish({"route": "dance", "outfit_tag": "jk", "scene_tag": "dorm", "charged_points": 284.28})
    p2 = mem.recommend_next_plan(remaining_points=5000)
    assert "jk" in p2["avoid_outfit_tags"]
    assert "dorm" in p2["avoid_scene_tags"]
    assert p2["total_points_spent"] == 284.28

    # Low balance automatically avoids expensive dance route
    p_low = mem.recommend_next_plan(remaining_points=100)
    assert p_low["recommended_route"] in {"photo_set", "daily_i2v"}


def test_asset_catalog_register_and_pick(tmp_path):
    cat = AssetCatalog(tmp_path / "library")
    jk_img = tmp_path / "jk_skirt.png"
    heisi_img = tmp_path / "heisi_knit.png"
    Image.new("RGB", (64, 64)).save(jk_img)
    Image.new("RGB", (64, 64)).save(heisi_img)

    cat.register(jk_img, category="outfits", tag="jk", title="经典藏蓝JK")
    cat.register(heisi_img, category="outfits", tag="heisi", title="针织黑丝")

    picked = cat.pick("outfits", preferred_tags=["jk", "heisi"], avoid_tags=["jk"])
    assert picked is not None
    assert picked["tag"] == "heisi"


def test_workflow_runner_payload_builders():
    assert APPS["daily_i2v"] == "2086109153915162626"
    assert APPS["video_edit_h3"] == "2085254849725251585"
    assert APPS["scene_single"] == "1938430896678572034"
    assert APPS["scene_dual"] == "1938438216678834178"
    assert APPS["dance"] == "2076539122554019842"

    i2v = WorkflowRunner.build_daily_i2v_nodes("https://img", "image0: 整理头发微笑", seconds=8)
    assert any(n["nodeId"] == "121" and n["fieldValue"] == "https://img" for n in i2v)
    assert any(n["nodeId"] == "196" and n["fieldValue"] == "image0: 整理头发微笑" for n in i2v)
    assert any(n["nodeId"] == "199" and n["fieldName"] == "strength_model" and n["fieldValue"] == "0" for n in i2v)

    edit = WorkflowRunner.build_h3_video_edit_nodes("https://vid", "https://img", "r34l1sm prompt", frames=216)
    assert any(n["nodeId"] == "68" and n["fieldName"] == "frame_load_cap" and n["fieldValue"] == "216" for n in edit)
    assert any(n["nodeId"] == "327" and n["fieldName"] == "strength_model" and n["fieldValue"] == "1" for n in edit)

    dance = WorkflowRunner.build_dance_nodes("https://img", "https://vid", seconds=10, bounce=0.35)
    assert any(n["nodeId"] == "1063" and n["fieldValue"] == "301" for n in dance)


def test_local_vision_qc_on_real_samples():
    good = Path(__file__).resolve().parent.parent / "data" / "ref_gesture_dance.mp4"
    bad = Path(__file__).resolve().parent.parent / "data" / "ref_dance_720.mp4"
    if good.is_file():
        r_good = audit_dance_video(good)
        assert r_good["passed"] is True
        assert r_good["first_frame_face"] is True
        assert r_good["cost_points"] == 0
    if bad.is_file():
        r_bad = audit_dance_video(bad)
        assert r_bad["passed"] is False


def test_moflow_cli_recommend_smoke():
    root = Path(__file__).resolve().parent.parent
    proc = subprocess.run(
        [sys.executable, str(root / "scripts" / "moflow_cli.py"), "recommend"],
        capture_output=True, text=True, encoding="utf-8", check=True,
    )
    data = json.loads(proc.stdout)
    assert "recommended_route" in data
    assert "persona" in data
