"""Moflow V2 External Plugin CLI — callable directly by external AI agents (Antigravity/Claude/Codex) without DeepSeek.

Commands:
  recommend   Read external memory bank & asset catalog -> output cost-aware next-post plan
  qc          Zero-cost local CPU vision audit for <=20s solo front-facing dance videos
  catalog     List or register character / outfit / scene / dance assets
  run         Execute formulaic 3-route RunningHub v2 pipeline (dance / daily_i2v / photo_set)
  poll        Resume polling an existing RunningHub taskId without double-charging
"""
from __future__ import annotations
import argparse, json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.asset_catalog import AssetCatalog
from backend.local_vision_qc import audit_dance_video
from backend.memory_store import MemoryStore
from backend.posewear_adapter import PoseWearAdapter, COLLECTIONS as PW_COLLECTIONS
from backend.workflow_runner import WorkflowRunner


def cmd_recommend(args) -> None:
    mem = MemoryStore()
    cat = AssetCatalog()
    rem_points = args.points
    if rem_points is None and args.check_balance:
        try:
            st = WorkflowRunner().account_status()
            rem_points = float(st.get("remainPoint") or 0)
        except Exception:
            rem_points = None
    plan = mem.recommend_next_plan(remaining_points=rem_points, preferred_route=args.route)
    plan["persona"] = mem.persona()
    plan["available_counts"] = {k: len(cat.list_items(k)) for k in ("characters", "outfits", "scenes", "dances")}
    plan["picked_character"] = cat.pick("characters", ["anchor"])
    plan["picked_outfit"] = cat.pick("outfits", plan["suggested_outfit_tags"], plan["avoid_outfit_tags"])
    plan["picked_scene"] = cat.pick("scenes", plan["suggested_scene_tags"], plan["avoid_scene_tags"])
    plan["picked_dance"] = cat.pick("dances")
    if rem_points is not None:
        plan["remaining_points"] = rem_points
    print(json.dumps(plan, ensure_ascii=False, indent=2))


def cmd_qc(args) -> None:
    report = audit_dance_video(
        args.video,
        min_duration=args.min_sec,
        max_duration=args.max_sec,
        require_vertical=not args.allow_landscape,
        use_ollama=args.ollama,
        ollama_model=args.ollama_model,
    )
    if report["passed"] and args.register:
        item = AssetCatalog().register(args.video, category="dances", tag=args.tag, title=args.title, qc_report=report)
        report["registered_asset"] = item
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if not report["passed"]:
        sys.exit(2)


def cmd_catalog(args) -> None:
    cat = AssetCatalog()
    if args.action == "list":
        print(json.dumps(cat.list_items(args.category, args.tag), ensure_ascii=False, indent=2))
    elif args.action == "add":
        item = cat.register(args.file, category=args.category, tag=args.tag, title=args.title, prompt_hint=args.hint)
        print(json.dumps(item, ensure_ascii=False, indent=2))


def cmd_run(args) -> None:
    mem = MemoryStore()
    cat = AssetCatalog()
    char = args.character or mem.persona().get("anchor_character")
    if char and not Path(char).is_absolute():
        char = str((ROOT / char).resolve())
    runner = WorkflowRunner(memory=mem)
    res = runner.run_recipe(
        mode=args.mode,
        character_path=char,
        outfit_path=args.outfit,
        scene_path=args.scene,
        scene_prompt=args.scene_prompt,
        motion_prompt=args.motion_prompt,
        reference_video=args.video,
        seconds=args.seconds,
        bounce=args.bounce,
        topic=args.topic,
        outfit_tag=args.outfit_tag,
        scene_tag=args.scene_tag,
        out_dir=args.out_dir,
        wait=not args.no_wait,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))


def cmd_poll(args) -> None:
    import httpx
    runner = WorkflowRunner()
    with httpx.Client(timeout=180, trust_env=False) as c:
        res = runner.poll_and_download(c, args.task_id, Path(args.out))
    print(json.dumps(res, ensure_ascii=False, indent=2))


def cmd_posewear(args) -> None:
    pw = PoseWearAdapter()
    if args.action == "search":
        res = pw.search(collection=args.collection, keyword=args.keyword, limit=args.limit, refresh=args.refresh)
        print(json.dumps(res, ensure_ascii=False, indent=2))
    elif args.action == "fetch":
        res = pw.download_to_catalog(collection=args.collection, item_id=args.id, angle=args.angle, tag=args.tag)
        print(json.dumps(res, ensure_ascii=False, indent=2))


def cmd_outfit(args) -> None:
    if args.action == "crawl":
        from scripts.crawl_outfits import run_outfit_crawl
        res = run_outfit_crawl(
            prompt=args.prompt,
            style=args.style,
            region=args.region,
            target=args.target,
            out_dir=args.out_dir,
            use_ollama=args.ollama,
            local_dir=args.local_dir,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
    elif args.action == "qc":
        from backend.outfit_qc import audit_outfit_image, make_headless_crop
        rep = audit_outfit_image(args.image, prompt=args.prompt, use_ollama=args.ollama)
        if rep["passed"] and args.headless_out:
            rep["headless_saved"] = make_headless_crop(args.image, args.headless_out, rep.get("neck_y_ratio"))
        print(json.dumps(rep, ensure_ascii=False, indent=2))


def cmd_prompt(args) -> None:
    from backend.prompt_library import PromptCompiler, search_prompts, sync_community_prompts

    if args.action == "sync":
        print(json.dumps(sync_community_prompts(), ensure_ascii=False, indent=2))
    elif args.action == "search":
        print(json.dumps(search_prompts(args.q, args.model, args.limit), ensure_ascii=False, indent=2))
    elif args.action == "build":
        res = PromptCompiler.compile(
            model=args.model,
            scene=args.scene,
            hairstyle=args.hairstyle,
            outfit_desc=args.outfit or "image0中的日常学院风穿搭",
            action_beats=args.actions,
            extra_notes=args.extra,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))
    elif args.action == "copy":
        res = PromptCompiler.generate_social_copy(
            title=args.title or "今日穿搭日常",
            hairstyle=args.hairstyle,
            outfit_tag=args.outfit,
            scene_tag=args.scene,
            platform=args.platform,
        )
        print(json.dumps(res, ensure_ascii=False, indent=2))


def cmd_realism(args) -> None:
    from backend.ai_realism_gate import DEFAULT_ANCHOR, audit_directory, audit_realism
    from backend.realism_post import polish_image_realism, polish_video_realism

    if args.action == "audit":
        anchor = args.anchor or DEFAULT_ANCHOR
        if args.dir:
            res = audit_directory(
                args.dir,
                anchor_path=anchor,
                pattern=args.pattern,
                max_ai_prob=args.max_ai_prob,
                min_face_sim=args.min_face_sim,
                use_local_onnx=not args.no_onnx,
                use_sightengine=args.sightengine,
            )
        else:
            res = audit_realism(
                args.media,
                anchor_path=anchor,
                max_ai_prob=args.max_ai_prob,
                min_face_sim=args.min_face_sim,
                use_local_onnx=not args.no_onnx,
                use_sightengine=args.sightengine,
            )
        print(json.dumps(res, ensure_ascii=False, indent=2))
    elif args.action == "polish":
        src = Path(args.media)
        if src.suffix.lower() in {".mp4", ".mov"}:
            res = polish_video_realism(src, args.out, grain_sigma=args.grain, vignette=args.vignette)
        else:
            res = polish_image_realism(src, args.out, grain_sigma=args.grain, vignette=args.vignette)
        print(json.dumps(res, ensure_ascii=False, indent=2))


def cmd_anime(args) -> None:
    if args.action == "resolve":
        from backend.anime_connectors import resolve_character_tag
        print(json.dumps(resolve_character_tag(args.character), ensure_ascii=False, indent=2))
    elif args.action == "crawl":
        from scripts.crawl_anime import run_anime_crawl
        res = run_anime_crawl(
            character=args.character,
            target=args.target,
            mode=args.mode,
            full_body=not args.allow_half_body,
            rating=args.rating,
            extra_tags=args.extra_tags,
            sources=args.sources,
            min_width=args.min_width,
            min_height=args.min_height,
            max_per_char=2 if args.mode == "design" else 0,
            out_dir=args.out_dir,
            register_catalog=not args.no_catalog,
        )
        print(json.dumps({k: v for k, v in res.items() if k != "items"}, ensure_ascii=False, indent=2))


def main() -> None:
    p = argparse.ArgumentParser(description="墨流 V2 外置插件 CLI（公式化三路由 + 本地零额度审核 + 外置记忆库）")
    sub = p.add_subparsers(dest="cmd", required=True)

    p_rec = sub.add_parser("recommend", help="读取外置记忆库与热点，给出今日最省额度选题与频率建议")
    p_rec.add_argument("--route", choices=["dance", "daily_i2v", "photo_set"], default=None)
    p_rec.add_argument("--points", type=float, default=None)
    p_rec.add_argument("--check-balance", action="store_true")

    p_qc = sub.add_parser("qc", help="纯 CPU 零额度本地视频视觉审核（单人/正脸/<=20s）")
    p_qc.add_argument("--video", required=True)
    p_qc.add_argument("--min-sec", type=float, default=5.0)
    p_qc.add_argument("--max-sec", type=float, default=20.5)
    p_qc.add_argument("--allow-landscape", action="store_true")
    p_qc.add_argument("--ollama", action="store_true", help="启用本地 Ollama 轻量视觉模型复筛（0 费用）")
    p_qc.add_argument("--ollama-model", default="qwen2.5vl:3b")
    p_qc.add_argument("--register", action="store_true", help="审核通过后自动入库到 dances/")
    p_qc.add_argument("--tag", default="gesture")
    p_qc.add_argument("--title", default="")

    p_cat = sub.add_parser("catalog", help="管理人物/服装/场景/舞蹈结构化素材库")
    p_cat.add_argument("action", choices=["list", "add"])
    p_cat.add_argument("--category", choices=["characters", "outfits", "scenes", "dances"], default=None)
    p_cat.add_argument("--tag", default="sweet")
    p_cat.add_argument("--file", default="")
    p_cat.add_argument("--title", default="")
    p_cat.add_argument("--hint", default="")

    p_run = sub.add_parser("run", help="执行公式化三路由 RunningHub v2 生产任务")
    p_run.add_argument("--mode", required=True, choices=["dance", "daily_i2v", "photo_set"])
    p_run.add_argument("--character", default="", help="默认自动使用记忆库锁定的固定人物母版")
    p_run.add_argument("--outfit", default=None, help="服装参考图路径（可选）")
    p_run.add_argument("--scene", default=None, help="场景参考图路径（可选）")
    p_run.add_argument("--scene-prompt", default="", help="场景融合/图文编辑提示词")
    p_run.add_argument("--motion-prompt", default="", help="日常微动作图生视频提示词")
    p_run.add_argument("--video", default=None, help="dance 模式参考舞蹈视频路径")
    p_run.add_argument("--seconds", type=int, default=5)
    p_run.add_argument("--bounce", type=float, default=0.35)
    p_run.add_argument("--topic", default="")
    p_run.add_argument("--outfit-tag", default="")
    p_run.add_argument("--scene-tag", default="")
    p_run.add_argument("--out-dir", default=None)
    p_run.add_argument("--no-wait", action="store_true", help="提交最后一步后立即返回 taskId 和输出路径，不阻塞等待")

    p_poll = sub.add_parser("poll", help="断点续查 RunningHub taskId 并落盘")
    p_poll.add_argument("--task-id", required=True)
    p_poll.add_argument("--out", required=True)

    p_pw = sub.add_parser("posewear", help="检索并拉取衣姿 PoseWear 12 大开源参考图库（服装/场景/姿势/表情/光影）")
    p_pw.add_argument("action", choices=["search", "fetch"])
    p_pw.add_argument("--collection", choices=list(PW_COLLECTIONS), default="costume")
    p_pw.add_argument("--keyword", default="")
    p_pw.add_argument("--limit", type=int, default=10)
    p_pw.add_argument("--id", default="")
    p_pw.add_argument("--angle", type=int, default=0)
    p_pw.add_argument("--tag", default="sweet")
    p_pw.add_argument("--refresh", action="store_true")

    p_out = sub.add_parser("outfit", help="国内外女性全身服装爬取、本地AI骨骼审核与无头裁切插件")
    p_out.add_argument("action", choices=["crawl", "qc"])
    p_out.add_argument("--prompt", default="")
    p_out.add_argument("--style", choices=["cute", "sexy", "dorm", "college", "all"], default="all")
    p_out.add_argument("--region", choices=["domestic", "intl", "all"], default="all")
    p_out.add_argument("--target", type=int, default=20)
    p_out.add_argument("--out-dir", default=None)
    p_out.add_argument("--local-dir", default=None)
    p_out.add_argument("--image", default="")
    p_out.add_argument("--headless-out", default="")
    p_out.add_argument("--ollama", action="store_true")

    p_pr = sub.add_parser("prompt", help="开源提示词库同步、检索、6维反AI味编译与小红书/抖音去AI文案")
    p_pr.add_argument("action", choices=["sync", "search", "build", "copy"])
    p_pr.add_argument("--q", default="", help="搜索关键词")
    p_pr.add_argument("--model", default="hailuo_i2v")
    p_pr.add_argument("--scene", default="park_walk")
    p_pr.add_argument("--hairstyle", default="ponytail")
    p_pr.add_argument("--outfit", default="")
    p_pr.add_argument("--actions", default="")
    p_pr.add_argument("--extra", default="")
    p_pr.add_argument("--title", default="")
    p_pr.add_argument("--platform", choices=["xiaohongshu", "douyin"], default="xiaohongshu")
    p_pr.add_argument("--limit", type=int, default=10)

    p_re = sub.add_parser("realism", help="纯CPU 4层AI率/人脸一致性真实度检测与光学轻后期插件")
    p_re.add_argument("action", choices=["audit", "polish"])
    p_re.add_argument("--media", default="", help="单张图片或单个视频路径")
    p_re.add_argument("--dir", default="", help="批量扫描目录（audit 模式）")
    p_re.add_argument("--pattern", default="*.mp4")
    p_re.add_argument("--anchor", default="", help="人物母版人脸图，默认 character_anchor_v2.png")
    p_re.add_argument("--max-ai-prob", type=float, default=0.55)
    p_re.add_argument("--min-face-sim", type=float, default=0.45)
    p_re.add_argument("--no-onnx", action="store_true")
    p_re.add_argument("--sightengine", action="store_true")
    p_re.add_argument("--out", default=None)
    p_re.add_argument("--grain", type=float, default=2.6)
    p_re.add_argument("--vignette", type=float, default=0.06)

    p_an = sub.add_parser("anime", help="多源高画质二次元特定角色全身图爬虫（Danbooru/Safebooru/Yande.re/Wallhaven/Bing）")
    p_an.add_argument("action", choices=["resolve", "crawl"])
    p_an.add_argument("--character", "-c", required=True, help="角色名或游戏名（如 雷电将军 / 原神 / 终末地）")
    p_an.add_argument("--mode", choices=["fanart", "design"], default="fanart")
    p_an.add_argument("--target", "-n", type=int, default=20)
    p_an.add_argument("--rating", choices=["safe", "sensitive", "all"], default="safe")
    p_an.add_argument("--extra-tags", nargs="*", default=None)
    p_an.add_argument("--sources", nargs="*", default=None)
    p_an.add_argument("--allow-half-body", action="store_true")
    p_an.add_argument("--min-width", type=int, default=650)
    p_an.add_argument("--min-height", type=int, default=900)
    p_an.add_argument("--out-dir", default=None)
    p_an.add_argument("--no-catalog", action="store_true")

    from backend.quality_cli import add_crawl_arguments, run_crawl

    p_quality = sub.add_parser("quality-crawl", help="按主题筛选、质检并归档可复用素材")
    add_crawl_arguments(p_quality)
    args = p.parse_args()
    if args.cmd == "quality-crawl":
        raise SystemExit(run_crawl(args))
    {
        "recommend": cmd_recommend,
        "qc": cmd_qc,
        "catalog": cmd_catalog,
        "run": cmd_run,
        "poll": cmd_poll,
        "posewear": cmd_posewear,
        "outfit": cmd_outfit,
        "prompt": cmd_prompt,
        "realism": cmd_realism,
        "anime": cmd_anime,
    }[args.cmd](args)


if __name__ == "__main__":
    main()
