"""Durable crawl and media decisions for one theme run."""
from contextlib import contextmanager
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import json
import re
import sqlite3
import time
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from .omnicrawler.config import web_url

TRACKERS = {"spm", "fbclid", "gclid", "dclid", "msclkid", "igshid", "_ga"}
SIGNED = re.compile(r"(?:sig(?:nature)?|.*token|auth_key|expires?|x-amz-.+|x-goog-.+)", re.I)


def url_key(url: str) -> str:
    parts = urlsplit(web_url(url))
    host = (parts.hostname or "").encode("idna").decode("ascii").lower().rstrip(".")
    if ":" in host:
        host = "[" + host + "]"
    if parts.port and parts.port != (443 if parts.scheme == "https" else 80):
        host += f":{parts.port}"
    query = parse_qsl(parts.query, keep_blank_values=True)
    names = [k.casefold() for k, _ in query]
    if any(SIGNED.fullmatch(key) for key in names) or len(names) != len(set(names)):
        raw = parts.query
    else:
        raw = urlencode(sorted((k, v) for k, v in query if k.casefold() not in TRACKERS
                               and not k.casefold().startswith("utm_")))
    return urlunsplit((parts.scheme, host, parts.path or "/", raw, ""))


def path_template(url: str) -> str:
    parts = urlsplit(url)
    path = re.sub(r"\d+|(?i:[a-f0-9]{16,})(?=[/.]|$)", "{}", parts.path)
    return parts.netloc + path.rstrip("/")


def retry_at(value: str | None) -> float:
    if not value:
        return 0
    try:
        seconds = int(value)
    except ValueError:
        try:
            date = parsedate_to_datetime(value)
            return date.replace(tzinfo=date.tzinfo or timezone.utc).timestamp()
        except (TypeError, ValueError, OverflowError):
            return 0
    return datetime.now(timezone.utc).timestamp() + max(0, seconds)


@contextmanager
def workspace_lock(path, *, blocking=False):
    """OS lock releases even if the worker exits between SQLite commits."""
    import os

    with path.open("a+b") as stream:
        stream.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_LOCK if blocking else msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream, fcntl.LOCK_EX if blocking else fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ValueError("工作区已有采集任务在运行") from exc
        yield


class CrawlQueue:
    def __init__(self, path):
        self.conn = sqlite3.connect(path)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript("""
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS pages (
                key TEXT PRIMARY KEY, url TEXT NOT NULL, site TEXT NOT NULL, template TEXT NOT NULL,
                depth INTEGER NOT NULL, state TEXT NOT NULL DEFAULT 'pending', attempts INTEGER NOT NULL DEFAULT 0,
                ready REAL NOT NULL DEFAULT 0, outcome TEXT NOT NULL DEFAULT '', reason TEXT NOT NULL DEFAULT '',
                route TEXT NOT NULL DEFAULT '', fallback TEXT NOT NULL DEFAULT '', network TEXT NOT NULL DEFAULT '[]'
            );
            CREATE TABLE IF NOT EXISTS candidates (
                platform TEXT NOT NULL, post_id TEXT NOT NULL, page_key TEXT NOT NULL, post TEXT NOT NULL,
                PRIMARY KEY(platform, post_id)
            );
            CREATE TABLE IF NOT EXISTS media (
                platform TEXT NOT NULL, post_id TEXT NOT NULL, url TEXT NOT NULL, result TEXT NOT NULL,
                PRIMARY KEY(platform, post_id, url)
            );
            CREATE TABLE IF NOT EXISTS posts_done (
                platform TEXT NOT NULL, post_id TEXT NOT NULL, PRIMARY KEY(platform, post_id)
            );
        """)

    def recover(self, resume_blocked=False):
        with self.conn:
            self.conn.execute("UPDATE pages SET state='pending',attempts=max(0,attempts-1) WHERE state='running'")
            if resume_blocked:
                self.conn.execute("UPDATE pages SET state='pending',attempts=0 WHERE state='blocked' AND ready<=?",
                                  (time.time(),))

    def enqueue(self, url, depth, config):
        key = url_key(url)
        parts = urlsplit(key)
        site = parts.scheme + "://" + parts.netloc
        template = path_template(key)
        if depth > config.max_depth:
            return False
        row = self.conn.execute("SELECT count(*),sum(template=?) FROM pages", (template,)).fetchone()
        if row[0] >= config.max_pages or (row[1] or 0) >= config.max_path_pages:
            return False
        cursor = self.conn.execute(
            "INSERT OR IGNORE INTO pages(key,url,site,template,depth) VALUES (?,?,?,?,?)",
            (key, url, site, template, depth),
        )
        return cursor.rowcount > 0

    def claim(self, *, profiles_only=False):
        with self.conn:
            return self.conn.execute("""
                UPDATE pages SET state='running',attempts=attempts+1 WHERE key=(
                    SELECT p.key FROM pages p WHERE p.state='pending' AND p.ready<=?
                      AND (NOT ? OR p.url LIKE 'https://www.douyin.com/user/%')
                      AND NOT EXISTS(SELECT 1 FROM pages b WHERE b.state='blocked' AND b.site=p.site)
                    ORDER BY p.depth,p.rowid LIMIT 1
                ) RETURNING *
            """, (time.time(), profiles_only)).fetchone()

    def finish(self, row, state, outcome, reason="", route="", fallback="", network=(), ready=0):
        self.conn.execute(
            "UPDATE pages SET state=?,outcome=?,reason=?,route=?,fallback=?,network=?,ready=? WHERE key=?",
            (state, outcome, reason, route, fallback, json.dumps(network, ensure_ascii=False), ready, row["key"]),
        )

    def save_media(self, post, url, result):
        with self.conn:
            self.conn.execute("INSERT OR REPLACE INTO media VALUES (?,?,?,?)",
                              (post.platform, post.post_id, url, json.dumps(result, ensure_ascii=False)))

    def media_result(self, post, url):
        row = self.conn.execute("SELECT result FROM media WHERE platform=? AND post_id=? AND url=?",
                                (post.platform, post.post_id, url)).fetchone()
        return json.loads(row[0]) if row else None
