"""Unit tests for X (Twitter) image & video crawler and DSH bridge integration."""
from __future__ import annotations

import io
import json
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image

from backend import dsh_bridge_api
from backend.core import SecretVault, Store
from backend.crawler_api import IMAGE_HOSTS, VIDEO_HOSTS, allowed
from backend.x_crawler import (
    XBrowserSession,
    XMediaItem,
    download_x_media,
    extract_media_from_graphql,
    fetch_tweet_media,
    normalize_handle,
    parse_fxtwitter_payload,
    parse_syndication_payload,
    parse_tweet_url,
    to_orig_image_url,
)


def _make_png_bytes(color: tuple[int, int, int], size: tuple[int, int] = (64, 64)) -> bytes:
    img = Image.new("RGB", size, color)
    for x in range(0, size[0], 4):
        for y in range(0, size[1], 4):
            img.putpixel((x, y), ((color[0] + x * 3) % 256, (color[1] + y * 5) % 256, color[2]))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _make_fake_mp4_bytes() -> bytes:
    return b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom" + (b"\x00" * 2048)


def test_url_and_handle_parsing():
    r1 = parse_tweet_url("https://x.com/elonmusk/status/1899999999999999999?s=20")
    assert r1.username == "elonmusk"
    assert r1.tweet_id == "1899999999999999999"
    assert r1.canonical_url == "https://x.com/elonmusk/status/1899999999999999999"

    r2 = parse_tweet_url("https://mobile.twitter.com/i/web/status/1234567890123")
    assert r2.username == "i"
    assert r2.tweet_id == "1234567890123"

    r3 = parse_tweet_url("123456789012345")
    assert r3.tweet_id == "123456789012345"

    assert normalize_handle("@ZZZ_EN") == "ZZZ_EN"
    assert normalize_handle("https://x.com/GenshinImpact/media") == "GenshinImpact"

    with pytest.raises(ValueError):
        parse_tweet_url("https://example.com/not-a-tweet")
    with pytest.raises(ValueError):
        normalize_handle("bad handle!")


def test_to_orig_image_url_rewrites_twimg():
    u1 = to_orig_image_url("https://pbs.twimg.com/media/AbCdEfG.jpg?name=medium")
    assert "name=orig" in u1
    assert "format=jpg" in u1

    u2 = to_orig_image_url("https://pbs.twimg.com/media/XyZ123?format=png&name=small")
    assert "name=orig" in u2
    assert "format=png" in u2


def test_parse_fxtwitter_photos_and_best_video_variant():
    payload = {
        "code": 200,
        "tweet": {
            "id": "1900123456789012345",
            "url": "https://x.com/demo_user/status/1900123456789012345",
            "text": "hello world",
            "created_at": "Tue Jan 01 00:00:00 +0000 2026",
            "author": {"screen_name": "demo_user"},
            "media": {
                "photos": [
                    {"url": "https://pbs.twimg.com/media/PhotoOne.jpg", "width": 1080, "height": 1920},
                ],
                "videos": [
                    {
                        "url": "https://video.twimg.com/ext_tw_video/1/pu/vid/320x568/low.mp4",
                        "width": 720,
                        "height": 1280,
                        "duration": 11.4,
                        "variants": [
                            {"content_type": "application/x-mpegURL", "url": "https://video.twimg.com/pl.m3u8"},
                            {"content_type": "video/mp4", "bitrate": 432000, "url": "https://video.twimg.com/low.mp4"},
                            {"content_type": "video/mp4", "bitrate": 2176000, "url": "https://video.twimg.com/high.mp4"},
                        ],
                    }
                ],
            },
        },
    }
    items = parse_fxtwitter_payload(payload)
    assert len(items) == 2
    assert items[0].media_type == "image"
    assert "name=orig" in items[0].url
    assert items[1].media_type == "video"
    assert items[1].url == "https://video.twimg.com/high.mp4"
    assert items[1].bitrate == 2176000
    assert items[1].duration == 11.4


def test_parse_syndication_and_graphql_payloads():
    syn = {
        "id_str": "1888000111222333",
        "text": "syn tweet",
        "user": {"screen_name": "syn_author"},
        "mediaDetails": [
            {"type": "photo", "media_url_https": "https://pbs.twimg.com/media/SynPic.png", "original_info": {"width": 900, "height": 1200}},
        ],
    }
    syn_items = parse_syndication_payload(syn)
    assert len(syn_items) == 1
    assert syn_items[0].author == "syn_author"
    assert "format=png" in syn_items[0].url

    gql = {
        "data": {
            "user": {
                "result": {
                    "timeline": {
                        "instructions": [
                            {
                                "entries": [
                                    {
                                        "content": {
                                            "tweet_results": {
                                                "result": {
                                                    "rest_id": "1999111222333444",
                                                    "core": {"user_results": {"result": {"legacy": {"screen_name": "gql_creator"}}}},
                                                    "legacy": {
                                                        "full_text": "dance clip",
                                                        "extended_entities": {
                                                            "media": [
                                                                {
                                                                    "type": "video",
                                                                    "original_info": {"width": 720, "height": 1280},
                                                                    "video_info": {
                                                                        "duration_millis": 12500,
                                                                        "variants": [
                                                                            {"content_type": "video/mp4", "bitrate": 832000, "url": "https://video.twimg.com/mid.mp4"},
                                                                            {"content_type": "video/mp4", "bitrate": 2176000, "url": "https://video.twimg.com/best.mp4"},
                                                                        ],
                                                                    },
                                                                }
                                                            ]
                                                        },
                                                    },
                                                }
                                            }
                                        }
                                    }
                                ]
                            }
                        ]
                    }
                }
            }
        }
    }
    gql_items = extract_media_from_graphql(gql)
    assert len(gql_items) == 1
    assert gql_items[0].author == "gql_creator"
    assert gql_items[0].media_type == "video"
    assert gql_items[0].url == "https://video.twimg.com/best.mp4"
    assert gql_items[0].duration == 12.5


def test_fetch_and_download_with_dedup(tmp_path: Path):
    png_bytes = _make_png_bytes((40, 120, 210))
    mp4_bytes = _make_fake_mp4_bytes()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.fxtwitter.com":
            return httpx.Response(
                200,
                json={
                    "code": 200,
                    "tweet": {
                        "id": "1911222333444555",
                        "author": {"screen_name": "artist_x"},
                        "text": "photo and video",
                        "media": {
                            "photos": [{"url": "https://pbs.twimg.com/media/TestPic.png", "width": 64, "height": 64}],
                            "videos": [{"url": "https://video.twimg.com/clip.mp4", "width": 720, "height": 1280, "duration": 8.0}],
                        },
                    },
                },
            )
        if request.url.host == "pbs.twimg.com":
            return httpx.Response(200, content=png_bytes, headers={"content-type": "image/png"})
        if request.url.host == "video.twimg.com":
            return httpx.Response(200, content=mp4_bytes, headers={"content-type": "video/mp4"})
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    with httpx.Client(transport=transport) as client:
        items = fetch_tweet_media("https://x.com/artist_x/status/1911222333444555", client=client, use_ytdlp_fallback=False)
        assert len(items) == 2

        res1 = download_x_media(items, folder="unit_test", dedup_root=tmp_path, client=client)
        assert res1["downloaded"] == 2
        assert res1["skipped"] == 0
        assert res1["failed"] == 0
        assert (tmp_path / "unit_test" / "manifest.json").is_file()

        # Second run skips both via tweet_id+idx dedup
        res2 = download_x_media(items, folder="unit_test", dedup_root=tmp_path, client=client)
        assert res2["downloaded"] == 0
        assert res2["skipped"] == 2

        # Different tweet ID with identical image bytes is skipped via dHash dedup
        dup_img = XMediaItem(
            tweet_id="1911222333444999",
            author="other",
            media_index=1,
            media_type="image",
            url="https://pbs.twimg.com/media/TestPic2.png?name=orig",
        )
        res3 = download_x_media([dup_img], folder="unit_test", dedup_root=tmp_path, client=client)
        assert res3["downloaded"] == 0
        assert res3["skipped"] == 1
        assert res3["skipped_details"][0]["reason"] == "dhash_duplicate"


def test_crawler_hosts_and_dsh_bridge_x_endpoints(tmp_path: Path):
    assert allowed("https://x.com/user/status/12345", VIDEO_HOSTS["x"])
    assert allowed("https://pbs.twimg.com/media/abc.jpg", IMAGE_HOSTS)

    db = Store(tmp_path / "app.db")
    vault = SecretVault()
    vault.path = tmp_path / "secrets.json"
    api, _ = dsh_bridge_api.router(db, tmp_path, vault=vault)
    app = FastAPI()
    app.include_router(api)
    client = TestClient(app)

    st = client.get("/api/v1/atelier/x/status")
    assert st.status_code == 200
    assert st.json()["authenticated"] is False

    # Missing all inputs -> 422
    bad = client.post("/api/v1/atelier/crawl/x", json={})
    assert bad.status_code == 422

    # User timeline without login -> 409 asking for X login
    need_auth = client.post("/api/v1/atelier/crawl/x", json={"user": "elonmusk"})
    assert need_auth.status_code == 409

    # Browse x_media endpoint works cleanly
    browse = client.get("/api/v1/atelier/library/browse", params={"kind": "x_media"})
    assert browse.status_code == 200
    assert browse.json()["kind"] == "x_media"

    # Vault auth_token detection
    session = XBrowserSession(vault=vault)
    assert not session.has_auth_cookie()
    vault.set("atelier:x:default:browser", json.dumps({"cookies": [{"name": "auth_token", "domain": ".x.com", "value": "tok"}]}))
    assert session.has_auth_cookie()
    assert client.get("/api/v1/atelier/x/status").json()["authenticated"] is True
