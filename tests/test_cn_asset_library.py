"""Zero-network unit tests for domestic Chinese Scene/Character/Outfit asset library."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import numpy as np
from PIL import Image

from backend.cn_asset_library import (
    audit_cn_outfit_image,
    audit_cn_scene_image,
    build_review_grid,
    compute_image_dhash,
    fetch_huaban_hd,
    is_clean_title,
    is_clean_url,
    is_dhash_duplicate,
)


def _make_textured_jpg(path: Path, size: tuple[int, int] = (800, 1200), seed: int = 1) -> Path:
    rng = np.random.default_rng(seed)
    arr = rng.integers(40, 220, size=(size[1], size[0], 3), dtype=np.uint8)
    Image.fromarray(arr).save(path, format="JPEG", quality=92)
    return path


def test_watermark_url_and_title_blocklists():
    assert is_clean_url("https://gd-hbimg.huaban.com/abc12345") is True
    assert is_clean_url("https://img.alicdn.com/i1/demo.jpg") is True
    assert is_clean_url("https://pic.nximg.cn/file/20220316/12345.jpg") is False  # Nipic watermark
    assert is_clean_url("https://pic.ntimg.cn/file/20241123/67890.jpg") is False  # Nipic watermark
    assert is_clean_url("https://img.58pic.com/demo.jpg") is False
    assert is_clean_url("https://cdn.vcg.com/photo_watermark.jpg") is False
    assert is_clean_title("中国现代客厅实景空景") is True
    assert is_clean_title("高清带水印千图网户型图") is False


def test_huaban_hd_prefilter_drops_low_res_and_watermarks():
    fake_resp = SimpleNamespace(
        status_code=200,
        json=lambda: {
            "pins": [
                {"file": {"key": "lowres", "width": 400, "height": 500}, "raw_text": "低清客厅"},
                {"file": {"key": "banner", "width": 400, "height": 2000}, "raw_text": "长图"},
                {"file": {"key": "hd_ok", "width": 1152, "height": 2048}, "raw_text": "中国现代客厅实景"},
                {"file": {"key": "bad_title", "width": 1200, "height": 1600}, "raw_text": "矢量海报广告"},
            ]
        },
    )
    fake_session = SimpleNamespace(get=lambda *a, **k: fake_resp)
    cands = fetch_huaban_hd(fake_session, "客厅实景", category="scenes", sub_tag="living_room", min_short_edge=720, pages=1)
    assert len(cands) == 1
    assert cands[0].url == "https://gd-hbimg.huaban.com/hd_ok"
    assert cands[0].width == 1152 and cands[0].height == 2048


def test_scene_outfit_audit_dhash_and_review_grid(tmp_path):
    p1 = _make_textured_jpg(tmp_path / "scene1.jpg", size=(900, 1200), seed=7)
    p2 = _make_textured_jpg(tmp_path / "scene2.jpg", size=(900, 1200), seed=7)  # identical
    p_low = _make_textured_jpg(tmp_path / "low.jpg", size=(300, 400), seed=9)

    r_ok = audit_cn_scene_image(p1, min_short_edge=720, require_empty=True)
    assert r_ok["passed"] is True
    assert r_ok["faces"] == 0

    r_low = audit_cn_scene_image(p_low, min_short_edge=720)
    assert r_low["passed"] is False

    h1 = compute_image_dhash(p1)
    h2 = compute_image_dhash(p2)
    assert is_dhash_duplicate(h2, [h1]) is True

    r_outfit = audit_cn_outfit_image(p1, min_short_edge=600, is_flatlay=True)
    assert r_outfit["passed"] is True

    grid = build_review_grid(
        [{"path": str(p1), "width": 900, "height": 1200, "sub_tag": "living_room"}],
        tmp_path / "review_grid.jpg",
    )
    assert grid is not None and grid.is_file()
