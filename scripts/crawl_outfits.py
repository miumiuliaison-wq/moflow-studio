"""Automated Domestic + International Full-Body Women's Outfit Crawler & Local CPU AI Auditor.

1. Collects candidate images from verified public sources (no CAPTCHA/anti-bot bypass):
   - Domestic: Public Bing e-commerce CDN index (Taobao/Tmall/JD/1688/PDD) + Huaban public API
   - International: 9 verified public Shopify women's fashion stores
   - Local: Optional --local-dir folder import
2. Downloads each candidate to a temp folder, runs 3-tier local CPU QC (backend/outfit_qc.py):
   - Portrait resolution & sharpness, perceptual dHash dedup
   - Single-person full-body skeleton check via MediaPipe PoseLandmarker
   - Bilingual style/season tagging + optional local Ollama VLM semantic review (--ollama)
3. Saves passing outfits as BOTH:
   - <idx>_<platform>_<slug>_full.jpg (full-body preview)
   - <idx>_<platform>_<slug>_headless.jpg (auto-cropped at neck for RunningHub 2021150820246495234)
   Registers headless garments in AssetCatalog and writes full JSON report.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.asset_catalog import AssetCatalog
from backend.outfit_connectors import build_http_session, fetch_outfit_candidates
from backend.outfit_qc import audit_outfit_image, make_headless_crop


def _clean_slug(raw: str) -> str:
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f\s]+', "_", str(raw or "")).strip("._")
    return text[:36] or "outfit"


def _download_image(session, url: str, dest: Path) -> bool:
    try:
        headers = {}
        if "huaban.com" in url:
            headers["Referer"] = "https://huaban.com/"
        elif "alicdn.com" in url:
            headers["Referer"] = "https://www.taobao.com/"
        elif "360buyimg.com" in url:
            headers["Referer"] = "https://www.jd.com/"
        r = session.get(url, headers=headers, timeout=20)
        if r.status_code != 200 or len(r.content) < 18_000:
            return False
        ctype = (r.headers.get("content-type") or "").lower()
        if ctype and not any(t in ctype for t in ("image/", "octet-stream")):
            return False
        dest.write_bytes(r.content)
        return True
    except Exception:
        return False


def run_outfit_crawl(
    prompt: str = "",
    style: str = "all",
    region: str = "domestic",
    target: int = 20,
    out_dir: Path | str | None = None,
    use_ollama: bool = False,
    ollama_model: str = "qwen2.5vl:3b",
    local_dir: str | None = None,
    require_full_body: bool = True,
    exclude_words: list[str] | None = None,
) -> dict[str, Any]:
    folder_name = f"{style}_{region}" if not local_dir else f"{style}_local"
    dest_dir = Path(out_dir) if out_dir else (ROOT / "data" / "library" / "outfits" / folder_name)
    dest_dir.mkdir(parents=True, exist_ok=True)
    report_path = dest_dir / "crawl_outfit_report.json"

    tmp_dir = Path(tempfile.gettempdir()) / f"moflow_outfit_crawl_{dest_dir.name}"
    tmp_dir.mkdir(parents=True, exist_ok=True)

    cat = AssetCatalog()
    session = build_http_session()

    print(f"[START] 服装爬取与本地AI全身审核 | prompt='{prompt}' style={style} region={region} target={target} -> {dest_dir}", flush=True)
    candidates = fetch_outfit_candidates(
        prompt=prompt,
        style=style,
        region=region,
        limit=max(target * 6, 90),
        local_dir=local_dir,
        exclude_words=exclude_words,
    )
    print(f"[FETCH] 汇总去重候选 {len(candidates)} 张", flush=True)

    passed_list: list[dict[str, Any]] = []
    rejected_list: list[dict[str, Any]] = []
    seen_hashes: set[str] = set()

    for idx, cand in enumerate(candidates, 1):
        if len(passed_list) >= target:
            break
        tmp_img = Path(cand.local_path) if cand.local_path else (tmp_dir / f"cand_{idx:04d}.jpg")
        if not cand.local_path:
            if not _download_image(session, cand.url, tmp_img):
                rejected_list.append({"url": cand.url, "title": cand.title, "platform": cand.platform, "stage": "download", "reasons": ["下载失败或非有效图片"]})
                continue

        qc = audit_outfit_image(
            tmp_img,
            title=cand.title,
            tags=cand.tags,
            style_hint=cand.style_hint,
            prompt=prompt,
            require_full_body=require_full_body,
            use_ollama=use_ollama,
            ollama_model=ollama_model,
        )
        dhash = qc.get("dhash", "")
        if qc["passed"] and dhash and dhash in seen_hashes:
            qc["passed"] = False
            qc["reasons"].append("重复图片(pHash去重)")

        if qc["passed"]:
            seen_hashes.add(dhash)
            num = len(passed_list) + 1
            slug = _clean_slug(cand.title)
            full_dest = dest_dir / f"{num:02d}_{cand.platform}_{slug}_full.jpg"
            headless_dest = dest_dir / f"{num:02d}_{cand.platform}_{slug}_headless.jpg"
            if cand.local_path:
                shutil.copy2(tmp_img, full_dest)
            else:
                shutil.move(str(tmp_img), str(full_dest))
            headless_ok = make_headless_crop(full_dest, headless_dest, qc.get("neck_y_ratio"))
            reg_path = headless_dest if headless_ok else full_dest
            reg_tag = qc["meta"]["primary_style"]
            cat.register(
                reg_path,
                category="outfits",
                tag=reg_tag,
                title=cand.title,
                prompt_hint=f"{cand.region}/{cand.platform}/{reg_tag}/{qc['meta']['season']}",
                qc_report=qc,
                copy_file=False,
            )
            entry = {
                "index": num,
                "url": cand.url,
                "title": cand.title,
                "source": cand.source,
                "region": cand.region,
                "platform": cand.platform,
                "full_path": str(full_dest),
                "headless_path": str(headless_dest) if headless_ok else "",
                "qc": qc,
            }
            passed_list.append(entry)
            print(
                f"  [PASS {num:02d}/{target}] [{cand.platform}] ({qc['resolution']} span={qc['body_span']} style={reg_tag}/{qc['meta']['season']}) | {cand.title[:34]}",
                flush=True,
            )
        else:
            if not cand.local_path:
                tmp_img.unlink(missing_ok=True)
            rejected_list.append({
                "url": cand.url,
                "title": cand.title,
                "platform": cand.platform,
                "stage": "local_qc",
                "reasons": qc["reasons"],
            })
            print(f"  [SKIP] [{cand.platform}] -> {'；'.join(qc['reasons'][:2])}", flush=True)

        report_path.write_text(
            json.dumps(
                {
                    "prompt": prompt,
                    "style": style,
                    "region": region,
                    "target": target,
                    "passed_count": len(passed_list),
                    "rejected_count": len(rejected_list),
                    "passed": passed_list,
                    "rejected": rejected_list,
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        time.sleep(0.15)

    shutil.rmtree(tmp_dir, ignore_errors=True)
    summary = {
        "out_dir": str(dest_dir),
        "report_path": str(report_path),
        "passed_count": len(passed_list),
        "rejected_count": len(rejected_list),
        "passed": passed_list,
    }
    print(f"\n[DONE] 完成：通过 {len(passed_list)}/{target} 套，拦截 {len(rejected_list)} 张。报告：{report_path}", flush=True)
    return summary


def main() -> None:
    p = argparse.ArgumentParser(description="国内外女性全身服装爬取与本地AI视觉审核插件")
    p.add_argument("--prompt", default="", help="搜索提示词（如：女大学生 可爱 冬季毛衣 / 性感 修身 连衣裙）")
    p.add_argument("--style", choices=["cute", "sexy", "dorm", "college", "all"], default="all")
    p.add_argument("--region", choices=["domestic", "intl", "all"], default="domestic")
    p.add_argument("--target", type=int, default=20, help="目标通过审核的全身服装套数")
    p.add_argument("--out-dir", default=None)
    p.add_argument("--local-dir", default=None, help="本地图片目录批量审核与无头裁切")
    p.add_argument("--ollama", action="store_true", help="启用本地 Ollama VLM (qwen2.5vl) 语义复筛")
    p.add_argument("--ollama-model", default="qwen2.5vl:3b")
    p.add_argument("--allow-half-body", action="store_true", help="允许半身图（默认严格全身）")
    p.add_argument("--exclude", nargs="*", default=[], help="排除标题关键词（如：秋衣 秋裤 保暖内衣 睡衣）")
    args = p.parse_args()

    run_outfit_crawl(
        prompt=args.prompt,
        style=args.style,
        region=args.region,
        target=args.target,
        out_dir=args.out_dir,
        use_ollama=args.ollama,
        ollama_model=args.ollama_model,
        local_dir=args.local_dir,
        require_full_body=not args.allow_half_body,
        exclude_words=args.exclude,
    )


if __name__ == "__main__":
    main()
