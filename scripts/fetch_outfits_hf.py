"""Zero-cost Open-Source AI Garment Library Importer (Hugging Face Datasets Server).

Sources (HTTP 200 public, no login/token needed, designed specifically for AI virtual try-on):
- forgeml/viton_hd      : 1024x768 clean flat-lay garment (`cloth`) + text `caption`
- RGBench/garment_assets: Clean garment assets (`image`) + `label`

Usage:
  uv --directory d:\末流 run python scripts/fetch_outfits_hf.py --count 12
  uv --directory d:\末流 run python scripts/fetch_outfits_hf.py --dataset RGBench/garment_assets --count 10 --offset 0
"""
from __future__ import annotations
import argparse, json, re, sys
from pathlib import Path
import httpx

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.asset_catalog import AssetCatalog


def infer_tag(text: str) -> str:
    t = text.lower()
    if any(k in t for k in ("pleated", "plaid", "uniform", "collar", "school", "jk", "skirt")):
        return "jk"
    if any(k in t for k in ("lace", "sheer", "mesh", "black", "corset", "off-shoulder", "velvet", "bodycon")):
        return "heisi"
    if any(k in t for k in ("knit", "cardigan", "pink", "pastel", "floral", "ruffle", "bow", "white", "cream", "sweater", "blouse")):
        return "sweet"
    return "fashion"


def fetch_from_hf(dataset: str, count: int, offset: int, keyword: str = "") -> list[dict]:
    cat = AssetCatalog()
    saved: list[dict] = []
    batch_size = min(40, max(count * 2, 20))
    kw = keyword.strip().lower()

    with httpx.Client(timeout=45, follow_redirects=True) as client:
        r = client.get(
            "https://datasets-server.huggingface.co/rows",
            params={"dataset": dataset, "config": "default", "split": "train", "offset": offset, "length": batch_size},
        )
        r.raise_for_status()
        rows = r.json().get("rows", [])

        for entry in rows:
            if len(saved) >= count:
                break
            row = entry.get("row", {})
            img_field = row.get("cloth") or row.get("image")
            if not isinstance(img_field, dict) or not img_field.get("src"):
                continue
            caption = str(row.get("caption") or row.get("label") or f"garment_{entry.get('row_idx', 0)}")
            if kw and kw not in caption.lower():
                continue

            tag = infer_tag(caption)
            img_url = img_field["src"]
            resp = client.get(img_url)
            if resp.status_code != 200 or len(resp.content) < 5000:
                continue

            ext = ".jpg" if "jpeg" in resp.headers.get("content-type", "").lower() else ".png"
            slug = re.sub(r"[^a-zA-Z0-9]+", "_", caption[:32]).strip("_") or f"item_{entry.get('row_idx', 0)}"
            dest_dir = cat.root / "outfits" / tag
            dest_dir.mkdir(parents=True, exist_ok=True)
            dest = dest_dir / f"hf_{dataset.split('/')[-1]}_{entry.get('row_idx', 0)}_{slug}{ext}"
            dest.write_bytes(resp.content)

            item = cat.register(
                dest,
                category="outfits",
                tag=tag,
                title=caption[:80],
                prompt_hint=caption[:200],
                copy_file=False,
            )
            saved.append(item)
            print(f"[+{len(saved)}/{count}] ({tag}) {dest.name} | {caption[:60]}")

    return saved


def main() -> None:
    p = argparse.ArgumentParser(description="从 Hugging Face 开源虚拟试衣数据集批量拉取干净服装素材")
    p.add_argument("--dataset", default="forgeml/viton_hd", help="HF 数据集名称（默认 forgeml/viton_hd，也可用 RGBench/garment_assets）")
    p.add_argument("--count", type=int, default=12)
    p.add_argument("--offset", type=int, default=0)
    p.add_argument("--keyword", default="", help="可选英文关键词过滤（如 dress / knit / lace / black / skirt）")
    args = p.parse_args()
    items = fetch_from_hf(args.dataset, args.count, args.offset, args.keyword)
    print(f"\n完成：共入库 {len(items)} 件开源服装素材至 d:\\末流\\data\\library\\outfits\\")


if __name__ == "__main__":
    main()
