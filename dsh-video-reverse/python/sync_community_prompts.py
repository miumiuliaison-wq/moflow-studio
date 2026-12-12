r"""Sync newly discovered high-star GitHub video/image prompt repositories into local index_v3.json.

Pure Markdown text only (< 2MB total) — ZERO model weight downloads.
Preserves existing d:\末流\data\prompts\community\index.json untouched and writes merged index_v3.json.
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx

COMMUNITY_DIR = Path(r"d:\末流\data\prompts\community")
BASE_INDEX = COMMUNITY_DIR / "index.json"
V3_INDEX = COMMUNITY_DIR / "index_v3.json"

NEW_REPOS: list[dict[str, Any]] = [
    {
        "id": "semonxue-awesome-video-prompts",
        "repo": "Semonxue/awesome-video-prompts",
        "urls": [
            "https://raw.githubusercontent.com/Semonxue/awesome-video-prompts/main/README.md",
            "https://raw.githubusercontent.com/Semonxue/awesome-video-prompts/master/README.md",
        ],
        "default_model": "multi_video",
        "tags": ["video", "kling", "hailuo", "seedance", "veo", "camera"],
    },
    {
        "id": "bako02-flux2-prompt-guide",
        "repo": "bako02/flux2-prompt-guide",
        "urls": [
            "https://raw.githubusercontent.com/bako02/flux2-prompt-guide/main/README.md",
            "https://raw.githubusercontent.com/bako02/flux2-prompt-guide/master/README.md",
        ],
        "default_model": "flux",
        "tags": ["flux", "image", "photoreal", "lighting", "composition", "anti-slop"],
    },
    {
        "id": "youmind-awesome-seedance-2-prompts",
        "repo": "YouMind-OpenLab/awesome-seedance-2-prompts",
        "urls": [
            "https://raw.githubusercontent.com/YouMind-OpenLab/awesome-seedance-2-prompts/main/README.md",
            "https://raw.githubusercontent.com/YouMind-OpenLab/awesome-seedance-2-prompts/master/README.md",
        ],
        "default_model": "seedance_video",
        "tags": ["video", "seedance", "ugc", "cinematic", "portrait", "camera"],
    },
    {
        "id": "ofoxai-awesome-ai-video-refresh",
        "repo": "ofoxai/awesome-ai-video-prompts",
        "urls": [
            "https://raw.githubusercontent.com/ofoxai/awesome-ai-video-prompts/main/README.md",
            "https://raw.githubusercontent.com/ofoxai/awesome-ai-video-prompts/master/README.md",
        ],
        "default_model": "hailuo_wan",
        "tags": ["video", "hailuo", "wan", "seedance", "cases"],
    },
]


def _extract_prompt_blocks(md_text: str, repo_cfg: dict[str, Any], max_items: int = 40) -> list[dict[str, Any]]:
    """Extract clean fenced code blocks or blockquotes that look like actual image/video prompts."""
    entries: list[dict[str, Any]] = []
    seen: set[str] = set()

    # Track nearest preceding heading for context title
    blocks = re.finditer(r"(?:^#{2,4}\s+([^\n]+)\n)?(?:[^`]*?)```(?:text|prompt|markdown|json|)?\s*\n(.*?)\n```", md_text, flags=re.M | re.S)
    for idx, m in enumerate(blocks, start=1):
        heading = (m.group(1) or "").strip()
        body = m.group(2).strip()
        if len(body) < 40 or len(body) > 1600:
            continue
        # Skip shell/code install snippets
        if re.search(r"\b(pip install|npm install|git clone|import |def |function |curl |docker )\b", body):
            continue
        norm_key = body[:120].lower()
        if norm_key in seen:
            continue
        seen.add(norm_key)

        low = (heading + " " + body).lower()
        inferred_tags = list(repo_cfg["tags"])
        for kw in ("portrait", "candid", "street", "indoor", "dance", "fashion", "outfit", "close-up", "full body", "static", "dolly", "pan", "tracking", "handheld", "anime", "lighting", "bokeh"):
            if kw in low and kw not in inferred_tags:
                inferred_tags.append(kw)

        entries.append({
            "id": f"{repo_cfg['id']}_{idx:03d}",
            "source": repo_cfg["id"],
            "model": repo_cfg["default_model"],
            "tags": inferred_tags[:10],
            "title": heading[:90] or f"{repo_cfg['repo']} prompt #{idx}",
            "prompt": body,
        })
        if len(entries) >= max_items:
            break

    return entries


def sync_community_prompts(timeout_sec: float = 15.0) -> dict[str, Any]:
    COMMUNITY_DIR.mkdir(parents=True, exist_ok=True)
    base_entries: list[dict[str, Any]] = []
    if BASE_INDEX.is_file():
        try:
            base_entries = json.loads(BASE_INDEX.read_text(encoding="utf-8")).get("entries", [])
        except Exception:
            base_entries = []

    synced_repos: list[dict[str, Any]] = []
    failed_repos: list[dict[str, str]] = []
    new_entries: list[dict[str, Any]] = []

    with httpx.Client(timeout=timeout_sec, follow_redirects=True) as client:
        for cfg in NEW_REPOS:
            fetched_text = None
            used_url = ""
            last_err = ""
            for url in cfg["urls"]:
                try:
                    r = client.get(url)
                    if r.status_code == 200 and len(r.text) > 500:
                        fetched_text = r.text
                        used_url = url
                        break
                    last_err = f"HTTP {r.status_code}"
                except Exception as exc:
                    last_err = f"{type(exc).__name__}: {exc}"

            if not fetched_text:
                failed_repos.append({"id": cfg["id"], "repo": cfg["repo"], "error": last_err})
                continue

            md_file = COMMUNITY_DIR / f"{cfg['id']}.md"
            md_file.write_text(fetched_text, encoding="utf-8")
            extracted = _extract_prompt_blocks(fetched_text, cfg, max_items=40)
            new_entries.extend(extracted)
            synced_repos.append({
                "id": cfg["id"],
                "repo": cfg["repo"],
                "url": used_url,
                "saved_path": str(md_file.resolve()),
                "bytes": len(fetched_text.encode("utf-8")),
                "extracted_prompts": len(extracted),
            })

    # Deduplicate merged entries by prompt prefix
    merged: list[dict[str, Any]] = []
    seen_prefix: set[str] = set()
    for e in base_entries + new_entries:
        p = str(e.get("prompt", "")).strip()
        key = p[:100].lower()
        if not p or key in seen_prefix:
            continue
        seen_prefix.add(key)
        merged.append(e)

    out = {
        "updated_at": datetime.now().isoformat(timespec="seconds"),
        "base_entries": len(base_entries),
        "added_entries": max(0, len(merged) - len(base_entries)),
        "total_entries": len(merged),
        "synced_repos": synced_repos,
        "failed_repos": failed_repos,
        "entries": merged,
    }
    V3_INDEX.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    return {
        "ok": True,
        "index_path": str(V3_INDEX.resolve()),
        "base_entries": out["base_entries"],
        "added_entries": out["added_entries"],
        "total_entries": out["total_entries"],
        "synced_repos": synced_repos,
        "failed_repos": failed_repos,
    }


if __name__ == "__main__":
    print(json.dumps(sync_community_prompts(), ensure_ascii=False, indent=2))
