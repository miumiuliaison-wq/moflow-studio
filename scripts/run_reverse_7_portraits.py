"""Generate 7 accurate full-body close-range restored portraits from reverse-engineered prompts via RunningHub 2065651452301078528."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any

import httpx

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.workflow_runner import WorkflowRunner

PROMPTS_JSON = Path(
    r"C:\Users\LENOVO\.gemini\antigravity\brain\1693da79-ea98-49af-aad0-9690714e7b1c\scratch\reverse_7\prompts_v1.json"
)
OUT_DIR = ROOT / "data" / "outputs" / "reverse_7_portraits"


def build_nodes(prompt: str, loras: tuple[float, float, float]) -> list[dict[str, str]]:
    l1, l2, l3 = loras
    full_prompt = f"breast curtain,pelvic curtain,\n{prompt}" if (l1 > 0 or l2 > 0) else prompt
    return [
        {"nodeId": "111", "fieldName": "value", "fieldValue": "false"},
        {"nodeId": "12", "fieldName": "text", "fieldValue": full_prompt},
        {"nodeId": "37", "fieldName": "width", "fieldValue": "1080"},
        {"nodeId": "37", "fieldName": "height", "fieldValue": "1920"},
        {"nodeId": "37", "fieldName": "batch_size", "fieldValue": "1"},
        {"nodeId": "92", "fieldName": "lora_name", "fieldValue": "breast_curtain.safetensors"},
        {"nodeId": "92", "fieldName": "strength_model", "fieldValue": str(l1)},
        {"nodeId": "93", "fieldName": "lora_name", "fieldValue": "adazbsr_v2_0075.safetensors"},
        {"nodeId": "93", "fieldName": "strength_model", "fieldValue": str(l2)},
        {"nodeId": "94", "fieldName": "lora_name", "fieldValue": "Z-Breast-Slider.safetensors"},
        {"nodeId": "94", "fieldName": "strength_model", "fieldValue": str(l3)},
    ]


def main() -> None:
    data: dict[str, Any] = json.loads(PROMPTS_JSON.read_text(encoding="utf-8"))
    # Clean typo if present
    if "03_bedroom_lolita" in data:
        data["03_bedroom_lolita"]["image_prompt_en"] = data["03_bedroom_lolita"]["image_prompt_en"].replace(
            "pastel樱花-pink", "pastel sakura-pink"
        )
        PROMPTS_JSON.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    runner = WorkflowRunner()
    results: list[dict[str, Any]] = []
    total_pts = 0.0

    with httpx.Client(timeout=180, trust_env=False) as client:
        for idx, (slug, item) in enumerate(data.items(), start=1):
            out_img = OUT_DIR / f"{slug}.png"
            loras = tuple(item.get("lora") or (0.0, 0.0, 0.0))
            pts = 0.0
            for attempt in range(1, 4):
                try:
                    tid = runner.submit(
                        client,
                        "2065651452301078528",
                        build_nodes(item["image_prompt_zh"], loras),
                        instance_type="default",
                    )
                    print(f"[{time.strftime('%H:%M:%S')}] [#{idx:02d}/7 try {attempt}] {slug} (lora={loras}) -> taskId={tid}", flush=True)
                    r = runner.poll_and_download(client, tid, out_img)
                    pts = float(r.get("charged_points") or 0)
                    total_pts += pts
                    print(f"[{time.strftime('%H:%M:%S')}] [#{idx:02d}/7 DONE] {out_img.name} ({pts:.2f} pts)", flush=True)
                    results.append({
                        "index": idx,
                        "slug": slug,
                        "title": item["title"],
                        "lora": list(loras),
                        "path": str(out_img),
                        "task_id": tid,
                        "points": round(pts, 2),
                        "status": "SUCCESS",
                    })
                    break
                except Exception as exc:
                    print(f"[{time.strftime('%H:%M:%S')}] [WARN #{idx:02d} try {attempt}] {exc}", flush=True)
                    if attempt == 3:
                        results.append({"index": idx, "slug": slug, "status": "FAILED", "error": str(exc)})
                    else:
                        time.sleep(3)

            (OUT_DIR / "batch_summary.json").write_text(
                json.dumps(
                    {
                        "completed": sum(1 for x in results if x["status"] == "SUCCESS"),
                        "total_points": round(total_pts, 2),
                        "items": results,
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )

    print(f"\n=== ALL 7 RESTORED PORTRAITS DONE: {len(results)}/7, total={total_pts:.2f} pts -> {OUT_DIR} ===", flush=True)


if __name__ == "__main__":
    main()
