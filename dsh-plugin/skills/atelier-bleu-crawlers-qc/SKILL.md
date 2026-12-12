---
name: atelier-bleu-crawlers-qc
description: Atelier Bleu 全平台“指哪爬哪”爬虫与纯 CPU 景别分类质检指南（v2.0）。涵盖淘宝/拼多多/京东/1688 模特图、小红书、BOOTH、X、B站、抖音、快手与任意网页抓取，MediaPipe 全身/7分/半身程序化分类，以及 4 层真实度质检。找素材、爬取或分类时加载。
---

# Atelier Bleu · 全平台爬虫与纯 CPU 景别分类手册（v2.0）

本机为 AMD 1GB 核显，所有视觉分类、去重与质检均跑 **100% 纯 CPU**，零云端积分消耗。

## 1. 全平台“指哪爬哪”首选：`atelier_crawl_anywhere`
- **支持平台**：淘宝/天猫 (`taobao`)、拼多多 (`pdd`)、京东 (`jd`)、1688 (`1688`)、小红书 (`xhs`)、BOOTH (`booth`)、X/Twitter (`x`)、B站 (`bilibili`)、抖音/快手、Pixiv/Danbooru/Instagram/Pinterest（via `gallery-dl` + `yt-dlp`）及任意未知 URL（Playwright 媒体嗅探兜底）。
- **电商模特图示例**（自动还原 CDN 高清原图 + `model_only=true` 滤掉平铺/尺码表/促销图）：
  ```json
  { "prompt": "去拼多多和淘宝爬 20 张辣妹连衣裙全身和7分模特图", "model_only": true, "framing": ["full_body", "three_quarter"] }
  ```
- **账号登录处理（绝不绕过验证码）**：
  - 先调 `atelier_crawl_anywhere(action="login_status")` 查看各平台会话状态；
  - 若任务返回 `login_required` 或未登录，立即调 `atelier_crawl_anywhere(action="login", login_platform="taobao|pdd|jd|1688|xhs")`，弹出本机浏览器让用户扫码登录一次，会话持久化至 `data/profiles/<platform>`。
- **任意链接直抓**：`atelier_crawl_anywhere(urls=["https://booth.pm/en/items/..."], framing=["full_body", "three_quarter"])`。

## 2. 程序化视觉景别分类（零人工看图）：`atelier_classify_framing`
- **三档核心标准（MediaPipe 33 点骨骼）**：
  - `full_body`（**全身**）：头顶至脚踝/脚底完整在画内；
  - `three_quarter`（**7分**）：盆骨以下至**小腿上半部分**（膝盖在画内、脚踝出画，含 `calf_upper` / `below_knee` / `thigh_up`）；
  - `half_body`（**半身**）：**盆骨以上**（不含膝盖，含 `pelvis_up` / `waist_up`）。
- **动作迁移前强制防错配**：
  - 调 `atelier_classify_framing(portrait_path=..., dance_path=...)`，仅当 `compatible: true` 时才提交动作迁移！

## 3. 本地资源管理器检索：`atelier_explorer_query`
- 优先用 `atelier_explorer_query(category="scenes", framing="no_person")` 找空镜，用 `atelier_explorer_query(category="dances", framing="three_quarter")` 找 7 分舞蹈，用 `atelier_explorer_query(source="generated")` 查全部已生成成品视频。

## 4. 专项补充爬虫与 4 层真实度质检
- **B 站纯舞蹈补货**：`atelier_crawl_dances(queries=[...], target=12, folder="spicy_fresh_b5")`（自动跳过本地全部已有 BV）。
- **二次元白底立绘**：`atelier_crawl_anime(character="千夏", mode="design", target=6, full_body=true)`。
- **4 层纯 CPU 真实度质检**：`atelier_realism_audit(asset_id=..., anchor_id=...)`（YuNet+SFace 锁脸 + INT8 ONNX AI 率 + 塑料肤质 + 帧闪烁）。
