"""Automated College-Girl Simple Dance Crawler + Zero-Cost Local CPU Vision QC.

1. Searches Bilibili (no login needed, Chrome TLS impersonation via curl_cffi) for casual, simple,
   sweet college-girl solo dances / gesture dances (6-20s, excluding pro/group/tutorial clips).
2. Downloads each candidate MP4 to a temp folder.
3. Audits every candidate using local pure-CPU vision QC (backend/local_vision_qc.py):
   - Vertical (height >= width), 5-20.5s, crisp resolution
   - Single person, clear front-facing face on frame 1, high face-visible ratio (no face-blocking)
   - Optional local Ollama VLM check (--ollama)
4. Saves passing videos into d:/末流/data/library/dances/college_passed/ & registers in AssetCatalog;
   deletes failing videos and writes full report to d:/末流/data/library/dances/crawl_qc_report.json.
"""
from __future__ import annotations
import argparse, hashlib, json, re, shutil, sys, tempfile, time
from pathlib import Path
import certifi
from curl_cffi import requests

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.asset_catalog import AssetCatalog
from backend.local_vision_qc import audit_dance_video

DEFAULT_QUERIES = [
    "女大学生 宿舍 手势舞",
    "甜妹 手势舞 竖屏",
    "女大 可爱 简单 舞蹈",
    "宿舍 简单 舞蹈 可爱",
    "甜甜的手势舞 甜妹",
    "女大学生 日常 手势舞",
    "可爱 女生 网红舞 简单",
]

EXCLUDE_WORDS = (
    "教程", "教学", "分解", "慢动作", "合集", "混剪", "男", "双人", "多人",
    "齐舞", "街舞", "爵士", "专业", "艺考", "舞台", "公演", "live", "mv",
    "二次元", "动漫", "手书", "mmd", "游戏", "猫", "狗", "萌宠", "ai", "虚拟",
)


def parse_duration(val) -> int:
    if isinstance(val, (int, float)):
        return int(val)
    text = str(val or "").strip()
    if ":" in text:
        parts = [int(p) for p in text.split(":") if p.isdigit()]
        if len(parts) == 2:
            return parts[0] * 60 + parts[1]
        if len(parts) == 3:
            return parts[0] * 3600 + parts[1] * 60 + parts[2]
    return int(text) if text.isdigit() else 0


def clean_title(raw: str) -> str:
    text = re.sub(r"<[^>]+>", "", str(raw or ""))
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f\s]+', "_", text).strip("._")
    return text[:42] or "dance"


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _video_dhashes(path: Path) -> list[int]:
    """Compute 3 perceptual 64-bit dHashes (20%, 50%, 80% frames) to catch re-uploads under new BVIDs."""
    import cv2
    cap = cv2.VideoCapture(str(path))
    if not cap.isOpened():
        return []
    hashes: list[int] = []
    try:
        total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        indices = [max(0, int(total * f)) for f in (0.2, 0.5, 0.8)] if total > 5 else [0]
        for idx in indices:
            cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
            ok, frame = cap.read()
            if not ok or frame is None:
                continue
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            small = cv2.resize(gray, (9, 8), interpolation=cv2.INTER_AREA)
            bits = 0
            for y in range(8):
                row = small[y]
                for x in range(8):
                    bits = (bits << 1) | (1 if int(row[x]) > int(row[x + 1]) else 0)
            hashes.append(bits)
    finally:
        cap.release()
    return hashes


def _is_visual_dup(new_hashes: list[int], existing_sig_list: list[list[int]], max_hamming: int = 8) -> bool:
    if not new_hashes:
        return False
    for old_hashes in existing_sig_list:
        if len(old_hashes) != len(new_hashes):
            continue
        matches = sum(1 for a, b in zip(new_hashes, old_hashes) if (a ^ b).bit_count() <= max_hamming)
        if matches >= 2 or (len(new_hashes) == 1 and matches == 1):
            return True
    return False


def build_session() -> requests.Session:
    ca = Path(tempfile.gettempdir()) / "moflow_cacert.pem"
    if not ca.exists():
        shutil.copy2(certifi.where(), ca)
    s = requests.Session(impersonate="chrome124", verify=str(ca))
    s.headers.update({
        "Referer": "https://www.bilibili.com/",
        "Accept-Language": "zh-CN,zh;q=0.9",
    })
    # Seed buvid3/buvid4 directly from fast SPI endpoint (with retry)
    for attempt in range(3):
        try:
            spi = s.get("https://api.bilibili.com/x/frontend/finger/spi", timeout=15).json()
            if spi.get("code") == 0:
                data = spi.get("data") or {}
                if data.get("b_3"):
                    s.cookies.set("buvid3", data["b_3"], domain=".bilibili.com")
                if data.get("b_4"):
                    s.cookies.set("buvid4", data["b_4"], domain=".bilibili.com")
                break
        except Exception as e:
            if attempt == 2:
                print(f"[WARN] cookie seed failed: {e}", flush=True)
            time.sleep(1.5)
    return s


def search_bili(s: requests.Session, keyword: str, pages: int = 3) -> list[dict]:
    found: list[dict] = []
    for page in range(1, pages + 1):
        try:
            r = s.get(
                "https://api.bilibili.com/x/web-interface/search/type",
                params={"search_type": "video", "keyword": keyword, "duration": "1", "page": str(page)},
                timeout=20,
            )
            if r.status_code != 200:
                print(f"[WARN] search HTTP {r.status_code} for {keyword} p{page}", flush=True)
                break
            body = r.json()
            if body.get("code") != 0:
                print(f"[WARN] search code={body.get('code')} msg={body.get('message')} for {keyword}", flush=True)
                break
            results = (body.get("data") or {}).get("result") or []
            if not results:
                break
            for item in results:
                bvid = str(item.get("bvid") or "")
                title = re.sub(r"<[^>]+>", "", str(item.get("title") or ""))
                dur = parse_duration(item.get("duration"))
                if not bvid or not (6 <= dur <= 20):
                    continue
                low = title.lower()
                if any(bad in low for bad in EXCLUDE_WORDS):
                    continue
                found.append({"bvid": bvid, "title": title, "duration": dur, "author": str(item.get("author") or ""), "keyword": keyword})
            time.sleep(0.8)
        except Exception as e:
            print(f"[WARN] search error ({keyword} p{page}): {e}", flush=True)
            break
    return found


def download_bili_mp4(s: requests.Session, bvid: str, dest: Path) -> bool:
    try:
        v = s.get(f"https://api.bilibili.com/x/web-interface/view?bvid={bvid}", headers={"Referer": f"https://www.bilibili.com/video/{bvid}/"}, timeout=15).json()
        if v.get("code") != 0:
            return False
        cid = v["data"]["cid"]
        p = s.get(
            f"https://api.bilibili.com/x/player/playurl?bvid={bvid}&cid={cid}&qn=64&fnval=1&platform=html5&high_quality=1",
            headers={"Referer": f"https://www.bilibili.com/video/{bvid}/"},
            timeout=15,
        ).json()
        if p.get("code") != 0:
            return False
        durls = (p.get("data") or {}).get("durl") or []
        if not durls:
            return False
        url = durls[0]["url"]
        r = s.get(url, headers={"Referer": "https://www.bilibili.com/"}, timeout=45)
        if r.status_code != 200 or len(r.content) < 100_000:
            return False
        dest.write_bytes(r.content)
        return True
    except Exception:
        return False


def main() -> None:
    parser = argparse.ArgumentParser(description="全自动爬取 + 本地零额度视觉审核 20 条单人舞蹈视频")
    parser.add_argument("--target", type=int, default=20, help="目标通过审核的视频数量")
    parser.add_argument("--queries", nargs="+", default=DEFAULT_QUERIES, help="自定义搜索关键词列表")
    parser.add_argument("--tag", default="gesture", help="入库标签")
    parser.add_argument("--ollama", action="store_true", help="是否同时启用本地 Ollama 轻量视觉模型复筛")
    parser.add_argument("--pages", type=int, default=4, help="每个关键词搜索页数")
    parser.add_argument("--out-dir", default=str(ROOT / "data" / "library" / "dances" / "college_passed"))
    args = parser.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    tmp_dir = Path(tempfile.gettempdir()) / f"moflow_dance_crawl_{out_dir.name}"
    tmp_dir.mkdir(parents=True, exist_ok=True)
    report_path = out_dir.parent / f"{out_dir.name}_report.json"

    cat = AssetCatalog()
    s = build_session()

    dances_root = ROOT / "data" / "library" / "dances"
    seen_bvids: set[str] = set()
    seen_sha256: set[str] = set()
    seen_dhashes: list[list[int]] = []
    for existing_mp4 in dances_root.rglob("*.mp4"):
        m = re.search(r"(BV[0-9A-Za-z]+)", existing_mp4.name)
        if m:
            seen_bvids.add(m.group(1))
        try:
            seen_sha256.add(_file_sha256(existing_mp4))
            dh = _video_dhashes(existing_mp4)
            if dh:
                seen_dhashes.append(dh)
        except Exception:
            pass
    # Also skip previously rejected BVIDs from earlier crawl reports to avoid redundant downloads
    for rpt in dances_root.glob("*report*.json"):
        try:
            data = json.loads(rpt.read_text(encoding="utf-8"))
            for row in (data.get("passed") or []) + (data.get("rejected") or []):
                if row.get("bvid"):
                    seen_bvids.add(str(row["bvid"]))
        except Exception:
            pass

    existing_in_out = sorted(out_dir.glob("*.mp4"))
    start_num = len(existing_in_out)
    candidates: list[dict] = []
    print(f"[START] 目标采集并审核通过 {args.target} 条不重复单人竖屏舞蹈视频 -> {out_dir} (已索引 {len(seen_bvids)} 个历史BV / {len(seen_dhashes)} 条视觉指纹)", flush=True)

    for kw in args.queries:
        rows = search_bili(s, kw, pages=args.pages)
        added = 0
        for row in rows:
            if row["bvid"] not in seen_bvids:
                seen_bvids.add(row["bvid"])
                candidates.append(row)
                added += 1
        print(f"  [SEARCH] '{kw}' -> 命中 {added} 条全新 6~20s 候选（累计 {len(candidates)} 条）", flush=True)
        if len(candidates) >= args.target * 6:
            break

    passed_list: list[dict] = []
    rejected_list: list[dict] = []

    for idx, cand in enumerate(candidates, 1):
        if len(passed_list) >= args.target:
            break
        bvid = cand["bvid"]
        tmp_file = tmp_dir / f"{bvid}.mp4"
        ok = download_bili_mp4(s, bvid, tmp_file)
        if not ok:
            rejected_list.append({**cand, "stage": "download", "reasons": ["下载失败或无HTML5直链"]})
            continue

        file_hash = _file_sha256(tmp_file)
        vid_hashes = _video_dhashes(tmp_file)
        if file_hash in seen_sha256 or _is_visual_dup(vid_hashes, seen_dhashes):
            tmp_file.unlink(missing_ok=True)
            rejected_list.append({**cand, "stage": "dedup", "reasons": ["与已有库内视频内容重复（哈希/视觉指纹命中）"]})
            print(f"  [DUP] {bvid} -> 内容重复，已跳过", flush=True)
            continue

        qc = audit_dance_video(tmp_file, min_duration=5.0, max_duration=20.5, require_vertical=True, use_ollama=args.ollama)
        if qc["passed"]:
            seen_sha256.add(file_hash)
            if vid_hashes:
                seen_dhashes.append(vid_hashes)
            num = start_num + len(passed_list) + 1
            dest = out_dir / f"{num:02d}_{bvid}_{clean_title(cand['title'])}.mp4"
            shutil.move(str(tmp_file), str(dest))
            cat.register(dest, category="dances", tag=args.tag, title=cand["title"], qc_report=qc, copy_file=False)
            entry = {**cand, "path": str(dest), "sha256": file_hash, "qc": qc}
            passed_list.append(entry)
            print(f"  [PASS {len(passed_list):02d}/{args.target}] {bvid} ({qc['duration']}s {qc['resolution']} face={qc['single_face_ratio']}) | {cand['title'][:36]}", flush=True)
        else:
            tmp_file.unlink(missing_ok=True)
            rejected_list.append({**cand, "stage": "local_qc", "reasons": qc["reasons"], "qc": qc})
            print(f"  [SKIP] {bvid} -> {'；'.join(qc['reasons'][:2])}", flush=True)

        # Persist incremental report after every video
        report_path.write_text(
            json.dumps({"target": args.target, "passed_count": len(passed_list), "rejected_count": len(rejected_list), "passed": passed_list, "rejected": rejected_list}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        time.sleep(0.5)

    shutil.rmtree(tmp_dir, ignore_errors=True)
    print(f"\n[DONE] 采集与本地零额度审核结束：通过 {len(passed_list)}/{args.target} 条，拦截 {len(rejected_list)} 条。报告：{report_path}", flush=True)


if __name__ == "__main__":
    main()
