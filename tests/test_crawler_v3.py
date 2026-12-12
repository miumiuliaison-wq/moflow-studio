"""Zero-cost unit tests for Crawler v3 (viral ranking, scene vision filter, Douyin/Kuaishou/Bilibili)."""
from __future__ import annotations

import json
import time
from pathlib import Path

import httpx
import respx
from PIL import Image

from backend.bili_crawler import extract_bvid, parse_bili_opus_items, parse_medialist_items
from backend.kuaishou_crawler import normalize_kuaishou_graphql
from backend.platform import normalize as normalize_douyin
from backend.scene_vision_filter import expand_scene_queries, verify_media_with_vlm
from backend.viral_ranker import (
    CopywritingCorpus,
    CrawledPost,
    rank_candidates,
    score_bilibili,
    score_douyin,
    score_kuaishou,
)


def test_viral_ranker_platform_weights_and_freshness():
    now_ts = time.time()
    recent_ts = int(now_ts - 2 * 86400)
    old_ts = int(now_ts - 400 * 86400)

    # Douyin: high share & collect beats raw likes on stale video
    sc_viral, r1 = score_douyin(
        {"digg_count": 3000, "collect_count": 900, "share_count": 600, "comment_count": 260},
        published_ts=recent_ts,
        now_ts=now_ts,
    )
    sc_stale, _ = score_douyin(
        {"digg_count": 5000, "collect_count": 40, "share_count": 10, "comment_count": 15},
        published_ts=old_ts,
        now_ts=now_ts,
    )
    assert sc_viral > sc_stale
    assert r1["share_to_like"] > 0.15

    # Kuaishou: high social comment density + like/view rate scores higher
    ks_hot, _ = score_kuaishou({"realLikeCount": 2000, "viewCount": 25000, "commentCount": 300}, recent_ts, now_ts)
    ks_cold, _ = score_kuaishou({"realLikeCount": 2000, "viewCount": 500000, "commentCount": 10}, old_ts, now_ts)
    assert ks_hot > ks_cold

    # Bilibili: high triple-action (fav/coin/share) rate scores higher
    bili_hot, _ = score_bilibili({"view": 20000, "like": 2400, "coin": 500, "favorite": 1800, "share": 400}, recent_ts, now_ts)
    bili_cold, _ = score_bilibili({"view": 20000, "like": 120, "coin": 5, "favorite": 20, "share": 2}, old_ts, now_ts)
    assert bili_hot > bili_cold


def test_douyin_aweme_type_68_carousel_and_hashtags():
    payload = {
        "data": [
            {
                "aweme_info": {
                    "aweme_id": "748800112233",
                    "aweme_type": 68,
                    "desc": "秋冬显身材针织穿搭分享！#纯欲穿搭 #今日OOTD",
                    "create_time": int(time.time() - 86400),
                    "author": {"nickname": "穿搭小鹿", "sec_uid": "MS4wLj"},
                    "text_extra": [{"hashtag_name": "流行穿搭"}],
                    "statistics": {"digg_count": 4200, "collect_count": 1500, "share_count": 620, "comment_count": 180},
                    "images": [
                        {"url_list": ["https://p3.douyinpic.com/img1.jpg"]},
                        {"url_list": ["https://p3.douyinpic.com/img2.jpg"]},
                    ],
                }
            }
        ]
    }
    rows = normalize_douyin(payload)
    assert len(rows) == 1
    item = rows[0]
    assert item["media_type"] == "carousel"
    assert item["aweme_type"] == 68
    assert item["source"].endswith("/note/748800112233")
    assert len(item["images"]) == 2
    assert "流行穿搭" in item["hashtags"] and "纯欲穿搭" in item["hashtags"]
    assert item["viral_score"] > 30


def test_kuaishou_graphql_video_and_atlas_parser():
    gql = {
        "data": {
            "visionSearchPhoto": {
                "feeds": [
                    {
                        "author": {"id": "ks_u1", "name": "乡下甜妹"},
                        "photo": {
                            "id": "ks_vid_01",
                            "duration": 14500,
                            "caption": "农村老家院子晒太阳穿搭 #农村日常 #穿搭",
                            "likeCount": "1.2万",
                            "viewCount": "15万",
                            "commentCount": "420",
                            "photoUrl": "https://v2.kwaicdn.com/video1.mp4",
                            "coverUrl": "https://p2.a.yximgs.com/c1.jpg",
                            "timestamp": int(time.time() * 1000) - 3600_000,
                        },
                    },
                    {
                        "author": {"id": "ks_u2", "name": "客厅辣妹"},
                        "photo": {
                            "id": "ks_atlas_02",
                            "caption": "居家客厅针织裙ootd #客厅穿搭 #显身材",
                            "likeCount": 3200,
                            "viewCount": 42000,
                            "commentCount": 190,
                            "atlas": {
                                "cdn": ["p1.a.yximgs.com"],
                                "list": [{"url": "/img/a1.jpg"}, {"url": "/img/a2.jpg"}],
                            },
                        },
                    },
                ]
            }
        }
    }
    posts = normalize_kuaishou_graphql(gql)
    assert len(posts) == 2
    by_id = {p.post_id: p for p in posts}
    assert by_id["ks_vid_01"].media_type == "video"
    assert by_id["ks_vid_01"].duration == 14.5
    assert by_id["ks_vid_01"].stats["likeCount"] == 12000
    assert by_id["ks_atlas_02"].media_type == "carousel"
    assert by_id["ks_atlas_02"].image_urls == ["https://p1.a.yximgs.com/img/a1.jpg", "https://p1.a.yximgs.com/img/a2.jpg"]
    assert "客厅穿搭" in by_id["ks_atlas_02"].hashtags


def test_bilibili_opus_parser_and_copywriting_corpus(tmp_path):
    raw = {
        "code": 0,
        "data": {
            "items": [
                {
                    "opus_id": "99887766",
                    "content": {"text": "今天这套奶黄色娃娃领真的太显白了 #春季穿搭 #甜妹穿搭"},
                    "cover": {"url": "//i0.hdslb.com/bfs/opus/a1.jpg"},
                    "pics": [{"url": "https://i0.hdslb.com/bfs/opus/a2.jpg"}],
                    "stat": {"like": "1850", "view": "24000"},
                }
            ]
        },
    }
    posts = parse_bili_opus_items(raw, host_mid="123456")
    assert len(posts) == 1
    p = posts[0]
    assert p.media_type == "carousel"
    assert len(p.image_urls) == 2
    assert "春季穿搭" in p.hashtags

    corpus = CopywritingCorpus(tmp_path / "corpus.jsonl")
    p.scene_tag = "客厅"
    assert corpus.append(p, local_media=["01.jpg"]) is True
    assert corpus.append(p, local_media=["01.jpg"]) is False  # deduplicated
    found = corpus.search(query="奶黄色", scene="客厅", platform="bilibili")
    assert len(found) == 1
    assert found[0]["hook_line"].startswith("今天这套奶黄色娃娃领")


@respx.mock
def test_scene_expansion_and_vlm_strict_scene_gate(tmp_path):
    q_rural = expand_scene_queries("农村泥土地", subject_mode="broad_showcase")
    assert any("农村" in q for q in q_rural) and len(q_rural) >= 4
    q_living = expand_scene_queries("客厅", subject_mode="broad_showcase")
    assert any("客厅" in q for q in q_living)

    img = tmp_path / "sample.jpg"
    Image.new("RGB", (600, 900), (200, 180, 160)).save(img)

    # Mock local Ollama small VLM rejecting wrong background (studio instead of 农村泥土地)
    respx.post("http://127.0.0.1:11434/api/chat").mock(
        return_value=httpx.Response(
            200,
            json={
                "message": {
                    "content": json.dumps({
                        "scene_match": False,
                        "detected_scene": "纯白摄影棚背景",
                        "subject_ok": True,
                        "face_clear_no_sticker": True,
                        "content_category": "穿搭展示",
                        "outfit_tags": ["连衣裙"],
                        "visual_quality_score": 8,
                        "reason": "人物合规但背景不是农村泥土地",
                    }, ensure_ascii=False)
                }
            },
        )
    )
    res_fail = verify_media_with_vlm(
        img,
        target_scene="农村泥土地",
        subject_mode="broad_showcase",
        vlm_base_url="http://127.0.0.1:11434",
        vlm_model="qwen2.5vl:3b",
        vlm_provider="ollama",
    )
    assert res_fail["used"] is True
    assert res_fail["passed"] is False
    assert "农村泥土地" in res_fail["reason"]


def test_bili_creator_bvid_extract_and_medialist_parser():
    assert extract_bvid(r"d:\末流\data\library\showcases\rural_land_dance_5\05_rural_house_dance_BV1xk4y1e7JL.mp4") == "BV1xk4y1e7JL"
    raw = {
        "code": 0,
        "data": {
            "total_count": 10668,
            "has_more": True,
            "media_list": [
                {
                    "id": 999001,
                    "bv_id": "BV1VpH36CEVA",
                    "title": "成熟稳重的女人",
                    "intro": "-",
                    "duration": 11,
                    "pubtime": int(time.time() - 3600),
                    "cover": "https://i0.hdslb.com/c1.jpg",
                    "upper": {"mid": 67614983, "name": "泽泽爸爸"},
                    "cnt_info": {"play": 18000, "thumb_up": 1200, "collect": 600, "share": 90, "reply": 45, "coin": 30},
                },
                {
                    "id": 999002,
                    "bv_id": "BV1bad000000",
                    "title": "多人齐舞教学教程",
                    "intro": "",
                    "duration": 12,
                    "cnt_info": {"play": 500},
                },
            ],
        },
    }
    posts, next_oid, has_more, total = parse_medialist_items(raw, creator_mid="67614983", creator_name="泽泽爸爸")
    assert total == 10668
    assert has_more is True
    assert next_oid == "999002"
    assert len(posts) == 1
    assert posts[0].post_id == "BV1VpH36CEVA"
    assert posts[0].viral_score > 40
