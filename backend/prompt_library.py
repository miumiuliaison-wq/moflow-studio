"""Community Prompt Library Sync + 6-Dimension Anti-AI-Look Prompt Compiler Plugin.

Features:
- Syncs curated open-source prompt libraries from GitHub into data/prompts/community/
- Builds a searchable local index (data/prompts/community/index.json)
- Compiles 6-dimension realistic candid iPhone prompts for:
    * hailuo_i2v        (RunningHub 2086109153915162626)
    * hailuo_video_edit (RunningHub 2085254849725251585)
    * flux_kontext      (RunningHub 1938430896678572034 / 1938438216678834178)
    * qwen_image_edit   (Qwen-Image-Edit character consistency workflows)
- Automatically strips AI-slop trigger buzzwords (8k, masterpiece, flawless skin, etc.)
- Mutates prompts deterministically when ai_realism_gate reports failure diagnostics
- Generates conversational, de-AI-flavored Xiaohongshu / Douyin captions
"""
from __future__ import annotations

import json
import math
import re
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx

from .prompt_logic import (
    RESTRAINED_EXPRESSION_ZH, VIDEO_NEGATIVE_ZH, VIDEO_PROMPT_MODELS, audit_prompt, video_detail_issues,
)

ROOT = Path(__file__).resolve().parent.parent
PROMPTS_DIR = ROOT / "data" / "prompts"
COMMUNITY_DIR = PROMPTS_DIR / "community"
GOLDEN_PROMPTS_PATH = PROMPTS_DIR / "golden_examples.jsonl"

COMMUNITY_REPOS: list[dict[str, Any]] = [
    {
        "id": "ai-boost-awesome-image-video",
        "repo": "ai-boost/awesome-image-video-prompts",
        "files": ["README.md"],
        "tags": ["video", "image", "kling", "hailuo", "wan", "flux"],
        "description": "High-star multi-model curated image & video prompts (Kling / Hailuo / Wan / Flux)",
    },
    {
        "id": "songguoxs-awesome-video",
        "repo": "songguoxs/awesome-video-prompts",
        "files": ["README.md"],
        "tags": ["video", "json", "camera", "lighting"],
        "description": "Structured JSON video prompts broken down by camera, subject, environment & lighting",
    },
    {
        "id": "ofoxai-awesome-ai-video",
        "repo": "ofoxai/awesome-ai-video-prompts",
        "files": ["README.md"],
        "tags": ["video", "hailuo", "wan", "cases"],
        "description": "Verified AI video prompt cases for MiniMax Hailuo and Wan models",
    },
    {
        "id": "artokun-photoreal-builder",
        "repo": "artokun/ComfyUI-Photoreal-Prompt-Builder",
        "files": ["README.md"],
        "tags": ["flux", "photoreal", "candid", "iphone", "skin"],
        "description": "Natural-prose candid photography prompt builder for FLUX (eliminates plastic skin)",
    },
    {
        "id": "jeremie-prompt-vault",
        "repo": "jeremieLouvaert/ComfyUI-Prompt-Vault",
        "files": ["README.md"],
        "tags": ["camera", "lens", "lighting", "anti-slop"],
        "description": "Real-world camera kit, lens and lighting vocabulary vault to eliminate AI slop",
    },
]

# Buzzwords that push FLUX / Hailuo / Wan toward glossy CGI / plastic skin
BANNED_AI_SLOP_WORDS: tuple[str, ...] = (
    "masterpiece",
    "best quality",
    "ultra detailed",
    "hyperrealistic",
    "hyper-realistic",
    "photorealistic",
    "8k uhd",
    "8k",
    "4k ultra",
    "unreal engine",
    "octane render",
    "cgi",
    "flawless skin",
    "perfect skin",
    "airbrushed",
    "porcelain skin",
    "glossy skin",
    "perfect symmetry",
    "studio glamour",
    "完美对称",
    "磨皮",
    "无瑕肌肤",
    "精修大片",
    "影棚精修",
    "CG渲染",
)

# Built-in curated anti-AI-look building blocks (always available offline)
HAIRSTYLE_PRESETS: dict[str, dict[str, str]] = {
    "ponytail": {
        "zh": "青春利落的高马尾，额前与鬓角散落几缕自然微卷的细碎八字刘海和碎发",
        "en": "a casual high ponytail with loose wispy bangs and natural stray flyaway hairs around the temples",
    },
    "low_twin_braids": {
        "zh": "温柔随性的双低麻花辫垂在胸前双肩，发尾用细发绳扎起，耳边带少许自然碎发",
        "en": "loose low twin braids draped over both shoulders tied with thin hair elastics, soft flyaway strands framing her cheeks",
    },
    "high_bun": {
        "zh": "慵懒随性的宿舍高丸子头，发髻略带蓬松不规则感，耳侧自然垂落几缕碎发",
        "en": "a casual slightly messy high bun with soft loose hair strands falling around her ears and neck",
    },
    "claw_clip": {
        "zh": "日常半慵懒磨砂抓夹盘发，发尾自然翘出几缕，额前保留轻薄空气感刘海",
        "en": "a casual matte claw-clip updo with natural loose ends and wispy bangs",
    },
    "half_up_bow": {
        "zh": "温柔半扎公主头，脑后别一枚米白色布艺蝴蝶结小发夹，下半部分自然微顺披发",
        "en": "a half-up hairstyle pinned with a small cream fabric bow clip, natural dark hair resting over her shoulders",
    },
    "twin_tails": {
        "zh": "元气甜美的高双马尾，发丝呈自然黑茶微卷，额前空气碎发随动作轻晃",
        "en": "playful high twin tails with natural soft movement and light wispy bangs",
    },
    "side_braid": {
        "zh": "乖巧温柔的侧编单麻花辫自然搭在左肩胸前，配合自然蓬松碎发",
        "en": "a soft single side braid resting over her left shoulder with delicate stray strands",
    },
    "natural_wavy": {
        "zh": "自然微卷黑茶色披肩长发，发丝根根自然不刻板，带细微户外风吹凌乱感",
        "en": "natural dark brown-black softly wavy shoulder-length hair with slight wind-tousled flyaways",
    },
}

SCENE_PRESETS: dict[str, dict[str, str]] = {
    "park_walk": {
        "zh": (
            "城市公园铺着浅灰透水砖的秋日林荫步道：画面左侧是金黄与浅绿交错的银杏树排和低矮灌木，"
            "画面右侧是自然草坪与深棕木质长椅；左后方约8米与右后方约14米处各有2-3位穿着日常便装、景深柔和虚化的路人"
            "（散步市民与慢走情侣）自然经过，绝不抢镜但富有真实烟火气。"
        ),
        "en": (
            "an urban park shaded walkway paved with light grey bricks: autumn ginkgo trees and shrubs on the left, "
            "open lawn and a weathered wooden bench on the right; 2-3 naturally blurred casual passersby walking 8-15 meters behind "
            "in soft depth of field so the park feels genuinely alive."
        ),
        "lighting_zh": "下午三点半柔和斜射自然日光从左上方照亮侧脸与发丝边缘，面部有自然明暗过渡，绝无影棚补光感",
        "lighting_en": "late afternoon diffused directional sunlight from upper left, mild uneven natural shadows, zero studio lighting",
        "camera_zh": "第一人称iPhone前置摄像头手持自拍视角（镜头在右前方约60厘米处，略高于视线5度微微俯拍，带真实步伐手持微晃，画面绝不出现手机或自拍杆）",
        "camera_en": "raw unfiltered iPhone front-camera handheld vertical 9:16 selfie at arm's length (~60cm), slight natural walking micro-shake, no phone or tripod visible",
    },
    "dorm_desk": {
        "zh": (
            "真实的中国大学女生四人寝“上床下桌”书桌前：画面最底端边缘隐约露出一细条原木书桌边沿，"
            "人物正后方是插满课本与白色收纳盒的木质书架，左侧是半开的白色衣柜隐约挂着日常外套，"
            "头顶上方可见上铺原木床板底面、蓝白金属护栏与拉着的浅米色卡通遮光床帘，右侧边缘可见室友铁架床一角。"
        ),
        "en": (
            "inside a lived-in Chinese university girls' loft-bed dorm desk (upper bunk above desk): narrow wooden desk edge barely visible at bottom, "
            "cluttered bookshelf with textbooks and storage boxes behind her, half-open white wardrobe on the left, "
            "wooden upper-bunk underside, blue-white metal guardrail and beige dorm curtain overhead."
        ),
        "lighting_zh": "宿舍顶部偏冷白吸顶灯叠加桌面暖白小台灯的混合日常室内光，肤色与阴影自然真实无滤镜",
        "lighting_en": "mixed cool ceiling fluorescent dorm light and warm desk lamp illumination, realistic mild shadows, unretouched mobile color",
        "camera_zh": "手机靠在书桌平面低机位微微向上仰拍约8度（第一人称固定自拍视角，胸上中近景，iPhone原相机室内直出，画面绝不出现手机）",
        "camera_en": "fixed low-angle iPhone front camera resting on the desk tilted 8 degrees upward, chest-up medium close-up, raw indoor mobile sensor look, no phone visible",
    },
    "dorm_mirror": {
        "zh": (
            "真实温馨的中国大学女生寝室衣柜全身镜前：镜面略带细微生活反光，背景映出书桌上的水杯、课本、"
            "挂着帆布袋的挂钩与上床下桌的素色床帘，空间略显真实生活杂物感而非样板间。"
        ),
        "en": (
            "in front of a full-length dorm wardrobe mirror reflecting a lived-in desk with water bottle, notebooks, tote bag on a hook, and dorm bunk curtains."
        ),
        "lighting_zh": "宿舍窗外自然阴天散射光与室内顶灯混合，光感柔和克制，呈现自然皮肤纹理与毛孔细节",
        "lighting_en": "soft overcast window daylight mixed with ambient room light, authentic skin texture with subtle pores",
        "camera_zh": "真实对镜手持手机自拍视角（右手自然举着带浅色手机壳的iPhone轻斜拍摄，不遮挡五官，9:16竖屏半身构图）",
        "camera_en": "candid vertical 9:16 mirror selfie holding an iPhone in a simple pastel case at chest height without covering her face",
    },
    "campus_boulevard": {
        "zh": (
            "下午下课时的中国大学校园林荫主干道：两侧是高大秋日梧桐树、路灯与散落黄叶，左后方是虚化的红砖教学楼，"
            "右后方停着几辆共享单车；身后8-18米处自然有3-4位背书包、穿卫衣的景深虚化大学生路人两两走过。"
        ),
        "en": (
            "a Chinese university tree-lined campus boulevard after class: tall sycamore trees and fallen leaves on both sides, "
            "blurred brick teaching building on the left, shared bikes on the right, 3-4 blurred students with backpacks walking 8-18m behind."
        ),
        "lighting_zh": "下午四点柔和暖金斜阳穿过树叶形成自然发丝逆光边，背景与面部曝光过渡贴近手机原相机动态范围",
        "lighting_en": "4pm warm natural sunlight filtering through leaves creating soft rim light on stray hairs, genuine smartphone dynamic range",
        "camera_zh": "第一人称iPhone前置手持跟随自拍（镜头在正前方略偏左60厘米微仰5度，伴随轻缓步伐轻微自然晃动，绝不出现手机）",
        "camera_en": "handheld vertical 9:16 front-camera walking selfie slightly tilted up 5 degrees with organic footsteps motion, no phone in frame",
    },
    "park_bench_sunset": {
        "zh": (
            "城市公园大草坪边缘的深棕色木质靠背长椅上：左后方是橘粉夕阳下的草坪与秋树，"
            "右后方沥青步道约12-20米处有2-3位虚化的散步市民与牵狗路人缓慢经过。"
        ),
        "en": (
            "seated on a weathered brown wooden bench along a park lawn edge at sunset: sunlit grass and autumn trees back-left, "
            "2-3 softly blurred pedestrians and a dog walker 12-20m away on the winding path back-right."
        ),
        "lighting_zh": "傍晚五点低斜金色落日暖光从左侧照亮脸颊轮廓与衣物绒毛，带轻微真实的暗部噪点与自然色温",
        "lighting_en": "5pm low golden-hour side light catching cheek contour and knit fuzz, realistic mild shadow grain",
        "camera_zh": "手机固定在长椅旁斜前方65厘米处平视近景自拍（胸上至腰部构图，iPhone原相机直出，画面不出现手机）",
        "camera_en": "steady eye-level close-medium smartphone camera placed 65cm front-right, raw iPhone golden-hour color, no phone visible",
    },
}

ANTI_AI_REALISM_SNIPPET_ZH = (
    "真实未修图iPhone原相机直出质感，保留自然肤质、细微毛孔与不完美的小碎发，"
    "自然轻微的手机传感器颗粒与镜头边缘微弱暗角，杜绝塑料磨皮脸、杜绝影棚假高光与CG油腻感"
)
ANTI_AI_REALISM_SNIPPET_EN = (
    "raw unedited smartphone camera look, authentic human skin texture with subtle pores and minor natural uneven tone, "
    "loose stray flyaway hairs, subtle natural mobile sensor grain, zero plastic smoothing, zero studio polish"
)

CURATED_PROMPT_ENTRIES: list[dict[str, Any]] = [
    {
        "id": "curated_iphone_park_selfie",
        "source": "curated_moflow",
        "model": "hailuo_i2v",
        "tags": ["selfie", "park", "ponytail", "公园", "走路", "跟拍"],
        "title": "海螺 I2V · 银杏道跟随",
        "prompt": (
            "[Tracking shot] 平视七分构图，中等焦段感。沿首帧的步道前行，人物正中偏左，前景路面清晰，中景树干、远处长椅稍虚。保持首帧上衣的针织纹、袖口和腰线。"
            "0–2秒镜头以匀速跟随，人物沿画面纵深走出一步，肩线跟着落脚轻沉，双臂一前一后，视线在路径前方，眉眼松弛、双唇轻合，袖口随前臂略微滑动，路面阴影从身前向后掠过。"
            "2–4秒跟拍维持同一距离，另一侧脚落地，体重越过支撑腿，目光转至镜头旁，眨一次眼，马尾摆回肩后，衣摆被腰胯带起后贴回。近处树干比后方长椅向画外退得更快。"
            "4–6秒步速保持，手臂落回胯侧，抬眼看向镜头，嘴角只微微上扬，眉形不跳动。袖缘回稳，背景透视连续。不要张嘴大笑，不出现肢体抖动、换衣或树干扭曲。"
        ),
    },
    {
        "id": "curated_dorm_loft_dance",
        "source": "curated_moflow",
        "model": "hailuo_video_edit",
        "tags": ["dance", "dorm", "loft_bed", "gesture", "2085254849725251585", "silent"],
        "title": "海螺 Video Edit · 沿用手势及重心",
        "prompt": (
            "视频1给出动作及各秒段的运镜，图片1给出人物与服装。保留视频1原有平视七分构图，人物居画面正中，近处桌面、中景人物及后方柜门的透视沿参考。保留图片1针织纹理、领口、袖口和衣摆长度。"
            "0–2秒镜头保持参考速度，双肘从腰侧起势，前臂向胸前移，手指松弯；眉眼放松，视线留在镜头旁，唇轻合。袖口被腕部牵动，柜门受光方向保持。"
            "2–4秒镜头沿参考连续运动，人物照参考朝画面右侧轻移重心，旋腕时指节依次展开，袖口沿手腕滑动。眼睛短促眨一次，视线回到手前，桌面遮挡范围随原机位变化。"
            "4–6秒镜头随参考收势，肘尖贴回体侧，双手落在腰线旁，衣料回垂，视线回到镜头附近，嘴角维持原有幅度。不要突然张嘴大笑，不出现手指增生、衣摆穿模或柜门漂移。"
        ),
    },
    {
        "id": "curated_flux_kontext_multiangle",
        "source": "curated_moflow",
        "model": "flux_kontext",
        "tags": ["consistency", "flux", "kontext", "portrait", "dataset", "iphone"],
        "title": "Flux Kontext 人物一致性多场景实拍换景（LoRA母库/小红书图文）",
        "prompt": (
            "Keep the exact facial identity, oval face shape, eyes, nose, and petite proportions of the young Chinese woman in the reference image. "
            "Place her in a candid raw unfiltered iPhone snapshot at an urban autumn park walkway with 2-3 softly blurred pedestrians in the distance. "
            "Style her hair in a casual high ponytail with stray flyaway strands. Diffused late-afternoon overcast daylight, "
            "authentic natural skin texture with faint pores and unretouched mobile color, slight imperfect candid framing, no studio polish."
        ),
    },
    {
        "id": "curated_mirror_phone_selfie",
        "source": "curated_moflow",
        "model": "hailuo_i2v",
        "tags": ["selfie", "mirror", "dorm", "ootd", "穿搭", "微动", "衣摆", "手势"],
        "title": "海螺 I2V · 对镜穿搭微动",
        "prompt": (
            "[Static shot] 沿用首帧平视半身镜中构图，人物居画面正中偏右，锁住持机手与镜边距离。镜前桌沿、中景人物与后方柜门各自可辨，原光从一侧擦过衣领和袖口。"
            "0–2秒固定机位，视线留在屏幕上，眉眼放松，嘴唇轻合。她向画面右侧的支撑腿轻移重心，空着的手从胯旁移到针织衣摆边缘，衣料贴着腰线横向绷紧。柜门与镜框的透视保持。"
            "2–4秒机位不变，拇指和食指夹住罗纹衣摆，向画面左侧轻拉，细织纹沿斜向绷开。她低眼看指尖，眨一次眼，持机手贴在开场位置，镜中光线保持。"
            "4–6秒固定构图，放开衣摆后空手落回胯旁，褶皱向下松开并贴回腰侧。视线返向屏幕，眉形放松，嘴角微扬。不要大笑露齿，不出现镜像错位、多指、衣料穿模或门框扭曲。"
        ),
    },
    {
        "id": "curated_hailuo_t2v_weight_shift",
        "source": "curated_moflow",
        "model": "hailuo_t2v",
        "tags": ["海螺", "t2v", "舞蹈", "穿搭", "实时", "手势"],
        "title": "海螺 T2V · 六秒重心与手势",
        "prompt": (
            "[Static shot] 平视全身构图，中等焦段感，前景木地板、中景舞者、后方浅墙边的窗框层次清楚。成年女性居画面正中，穿浅灰细罗纹开衫和深灰直筒裤，窄圆领、收口长袖和腰侧衣摆清晰，画面左侧柔光照到肩面。"
            "0–2秒固定机位，双脚踩稳地面，重心向画面左侧腿缓移，双手停在腰侧，肩线随承重略沉。她视线落在镜头旁，眉眼放松，嘴唇轻合，袖口沿前臂压出一条浅褶。窗框和地板线条稳定。"
            "2–4秒固定机位，双肘弯起，手腕从腰侧抬到肩前，指尖逐次松开，袖缘收向腕骨。她眨一次眼，再抬眼看向镜头。衣料迎光面随肩线移动略亮，背景阴影保持。"
            "4–6秒机位固定，重心回到双脚之间，双手沿两侧落下，开衫下摆轻摆后贴回腰侧，嘴角极微上扬，眉形保持。不要突然张嘴大笑或露齿，不出现多指、面料穿模或背景几何扭曲。"
        ),
    },
    {
        "id": "curated_qwen_scene_contact_shadow",
        "source": "curated_moflow",
        "model": "qwen21_headswap_scene",
        "tags": ["融图", "换头", "换装", "qwen", "光向", "投影"],
        "title": "Qwen 三图融图 · 透视与接触影",
        "prompt": (
            "保留图1人物的五官、眉眼和发型，服装取自图2并保留领口、袖口、织纹和裙褶，背景使用图3。"
            "人物按图3门框和地面线校准比例与透视，脸、颈和衣料统一接受该空间的侧窗光，鞋沿与地面接触处形成紧贴鞋底的短接触影。"
        ),
    },
]

# Phrases banned in Xiaohongshu / Douyin copy because they trigger AI-text classifiers
BANNED_COPY_CLICHES: tuple[str, ...] = (
    "总而言之",
    "值得一提的是",
    "综上所述",
    "不仅如此",
    "与此同时",
    "毋庸置疑",
    "令人惊叹",
    "绝绝子天花板",
)


def _extract_markdown_snippets(repo_id: str, tags: list[str], md_text: str, limit: int = 35) -> list[dict[str, Any]]:
    """Extract structured prompt snippets from a GitHub README markdown file."""
    entries: list[dict[str, Any]] = []
    # Split by headings (## / ###)
    sections = re.split(r"\n(?=#{2,4}\s+)", md_text)
    for idx, sec in enumerate(sections):
        lines = sec.strip().splitlines()
        if not lines:
            continue
        title = re.sub(r"^#+\s*", "", lines[0]).strip()[:120]
        body = "\n".join(lines[1:]).strip()
        if len(body) < 40:
            continue
        # Prefer fenced code blocks or blockquotes which usually contain actual prompts
        blocks = re.findall(r"```(?:[a-zA-Z0-9_-]*)\n([\s\S]{35,1600}?)```", body)
        if not blocks:
            quotes = [ln.lstrip("> ").strip() for ln in body.splitlines() if ln.strip().startswith(">")]
            joined_q = " ".join(quotes).strip()
            if len(joined_q) >= 40:
                blocks = [joined_q[:1400]]
        if not blocks:
            # Take first clean paragraph if it looks prompt-like
            clean_para = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", body)
            clean_para = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", clean_para).strip()
            if len(clean_para) >= 60 and any(
                kw in clean_para.lower()
                for kw in ("camera", "shot", "lens", "lighting", "portrait", "prompt", "selfie", "video", "镜头", "光影", "提示词")
            ):
                blocks = [clean_para[:1200]]
        for b_i, block in enumerate(blocks[:2]):
            prompt_txt = block.strip()
            if len(prompt_txt) < 35:
                continue
            entries.append(
                {
                    "id": f"{repo_id}_{idx}_{b_i}",
                    "source": repo_id,
                    "model": "multi",
                    "tags": list(tags),
                    "title": title or repo_id,
                    "prompt": prompt_txt[:1500],
                }
            )
            if len(entries) >= limit:
                return entries
    return entries


def sync_community_prompts(out_dir: Path | str | None = None, timeout: float = 15.0) -> dict[str, Any]:
    """Download open-source GitHub prompt libraries via raw.githubusercontent.com and build local index.json."""
    target_dir = Path(out_dir) if out_dir else COMMUNITY_DIR
    target_dir.mkdir(parents=True, exist_ok=True)

    synced: list[dict[str, Any]] = []
    failed: list[dict[str, str]] = []
    all_entries: list[dict[str, Any]] = list(CURATED_PROMPT_ENTRIES)

    with httpx.Client(timeout=timeout, follow_redirects=True, trust_env=False) as client:
        for spec in COMMUNITY_REPOS:
            repo = spec["repo"]
            rid = spec["id"]
            fetched_text = ""
            used_url = ""
            for branch in ("main", "master"):
                for fname in spec["files"]:
                    url = f"https://raw.githubusercontent.com/{repo}/{branch}/{fname}"
                    try:
                        r = client.get(url)
                        if r.status_code == 200 and len(r.text) > 200:
                            fetched_text = r.text
                            used_url = url
                            break
                    except httpx.HTTPError:
                        continue
                if fetched_text:
                    break

            if fetched_text:
                md_path = target_dir / f"{rid}.md"
                md_path.write_text(fetched_text, encoding="utf-8")
                extracted = _extract_markdown_snippets(rid, spec["tags"], fetched_text)
                all_entries.extend(extracted)
                synced.append(
                    {
                        "id": rid,
                        "repo": repo,
                        "url": used_url,
                        "saved_path": str(md_path),
                        "bytes": len(fetched_text.encode("utf-8")),
                        "extracted_prompts": len(extracted),
                    }
                )
            else:
                failed.append({"id": rid, "repo": repo, "reason": "raw_fetch_failed"})

    index_payload = {
        "updated_at": datetime.now().isoformat(timespec="seconds"),
        "synced_repos": synced,
        "failed_repos": failed,
        "total_entries": len(all_entries),
        "entries": all_entries,
    }
    index_path = target_dir / "index.json"
    index_path.write_text(json.dumps(index_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return {
        "index_path": str(index_path),
        "synced_count": len(synced),
        "failed_count": len(failed),
        "total_entries": len(all_entries),
        "synced_repos": synced,
        "failed_repos": failed,
    }


def record_golden_prompt(
    title: str,
    prompt: str,
    model: str = "qwen21_headswap_scene",
    tags: list[str] | None = None,
    framing: str = "",
    notes: str = "",
    path: Path | str | None = None,
) -> dict[str, Any]:
    """Persist a user-approved high-quality prompt into golden_examples.jsonl for future learning/retrieval."""
    target = Path(path) if path else GOLDEN_PROMPTS_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    clean_prompt, _ = PromptCompiler.sanitize(prompt)
    entry = {
        "id": f"golden_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{abs(hash(clean_prompt)) % 10000:04d}",
        "source": "golden_learned",
        "model": model or "multi",
        "framing": framing,
        "title": (title or "用户认可黄金提示词").strip(),
        "prompt": clean_prompt,
        "tags": list(dict.fromkeys([*(tags or []), *([framing] if framing else []), "golden"])),
        "notes": notes.strip(),
        "created_at": datetime.now().isoformat(timespec="seconds"),
    }
    with target.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def _load_golden_prompts(path: Path | str | None = None) -> list[dict[str, Any]]:
    target = Path(path) if path else GOLDEN_PROMPTS_PATH
    if not target.is_file():
        return []
    out: list[dict[str, Any]] = []
    for line in target.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
            if isinstance(obj, dict) and obj.get("prompt"):
                out.append(obj)
        except Exception:
            continue
    return out


def search_prompts(
    query: str = "",
    model: str = "",
    limit: int = 10,
    index_dir: Path | str | None = None,
    golden_path: Path | str | None = None,
    *,
    exact_model: bool = False,
) -> list[dict[str, Any]]:
    """Search learned golden prompts (highest priority) + synced GitHub community prompts + curated templates."""
    base = Path(index_dir) if index_dir else COMMUNITY_DIR
    idx_file = base / "index.json"
    entries = list(CURATED_PROMPT_ENTRIES)
    if idx_file.is_file():
        try:
            index = json.loads(idx_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            index = {}
        if isinstance(index, dict):
            curated_ids = {entry["id"] for entry in entries}
            entries.extend(entry for entry in index.get("entries", []) if entry.get("id") not in curated_ids)

    golden = _load_golden_prompts(golden_path)
    entries = golden + entries

    q_terms = [t.lower() for t in re.split(r"[\s,，、。；;]+", query.strip()) if t]
    eligible_models = {model} if exact_model else {model, "multi"}
    scored: list[tuple[int, dict[str, Any]]] = []
    for e in entries:
        if model and e.get("model") not in eligible_models:
            continue
        tags = " ".join(e.get("tags", [])).lower()
        title = e.get("title", "").lower()
        blob = " ".join([title, e.get("prompt", ""), tags, e.get("source", "")]).lower()
        boost = 4 if e.get("source") == "golden_learned" else (2 if e.get("source") == "curated_moflow" else 0)
        if model and e.get("model") == model:
            boost += 2
        if not q_terms:
            score = 1 + boost
        else:
            match_score = sum(3 if t in tags else (2 if t in title else (1 if t in blob else 0)) for t in q_terms)
            if match_score == 0:
                continue
            score = match_score + boost
        scored.append((score, e))
    scored.sort(key=lambda x: x[0], reverse=True)
    return [item for _, item in scored[: max(1, min(limit, 50))]]


def video_prompt_references(query: str, model: str) -> list[dict[str, str]]:
    """Give the writer a short reference matched to the requested model and movement."""
    hits = search_prompts(query, model, limit=2, exact_model=True)
    if not hits:
        hits = search_prompts(model=model, limit=2, exact_model=True)
    return [
        {
            "title": entry.get("title", ""), "model": entry["model"],
            "source": entry.get("source", ""), "prompt_excerpt": entry["prompt"][:700],
        }
        for entry in hits
    ]


def _default_video_beats(duration: float, follow_reference: bool) -> str:
    """Allocate a single visible movement across consecutive intervals of at most two seconds."""
    count = max(1, math.ceil(duration / 2))
    starts = [round(i * duration / count, 5) for i in range(count + 1)]
    if follow_reference:
        opening = "双肩与手腕沿参考的起势，保留人物在画面中的原始站位，衣摆沿原重力方向贴在腰侧。视线停在参考落点，眉形放松，嘴唇轻合。"
        middle = "肩肘和手腕沿参考方向和幅度连续移动，手指随接触屈伸，衣料随抬臂产生短褶，视线随头部微移，按参考间隔眨眼。背景透视与光线跟随原镜头。"
        ending = "肩线与双手沿参考收势回到对应位置，衣料松开后贴回腰侧，视线落回参考终点，嘴角仅轻微变化，背景线条保持参考的稳定程度。"
    else:
        opening = "肩线随一次浅吸气略抬，下颌保持平稳，双手留在开场的位置。视线停在镜头旁，眉形放松，嘴唇轻合，衣领随着肩线抬升轻微绷紧。"
        middle = "头朝画面右侧轻转，眼睛沿同一方向移动，眨一次眼后重新睁开，双肩呼气时下沉，袖口边缘随上臂回落。背景透视与脸侧原有光线保持稳定。"
        ending = "头缓慢回到开场朝向，目光停在镜头附近，嘴角只抬起极小幅度，肩线降回原位，衣料短褶从袖缘向下松开，背景的阴影位置保持。"

    if count == 1:
        return f"0–{duration:g}秒{opening}{middle}"
    if count == 2:
        return f"0–{starts[1]:.8g}秒{opening}{middle} {starts[1]:.8g}–{duration:g}秒{ending}"

    beats = [opening, middle]
    beats.extend(
        ("下颌与肩线保持参考方向，手腕沿当前节拍衔接下一姿势，袖口随手肘转动轻收。" if follow_reference
         else "双肩留在原位，下颌保持微侧，目光在同一落点停稳，呼吸让衣料沿肩线略微起伏。")
        for _ in range(count - 3)
    )
    beats.append(ending)
    starts[-1] = duration
    return " ".join(f"{start:.8g}–{end:.8g}秒{beat}" for start, end, beat in zip(starts, starts[1:], beats))


class PromptCompiler:
    """6-dimension Anti-AI-Look prompt compiler & failure-driven retry mutator."""

    @staticmethod
    def sanitize(prompt: str) -> tuple[str, list[str]]:
        """Remove AI-slop trigger buzzwords that degrade photorealism on FLUX/Hailuo/Wan."""
        removed: list[str] = []
        cleaned = prompt
        for word in BANNED_AI_SLOP_WORDS:
            pattern = re.compile(rf"(?i)(?<![A-Za-z0-9_]){re.escape(word)}(?![A-Za-z0-9_])") if word.isascii() else re.compile(re.escape(word))
            if pattern.search(cleaned):
                removed.append(word)
                cleaned = pattern.sub("", cleaned)
        cleaned = re.sub(r"[,\s]{2,}", ", ", cleaned).replace(" ,", ",").strip(" ,")
        return cleaned, removed

    @classmethod
    def compile(
        cls,
        model: str = "hailuo_i2v",
        scene: str = "park_walk",
        hairstyle: str = "ponytail",
        outfit_desc: str = "image0中的日常学院风穿搭（保留完整面料纹理与自然褶皱）",
        action_beats: str = "",
        silent: bool = True,
        extra_notes: str = "",
        framing: str = "",
        face_detail: str = "",
        scene_detail: str = "",
        lighting_detail: str = "",
        duration_sec: float = 6,
        first_frame_pose: str = "",
        negative_prompt: str = "",
        allow_exaggerated_expression: bool = False,
    ) -> dict[str, Any]:
        """Compile a 6-dimension realistic candid prompt tailored to the target model."""
        sc = SCENE_PRESETS.get(scene, SCENE_PRESETS["park_walk"])
        hs = HAIRSTYLE_PRESETS.get(hairstyle, HAIRSTYLE_PRESETS["ponytail"])
        framing_en_map = {
            "full_body": "full-body standing shot from head to feet including shoes, eye-level slight low angle",
            "three_quarter": "three-quarter standing shot framed from head down to upper calf just below the knees (ankles outside frame), eye-level camera",
            "half_body": "half-body shot framed from head to pelvis/waist, natural headroom, eye-level camera",
        }
        framing_zh_map = {
            "full_body": "全身正面站姿，头顶到双脚鞋履完整入镜，平视略低机位",
            "three_quarter": "七分中景正面站姿，从头顶到小腿上半部分入镜（膝盖清晰可见、脚踝在画框外），平视机位",
            "half_body": "半身中景正面站姿，盆骨以上入镜，头顶留白自然，平视机位",
        }
        fr_en = framing_en_map.get(framing, "")
        fr_zh = framing_zh_map.get(framing, "")
        references = []

        if model in {"hailuo_i2v", "hailuo_t2v", "hailuo_video_edit", "scail2_v3", "wan22_animate"}:
            follow_reference = model in {"hailuo_video_edit", "scail2_v3", "wan22_animate"}
            references = video_prompt_references(action_beats or "微动 手势", model)
            shot = fr_zh or "平视七分构图，从头顶到膝下"
            if model == "hailuo_i2v" and not framing:
                shot = "沿首帧机位高度和首帧景别，保持可见范围与头顶留白"
            camera = "固定机位，背景线条与参考透视保持。" if not follow_reference else "各秒段镜头保持参考视频的方向与速度，切点沿原时序。"
            if not action_beats and model in {"hailuo_i2v", "hailuo_t2v"}:
                camera = "[Static shot] " + camera
            if action_beats:
                camera = ""
            if model == "hailuo_t2v":
                outfit = outfit_desc if outfit_desc and not outfit_desc.startswith("image0") else "白色罗纹短袖上衣，圆领，袖缘包边，搭深灰细织直筒下装"
                opening = (
                    f"{shot}。成年女性居画面正中，{hs['zh']}，身穿{outfit}。"
                    f"{scene_detail or sc['zh']}，{lighting_detail or sc['lighting_zh']}。"
                    "保持人物与背景的距离，用中景焦段感保留近处地面与背景实体的层次。"
                )
            else:
                roles = ("视频1为动作参考，沿用其秒段、机位与空间，图片1提供人物身份。"
                         if follow_reference else "沿用首帧成年人物的姿态、服饰与构图。")
                outfit = outfit_desc if outfit_desc and not outfit_desc.startswith("image0") else "保留原有衣料织纹、版型和配色，沿用开场可见的领口、袖缘及腰线"
                opening = (
                    f"{roles}{shot}。保持人物在画面正中的原始偏移及前后距离。{outfit}。"
                    f"{scene_detail or '保留参考地板、墙面或实际可见背景实体的相对位置'}，"
                    f"{lighting_detail or '保留开场已有的光线方向、前后景透视及阴影'}。"
                )
            beats = action_beats or _default_video_beats(duration_sec, follow_reference)
            silence_rule = "嘴唇自然轻合。" if silent and not allow_exaggerated_expression else ""
            raw = " ".join(part.strip() for part in (opening, camera, beats, extra_notes, silence_rule) if part.strip())

        elif model in {"flux_kontext", "qwen_image_edit"}:
            raw = (
                "Keep the exact facial identity, bone structure, eyes, oval face shape, and petite proportions of the young Chinese woman in the reference photo. "
                f"Style her hair as {hs['en']}. She is wearing {outfit_desc}. "
                f"Setting: {sc['en']} Lighting: {sc['lighting_en']}. "
                f"Camera: {fr_en or sc['camera_en']}. {ANTI_AI_REALISM_SNIPPET_EN}."
                + (f" {extra_notes}" if extra_notes else "")
            )

        elif model == "qwen21_headswap_scene":
            shot_en = fr_en or "three-quarter standing shot framed from head down to upper calf just below the knees, centered naturally"
            face_block = (
                face_detail.strip()
                if face_detail.strip()
                else f"exact facial bone structure, eye shape, nose bridge, natural skin tone with subtle fine pores, and {hs['en']}"
            )
            scene_block = (
                scene_detail.strip()
                if scene_detail.strip()
                else "the exact real architectural surfaces, walls, doorway/furniture, floor textures, and natural depth from Image 3"
            )
            light_block = (
                lighting_detail.strip()
                if lighting_detail.strip()
                else (
                    "match the exact ambient light direction, warm/cool color temperature, soft environmental bounce light on cheek/neck/fabric edges, "
                    "and grounded contact shadows on the floor and adjacent walls of Image 3"
                )
            )
            raw = (
                f"A seamless candid real-camera composite photograph fusing three reference images with high physical fidelity: "
                f"strictly preserve the adult woman's exact facial identity and hair from Image 1 ({face_block}) with a relaxed natural expression looking toward the camera; "
                f"pair her with slender, well-balanced adult female proportions and the exact clothing from Image 2 ({outfit_desc}), "
                "keeping true fabric weave, stitching, collar and hem drape, natural creases, and realistic fit across shoulders and waist; "
                f"place her physically inside the real location from Image 3 ({scene_block}) matching its lens focal length, horizon line, and eye-level perspective rather than pasting her on top; "
                f"framed as a {shot_en} in a natural standing posture with anatomically clear arms and hands; "
                f"{light_block}, with organic light wrap along hair strands and clothing edges; "
                f"{ANTI_AI_REALISM_SNIPPET_EN}, authentic rear-camera optical sharpness and subtle natural depth-of-field roll-off."
                + (f" {extra_notes}" if extra_notes else "")
            )

        elif model == "qwen21_empty_bg":
            raw = (
                "Remove the person completely from Image 1 along with all on-screen text, subtitles, platform watermarks, and UI icons. "
                "Reconstruct the occluded floor, wall textures, furniture, doorway, and background details seamlessly. "
                "Preserve the exact camera angle, lens perspective, natural ambient lighting, and authentic smartphone photograph texture as an empty real location."
                + (f" {extra_notes}" if extra_notes else "")
            )

        else:
            raise ValueError(
                f"不支持的目标模型格式: {model}，可选 hailuo_i2v / hailuo_t2v / hailuo_video_edit / flux_kontext / "
                "qwen_image_edit / qwen21_headswap_scene / qwen21_empty_bg / scail2_v3 / wan22_animate"
            )

        cleaned, removed = cls.sanitize(" ".join(raw.splitlines()))
        lint_options = {
            "model": model, "target_framing": "" if model == "hailuo_i2v" else framing,
            "num_images": 3 if model == "qwen21_headswap_scene" else 1, "duration_sec": duration_sec,
            "first_frame_pose": first_frame_pose, "negative_prompt": negative_prompt,
            "allow_exaggerated_expression": allow_exaggerated_expression,
        }
        initial = audit_prompt(cleaned, **{
            key: value for key, value in lint_options.items() if key != "allow_exaggerated_expression"
        })
        cleaned = initial["corrected_prompt"].strip()
        negative_prompt = initial["corrected_negative_prompt"]
        if model in VIDEO_PROMPT_MODELS or negative_prompt:
            has_negative_verb = re.match(r"不要|不|禁止|避免|切勿|别|勿|无|no\b|do not\b|never\b|avoid\b|without\b", negative_prompt, re.I)
            if negative_prompt and not has_negative_verb:
                negative_prompt = ("不要出现" if re.search(r"[\u4e00-\u9fff]", negative_prompt) else "Avoid ") + negative_prompt
            clauses = ((RESTRAINED_EXPRESSION_ZH if not allow_exaggerated_expression else "")
                       + VIDEO_NEGATIVE_ZH if model in VIDEO_PROMPT_MODELS else "")
            cleaned = cleaned.rstrip(" .。；;") + ("。" if model in VIDEO_PROMPT_MODELS else ". ") + clauses
            if negative_prompt:
                cleaned += negative_prompt.rstrip(" .。；;") + "。"
            lint_options["negative_prompt"] = ""
        lint = cls.lint_and_score(cleaned, **lint_options)
        return {
            "model": model,
            "scene": scene,
            "hairstyle": hairstyle,
            "framing": framing,
            "prompt": cleaned,
            **({"prompt_references": references} if references else {}),
            "removed_slop_words": removed,
            "lint": lint,
        }

    @classmethod
    def lint_and_score(
        cls,
        prompt: str,
        model: str = "",
        target_framing: str = "",
        num_images: int = 1,
        duration_sec: float = 6,
        first_frame_pose: str = "",
        negative_prompt: str = "",
        allow_exaggerated_expression: bool = False,
    ) -> dict[str, Any]:
        """6-dimension deterministic prompt quality gate (pass threshold: score >= 85 and zero error issues)."""
        text = (prompt or "").strip()
        sanitized, slop_found = cls.sanitize(text)
        issues: list[dict[str, str]] = []
        suggestions: list[str] = []
        score = 100

        if len(text) < 25:
            score -= 35
            issues.append({"code": "too_short", "severity": "error", "detail": "提示词过短（<25字符），缺少主体/穿搭/场景/光影等必要细节"})
            suggestions.append("使用 atelier_prompt_compile 生成完整结构化提示词，或补充具体人物、面料、场景实体与光学描述。")

        # 1. AI Slop Buzzwords (hard error)
        if slop_found:
            score -= min(30, 12 * len(slop_found))
            issues.append({
                "code": "ai_slop_words",
                "severity": "error",
                "detail": f"命中 AI 塑料感毒词: {', '.join(slop_found)}",
            })
            suggestions.append("删除上述毒词（可直接使用返回的 sanitized_prompt），改用自然皮肤毛孔、iPhone 原相机实拍等物理描述。")

        # 2. Vague / low-information words
        vague_terms = (
            "好看的衣服", "时尚穿搭", "漂亮女孩", "美女", "简约背景", "室内背景", "室外背景", "高清画质",
            "nice clothes", "pretty girl", "beautiful woman", "simple background", "good quality",
        )
        hit_vague = [w for w in vague_terms if w.lower() in text.lower()]
        if hit_vague:
            score -= min(20, 7 * len(hit_vague))
            issues.append({
                "code": "vague_terms",
                "severity": "warning",
                "detail": f"包含空泛词: {', '.join(hit_vague)}",
            })
            suggestions.append("将空泛词替换为具体面料/颜色/版型（如浅灰细针织、藏青百褶）以及具体物理环境实体（门框、木地板、窗光）。")

        # 3. Framing detection & conflict check against target_framing
        tl = text.lower()
        logic = audit_prompt(
            text, model=model, duration_sec=duration_sec, first_frame_pose=first_frame_pose,
            negative_prompt=negative_prompt, target_framing=target_framing, num_images=num_images,
        )
        issues.extend(logic["issues"])
        if model in VIDEO_PROMPT_MODELS:
            issues.extend(video_detail_issues(text, allow_exaggerated_expression=allow_exaggerated_expression))
        score -= 20 * len(issues)
        detected_framing = logic["detected_framing"]
        if target_framing in {"full_body", "three_quarter", "half_body"}:
            if detected_framing not in {"unspecified", target_framing} and not any(
                issue["code"] == "framing_conflict" for issue in issues
            ):
                score -= 30
                issues.append({
                    "code": "framing_conflict",
                    "severity": "error",
                    "detail": f"景别冲突：目标参考景别为 {target_framing}，但提示词写成了 {detected_framing}，动作迁移必穿帮",
                })
                suggestions.append(f"将提示词中的景别描述严格改为 {target_framing}（全身=头顶到脚鞋；7分=小腿上半部分/膝下不含脚踝；半身=盆骨以上）。")
            elif detected_framing == "unspecified":
                score -= 10
                issues.append({
                    "code": "missing_framing",
                    "severity": "warning",
                    "detail": f"未显式声明景别（目标需要 {target_framing}）",
                })
                suggestions.append(f"在提示词中明确写出 {target_framing} 对应构图机位，锁定画面裁切边界。")

        # 4. Multi-image slot reference + rich detail density check for QwenImage2.1 compositing
        if model == "qwen21_headswap_scene" or num_images >= 2:
            has_img1 = bool(re.search(r"image\s*1|图\s*1|图一", tl))
            has_img2 = bool(re.search(r"image\s*2|图\s*2|图二", tl))
            has_img3 = num_images < 3 or bool(re.search(r"image\s*3|图\s*3|图三", tl))
            if not (has_img1 and has_img2 and has_img3):
                score -= 22
                issues.append({
                    "code": "missing_image_slots",
                    "severity": "error",
                    "detail": f"多图编辑（{num_images}张参考图）未清晰指代 Image 1 / Image 2" + (" / Image 3" if num_images >= 3 else ""),
                })
                suggestions.append("明确指定 Image 1（人物脸与发型）、Image 2（服装身材参考）、Image 3（真实场景背景），防止模型串图。")

            # Richness length gate: reject short/lazy multi-image prompts
            cjk_count = len(re.findall(r"[\u4e00-\u9fff]", text))
            word_count = len(re.findall(r"[A-Za-z0-9_]+", text))
            is_too_short = (cjk_count < 140 and word_count < 70)
            if is_too_short:
                score -= 25
                issues.append({
                    "code": "too_brief_for_multimg",
                    "severity": "error",
                    "detail": f"多图融合提示词过于简短（中文{cjk_count}字 / 英文{word_count}词），人物/衣服/光影细节不足会导致融合假或漂移",
                })
                suggestions.append("先调用本地逆向模型 vrev_local_vlm_analyze / vrev_reverse_pipeline 提取各参考图的真实细节，再展开写透人物、服装面料版型、场景实体与光影融合。")

            # 4-Dimension visual detail completeness check
            missing_dims: list[str] = []
            if not re.search(r"脸|五官|发|刘海|眉|眼|毛孔|肤质|face|hair|eyes|skin|eyebrow|pores", tl):
                missing_dims.append("人物五官/发型/肤质")
            if not re.search(r"面料|针织|棉|丝|牛仔|裙|衣|领|袖|褶皱|织纹|颜色|fabric|cotton|knit|denim|skirt|dress|top|collar|sleeve|weave|crease", tl):
                missing_dims.append("服装面料/版型/配色细节")
            if not re.search(r"背景|墙|门|窗|地板|家具|客厅|宿舍|街道|树木|透视|background|wall|door|window|floor|room|street|furniture|perspective", tl):
                missing_dims.append("场景物理实体/空间透视")
            if not re.search(r"光|阴影|投影|色温|反光|景深|light|shadow|ambient|bounce|temperature|depth of field", tl):
                missing_dims.append("光影方向/色温/接触投影")
            if len(missing_dims) >= 2:
                score -= 20
                issues.append({
                    "code": "missing_rich_details",
                    "severity": "error",
                    "detail": f"多图融合缺少关键细节维度: {'、'.join(missing_dims)}",
                })
                suggestions.append("补齐上述缺失维度（先用本地逆向模型取证提取客观细节，再写入提示词）。")
            elif len(missing_dims) == 1:
                score -= 8
                issues.append({
                    "code": "partial_detail_gap",
                    "severity": "warning",
                    "detail": f"建议补充细节维度: {missing_dims[0]}",
                })

        # 5. Environment light & blending cues (for non-empty-bg prompts)
        if model not in {"qwen21_empty_bg", "hailuo_i2v", "minimax_i2v"}:
            has_light = bool(re.search(r"光|阴影|景深|原相机|毛孔|颗粒|light|shadow|ambient|depth of field|iphone|smartphone|pores|grain", tl))
            if not has_light:
                score -= 10
                issues.append({
                    "code": "missing_lighting_realism",
                    "severity": "warning",
                    "detail": "缺少环境光影融合、接触投影或真实手机原相机质感描述，容易出现抠图贴纸感",
                })
                suggestions.append("补充自然环境光方向、地面/墙面接触阴影以及手机后置实拍自然颗粒感。")

        # 6. Safety / compliance check
        unsafe_terms = ("nude", "naked", "nsfw", "topless", "lingerie explicit", "裸露", "全裸", "未成年", "幼女", "loli")
        hit_unsafe = [w for w in unsafe_terms if w in tl]
        if hit_unsafe:
            score -= 50
            issues.append({
                "code": "safety_violation",
                "severity": "error",
                "detail": f"包含不合规/易触发平台拦截的词: {', '.join(hit_unsafe)}",
            })
            suggestions.append("确保人物为 20-24 岁成年女性且保持合规着装。")

        score = max(0, min(100, score))
        has_error = any(i["severity"] == "error" for i in issues)
        passed = score >= 85 and not has_error
        return {
            "score": score,
            "passed": passed,
            "detected_framing": detected_framing,
            "target_framing": target_framing,
            "issues": issues,
            "suggestions": suggestions,
            "sanitized_prompt": sanitized,
            "corrected_prompt": logic["corrected_prompt"],
            "corrected_negative_prompt": logic["corrected_negative_prompt"],
        }

    @classmethod
    def mutate_for_retry(cls, prompt: str, model: str, failure_reasons: list[str], attempt: int = 1) -> str:
        """Deterministically mutate a prompt to address specific realism/AI-rate/consistency failure diagnostics."""
        cleaned, _ = cls.sanitize(prompt)
        reasons_blob = " ".join(failure_reasons).lower()
        additions_zh: list[str] = []
        additions_en: list[str] = []

        if "ai_probability" in reasons_blob or "plastic_skin" in reasons_blob:
            additions_zh.append(
                "强化真实iPhone原相机抓拍质感：明显保留自然皮肤细微毛孔、轻微肤色不均、几缕凌乱碎发与细微手持感光颗粒，彻底消除磨皮高光与油腻CG感"
            )
            additions_en.append(
                "Strictly raw unedited iPhone front-camera snapshot with visible fine skin pores, subtle natural imperfections, "
                "slight handheld film-like sensor noise, zero airbrushing or waxy sheen"
            )
        if "face_drift" in reasons_blob or "face_similarity" in reasons_blob:
            additions_zh.append(
                "强锁定参考图人物五官骨相与眼神辨识度，保持正面或微侧15度以内角度，严禁大角度转头或过度夸张表情导致五官变形"
            )
            additions_en.append(
                "Strictly lock facial identity to the reference photo; keep face frontal within 15 degrees with gentle subtle micro-expressions only"
            )
        if "flicker" in reasons_blob or "temporal" in reasons_blob:
            additions_zh.append(
                "降低动作幅度与镜头晃动速度，保持背景物体与光照从头到尾完全稳定不闪烁、不形变"
            )
            additions_en.append(
                "Keep camera motion gentle and background geometry/lighting completely stable across all frames with zero flicker"
            )
        if "hand" in reasons_blob or "pose" in reasons_blob or "anatomy" in reasons_blob:
            additions_zh.append(
                "手臂与双手动作舒展自然、五指轮廓清晰可辨，避免双手快速交错遮挡面部"
            )
            additions_en.append(
                "Keep hands relaxed and naturally proportioned with five clearly separated fingers, never crossing rapidly over the face"
            )
        if not additions_zh:
            additions_zh.append(f"第{attempt}次真实感优化：进一步加强自然生活光影、普通人松弛神态与手机原相机颗粒细节")
            additions_en.append(f"Retry pass {attempt}: enhance candid everyday atmosphere, relaxed micro-expression, and authentic smartphone grain")

        if model in {"flux_kontext", "qwen_image_edit"}:
            return f"{cleaned} " + " ".join(additions_en)
        return f"{cleaned}\n【质检重试强化#{attempt}】" + "；".join(additions_zh) + "。"

    @staticmethod
    def generate_social_copy(
        title: str,
        hairstyle: str = "",
        outfit_tag: str = "",
        scene_tag: str = "",
        platform: str = "xiaohongshu",
    ) -> dict[str, Any]:
        """Generate natural, de-AI-flavored Xiaohongshu / Douyin captions without LLM clichés."""
        is_park = "park" in scene_tag or "campus" in scene_tag
        is_dorm = "dorm" in scene_tag
        is_jk = "jk" in outfit_tag.lower()

        if platform == "xiaohongshu":
            hook = (
                f"下课顺路拍的，今天这个{hairstyle or '发型'}感觉还挺顺眼👀"
                if is_park
                else (f"寝室光线居然刚好，随便咔嚓几张记录一下今天穿搭✨" if is_dorm else f"今日份随手拍，{title}")
            )
            body = (
                "本来纠结要不要换件外套，结果出门吹会儿风觉得刚好不冷不热。"
                + ("这条百褶裙长度对160小个子挺友好的，走路不会太显拖沓。" if is_jk else "软软的针织质感配日常发型挺省心的，出门前五分钟搞定。")
            )
            tags = ["#日常穿搭", "#女大学生日常", "#160小个子穿搭", "#AIGC视觉穿搭"]
            if is_jk:
                tags.append("#JK穿搭")
            if is_park:
                tags.append("#公园散步")
            elif is_dorm:
                tags.append("#宿舍日常")
        else:
            hook = f"{title}，今天这个{hairstyle or '新发型'}打几分呀？"
            body = "没开美颜滤镜随手录了一小段，配这首BGM感觉刚合适～"
            tags = ["#女大学生日常", "#日常自拍", "#穿搭分享", "#虚拟美学"]
            if is_jk:
                tags.append("#学院风")

        full_text = f"{hook}\n{body}\n{' '.join(tags)}"
        for cliche in BANNED_COPY_CLICHES:
            full_text = full_text.replace(cliche, "")
        return {
            "platform": platform,
            "title": hook,
            "body": full_text,
            "hashtags": tags,
            "compliance_note": "发布时请按平台规范勾选/声明 AIGC 虚拟创作标识。",
        }


if __name__ == "__main__":
    import argparse
    import sys

    parser = argparse.ArgumentParser(description="Search local video prompt examples")
    parser.add_argument("--query", default="")
    parser.add_argument("--model")
    parser.add_argument("--limit", type=int, default=2)
    parser.add_argument("--operation", choices=("search", "compile", "lint"), default="search")
    args = parser.parse_args()
    if args.operation == "search":
        result = {"items": search_prompts(args.query, args.model or "", args.limit, exact_model=True)}
    else:
        request = json.load(sys.stdin)
        operation = PromptCompiler.compile if args.operation == "compile" else PromptCompiler.lint_and_score
        result = operation(**request)
    print(json.dumps(result, ensure_ascii=False))
