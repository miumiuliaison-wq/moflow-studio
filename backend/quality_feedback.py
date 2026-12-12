"""Persist observable engagement samples and per-account publishing feedback."""
from contextlib import closing
import json
import sqlite3

from .viral_ranker import COMMERCE_PLATFORMS, observed_counts


def open_signals(folder):
    folder.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(folder / "signals.sqlite")
    conn.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS snapshots (
            platform TEXT, post_id TEXT, stamp REAL, counts TEXT,
            PRIMARY KEY(platform,post_id)
        );
        CREATE TABLE IF NOT EXISTS references_seen (
            account TEXT, platform TEXT, post_id TEXT, tags TEXT,
            PRIMARY KEY(account,platform,post_id)
        );
        CREATE TABLE IF NOT EXISTS published_feedback (
            account TEXT, platform TEXT, post_id TEXT, stamp REAL, payload TEXT,
            PRIMARY KEY(account,platform,post_id)
        );
    """)
    return conn


def prepare_samples(conn, posts, config, at, fresh):
    for post in posts:
        current = observed_counts(post.stats)
        category = "commerce" if post.platform in COMMERCE_PLATFORMS else "default"
        weights = config.weights.get(post.platform, config.weights[category])
        observed = current.keys() & weights.keys()
        if not observed or (post.platform, post.post_id) not in fresh:
            continue
        previous = conn.execute("SELECT stamp,counts FROM snapshots WHERE platform=? AND post_id=?",
                                (post.platform, post.post_id)).fetchone()
        if previous and at - previous[0] >= 300:
            counts = json.loads(previous[1])
            if observed == counts.keys() & weights.keys() and all(current[k] >= counts[k] for k in observed):
                post.series = [
                    {"ts": time, "weighted": sum(values[k] * weights[k] for k in observed)}
                    for time, values in ((previous[0], counts), (at, current))
                ]
        if not previous or at - previous[0] >= 300:
            conn.execute("INSERT OR REPLACE INTO snapshots VALUES (?,?,?,?)",
                         (post.platform, post.post_id, at, json.dumps(current)))


def tags_for_feedback(conn, account):
    weights = {}
    records = conn.execute("""
        SELECT r.tags,f.payload FROM published_feedback f JOIN references_seen r
        ON r.account=f.account AND r.platform=json_extract(f.payload,'$.reference_platform')
        AND r.post_id=json_extract(f.payload,'$.reference_post_id') WHERE f.account=?
        ORDER BY f.stamp DESC LIMIT 200
    """, (account,))
    for tags, payload in records:
        row = json.loads(payload)
        views = row["views"]
        engagements = row["engagements"]
        completion = row["completion_rate"]
        if views is None or views < 500:
            continue
        if ((completion is not None and completion >= 0.65)
                or (engagements is not None and engagements / views >= 0.08)):
            for tag in json.loads(tags):
                weights[tag] = min(4, weights.get(tag, 0) + 1)
    return weights


def save_feedback(folder, feedback):
    with closing(open_signals(folder)) as conn, conn:
        if not conn.execute("SELECT 1 FROM references_seen WHERE account=? AND platform=? AND post_id=?",
                            (feedback.account_id, feedback.reference_platform, feedback.reference_post_id)).fetchone():
            raise ValueError("该账号没有对应的已入库采集参考")
        updated = conn.execute("""
            INSERT INTO published_feedback VALUES (?,?,?,?,?)
            ON CONFLICT(account,platform,post_id) DO UPDATE SET stamp=excluded.stamp,payload=excluded.payload
            WHERE excluded.stamp>=published_feedback.stamp
        """, (feedback.account_id, feedback.platform, feedback.post_id,
              feedback.observed_at.timestamp(), feedback.model_dump_json()))
        return bool(updated.rowcount)
