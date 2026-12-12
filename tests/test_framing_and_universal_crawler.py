"""Tests for programmatic framing classifier & universal multi-platform crawler."""
from __future__ import annotations

from dataclasses import dataclass

from backend.booth_crawler import extract_booth_item_id, is_booth_url, parse_booth_item_json
from backend.ecom_crawler import (
    detect_ecom_platform,
    is_login_or_verify_url,
    normalize_ecom_platform,
    upgrade_ecom_image_url,
)
from backend.framing_classifier import classify_pose_landmarks, is_framing_compatible
from backend.universal_crawler import detect_platform
from backend.xhs_crawler import extract_xhs_note_id, extract_xhs_user_id, is_xhs_url, parse_note_dict


@dataclass
class _LM:
    x: float = 0.5
    y: float = 1.5
    visibility: float = 0.0


def _make_pose(**overrides: tuple[float, float, float]) -> list[_LM]:
    lms = [_LM() for _ in range(33)]
    for idx_str, (x, y, v) in overrides.items():
        lms[int(idx_str)] = _LM(x=x, y=y, visibility=v)
    return lms


def test_framing_full_body():
    pose = _make_pose(
        **{
            "0": (0.5, 0.14, 0.95),
            "11": (0.42, 0.26, 0.95),
            "12": (0.58, 0.26, 0.95),
            "23": (0.45, 0.52, 0.92),
            "24": (0.55, 0.52, 0.92),
            "25": (0.45, 0.72, 0.90),
            "26": (0.55, 0.72, 0.90),
            "27": (0.45, 0.90, 0.88),
            "28": (0.55, 0.90, 0.88),
            "31": (0.44, 0.94, 0.85),
        }
    )
    res = classify_pose_landmarks([pose])
    assert res.label == "full_body"
    assert res.subtag == "full_feet"
    assert res.person_count == 1


def test_framing_three_quarter_calf_upper():
    pose = _make_pose(
        **{
            "0": (0.5, 0.14, 0.95),
            "11": (0.40, 0.28, 0.95),
            "12": (0.60, 0.28, 0.95),
            "23": (0.44, 0.58, 0.92),
            "24": (0.56, 0.58, 0.92),
            "25": (0.44, 0.82, 0.88),
            "26": (0.56, 0.82, 0.88),
            # ankles cropped out below bottom edge
            "27": (0.44, 1.08, 0.20),
            "28": (0.56, 1.08, 0.20),
        }
    )
    res = classify_pose_landmarks([pose])
    assert res.label == "three_quarter"
    assert res.subtag == "calf_upper"


def test_framing_three_quarter_thigh_up():
    pose = _make_pose(
        **{
            "0": (0.5, 0.16, 0.95),
            "11": (0.38, 0.34, 0.95),
            "12": (0.62, 0.34, 0.95),
            "23": (0.42, 0.72, 0.90),
            "24": (0.58, 0.72, 0.90),
            # knees out of frame
            "25": (0.42, 1.06, 0.15),
        }
    )
    res = classify_pose_landmarks([pose])
    assert res.label == "three_quarter"
    assert res.subtag == "thigh_up"


def test_framing_half_body_pelvis_up():
    pose = _make_pose(
        **{
            "0": (0.5, 0.22, 0.95),
            "11": (0.36, 0.48, 0.95),
            "12": (0.64, 0.48, 0.95),
            "23": (0.40, 0.93, 0.75),
            "24": (0.60, 0.93, 0.75),
        }
    )
    res = classify_pose_landmarks([pose])
    assert res.label == "half_body"
    assert res.subtag == "pelvis_up"


def test_framing_close_up_and_multi_person():
    headshot = _make_pose(**{"0": (0.5, 0.45, 0.95), "7": (0.35, 0.45, 0.85), "8": (0.65, 0.45, 0.85)})
    assert classify_pose_landmarks([headshot]).label == "close_up"

    p1 = _make_pose(
        **{
            "0": (0.3, 0.2, 0.9),
            "11": (0.2, 0.35, 0.9),
            "12": (0.4, 0.35, 0.9),
            "23": (0.25, 0.7, 0.9),
            "24": (0.35, 0.7, 0.9),
        }
    )
    p2 = _make_pose(
        **{
            "0": (0.7, 0.22, 0.9),
            "11": (0.6, 0.37, 0.9),
            "12": (0.8, 0.37, 0.9),
            "23": (0.65, 0.72, 0.9),
            "24": (0.75, 0.72, 0.9),
        }
    )
    multi = classify_pose_landmarks([p1, p2])
    assert multi.label == "multi_person"
    assert multi.person_count == 2


def test_framing_compatibility():
    ok, _ = is_framing_compatible("three_quarter", "three_quarter")
    assert ok is True
    bad, _ = is_framing_compatible("half_body", "full_body")
    assert bad is False


def test_platform_detection():
    assert detect_platform("https://booth.pm/zh-cn/items/5401234") == "booth"
    assert detect_platform("https://myshop.booth.pm/items/12345") == "booth"
    assert detect_platform("https://www.xiaohongshu.com/explore/65a1b2c3d4e5f60718293a4b") == "xhs"
    assert detect_platform("https://xhslink.com/a/abc123") == "xhs"
    assert detect_platform("https://x.com/user/status/1234567890") == "x"
    assert detect_platform("https://www.bilibili.com/video/BV1LisJ62E5G") == "bilibili"
    assert detect_platform("https://www.pixiv.net/artworks/123456") == "pixiv"
    assert detect_platform("https://danbooru.donmai.us/posts/999") == "danbooru"
    assert detect_platform("https://example-niche-site.org/gallery/1") == "generic"


def test_booth_and_xhs_parsers():
    assert is_booth_url("https://booth.pm/en/items/555111")
    assert extract_booth_item_id("https://shop1.booth.pm/items/555111") == "555111"
    b = parse_booth_item_json(
        {
            "id": 555111,
            "name": "Test Outfit",
            "shop": {"name": "StudioA", "url": "https://studioa.booth.pm/"},
            "category": {"name": "3D Clothing"},
            "price": "1000 JPY",
            "tags": [{"name": "VRChat"}],
            "images": [{"original": "https://booth.pximg.net/test1.png"}],
        }
    )
    assert b is not None and b.item_id == "555111" and len(b.image_urls) == 1

    assert is_xhs_url("https://www.xiaohongshu.com/explore/65a1b2c3d4e5f60718293a4b")
    assert extract_xhs_note_id("https://www.xiaohongshu.com/explore/65a1b2c3d4e5f60718293a4b") == "65a1b2c3d4e5f60718293a4b"
    assert extract_xhs_user_id("https://www.xiaohongshu.com/user/profile/65a1b2c3d4e5f60718293a4b") == "65a1b2c3d4e5f60718293a4b"
    x = parse_note_dict(
        {
            "noteId": "65a1b2c3d4e5f60718293a4b",
            "title": "日常穿搭",
            "user": {"nickname": "小美", "userId": "u1"},
            "interactInfo": {"likedCount": "1.2万", "collectedCount": "3500", "commentCount": "120", "shareCount": "450"},
            "imageList": [{"urlDefault": "http://sns-webpic-qc.xhscdn.com/abc.jpg"}],
        }
    )
    assert x is not None and x.likes == 12000 and x.image_urls[0].startswith("https://")


def test_ecom_detection_url_upgrade_and_login_gate():
    assert detect_platform("https://item.taobao.com/item.htm?id=123456") == "taobao"
    assert detect_platform("https://detail.tmall.com/item.htm?id=654321") == "taobao"
    assert detect_platform("https://mobile.yangkeduo.com/goods.html?goods_id=999") == "pdd"
    assert detect_platform("https://item.jd.com/10001234.html") == "jd"
    assert detect_platform("https://detail.1688.com/offer/77777.html") == "1688"
    assert detect_platform("https://www.douyin.com/mall/search/连衣裙") == "douyin_mall"
    assert detect_platform("https://haohuo.jinritemai.com/views/product/item2?id=123") == "douyin_mall"
    assert normalize_ecom_platform("抖音商城") == "douyin_mall"
    assert normalize_ecom_platform("拼多多") == "pdd"
    assert normalize_ecom_platform("天猫") == "taobao"
    assert detect_ecom_platform("https://s.taobao.com/search?q=连衣裙") == "taobao"

    # High-res CDN upgrade
    assert (
        upgrade_ecom_image_url("//img.alicdn.com/imgextra/i1/123/O1CN01abc.jpg_360x360q90.jpg_.webp", "taobao")
        == "https://img.alicdn.com/imgextra/i1/123/O1CN01abc.jpg"
    )
    assert (
        upgrade_ecom_image_url("https://img.pddpic.com/mms-material-img/2025/abc.jpeg?imageMogr2/thumbnail/400x", "pdd")
        == "https://img.pddpic.com/mms-material-img/2025/abc.jpeg"
    )
    assert (
        upgrade_ecom_image_url("https://img14.360buyimg.com/n1/s350x350_jfs/t1/abc.jpg.avif", "jd")
        == "https://img14.360buyimg.com/n0/jfs/t1/abc.jpg"
    )

    # Login / verification gate detection
    assert is_login_or_verify_url("https://login.taobao.com/member/login.jhtml") is True
    assert is_login_or_verify_url("https://mobile.yangkeduo.com/login.html") is True
    assert is_login_or_verify_url("https://s.taobao.com/search?q=连衣裙", "淘宝搜索") is False

