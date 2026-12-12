"""Map public page metadata and existing site parsers to CrawledPost."""
import hashlib
import json
from urllib.parse import unquote, urljoin, urlsplit

from selectolax.lexbor import LexborHTMLParser

from .booth_crawler import parse_booth_item_json
from .omnicrawler.config import origin
from .quality_queue import url_key
from .viral_ranker import CrawledPost, _age_days, observed_counts
from .xhs_crawler import _extract_initial_state, parse_note_dict


def objects(value):
    stack = [value]
    for _ in range(20000):
        if not stack:
            break
        node = stack.pop()
        if isinstance(node, dict):
            yield node
            stack.extend(reversed(list(node.values())))
        elif isinstance(node, list):
            stack.extend(reversed(node))


def url_list(value, base):
    items = value if isinstance(value, list) else [value]
    urls = []
    for item in items[:40]:
        if isinstance(item, dict):
            item = item.get("contentUrl") or item.get("url")
        if isinstance(item, str) and item.strip():
            url = urljoin(base, item)
            try:
                url_key(url)
            except ValueError:
                continue
            urls.append(url)
    return list(dict.fromkeys(urls))


def published(value):
    if not value:
        return 0
    import time
    now = time.time()
    age = _age_days(value, now)
    return round(now - age * 86400) if age is not None and 0 < age < now / 86400 else 0


def recognized_license(value):
    if not isinstance(value, str):
        return ""
    parts = urlsplit(value)
    if parts.hostname not in {"creativecommons.org", "www.creativecommons.org"}:
        return ""
    path = parts.path.rstrip("/")
    if path in {"/publicdomain/zero/1.0", "/publicdomain/mark/1.0"} or (
        path.split("/")[:3] in [["", "licenses", "by"], ["", "licenses", "by-sa"]]
        and len(path.split("/")) == 4
    ):
        return "https://creativecommons.org" + path + "/"
    return ""


def structured_post(node, page, platform, meta):
    kind = node.get("@type")
    if not isinstance(kind, str):
        return None
    if kind not in {"Product", "VideoObject", "ImageObject", "Article", "BlogPosting",
                    "SocialMediaPosting", "NewsArticle", "Photograph"}:
        return None
    source = (url_list(node.get("url") or meta.get("og:url"), page.url) or [page.url])[0]
    if origin(source) != origin(page.url):
        source = page.url
    video = url_list(node.get("contentUrl"), source) if kind == "VideoObject" else []
    video += url_list(meta.get("og:video:secure_url") or meta.get("og:video"), source)
    image_data = (node if kind in {"ImageObject", "Photograph"} else node.get("image")) or meta.get("og:image")
    images = url_list(image_data, source)
    if not (video or images):
        return None
    license_fields = [recognized_license(n.get("license")) for n in
                      (image_data if isinstance(image_data, list) else [image_data]) if isinstance(n, dict)]
    license_value = recognized_license(node.get("license")) if kind in {"ImageObject", "Photograph", "VideoObject"} else ""
    if not video and len(license_fields) == len(images) and all(license_fields) and len(set(license_fields)) == 1:
        license_value = license_fields[0]
    author = node.get("author") or node.get("brand") or {}
    if not isinstance(author, dict):
        author = {"name": author} if isinstance(author, str) else {}
    stat_inputs = node.copy()
    if kind == "Product" and isinstance(node.get("aggregateRating"), dict):
        stat_inputs.update(node["aggregateRating"])
    interactions = node.get("interactionStatistic", [])
    for interaction in interactions if isinstance(interactions, list) else [interactions]:
        if not isinstance(interaction, dict):
            continue
        action = interaction.get("interactionType")
        if isinstance(action, dict):
            action = action.get("@type")
        keys = {"LikeAction": "like", "CommentAction": "comment", "ShareAction": "share",
                "WatchAction": "views", "ViewAction": "views", "FollowAction": "followers",
                "BuyAction": "sales", "BookmarkAction": "collect"}
        key = keys.get(str(action).rsplit("/", 1)[-1])
        if key:
            stat_inputs[key] = interaction.get("userInteractionCount")
    post_id = hashlib.sha256(url_key(source).encode()).hexdigest()[:24]
    return CrawledPost(platform=platform, post_id=post_id, source_url=source,
                       title=str(node.get("headline") or node.get("name") or meta.get("og:title") or "")[:400],
                       caption_full=str(node.get("articleBody") or node.get("description") or
                                        meta.get("og:description") or "")[:16000],
                       media_type="video" if video else "carousel" if len(images) > 1 else "image",
                       author=str(author.get("name") or ""), author_id=str(author.get("identifier") or author.get("url") or ""),
                       published_ts=published(node.get("datePublished") or node.get("uploadDate")
                                              or meta.get("article:published_time")),
                       stats=observed_counts(stat_inputs | {k: v for k, v in author.items() if k in {"followers", "followerCount"}}),
                       reuse_license=license_value, cover_url=images[0] if images else "",
                       video_urls=video, image_urls=images)


def platform_posts(platform, page, payloads):
    from .bili_crawler import parse_bili_opus_items
    from .kuaishou_crawler import normalize_kuaishou_graphql
    from .x_crawler import parse_fxtwitter_payload

    durl = []
    if platform == "bilibili":
        for payload in payloads:
            data = payload.get("data") if isinstance(payload, dict) else None
            files = data.get("durl") if isinstance(data, dict) else None
            if isinstance(files, list) and len(files) == 1:
                durl = url_list(files, page.url)
                break
    for payload in payloads:
        if platform == "bilibili" and isinstance(payload, dict) and isinstance(payload.get("data"), dict):
            raw_items = payload["data"].get("items")
            if isinstance(raw_items, list):
                original = {"opus_" + str(item.get("opus_id")): item for item in raw_items if isinstance(item, dict)}
                for post in parse_bili_opus_items({"data": {"items": list(original.values())}}):
                    item = original[post.post_id]
                    post.stats = observed_counts(item.get("stat") or {})
                    post.published_ts = published(item.get("pub_ts") or item.get("pubdate"))
                    yield post
        if platform == "kuaishou":
            raw = {str(node["photo"].get("id")): node for node in objects(payload)
                   if isinstance(node.get("photo"), dict)}
            for post in normalize_kuaishou_graphql(payload):
                node = raw[post.post_id]
                post.stats = observed_counts(node["photo"] | (node.get("author") or {}))
                yield post
        if platform == "booth" and isinstance(payload, dict) and isinstance(payload.get("images"), list):
            item = parse_booth_item_json(payload)
            if item and item.image_urls:
                yield CrawledPost(platform=platform, post_id=item.item_id, title=item.name,
                                  caption_full=item.description, hashtags=item.tags, media_type="image",
                                  author=item.shop_name, author_id=item.shop_url, source_url=item.item_url,
                                  image_urls=item.image_urls, stats=observed_counts(payload))
        if platform == "x" and isinstance(payload, dict) and isinstance(payload.get("tweet"), dict):
            items = parse_fxtwitter_payload(payload)
            if items:
                first = items[0]
                yield CrawledPost(platform=platform, post_id=first.tweet_id, title=first.text[:160],
                                  caption_full=first.text, author=first.author, source_url=first.tweet_url,
                                  published_ts=published(first.created_at), stats=observed_counts(payload["tweet"]),
                                  media_type="video" if any(i.media_type == "video" for i in items) else "image",
                                  video_urls=[i.url for i in items if i.media_type == "video"],
                                  image_urls=[i.url for i in items if i.media_type == "image"])
        if platform not in {"xhs", "douyin", "bilibili"}:
            continue
        for node in objects(payload):
            if platform == "xhs" and ("noteId" in node or "note_id" in node or "interactInfo" in node):
                try:
                    item = parse_note_dict(node)
                except (TypeError, AttributeError, ValueError):
                    continue
                if item and (item.video_url or item.image_urls):
                    yield CrawledPost(platform=platform, post_id=item.note_id, title=item.title,
                                      caption_full=item.desc, hashtags=item.tags, author=item.author,
                                      author_id=item.author_id, source_url=item.note_url, media_type=item.media_type,
                                      video_urls=[item.video_url] if item.video_url else [], image_urls=item.image_urls,
                                      published_ts=published(node.get("time") or node.get("publishTime")),
                                      stats=observed_counts((node.get("interactInfo") or node.get("interact_info") or {})
                                                            | (node.get("user") or {})))
            elif platform == "douyin" and ("aweme_id" in node or "awemeId" in node):
                post_id = str(node.get("aweme_id") or node["awemeId"])
                author = node.get("author") or {}
                if not isinstance(author, dict):
                    continue
                from .platform import quality_profile_url
                sec_uid = author.get("sec_uid") or author.get("secUid")
                video_data = node.get("video") or {}
                address = video_data.get("play_addr") or video_data.get("playAddr") or {}
                videos = url_list(address.get("url_list") or address.get("urlList"), page.url)
                images = []
                for image in node.get("images") or []:
                    if isinstance(image, dict):
                        images.extend(url_list(image.get("url_list") or image.get("urlList"), page.url)[:1])
                if videos or images:
                    title = str(node.get("desc") or "")
                    yield CrawledPost(platform=platform, post_id=post_id, title=title[:160], caption_full=title,
                                      author=str(author.get("nickname") or ""),
                                      author_id=str(sec_uid or author.get("uid") or ""),
                                      author_profile=quality_profile_url(sec_uid), author_gender=author.get("gender"),
                                      source_url=f"https://www.douyin.com/{'video' if videos else 'note'}/{post_id}",
                                      media_type="video" if videos else "carousel", video_urls=videos, image_urls=images,
                                      published_ts=published(node.get("create_time") or node.get("createTime")),
                                      stats=observed_counts((node.get("statistics") or node.get("stats") or {}) | author))
            elif platform == "bilibili" and node.get("bvid") and isinstance(node.get("stat"), dict):
                bvid = str(node["bvid"])
                owner = node.get("owner") or {}
                videos = url_list(node.get("contentUrl"), page.url)
                if not videos and ("/video/" + bvid) in urlsplit(page.url).path:
                    videos = durl
                yield CrawledPost(platform=platform, post_id=bvid, title=str(node.get("title") or ""),
                                  caption_full=str(node.get("desc") or ""), author=str(owner.get("name") or ""),
                                  author_id=str(owner.get("mid") or ""), source_url=f"https://www.bilibili.com/video/{bvid}",
                                  media_type="video", video_urls=videos, cover_url=str(node.get("pic") or ""),
                                  published_ts=published(node.get("pubdate")), stats=observed_counts(node["stat"] | owner))


def extract_posts(page, platform):
    payloads = [page.data, *page.payloads]
    meta = {}
    if page.html:
        tree = LexborHTMLParser(page.html)
        for node in tree.css("meta[content]"):
            attrs = node.attributes
            key = attrs.get("property") or attrs.get("name")
            if key:
                meta[key] = attrs["content"]
        for node in tree.css('script[type="application/ld+json"], script[type="application/json"], #RENDER_DATA')[:50]:
            value = node.text()
            try:
                payloads.append(json.loads(unquote(value) if node.attributes.get("id") == "RENDER_DATA" else value))
            except (ValueError, TypeError, RecursionError):
                continue
        if platform == "xhs":
            payloads.append(_extract_initial_state(page.html))
        for name in ("window.__INITIAL_STATE__=", "window.__playinfo__="):
            _, separator, tail = page.html.partition(name)
            if separator:
                try:
                    payloads.append(json.JSONDecoder().raw_decode(tail.lstrip())[0])
                except (ValueError, RecursionError):
                    pass

    # Parsers consume public data already returned by the page, with no extra platform API call.
    native = list(platform_posts(platform, page, payloads))
    by_id = {post.post_id: post for post in native}
    for payload in payloads:
        for node in objects(payload):
            post = structured_post(node, page, platform, meta)
            if not post:
                continue
            matching = next((p for p in native if urlsplit(p.source_url).path == urlsplit(post.source_url).path), None)
            if matching:
                matching.video_urls = matching.video_urls or post.video_urls
                matching.image_urls = matching.image_urls or post.image_urls
                matching.reuse_license = matching.reuse_license or post.reuse_license
                matching.stats = post.stats | matching.stats
                matching.cover_url = matching.cover_url or post.cover_url
            else:
                old = by_id.get(post.post_id)
                if old is None or (not old.stats and post.stats):
                    by_id[post.post_id] = post
    for post in by_id.values():
        if post.image_urls and not post.cover_url:
            post.cover_url = post.image_urls[0]
    return [p for p in by_id.values() if p.image_urls or p.video_urls or p.cover_url]
