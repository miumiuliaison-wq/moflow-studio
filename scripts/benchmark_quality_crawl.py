"""Compare bounded attachment processing with a repeatable local HTTP workload."""
import argparse
import asyncio
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
from pathlib import Path
from random import Random
import sys
from tempfile import TemporaryDirectory
from threading import Lock, Thread
import time

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent


def run(args):
    sys.path.insert(0, str(args.backend_root))
    from backend import quality_pipeline
    from backend.quality_config import QualityConfig, QualityRequest
    from backend.universal_crawler import UniversalCrawler

    pictures = {}
    links = []
    random = Random(24)
    published = datetime.fromtimestamp(time.time() - 43200, timezone.utc).isoformat()
    for number in range(args.items):
        title = "穿搭 " + "".join(random.choices("ABCDEFGHJKLMNPQRSTUVWXYZ", k=30))
        image = Image.new("RGB", (320, 480), (40 + number % 175, 68, 92))
        ImageDraw.Draw(image).rectangle((30, 30, 230, 80 + number % 390), fill=(230, number % 245, 140))
        buffer = BytesIO()
        image.save(buffer, "JPEG")
        pictures[f"/photo-{number}.jpg"] = buffer.getvalue()
        data = {"@type": "SocialMediaPosting", "headline": title, "description": title,
                "author": {"name": f"fixture-{number}"},
                "datePublished": published, "image": {"contentUrl": f"/photo-{number}.jpg",
                "license": "https://creativecommons.org/licenses/by/4.0/"},
                "interactionStatistic": {"interactionType": "LikeAction", "userInteractionCount": 1000}}
        pictures[f"/post-{number}"] = ('<main>' + title + '<script type="application/ld+json">'
                                      + json.dumps(data) + '</script></main>').encode()
        links.append(f'<a href="/post-{number}">{title}</a>')
    pictures["/"] = ("<main>" + "".join(links) + "</main>").encode()
    counters = {"active": 0, "peak": 0, "attachments": 0, "first_attachment": None}
    lock = Lock()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            content = pictures.get(self.path)
            media = self.path.endswith(".jpg")
            if media:
                with lock:
                    if counters["first_attachment"] is None:
                        counters["first_attachment"] = time.perf_counter()
                    counters["active"] += 1
                    counters["attachments"] += 1
                    counters["peak"] = max(counters["peak"], counters["active"])
            try:
                if media:
                    time.sleep(args.latency_ms / 1000)
                self.send_response(200 if content else 404)
                self.send_header("Content-Type", "image/jpeg" if media else "text/html")
                self.send_header("Content-Length", str(len(content or b"")))
                self.end_headers()
                self.wfile.write(content or b"")
            finally:
                if media:
                    with lock:
                        counters["active"] -= 1

        def log_message(self, *_): pass

    def fixed_gate(_source, _post, _config, **_kwargs):
        time.sleep(args.gate_ms / 1000)
        return {"passed": True, "width": 320, "height": 480, "duration": 0, "framing_label": "full_body",
                "framing_subtag": "full_feet", "framing_confidence": .95, "style_tags": []}

    quality_pipeline.audit_quality_media = fixed_gate
    config = QualityConfig.load()
    config.allow_loopback = True
    config.request_interval = 0
    config.max_path_pages = args.items + 1
    config.max_pages = args.items + 1
    if hasattr(config, "download_concurrency"):
        config.download_concurrency = args.workers
        config.per_host_concurrency = args.workers
        config.vision_mode = "fast_cpu"
    with TemporaryDirectory(prefix="moflow-benchmark-") as folder, ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            seed = f"http://127.0.0.1:{server.server_port}/"
            request = QualityRequest(theme="穿搭", seeds=[seed], run_id="benchmark", limit=args.items)
            started = time.perf_counter()
            report = asyncio.run(UniversalCrawler().crawl_quality_theme(request, root=Path(folder), config=config))
            finished = time.perf_counter()
            seconds = finished - started
        finally:
            server.shutdown()
            worker.join()

    if report["indexed_assets"] != args.items:
        raise RuntimeError(f"预期 {args.items} 个素材，实际 {report['indexed_assets']}，{report['rank_rejections']}")
    return {"items": args.items, "indexed": report["indexed_assets"], "attachments": counters["attachments"],
            "peak_http_transfers": counters["peak"], "elapsed_seconds": round(seconds, 3),
            "attachment_window_seconds": round(finished - counters["first_attachment"], 3),
            "request_interval_seconds": 0,
            "items_per_second": round(args.items / seconds, 3), "fixed_http_latency_ms": args.latency_ms,
            "fixed_test_gate_ms": args.gate_ms, "workload": "real loopback HTTP, synthetic images and fixed-cost test gate"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backend-root", type=Path, default=ROOT)
    parser.add_argument("--items", type=int, default=30)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--latency-ms", type=int, default=150)
    parser.add_argument("--gate-ms", type=int, default=35)
    args = parser.parse_args()
    print(json.dumps(run(args), indent=2, ensure_ascii=False))
