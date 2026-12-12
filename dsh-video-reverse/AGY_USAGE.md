# Antigravity (AGY) 直接调用本地视频与提示词逆向引擎操作手册（v3.0 社区最佳实践版）

本手册写给**新对话中的 Antigravity (AGY)**：当用户在 `d:\末流` 工作区发来本地视频（MP4/MOV/MKV/WebM）或图片（JPG/PNG/WebP）并要求精准逆向提示词时，**直接由你（AGY）调用本机 Python 引擎 + 你自己的 `read_file` 看图能力完成**（无需依赖 DeepSeek Harness，零模型下载）。

---

## 标准 5 步闭环（3-Pass VQA 反幻觉 + 多模型专属编译）

### 第 1 步：运行本地多尺度物理与 ONNX 取证（纯 CPU，零下载）
用 `run_command` 执行：
```powershell
& "d:\末流\.venv\Scripts\python.exe" -X utf8 "d:\末流\dsh-video-reverse\python\cli.py" pipeline `
  --media-path "<用户给的绝对路径>" `
  --models-dir "d:\末流\data\cache\models" `
  --work-dir "d:\末流\data\cache\video_reverse" `
  --skip-local-vlm
```
记录输出中的关键字段：
- `physical.detail_sheet_path`（**2×2 四宫格高清放大图**：1.人物头肩五官发型 | 2.上装面料 | 3.下装鞋袜/手部 | 4.背景场景切片）
- `physical.contact_sheet_path`（全片分镜总览图）与 `physical.hero_frame_paths`（高清原帧）
- `physical.region_forensics`（头发 / 上装 / 下装 / 背景 四区实测颜色名 + HEX + 纹理/场景复杂度）
- `vqa_checklist`（5 条针对当前素材生成的 **Pass 2 视觉反问核对清单**）
- `lexicon_hints`（Wan 2.2 防漂移强锚定句、Hailuo 导演方括号指令、防慢动作词、微表面物理动态词）
- `github_prompt_references` & `runninghub_advice`

---

### 第 2 步：AGY 亲眼精读视觉取证图 + 执行 3-Pass VQA 反幻觉核验
用 **`read_file` 工具并行读取**：
1. `physical.detail_sheet_path`
2. `physical.contact_sheet_path`（视频必读）
3. `physical.hero_frame_paths[0]`

严格按 **Pass 1 → Pass 2** 思考（绝不一步瞎猜）：
- **Pass 1（原子事实锁定）**：分别写清「人物（脸型五官/妆容/发色发型碎发/表情）」「衣服（上装领口袖型面料配色 + 下装鞋袜 + 配饰，禁空泛词）」「场景（具体场所 + 前/中/后景实体 + 光向色温景深）」。看不清的标 `unclear`，绝不脑补。
- **Pass 2（逐条过 `vqa_checklist` 5 问自纠偏）**：对照 2×2 四宫格逐一核实面料材质、下装是否入镜、背景实体有无脑补、机位是否静止、是否为正常实拍倍速。
- **实拍反毒词**：若 `source_domain.domain_hint == "real_camera_footage"`，严禁出现 `8k / masterpiece / flawless skin / octane render / 无瑕瓷肌` 等塑料 AI 毒词。

---

### 第 3 步：出稿前必跑精准度自检门禁（`verify-prompt`）
```powershell
@'
{
  "physical": <粘贴第1步的 physical 对象>,
  "image_prompt_zh": "<中文首帧/生图提示词>",
  "image_prompt_en": "<英文首帧/生图提示词>",
  "video_prompt_zh": "<中文视频提示词>",
  "video_prompt_en": "<英文视频提示词>",
  "negative_prompt": "<负向提示词>"
}
'@ | & "d:\末流\.venv\Scripts\python.exe" -X utf8 "d:\末流\dsh-video-reverse\python\cli.py" verify-prompt
```
- 必须确保 `passed == true`、`tri_core_passed == true`、`precision_score >= 90`，并吸收 `community_advisories`（防静止机位漂移、防慢动作偏移、微材质物理动态）。

---

### 第 4 步：一键编译多模型专属高遵循格式（`compile-models`）
将通过自检的提示词送入 `compile-models`，生成适配 **Wan 2.2 / Hailuo（含 `[Static shot]` 等导演方括号）/ Kling / Flux & Qwen-Image** 的专属提示词：
```powershell
@'
{
  "physical": <粘贴第1步的 physical 对象>,
  "image_prompt_zh": "<通过自检的中文生图词>",
  "image_prompt_en": "<通过自检的英文生图词>",
  "video_prompt_zh": "<通过自检的中文视频词>",
  "video_prompt_en": "<通过自检的英文视频词>",
  "negative_prompt": "<负向提示词>"
}
'@ | & "d:\末流\.venv\Scripts\python.exe" -X utf8 "d:\末流\dsh-video-reverse\python\cli.py" compile-models
```

---

### 第 5 步：输出「可直接一键复制」的成品
将以下内容分别放入独立代码块方便用户直接复制：
1. **通用中/英首帧生图提示词 + 通用中/英视频提示词 + 负向提示词**
2. **多模型专属优化版**（Wan 2.2 / Hailuo / Kling / Flux）
3. **逐镜分镜表 + 三核自检得分 + RunningHub 复刻与省积分建议**
