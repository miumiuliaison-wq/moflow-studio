---
name: atelier-bleu-script-authoring
description: 教 DeepSeek 如何在 d:\末流\scripts\ 编写高质量、可断点续跑、带记忆库防重和自动重试的 Python 批产与流水线脚本。当需要新写或修改批产脚本、定制工作流时必须加载。
---

# Atelier Bleu · Python 批产脚本编写规范

所有新脚本放在 `d:\末流\scripts\` 下（例如 `run_account2_batch5_10.py`），统一使用 `uv --directory d:\末流 run python ...` 运行。

## 1. 必须遵守的 7 条工程规范
1. **复用核心模块，禁止重造轮子**：直接导入 `backend.workflow_runner.WorkflowRunner`、`backend.memory_store.MemoryStore`、`backend.ai_realism_gate.audit_realism`。
2. **写前与跑前硬查重**：在 `--dry-run` 阶段就调用 `MemoryStore().check_duplicate(account_id=..., ref_video=..., prompt=...)`，发现重复 BV 或提示词直接报错阻止浪费积分。
3. **标准 CLI 参数**：每个批产脚本必须支持 `--dry-run`、`--only 1 2`、`--force`，先跑通 `--dry-run` 再正式启动。
4. **断点续跑**：每条任务检查 `01_char.png`（`>50KB`）和 `final_dance.mp4`（`>100KB`），已存在且无 `--force` 时自动跳过复用，绝不重复扣分。
5. **大图上传前自动转 JPG**：超过 `900KB` 的 PNG 在上传前转为 `quality=95` 的 `*_upload.jpg`，防 RunningHub CDN `IncompleteRead`。
6. **每阶段 3 次自动重试**：生图、换景、动作迁移均包在 `for attempt in range(1, 4)` 内，失败后 `time.sleep(5)` 重新上传提交。
7. **实时落盘汇总与记忆回写**：每完成 1 条立即更新 `batch_summary.json` 并调用 `MemoryStore().record_publish(...)`。

## 2. 标准脚本骨架（直接复用）

```python
from __future__ import annotations
import argparse, json, math, sys, time
from pathlib import Path
import cv2, httpx
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.memory_store import MemoryStore
from backend.workflow_runner import WorkflowRunner


def prepare_upload(path: Path) -> Path:
    if path.suffix.lower() == ".png" and path.stat().st_size > 900_000:
        jpg = path.with_name(f"{path.stem}_upload.jpg")
        with Image.open(path) as im:
            im.convert("RGB").save(jpg, "JPEG", quality=95, optimize=True)
        return jpg
    return path


def video_seconds(path: Path) -> int:
    cap = cv2.VideoCapture(str(path))
    try:
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
        n = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        return max(5, int(math.ceil(n / fps))) if fps > 0 and n > 0 else 12
    finally:
        cap.release()


def validate_slate(slate: list[dict], account_id: str) -> None:
    mem = MemoryStore()
    for item in slate:
        assert Path(item["ref_video"]).is_file(), f"Missing video: {item['ref_video']}"
        chk = mem.check_duplicate(account_id=account_id, ref_video=str(item["ref_video"]), prompt=item["prompt"])
        if chk["blocked"]:
            raise SystemExit(f"防重拦截 #{item['id']}: {chk['conflicts']}")
```

## 3. 启动与监控方式
- 写完脚本后，先跑验证：
  ```powershell
  uv --directory d:\末流 run python scripts/<your_script>.py --dry-run
  ```
- 校验通过后，通过 `atelier_run_pipeline(pipeline="custom_script", script_name="<your_script>.py")` 在后台启动（或使用非阻塞后台任务），再随时用 `atelier_job_status` 查看最新日志尾部。
