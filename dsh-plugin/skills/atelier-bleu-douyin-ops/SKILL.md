---
name: atelier-bleu-douyin-ops
description: 抖音/快手/小红书创作者账号运营技能：连接账号扫码登录、创建与绑定人设卡、同步作品评论、按人设起草候选回复、经用户确认发送回复、注册本地视频并安全发布到抖音/快手。当用户要求连抖音、发视频、看评论或回复评论时必须加载。
---

# Atelier Bleu · 抖音 / 快手 / 小红书对话运营手册

所有社媒能力均由 `d:\末流\backend\` 中已验证的真实模块驱动（Playwright 可见窗口扫码 + Windows DPAPI 加密会话 + 频率限流 + 幂等 `request_id`），在 DSH 对话里通过 4 个工具即可完成全流程。

## 1. 连接账号与人设绑定（`atelier_accounts`）
1. 先查现有账号：`atelier_accounts(action="list")`。
2. 若无对应抖音/快手账号，新建：`atelier_accounts(action="create", name="主号抖音", platform="douyin")`。
3. 扫码登录：`atelier_accounts(action="login", account_id=...)` — 会在桌面弹出**可见浏览器窗口**，提示用户用手机扫码；扫码完成后调用 `atelier_accounts(action="status", account_id=...)` 确认状态变为 `connected`（会话自动加密存入 DPAPI）。
4. 创建并绑定人设卡：
   - `atelier_accounts(action="save_persona", persona={persona_name, age_style, tone, catchphrases, banned_words, disclosure_mode, reply_boundaries})`
   - `atelier_accounts(action="bind_persona", account_id=..., persona_id=...)`
   - 注意：1 张人设卡只能绑定 1 个账号（防多号人设串味）。

## 2. 同步评论与人设回复（`atelier_comments`）
1. 同步评论：`atelier_comments(action="sync", account_id=..., platform="douyin", limit=30)`（可传 `aweme_ids` 指定单条作品）。
2. 查看待处理评论：`atelier_comments(action="list", account_id=..., status="pending")`。
3. 生成人设候选回复：`atelier_comments(action="draft", comment_id=..., tone="")`。
   - 系统自动过滤引战/交易/隐私高危评论与禁用词；若账号启用 `disclosure_mode="aigc"` 会自动附 `（AI 虚拟创作）`。
4. **安全确认后发送**：
   - 将评论原文、意图与候选回复简洁呈现给用户，**待用户明确确认后**再调用：
     `atelier_comments(action="reply", comment_id=..., text=..., confirm=true, request_id="稳态ID")`
   - **重要**：若网络波动重试同一条回复，必须复用相同的 `request_id`（防止重复评论）；若返回 `uncertain`，提示用户到创作者中心核对，禁止盲目重发。
5. **可选白名单自动回复**：仅当用户明确要求开启时，调用 `atelier_comments(action="set_policy", account_id=..., policy={enabled: true, intents: ["praise", "outfit"], hourly_limit: 6, daily_limit: 20, blocked_words: [...]})`。

## 3. 视频发布与定时排期（`atelier_publish`）
1. 先用 `atelier_catalog_list(scope="recent_outputs")` 找到要发的本地成品路径 `output_path`。
2. 起草去 AI 味标题、正文与 3–5 个话题标签，展示给用户确认账号、时间、AIGC 标识开关与封面秒数。
3. **默认先模拟校验（`dry_run: true`）**：
   `atelier_publish(action="create", output_path=..., account_ids=[...], title=..., caption=..., tags=[...], aigc=true/false, dry_run=true)`
   （工具会自动把本地成品 MP4 注册进 SQLite `assets`，无需手工导入。）
4. **用户确认后真实发布**：
   `atelier_publish(action="create", ..., dry_run=false, confirm=true)`
   - 若要马上发，再调 `atelier_publish(action="run_now", schedule_id=...)`。
   - 发布成功后自动用 `atelier_memory_record(target_id=output_path, published_platform="douyin", traffic_notes="已发布")` 回写记忆库。

## 4. 紧急刹车（`atelier_emergency_pause`）
用户一旦说「停下 / 急停 / 别发了」，立刻调用 `atelier_emergency_pause(paused=true)`，全局拦截所有待发排期、评论自动回复与后台采集任务。
