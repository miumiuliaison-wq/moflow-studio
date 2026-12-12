# 末流资源管理器

面向 Windows 的本地图片和视频整理器。打开即进入资源管理器，可浏览原比例瀑布流、批量拖拽归类、导入文件夹、打开灯箱和撤销移动或回收。采集与 DSH 桥接使用现有后端接口。

- [资源管理器使用手册](docs/使用手册.md#末流资源管理器)
- [高质量主题采集使用手册](docs/高质量主题采集使用手册.md)
- [安装与开发](docs/安装与开发.md)

**本仓库提供完整业务源码，不含个人 API Key、Cookie、浏览器资料、数据库、素材或编译成品。** 需要自行准备开发环境、账号和模型服务。第三方网站适配可能随页面或接口变化失效。

## 旧版运营界面与后端功能存档

| 页面 | 作用 |
|---|---|
| 工作台 | 创建入口、运行项目、待处理事项、最近产物、活动记录及 ASCII 月海 |
| AI 助手 | DeepSeek/兼容模型聊天、附件、可见工具步骤、历史和制作笔记 |
| 创作中心 | 创建卡片、草稿、项目阶段、产物、灵感及自动化规则 |
| 发现 | 抖音作品/用户搜索、推荐、作者主页、评论、在线播放及下载 |
| 资料库 | 图片/视频分开筛选，抖音/ComfyUI/RunningHub来源分类，预览、目录索引与定位文件 |
| AI 应用 | 同步 RunningHub 收藏，在桌面内嵌官网打开、上传、调整参数与手动运行 |
| 下载 | 队列、暂停、恢复、取消、失败重试、校验与去重 |
| 收件箱 | 网页适配的会话/通知、回复草稿与受规则约束的账号动作 |
| 统计 | 实际下载活动热力图和记录，历史导入不伪造下载日期 |
| 插件 | 内置素材工具箱、笔记及可选 MCP stdio 扩展；不是 DSH/Cordis 原生插件运行时 |
| 设置 | 账号、模型、加密凭据、目录、空间额度、预算和 MCP |

没有直播录制功能，不依赖 Better Douyin 程序运行。索引原素材不移动文件。

## 旧版工作台操作存档

- 本机已有成品：双击“墨流 Studio”；关闭窗口进入托盘，彻底退出使用托盘 Exit。便携目录中的服务和 `_internal` 必须完整保留。
- 从本仓库部署：先按 [安装与开发](docs/安装与开发.md)启动，再按 [使用手册](docs/使用手册.md)设置目录、账号和模型。
- 只收集素材：配置目录并登录抖音即可使用，不要求配置 AI。
- 手动创作：下载参考 → 资料库选图 → AI 应用打开收藏 → 官网上传与运行。
- 自动创作：创作中心保存草稿，补齐参考、模型、RunningHub API、字段映射及独立预算后启动；缺配置或无法确定费用时暂停。

## 搜索与推荐

搜索优先使用本账号短期缓存，可手动重新搜索。推荐使用三个女性单人舞蹈查询分批召回，筛选近七天、至少千赞的标题匹配作品；按作品 ID 去重，每位已知作者最多两条，最多显示18条。

支持综合、最新、点赞排序。综合以点赞、新鲜度、时间归一化点赞进行排名融合，是墨流自定规则，不是抖音或 Pamba 的原始算法。**标题和作者资料不能证明成年、单人、平视或不挡脸，卡片显示画面待确认。** 视频分析抽五帧，也不等于逐帧检查。

## 模型与费用

文本/视觉分别配置，支持 Ollama、DeepSeek 官方适配和兼容接口。以服务商当前模型列表为准，不自动购买服务或下载模型。RunningHub 网页登录与 API Key 是两套凭据。

自动生产包含调研、参考分析、服装提示词、角色图、可选换衣、动作迁移、检查及 MP4 归档。用户配置预算并启动后才进入自动提交；各平台费用分单位记录，费用上限不明、回执丢失或结果不明时暂停核对，不盲目再次生成。

**源码与无付费提交测试已完成，真实收费生成闭环尚未完成，不能视为保证出片。** 网站与账号功能的实测边界见测试报告。

## 源码结构

```text
src/             React 19 + TypeScript 页面
src-tauri/       Tauri 2 / Rust 桌面、托盘、文件选择、WebView2
backend/         FastAPI、SQLite、浏览器、下载、聊天、工作流与预算
backend/vendor/  保留来源的第三方辅助源码
scripts/         构建、检查与现场验收
 tests/          后端回归测试
vendor/          第三方许可证及原始组件记录
docs/            使用与安装文档
```

后端默认 `http://127.0.0.1:7861`，开发前端 `http://127.0.0.1:5178`。网页模式没有桌面原生文件定位、内嵌网站和上传桥接能力。MCP 复用业务服务和权限规则，仅供本机使用。

运行目录由 `MOFLOW_DATA` 指定；原默认目录和构建脚本带有开发机 D 盘布局，换电脑应调整。密钥通过 Windows DPAPI 保存在本机，不随源码迁移。详见 [SECURITY.md](SECURITY.md)。

## 高质量主题采集

质量采集按「页面元数据 → 推流潜力排序 → 附件归档与 CPU 质检 → Explorer 和文案库」运行。入口在 `backend/universal_crawler.py`，平台元数据统一为 `CrawledPost`。采集器来自工作区的 `D:/pachong/pachong/omnicrawler`，托管在 `backend/omnicrawler`。`quality_queue.py` 管理 SQLite WAL 队列，`quality_archive.py` 管理流式下载和 SHA256 归档，`quality_vision.py` 汇合宿主的 MediaPipe、OpenCV 和本地语义质检。

在 PowerShell 中从项目根目录运行。请将示例种子替换成与主题相关、允许采集的公开列表页或帖子。

```powershell
uv sync --extra quality-crawl
uv run --extra quality-crawl python scripts/moflow_cli.py quality-crawl --theme "通勤 穿搭" --seed "https://example.org/" --run-id commute-01
```

可重复传入 `--seed`。传入 `--account-id` 可匹配绑定人设的 `style_tags`、`audience_tags` 和禁用词。默认权重、深度、配额与清晰度阈值在 [quality_crawl.json](backend/quality_crawl.json)。CLI 通过 `--config` 读取 JSON 覆盖项，服务通过 `MOFLOW_QUALITY_CONFIG` 加载同一格式。配置中的 `engine` 可选 `browser_channel`（Chrome、Edge 或 Chromium）、`curl_tls_fallback`、`ca_bundle`、`storage_state` 或 `profile_dir`。采用手动授权时同时配置与种子同源的 `auth_probe_url` 和登录后才可见的 `auth_probe_css`。手动登录后用原参数和 `--resume-blocked` 恢复，服务端对应 `resume_blocked: true`。任务遵守站点 robots 规则与 Retry-After。

`POST /api/v1/crawl/quality` 复用本地会话权限，最小请求体包含 `theme` 和 `seeds`，返回 `job_id` 与 `run_id`。已有作业轮询地址为 `GET /api/v1/atelier/jobs/{job_id}`，最终报告为 `GET /api/v1/crawl/quality/{run_id}`。本地报告保存在 `data/quality_crawl/runs/<run_id>/run_report.json`。回流端点 `POST /api/v1/crawl/quality/feedback` 接收账号、发布作品、对应采集参考、观测时间和实际发布指标。CLI 对应 `python -m backend.quality_cli feedback <payload.json>`。

平台分数是公开指标的估计。单次快照标为 `snapshot_per_hour`，观察到可比的历史计数后才标为 `observed_delta_per_hour`。附件要求媒体明确许可，或用户在确认授权后传入 `--confirm-reuse-rights`。默认 `hybrid` 模式在本机视觉模型在线时复核一帧，离线时使用纯 CPU 质检。`strict_vlm` 要求视觉模型确认，`fast_cpu` 直接使用 CPU 质检。报告记录 `semantic_mode_used`。配置和操作详见 [高质量主题采集使用手册](docs/高质量主题采集使用手册.md)。浏览器渲染仅用于页面元数据采集。分轨流媒体和没有公开直链的帖子可进入分数统计，附件阶段记录 `no_direct_media`。

## 文档与验证

2026-10-30 记录：99 项自动测试通过，真实抖音搜索、缓存与桌面交互已检查。历史通过不代表所有网站能力、收费生成或干净机器安装都已通过。

- [使用手册](docs/使用手册.md)
- [安装与开发](docs/安装与开发.md)
- [创作中心](创作中心改版说明.md)
- [搜索与推荐](搜索与推荐说明.md)
- [聊天与插件](聊天与插件说明.md)
- [自动生产与远程开发](自动生产与远程开发说明.md)
- [测试报告](测试报告.md) / [功能对齐](功能对齐.md)
- [来源与许可证](SOURCES.md)

第三方组件保留原许可证。本仓库未另行授予原创部分的开源许可证，不应推定可以任意再分发或商用；素材和服务权限需另行核对。
