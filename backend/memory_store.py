"""External Memory Bank & Cost-Aware Content Cadence Engine (d:/末流/data/memory/)."""
from __future__ import annotations
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

BV_RE = re.compile(r"BV[0-9A-Za-z]{6,}")


def extract_bv(value: str | Path | None) -> str:
    m = BV_RE.search(str(value or ""))
    return m.group(0) if m else ""


def prompt_fingerprint(prompt: str) -> str:
    norm = re.sub(r"\s+", " ", (prompt or "").strip().lower())
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:16] if norm else ""


DEFAULT_PERSONA = {
    "handle": "Momo_",
    "display_name": "Momo.",
    "bio": "大二在读｜160cm\n宿舍无聊乱拍的日常和手势舞 🎀\n随缘更新，不定时掉落穿搭\n谢谢喜欢，不接广～",
    "anchor_character": "data/character_anchor_v2.png",
    "identity_prompt": (
        "20岁中国普通清秀邻家女大学生，自然圆润鹅蛋脸，非网红锥子脸，日常清淡妆容，"
        "浅豆沙色唇膏，真实皮肤肌理与自然碎发，身高160cm娇小匀称比例，D罩杯自然丰满身材，"
        "iPhone原相机日常实拍质感，无AI塑料感，无过度磨皮。"
    ),
    "negative_rules": [
        "无网红锥子脸", "无过度磨皮", "无AI塑料皮肤", "无影楼打光",
        "无畸形手指", "无多人入镜", "无挡脸特效", "无文字水印",
    ],
}

DEFAULT_CADENCE = {
    "weekly_target_posts": 5,
    "min_hours_between_posts": 24,
    "preferred_post_hours": [12, 18, 21],
    "route_mix": {
        "dance": 2,       # 高燃手势舞/网红舞动作迁移 (~284 积分/条)
        "daily_i2v": 2,   # 低成本日常微动作图生视频（怼脸自拍/整理头发/上课/公园散步，~40-80 积分/条）
        "photo_set": 2,   # 人物一致性多图穿搭/日常图文（最低成本，~30-50 积分/组）
    },
    "avoid_repeat_window": 2,  # 连续 N 条不重复同一服装或同一场景
    "estimated_points": {
        "dance": 290,
        "daily_i2v": 65,
        "photo_set": 45,
        "dress_step": 15,
        "scene_step": 25,
    },
}

DEFAULT_TRENDS = {
    "updated_at": "",
    "season": "秋冬",
    "topics": [
        {"tag": "宿舍手势舞", "route": "dance", "outfit_tags": ["sweet", "jk"], "scene_tags": ["dorm"], "weight": 10},
        {"tag": "秋冬黑丝针织穿搭", "route": "photo_set", "outfit_tags": ["heisi", "fashion"], "scene_tags": ["dorm", "street"], "weight": 9},
        {"tag": "早八课间怼脸自拍", "route": "daily_i2v", "outfit_tags": ["sweet", "jk"], "scene_tags": ["classroom"], "weight": 9},
        {"tag": "周末公园散步随拍", "route": "daily_i2v", "outfit_tags": ["fashion", "sweet"], "scene_tags": ["park"], "weight": 8},
        {"tag": "纯欲学院风JK穿搭", "route": "dance", "outfit_tags": ["jk", "heisi"], "scene_tags": ["dorm", "classroom"], "weight": 8},
        {"tag": "宿舍对镜整理头发", "route": "daily_i2v", "outfit_tags": ["sweet", "heisi"], "scene_tags": ["dorm"], "weight": 8},
    ],
}


class MemoryStore:
    """Manages persistent persona, publish history, trends, and posting cadence."""

    def __init__(self, base_dir: Path | str | None = None):
        self.root = Path(base_dir) if base_dir else Path(__file__).resolve().parent.parent / "data" / "memory"
        self.root.mkdir(parents=True, exist_ok=True)
        self.persona_path = self.root / "persona.json"
        self.cadence_path = self.root / "cadence_rules.json"
        self.trends_path = self.root / "trends_cache.json"
        self.log_path = self.root / "publish_log.jsonl"
        self.index_path = self.root / "generation_index.json"
        self._ensure_defaults()

    def _ensure_defaults(self) -> None:
        if not self.persona_path.exists():
            self._write_json(self.persona_path, DEFAULT_PERSONA)
        if not self.cadence_path.exists():
            self._write_json(self.cadence_path, DEFAULT_CADENCE)
        if not self.trends_path.exists():
            data = {**DEFAULT_TRENDS, "updated_at": datetime.now(timezone.utc).isoformat()}
            self._write_json(self.trends_path, data)
        if not self.log_path.exists():
            self.log_path.write_text("", encoding="utf-8")
        if not self.index_path.exists():
            self._write_json(self.index_path, {"version": 2, "records": []})

    @staticmethod
    def _read_json(path: Path) -> dict[str, Any]:
        return json.loads(path.read_text(encoding="utf-8"))

    @staticmethod
    def _write_json(path: Path, data: dict[str, Any]) -> None:
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def persona(self) -> dict[str, Any]:
        return self._read_json(self.persona_path)

    def update_persona(self, patch: dict[str, Any]) -> dict[str, Any]:
        data = {**self.persona(), **patch}
        self._write_json(self.persona_path, data)
        return data

    def cadence(self) -> dict[str, Any]:
        return self._read_json(self.cadence_path)

    def trends(self) -> dict[str, Any]:
        return self._read_json(self.trends_path)

    def update_trends(self, topics: list[dict[str, Any]], season: str | None = None) -> dict[str, Any]:
        data = self.trends()
        data["topics"] = topics
        if season:
            data["season"] = season
        data["updated_at"] = datetime.now(timezone.utc).isoformat()
        self._write_json(self.trends_path, data)
        return data

    def history(self, limit: int = 50) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        if not self.log_path.exists():
            return rows
        for line in self.log_path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return rows[-limit:]

    def record_publish(self, entry: dict[str, Any]) -> dict[str, Any]:
        ref_video = str(entry.get("reference_video") or entry.get("ref_video") or "")
        prompt = str(entry.get("prompt") or "")
        record = {
            "at": str(entry.get("at") or datetime.now(timezone.utc).isoformat()),
            "account_id": str(entry.get("account_id") or self._infer_account_id(entry)),
            "route": entry.get("route", "dance"),
            "topic": entry.get("topic", ""),
            "outfit_id": entry.get("outfit_id", ""),
            "outfit_tag": entry.get("outfit_tag", ""),
            "scene_id": entry.get("scene_id", ""),
            "scene_tag": entry.get("scene_tag", ""),
            "character_id": entry.get("character_id", ""),
            "reference_video": ref_video,
            "ref_video_bv": str(entry.get("ref_video_bv") or extract_bv(ref_video)),
            "prompt_hash": str(entry.get("prompt_hash") or prompt_fingerprint(prompt)),
            "prompt_snippet": prompt[:180],
            "output_path": str(entry.get("output_path") or ""),
            "charged_points": float(entry.get("charged_points", 0) or 0),
            "task_ids": entry.get("task_ids", []),
            "published_platforms": list(entry.get("published_platforms") or []),
            "traffic_notes": str(entry.get("traffic_notes") or ""),
            "notes": entry.get("notes", ""),
        }
        with self.log_path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
        self._upsert_index(record)
        return record

    @staticmethod
    def _infer_account_id(entry: dict[str, Any]) -> str:
        blob = f"{entry.get('topic', '')} {entry.get('output_path', '')} {entry.get('notes', '')}".lower()
        if any(k in blob for k in ("zzz", "anime", "二次元", "chinatsu", "nangong", "aria")):
            return "account3_anime"
        if any(k in blob for k in ("account2", "ai2号", "spicy", "2065651452301078528")):
            return "account2_dance"
        return "account1_college"

    def _load_index(self) -> list[dict[str, Any]]:
        if not self.index_path.exists():
            return []
        try:
            data = self._read_json(self.index_path)
            return list(data.get("records") or [])
        except Exception:
            return []

    def _save_index(self, records: list[dict[str, Any]]) -> None:
        self._write_json(self.index_path, {"version": 2, "records": records})

    def _upsert_index(self, record: dict[str, Any]) -> None:
        records = self._load_index()
        out_key = str(record.get("output_path") or "").strip().lower()
        rec_id = hashlib.sha256(
            f"{record.get('account_id')}|{out_key or record.get('ref_video_bv') or record.get('at')}".encode("utf-8")
        ).hexdigest()[:14]
        item = {"id": rec_id, **record}
        if out_key:
            for i, existing in enumerate(records):
                if str(existing.get("output_path") or "").strip().lower() == out_key:
                    merged = {**existing, **{k: v for k, v in item.items() if v not in ("", None, [])}}
                    records[i] = merged
                    self._save_index(records)
                    return
        records.append(item)
        self._save_index(records)

    def index_records(self, account_id: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
        rows = self._load_index()
        if account_id:
            rows = [r for r in rows if r.get("account_id") == account_id]
        return rows[-limit:]

    def check_duplicate(
        self,
        *,
        account_id: str = "",
        ref_video: str = "",
        outfit_tag: str = "",
        scene_tag: str = "",
        character_id: str = "",
        prompt: str = "",
        cooldown_window: int = 5,
    ) -> dict[str, Any]:
        """Hard anti-duplication gate checked before generating any new video."""
        all_rows = self._load_index()
        scoped = [r for r in all_rows if (not account_id or r.get("account_id") == account_id)]
        bv = extract_bv(ref_video)
        ref_name = Path(ref_video).name.lower() if ref_video else ""
        p_hash = prompt_fingerprint(prompt)

        conflicts: list[dict[str, str]] = []
        used_bvs = {r.get("ref_video_bv") for r in scoped if r.get("ref_video_bv")}

        if bv and bv in used_bvs:
            conflicts.append({
                "level": "block",
                "code": "dance_bv_already_used",
                "message": f"舞蹈视频 {bv} 已在 {account_id or '历史'} 账号生成过，请换一条未用舞蹈",
            })
        elif ref_name:
            for r in scoped:
                if Path(str(r.get("reference_video") or "")).name.lower() == ref_name:
                    conflicts.append({
                        "level": "block",
                        "code": "dance_file_already_used",
                        "message": f"参考视频 {ref_name} 已生成过，请更换素材",
                    })
                    break

        if p_hash:
            for r in scoped:
                if r.get("prompt_hash") and r.get("prompt_hash") == p_hash:
                    conflicts.append({
                        "level": "block",
                        "code": "prompt_already_used",
                        "message": "提示词与历史记录完全重复，请微调穿搭/光影/动作",
                    })
                    break

        recent = scoped[-max(1, int(cooldown_window)):]
        if outfit_tag:
            for r in recent:
                if r.get("outfit_tag") == outfit_tag and (not scene_tag or r.get("scene_tag") == scene_tag):
                    conflicts.append({
                        "level": "warn",
                        "code": "recent_outfit_scene_repeat",
                        "message": f"最近 {cooldown_window} 条内已用过相似穿搭/场景 ({outfit_tag} / {scene_tag})",
                    })
                    break

        if character_id and bv:
            for r in all_rows:
                if r.get("character_id") == character_id and r.get("ref_video_bv") == bv:
                    conflicts.append({
                        "level": "block",
                        "code": "character_dance_repeat",
                        "message": f"角色 {character_id} 已跳过 {bv}，请更换舞蹈或角色",
                    })
                    break

        blocked = any(c["level"] == "block" for c in conflicts)
        return {
            "allowed": not blocked,
            "blocked": blocked,
            "conflicts": conflicts,
            "account_id": account_id or "all",
            "account_total": len(scoped),
            "used_bv_count": len(used_bvs),
        }

    def list_unused_dances(
        self,
        *,
        account_id: str = "",
        dances_root: Path | str | None = None,
        folder: str = "",
        limit: int = 30,
    ) -> dict[str, Any]:
        """List local dance MP4s whose BV/filename have NOT been used yet."""
        base = Path(dances_root) if dances_root else self.root.parent / "library" / "dances"
        rows = self._load_index()
        scoped = [r for r in rows if (not account_id or r.get("account_id") == account_id)]
        used_bvs = {r.get("ref_video_bv") for r in scoped if r.get("ref_video_bv")}
        used_names = {Path(str(r.get("reference_video") or "")).name.lower() for r in scoped if r.get("reference_video")}

        unused: list[dict[str, Any]] = []
        total_scanned = 0
        if base.is_dir():
            for mp4 in sorted(base.rglob("*.mp4")):
                rel_folder = mp4.parent.name
                if folder and folder.lower() not in rel_folder.lower():
                    continue
                total_scanned += 1
                bv = extract_bv(mp4.name)
                if (bv and bv in used_bvs) or mp4.name.lower() in used_names:
                    continue
                unused.append({
                    "bv": bv,
                    "folder": rel_folder,
                    "name": mp4.name,
                    "path": str(mp4),
                    "size_mb": round(mp4.stat().st_size / (1024 * 1024), 2),
                })
        return {
            "account_id": account_id or "all",
            "total_scanned": total_scanned,
            "used_bv_count": len(used_bvs),
            "unused_count": len(unused),
            "items": unused[:max(1, min(int(limit), 100))],
        }

    def update_traffic_note(self, target: str, note: str, published_platform: str = "") -> dict[str, Any] | None:
        records = self._load_index()
        key = target.strip().lower()
        for idx, rec in enumerate(records):
            if rec.get("id", "").lower() == key or str(rec.get("output_path") or "").strip().lower() == key:
                if note:
                    rec["traffic_notes"] = note
                if published_platform and published_platform not in rec.setdefault("published_platforms", []):
                    rec["published_platforms"].append(published_platform)
                records[idx] = rec
                self._save_index(records)
                return rec
        return None

    def backfill_existing_outputs(self, outputs_root: Path | str | None = None) -> dict[str, Any]:
        """Idempotently import existing batch_summary.json / result.json / publish_log.jsonl into generation_index.json."""
        before = len(self._load_index())
        # 1. Import from publish_log.jsonl
        for entry in self.history(limit=5000):
            if entry.get("output_path") or entry.get("reference_video"):
                enriched = {
                    **entry,
                    "account_id": entry.get("account_id") or self._infer_account_id(entry),
                    "ref_video_bv": entry.get("ref_video_bv") or extract_bv(entry.get("reference_video") or entry.get("ref_video")),
                }
                self._upsert_index(enriched)

        # 2. Scan data/outputs/* for batch_summary.json & result.json
        base = Path(outputs_root) if outputs_root else self.root.parent / "outputs"
        if base.is_dir():
            for summary_file in sorted(base.rglob("batch_summary.json")):
                try:
                    data = json.loads(summary_file.read_text(encoding="utf-8"))
                except Exception:
                    continue
                for item in data.get("items") or []:
                    if not isinstance(item, dict):
                        continue
                    vpath = str(item.get("video_path") or item.get("output_path") or "")
                    if not vpath or not Path(vpath).is_file():
                        continue
                    ref = str(item.get("ref_video") or item.get("reference_video") or "")
                    entry = {
                        "at": datetime.fromtimestamp(Path(vpath).stat().st_mtime, timezone.utc).isoformat(),
                        "account_id": self._infer_account_id({"output_path": vpath, "topic": str(item.get("style") or item.get("name") or "")}),
                        "route": "dance",
                        "topic": str(item.get("style") or item.get("name") or summary_file.parent.name),
                        "outfit_tag": str(item.get("slug") or item.get("name") or ""),
                        "scene_tag": str(item.get("scene") or "minimal_indoor"),
                        "character_id": str(item.get("name") or ""),
                        "reference_video": ref,
                        "ref_video_bv": extract_bv(ref),
                        "output_path": vpath,
                        "charged_points": float(item.get("total_points") or item.get("charged_points") or 0),
                        "notes": f"backfilled from {summary_file.parent.name}",
                    }
                    self._upsert_index(entry)

            for res_file in sorted(base.rglob("result.json")):
                try:
                    item = json.loads(res_file.read_text(encoding="utf-8"))
                except Exception:
                    continue
                vpath = str(item.get("video_path") or item.get("final_video") or "")
                if not vpath or not Path(vpath).is_file():
                    continue
                ref = str(item.get("ref_video") or item.get("reference_video") or "")
                self._upsert_index({
                    "at": datetime.fromtimestamp(Path(vpath).stat().st_mtime, timezone.utc).isoformat(),
                    "account_id": self._infer_account_id({"output_path": vpath, "topic": str(item.get("name") or res_file.parent.name)}),
                    "route": "dance",
                    "topic": str(item.get("name") or res_file.parent.name),
                    "outfit_tag": str(item.get("name") or res_file.parent.name),
                    "scene_tag": str(item.get("scene") or ""),
                    "character_id": str(item.get("name") or ""),
                    "reference_video": ref,
                    "ref_video_bv": extract_bv(ref),
                    "output_path": vpath,
                    "charged_points": float(item.get("total_points") or item.get("charged_points") or 0),
                    "notes": f"backfilled from {res_file.parent.name}",
                })

        after = len(self._load_index())
        return {"before": before, "after": after, "added": max(0, after - before)}

    def summary(self, limit: int = 20) -> dict[str, Any]:
        rows = self._load_index()
        by_account: dict[str, int] = {}
        used_bvs: set[str] = set()
        total_pts = 0.0
        for r in rows:
            acc = str(r.get("account_id") or "default")
            by_account[acc] = by_account.get(acc, 0) + 1
            if r.get("ref_video_bv"):
                used_bvs.add(str(r["ref_video_bv"]))
            total_pts += float(r.get("charged_points") or 0)
        unused_info = self.list_unused_dances(limit=5)
        return {
            "total_records": len(rows),
            "by_account": by_account,
            "unique_used_bvs": len(used_bvs),
            "unused_dances_count": unused_info["unused_count"],
            "total_points_spent": round(total_pts, 2),
            "recent": list(reversed(rows[-limit:])),
        }

    def recommend_next_plan(self, remaining_points: float | None = None, preferred_route: str | None = None) -> dict[str, Any]:
        """Choose the optimal next post (route, topic, outfit/scene constraints, posting cadence) minimizing points."""
        recent = self.history(limit=12)
        cadence = self.cadence()
        trends = self.trends()
        window = int(cadence.get("avoid_repeat_window", 2))
        recent_window = recent[-window:] if window > 0 else []

        recent_outfits = {r.get("outfit_tag") for r in recent_window if r.get("outfit_tag")}
        recent_scenes = {r.get("scene_tag") for r in recent_window if r.get("scene_tag")}
        recent_routes = [r.get("route") for r in recent[-6:]]

        # Decide route based on target mix & remaining points
        est = cadence.get("estimated_points", {})
        mix = cadence.get("route_mix", {"dance": 2, "daily_i2v": 2, "photo_set": 2})
        if preferred_route in {"dance", "daily_i2v", "photo_set"}:
            chosen_route = preferred_route
        else:
            # Pick the most underrepresented route in recent 6 posts
            def deficit(route_name: str) -> float:
                target = mix.get(route_name, 1)
                actual = recent_routes.count(route_name)
                return target - actual

            candidates = ["daily_i2v", "photo_set", "dance"]
            if remaining_points is not None and remaining_points < est.get("dance", 290):
                candidates = ["photo_set", "daily_i2v"]
            chosen_route = max(candidates, key=deficit)

        # Pick best matching trend topic avoiding repeated outfit/scene tags
        topics = trends.get("topics", [])
        scored: list[tuple[float, dict[str, Any]]] = []
        for t in topics:
            score = float(t.get("weight", 5))
            if t.get("route") == chosen_route:
                score += 5.0
            if not any(tag in recent_outfits for tag in t.get("outfit_tags", [])):
                score += 2.0
            if not any(tag in recent_scenes for tag in t.get("scene_tags", [])):
                score += 2.0
            scored.append((score, t))
        scored.sort(key=lambda x: x[0], reverse=True)
        best_topic = scored[0][1] if scored else {"tag": "宿舍日常随拍", "outfit_tags": ["sweet"], "scene_tags": ["dorm"]}

        # Posting frequency check
        should_post_now = True
        hours_since_last = None
        if recent:
            try:
                last_dt = datetime.fromisoformat(recent[-1]["at"])
                hours_since_last = round((datetime.now(timezone.utc) - last_dt).total_seconds() / 3600, 1)
                should_post_now = hours_since_last >= float(cadence.get("min_hours_between_posts", 24))
            except Exception:
                pass

        return {
            "recommended_route": chosen_route,
            "estimated_points": est.get(chosen_route, 65),
            "topic": best_topic.get("tag", ""),
            "suggested_outfit_tags": [x for x in best_topic.get("outfit_tags", []) if x not in recent_outfits] or best_topic.get("outfit_tags", ["sweet"]),
            "suggested_scene_tags": [x for x in best_topic.get("scene_tags", []) if x not in recent_scenes] or best_topic.get("scene_tags", ["dorm"]),
            "avoid_outfit_tags": sorted(recent_outfits),
            "avoid_scene_tags": sorted(recent_scenes),
            "should_post_now": should_post_now,
            "hours_since_last_post": hours_since_last,
            "preferred_post_hours": cadence.get("preferred_post_hours", [12, 18, 21]),
            "recent_posts_count": len(recent),
            "total_points_spent": round(sum(float(r.get("charged_points", 0) or 0) for r in recent), 2),
        }
