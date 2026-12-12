# 末流 Studio（Moflow / Atelier Bleu）系统架构文档

本文档归档了 **末流 Studio** 项目的完整代码分层、模块职责与核心数据流，涵盖桌面端资源管理器、FastAPI 本地服务、多平台主题采集与质检引擎、RunningHub 云端工作流编排以及 DSH（DeepSeek Harness）原生提示词/逆向插件体系。

---

## 1. 总体架构图

```mermaid
flowchart LR
    subgraph Desktop["桌面客户端 (Tauri 2 + React 19)"]
        UI["末流资源管理器\n瀑布流 / 拖拽归类 / 灯箱 / 撤销栈"]
        Tauri["Rust Shell (src-tauri)\n托盘 / 目录选择 / WebView2"]
        UI <--> Tauri
    end

    subgraph DSH["DSH 原生插件生态"]
        P1["dsh-atelier-bleu\n提示词工程 / 持久记忆注入 / 桥接工具"]
        P2["dsh-video-reverse\n视频抽帧 / 本地 VLM 逆向 / MiniMax 编译"]
    end

    subgraph Backend["本地服务后端 (FastAPI · 127.0.0.1:7861)"]
        API["REST & MCP API 网关\napp.py / explorer_api.py / atelier_api.py"]
        EXP["资源索引与事务引擎\nexplorer_service.py / SQLite WAL"]
        CRAWL["多平台主题采集与质检\nquality_pipeline.py / quality_vision.py / framing_classifier.py"]
        WORK["云端工作流与质检门控\nworkflow_runner.py / ai_realism_gate.py / prompt_library.py"]
        MEM["用户偏好记忆与提示词库\nuser_memory.py / prompt_library.py"]
        API --> EXP
        API --> CRAWL
        API --> WORK
        API --> MEM
    end

    subgraph External["外部平台与本地运行时"]
        RH["RunningHub OpenAPI\n(Minimax H3 / Qwen / Wan2.2)"]
        VLM["本地 VLM / Ollama (可选)"]
        WEB["电商与内容站点适配\n(HTTPX + Crawl4AI / Playwright)"]
    end

    UI <-->|HTTP JSON| API
    P1 <-->|HTTP / JSON| API
    P2 <-->|Python CLI| VLM
    WORK --> RH
    CRAWL --> WEB
```

---

## 2. 仓库目录结构

| 目录 / 文件 | 职责说明 |
|---|---|
| `src/` | React 19 + TypeScript 前端：以轻量化的「末流资源管理器」为主入口（原比例瀑布流、批量拖拽归类、外部目录导入、灯箱预览与撤销栈），同时保留工作台/创作中心代码 |
| `src-tauri/` | Tauri 2 / Rust 桌面外壳：系统托盘、原生目录选择器、权限清单与 WebView2 封装 |
| `backend/` | Python FastAPI 后端服务（默认监听 `127.0.0.1:7861`），包含资源管理、主题采集、视觉质检、提示词工程、持久记忆、RunningHub 工作流调度与 MCP 桥接 |
| `dsh-plugin/` | DSH 原生插件 `dsh-atelier-bleu`：每轮动态注入用户核心记忆（`mtimeMs` 缓存）、单块可复制提示词输出、三模式提示词路由与本地工具桥接 |
| `dsh-video-reverse/` | DSH 视频逆向插件 `dsh-video-reverse`：视频抽帧、关键帧拼接、本地 VLM 快速探测与 MiniMax 精准逆向提示词编译 |
| `docs/` | 使用手册、安装与开发指南、高质量主题采集手册、MiniMax 提示词逻辑研究报告及本架构文档 |
| `scripts/` | 打包、冒烟测试、接口验收与插件安装脚本 |
| `tests/` | `pytest` 后端与插件回归测试套件（覆盖资源管理器、采集管道、景别分类、DSH 记忆与提示词门控等） |

---

## 3. 核心子系统详解

### 3.1 本地资源管理器（`backend/explorer_*.py` + `src/`）
- **零移动索引**：基于 SQLite WAL（`explorer_index.sqlite`）增量扫描并建立媒体元数据与缩略图缓存，不破坏原始目录结构。
- **高密度交互**：支持原比例瀑布流、多选批量拖拽归类、回收站/移动撤销栈与灯箱快速预览。

### 3.2 高质量主题采集与视觉质检（`backend/quality_*.py`、`framing_classifier.py`）
- **混合采集引擎**：静态页面与公开接口优先走 `HTTPX`，动态渲染与登录态页面自动降级至 `Crawl4AI` / 持久化浏览器上下文，支持 SQLite 断点续跑队列（`quality_queue.py`）。
- **CPU 视觉与构图质检**：集成人脸清晰度/遮挡检测、分辨率与锐度评分、景别分类（`full_body` / `three_quarter` / `close_up`）及感知哈希去重。

### 3.3 云端工作流编排与写实门控（`backend/workflow_runner.py`、`ai_realism_gate.py`、`prompt_library.py`）
- **RunningHub OpenAPI 适配**：支持多媒体上传、节点参数装配（图像槽位、静音音轨覆盖、时长/画幅/LoRA 强度控制）、异步轮询、结果下载与账户积分核对。
- **提示词库与门控**：内置结构化提示词模板与逻辑/真实感门控，防止景别漂移、穿模与逻辑冲突。

### 3.4 DSH 原生插件与持久记忆（`dsh-plugin/`、`dsh-video-reverse/`、`backend/user_memory.py`）
- **动态记忆热加载**：`dsh-atelier-bleu` 通过文件 `mtimeMs` 缓存机制，每轮对话自动将高优先级用户硬约束注入系统提示词，避免长对话压缩遗忘。
- **精准视频逆向**：`dsh-video-reverse` 采用紧凑 JSON 负载（默认 `compact=true`）与快速 VLM 探测，将参考视频拆解为分秒动作、表情、运镜与布料物理描述。

---

## 4. 数据与隐私边界

仓库通过 `.gitignore` 严格隔离所有运行期与私密数据，**仅提交源码、配置模板、文档与测试**：
- 绝不包含：`.env`、`secrets.json`、浏览器 Cookies / Storage State、本地 SQLite 数据库、媒体素材目录（`data/`）及归档压缩包（`*.zip`）。
