"""SQLite Incremental Media Index & Thumbnail Cache for Moflow Asset Explorer.

Indexes all local crawled assets (`data/library/`) and AI-synthesized outputs (`data/outputs/`),
merges provenance from `generated_videos_registry.json`, `framing_index.json`, and
`crawl_manifest.json`, and serves fast cached WebP thumbnails for smooth Eagle-style browsing.
"""
from __future__ import annotations

import hashlib
import json
import os
from uuid import uuid4
import sqlite3
import subprocess
import threading
from datetime import datetime, timezone
from tempfile import NamedTemporaryFile
import time
from pathlib import Path
from typing import Any

import cv2
from PIL import Image

from .framing_classifier import IMAGE_EXTS, VIDEO_EXTS
from .explorer_files import ExplorerFiles

ALL_EXTS = IMAGE_EXTS | VIDEO_EXTS
VIRAL_SQL = """CASE WHEN json_valid(meta_json) THEN CAST(COALESCE(
    json_extract(meta_json, '$.traffic.score'), json_extract(meta_json, '$.viral_score')) AS REAL) END"""


def _today_start() -> float:
    return datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()

CATEGORY_LABELS_ZH: dict[str, str] = {
    "dances": "舞蹈动作",
    "scenes": "空镜场景",
    "showcases": "穿搭展示",
    "creators": "博主全量",
    "crawled": "全网/电商抓取",
    "characters": "人物锚点",
    "outfits": "服装参考",
    "x_media": "X/Twitter",
    "outputs_video": "合成视频",
    "outputs_image": "合成图片",
    "other": "其他素材",
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _asset_id(rel_posix: str) -> str:
    return hashlib.sha1(rel_posix.lower().encode("utf-8")).hexdigest()[:16]


_SCAN_LOCKS: dict[Path, Any] = {}


class ExplorerStore(ExplorerFiles):
    """Thread-safe local SQLite asset index + WebP thumbnail cache."""

    def __init__(self, root: Path | str | None = None):
        self.root = Path(root).resolve() if root else Path(__file__).resolve().parent.parent
        self.data_dir = self.root / "data"
        self.library_dir = self.data_dir / "library"
        self.outputs_dir = self.data_dir / "outputs"
        self.thumbs_dir = self.data_dir / "cache" / "thumbs"
        self.db_path = self.data_dir / "explorer_index.sqlite"

        self.library_dir.mkdir(parents=True, exist_ok=True)
        self.outputs_dir.mkdir(parents=True, exist_ok=True)
        self.thumbs_dir.mkdir(parents=True, exist_ok=True)

        self._lock = threading.RLock()
        self._scan_lock = _SCAN_LOCKS.setdefault(self.root, threading.RLock())
        self._manifest_cache = {}
        self._thumb_locks = [threading.Lock() for _ in range(16)]
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_db()

    def _init_db(self) -> None:
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS explorer_assets (
                    id TEXT PRIMARY KEY,
                    rel_path TEXT UNIQUE NOT NULL,
                    abs_path TEXT NOT NULL,
                    filename TEXT NOT NULL,
                    source TEXT NOT NULL,
                    category TEXT NOT NULL,
                    subfolder TEXT NOT NULL DEFAULT '',
                    media_type TEXT NOT NULL,
                    size_bytes INTEGER NOT NULL DEFAULT 0,
                    mtime REAL NOT NULL DEFAULT 0,
                    width INTEGER NOT NULL DEFAULT 0,
                    height INTEGER NOT NULL DEFAULT 0,
                    duration REAL NOT NULL DEFAULT 0,
                    framing_label TEXT NOT NULL DEFAULT '',
                    framing_subtag TEXT NOT NULL DEFAULT '',
                    framing_confidence REAL NOT NULL DEFAULT 0,
                    starred INTEGER NOT NULL DEFAULT 0,
                    tags_json TEXT NOT NULL DEFAULT '[]',
                    meta_json TEXT NOT NULL DEFAULT '{}',
                    updated_at TEXT NOT NULL
                )
                """
            )
            self._conn.execute("CREATE TABLE IF NOT EXISTS explorer_undo (token TEXT PRIMARY KEY, actions TEXT NOT NULL)")
            self._conn.execute("CREATE INDEX IF NOT EXISTS idx_exp_source ON explorer_assets(source)")
            self._conn.execute("CREATE INDEX IF NOT EXISTS idx_exp_category ON explorer_assets(category)")
            self._conn.execute("CREATE INDEX IF NOT EXISTS idx_exp_framing ON explorer_assets(framing_label)")
            self._conn.execute("CREATE INDEX IF NOT EXISTS idx_exp_media ON explorer_assets(media_type)")
            if "added_at" not in {row[1] for row in self._conn.execute("PRAGMA table_info(explorer_assets)")}:
                self._conn.execute("ALTER TABLE explorer_assets ADD COLUMN added_at REAL NOT NULL DEFAULT 0")
                self._conn.execute("UPDATE explorer_assets SET added_at=mtime")
            self._conn.execute("CREATE INDEX IF NOT EXISTS idx_exp_category_folder ON explorer_assets(category,subfolder,mtime DESC)")
            self._conn.execute("CREATE INDEX IF NOT EXISTS idx_exp_added ON explorer_assets(added_at)")
            self._conn.execute("CREATE INDEX IF NOT EXISTS idx_exp_pixels ON explorer_assets((width*height) DESC)")
            self._conn.execute(f"CREATE INDEX IF NOT EXISTS idx_exp_viral ON explorer_assets(({VIRAL_SQL}) DESC)")
            self._conn.commit()

    def quality_fingerprints(self):
        with self._lock:
            rows = self._conn.execute("""SELECT json_extract(meta_json, '$.sha256'),
                json_extract(meta_json, '$.quality.dhash') FROM explorer_assets
                WHERE CASE WHEN json_valid(meta_json) THEN json_extract(meta_json, '$.quality.dhash') END <> ''""")
            return {digest: int(value, 16) for digest, value in rows if digest and isinstance(value, str)
                    and len(value) == 16 and all(ch in "0123456789abcdef" for ch in value.lower())}

    def index_quality_asset(self, path: Path, qc: dict[str, Any], context: dict[str, Any]) -> str:
        rel, source, category, folder = self._classify_path(path)
        stat = path.stat()
        media_type = "video" if path.suffix in VIDEO_EXTS else "image"
        with self._scan_lock, self._lock, self._conn:
            previous = self._conn.execute("SELECT id,meta_json,tags_json FROM explorer_assets WHERE rel_path=?",
                                          (rel,)).fetchone()
            asset_id = previous["id"] if previous else self._fresh_asset_id(rel)
            metadata = json.loads(previous["meta_json"]) if previous else {}
            tags = json.loads(previous["tags_json"]) if previous else []
            sources = metadata.get("sources", [])
            key = (context["platform"], context["post_id"], context["media_url"])
            sources = [item for item in sources if
                       (item["platform"], item["post_id"], item["media_url"]) != key]
            metadata.update(context | {"quality": qc, "sources": [*sources, context]})
            tags = list(dict.fromkeys([*tags, *context["hashtags"], *qc["style_tags"]]))
            self._conn.execute("""
                INSERT INTO explorer_assets (
                    id,rel_path,abs_path,filename,source,category,subfolder,media_type,size_bytes,mtime,
                    width,height,duration,framing_label,framing_subtag,framing_confidence,tags_json,meta_json,updated_at,added_at
                ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                ON CONFLICT(id) DO UPDATE SET
                    width=excluded.width,height=excluded.height,duration=excluded.duration,
                    framing_label=excluded.framing_label,framing_subtag=excluded.framing_subtag,
                    framing_confidence=excluded.framing_confidence,tags_json=excluded.tags_json,
                    meta_json=excluded.meta_json,mtime=excluded.mtime,size_bytes=excluded.size_bytes,
                    updated_at=excluded.updated_at
            """, (asset_id, rel, str(path.resolve()), path.name, source, category, folder, media_type,
                  stat.st_size, stat.st_mtime, qc["width"], qc["height"], qc["duration"], qc["framing_label"],
                  qc["framing_subtag"], qc["framing_confidence"], json.dumps(tags, ensure_ascii=False),
                  json.dumps(metadata, ensure_ascii=False), _now_iso(), time.time()))
        return asset_id

    def _fresh_asset_id(self, rel):
        candidate = _asset_id(rel)
        return uuid4().hex[:16] if self._conn.execute("SELECT 1 FROM explorer_assets WHERE id=?", (candidate,)).fetchone() else candidate

    def has_assets(self):
        with self._lock:
            return self._conn.execute("SELECT 1 FROM explorer_assets LIMIT 1").fetchone() is not None

    def close(self):
        with self._lock:
            self._conn.close()

    def _load_generated_registry(self) -> dict[str, dict[str, Any]]:
        """Load generated_videos_registry.json keyed by resolved lowercase absolute path."""
        reg_path = self.outputs_dir / "generated_videos_registry.json"
        if not reg_path.is_file():
            return {}
        try:
            data = json.loads(reg_path.read_text(encoding="utf-8"))
        except Exception:
            return {}
        mapping: dict[str, dict[str, Any]] = {}
        for batch in data.get("batches") or []:
            batch_meta = {
                "batch": batch.get("batch", ""),
                "script": batch.get("script", ""),
                "pipeline": batch.get("pipeline", ""),
                "batch_category": batch.get("category", ""),
            }
            for v in batch.get("videos") or []:
                p = v.get("path") or ""
                if p:
                    key = str(Path(p).resolve()).lower()
                    mapping[key] = {**batch_meta, **v}
        return mapping

    def _load_sidecar_framing(self) -> dict[str, dict[str, Any]]:
        """Read any framing_index.json or crawl_manifest.json under data/library and data/outputs."""
        mapping: dict[str, dict[str, Any]] = {}
        for base in (self.library_dir, self.outputs_dir):
            if not base.is_dir():
                continue
            for jf in base.rglob("*.json"):
                if jf.name not in {"framing_index.json", "crawl_manifest.json", "manifest.json"}:
                    continue
                try:
                    stat = jf.stat()
                    version = (stat.st_mtime_ns, stat.st_size)
                    cached = self._manifest_cache.get(jf)
                    if cached and cached[0] == version:
                        for key, info in cached[1].items():
                            mapping.setdefault(key, {}).update(info)
                        continue
                    payload = json.loads(jf.read_text(encoding="utf-8"))
                    entries = payload if isinstance(payload, list) else payload.get("items", [])
                    parsed = {}
                    for item in entries or []:
                        if not isinstance(item, dict):
                            continue
                        value = item.get("organized_path") or item.get("file_path") or item.get("path")
                        if not isinstance(value, str) or not value:
                            continue
                        p = Path(value)
                        key = str((p if p.is_absolute() else jf.parent / p).resolve()).lower()
                        meta = item.get("meta") if isinstance(item.get("meta"), dict) else {}
                        parsed[key] = {
                            "framing_label": item.get("framing_label") or item.get("label") or "",
                            "framing_subtag": item.get("framing_subtag") or item.get("subtag") or "",
                            "framing_confidence": float(item.get("framing_confidence") or item.get("confidence") or 0),
                            "platform": item.get("platform") or meta.get("platform") or "",
                            "source_url": item.get("source_url") or meta.get("source_url") or "",
                            "width": int(item.get("width") or 0), "height": int(item.get("height") or 0),
                            "duration": float(item.get("duration") or 0),
                            "viral_score": item.get("viral_score", meta.get("viral_score")),
                            "traffic": item.get("traffic", meta.get("traffic")),
                        }
                    for key, info in parsed.items():
                        present = {field: value for field, value in info.items()
                                   if value is not None and (value or field == "viral_score")}
                        mapping.setdefault(key, {}).update(present)
                        parsed[key] = present
                    self._manifest_cache[jf] = (version, parsed)
                except (OSError, ValueError, TypeError, AttributeError):
                    continue
        return mapping

    def _classify_path(self, path: Path, *, checked: bool = False) -> tuple[str, str, str, str]:
        """Return (rel_posix, source, category, subfolder)."""
        rel = path.relative_to(self.data_dir) if checked else path.resolve().relative_to(self.data_dir.resolve())
        rel_posix = rel.as_posix()
        parts = rel.parts
        media_type = "video" if path.suffix.lower() in VIDEO_EXTS else "image"

        if parts[0] == "outputs":
            source = "generated"
            category = "outputs_video" if media_type == "video" else "outputs_image"
            subfolder = parts[1] if len(parts) > 2 else "root"
        else:
            source = "crawled"
            top = parts[1] if len(parts) > 2 else "other"
            category = top if top in CATEGORY_LABELS_ZH else "other"
            subfolder = "/".join(parts[2:-1]) if len(parts) > 3 else ""
        return rel_posix, source, category, subfolder

    def _quick_dims(self, path: Path, media_type: str) -> tuple[int, int, float]:
        if media_type == "image":
            try:
                with Image.open(path) as im:
                    return int(im.width), int(im.height), 0.0
            except Exception:
                return 0, 0, 0.0
        try:
            cap = cv2.VideoCapture(str(path))
            if not cap.isOpened():
                return 0, 0, 0.0
            w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
            h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
            frames = float(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            fps = float(cap.get(cv2.CAP_PROP_FPS) or 0)
            cap.release()
            dur = round(frames / fps, 2) if frames > 0 and fps > 0 else 0.0
            return w, h, dur
        except Exception:
            return 0, 0, 0.0

    def scan_workspace(self) -> dict[str, int]:
        """Incrementally index all media files under data/library and data/outputs."""
        with self._scan_lock:
            return self._scan_workspace()

    def _scan_workspace(self):
        reg = self._load_generated_registry()
        sidecars = self._load_sidecar_framing()

        with self._lock:
            existing = {
                row["rel_path"]: (row["id"], row["mtime"], row["size_bytes"], row["framing_label"], row["viral_score"])
                for row in self._conn.execute(f"SELECT id, rel_path, mtime, size_bytes, framing_label, ({VIRAL_SQL}) viral_score FROM explorer_assets")
            }

        occupied_ids = {value[0] for value in existing.values()}
        seen_rels: set[str] = set()
        added = 0
        updated = 0
        now_s = _now_iso()
        added_at = time.time()
        score_updates = []

        to_upsert: list[tuple[Any, ...]] = []
        for base in (self.library_dir, self.outputs_dir):
            if not base.is_dir():
                continue
            for p in base.rglob("*"):
                if not p.is_file() or p.suffix.lower() not in ALL_EXTS:
                    continue
                if any(part.startswith("_filtered_out") or part == ".git" for part in p.parts):
                    continue
                try:
                    st = p.stat()
                except OSError:
                    continue
                if not st.st_size:
                    continue

                try:
                    rel_posix, source, category, subfolder = self._classify_path(p)
                except (ValueError, OSError):
                    continue
                seen_rels.add(rel_posix)
                abs_key = str(p.resolve()).lower()
                sc = sidecars.get(abs_key) or {}
                ex = existing.get(rel_posix)
                raw_score = (sc["traffic"].get("score") if isinstance(sc.get("traffic"), dict) else None)
                raw_score = sc.get("viral_score") if raw_score is None else raw_score
                try:
                    manifest_score = float(raw_score) if raw_score is not None else None
                except (ValueError, TypeError):
                    manifest_score = None

                # Skip unchanged files unless new sidecar framing info appeared
                if ex and abs(ex[1] - st.st_mtime) < 1e-3 and ex[2] == st.st_size:
                    if sc.get("framing_label") and not ex[3]:
                        with self._lock:
                            self._conn.execute(
                                "UPDATE explorer_assets SET framing_label=?, framing_subtag=?, framing_confidence=?, updated_at=? WHERE id=?",
                                (sc["framing_label"], sc.get("framing_subtag", ""), sc.get("framing_confidence", 0.0), now_s, ex[0]),
                            )
                        updated += 1
                    if manifest_score is not None and manifest_score != ex[4]:
                        score_updates.append((manifest_score, ex[0]))
                    continue

                media_type = "video" if p.suffix.lower() in VIDEO_EXTS else "image"
                aid = ex[0] if ex else _asset_id(rel_posix)
                if not ex and aid in occupied_ids:
                    aid = uuid4().hex[:16]
                occupied_ids.add(aid)
                meta: dict[str, Any] = {}
                rm = reg.get(abs_key)
                if rm:
                    meta.update(
                        {
                            "batch": rm.get("batch", ""),
                            "script": rm.get("script", ""),
                            "pipeline": rm.get("pipeline", ""),
                            "fps": rm.get("fps", 0),
                            "prompt": rm.get("prompt", ""),
                        }
                    )
                if sc.get("platform"):
                    meta["platform"] = sc["platform"]
                if sc.get("source_url"):
                    meta["source_url"] = sc["source_url"]

                if manifest_score is not None:
                    meta["viral_score"] = manifest_score
                w = int((rm or {}).get("width") or sc.get("width") or 0)
                h = int((rm or {}).get("height") or sc.get("height") or 0)
                dur = float((rm or {}).get("duration") or sc.get("duration") or 0.0)
                if w == 0 or h == 0:
                    w, h, dur_probe = self._quick_dims(p, media_type)
                    if dur == 0.0:
                        dur = dur_probe

                to_upsert.append(
                    (
                        aid,
                        rel_posix,
                        str(p.resolve()),
                        p.name,
                        source,
                        category,
                        subfolder,
                        media_type,
                        int(st.st_size),
                        float(st.st_mtime),
                        w,
                        h,
                        dur,
                        sc.get("framing_label", ""),
                        sc.get("framing_subtag", ""),
                        float(sc.get("framing_confidence") or 0.0),
                        json.dumps(meta, ensure_ascii=False),
                        now_s,
                        added_at,
                    )
                )
                if ex:
                    updated += 1
                else:
                    added += 1

        removed = 0
        stale_rels = [r for r in existing if r not in seen_rels]
        with self._lock:
            self._conn.executemany("""UPDATE explorer_assets
                SET meta_json=json_set(CASE WHEN json_valid(meta_json) THEN meta_json ELSE '{}' END, '$.viral_score', ?)
                WHERE id=? AND rel_path NOT LIKE 'library/crawled/quality/%'""", score_updates)
            updated += len(score_updates)
            if to_upsert:
                self._conn.executemany(
                    """
                    INSERT INTO explorer_assets (
                        id, rel_path, abs_path, filename, source, category, subfolder,
                        media_type, size_bytes, mtime, width, height, duration,
                        framing_label, framing_subtag, framing_confidence, meta_json, updated_at, added_at
                    ) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(id) DO UPDATE SET
                        abs_path=excluded.abs_path,
                        filename=excluded.filename,
                        source=excluded.source,
                        category=excluded.category,
                        subfolder=excluded.subfolder,
                        size_bytes=excluded.size_bytes,
                        mtime=excluded.mtime,
                        width=CASE WHEN excluded.width>0 THEN excluded.width ELSE explorer_assets.width END,
                        height=CASE WHEN excluded.height>0 THEN excluded.height ELSE explorer_assets.height END,
                        duration=CASE WHEN excluded.duration>0 THEN excluded.duration ELSE explorer_assets.duration END,
                        framing_label=CASE WHEN excluded.framing_label!='' THEN excluded.framing_label ELSE explorer_assets.framing_label END,
                        framing_subtag=CASE WHEN excluded.framing_subtag!='' THEN excluded.framing_subtag ELSE explorer_assets.framing_subtag END,
                        framing_confidence=CASE WHEN excluded.framing_confidence>0 THEN excluded.framing_confidence ELSE explorer_assets.framing_confidence END,
                        meta_json=CASE WHEN explorer_assets.rel_path LIKE 'library/crawled/quality/%'
                                       THEN explorer_assets.meta_json ELSE excluded.meta_json END,
                        updated_at=excluded.updated_at
                    """,
                    to_upsert,
                )
            for rel_s in stale_rels:
                self._conn.execute("DELETE FROM explorer_assets WHERE rel_path=?", (rel_s,))
                removed += 1
            self._conn.commit()
            total = self._conn.execute("SELECT COUNT(*) FROM explorer_assets").fetchone()[0]

        return {"total": int(total), "added": added, "updated": updated, "removed": removed}

    def _row_to_dict(self, row: sqlite3.Row, compact=False) -> dict[str, Any]:
        d = dict(row)
        try:
            d["tags"] = json.loads(d.pop("tags_json", "[]") or "[]")
        except Exception:
            d["tags"] = []
        try:
            d["meta"] = json.loads(d.pop("meta_json", "{}") or "{}")
        except Exception:
            d["meta"] = {}
        if compact and isinstance(d["meta"], dict):
            d["meta"].pop("sources", None)
            d["meta"].pop("network", None)
        d["starred"] = bool(d.get("starred"))
        d["category_zh"] = CATEGORY_LABELS_ZH.get(d["category"], d["category"])
        d["thumb_url"] = f"/api/v1/explorer/thumb/{d['id']}?v={d['mtime']}"
        d["media_url"] = f"/api/v1/explorer/media/{d['id']}"
        return d

    def get_tree(self) -> dict[str, Any]:
        with self._lock:
            total = self._conn.execute("SELECT COUNT(*) FROM explorer_assets").fetchone()[0]
            starred = self._conn.execute("SELECT COUNT(*) FROM explorer_assets WHERE starred=1").fetchone()[0]
            today = self._conn.execute("SELECT COUNT(*) FROM explorer_assets WHERE added_at>=?", (_today_start(),)).fetchone()[0]
            by_source = {
                r["source"]: r["c"]
                for r in self._conn.execute("SELECT source, COUNT(*) c FROM explorer_assets GROUP BY source")
            }
            by_media = {
                r["media_type"]: r["c"]
                for r in self._conn.execute("SELECT media_type, COUNT(*) c FROM explorer_assets GROUP BY media_type")
            }
            by_cat = [
                {
                    "id": r["category"],
                    "label": CATEGORY_LABELS_ZH.get(r["category"], r["category"]),
                    "source": r["source"],
                    "count": r["c"],
                }
                for r in self._conn.execute(
                    "SELECT category, source, COUNT(*) c FROM explorer_assets GROUP BY category, source ORDER BY source, c DESC"
                )
            ]
            by_framing = {
                (r["framing_label"] or "unclassified"): r["c"]
                for r in self._conn.execute(
                    "SELECT framing_label, COUNT(*) c FROM explorer_assets GROUP BY framing_label"
                )
            }
            subfolders = [
                {"category": r["category"], "subfolder": r["subfolder"], "count": r["c"]}
                for r in self._conn.execute(
                    "SELECT category, subfolder, COUNT(*) c FROM explorer_assets WHERE subfolder!='' GROUP BY category, subfolder ORDER BY c DESC LIMIT 80"
                )
            ]
        return {
            "total": int(total),
            "starred": int(starred),
            "today": int(today),
            "sources": by_source,
            "media_types": by_media,
            "categories": by_cat,
            "framing": by_framing,
            "subfolders": subfolders,
        }

    def query_items(
        self,
        source: str = "",
        category: str = "",
        subfolder: str = "",
        media_type: str = "",
        framing: str = "",
        starred: bool | None = None,
        q: str = "",
        sort: str = "mtime_desc",
        page: int = 1,
        page_size: int = 60,
        today: bool = False,
        compact: bool = False,
        folder: str | None = None,
        tag: str = "",
        ids_only: bool = False,
    ) -> dict[str, Any]:
        where: list[str] = []
        params: list[Any] = []
        if folder is not None:
            root = self.library_folder(folder)
            prefix = root.relative_to(self.data_dir).as_posix()
            where.append("rel_path>=? AND rel_path<?")
            params.extend([prefix + "/", prefix + "0"])
        if tag:
            where.append("EXISTS (SELECT 1 FROM json_each(CASE WHEN json_valid(tags_json) THEN tags_json ELSE '[]' END) WHERE value=?)")
            params.append(tag)
        if source:
            where.append("source=?")
            params.append(source)
        if category:
            where.append("category=?")
            params.append(category)
        if subfolder:
            where.append("subfolder=?")
            params.append(subfolder)
        if media_type:
            where.append("media_type=?")
            params.append(media_type)
        if framing:
            if framing == "unclassified":
                where.append("framing_label=''")
            else:
                where.append("framing_label=?")
                params.append(framing)
        if starred is True:
            where.append("starred=1")
        if today:
            where.append("added_at>=?")
            params.append(_today_start())
        if q:
            like = f"%{q.strip()}%"
            where.append("(filename LIKE ? OR subfolder LIKE ? OR tags_json LIKE ? OR meta_json LIKE ?)")
            params.extend([like, like, like, like])

        where_sql = (" WHERE " + " AND ".join(where)) if where else ""
        order_map = {
            "mtime_desc": "mtime DESC",
            "mtime_asc": "mtime ASC",
            "name_asc": "filename ASC",
            "size_desc": "size_bytes DESC",
            "duration_desc": "duration DESC",
            "viral_desc": f"({VIRAL_SQL}) DESC",
            "resolution_desc": "(width*height) DESC",
        }
        order_sql = order_map.get(sort, "mtime DESC") + ", id ASC"
        page = max(1, page)
        page_size = max(1, min(page_size, 200))
        offset = (page - 1) * page_size

        with self._lock:
            if ids_only:
                return {"ids": [row[0] for row in self._conn.execute(
                    f"SELECT id FROM explorer_assets{where_sql} ORDER BY {order_sql} LIMIT 20001", params)]}
            total = self._conn.execute(f"SELECT COUNT(*) FROM explorer_assets{where_sql}", params).fetchone()[0]
            rows = self._conn.execute(
                f"SELECT * FROM explorer_assets{where_sql} ORDER BY {order_sql} LIMIT ? OFFSET ?",
                [*params, page_size, offset],
            ).fetchall()

        return {
            "total": int(total),
            "page": page,
            "page_size": page_size,
            "items": [self._row_to_dict(r, compact) for r in rows],
        }

    def get_asset(self, asset_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM explorer_assets WHERE id=?", (asset_id,)).fetchone()
        return self._row_to_dict(row) if row else None

    def get_or_create_thumb(self, asset_id: str, width: int = 360) -> Path | None:
        asset = self.get_asset(asset_id)
        if not asset:
            return None
        thumb = self.thumbs_dir / f"{asset_id}_{width}_{round(asset['mtime'] * 1000)}.webp"
        if thumb.is_file():
            return thumb
        try:
            src = self.local_asset_path(asset["abs_path"])
        except (ValueError, OSError):
            return None
        if not src.is_file():
            return None
        with self._thumb_locks[int(hashlib.sha1(asset_id.encode()).hexdigest()[-1], 16)]:
            if not thumb.is_file():
                self._write_thumb(asset, src, thumb, width)
        return thumb if thumb.is_file() else None

    def _write_thumb(self, asset, src, thumb, width):
        try:
            if asset["media_type"] == "image":
                with Image.open(src) as im:
                    im = im.convert("RGB")
                    if im.width > width:
                        h = max(1, int(im.height * (width / im.width)))
                        im = im.resize((width, h), Image.Resampling.LANCZOS)
                    self._save_thumb(im, thumb, 82)
                return thumb
            else:
                cap = cv2.VideoCapture(str(src))
                if not cap.isOpened():
                    return None
                total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
                if total > 4:
                    cap.set(cv2.CAP_PROP_POS_FRAMES, max(1, int(total * 0.2)))
                ok, frame = cap.read()
                if not ok or frame is None:
                    cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                    ok, frame = cap.read()
                cap.release()
                if not ok or frame is None:
                    return None
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                im = Image.fromarray(rgb)
                if im.width > width:
                    h = max(1, int(im.height * (width / im.width)))
                    im = im.resize((width, h), Image.Resampling.LANCZOS)
                self._save_thumb(im, thumb, 80)
                return thumb
        except Exception:
            return None

    @staticmethod
    def _save_thumb(image, destination, quality):
        with NamedTemporaryFile(dir=destination.parent, delete=False) as output:
            temporary = Path(output.name)
        try:
            image.save(temporary, "WEBP", quality=quality)
            os.replace(temporary, destination)
        finally:
            temporary.unlink(missing_ok=True)

    def update_framing(self, asset_id: str, label: str, subtag: str = "", confidence: float = 0.0) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE explorer_assets SET framing_label=?, framing_subtag=?, framing_confidence=?, updated_at=? WHERE id=?",
                (label, subtag, float(confidence), _now_iso(), asset_id),
            )
            self._conn.commit()

    def set_starred(self, asset_ids: list[str], starred: bool) -> int:
        if not asset_ids:
            return 0
        with self._lock:
            cur = self._conn.executemany(
                "UPDATE explorer_assets SET starred=?, updated_at=? WHERE id=?",
                [(1 if starred else 0, _now_iso(), aid) for aid in asset_ids],
            )
            self._conn.commit()
            return cur.rowcount

    def add_tags(self, asset_ids: list[str], tags: list[str]) -> int:
        clean = [t.strip() for t in tags if t and t.strip()]
        if not asset_ids or not clean:
            return 0
        count = 0
        with self._lock:
            for aid in asset_ids:
                row = self._conn.execute("SELECT tags_json FROM explorer_assets WHERE id=?", (aid,)).fetchone()
                if not row:
                    continue
                cur_tags = json.loads(row["tags_json"] or "[]")
                merged = list(dict.fromkeys([*cur_tags, *clean]))
                self._conn.execute(
                    "UPDATE explorer_assets SET tags_json=?, updated_at=? WHERE id=?",
                    (json.dumps(merged, ensure_ascii=False), _now_iso(), aid),
                )
                count += 1
            self._conn.commit()
        return count

    def move_assets(self, asset_ids: list[str], target_category: str, target_subfolder: str = "") -> int:
        if target_category not in CATEGORY_LABELS_ZH or target_category.startswith("outputs_"):
            raise ValueError(f"不支持的目标分类目录: {target_category}")
        from .explorer_files import parts_for

        folder = "/".join([target_category, *parts_for(target_subfolder)])
        with self._scan_lock:
            self.library_folder(folder, exists=False).mkdir(parents=True, exist_ok=True)
            return self.relocate_assets(asset_ids, folder)["count"]

    def delete_assets(self, asset_ids: list[str]) -> int:
        return self.trash_assets(asset_ids)["count"]

    def reveal_in_os(self, asset_id: str) -> bool:
        asset = self.get_asset(asset_id)
        if not asset:
            return False
        p = self.local_asset_path(asset["abs_path"])
        if not p.exists():
            return False
        if os.name == "nt":
            subprocess.Popen(["explorer", "/select,", str(p)])
            return True
        return False
