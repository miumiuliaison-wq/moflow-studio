"""Deterministic checks for supported prompt phrases and explicit evidence."""
from __future__ import annotations

import re

VIDEO_PROMPT_MODELS = frozenset({
    "hailuo_i2v", "hailuo_t2v", "hailuo_video_edit", "minimax_i2v", "minimax_t2v",
    "scail2_v3", "wan22_animate", "wan22_i2v", "kling_video",
})
VIDEO_NEGATIVE_ZH = "保持人物身份和身形比例，不出现多指、衣料穿模或背景几何扭曲。"
RESTRAINED_EXPRESSION_ZH = "表情幅度始终很小，不突然张嘴大笑、夸张露齿或剧烈挑眉瞪眼。"
CAMERA_COMMANDS = (
    "Truck left", "Truck right", "Pan left", "Pan right", "Push in", "Pull out",
    "Pedestal up", "Pedestal down", "Tilt up", "Tilt down", "Zoom in", "Zoom out",
    "Shake", "Tracking shot", "Static shot",
)
_CAMERA_NAMES = {command.lower(): command for command in CAMERA_COMMANDS}
_CAMERA_ALIASES = {"handheld": "Shake", "push out": "Pull out"}
_OPPOSITE = [set(CAMERA_COMMANDS[i:i + 2]) for i in range(0, 12, 2)]
_BRACKETS = re.compile(r"\[([^\[\]]*)\]")
_SECOND = r"\d+(?:\.\d+)?\s*(?:秒|s\b|seconds?\b)"
_TIME_RANGE = re.compile(rf"(?<![\d.])(?:第\s*)?(?:{_SECOND}|\d+(?:\.\d+)?)[ \t]*(?:[-–—－~～到至]|\bto\b)[ \t]*(?:第\s*)?{_SECOND}", re.I)
_PHASE = re.compile(
    r"然后|随后|接着|切至|此后|再(?:慢慢|缓缓|逐渐|抬|站|起|迈|看|转|走|拉|推|摇|停|锁)|"
    r"\b(?:then|afterwards|next|followed by|before)\b|" + _TIME_RANGE.pattern,
    re.I,
)
_SPLIT_CLAUSE = re.compile(r"(?<!\d)\.(?!\d)|[，,。；;！!\n]+")
_NEGATION = re.compile(
    r"不要|禁止|避免|切勿|不能|不(?:露齿|大笑|张嘴|瞪眼|挑眉|开口|说话|虚化|显示|展示|出现|入镜|走|跳|晃|移动|推进|拉远|突然|夸张)|别(?=让|把|再|张|大|露|挑|瞪|扭|走|说|改|换)|无(?!袖|缝|框)|"
    r"\b(?:no|never|avoid|without|do not|not|zero)\b", re.I,
)
FRAMING = {
    "full_body": r"全身(?:照|镜头|正面|入镜|景别|构图|站姿|(?=[，,。；;\s]|$))|头顶到(?:双)?脚|脚(?:鞋|履)完整入镜|full[- ]body|head to (?:toe|feet)",
    "three_quarter": r"[七7]分(?:中景|景别|镜头|身|构图|$)|小腿上半部分入镜|three[- ]quarter|framed[^,。]{0,24}below the knees",
    "half_body": r"半身|胸上中近景|盆骨以上|腰(?:臀|部)以上|half[- ]body|waist[- ]up",
    "close_up": r"面部特写|特写(?:镜头|构图|(?=[，,。；;\s]|$))|大头照|close[- ]up|headshot",
}
_STATIC = r"固定机位|机位固定|固定镜头|镜头固定|镜头锁定|三脚架(?:固定|锁定)|\b(?:locked[- ]off|fixed camera|camera remains fixed|static shot)\b"
_MOVE = r"镜头(?:缓缓|慢慢|平稳|向左|向右|轻微|平滑|随[^，。]{1,8})*(?:推进|推近|拉远|跟拍|跟随|横移|摇摄|左摇|右摇|上仰|下俯|晃动|移动|变焦)|跟拍镜头|camera\s+(?:(?:slowly|gently|gradually)\s+)?(?:pushes in|pulls out|pans|tracks|moves|tilts|zooms|drifts|shakes)"
_STEPS = r"迈(?:出|步)?|走(?:路|向|动|过|近|两步)|向前走|步行|奔跑|踢腿|踏步|跳跃|\b(?:walks?|runs?|steps?(?: forward)?|kicks?|jumps?)\b"
_SITTING = r"坐(?:姿|在|着|下)|\b(?:seated|sitting|sits?|sits down)\b"
_STANDING = r"起身|站起|站立|\b(?:stands? up|rises?|standing)\b"
_PHONE = r"低头(?:看|盯)[^，。；]{0,8}手机|\blooks? down at (?:her |his |the )?phone\b"
_GAZE = r"直视镜头|看向镜头|望向镜头|\b(?:looks? (?:directly )?(?:at|into) the camera|direct eye contact)\b"
_DYNAMIC = (
    _STEPS + "|" + _STANDING + "|" + _MOVE
    + r"|呼吸|眨(?:了?[一二两三\d]+[次下])?眼|抬(?:起|眼|头|手|肩|臂)|垂眼|低头|转(?:头|身|向)|回头|侧头|歪头|放下|落回|摆动|轻晃|飘动|掠过|"
    r"移(?:向|开|动)|起伏|嘴角(?:抬起|上扬)|逐渐[^，。]{0,10}(?:微笑|浅笑)|撩发|整理|轻抚|收势|点头|微动|"
    r"\b(?:blinks?|breathes?|turns?|raises?|lowers?|lifts?|shifts?|sways?|settles?|nods?|tilts? (?:her |his )?head|looks? (?:up|down|toward)|smiles? gradually)\b"
)
_ACTIONS = (
    _STEPS, r"起身|站起|站起来|\b(?:stands up|rises)\b", r"坐下|\bsits down\b",
    r"转身|旋身|\bturns? (?:around|her body)\b", r"下蹲|蹲下|\bsquats?\b",
    r"抬(?:起)?(?:左|右|双)?手|举(?:起)?(?:左|右|双)?手|\braises? (?:her |his |both )?(?:hands?|arms?)\b",
    r"挥(?:动)?(?:左|右|双)?手|\bwaves? (?:her |his )?hand\b",
    r"换装|脱掉外套|穿上外套|\bchanges? (?:clothes|outfits?)\b",
    r"跳切|切镜|\bjump cuts?\b",
)
_GARMENTS = {
    "hair": r"发色|头发|长发|短发|发型|hair",
    "shirt": r"衬衫|shirt",
    "top": r"上衣|T恤|tee|top",
    "jacket": r"外套|夹克|jacket|coat",
    "dress": r"连衣裙|dress",
    "bottom": r"下装|短裙|百褶裙|裤子|牛仔裤|skirt|trousers|pants|jeans",
}
_ATTRIBUTES = (
    (r"红色?|red", r"蓝色?|blue", r"黑色?|black", r"白色?|white", r"绿色?|green", r"黄色?|yellow", r"粉色?|pink"),
    (r"长袖|long[- ]sleeved?", r"短袖|short[- ]sleeved?", r"无袖|sleeveless"),
    (r"纯棉|棉质|cotton", r"丝绸|真丝|silk", r"牛仔(?:布)?|denim", r"皮质|leather", r"亚麻|linen"),
    (r"短裙|百褶裙|skirt", r"裤子|牛仔裤|trousers|pants|jeans"),
    (r"长发|long hair", r"短发|short hair"),
    (r"马尾|ponytail", r"披发|hair down"),
)
_CONCEPTS = {
    "visible_teeth": r"露齿|露出牙齿|show(?:ing|s)? (?:her |his )?teeth|toothy smile|visible teeth",
    "blurred_background": r"浅景深|背景(?:被)?虚化|shallow depth of field|background blur|bokeh",
    "dialogue": r"开口说话|说话|对话|\b(?:dialogue|speaks?|talks?)\b",
    "slow_motion": r"慢动作|slow[- ]motion",
    "closed_lips": r"闭嘴|嘴唇轻合|嘴唇闭合|closed lips|lips (?:stay|remain) closed",
}
_SLOT = re.compile(r"\bimage\s*([1-9]\d*)\b|(?:图|图片)\s*([1-9]\d*|[一二三])", re.I)
_LEFT = r"(?:画面)?左(?:侧|边|上|方)?|\b(?:screen[- ]?)?left\b"
_RIGHT = r"(?:画面)?右(?:侧|边|上|方)?|\b(?:screen[- ]?)?right\b"
_CONTACT = r"人物|主体|脸颊|面部|subject|woman|face"
_SCENE = r"环境|场景|背景|窗户|environment|scene|background|window"

_BODY_DETAIL = r"前臂|手腕|手指|肘|双手|[左右]手|肩|下巴|颈|腰|胯|髋|膝|脚|重心|\b(?:arm|elbow|wrist|fingers?|hands?|shoulders?|chin|neck|hips?|feet|weight)\b"
_ACTION_DETAIL = r"抬|落|弯|伸|收|松|摆|垂|移|转|贴|停|撑|保持|稳住|起身|屈|靠|压|\b(?:lifts?|lowers?|bends?|opens?|shifts?|turns?|rests?|holds?|settles?|flexes?)\b"
_MATERIAL = r"裤袜|罗纹|针织|棉|丝绸|布料|衣料|织纹|绒|蕾丝|纱|丹宁|牛仔|纹理|缎|哑光|\b(?:ribbed|knit|cotton|fabric|cloth|satin|denim|wool|tights|weave)\b"
_CLOTHING = r"袖|领|裙|裤袜|衬衫|上衣|衣摆|纽扣|袜口|腰线|腰带|\b(?:hem|sleeve|collar|shirt|buttons?|tights|waistband|skirt)\b"
_CAMERA_DETAIL = r"\[(?:Static shot|Push in|Pull out|Pan [^\]]+|Tilt [^\]]+|Tracking shot|Shake|Zoom [^\]]+)\]|固定|锁定|机位沿|镜头(?:保持|停|摇|缓|向|跟|侧移|等速)|不移机|\b(?:locked[- ]off|static|fixed|camera (?:holds|tracks|pans|pushes|moves|remains))\b"
_SPACE_DETAIL = r"画面(?:中央|中间|正中|左侧|右侧|偏左|偏右)|正对镜头|向镜头|背对镜头|朝(?:向)?(?:画面|镜头)|\b(?:screen[- ](?:left|right)|center(?:ed| frame)|toward the (?:camera|lens)|faces? the camera|frame's (?:left|right))\b"
_SCENE_DETAIL = r"门框|墙|窗|地砖|地板|桌|椅|路面|树|柜|走廊|人行道|灯|镜框|栏杆|\b(?:door(?:frame)?|wall|window|floor|tiles?|table|chair|path|trees?|cabinet|hallway|pavement|lamp|railings?)\b"
_SCENE_CHANGE = r"透视|景深|视差|遮挡|阴影|树影|亮斑|光斑|光线|背景.{0,9}(?:稳定|保持|不动)|线条.{0,7}(?:维持|保持|稳定)|\b(?:perspective|parallax|occludes?|shadows?|lighting|depth of field|background (?:holds|stays|remains))\b"
_EXAGGERATED = r"(?:开怀|放声|夸张)?大笑|狂笑|张大嘴|露齿|露出牙齿|剧烈挑眉|瞪大眼|瞪眼|剧烈表情变化|情绪(?:剧烈|骤然|突然)跳变|\b(?:bursts? out laugh(?:ing|ter)|roars? with laughter|laughs? (?:loudly|wildly)|mouth (?:opens? )?wide|wide[- ]eyed|bulging eyes|toothy smile|visible teeth|exaggerated (?:grin|expression))\b"
_INLINE_CONSTRAINT = re.compile(r"(?:^|[，,。；;.!?！])\s*(?:全程\s*)?(?:不要|不出现|不得|严禁|避免|禁止|切勿|别让|不突然|不夸张|do not\b|never\b|avoid\b|without\b|no\s+(?!camera\s+movement\b))\s*[^，,。；;.!?！]{2,}", re.I)


def video_constraint_tail(prompt: str) -> re.Match[str] | None:
    spans = list(_TIME_RANGE.finditer(prompt))
    return _INLINE_CONSTRAINT.search(prompt, spans[-1].end() if spans else 0)


def video_positive_text(prompt: str) -> str:
    tail = video_constraint_tail(prompt)
    return _positive(prompt[:tail.start()] if tail else prompt)


def video_detail_issues(prompt: str, *, allow_exaggerated_expression: bool = False) -> list[dict[str, str]]:
    """Check authored evidence cues independently from a model's physical rules."""
    issues = []

    def add(code: str, detail: str) -> None:
        issues.append({"code": code, "severity": "error", "detail": detail})

    def has(pattern: str, text: str) -> bool:
        return bool(re.search(pattern, text, re.I))

    if "\n" in prompt or "\r" in prompt or has(r"```|^(?:#|[-*] )|(?:负向提示词|negative prompt)\s*[:：]", prompt):
        add("video_single_paragraph", "视频正文须为连续一段，约束写成句子并合在末尾。")
    spans = list(_TIME_RANGE.finditer(prompt))
    tail = video_constraint_tail(prompt)
    if not tail or (spans and tail.start() <= spans[-1].end()):
        add("missing_inline_negative", "请在最后一个秒段的动作之后合写明确的否定约束句。")
    positive = video_positive_text(prompt)
    timed = _positive(prompt[spans[0].end():tail.start() if tail else len(prompt)]) if spans else ""
    cjk = len(re.findall(r"[\u4e00-\u9fff]", positive))
    words = len(re.findall(r"\b[A-Za-z]+(?:[-'][A-Za-z]+)*\b", positive))
    if cjk / 190 + words / 95 < 1:
        add("video_detail_density", "可见细节过少，中文建议约 240–480 字，先写清各秒段物理变化。")
    if not allow_exaggerated_expression and has(_EXAGGERATED, positive):
        add("exaggerated_expression", "默认只写自然眨眼、很小的视线与唇角变化。夸张表情须由用户明确指定。")
    dimensions = {
        "body_action": (has(_BODY_DETAIL, timed) and has(_ACTION_DETAIL, timed), "肢体动作轨迹"),
        "expression": (has(r"视线|目光|眼神|抬眼|垂眼|\bgaze\b|\bglances?\b", timed)
                       and has(r"眨眼|眨[^，。；]{0,5}眼|眼睑|眼皮|\bblinks?\b|\beyelids?\b", timed)
                       and has(r"唇|嘴角|\b(?:lips?|mouth)\b", timed)
                       and has(r"眉|\b(?:eyebrows?|brows?)\b", timed), "视线、眨眼、唇角及眉眼"),
        "scene": (has(_SCENE_DETAIL, positive) and has(_SCENE_CHANGE, timed), "场景实体与光影或空间变化"),
        "camera": (has(_CAMERA_DETAIL, prompt) and has(r"平视|仰拍|俯拍|眼高|焦段|机位高|eye[- ]level|low angle|high angle|\b\d+\s*mm\b", positive)
                   and (has(r"首帧景别|参考景别", positive) or any(has(pattern, positive) for pattern in FRAMING.values())), "机位高度、景别与运镜"),
        "direction": (has(_SPACE_DETAIL, positive) and has(r"向|朝|移至|转至|左|右|靠近|后退|\b(?:left|right|toward|back|forward)\b", timed), "人物画面方位与移动方向"),
        "clothing": (has(_MATERIAL, positive) and has(_CLOTHING, positive)
                     and has(r"(?:衣料|衣摆|袖|衣领|裤袜|布料|罗纹|面料|褶皱|纹理|fabric|folds?|hem|sleeves?|tights)[^。；;.!?]{0,25}(?:牵|绷|伸|落|贴|垂|卷|拉|松|收|摆|堆|亮|暗|回|tugs?|stretches?|relaxes?|settles?|shifts?|falls?|catches?)", timed), "服装结构、面料及随动作变化"),
    }
    for key, (covered, label) in dimensions.items():
        if not covered:
            add(f"missing_video_{key}", f"补充{label}。")
    camera_global = has(_CAMERA_DETAIL, prompt[:spans[0].start()]) if spans else False
    for i, span in enumerate(spans):
        start, end = map(float, re.findall(r"\d+(?:\.\d+)?", span[0]))
        stop = spans[i+1].start() if i+1 < len(spans) else len(prompt)
        beat = _positive(prompt[span.end():stop])
        if end - start > 2.00001 or not (
            (has(_BODY_DETAIL, beat) and has(_ACTION_DETAIL, beat)) or has(_CAMERA_DETAIL, beat)
        ) or not (camera_global or has(_CAMERA_DETAIL, prompt[span.end():stop])):
            add("underspecified_video_beat", f"{span[0]}须在两秒以内，写明可见的动作或机位状态，并使运镜可追踪。")
    return issues


def _positive(text: str) -> str:
    """Ignore negated tails while retaining the assertion before them."""
    text = _BRACKETS.sub("", text)
    return "，".join(_NEGATION.split(clause, maxsplit=1)[0] for clause in _SPLIT_CLAUSE.split(text))


def _command(name: str) -> str | None:
    key = " ".join(name.lower().split())
    return _CAMERA_NAMES.get(key) or _CAMERA_ALIASES.get(key)


def _camera_conflict(commands: set[str]) -> bool:
    return (
        ("Static shot" in commands and len(commands) > 1)
        or any(pair <= commands for pair in _OPPOSITE)
    )


def _garment_conflict(text: str) -> bool:
    if re.search(r"换装|换成|脱掉|换上|换发型|\b(?:changes? (?:into|outfit)|switches? to|replaces?)\b", text, re.I):
        return False
    seen: dict[tuple[str, int], set[int]] = {}
    for clause in _SPLIT_CLAUSE.split(_positive(text)):
        for garment, pattern in _GARMENTS.items():
            for hit in re.finditer(pattern, clause, re.I):
                before = re.split(r"和|配|与|以及|\band\b|\bwith\b", clause[:hit.start()], flags=re.I)[-1]
                suffix = re.match(r"\s*(?:为|呈|是|变为|is|turns?)\s*([^并，。]{1,24})", clause[hit.end():], re.I)
                if suffix:
                    suffix_text = re.split(r"和|配|与|以及|\band\b|\bwith\b", suffix[1], flags=re.I)[0]
                    before += " " + suffix_text
                for group, variants in enumerate(_ATTRIBUTES):
                    values = {
                        n for n, variant in enumerate(variants)
                        if re.search(
                            rf"(?<![A-Za-z])(?:{variant})(?![A-Za-z])" if variant.isascii() else variant,
                            f"{before[-24:]} {hit[0]}", re.I,
                        )
                    }
                    if len(values) == 1:
                        previous = seen.setdefault((garment, group), set())
                        if previous and values != previous:
                            return True
                        previous.update(values)
    return False


def _slot_number(match: re.Match[str]) -> int:
    value = match[1] or match[2]
    return "一二三".index(value) + 1 if value in "一二三" else int(value)


def _primary_light(text: str, anchor: str) -> set[str]:
    values = set()
    for clause in _SPLIT_CLAUSE.split(text):
        if re.search(anchor, clause, re.I) and re.search(r"主光|key light|main light", clause, re.I):
            if re.search(_LEFT, clause, re.I):
                values.add("left")
            if re.search(_RIGHT, clause, re.I):
                values.add("right")
            if re.search(r"冷(?:色|调|白)|\bcool\b", clause, re.I):
                values.add("cool")
            if re.search(r"暖(?:色|调|白)|\bwarm\b", clause, re.I):
                values.add("warm")
    return values


def audit_prompt(
    prompt: str, *, model: str = "", duration_sec: float = 6, first_frame_pose: str = "",
    negative_prompt: str = "", target_framing: str = "", num_images: int = 1,
) -> dict:
    """Return issue codes and narrow corrections; ambiguous choices remain flagged."""
    issues: dict[str, str] = {}
    matched_framing: list[str] = []
    is_i2v = model in {"hailuo_i2v", "minimax_i2v"}
    native_camera = is_i2v or model in {"hailuo_t2v", "minimax_t2v"}
    corrected_prompt = prompt
    corrected_negative = negative_prompt

    def check(code: str, detail: str) -> None:
        issues.setdefault(code, detail)

    if native_camera:
        def canonical_group(match: re.Match[str]) -> str:
            commands = []
            for name in re.split(r"[,，]", match[1]):
                full = _command(name)
                if full is None:
                    check("minimax_camera_syntax", f"海螺原生命令表没有 [{name.strip()}]。")
                    continue
                if name.strip() != full:
                    check("minimax_camera_syntax", f"海螺命令写作 [{full}]。")
                if _camera_conflict(set(commands) | {full}):
                    check("camera_conflict", "同一方括号内的并行运镜互斥。")
                    continue
                if full not in commands:
                    commands.append(full)
            if len(commands) > 3:
                check("camera_command_budget", "单组并行运镜推荐最多三个。")
            return "[" + ",".join(commands[:3]) + "]" if commands else ""

        corrected_prompt = _BRACKETS.sub(canonical_group, prompt)
        if re.search(r"[\[\]]", _BRACKETS.sub("", prompt)):
            check("minimax_camera_syntax", "运镜命令的方括号未配对。")
        if len(prompt) > 2000:
            check("minimax_prompt_length", "海螺 02 / 2.3 原生提示词上限为 2000 字符。")

    for phase in filter(str.strip, _PHASE.split(prompt)):
        positive = _positive(phase)
        commands = {
            command for group in _BRACKETS.findall(phase) for name in re.split(r"[,，]", group)
            if (command := _command(name))
        }
        fixed = bool(re.search(_STATIC, positive, re.I))
        moving = bool(re.search(_MOVE, positive, re.I))
        if (fixed and (moving or commands - {"Static shot"})) or (moving and "Static shot" in commands):
            check("camera_conflict", "同一动作阶段同时锁定机位并要求镜头位移。")

        framing = [name for name, pattern in FRAMING.items() if re.search(pattern, positive, re.I)]
        matched_framing.extend(framing)
        if len(framing) > 1:
            check("framing_conflict", "同一阶段要求了两个景别。")
        if set(framing or [target_framing]) & {"half_body", "close_up"} and re.search(
            r"脚(?:步|掌|尖|跟|鞋|落地)|腿部动作|踢腿|踏步特写|\b(?:visible footwork|show(?:s)? (?:her |his )?(?:feet|footwork)|foot lands)\b",
            positive, re.I,
        ):
            check("framing_conflict", "当前景别无法展示指定的下肢细节。")

        if re.search(_SITTING, positive, re.I) and re.search(_STEPS, positive, re.I) and not re.search(_STANDING, positive, re.I):
            check("physical_causality", "从坐姿到走动需要用起身与落脚承接。")
        if re.search(_PHONE, positive, re.I) and re.search(_GAZE, positive, re.I) and not re.search(r"抬眼|抬头|looks? up", positive, re.I):
            check("physical_causality", "从手机移到镜头的视线需要先抬眼。")
        if re.search(_CONCEPTS["closed_lips"], positive, re.I) and any(
            re.search(_CONCEPTS[concept], positive, re.I) for concept in ("visible_teeth", "dialogue")
        ):
            check("physical_causality", "同一时刻唇部无法闭合又露齿或说话。")

    if matched_framing and target_framing in FRAMING and matched_framing[0] != target_framing:
        check("framing_conflict", f"开场景别应按已知构图 {target_framing}。")

    positive = video_positive_text(prompt) if model in VIDEO_PROMPT_MODELS else _positive(prompt)
    if (re.search(r"密闭室内|门窗紧闭|sealed room|closed windows", positive, re.I)
            and re.search(r"微风|阵风|吹拂|\b(?:breeze|gust)\b", positive, re.I)
            and not re.search(r"风扇|空调|通风|送风|\b(?:fan|vent|air conditioning)\b", positive, re.I)):
        check("physical_causality", "密闭室内的气流缺少来源，可改用动作带起的惯性。")
    if re.search(r"夜晚|深夜|午夜|\b(?:nighttime|midnight|at night)\b", positive, re.I) and re.search(
        r"正午阳光|午间日照|\b(?:midday|noon) sun(?:light)?\b", positive, re.I
    ) and not re.search(r"到正午|转为白天|延时|次日|time[- ]lapse|becomes daytime", positive, re.I):
        check("physical_causality", "夜景与同场正午日照矛盾。")
    if _garment_conflict(positive):
        check("appearance_conflict", "同一服饰或头发的属性前后不一致。")

    if model in VIDEO_PROMPT_MODELS:
        spans = list(_TIME_RANGE.finditer(prompt))
        if not spans:
            check("missing_video_timeline", "请用秒段标明可见动作与运镜，例如 0–2秒、2–4秒、4–6秒。")
        else:
            previous_end = 0.0
            for index, span in enumerate(spans):
                start, end = map(float, re.findall(r"\d+(?:\.\d+)?", span[0]))
                if abs(start - previous_end) > 1e-5 or end <= start:
                    check("invalid_video_timeline", "秒段须按顺序从 0 秒连续衔接，每段时长大于零。")
                next_start = spans[index + 1].start() if index + 1 < len(spans) else len(prompt)
                if not re.search(r"[^\W\d_]", prompt[span.end():next_start]):
                    check("empty_video_beat", "每个秒段需明确写出可见动作、姿态或运镜。")
                previous_end = end
            if abs(previous_end - duration_sec) > 1e-5:
                check("invalid_video_timeline", f"末段须结束于目标成片时间 {duration_sec:g} 秒。")
        action_count = sum(len(re.findall(action, positive, re.I)) for action in _ACTIONS)
        if (duration_sec <= 6 and action_count >= 4) or (6 < duration_sec <= 10 and action_count >= 6):
            check("action_overload", "当前时长内复杂动作过密，保留主动作和必要的承接。")
    if is_i2v:
        known_camera = [
            _command(name) for group in _BRACKETS.findall(prompt) for name in re.split(r"[,，]", group)
        ]
        if not re.search(_DYNAMIC, positive, re.I) and not any(
            command and command != "Static shot" for command in known_camera
        ):
            check("i2v_missing_motion", "I2V 需要从首帧发生的可见动作或运镜。")
        if re.search(r"瞬移|瞬间换位|凭空出现|\bteleports?\b", positive, re.I):
            check("i2v_first_frame_conflict", "I2V 动作从首帧连续发生。")
        if first_frame_pose.lower() in {"seated", "sitting", "坐姿"}:
            first_move = re.search(f"{_STEPS}|{_STANDING}", positive, re.I)
            if first_move and not re.fullmatch(_STANDING, first_move[0], re.I):
                check("i2v_first_frame_conflict", "首帧坐姿在迈步前需要起身。")

    neg_clauses = [clause for clause in _SPLIT_CLAUSE.split(negative_prompt) if clause.strip()]
    constraint_tail = video_constraint_tail(prompt) if model in VIDEO_PROMPT_MODELS else None
    inline_negative = prompt[constraint_tail.start():] if constraint_tail else ""
    if any(re.search(pattern, positive, re.I) and re.search(pattern, inline_negative, re.I) for pattern in _CONCEPTS.values()):
        check("negative_conflict", "段内否定约束与已写的表情、景深或动作冲突。")
    rejected = set()
    for pattern in _CONCEPTS.values():
        if re.search(pattern, positive, re.I):
            rejected.update(clause for clause in neg_clauses if re.search(pattern, clause, re.I))
    if rejected:
        check("negative_conflict", "负向词禁止了正向明确需要的画面或动作。")
        # Drop only clauses that refer exclusively to the conflicting concept.
        for clause in rejected:
            remainder = clause
            for pattern in _CONCEPTS.values():
                if re.search(pattern, positive, re.I):
                    remainder = re.sub(pattern, "", remainder, flags=re.I)
            if re.fullmatch(r"(?:\s|不要|禁止|切勿|避免|别|勿|无|不|明显|过度|the|do not|no|avoid|without|never)*", remainder.strip(), re.I):
                corrected_negative = re.sub(rf"(?:^|[，,。；;\n]){re.escape(clause)}(?=$|[，,。；;\n])", "", corrected_negative)
        corrected_negative = corrected_negative.strip(" ，,。；;\n")

    image_count = max(3, num_images) if model == "qwen21_headswap_scene" else num_images
    if image_count > 1:
        slots = {_slot_number(hit) for hit in _SLOT.finditer(prompt)}
        if slots - set(range(1, image_count + 1)):
            check("image_slot_conflict", "提示词引用了未提供的参考图槽位。")
        if model == "qwen21_headswap_scene":
            roles = (
                r"五官|脸部?|发型|面部|face|facial|hair|identity",
                r"服装|衣服|面料|穿搭|clothing|outfit|fabric|garment",
                r"场景|环境|背景|location|scene|environment|background",
            )
            for phase in re.split(r"[。；;]|\band\b", prompt, flags=re.I):
                hits = list(_SLOT.finditer(phase))
                for index, hit in enumerate(hits):
                    slot = _slot_number(hit)
                    if slot not in {1, 2, 3}:
                        continue
                    start = hits[index - 1].end() if index else 0
                    before = phase[start:hit.start()].rsplit(",", 1)[-1].rsplit("，", 1)[-1]
                    after = re.match(r"\s*(?:负责|提供|用于| supplies | provides |:|：)\s*([^，,。;]+)", phase[hit.end():], re.I)
                    candidate = after[1] if after else before[-45:]
                    found = [n + 1 for n, role in enumerate(roles) if re.search(role, candidate, re.I)]
                    if len(found) == 1 and slot != found[0]:
                        check("image_slot_conflict", "三图换头流程的身份、服装或场景引用错位。")
        subject_light = _primary_light(positive, _CONTACT)
        scene_light = _primary_light(positive, _SCENE)
        if any(a in subject_light and b in scene_light for a, b in (
            ("left", "right"), ("right", "left"), ("cool", "warm"), ("warm", "cool")
        )):
            check("fusion_lighting_conflict", "人物主光与背景主光的方向或冷暖不一致。")
        for side, pattern in (("left", _LEFT), ("right", _RIGHT)):
            if side in (scene_light | subject_light) and re.search(
                rf"(?:投影|影子|cast shadow)[^，。;]{{0,18}}(?:朝|向|to)\s*{pattern}", positive, re.I
            ):
                check("fusion_lighting_conflict", "接触点外的主投影应背离主光。")

    # Repair phrases whose intended priority is explicit. Other conflicts remain
    # visible in the audit so a caller can resolve the actual creative intent.
    if "physical_causality" in issues:
        if re.search(r"密闭室内|门窗紧闭", positive) and not re.search(r"风扇|空调|通风|送风", positive):
            corrected_prompt = re.sub(r"微风吹拂(?:下)?(?:的)?(?:长发|发丝)(?:轻轻)?飘[扬动]", "发丝自然垂落", corrected_prompt)
        if re.search(r"夜晚|深夜|午夜", positive) and not re.search(r"到正午|转为白天|延时|次日", positive):
            corrected_prompt = re.sub(r"正午阳光直射", "夜间环境光照亮人物", corrected_prompt)
        corrected_prompt = re.sub(r"保持坐姿(?P<sep>，)?(?:同时|并|却)(?=迈步|向前走)", r"从坐姿起身\g<sep>，随后", corrected_prompt)
        corrected_prompt = re.sub(r"(低头(?:看|盯)(?:着)?手机)[，,]?(?:同时|并|却)(?=直视镜头)", r"\1，随后抬眼", corrected_prompt)
        corrected_prompt = corrected_prompt.replace("，，", "，")

    return {
        "issues": [{"code": code, "severity": "error", "detail": detail} for code, detail in issues.items()],
        "detected_framing": matched_framing[0] if matched_framing else "unspecified",
        "corrected_prompt": corrected_prompt,
        "corrected_negative_prompt": corrected_negative,
    }
