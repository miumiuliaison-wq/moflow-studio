from __future__ import annotations

import json
import subprocess
import sys
from io import BytesIO
from pathlib import Path

import numpy as np
from PIL import Image

from backend.anime_connectors import AnimeCandidate, resolve_character_tag
from backend.anime_qc import audit_anime_bytes, prefilter_candidate_tags


def _make_png_bytes(w: int, h: int, colorful: bool = True, seed: int = 1) -> bytes:
    rng = np.random.default_rng(seed)
    if colorful:
        arr = rng.integers(30, 240, size=(h, w, 3), dtype=np.uint8)
        arr[:, :, 0] = np.clip(arr[:, :, 0] // 2 + 120, 0, 255)
    else:
        g = rng.integers(80, 180, size=(h, w), dtype=np.uint8)
        arr = np.stack([g, g, g], axis=-1)
    buf = BytesIO()
    Image.fromarray(arr).save(buf, format="PNG")
    return buf.getvalue()


def test_character_alias_resolution():
    r1 = resolve_character_tag("雷电将军")
    assert r1["booru_tag"] == "raiden_shogun"
    r2 = resolve_character_tag("初音未来")
    assert r2["booru_tag"] == "hatsune_miku"
    r3 = resolve_character_tag("芙莉莲")
    assert r3["booru_tag"] == "frieren"


def test_prefilter_rejects_multi_comic_and_cropped():
    good = AnimeCandidate(
        source="danbooru", post_id="1", url="https://x/1.jpg",
        width=1200, height=1800, score=90, tags=["1girl", "solo", "full_body", "standing"],
    )
    ok, reasons = prefilter_candidate_tags(good, require_full_body=True)
    assert ok is True and reasons == []

    bad_crop = AnimeCandidate(
        source="danbooru", post_id="2", url="https://x/2.jpg",
        width=1200, height=1800, score=90, tags=["1girl", "solo", "upper_body", "portrait"],
    )
    ok2, r2 = prefilter_candidate_tags(bad_crop, require_full_body=True)
    assert ok2 is False and "cropped_not_full_body" in r2

    bad_multi = AnimeCandidate(
        source="danbooru", post_id="3", url="https://x/3.jpg",
        width=1200, height=1800, score=90, tags=["2girls", "full_body", "comic"],
    )
    ok3, r3 = prefilter_candidate_tags(bad_multi, require_full_body=True)
    assert ok3 is False and any("banned_tags" in x for x in r3)


def test_anime_qc_resolution_color_and_dedup():
    cand = AnimeCandidate(
        source="danbooru", post_id="10", url="https://x/10.png",
        width=900, height=1400, score=120, favorites=80, tags=["1girl", "solo", "full_body"],
    )
    good_bytes = _make_png_bytes(900, 1400, colorful=True, seed=7)
    seen: list[int] = []
    rep1 = audit_anime_bytes(good_bytes, cand, min_width=650, min_height=900, seen_hashes=seen)
    assert rep1["passed"] is True
    assert rep1["quality_score"] >= 70.0
    seen.append(rep1["dhash_int"])

    # Exact duplicate caught by perceptual dHash
    rep_dup = audit_anime_bytes(good_bytes, cand, min_width=650, min_height=900, seen_hashes=seen)
    assert rep_dup["passed"] is False
    assert "duplicate_image" in rep_dup["reasons"]

    # Monochrome / B&W sketch rejected
    bw_bytes = _make_png_bytes(900, 1400, colorful=False, seed=8)
    rep_bw = audit_anime_bytes(bw_bytes, cand, min_width=650, min_height=900)
    assert rep_bw["passed"] is False
    assert any("monochrome" in r for r in rep_bw["reasons"])

    # Low-res thumbnail rejected
    small_bytes = _make_png_bytes(400, 600, colorful=True, seed=9)
    rep_small = audit_anime_bytes(small_bytes, cand, min_width=650, min_height=900)
    assert rep_small["passed"] is False
    assert any("res_too_low" in r for r in rep_small["reasons"])


def test_cli_anime_resolve_smoke():
    root = Path(__file__).resolve().parent.parent
    proc = subprocess.run(
        [sys.executable, str(root / "scripts" / "moflow_cli.py"), "anime", "resolve", "-c", "芙莉莲"],
        capture_output=True, text=True, encoding="utf-8", check=True,
    )
    data = json.loads(proc.stdout)
    assert data["booru_tag"] == "frieren"
