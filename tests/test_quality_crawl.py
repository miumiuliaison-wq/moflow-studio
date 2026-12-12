"""Regression tests for the metadata-first quality crawl."""
from contextlib import contextmanager
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
from pathlib import Path
from threading import Thread
import time

import httpx
import numpy as np
from PIL import Image
import pytest

from backend.explorer_store import ExplorerStore
from backend.framing_classifier import FramingResult
from backend.omnicrawler.engine import Engine
from backend.quality_archive import ArchiveError, magic_extension
from backend.quality_config import PublishFeedback, QualityConfig, QualityRequest, VisionEndpoint
from backend.quality_feedback import save_feedback
from backend.quality_network import check_public_url
from backend.quality_queue import CrawlQueue, url_key
from backend.quality_vision import audit_quality_media, passes_semantics
from backend.recommendations import rank_quality_posts
from backend.universal_crawler import UniversalCrawler
from backend.viral_ranker import CrawledPost, score_traffic


def test_url_keys_strip_only_tracking_and_preserve_signed_and_repeated_query():
    assert url_key("https://EXAMPLE.org:443/p?utm_source=ref&b=2&gclid=x&a=1#frag") == "https://example.org/p?a=1&b=2"
    assert url_key("https://example.org/p?xsec_token=A%2B1&utm_source=x&v=z") == "https://example.org/p?xsec_token=A%2B1&utm_source=x&v=z"
    assert url_key("https://example.org/p?tag=z&tag=a") == "https://example.org/p?tag=z&tag=a"
    assert url_key("https://example.org/p") != url_key("https://example.org/p/")
    with pytest.raises(ValueError):
        url_key("https://user:pass@example.org/")


def test_wal_recovery_and_blocked_origin(tmp_path):
    settings = QualityConfig.load()
    path = tmp_path / "queue.sqlite"
    queue = CrawlQueue(path)
    with queue.conn:
        assert queue.enqueue("https://example.org/item/1?utm_source=a", 0, settings)
        assert not queue.enqueue("https://example.org/item/1", 0, settings)
        assert queue.enqueue("https://example.org/item/2", 1, settings)
        assert not queue.enqueue("https://example.org/item/3", settings.max_depth + 1, settings)
    original = queue.claim()
    assert original["attempts"] == 1
    queue.conn.close()
    queue = CrawlQueue(path)
    assert queue.conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    queue.recover()
    again = queue.claim()
    assert again["key"] == original["key"] and again["attempts"] == 1
    with queue.conn:
        queue.finish(again, "blocked", "AUTH_REQUIRED")
    assert queue.claim() is None
    queue.recover(resume_blocked=True)
    assert queue.claim()["key"] == original["key"]
    queue.conn.close()


def candidate(identifier="sample", title="穿搭 高腰短裤搭配", *, author="maker", stats=None, when=None, platform="douyin"):
    return CrawledPost(platform=platform, post_id=identifier, title=title, author_id=author, media_type="image",
                       published_ts=int(time.time() - 10 * 3600 if when is None else when),
                       stats={"like": 3000, "share": 200} if stats is None else stats)


def test_rank_missing_cold_start_velocity_and_author_limit():
    now = time.time()
    settings = QualityConfig.load()
    small = candidate("small", "穿搭 格纹套装搭配完整示范", stats={"like": 3000, "share": 200, "followers": 490, "view": 35000})
    large = candidate("large", "穿搭 清新早春衬衫与牛仔裤", stats={"like": 3000, "share": 200, "followers": 400000, "view": 35000})
    missing = candidate("unknown", "穿搭 米色毛衣", stats={"like": 3000, "share": 200})
    stale = candidate("old", "穿搭 深冬围巾及长款大衣", when=now - 100 * 86400, author="other")
    recent = score_traffic(small, settings, at=now)
    assert recent["score"] > score_traffic(large, settings, at=now)["score"]
    assert recent["engagement_per_follower"] == 6.4 and recent["velocity_kind"] == "snapshot_per_hour"
    degraded = score_traffic(missing, settings, at=now)
    assert degraded["confidence"] == "medium" and set(degraded["missing"]) == {"views", "followers"}
    assert degraded["engagement_per_follower"] is None and degraded["engagement_per_view"] is None
    assert score_traffic(stale, settings, at=now)["score"] < degraded["score"]
    small.series = [{"ts": now - 3600, "weighted": 100}, {"ts": now, "weighted": 300}]
    assert score_traffic(small, settings, at=now)["velocity_per_hour"] == 200
    small.series.clear()
    ordered, rejected = rank_quality_posts([large, stale, missing, small], settings, at=now, theme="穿搭")
    assert ordered[0].post_id == "small"
    assert sum(post.author_id == "maker" for post in ordered) == 2
    assert rejected["author_quota"] == 1


def test_rank_bait_persona_and_near_duplicate():
    from backend.persona_store import Persona

    settings = QualityConfig.load()
    match = candidate("a", "穿搭 通勤 风衣颜色与剪裁说明", author="1")
    copy = candidate("b", match.title, author="2")
    wrong = candidate("c", "穿搭 露营防风衣造型", author="3")
    bait = candidate("d", "穿搭 通勤 转发抽奖", author="4")
    persona = Persona(id="p", persona_name="办公穿搭", style_tags=["通勤"])
    items, rejected = rank_quality_posts([match, copy, wrong, bait], settings, at=time.time(), theme="穿搭", persona=persona)
    assert [post.post_id for post in items] == ["a"]
    assert rejected == {"persona_mismatch": 1, "engagement_bait": 1, "similar_content": 1}


def test_magic():
    assert magic_extension(b"\xff\xd8\xff\xe0abcdef") == ".jpg"
    assert magic_extension(b"\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR") == ".png"
    assert magic_extension(b"\x00\x00\x00\x18ftypisom\x00\x00\x02\x00") == ".mp4"
    with pytest.raises(ArchiveError):
        magic_extension(b"<!doctype html><title>captcha</title>")
    with pytest.raises(ArchiveError):
        magic_extension(b"\x00\x00\x00\x18ftypheic\x00\x00\x02\x00")


def faux_photo():
    pixels = np.random.default_rng(43).integers(0, 255, (640, 520, 3), dtype=np.uint8)
    blob = BytesIO()
    Image.fromarray(pixels).save(blob, format="JPEG")
    return blob.getvalue()


@pytest.fixture
def mock_pose(monkeypatch):
    from backend import quality_vision as gate

    monkeypatch.setattr(gate, "classify_bgr_frame", lambda frame: FramingResult(
        person_count=1, label="full_body", subtag="full_feet", confidence=.95,
        width=frame.shape[1], height=frame.shape[0], landmarks_summary={"head_y": .1, "foot_y": .9, "face_visibility": .9},
    ))
    monkeypatch.setattr(gate, "count_faces", lambda frame: 1)
    return gate


def test_hard_filters_male_incomplete_and_ambiguous(tmp_path, monkeypatch, mock_pose):
    image = tmp_path / "穿搭.jpg"
    image.write_bytes(faux_photo())
    settings = QualityConfig.load()
    settings.vision_mode = "strict_vlm"
    endpoint = (VisionEndpoint(provider="ollama", url="http://127.0.0.1:11434"), settings.semantic_model)
    visual = {field: True for field in mock_pose.STRICT_OUTFIT_FIELDS}
    visual["style_tags"] = ["通勤"]
    monkeypatch.setattr(mock_pose, "verify_outfit_frame", lambda *args: visual)
    assert audit_quality_media(image, candidate(title="穿搭 男款套装"), settings)["reason"] == "male_or_incomplete_metadata"
    assert audit_quality_media(image, candidate(title="穿搭 Cosplay 仅假发"), settings)["reason"] == "male_or_incomplete_metadata"
    assert audit_quality_media(image, candidate(), settings, endpoint=endpoint)["passed"]
    for field, value in [("adult_female_model", False), ("complete_outfit", False), ("unobstructed", None)]:
        result = visual | {field: value}
        monkeypatch.setattr(mock_pose, "verify_outfit_frame", lambda *args: result)
        audit = audit_quality_media(image, candidate(), settings, endpoint=endpoint)
        assert not audit["passed"] and field in audit["semantic_fields"]
    assert not passes_semantics({})[0]


def html_post(title, image, likes):
    data = {
        "@type": "SocialMediaPosting", "headline": title,
        "description": f"{title} #通勤", "author": {"name": title},
        "image": {"contentUrl": image, "license": "https://creativecommons.org/licenses/by/4.0/"},
        "datePublished": datetime.fromtimestamp(time.time() - 43200, timezone.utc).isoformat(),
        "interactionStatistic": [{"interactionType": "LikeAction", "userInteractionCount": likes}],
    }
    return f'<html><head><script type="application/ld+json">{json.dumps(data)}</script></head><main>{title}</main></html>'


@contextmanager
def site(routes):
    calls = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            path = self.path.split("?", 1)[0]
            calls.append((path, self.headers.get("Referer")))
            status, mime, payload = routes.get(path, (404, "text/plain", b"not found"))
            body = payload.encode() if isinstance(payload, str) else payload
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}", calls
        finally:
            server.shutdown()
            worker.join()


@pytest.mark.asyncio
async def test_real_http_and_index_corpus_dedup(tmp_path, monkeypatch, mock_pose):
    evidence = {field: True for field in mock_pose.STRICT_OUTFIT_FIELDS} | {"style_tags": ["通勤"]}
    monkeypatch.setattr(mock_pose, "verify_outfit_frame", lambda *args: evidence)
    routes = {
        "/robots.txt": (200, "text/plain", "User-agent: *\nDisallow: /private\n"),
        "/": (200, "text/html", '<main><a href="/a?utm_source=x">a</a><a href="/a">dup</a>'
              '<a href="/b">b</a><a href="/low">low</a><a href="/private">private</a></main>'),
        "/a": (200, "text/html", html_post("穿搭 上班灰色翻领外套", "/same.jpg", 4300)),
        "/b": (200, "text/html", html_post("穿搭 城市高腰阔腿裤", "/same.jpg", 3900)),
        "/low": (200, "text/html", html_post("穿搭 入夏吊带连衣裙", "/low.jpg", 0)),
        "/same.jpg": (200, "image/jpeg", faux_photo()),
    }
    config = QualityConfig.load()
    config.allow_loopback = True
    config.request_interval = 0
    config.vision_mode = "fast_cpu"
    config.download_concurrency = 1
    with site(routes) as (base, calls):
        request = QualityRequest(theme="穿搭", seeds=[base], run_id="http-e2e")
        crawler = UniversalCrawler()
        report = await crawler.crawl_quality_theme(request, root=tmp_path, config=config)
        assert report["pages_attempted"] == 5 and report["page_outcomes"]["ROBOTS_DENIED"] == 1
        assert report["rank_passed"] == report["vision_passed"] == report["indexed_posts"] == 2
        assert report["indexed_assets"] == 1
        assert report["semantic_mode_used"] == {"fast_cpu": 2}
        assert sum(path == "/a" for path, _ in calls) == 1
        assert not any(path in {"/private", "/low.jpg"} for path, _ in calls)
        assert [ref for path, ref in calls if path == "/same.jpg"] == [base + "/a", base + "/b"]
        resumed = await crawler.crawl_quality_theme(request, root=tmp_path, config=config)
        assert resumed["indexed_assets"] == 1 and sum(path == "/same.jpg" for path, _ in calls) == 2
    explorer = ExplorerStore(tmp_path)
    asset = explorer.get_asset(report["asset_ids"][0])
    assert asset["framing_label"] == "full_body" and "通勤" in asset["tags"]
    assert len(asset["meta"]["sources"]) == 2
    explorer.close()
    rows = (tmp_path / "data/library/copywriting_corpus.jsonl").read_text(encoding="utf-8").splitlines()
    assert len(rows) == 2 and json.loads(rows[0])["traffic"]["confidence"] == "medium"


@pytest.mark.asyncio
async def test_gate_stops_and_resumes_same_origin(tmp_path):
    config = QualityConfig.load()
    config.allow_loopback = True
    config.request_interval = 0
    routes = {
        "/gate": (200, "text/html", "<title>安全验证</title><div id='px-captcha'></div>"),
        "/next": (200, "text/html", "<main>正文</main>"),
    }
    with site(routes) as (base, calls):
        request = QualityRequest(theme="穿搭", seeds=[base + "/gate", base + "/next"], run_id="blocked-run")
        crawler = UniversalCrawler()
        report = await crawler.crawl_quality_theme(request, root=tmp_path, config=config)
        assert report["status"] == "BLOCKED" and report["page_states"] == {"blocked": 1, "pending": 1}
        assert report["route_counts"] == {"http": 1} and "/next" not in [p for p, _ in calls]
        routes["/gate"] = (200, "text/html", "<main>正文</main>")
        report = await crawler.crawl_quality_theme(request.model_copy(update={"resume_blocked": True}),
                                                   root=tmp_path, config=config)
        assert report["status"] == "completed" and report["page_states"] == {"done": 2}


@pytest.mark.asyncio
async def test_http_auth_shell_and_private_host_guards():
    with pytest.raises(ValueError):
        await check_public_url("http://127.0.0.1")
    def fixture(request):
        html = ('<title>登录</title><form><input type="password"></form>' if request.url.path == "/auth" else
                '<title>SPA</title><div id="root"></div><script src="/app.js"></script>')
        return httpx.Response(200, text=html, headers={"content-type": "text/html"})
    settings = QualityConfig.load().engine.model_copy(update={"metadata_only": True, "allow_browser": False})
    async with Engine(settings, transport=httpx.MockTransport(fixture)) as engine:
        assert (await engine.fetch("https://example.org/auth")).outcome == "AUTH_REQUIRED"
        assert (await engine.fetch("https://example.org/spa")).outcome == "JS_REQUIRED"


@pytest.mark.asyncio
async def test_real_chrome_shell_fallback(tmp_path):
    pytest.importorskip("crawl4ai")
    if not Path("C:/Program Files/Google/Chrome/Application/chrome.exe").is_file():
        pytest.skip("本机 Chrome 未安装")
    from backend.outfit_qc import POSE_MODEL_CACHE

    content = html_post("穿搭 通勤风衣全身示范", "/ranked.jpg", 1200)
    script = 'document.getElementById("root").innerHTML = ' + json.dumps(
        content + '<main><h1>穿搭完整正文</h1><img src="/before-rank.jpg"></main>'
    )
    routes = {
        "/spa": (200, "text/html", '<title>SPA</title><div id="root"></div><script src="/app.js"></script>'),
        "/app.js": (200, "application/javascript", script),
        "/before-rank.jpg": (200, "image/jpeg", faux_photo()),
        "/ranked.jpg": (200, "image/jpeg", faux_photo()),
    }
    config = QualityConfig.load()
    config.allow_loopback = True
    config.request_interval = 0
    config.engine.wait_for_css = "main h1"
    config.require_unoccluded_face = False
    with site(routes) as (base, calls):
        result = await UniversalCrawler().crawl_quality_theme(
            QualityRequest(theme="穿搭", seeds=[base + "/spa"], run_id="chrome-e2e"), root=tmp_path, config=config
        )
        assert result["status"] == "completed", result
        assert result["static_to_crawl4ai"] == 1 and result["route_counts"] == {"browser": 1}
        assert "/app.js" in [path for path, _ in calls]
        assert "/before-rank.jpg" not in [path for path, _ in calls]
        assert result["rank_passed"] == result["vision_evaluated"] == 1
        assert result["indexed_assets"] == 0
        if POSE_MODEL_CACHE.is_file():
            assert result["media_rejections"] == {"no_person": 1}


def test_existing_crawler_api_starts_and_reports_a_quality_run(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from backend import quality_config
    from backend.core import Store
    from backend.crawler_api import Crawlers, router

    monkeypatch.setattr(quality_config, "ROOT", tmp_path)
    monkeypatch.delenv("MOFLOW_QUALITY_CONFIG", raising=False)
    app = FastAPI()
    app.include_router(router(Crawlers(Store(tmp_path / "app.sqlite"), None, tmp_path)))
    with TestClient(app) as client:
        initial = client.post("/api/v1/crawl/quality", json={
            "theme": "通勤穿搭", "seeds": ["http://127.0.0.1"], "run_id": "api-e2e",
        })
        assert initial.status_code == 202
        identity = initial.json()
        for _ in range(50):
            result = client.get("/api/v1/crawl/quality/api-e2e")
            if result.status_code == 200:
                break
            time.sleep(.03)
        assert identity["run_id"] == "api-e2e" and result.status_code == 200
        assert result.json()["page_outcomes"] == {"NETWORK_SCOPE_DENIED": 1}
        job = client.get("/api/v1/atelier/jobs/" + identity["job_id"])
        assert job.status_code == 200 and job.json()["state"] == "failed"


def test_publishing_feedback_requires_indexed_reference(tmp_path):
    from backend.quality_feedback import open_signals, tags_for_feedback

    body = PublishFeedback(account_id="account", platform="douyin", post_id="published", reference_platform="xhs",
                           reference_post_id="reference", observed_at=datetime.now(timezone.utc),
                           views=1200, engagements=150, completion_rate=.71)
    with pytest.raises(ValueError):
        save_feedback(tmp_path, body)
    conn = open_signals(tmp_path)
    with conn:
        conn.execute("INSERT INTO references_seen VALUES (?,?,?,?)", ("account", "xhs", "reference", '["通勤"]'))
    conn.close()
    assert save_feedback(tmp_path, body)
    conn = open_signals(tmp_path)
    assert tags_for_feedback(conn, "account") == {"通勤": 1}
    assert not tags_for_feedback(conn, "other")
    conn.close()


def test_fast_cpu_dhash_face_and_collage(monkeypatch, mock_pose):
    import cv2
    from backend.outfit_qc import compute_dhash

    config = QualityConfig.load()
    config.vision_mode = "fast_cpu"
    image = faux_photo()
    decoded = cv2.imdecode(np.frombuffer(image, np.uint8), cv2.IMREAD_COLOR)
    fingerprint = int(compute_dhash(decoded), 16)
    assert audit_quality_media(image, candidate(), config)["semantic_mode_used"] == "fast_cpu"
    assert audit_quality_media(image, candidate(), config, fingerprints=[fingerprint ^ 0b111111])["reason"] == "perceptual_duplicate"
    monkeypatch.setattr(mock_pose, "count_faces", lambda gray: 0)
    assert audit_quality_media(image, candidate(), config)["reason"] == "face_not_clear"
    config.require_unoccluded_face = False
    assert audit_quality_media(image, candidate(), config)["passed"]
    monkeypatch.setattr(mock_pose, "count_faces", lambda gray: 2)
    assert audit_quality_media(image, candidate(), config)["reason"] == "multi_person"

    panels = np.zeros((540, 540), np.uint8)
    for y in range(3):
        for x in range(3):
            panels[y * 180:(y + 1) * 180, x * 180:(x + 1) * 180] = 25 + y * 59 + x * 48
    assert mock_pose.detect_collage(panels)
    assert not mock_pose.detect_collage(cv2.cvtColor(decoded, cv2.COLOR_BGR2GRAY))


def test_hybrid_and_strict_local_endpoint_fallback(mock_pose):
    config = QualityConfig.load()
    assert config.vision_mode == "hybrid"
    result = audit_quality_media(faux_photo(), candidate(), config, endpoint=None)
    assert result["passed"] and result["semantic_mode_used"] == "fast_cpu"
    config.vision_mode = "strict_vlm"
    assert audit_quality_media(faux_photo(), candidate(), config)["reason"] == "semantic_unavailable"


def test_video_best_frame_seeks_only_five(tmp_path, monkeypatch, mock_pose):
    import cv2

    positions = []
    released = []

    class Capture:
        def isOpened(self): return True
        def get(self, key):
            return {cv2.CAP_PROP_FRAME_COUNT: 100, cv2.CAP_PROP_FPS: 25,
                    cv2.CAP_PROP_FRAME_WIDTH: 520, cv2.CAP_PROP_FRAME_HEIGHT: 640}[key]
        def set(self, _, index): positions.append(index)
        def read(self): return True, np.full((640, 520, 3), positions[-1], np.uint8)
        def release(self): released.append(True)

    monkeypatch.setattr(cv2, "VideoCapture", lambda _: Capture())
    monkeypatch.setattr(mock_pose, "frame_sharpness", lambda frame: float(frame[0, 0, 0]) + 40)
    config = QualityConfig.load()
    config.video_mode = "best_frame"
    config.vision_mode = "fast_cpu"
    result = audit_quality_media(tmp_path / "短片.mp4", candidate(), config)
    assert positions == [18, 35, 52, 70, 82] and released == [True]
    assert result["passed"] and result["frame_index"] == 82 and result["sampled_frames"] == 5
    assert magic_extension(result["frame_bytes"]) == ".jpg" and result["duration"] == 0


def test_ascii_assets_with_unicode_input(tmp_path, monkeypatch):
    import os
    import cv2
    from backend.ascii_assets import ascii_copy, initialize_assets

    path = tmp_path / "模型.task"
    path.write_bytes(b"pose fixture")
    monkeypatch.delenv("SSL_CERT_FILE", raising=False)
    monkeypatch.delenv("CURL_CA_BUNDLE", raising=False)
    bundle = initialize_assets()
    path_ascii = ascii_copy(path, "quality-ascii-fixture.task")
    try:
        assert str(path_ascii).isascii() and path_ascii.read_bytes() == b"pose fixture"
        assert str(bundle).isascii() and b"-----BEGIN CERTIFICATE-----" in bundle.read_bytes()
        assert os.environ["CURL_CA_BUNDLE"] == os.environ["SSL_CERT_FILE"] == str(bundle)
        assert not cv2.CascadeClassifier(str(bundle.with_name("haarcascade_frontalface_default.xml"))).empty()
    finally:
        path_ascii.unlink(missing_ok=True)


@pytest.mark.asyncio
async def test_douyin_search_budget_and_profile_frontier(tmp_path):
    from backend.omnicrawler.engine import PageResult
    from backend.platform import quality_profile_url
    from backend.quality_pipeline import QualityPipeline

    one = quality_profile_url("author-11111")
    two = quality_profile_url("author-22222")
    assert one and two and not quality_profile_url("../bad")
    high = candidate("p", "穿搭 风衣套装", author="one")
    other = candidate("q", "穿搭 长裤层次", author="two")
    high.author_profile, other.author_profile = one, two

    class Crawler:
        @staticmethod
        def metadata_candidates(page): return [high, other] if page.url.endswith("/seed-1") else []

    class Engine:
        async def check_url(self, _): pass
        async def fetch(self, url):
            return PageResult(url=url, route="http", status=200, content_type="text/html")

    class Policy:
        paused = {}
        async def permitted(self, _): pass
        async def wait(self, _): pass

    config = QualityConfig.load()
    queue = CrawlQueue(tmp_path / "queue.sqlite")
    req = QualityRequest(theme="穿搭", seeds=[f"https://www.douyin.com/search/seed-{i}" for i in (1, 2, 3)])
    try:
        await QualityPipeline(Crawler(), tmp_path, config).collect(queue, Engine(), Policy(), req)
        urls = [row[0] for row in queue.conn.execute("SELECT url FROM pages ORDER BY rowid")]
        assert urls == req.seeds[:2] + [one, two]
    finally:
        queue.conn.close()


def test_local_openai_endpoint_probe():
    from backend.quality_vision import select_endpoint

    routes = {"/v1/models": (200, "application/json", '{"data":[{"id":"vision-local"}]}')}
    with site(routes) as (base, calls):
        config = QualityConfig.load()
        config.vlm_endpoints = [
            VisionEndpoint(provider="ollama", url=base),
            VisionEndpoint(provider="openai", url=base + "/v1", model="vision-local"),
        ]
        endpoint, model = select_endpoint(config)
        assert endpoint.provider == "openai" and model == "vision-local"
        assert [path for path, _ in calls] == ["/api/tags", "/v1/models"]
