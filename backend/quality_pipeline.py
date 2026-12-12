"""Quality theme crawl entry point shared by the API and CLI."""
from collections import Counter
from contextlib import closing
import asyncio
from datetime import datetime, timezone
from functools import partial
from hashlib import sha256
from itertools import islice
import shutil
import json
import os
from pathlib import Path
import time
from urllib.parse import urlsplit
from uuid import uuid4

import httpx

from .ascii_assets import initialize_assets
from .outfit_qc import POSE_MODEL_CACHE
from .explorer_store import ExplorerStore
from .omnicrawler.classifier import BLOCK_PATH, LOGIN_PATH
from .omnicrawler.config import origin
from .omnicrawler.engine import SessionError
from .quality_archive import ArchiveError, DiskQuota, attachment_urls, download, media_context
from .quality_feedback import open_signals, prepare_samples, tags_for_feedback
from .quality_network import CrawlBlocked, NetworkPolicy, NetworkScopeError, check_public_url, safe_url
from .quality_queue import CrawlQueue, retry_at, workspace_lock
from .quality_vision import audit_quality_media, metadata_rejection, near_duplicate, select_endpoint
from .recommendations import rank_quality_posts
from .viral_ranker import CopywritingCorpus, CrawledPost

NON_PAGE_EXTENSIONS = {".js", ".css", ".zip", ".pdf", ".png", ".jpg", ".jpeg", ".webp", ".gif",
                       ".svg", ".mp4", ".webm", ".mp3", ".m3u8", ".xml", ".ico"}


def douyin_search(url):
    parts = urlsplit(url)
    return parts.hostname in {"douyin.com", "www.douyin.com"} and parts.path.startswith("/search/")


def douyin_profile(url):
    parts = urlsplit(url)
    return parts.hostname == "www.douyin.com" and parts.path.startswith("/user/")


def write_json(path, value):
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def load_report(root, run_id):
    path = Path(root) / "data" / "quality_crawl" / "runs" / run_id / "run_report.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else None


class QualityPipeline:
    def __init__(self, crawler, root, config, personas=None, should_continue=None):
        self.crawler = crawler
        self.root = Path(root).resolve()
        self.config = config
        self.personas = personas
        self.should_continue = should_continue or (lambda: None)
        self.state_dir = self.root / "data" / "quality_crawl"
        self.archive = self.root / "data" / "library" / "crawled" / "quality"

    async def run(self, request):
        identifier = request.run_id or uuid4().hex
        self.state_dir.mkdir(parents=True, exist_ok=True)
        folder = self.state_dir / "runs" / identifier
        with workspace_lock(self.state_dir / "worker.lock"):
            folder.mkdir(parents=True, exist_ok=True)
            return await self.run_locked(request, identifier, folder)

    async def run_locked(self, request, identifier, folder):
        request_file = folder / "request.json"
        parameters = request.model_dump(exclude={"run_id", "resume_blocked"})
        if request_file.is_file():
            if json.loads(request_file.read_text(encoding="utf-8")) != parameters:
                raise ValueError("续跑须使用原任务的主题、种子、账号及入库参数")
        else:
            write_json(request_file, parameters)

        persona = None
        if request.account_id:
            if not self.personas:
                raise ValueError("当前运行未连接账号数据库")
            account = self.personas.account(request.account_id)
            if account.persona_id:
                persona = self.personas.get(account.persona_id)
        staging = folder / "staging"
        staging.mkdir(exist_ok=True)
        for path in staging.iterdir():
            if path.is_file():
                path.unlink()
        self.archive.mkdir(parents=True, exist_ok=True)
        check = partial(check_public_url, allow_loopback=self.config.allow_loopback)
        started = time.perf_counter()
        state = "interrupted"
        stage_rejected = Counter()
        selected = []
        candidates = []
        rejected = {}
        queue = CrawlQueue(folder / "queue.sqlite")
        store = ExplorerStore(self.root)
        corpus = CopywritingCorpus(store.library_dir / "copywriting_corpus.jsonl")
        terminal = ""
        self.endpoint = None
        self.verified_media = {}
        self.fingerprints = store.quality_fingerprints()
        self.archive_bytes = sum(p.stat().st_size for p in self.archive.iterdir() if p.is_file())
        try:
            await asyncio.to_thread(initialize_assets, POSE_MODEL_CACHE)
            with closing(open_signals(self.state_dir)) as signals:
                async with self.crawler.metadata_engine(self.config.engine, check_url=check) as engine:
                    policy = NetworkPolicy(engine, self.config.request_interval, self.config.per_host_concurrency)
                    engine.before_page_redirect = policy.permitted
                    engine.scroll_public_search = True
                    fresh = await self.collect(queue, engine, policy, request)
                    rows = list(queue.conn.execute("SELECT * FROM candidates ORDER BY rowid"))
                    candidates = [CrawledPost.model_validate_json(row["post"]) for row in rows]
                    keys = {(row["platform"], row["post_id"]): row["page_key"] for row in rows}
                    at = time.time()
                    with signals, queue.conn:
                        prepare_samples(signals, candidates, self.config, at, fresh)
                        for post in candidates:
                            queue.conn.execute("UPDATE candidates SET post=? WHERE platform=? AND post_id=?",
                                               (post.model_dump_json(), post.platform, post.post_id))
                    bonuses = tags_for_feedback(signals, request.account_id) if request.account_id else {}
                    selected, rejected = rank_quality_posts(
                        candidates, self.config, at=at, theme=request.theme, persona=persona,
                        feedback=lambda p: min(6, sum(bonuses.get(key, 0) for key in
                                            {f"platform:{p.platform}", *[t.casefold() for t in p.hashtags]})),
                    )
                    completed = {tuple(row) for row in queue.conn.execute("SELECT * FROM posts_done")}
                    blocked_sites = {row[0] for row in queue.conn.execute("SELECT site FROM pages WHERE state='blocked'")}
                    if request.resume_blocked:
                        with queue.conn:
                            queue.conn.execute("DELETE FROM media WHERE json_extract(result,'$.reason')='semantic_unavailable'")
                    if selected and len(completed) < request.limit:
                        self.endpoint = await asyncio.to_thread(select_endpoint, self.config)
                    candidates_left = iter(post for post in selected if (post.platform, post.post_id) not in completed)
                    run_request = request.model_copy(update={"run_id": identifier})
                    while len(completed) < request.limit and not terminal:
                        self.should_continue()
                        size = min(self.config.download_concurrency, request.limit - len(completed))
                        batch = list(islice(candidates_left, size))
                        if not batch:
                            break

                        async def process(post):
                            key = (post.platform, post.post_id)
                            page = queue.conn.execute("SELECT * FROM pages WHERE key=?", (keys[key],)).fetchone()
                            if page["site"] in blocked_sites:
                                return "source_paused"
                            try:
                                return await self.accept_post(queue, engine, policy, store, corpus, post, page,
                                                              staging, run_request, signals)
                            except CrawlBlocked as exc:
                                blocked_sites.add(page["site"])
                                with queue.conn:
                                    queue.finish(page, "blocked", exc.outcome, str(exc), page["route"], page["fallback"],
                                                 json.loads(page["network"]), ready=retry_at(exc.retry_after))
                                return "source_paused"

                        outcomes = await asyncio.gather(*(process(post) for post in batch), return_exceptions=True)
                        for post, outcome in zip(batch, outcomes):
                            if isinstance(outcome, DiskQuota):
                                terminal = "DISK_QUOTA"
                            elif isinstance(outcome, BaseException):
                                raise outcome
                            elif outcome:
                                stage_rejected[outcome] += 1
                            else:
                                completed.add((post.platform, post.post_id))
                    blocked = queue.conn.execute("SELECT outcome FROM pages WHERE state='blocked'").fetchall()
                    failures = queue.conn.execute(
                        "SELECT count(*) FROM pages WHERE state='failed' AND outcome!='ROBOTS_DENIED'"
                    ).fetchone()[0]
                    successes = queue.conn.execute("SELECT count(*) FROM pages WHERE state='done'").fetchone()[0]
                    state = terminal or ("AUTH_REQUIRED" if any(r[0] == "AUTH_REQUIRED" for r in blocked)
                                         else "BLOCKED" if blocked
                                         else "FAILED" if failures and not successes
                                         else "completed_with_errors" if failures else "completed")
        finally:
            try:
                report = self.report(queue, identifier, request, state, candidates, selected,
                                     rejected, stage_rejected)
                report["elapsed_seconds"] = round(time.perf_counter() - started, 3)
                write_json(folder / "run_report.json", report)
            finally:
                store.close()
                queue.conn.close()
        return report

    async def collect(self, queue, engine, policy, request):
        fresh = set()
        queued_search = {row[0] for row in queue.conn.execute("SELECT url FROM pages") if douyin_search(row[0])}
        with queue.conn:
            queue.recover(request.resume_blocked)
            for seed in request.seeds:
                if douyin_search(seed):
                    if seed not in queued_search and len(queued_search) >= self.config.douyin_search_limit:
                        continue
                    queued_search.add(seed)
                queue.enqueue(seed, 0, self.config)
        profiles = {row[0] for row in queue.conn.execute("SELECT url FROM pages") if douyin_profile(row[0])}

        async def fetch_row(row):
            network, route, fallback = [], "", ""
            try:
                await engine.check_url(row["url"])
                await policy.permitted(row["url"])
                await policy.wait(row["url"])
                page = await engine.fetch(row["url"])
                route, fallback = page.route, page.fallback_from
                network = [event.model_dump() | {"url": safe_url(event.url)} for event in page.responses]
                if page.outcome in {"AUTH_REQUIRED", "BLOCKED"}:
                    raise CrawlBlocked(page.outcome, page.reason, page.retry_after)
                if page.outcome != "OK":
                    with queue.conn:
                        queue.finish(row, "failed", page.outcome, page.reason, route, fallback, network)
                    return
                posts = self.crawler.metadata_candidates(page)
                with queue.conn:
                    for post in posts[:100]:
                        if not post.source_url:
                            post.source_url = page.url
                        key = (post.platform, post.post_id)
                        queue.conn.execute(
                            "INSERT OR REPLACE INTO candidates VALUES (?,?,?,?)",
                            (*key, row["key"], post.model_dump_json()),
                        )
                        fresh.add(key)
                    if row["depth"] < self.config.max_depth:
                        if douyin_search(page.url):
                            seeds = [post for post in posts if post.platform == "douyin" and
                                     getattr(post, "author_profile", "") and not metadata_rejection(post)]
                            ranked, _ = rank_quality_posts(seeds, self.config, at=time.time(), theme=request.theme)
                            for post in ranked:
                                profile = post.author_profile
                                if len(profiles) >= self.config.douyin_profile_limit:
                                    break
                                if profile not in profiles and queue.enqueue(profile, row["depth"] + 1, self.config):
                                    profiles.add(profile)
                        for link in page.links[:500]:
                            try:
                                parts = urlsplit(link)
                                if (origin(link) != origin(page.url) or LOGIN_PATH.search(parts.path)
                                        or BLOCK_PATH.search(parts.path) or Path(parts.path).suffix.lower() in NON_PAGE_EXTENSIONS):
                                    continue
                                if douyin_search(link) or douyin_profile(link):
                                    continue
                                queue.enqueue(link, row["depth"] + 1, self.config)
                            except (ValueError, UnicodeError):
                                continue
                    queue.finish(row, "done", "OK", route=route, fallback=fallback, network=network)
            except (CrawlBlocked, SessionError) as exc:
                if exc.outcome in {"AUTH_REQUIRED", "BLOCKED"}:
                    policy.paused[origin(row["url"])] = exc
                with queue.conn:
                    state = "failed" if exc.outcome == "ROBOTS_DENIED" else "blocked"
                    queue.finish(row, state, exc.outcome, str(exc), route, fallback, network,
                                 ready=retry_at(getattr(exc, "retry_after", None)))
            except NetworkScopeError as exc:
                with queue.conn:
                    queue.finish(row, "failed", "NETWORK_SCOPE_DENIED", str(exc), route, fallback, network)
            except (httpx.HTTPError, TimeoutError, OSError, ValueError, RuntimeError, ImportError) as exc:
                retryable = (isinstance(exc, (httpx.TransportError, TimeoutError, OSError))
                             or (isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code >= 500))
                can_retry = retryable and row["attempts"] <= self.config.max_retries
                with queue.conn:
                    queue.finish(row, "pending" if can_retry else "failed", "FETCH_ERROR", type(exc).__name__,
                                 route, fallback, network, ready=time.time() + 2 ** row["attempts"] if can_retry else 0)
        while True:
            self.should_continue()
            row = queue.claim()
            if row is None:
                delayed = queue.conn.execute("""
                    SELECT min(p.ready) FROM pages p WHERE p.state='pending' AND NOT EXISTS
                        (SELECT 1 FROM pages b WHERE b.state='blocked' AND b.site=p.site)
                """).fetchone()[0]
                if delayed and delayed > time.time():
                    await asyncio.sleep(min(8, delayed - time.time()))
                    continue
                break
            other = queue.claim(profiles_only=True) if douyin_profile(row["url"]) else None
            if other:
                await asyncio.gather(fetch_row(row), fetch_row(other))
            else:
                await fetch_row(row)
        return fresh

    async def accept_post(self, queue, engine, policy, explorer, corpus, post, page, staging, request, signals):
        accepted = []
        if reason := metadata_rejection(post):
            return reason
        urls = attachment_urls(post, self.config)
        if not urls:
            return "no_direct_media"
        if not post.reuse_license and not request.confirm_reuse_rights:
            return "reuse_rights_unconfirmed"
        for url in urls:
            self.should_continue()
            existing = queue.media_result(post, url)
            if existing and (not existing.get("passed") or Path(existing["path"]).is_file()):
                if existing.get("passed"):
                    accepted.append(existing)
                continue
            staged = None
            try:
                payload, archive_info = await download(engine, policy, self.config, url, post, staging)
                staged = payload if isinstance(payload, Path) else None
                digest = archive_info["sha256"]
                known = tuple(value for key, value in self.fingerprints.items() if key != digest)
                running = self.verified_media.get(digest)
                if running is None:
                    running = asyncio.create_task(asyncio.to_thread(
                        audit_quality_media, payload, post, self.config, endpoint=self.endpoint, fingerprints=known))
                    self.verified_media[digest] = running
                qc = dict(await running)
                if qc.get("frame_bytes") is not None:
                    self.verified_media.pop(digest, None)
                self.should_continue()
                if queue.conn.execute("SELECT 1 FROM pages WHERE site=? AND state='blocked'", (page["site"],)).fetchone():
                    return "source_paused"
                if not qc["passed"]:
                    queue.save_media(post, url, qc)
                    continue
                frame = qc.pop("frame_bytes", None)
                if frame is not None:
                    archive_info = archive_info | {"source_sha256": digest, "sha256": sha256(frame).hexdigest(),
                                                  "size_bytes": len(frame), "content_type": "image/jpeg",
                                                  "verified_extension": ".jpg"}
                digest = archive_info["sha256"]
                fingerprint = int(qc["dhash"], 16) if qc.get("dhash") else None
                if fingerprint is not None and near_duplicate(fingerprint,
                        (value for key, value in self.fingerprints.items() if key != digest),
                        self.config.dhash_distance):
                    queue.save_media(post, url, {"passed": False, "reason": "perceptual_duplicate", "vision_checked": False})
                    continue
                dest = self.archive / (digest + archive_info["verified_extension"])
                if not dest.exists():
                    size = archive_info["size_bytes"]
                    if self.archive_bytes + size > self.config.disk_quota_bytes or size > shutil.disk_usage(self.archive).free:
                        raise DiskQuota("disk_quota")
                    if staged and frame is None:
                        os.replace(staged, dest)
                    else:
                        temporary = dest.with_suffix(".part")
                        try:
                            temporary.write_bytes(frame if frame is not None else payload)
                            os.replace(temporary, dest)
                        finally:
                            temporary.unlink(missing_ok=True)
                    self.archive_bytes += size
                if fingerprint is not None:
                    self.fingerprints[digest] = fingerprint
                context = media_context(post) | archive_info | {
                    "crawl_page": safe_url(page["url"]), "network": json.loads(page["network"]),
                    "crawl_route": page["route"], "run_id": request.run_id,
                    "reuse_authorized_by_user": request.confirm_reuse_rights,
                    "is_cover": bool(post.cover_url and url == post.cover_url),
                }
                asset = explorer.index_quality_asset(dest, qc, context)
                saved = qc | {"path": str(dest), "asset_id": asset, "sha256": archive_info["sha256"]}
                queue.save_media(post, url, saved)
                accepted.append(saved)
            except DiskQuota:
                raise
            except CrawlBlocked as exc:
                if exc.outcome != "ROBOTS_DENIED":
                    raise
                queue.save_media(post, url, {"passed": False, "reason": exc.outcome, "vision_checked": False})
            except (httpx.HTTPError, ArchiveError, OSError, ValueError) as exc:
                queue.save_media(post, url, {"passed": False, "reason": str(exc) if isinstance(exc, ArchiveError)
                                             else type(exc).__name__, "vision_checked": False})
            finally:
                if staged:
                    staged.unlink(missing_ok=True)
        if not accepted:
            return "no_passing_media"
        post.vision_tags.update({"media": accepted, "style_tags": sorted({t for item in accepted for t in item["style_tags"]}),
                                 "cover_qc": queue.media_result(post, post.cover_url) if post.cover_url else None})
        clean = post.model_copy(update={"source_url": safe_url(post.source_url)})
        corpus.append(clean, [item["path"] for item in accepted])
        with signals:
            tags = [f"platform:{post.platform}", *[tag.casefold() for tag in post.hashtags + post.vision_tags["style_tags"]]]
            signals.execute("INSERT OR REPLACE INTO references_seen VALUES (?,?,?,?)",
                            (request.account_id, post.platform, post.post_id, json.dumps(tags, ensure_ascii=False)))
        with queue.conn:
            queue.conn.execute("INSERT OR IGNORE INTO posts_done VALUES (?,?)", (post.platform, post.post_id))
        return ""

    def report(self, queue, identifier, request, status, candidates, selected, rejected, attachment_rejections):
        rows = list(queue.conn.execute("SELECT * FROM pages ORDER BY rowid"))
        media = [json.loads(row["result"]) for row in queue.conn.execute("SELECT result FROM media")]
        assets = sorted({item["asset_id"] for item in media if item.get("passed")})
        vision = [item for item in media if item.get("vision_checked", True)]
        passed = sum(bool(result.get("passed")) for result in vision)
        route_counts = Counter(row["route"] for row in rows if row["route"])
        tags = Counter(tag for post in selected for tag in post.hashtags)
        blocks = [{"url": safe_url(row["url"]), "outcome": row["outcome"], "reason": row["reason"],
                   "retry_at": datetime.fromtimestamp(row["ready"], timezone.utc).isoformat() if row["ready"] else None}
                  for row in rows if row["state"] == "blocked"]
        fallbacks = sum(bool(row["fallback"]) for row in rows)
        attempted = sum(row["attempts"] > 0 for row in rows)
        return {
            "run_id": identifier, "status": status, "theme": request.theme, "account_id": request.account_id or None,
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "pages_attempted": attempted, "pages_fetched": sum(route_counts.values()),
            "douyin_search_pages": sum(bool(row["route"]) and douyin_search(row["url"]) for row in rows),
            "douyin_profile_pages": sum(bool(row["route"]) and douyin_profile(row["url"]) for row in rows),
            "page_states": dict(Counter(row["state"] for row in rows)),
            "page_outcomes": dict(Counter(row["outcome"] for row in rows if row["outcome"])),
            "route_counts": dict(route_counts), "static_to_crawl4ai": fallbacks,
            "static_to_crawl4ai_rate": round(fallbacks / max(1, route_counts["http"] + route_counts["curl"] + fallbacks), 4),
            "blocks": blocks,
            "page_failures": [{"url": safe_url(row["url"]), "outcome": row["outcome"], "reason": row["reason"],
                               "attempts": row["attempts"]} for row in rows if row["state"] == "failed"],
            "candidates": len(candidates), "rank_passed": len(selected),
            "rank_pass_rate": round(len(selected) / max(1, len(candidates)), 4),
            "rank_rejections": dict(rejected), "top_tags": dict(tags.most_common(10)),
            "downloads_evaluated": len(media), "attachment_rejections": dict(attachment_rejections),
            "vision_evaluated": len(vision), "vision_passed": passed,
            "semantic_mode_used": dict(Counter(item["semantic_mode_used"] for item in vision if item.get("semantic_mode_used")))
                                  or {self.config.vision_mode if self.config.vision_mode == "strict_vlm" or self.endpoint
                                      else "fast_cpu": 0},
            "vision_pass_rate": round(passed / max(1, len(vision)), 4),
            "media_rejections": dict(Counter(item["reason"] for item in media if not item.get("passed"))),
            "indexed_assets": len(assets), "asset_ids": assets,
            "indexed_posts": queue.conn.execute("SELECT count(*) FROM posts_done").fetchone()[0],
        }
