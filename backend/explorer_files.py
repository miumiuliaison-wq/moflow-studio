"""Safe, incremental filesystem commands for the local Explorer."""
from __future__ import annotations

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import stat
from tempfile import TemporaryDirectory
import time
from uuid import uuid4

from PIL import Image

from .framing_classifier import IMAGE_EXTS, VIDEO_EXTS

_RESERVED = re.compile(r"(?:CON|PRN|AUX|NUL|COM[1-9¹²³]|LPT[1-9¹²³])(?:\..*)?", re.I)


def parts_for(value):
    parts = value.replace("\\", "/").split("/") if value else []
    if any(not part or part in {".", ".."} or part.endswith((" ", ".")) or _RESERVED.fullmatch(part)
           or re.search(r'[<>:"|?*\x00-\x1f]', part) or len(part) > 240 for part in parts):
        raise ValueError("目录或文件名包含不安全字符")
    return parts


def checked_path(root, parts, checked=None):
    # Walk from an already-validated root without following symlinks or Windows reparse points.
    path = root
    for part in parts:
        path = path / part
        if checked is not None and path in checked:
            continue
        try:
            info = path.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError("素材目录不接受链接或目录重解析点")
        if checked is not None:
            checked.add(path)
    return path


def time_iso():
    return datetime.now(timezone.utc).isoformat()


def available_path(folder, name, reserved):
    initial = folder / name
    path = initial
    suffix = 2
    while path.exists() or path in reserved:
        path = folder / f"{initial.stem} ({suffix}){initial.suffix}"
        suffix += 1
    reserved.add(path)
    return path


class ExplorerFiles:
    def library_folder(self, value, *, exists=True, checked=None):
        path = checked_path(self.root, ["data", "library", *parts_for(value)], checked)
        if exists and not path.is_dir():
            raise FileNotFoundError("目标文件夹不存在")
        return path

    def local_asset_path(self, path, checked=None):
        candidate = Path(path)
        for base in (self.library_dir, self.outputs_dir):
            if candidate.is_relative_to(base):
                parts = parts_for(candidate.relative_to(base).as_posix())
                return checked_path(self.root, ["data", base.name, *parts], checked)
        raise ValueError("文件路径超出素材目录")

    def folders(self):
        with self._scan_lock:
            with self._lock:
                rows = self._conn.execute("SELECT rel_path,tags_json,starred FROM explorer_assets").fetchall()
            counts, parents, tags = Counter(), Counter(), Counter()
            starred = 0
            for row in rows:
                starred += row["starred"]
                if row["rel_path"].startswith("library/"):
                    parents[row["rel_path"].rpartition("/")[0]] += 1
                if row["tags_json"] != "[]":
                    try:
                        tags.update(tag for tag in json.loads(row["tags_json"]) if isinstance(tag, str))
                    except (ValueError, TypeError):
                        pass
            for path, count in parents.items():
                bits = path.split("/")
                for depth in range(1, len(bits) + 1):
                    counts["/".join(bits[1:depth])] += count

            def visit(path, relative=""):
                with os.scandir(path) as scan:
                    children = sorted((entry for entry in scan if not entry.name.startswith(".")
                                       and not entry.name.startswith("_filtered_out")
                                       and entry.is_dir(follow_symlinks=False)
                                       and not Path(entry.path).is_junction()), key=lambda entry: entry.name.casefold())
                for child in children:
                    key = f"{relative}/{child.name}" if relative else child.name
                    yield {"path": key, "name": child.name, "count": counts[key]}
                    yield from visit(child.path, key)

            return {"folders": [{"path": "", "name": "素材库", "count": counts[""]},
                                *visit(self.library_folder(""))],
                    "tags": [{"name": name, "count": count} for name, count in tags.most_common()],
                    "total": len(rows), "starred": starred}

    def create_folder(self, folder):
        if not folder:
            raise ValueError("请填写文件夹名称")
        with self._scan_lock:
            self.library_folder(folder, exists=False).mkdir()

    def remove_empty_folder(self, folder):
        if not folder:
            raise ValueError("素材库根目录不可移除")
        with self._scan_lock:
            self.library_folder(folder).rmdir()

    def _asset_rows(self, ids):
        rows = []
        unique = list(dict.fromkeys(ids))
        for n in range(0, len(unique), 800):
            group = unique[n:n + 800]
            marks = ",".join("?" for _ in group)
            rows.extend(self._conn.execute(f"SELECT * FROM explorer_assets WHERE id IN ({marks})", group))
        if len(rows) != len(unique):
            raise FileNotFoundError("部分素材不存在，请刷新后重试")
        return rows

    @contextmanager
    def _apply_paths(self, paths):
        shifted = []
        try:
            with self._conn:
                for old, new in paths:
                    if new.exists() and not (os.name == "nt" and old.name.casefold() == new.name.casefold()
                                             and str(old) != str(new) and old.parent == new.parent and old.samefile(new)):
                        raise FileExistsError("目标位置已有同名文件")
                    old.rename(new)
                    shifted.append((old, new))
                yield
        except Exception:
            for old, new in reversed(shifted):
                new.rename(old)
            raise

    def _update_asset_paths(self, assets):
        self._conn.executemany("""UPDATE explorer_assets SET rel_path=?, abs_path=?, filename=?,
            source=?, category=?, subfolder=?, updated_at=? WHERE id=?""",
            [(rel, str(dest), dest.name, source, category, folder, time_iso(), aid)
             for aid, dest in assets for rel, source, category, folder in [self._classify_path(dest, checked=True)]])

    def _record_undo(self, token, paths, changed, removed):
        actions = {"paths": [(str(old), str(new)) for old, new in paths],
                   "changed": [(aid, str(old), str(new)) for aid, old, new in changed],
                   "removed": [dict(row) for row in removed]}
        self._conn.execute("INSERT INTO explorer_undo VALUES (?, ?)", (token, json.dumps(actions, ensure_ascii=False)))

    def _rearrange(self, paths, changed, removed=(), token=None):
        if not paths:
            return {"count": 0, "assets": [], "removed_ids": [], "undo_token": None}
        token = token or uuid4().hex
        removed_ids = [row["id"] for row in removed]
        with self._apply_paths(paths):
            self._update_asset_paths([(aid, new) for aid, _, new in changed])
            self._conn.executemany("DELETE FROM explorer_assets WHERE id=?", [(aid,) for aid in removed_ids])
            self._record_undo(token, paths, changed, removed)
        return {"count": len(changed) + len(removed), "undo_token": token, "removed_ids": removed_ids,
                "assets": [self._row_to_dict(row, compact=True) for row in self._asset_rows([x[0] for x in changed])]}

    def relocate_assets(self, ids, folder):
        with self._scan_lock, self._lock:
            checked = set()
            target = self.library_folder(folder, checked=checked)
            reserved = set()
            entries = []
            for row in self._asset_rows(ids):
                src = self.local_asset_path(row["abs_path"], checked)
                if src.parent != target:
                    entries.append((row["id"], src, available_path(target, src.name, reserved)))
            return self._rearrange([(old, new) for _, old, new in entries], entries)

    def rename_asset(self, aid, name):
        if len(parts_for(name)) != 1:
            raise ValueError("请输入一个文件名")
        with self._scan_lock, self._lock:
            src = self.local_asset_path(self._asset_rows([aid])[0]["abs_path"])
            if not Path(name).suffix:
                name += src.suffix
            if Path(name).suffix.casefold() != src.suffix.casefold():
                raise ValueError("重命名时请保留原扩展名")
            dest = src.with_name(name)
            if str(src) == str(dest):
                return self._rearrange([], [])
            return self._rearrange([(src, dest)], [(aid, src, dest)])

    def relocate_folder(self, folder, destination):
        if not folder or not destination:
            raise ValueError("素材库根目录不可移动")
        with self._scan_lock, self._lock:
            src = self.library_folder(folder)
            dest = self.library_folder(destination, exists=False)
            if str(src) == str(dest):
                return self._rearrange([], [])
            if dest.parent.is_relative_to(src):
                raise ValueError("不能移动至文件夹自己的子目录")
            if not dest.parent.is_dir():
                raise FileNotFoundError("目标父目录不存在")
            prefix = src.relative_to(self.data_dir).as_posix()
            rows = self._conn.execute("SELECT id,abs_path FROM explorer_assets WHERE rel_path>=? AND rel_path<?",
                                      (prefix + "/", prefix + "0")).fetchall()
            entries = []
            checked = set()
            for row in rows:
                old = self.local_asset_path(row["abs_path"], checked)
                entries.append((row["id"], old, dest / old.relative_to(src)))
            return self._rearrange([(src, dest)], entries) | {"folder": destination}

    def trash_assets(self, ids):
        with self._scan_lock, self._lock:
            rows = self._asset_rows(ids)
            if not rows:
                return self._rearrange([], [])
            token = uuid4().hex
            trash = checked_path(self.root, ["data", ".trash", token])
            trash.mkdir(parents=True)
            checked = set()
            paths = [(self.local_asset_path(row["abs_path"], checked), trash / row["id"] / row["filename"]) for row in rows]
            for _, target in paths:
                target.parent.mkdir()
            return self._rearrange(paths, [], rows, token=token)

    def undo(self, token):
        with self._scan_lock, self._lock:
            row = self._conn.execute("SELECT actions FROM explorer_undo WHERE token=?", (token,)).fetchone()
            if not row:
                raise FileNotFoundError("此操作已撤销或不存在")
            action = json.loads(row[0])
            paths = []
            checked = set()
            for old, new in action["paths"]:
                original = self.local_asset_path(old, checked)
                current = Path(new)
                if current.is_relative_to(self.data_dir / ".trash"):
                    current = checked_path(self.root, ["data", *current.relative_to(self.data_dir).parts], checked)
                else:
                    current = self.local_asset_path(current, checked)
                if not original.parent.is_dir():
                    raise FileNotFoundError("原目录不存在，无法撤销")
                paths.append((current, original))

            changed = action["changed"]
            current_by_id = {x["id"]: x["abs_path"] for x in self._asset_rows([x[0] for x in changed])}
            for aid, _, expected in changed:
                if current_by_id[aid] != expected:
                    raise ValueError("素材已再次移动，无法撤销此操作")
            with self._apply_paths(paths):
                self._update_asset_paths([(aid, Path(old)) for aid, old, _ in changed])
                for snapshot in action["removed"]:
                    keys = list(snapshot)
                    placeholders = ",".join("?" for _ in keys)
                    self._conn.execute(f"INSERT INTO explorer_assets ({','.join(keys)}) VALUES ({placeholders})",
                                       list(snapshot.values()))
                self._conn.execute("DELETE FROM explorer_undo WHERE token=?", (token,))
            ids = [x[0] for x in changed] + [row["id"] for row in action["removed"]]
            return {"count": len(ids), "assets": [self._row_to_dict(row, compact=True) for row in self._asset_rows(ids)],
                    "removed_ids": []}

    def import_assets(self, folder, entries):
        self.library_folder(folder)
        prepared, skipped = [], []
        with TemporaryDirectory(prefix=".explorer-import-", dir=self.data_dir) as work:
            for n, (relative, stream) in enumerate(entries):
                path = parts_for(relative)
                if not path or Path(path[-1]).suffix.lower() not in IMAGE_EXTS | VIDEO_EXTS:
                    skipped.append(relative)
                    continue
                temporary = Path(work) / (str(n) + Path(path[-1]).suffix.lower())
                with temporary.open("wb") as sink:
                    shutil.copyfileobj(stream, sink, 1024 * 1024)
                media_type = "image" if temporary.suffix in IMAGE_EXTS else "video"
                if media_type == "image":
                    try:
                        with Image.open(temporary) as image:
                            image.verify()
                    except (OSError, SyntaxError, Image.DecompressionBombError):
                        skipped.append(relative)
                        continue
                w, h, duration = self._quick_dims(temporary, media_type)
                if min(w, h) <= 0:
                    skipped.append(relative)
                    continue
                prepared.append((temporary, path, media_type, w, h, duration))

            records, destinations, reserved = [], [], set()
            with self._scan_lock, self._lock:
                target = self.library_folder(folder)
                for temporary, path, media, w, h, duration in prepared:
                    parent = checked_path(target, path[:-1])
                    parent.mkdir(parents=True, exist_ok=True)
                    dest = available_path(parent, path[-1], reserved)
                    destinations.append((temporary, dest))
                    stat = temporary.stat()
                    rel, source, category, subfolder = self._classify_path(dest, checked=True)
                    records.append((uuid4().hex[:16], rel, str(dest), dest.name, source, category, subfolder,
                                    media, stat.st_size, stat.st_mtime, w, h, duration, time_iso(), time.time()))
                with self._apply_paths(destinations):
                    self._conn.executemany("""INSERT INTO explorer_assets (id,rel_path,abs_path,filename,source,
                        category,subfolder,media_type,size_bytes,mtime,width,height,duration,updated_at,added_at)
                        VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", records)
                ids = [record[0] for record in records]
                assets = [self._row_to_dict(row, compact=True) for row in self._asset_rows(ids)]
            with ThreadPoolExecutor(max_workers=4) as workers:
                list(workers.map(self.get_or_create_thumb, ids))
        return {"count": len(records), "assets": assets, "removed_ids": [], "skipped": skipped}
