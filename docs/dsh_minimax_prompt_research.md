# DSH 海螺提示词与本地逆向调研

2026-12-07 · 改造前审计

## 官方接口与写作决策

- **I2V** 从首帧的姿态、支撑点、视线和景别出发。正文将篇幅用在动作轨迹、停顿与回稳、微表情、衣料发丝滞后、机位和随动作变化的光影。只保留会影响动作的首帧约束。**T2V** 先建立人物、初始姿态、空间、光向和画幅，再写连续动作。02/2.3 原生接口通常选 6 秒或 10 秒，1080P 仅 6 秒。准确执行原句时可关闭自动改写。原生 prompt 上限 2000 字符。 [MiniMax I2V](https://platform.minimax.io/docs/api-reference/video-generation-i2v) · [MiniMax T2V](https://platform.minimax.io/docs/api-reference/video-generation-t2v)
- **方括号** 同括号逗号分隔表示同时执行，官方推荐最多 3 个。多个括号按出现顺序执行，写清先后和对应动作。15 个命令为 Truck left/right、Pan left/right、Push in/Pull out、Pedestal up/down、Tilt up/down、Zoom in/out、Shake、Tracking shot、Static shot。手持微晃可写自然语言，原生词为 `[Shake]`。官方示例中的 `[Push out]` 与命令表不一致，DSH 以表中 `[Pull out]` 为准。DSH 同拍排斥固定与移动、同轴反向。跟拍与横移等可以配合，但单段默认只给一个主运镜。 [MiniMax I2V 命令表](https://platform.minimax.io/docs/api-reference/video-generation-i2v)
- **动作预算** 6 秒优先 1 个完整主动作，用启动、峰值、收势三拍表达，眨眼、浅笑和惯性属于伴随细节。10 秒可以延长收势或衔接第二个兼容动作。第四个独立复杂动作触发 DSH 检查，阈值是保守写作规则。密集换向、双手遮脸和跳切会提高肢手错位、面部漂移及穿模风险，公开样例没有提供精确故障率或硬容量上限。 [OpenArt 40 条 Hailuo 02 测试](https://www.youtube.com/watch?v=bJHjezfDGQI) · [HiAPI 2.3 的三条带成片 I2V 试写](https://hiapi.ai/en/blog/hailuo-2-3-image-to-video-prompt-recipes) · [用户报告的 I2V 运镜偏离](https://www.reddit.com/r/HailuoAiOfficial/comments/1ipuv20)
- **保真措辞** 可直接写“唇自然轻合，嘴角抬起”“可见手指随手腕自然屈伸，原有指形稳定”“肩腰四肢比例保持，门框与地砖线连续”。英文如 “Her lips remain softly closed as the corners lift. The visible fingers flex with the wrist while retaining their shape. The doorframe and floor lines stay aligned.” 先写可见接触与力的来源。密闭室内也可以有风扇气流。明暗估计只能称画面偏冷或偏暖，普通视频不能反推出精确色温、真焦距、摇摄和横移的物理区分或生成来源。
- **多参考编辑** MiniMax H3 官方另有视频与图片参考及编辑入口，4–15 秒，引用素材与其职责由请求角色及自然语言说明。02/2.3 方括号属于旧版文生、图生接口，H3 编辑采用所选端点的引用方式。Qwen-Image-2.1 依数组顺序称 Image 1/2/3，可用图 1 五官与发型、图 2 面料版型、图 3 空间透视与主光。FLUX.2 多参考也可指定每图职责。人物吃同一主光，投影随光向离开受光面，脚面与地板有接触影。Qwen-Image-2.1 与 FLUX.2 的对应 API 不支持独立负向词字段。 [MiniMax H3](https://platform.minimax.io/docs/guides/video-generation) · [Qwen 图像编辑](https://www.alibabacloud.com/help/en/model-studio/qwen-image-edit-guide) · [FLUX.2](https://docs.bfl.ai/guides/prompting_guide_flux2)
- **社区取证** 引用和逐条核对成片优于从合集 README 提取散句。ai-boost 合集约 3.7k 星，ofoxai 的海螺案例主要针对 H3，用于写作参考。当前本地索引内多个模型混标，golden JSONL 尚未落盘。词库继续走按需搜索。 [ai-boost 案例库](https://github.com/ai-boost/awesome-image-video-prompts) · [ofoxai 带素材案例](https://github.com/ofoxai/awesome-ai-video-prompts)

## 改造前漏洞排查

| 位置 | 发现 |
| --- | --- |
| backend/prompt_library.py · compile | I2V 硬塞 park_walk、发型、人物和服饰，8 秒固定节拍超出默认 6 秒。动作含二选一手势，默认微风与室内预设可能冲突。framing 对 I2V 不生效。无 T2V 编译入口。Video Edit 输出多段自定义结构并无条件写闭嘴、手势舞及音乐。 |
| backend/prompt_library.py · lint_and_score / dsh_bridge_api.py / dsh-plugin/lib/tools.js | 景别用鞋、膝、pelvis 等一般词抢占单结果。只能对照目标值，内部互斥和时序无检查。槽位仅查出现，长度门槛诱导冗余。缺动作预算、首帧姿态、正负语义、同一服装属性和人物/环境主光检查。工具未传负向、时长与首帧姿态。 |
| dsh-plugin/lib/index.js / skills | 主管路径已有 render + mtime 缓存与一轮输出规则。addSection 兼容分支只渲染一次。读取不同路径失败时可能回退到别的路径的缓存，缓存键忽略条数。技能未内置海螺原生命令或判定依据。 |
| dsh-video-reverse/python/video_analyzer.py | 按锐度抽单对帧，样本可能越过剪切。单镜被均分为数个“镜”，截断后镜数随 max_shots 改变，尾帧边界少算。画幅未约分。背景光流会受边缘主体污染，低纹理误判静止，径向流不能唯一证明推轨，横纵流不能凭自身证明摇摄，剩余运动默认标为手持。只有锐帧，无动作起止帧。 |
| dsh-video-reverse/python/detail_forensics.py | 固定相对坐标的裁片可切错人物和衣物，背景暗角不等于光向，裁片色偏不等于光源 Kelvin，锐度比只能提示景深，实拍/AI 分类仅为模型推断。 |
| dsh-video-reverse/python/cli.py / ollama_vlm.py / lib | compact 只保留首镜、遗漏画幅和时间线，默认行为落在工具层，CLI 默认跑详版。VLM 探活串行累计超 0.6 秒，某些回退会选文本模型，另有 600 秒推理默认。图片侦察要求身份/五官而违背永久规则。同一次工具已有附件能力，可以传动作证据及原始裁片。 |
| dsh-video-reverse/python/model_compiler.py / prompt_verifier.py / cinematography_lexicon.py | 旧多模型编译打包并添加默认速度和静机位，可能覆盖素材原意。核验默认要求双语以及 I2V 重写首帧场景。词表缺光流不确定状态和官方组合规则。旧入口已用于显式多模型工作，保留调用兼容并给单模型单段入口。 |

验收按三条独立链路记录。受测规则的输入和纠偏结果由单测复查。插件用已安装模块和 Playwright 自带 Node 校验注入与 Schema。画幅、镜数、动作、局部裁片与耗时用本地实际素材核对。取证中的置信度、未入镜、未知来源应保留给写作者，避免将推断写成素材事实。

## 改造后实测

- **时序与取证** 连续镜头只计一镜，镜内起中止三个采样取证独立于镜数。抽样定位可疑切点后逐帧确认硬切，过渡和快速画面变化仍以接触图核对。运镜置信度代表流场支持度。灯光方向、色偏和景深是图像线索。置信度不足时不强加方括号命令。
- **桌面接口** 实机 Cordis 0.2.1-rc.2 的系统提示服务使用动态 `section({ text })`。新版也保留 `register({ render })`。Playwright 自带 Node 24.21.0 从桌面安装目录实例化真实的 Cordis、SystemPrompt 和 ToolRuntime，测得 2 段注入、修改临时记忆后下一次组装立即读取、32 个工具参数根对象封闭。两处 Atelier 文件及 6 份技能以 SHA-256 校对，逆向两处 Junction 指向源码目录。
- **自动化** 项目与逆向 Python 测试共 231 项通过，1 项因本机缺少 `crawl4ai` 跳过。逆向 Node 测试另有 3 项通过。
- **服务** `127.0.0.1:7861/api/v1/health` 返回 HTTP 200 和 `ready`。执行环境拒绝终止旧进程，7861 仍在旧进程上。新版 lint 通过隔离启动的仓库应用实际走 HTTP 校验，返回 `[Handheld]` 向 `[Shake]` 的纠偏结果。

| 本地素材 | 测量与画面核对 | 插件调用耗时 | 返回 JSON | 两张 JPEG |
| --- | --- | ---: | ---: | ---: |
| `05_rural_house_dance_BV1xk4y1e7JL.mp4` | 492×960，41:80，25 fps，视频轨 7.00 秒，1 镜，七分景。0、3.48、6.96 秒分别为起势、双前臂抬起、画面右侧前臂保留。3 对背景流场支持固定机位，支持度 0.99。域分类 0.4081，归入不确定过渡类。 | 10.30 秒 | 1,489 B | 341,960 B |
| `13_taobao_…两件套_full.jpg` | 600×600，1:1。驼棕针织上装与短裙，拉链和罗纹领袖，深色卷发与毛绒耳罩，玻璃外有湿路面。可按首帧生成 I2V 草稿。 | 7.92 秒 | 709 B | 381,826 B |

耗时含 Python 冷启动、物理取证和插件读取附件。两次本机视觉端口离线探测为 0.421 秒与 0.500 秒，返回图像交给上游视觉上下文。海螺示例根据实际三帧与局部裁片撰写，并以 6 秒目标通过单段校验。没有提交付费生成，未观测海螺实拍还原率。
