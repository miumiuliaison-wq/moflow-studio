"""Unit tests for the domestic + international outfit crawler & local CPU QC plugin."""
from __future__ import annotations

from pathlib import Path
import numpy as np
import pytest

from backend.outfit_connectors import _detect_platform, _is_garment_title, LocalDropConnector
from backend.outfit_qc import audit_outfit_image, classify_outfit_metadata, compute_dhash, imwrite_unicode, make_headless_crop
from backend import mcp_api


def test_platform_and_title_filters():
    assert _detect_platform("https://img.alicdn.com/imgextra/i1/123/test.jpg") == "taobao"
    assert _detect_platform("https://cbu01.alicdn.com/img/ibank/abc.jpg") == "1688"
    assert _detect_platform("https://img10.360buyimg.com/n1/test.jpg") == "jd"
    assert _detect_platform("https://gd-hbimg.huaban.com/xyz") == "huaban"
    assert _is_garment_title("女大学生甜妹白色毛衣连衣裙") is True
    assert _is_garment_title("男士商务西装外套") is False
    assert _is_garment_title("Women leather boots") is False


def test_style_metadata_classifier():
    m1 = classify_outfit_metadata("女大学生可爱白色软糯冬季毛衣穿搭")
    assert m1["primary_style"] == "cute"
    assert m1["season"] == "winter"

    m2 = classify_outfit_metadata("[Oh Polly] Bodycon Lace Mini Dress", style_hint="sexy")
    assert m2["primary_style"] == "sexy"


def test_qc_rejects_landscape_and_low_res(tmp_path: Path):
    low = np.full((300, 500, 3), 200, dtype=np.uint8)
    p = tmp_path / "bad_landscape.jpg"
    assert imwrite_unicode(p, low)
    rep = audit_outfit_image(p)
    assert rep["passed"] is False
    assert any("分辨率" in r or "竖屏" in r for r in rep["reasons"])
    assert len(compute_dhash(low)) == 16


def test_qc_and_headless_crop_on_real_fullbody_anchor(tmp_path: Path):
    anchor = Path(r"d:\末流\data\character_anchor_v2.png")
    if not anchor.exists():
        pytest.skip("character_anchor_v2.png not present")
    rep = audit_outfit_image(anchor, title="女大学生甜妹冬季穿搭")
    assert rep["passed"] is True, rep["reasons"]
    assert rep["full_body"] is True
    assert rep["neck_y_ratio"] is not None
    headless = tmp_path / "headless.jpg"
    assert make_headless_crop(anchor, headless, rep["neck_y_ratio"]) is True
    assert headless.exists() and headless.stat().st_size > 10_000


def test_local_drop_and_mcp_registration(tmp_path: Path):
    img = np.full((800, 500, 3), 120, dtype=np.uint8)
    imwrite_unicode(tmp_path / "sample.jpg", img)
    items = LocalDropConnector().fetch(tmp_path, style="cute")
    assert len(items) == 1
    names = {c["name"] for c in mcp_api.contracts}
    assert "moflow_outfit_crawl" in names
    assert "moflow_outfit_qc" in names
