"""Structured Material Library Catalog: characters / outfits / scenes / dances."""
from __future__ import annotations
import json, shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

CATEGORIES = {
    "characters": ["anchor", "avatar"],
    "outfits": ["jk", "heisi", "sweet", "fashion"],
    "scenes": ["dorm", "classroom", "park", "cafe", "street"],
    "dances": ["gesture", "trendy", "outfit_show"],
}


class AssetCatalog:
    """Organizes reusable character anchors, outfits, scenes, and QC-passed dances."""

    def __init__(self, base_dir: Path | str | None = None):
        self.root = Path(base_dir) if base_dir else Path(__file__).resolve().parent.parent / "data" / "library"
        self.index_path = self.root / "catalog.json"
        self._init_dirs()

    def _init_dirs(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        for cat, subs in CATEGORIES.items():
            for sub in subs:
                (self.root / cat / sub).mkdir(parents=True, exist_ok=True)
        if not self.index_path.exists():
            self._save_index({"items": []})
        self._bootstrap_existing()

    def _bootstrap_existing(self) -> None:
        """Auto-register already verified anchor & reference dance if present in data/."""
        data_dir = self.root.parent
        existing_paths = {str(Path(x["path"]).resolve()) for x in self._load_index()["items"] if Path(x["path"]).exists()}
        seeds = [
            (data_dir / "character_anchor_v2.png", "characters", "anchor", "女生宿舍邻家甜美女大学生母版(160cm/D罩杯)"),
            (data_dir / "ref_gesture_dance.mp4", "dances", "gesture", "12.3s单人正脸甜妹手势舞(BV1rD6fY5E5J)"),
        ]
        for src, cat, tag, title in seeds:
            if src.is_file() and str(src.resolve()) not in existing_paths:
                self.register(src, category=cat, tag=tag, title=title, copy_file=False)

    def _load_index(self) -> dict[str, Any]:
        return json.loads(self.index_path.read_text(encoding="utf-8"))

    def _save_index(self, data: dict[str, Any]) -> None:
        self.index_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def register(
        self,
        file_path: Path | str,
        category: str,
        tag: str,
        title: str = "",
        prompt_hint: str = "",
        qc_report: dict[str, Any] | None = None,
        copy_file: bool = True,
    ) -> dict[str, Any]:
        if category not in CATEGORIES:
            raise ValueError(f"不支持的素材分类: {category}，可选 {list(CATEGORIES)}")
        src = Path(file_path)
        if not src.is_file():
            raise ValueError(f"素材文件不存在: {src}")
        target_dir = self.root / category / tag
        target_dir.mkdir(parents=True, exist_ok=True)
        if copy_file:
            dest = target_dir / src.name
            if dest.resolve() != src.resolve():
                shutil.copy2(src, dest)
        else:
            dest = src.resolve()

        index = self._load_index()
        item_id = f"{category[:3]}_{tag}_{dest.stem[:24]}"
        item = {
            "id": item_id,
            "category": category,
            "tag": tag,
            "title": title or dest.stem,
            "path": str(dest),
            "prompt_hint": prompt_hint,
            "qc": qc_report or {},
            "added_at": datetime.now(timezone.utc).isoformat(),
        }
        index["items"] = [x for x in index["items"] if x["id"] != item_id] + [item]
        self._save_index(index)
        return item

    def list_items(self, category: str | None = None, tag: str | None = None) -> list[dict[str, Any]]:
        items = self._load_index()["items"]
        out = []
        for x in items:
            if category and x["category"] != category:
                continue
            if tag and x["tag"] != tag:
                continue
            if Path(x["path"]).is_file():
                out.append(x)
        return out

    def pick(self, category: str, preferred_tags: list[str] | None = None, avoid_tags: list[str] | None = None) -> dict[str, Any] | None:
        items = self.list_items(category=category)
        if not items:
            return None
        avoid = set(avoid_tags or [])
        preferred = preferred_tags or []
        for tag in preferred:
            for item in items:
                if item["tag"] == tag and item["tag"] not in avoid:
                    return item
        for item in items:
            if item["tag"] not in avoid:
                return item
        return items[0]
