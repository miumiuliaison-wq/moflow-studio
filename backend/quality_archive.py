"""Bounded media download and content-addressed paths."""
from datetime import datetime, timezone
from hashlib import sha256
import os
from pathlib import Path
import shutil
from tempfile import NamedTemporaryFile
from urllib.parse import urljoin, urlsplit

from .ecom_crawler import upgrade_ecom_image_url
from .omnicrawler.classifier import status_outcome
from .omnicrawler.config import origin, web_url
from .quality_network import CrawlBlocked, USER_AGENT, safe_url
from .viral_ranker import COMMERCE_PLATFORMS
from .x_crawler import to_orig_image_url


class ArchiveError(ValueError):
    pass


class DiskQuota(ArchiveError):
    pass


def magic_extension(head: bytes) -> str:
    if head.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if head.startswith(b"\x89PNG\r\n\x1a\n") and head[12:16] == b"IHDR":
        return ".png"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP" and head[12:16] in {b"VP8 ", b"VP8L", b"VP8X"}:
        return ".webp"
    if head[:4] == b"RIFF" and head[8:12] == b"AVI ":
        return ".avi"
    if head[:4] == b"\x1a\x45\xdf\xa3":
        if b"\x42\x82\x84webm" in head:
            return ".webm"
        if b"\x42\x82\x88matroska" in head:
            return ".mkv"
    if head[4:8] == b"ftyp" and len(head) >= 16 and 16 <= int.from_bytes(head[:4], "big"):
        brand = head[8:12]
        if brand == b"qt  ":
            return ".mov"
        if brand in {b"isom", b"iso2", b"iso5", b"iso6", b"mp41", b"mp42", b"avc1", b"M4V ", b"dash"}:
            return ".mp4"
    raise ArchiveError("unsupported_magic_bytes")


def upgraded_url(url, config):
    host = urlsplit(url).hostname or ""
    for domain, rule in config.cdn_rules.items():
        if host == domain or host.endswith("." + domain):
            return (upgrade_ecom_image_url(url) if rule == "ecom" else to_orig_image_url(url)) or url
    return url


def attachment_urls(post, config):
    if post.media_type == "video":
        return list(dict.fromkeys(url for url in post.video_urls if url.lower().startswith(("https://", "http://"))))[:1]
    photos = post.image_urls or ([post.cover_url] if post.cover_url else [])
    return list(dict.fromkeys(photos))[:config.max_media_per_post]


def media_context(post):
    return {"source_url": safe_url(post.source_url), "platform": post.platform, "post_id": post.post_id,
            "title": post.title, "author": post.author, "hook": post.hook_line, "hashtags": post.hashtags,
            "reuse_license": post.reuse_license, "traffic": post.traffic, "commerce": post.platform in COMMERCE_PLATFORMS}


async def request_headers(engine, source, target):
    parts = urlsplit(target)
    source_parts = urlsplit(source)
    same_site = origin(source) == origin(target)
    referer = safe_url(source) if same_site else f"{source_parts.scheme}://{source_parts.netloc}/"
    headers = {"User-Agent": USER_AGENT, "Referer": referer}
    probe = engine.settings.auth_probe_url
    if probe and same_site and origin(probe) == origin(target):
        values = []
        for cookie in await engine.browser_cookies():
            host = parts.hostname
            domain = cookie["domain"].lower()
            path = cookie["path"]
            request_path = parts.path or "/"
            if host != domain.lstrip(".") and not (domain.startswith(".") and host.endswith(domain)):
                continue
            if (not (request_path == path or request_path.startswith(path.rstrip("/") + "/"))
                    or (cookie.get("secure") and parts.scheme != "https")):
                continue
            expires = cookie.get("expires", -1)
            if expires > 0 and expires <= datetime.now(timezone.utc).timestamp():
                continue
            values.append((len(path), cookie["name"] + "=" + cookie["value"]))
        if values:
            headers["Cookie"] = "; ".join(v for _, v in sorted(values, reverse=True))
    return headers


async def download(engine, policy, config, original, post, staging):
    upgraded = upgraded_url(original, config)
    for start in dict.fromkeys((upgraded, original)):
        target = start
        for _ in range(6):
            web_url(target)
            headers = await request_headers(engine, post.source_url, target)
            async with policy.media_slot(target), engine.stream(target, headers=headers, follow_redirects=False) as response:
                terminal = status_outcome(response.status_code, response.headers)
                if terminal and terminal[0] in {"AUTH_REQUIRED", "BLOCKED"}:
                    raise CrawlBlocked(*terminal, response.headers.get("retry-after"))
                if response.is_redirect and response.headers.get("location"):
                    target = urljoin(target, response.headers["location"])
                    continue
                if response.status_code in (404, 410) and start != original:
                    break
                if not response.is_success:
                    raise ArchiveError(f"attachment_http_{response.status_code}")
                mime = response.headers.get("content-type", "").partition(";")[0].strip().lower()
                if mime in {"text/html", "application/xhtml+xml"}:
                    from .omnicrawler.classifier import classify
                    from selectolax.lexbor import LexborHTMLParser
                    body = bytearray()
                    async for chunk in response.aiter_bytes(8192):
                        body.extend(chunk)
                        if len(body) >= 65536:
                            break
                    outcome, reason = classify(LexborHTMLParser(bytes(body)), target, 100, 0.12)
                    if outcome in {"BLOCKED", "AUTH_REQUIRED"}:
                        raise CrawlBlocked(outcome, reason)
                    if start != original:
                        break
                    raise ArchiveError("attachment_html")
                available = shutil.disk_usage(staging).free
                if available <= 0:
                    raise DiskQuota("disk_quota")
                size = response.headers.get("content-length", "")
                if size.isdecimal() and int(size) > config.max_file_bytes:
                    raise ArchiveError("file_size_limit")
                if size.isdecimal() and int(size) > available:
                    raise DiskQuota("disk_quota")
                path = None
                try:
                    digest = sha256()
                    head = bytearray()
                    count = 0
                    if post.media_type == "video":
                        output = NamedTemporaryFile(dir=staging, suffix=".part", delete=False)
                        path = Path(output.name)
                    else:
                        output = None
                    image_bytes = bytearray()
                    try:
                        async for chunk in response.aiter_bytes(65536):
                            count += len(chunk)
                            if count > config.max_file_bytes:
                                raise ArchiveError("file_size_limit")
                            if output and count > available:
                                raise DiskQuota("disk_quota")
                            if len(head) < 256:
                                head.extend(chunk[:256 - len(head)])
                            digest.update(chunk)
                            if output:
                                output.write(chunk)
                            else:
                                image_bytes.extend(chunk)
                    finally:
                        if output:
                            output.close()
                    ext = magic_extension(bytes(head))
                    image = ext in {".jpg", ".png", ".webp"}
                    if (mime.startswith("image/") and not image) or (mime.startswith("video/") and image):
                        raise ArchiveError("media_type_mismatch")
                    if image == (post.media_type == "video"):
                        raise ArchiveError("candidate_media_type_mismatch")
                    payload = image_bytes
                    if path:
                        payload = path.with_suffix(ext)
                        os.replace(path, payload)
                    return payload, {"sha256": digest.hexdigest(), "size_bytes": count, "media_url": safe_url(original),
                                     "final_url": safe_url(target), "content_type": mime, "verified_extension": ext}
                finally:
                    if path:
                        path.unlink(missing_ok=True)
        else:
            raise ArchiveError("attachment_redirect_limit")
    raise ArchiveError("attachment_not_found")
