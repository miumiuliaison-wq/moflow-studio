"""Selective Long-Term User Preference & Rule Memory for DeepSeek Harness (DSH).

Designed to survive context compaction without noise pollution:
  - Stores ONLY durable user preferences, prompt rules, workflow rules, and hard taboos.
  - Rejects one-off ephemeral chatter, raw file paths, or low-importance noise.
  - Deduplicates/merges repeated emphases by incrementing `mentions` and boosting priority.
  - Persists to `d:/末流/data/dsh_user_memory.json`.
"""
from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MEMORY_PATH = REPO_ROOT / "data" / "dsh_user_memory.json"

VALID_CATEGORIES = {
    "prompt_rule": "提示词编写规范",
    "workflow_rule": "流程与工具铁律",
    "style": "审美与风格偏好",
    "taboo": "绝对禁忌/避坑项",
    "asset_pref": "素材与景别偏好",
}

# Patterns that indicate ephemeral / non-durable noise (should NOT be saved to long-term memory)
EPHEMERAL_NOISE_RE = re.compile(
    r"(?:^[A-Za-z]:\\|https?://|今天天气|你好|谢谢|收到|好的|继续|停一下|帮我看下这个文件|这个链接|这一条)",
    re.IGNORECASE,
)

# High-value core rules already explicitly emphasized by the user
SEED_RULES: list[dict[str, Any]] = [
    {
        "id": "seed_follow_exact",
        "category": "workflow_rule",
        "rule": "严格按用户指令执行，不擅自加戏、不自行扩展未要求的场景或额外批次。",
        "evidence": "用户明确强调：以后按我说的来",
        "importance": 5,
        "mentions": 3,
    },
    {
        "id": "seed_two_step_confirm",
        "category": "workflow_rule",
        "rule": "多图换头/换装/场景融合必须先出静态图给用户预览确认，满意后再消耗高积分执行动作迁移。",
        "evidence": "避免假图直接进动作迁移浪费积分",
        "importance": 5,
        "mentions": 3,
    },
    {
        "id": "seed_framing_match",
        "category": "asset_pref",
        "rule": "严格按全身 / 7分（小腿上半部分）/ 半身（盆骨以上）程序化分类并保持底图与驱动舞蹈景别 1:1 匹配，杜绝全身舞驱动半身图。",
        "evidence": "用户反复强调景别不匹配会导致出片质量差",
        "importance": 5,
        "mentions": 3,
    },
    {
        "id": "seed_rich_multimg_prompt",
        "category": "prompt_rule",
        "rule": "多图融合编辑必须先调用图片逆向取证，再写出详尽丰富的提示词：写透人物五官发型肤质、衣服面料版型配色细节、场景物理实体与环境光影接触投影，严禁简短敷衍导致假贴图感。",
        "evidence": "用户指出多图融合提示词太短、衣服光影人物描述不够详细导致效果不佳",
        "importance": 5,
        "mentions": 2,
    },
    {
        "id": "seed_normal_copy",
        "category": "taboo",
        "rule": "改编发布文案保持自然正常口语，不要提农村/老家等无关地域标签，严禁 AI 腔。",
        "evidence": "用户明确要求文案正常不提农村",
        "importance": 4,
        "mentions": 2,
    },
    {
        "id": "seed_single_block_copy",
        "category": "prompt_rule",
        "rule": "正向设定、按秒动作与末尾完整否定句合写成一整段，放进单个纯文本代码块（text），一键复制。保留用户已给定的版式与骨架。",
        "evidence": "用户明确反馈分段写提示词根本复制不了",
        "importance": 5,
        "mentions": 3,
    },
    {
        "id": "seed_single_version_only",
        "category": "prompt_rule",
        "rule": "用户要一条提示词就只给一条，严禁擅自输出多个版本、中英双语对照、分镜脚本或 Wan/Hailuo/Kling/Flux 多模型提示词包，除非用户明确要求。",
        "evidence": "用户明确反馈只要一条却莫名生成三个版本和一堆模型提示词",
        "importance": 5,
        "mentions": 3,
    },
    {
        "id": "seed_preserve_user_layout",
        "category": "prompt_rule",
        "rule": "用户提供参考版式、模板或现有提示词要求修改/仿写时，必须保留用户原有版式、语序和骨架，只精准替换或细化用户要求改动的部分，严禁整段重写或套内置模板覆盖。",
        "evidence": "用户明确反馈按自己版式写词时被全部换掉",
        "importance": 5,
        "mentions": 3,
    },
    {
        "id": "seed_precise_video_six_dimensions",
        "category": "prompt_rule",
        "rule": "视频与动态提示词每 1–2 秒连续写到结束，视频逆向严格对齐原片真实秒数。详写肢体轨迹与重心、克制表情与眨眼眉唇、场景空间与光影、机位景别与运镜速度、人物方位、服装细节及面料受力六维。中文建议 240–480 字，复杂素材详写。新写视频词按模型与动作先查词库，逆向使用同次取证范例。服装以用户确认与局部图证据为准。",
        "evidence": "用户要求逐秒详写六维、增加视觉取证并严格保留源片时长",
        "importance": 5,
        "mentions": 2,
    },
    {
        "id": "seed_restrained_video_expression",
        "category": "prompt_rule",
        "rule": "默认表情幅度很小，写清视线流转、自然眨眼、眉眼放松、嘴唇轻合或嘴角极微上扬。未经用户明确要求，不写张嘴大笑、夸张露齿、剧烈挑眉瞪眼或大幅情绪跳变。",
        "evidence": "用户要求默认克制表情与极小幅变化",
        "importance": 5,
        "mentions": 2,
    },
]


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _normalize_text(s: str) -> str:
    return re.sub(r"[\s，。、；：！？,.!?;:\-_\"'()（）]+", "", (s or "").lower())


def _token_overlap(a: str, b: str) -> float:
    na, nb = _normalize_text(a), _normalize_text(b)
    if not na or not nb:
        return 0.0
    if na in nb or nb in na:
        return 0.9
    sa = {na[i : i + 2] for i in range(max(1, len(na) - 1))}
    sb = {nb[i : i + 2] for i in range(max(1, len(nb) - 1))}
    inter = len(sa & sb)
    union = len(sa | sb)
    return inter / max(union, 1)


class UserMemoryStore:
    """Selective, compaction-proof long-term memory of durable user rules & preferences."""

    def __init__(self, path: Path | str | None = None):
        self.path = Path(path) if path else DEFAULT_MEMORY_PATH
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if not self.path.exists():
            now_s = _now_iso()
            seeded = [
                {**item, "active": True, "created_at": now_s, "updated_at": now_s}
                for item in SEED_RULES
            ]
            self._save({"version": 1, "items": seeded})

    def _load(self) -> dict[str, Any]:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:
            return {"version": 1, "items": []}

    def _save(self, data: dict[str, Any]) -> None:
        self.path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def recall(self, category: str = "", min_importance: int = 3, limit: int = 30) -> dict[str, Any]:
        """Return active durable rules sorted by importance & mention frequency."""
        data = self._load()
        items = [x for x in data.get("items", []) if x.get("active", True)]
        if category:
            items = [x for x in items if x.get("category") == category]
        items = [x for x in items if int(x.get("importance", 3)) >= min_importance]
        items.sort(
            key=lambda x: (int(x.get("importance", 3)), int(x.get("mentions", 1)), x.get("updated_at", "")),
            reverse=True,
        )
        selected = items[:limit]
        return {
            "total": len(selected),
            "categories": VALID_CATEGORIES,
            "items": selected,
            "compact_brief": "\n".join(
                f"- [{x['category']}|重要度{x['importance']}|强调{x['mentions']}次] {x['rule']}"
                for x in selected
            ),
        }

    def remember(
        self,
        rule: str,
        category: str = "prompt_rule",
        evidence: str = "",
        importance: int = 4,
    ) -> dict[str, Any]:
        """Selectively store or reinforce a durable user rule, rejecting ephemeral noise."""
        clean_rule = (rule or "").strip()
        if len(clean_rule) < 8:
            return {"stored": False, "reason": "规则过短（<8字），不写入长期记忆"}
        if importance < 3:
            return {"stored": False, "reason": "重要度低于 3（非核心长期偏好），已自动过滤不入库"}
        if EPHEMERAL_NOISE_RE.search(clean_rule):
            return {"stored": False, "reason": "检测到一次性链接/路径或闲聊噪声，已拒绝污染长期记忆"}
        if category not in VALID_CATEGORIES:
            category = "prompt_rule"

        data = self._load()
        items: list[dict[str, Any]] = data.get("items", [])
        now_s = _now_iso()

        # Merge if similar rule already exists (reinforces repeated emphases!)
        for item in items:
            if not item.get("active", True):
                continue
            if _token_overlap(item.get("rule", ""), clean_rule) >= 0.62:
                item["mentions"] = int(item.get("mentions", 1)) + 1
                item["importance"] = max(int(item.get("importance", 3)), min(5, int(importance)))
                if len(clean_rule) > len(item.get("rule", "")):
                    item["rule"] = clean_rule
                if evidence:
                    item["evidence"] = evidence
                item["updated_at"] = now_s
                self._save(data)
                return {"stored": True, "action": "reinforced", "item": item}

        new_item = {
            "id": f"mem_{uuid.uuid4().hex[:10]}",
            "category": category,
            "rule": clean_rule,
            "evidence": evidence.strip(),
            "importance": max(3, min(5, int(importance))),
            "mentions": 1,
            "active": True,
            "created_at": now_s,
            "updated_at": now_s,
        }
        items.append(new_item)
        data["items"] = items
        self._save(data)
        return {"stored": True, "action": "created", "item": new_item}

    def forget(self, memory_id: str = "", keyword: str = "") -> dict[str, Any]:
        """Remove or deactivate obsolete/irrelevant memory entries."""
        data = self._load()
        items: list[dict[str, Any]] = data.get("items", [])
        removed = 0
        kw = (keyword or "").strip().lower()
        for item in items:
            if not item.get("active", True):
                continue
            if (memory_id and item.get("id") == memory_id) or (kw and kw in item.get("rule", "").lower()):
                item["active"] = False
                item["updated_at"] = _now_iso()
                removed += 1
        if removed:
            self._save(data)
        return {"removed": removed}
