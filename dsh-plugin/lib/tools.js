/**
 * Atelier Bleu native DSH Agent Toolset (25 tools).
 * Reuses Atelier Bleu's Python services and local prompt library via lib/bridge.js.
 */
import crypto from 'node:crypto'
import { createRequire } from 'node:module'
import { existsSync, realpathSync } from 'node:fs'
import { homedir } from 'node:os'
import { dirname, join } from 'node:path'
import { getBridge } from './bridge.js'

export const name = 'dsh-atelier-bleu-tools'
export const inject = ['tools']

function addCandidate(list, pkg) {
  if (!pkg) return
  const norm = String(pkg).replace(/\\/g, '/')
  if (!list.includes(norm)) list.push(norm)
}

function considerBin(list, bin) {
  if (!bin) return
  let text = String(bin).replace(/\\/g, '/')
  try { text = realpathSync(bin).replace(/\\/g, '/') } catch { /* ignore */ }
  const needle = '/node_modules/@deepseek-ai/dsh/'
  const at = text.lastIndexOf(needle)
  if (at >= 0) addCandidate(list, text.slice(0, at + needle.length - 1) + '/package.json')
  const nm = text.lastIndexOf('/node_modules/')
  if (nm >= 0) addCandidate(list, join(text.slice(0, nm), 'node_modules', '@deepseek-ai', 'dsh', 'package.json'))
}

export function loadDefineTool() {
  const candidates = []
  try {
    const mod = createRequire(import.meta.url)('@deepseek-ai/dsh-tools')
    const fn = mod && (mod.defineTool || (mod.default && mod.default.defineTool))
    if (typeof fn === 'function') return fn
  } catch { /* search host */ }
  try { considerBin(candidates, process.argv[1]) } catch { /* ignore */ }
  try { considerBin(candidates, process.execPath) } catch { /* ignore */ }
  const homes = [process.env.DSH_HOME, join(homedir(), '.dsh')].filter(Boolean)
  for (const home of homes) {
    for (const profile of ['desktop', 'web', 'default']) {
      addCandidate(candidates, join(home, 'profiles', profile, 'package.json'))
      addCandidate(candidates, join(home, 'profiles', profile, 'node_modules', '@deepseek-ai', 'dsh', 'package.json'))
    }
  }
  const exeDir = process.execPath ? dirname(process.execPath) : ''
  const roots = [process.resourcesPath || '', exeDir ? join(exeDir, 'resources') : '', exeDir, 'D:\\app\\deepseek\\resources'].filter(Boolean)
  for (const root of roots) {
    addCandidate(candidates, join(root, 'app', 'dsh', 'node_modules', '@deepseek-ai', 'dsh', 'package.json'))
    addCandidate(candidates, join(root, 'app', 'node_modules', '@deepseek-ai', 'dsh', 'package.json'))
    addCandidate(candidates, join(root, 'app.asar.unpacked', 'dsh', 'node_modules', '@deepseek-ai', 'dsh', 'package.json'))
  }
  for (const pkg of candidates) {
    try {
      if (!pkg || !existsSync(pkg)) continue
      const mod = createRequire(pkg)('@deepseek-ai/dsh-tools')
      const fn = mod && (mod.defineTool || (mod.default && mod.default.defineTool))
      if (typeof fn === 'function') return fn
    } catch { /* next */ }
  }
  throw new Error('dsh-atelier-bleu/tools: cannot resolve @deepseek-ai/dsh-tools from host')
}

/** DSH 0.2.1 requires explicit additionalProperties on every object schema. */
export function sealObjectSchemas(node) {
  if (!node || typeof node !== 'object') return node
  if (Array.isArray(node)) {
    for (const item of node) sealObjectSchemas(item)
    return node
  }
  if (node.type === 'object' && node.additionalProperties === undefined) {
    node.additionalProperties = node.properties ? false : true
  }
  if (node.properties) {
    for (const key of Object.keys(node.properties)) sealObjectSchemas(node.properties[key])
  }
  if (node.items) sealObjectSchemas(node.items)
  return node
}

function asText(value) {
  return [{ type: 'text', text: typeof value === 'string' ? value : JSON.stringify(value, null, 2) }]
}

export function buildToolSpecs(bridge) {
  const wrap = (fn) => async (args) => {
    try {
      const result = await fn(args || {})
      return JSON.stringify({ ok: true, data: result }, null, 2)
    } catch (err) {
      return JSON.stringify({ ok: false, error: err && err.message ? err.message : String(err) }, null, 2)
    }
  }

  return [
    // ── 1. Memory & Anti-Duplication ───────────────────────────────────────
    {
      name: 'atelier_user_memory',
      description: '用户长期偏好与禁忌记忆库（核心规则已自动置顶注入每轮系统提示词，日常无需重复调 recall）。当用户新强调一条长期规矩或纠正错误时调 action="remember" 写入，下一轮自动生效；推翻旧规矩时调 action="forget" 清理。',
      parameters: {
        action: { type: 'string', description: 'recall（默认，读取全部核心长期规则） | remember（选择性写入/强化） | forget（删除过时规则）' },
        category: { type: 'string', description: 'prompt_rule | workflow_rule | style | taboo | asset_pref' },
        rule: { type: 'string', description: 'action=remember 时必填：精炼、可长期复用的规则正文（禁止写入一次性链接或闲聊）' },
        evidence: { type: 'string', description: '触发该规则的原因或用户原话摘要' },
        importance: { type: 'number', description: '重要度 3-5（<3 会被自动过滤不入库），默认 4' },
        memory_id: { type: 'string', description: 'action=forget 时按 ID 删除' },
        keyword: { type: 'string', description: 'action=forget 时按关键词删除' },
      },
      execute: wrap((a) => {
        const act = a.action || 'recall'
        if (act === 'remember') {
          return bridge.api('/atelier/user-memory/remember', {
            method: 'POST',
            body: {
              rule: a.rule || '',
              category: a.category || 'prompt_rule',
              evidence: a.evidence || '',
              importance: a.importance ?? 4,
            },
          })
        }
        if (act === 'forget') {
          return bridge.api('/atelier/user-memory/forget', {
            method: 'POST',
            body: { memory_id: a.memory_id || '', keyword: a.keyword || '' },
          })
        }
        return bridge.api('/atelier/user-memory', { query: { category: a.category || '' } })
      }),
    },
    {
      name: 'atelier_memory_summary',
      description: '查看多账号去重记忆库总览（各账号已产出数量、已用舞蹈BV数、可用新舞蹈数、总积分消耗与最近记录）。',
      parameters: { limit: { type: 'number', description: '返回最近记录条数，默认 15' } },
      execute: wrap((a) => bridge.api('/atelier/memory/summary', { query: { limit: a.limit ?? 15 } })),
    },
    {
      name: 'atelier_memory_check_dedup',
      description: '【生成前必调】检查某个舞蹈BV/视频、提示词或穿搭场景是否已在同账号生成过，避免重复生成。',
      parameters: {
        account_id: { type: 'string', description: 'account1_college | account2_dance | account3_anime' },
        ref_video: { type: 'string', description: '参考舞蹈路径或含BV号的文件名' },
        outfit_tag: { type: 'string', description: '穿搭标签' },
        scene_tag: { type: 'string', description: '场景标签' },
        character_id: { type: 'string', description: '角色ID（如 chinatsu / nangong_yu / aria）' },
        prompt: { type: 'string', description: '生图或视频提示词全文' },
        cooldown_window: { type: 'number', description: '近 N 条冷却窗口，默认 5' },
      },
      execute: wrap((a) => bridge.api('/atelier/memory/check-dedup', { method: 'POST', body: a })),
    },
    {
      name: 'atelier_memory_unused_dances',
      description: '列出本地舞蹈库中指定账号尚未用过的新舞蹈 MP4（自动按 BV 号去重）。',
      parameters: {
        account_id: { type: 'string', description: 'account1_college | account2_dance | account3_anime，留空查全局' },
        folder: { type: 'string', description: '按子目录名筛选，如 spicy_fresh_b4 / college_passed' },
        limit: { type: 'number', description: '返回数量上限，默认 20' },
      },
      execute: wrap((a) => bridge.api('/atelier/memory/unused-dances', { query: a })),
    },
    {
      name: 'atelier_memory_record',
      description: '向记忆库登记一条新生成/已发布记录，或按 target_id（记录id或视频路径）补充流量反馈笔记。',
      parameters: {
        target_id: { type: 'string', description: '更新已有记录时传记录 id 或 output_path' },
        account_id: { type: 'string' },
        route: { type: 'string', description: 'dance | daily_i2v | photo_set' },
        topic: { type: 'string' },
        outfit_tag: { type: 'string' },
        scene_tag: { type: 'string' },
        character_id: { type: 'string' },
        reference_video: { type: 'string' },
        prompt: { type: 'string' },
        output_path: { type: 'string' },
        charged_points: { type: 'number' },
        traffic_notes: { type: 'string', description: '播放量/限流/爆款复盘备注' },
        published_platform: { type: 'string', description: 'douyin | kuaishou | xiaohongshu' },
      },
      execute: wrap((a) => bridge.api('/atelier/memory/record', { method: 'POST', body: a })),
    },

    // ── 2. Prompts & Realism QC ────────────────────────────────────────────
    {
      name: 'atelier_prompt_search',
      description: '新写视频词前按模型和动作检索一次，参考命中里的秒段、动词、运镜表达。素材逆向由 vrev_reverse_pipeline 在取证时检索。也可搜索本地认可范本、精选范例与开源库。',
      parameters: {
        query: { type: 'string', description: '用空格分开关键词，如「穿搭 衣摆 手势」或「走路 跟拍」' },
        model: { type: 'string', description: 'hailuo_i2v | hailuo_t2v | hailuo_video_edit | flux_kontext | qwen_image_edit | 留空全部' },
        limit: { type: 'number', description: '视频写词通常取 1–2 条' },
      },
      execute: wrap((a) => a.model?.startsWith('hailuo_')
        ? bridge.searchVideoPrompts(a)
        : bridge.api('/prompts/search', { query: a })),
    },
    {
      name: 'atelier_prompt_compile',
      description: '【仅从零生成标准 RunningHub 单段模板时按需调用】⚠️ 若用户已提供参考版式、模板或现有提示词要求修改/仿写，严禁调用本工具覆盖用户版式！直接按用户版式在回复中保真改写为单个 text 代码块即可。',
      parameters: {
        model: { type: 'string', description: 'qwen21_headswap_scene | qwen21_empty_bg | scail2_v3 | wan22_animate | hailuo_i2v | hailuo_t2v | hailuo_video_edit | flux_kontext | qwen_image_edit' },
        scene: { type: 'string', description: '如 park_walk | dorm_selfie | classroom | campus_street' },
        hairstyle: { type: 'string', description: '如 ponytail | low_twin_braids | high_bun | claw_clip | half_up_bow | twin_tails' },
        outfit_desc: { type: 'string', description: '由本地逆向模型提取的具体面料、版型、领口袖型、颜色与配饰细节（严禁空泛词）' },
        face_detail: { type: 'string', description: '多图融图时：从 Image 1 逆向提取的脸型、眉眼、发型、刘海碎发与自然肤质细节' },
        scene_detail: { type: 'string', description: '多图融图时：从 Image 3 逆向提取的墙面、门窗、地面、家具、纵深透视等真实环境实体' },
        lighting_detail: { type: 'string', description: '多图融图时：从 Image 3 逆向提取的主光方向、冷暖色温、边缘环境反光与接触投影细节' },
        framing: { type: 'string', description: '目标景别锁定：full_body（全身） | three_quarter（7分小腿上半部分） | half_body（半身盆骨以上）' },
        action_beats: { type: 'string', description: '按连续秒段写六维变化，每段至多两秒，动作、克制表情、场景光影、镜头、人物方位与衣料变化随时间展开' },
        silent: { type: 'boolean', description: '是否静音动作提示，默认 true' },
        extra_notes: { type: 'string' },
        duration_sec: { type: 'number', description: '目标成片时长（秒），海螺 02/2.3 默认 6' },
        first_frame_pose: { type: 'string', description: '图生视频首帧实测姿态，例如 seated 或 standing' },
        allow_exaggerated_expression: { type: 'boolean', description: '仅在用户明确要求大笑等夸张表情时传 true' },
        negative_prompt: { type: 'string', description: '额外否定约束，编译时合写到同一段末尾' },
      },
      execute: wrap((a) => bridge.runPromptTool('compile', a)),
    },
    {
      name: 'atelier_prompt_learn',
      description: '【提示词库自学习沉淀】当用户对某张生成图或提示词表示满意认可时调用，将其沉淀进本地 golden_examples.jsonl 黄金范本库，后续 atelier_prompt_search 将自动置顶召回学习。',
      parameters: {
        title: { type: 'string', required: true, description: '范本简短标题（如：真实木门框七分换头融合）' },
        prompt: { type: 'string', required: true, description: '经用户认可的高质量完整提示词' },
        model: { type: 'string', description: 'qwen21_headswap_scene | qwen21_empty_bg | scail2_v3 | wan22_animate 等' },
        framing: { type: 'string', description: 'full_body | three_quarter | half_body' },
        tags: { type: 'array', items: { type: 'string' }, description: '关键词标签' },
        notes: { type: 'string', description: '为何效果好的复盘要点' },
      },
      execute: wrap((a) => bridge.api('/atelier/prompt/learn', { method: 'POST', body: a })),
    },
    {
      name: 'atelier_prompt_lint',
      description: '【质检】检查视频连续秒段、六维细节密度、克制表情、同段否定约束，以及运镜、首帧、动作容量和正负冲突。',
      parameters: {
        prompt: { type: 'string', required: true, description: '待质检的完整提示词文本' },
        model: { type: 'string', description: '目标模型：qwen21_headswap_scene | qwen21_empty_bg | scail2_v3 | wan22_animate | hailuo_i2v 等' },
        target_framing: { type: 'string', description: '目标景别基准（由 atelier_classify_framing 测出）：full_body | three_quarter | half_body' },
        num_images: { type: 'number', description: '输入参考图张数（三图换头融图传 3），默认 1' },
        duration_sec: { type: 'number', description: '目标成片时长（秒），海螺 02/2.3 默认 6' },
        first_frame_pose: { type: 'string', description: '图生视频首帧实测姿态，例如 seated 或 standing' },
        allow_exaggerated_expression: { type: 'boolean', description: '仅在用户明确要求大笑等夸张表情时传 true' },
        negative_prompt: { type: 'string', description: '兼容独立输入，成稿仍应将否定约束写入同段' },
      },
      execute: wrap((a) => bridge.runPromptTool('lint', a)),
    },
    {
      name: 'atelier_realism_audit',
      description: '对已入库资产执行纯 CPU 4 层真实度与人脸一致性检测（AI率、余弦锁脸、塑料肤质、帧闪烁）。',
      parameters: {
        asset_id: { type: 'string', required: true, description: 'SQLite assets 表中的 asset_id' },
        anchor_id: { type: 'string', description: '锚点人脸 asset_id（可选）' },
      },
      execute: wrap((a) => bridge.api('/realism/audit/asset', { method: 'POST', body: a })),
    },
    {
      name: 'atelier_classify_framing',
      description: '【0积分纯CPU，选图配舞/判景别必调】用 MediaPipe 33 点骨骼精确判定图片或视频景别（full_body 全身 / three_quarter 7分小腿上半部分 / half_body 半身盆骨以上），或同时传 portrait_path + dance_path 检查动作迁移景别是否兼容防穿帮。',
      parameters: {
        media_path: { type: 'string', description: '单张图片或单个视频的本地绝对路径（单文件检测时填写）' },
        portrait_path: { type: 'string', description: '人物底图绝对路径（景别兼容校验时与 dance_path 同填）' },
        dance_path: { type: 'string', description: '驱动舞蹈视频绝对路径（景别兼容校验时与 portrait_path 同填）' },
        sample_frames: { type: 'number', description: '视频均匀抽检帧数，默认 5' },
        allow_adjacent: { type: 'boolean', description: '是否允许相邻景别兼容，默认 false（推荐严格匹配）' },
      },
      execute: wrap((a) => bridge.api('/atelier/framing/classify', { method: 'POST', body: a })),
    },

    // ── 3. Unified Explorer & Multi-Platform Crawlers ──────────────────────
    {
      name: 'atelier_explorer_query',
      description: '【找本地素材首选】查询末流资源管理器 SQLite 索引（全部爬取素材 + 全部 AI 合成成品），支持按来源/分类/景别（全身·7分·半身）/媒体类型/关键词精准检索并返回本地路径与元数据。',
      parameters: {
        action: { type: 'string', description: 'items（检索列表，默认） | tree（目录与景别计数总览） | rescan（增量扫盘）' },
        source: { type: 'string', description: 'crawled（爬取素材） | generated（AI合成成品） | 留空全部' },
        category: { type: 'string', description: 'dances | scenes | showcases | creators | crawled | characters | outfits | outputs_video | outputs_image' },
        framing: { type: 'string', description: 'full_body | three_quarter | half_body | close_up | no_person | unclassified' },
        media_type: { type: 'string', description: 'image | video | 留空全部' },
        q: { type: 'string', description: '文件名/标签/批次关键词' },
        page_size: { type: 'number', description: '返回条数，默认 20' },
      },
      execute: wrap((a) => {
        const act = a.action || 'items'
        if (act === 'tree') return bridge.api('/explorer/tree')
        if (act === 'rescan') return bridge.api('/explorer/rescan', { method: 'POST', body: {} })
        return bridge.api('/explorer/items', {
          query: {
            source: a.source || '',
            category: a.category || '',
            framing: a.framing || '',
            media_type: a.media_type || '',
            q: a.q || '',
            page_size: a.page_size ?? 20,
          },
        })
      }),
    },
    {
      name: 'atelier_crawl_anywhere',
      description: '【全平台通用爬虫首选】支持自然语言提示词或任意链接指哪爬哪，覆盖淘宝/天猫、拼多多、京东、1688、小红书、BOOTH、X、B站、抖音、快手及任意网页；自动去重并可按全身/7分/半身景别边爬边滤；遇账号登录墙可调 action="login" 弹出本机扫码登录。',
      parameters: {
        action: { type: 'string', description: 'crawl（默认启动爬取） | parse（仅解析提示词） | login（弹出扫码登录窗） | login_status（查会话状态） | jobs（查后台任务）' },
        prompt: { type: 'string', description: '自然语言需求（如“去拼多多和淘宝爬20张辣妹连衣裙全身和7分模特图”）' },
        urls: { type: 'array', items: { type: 'string' }, description: '直接爬取的 URL 列表（混放不同平台均可）' },
        platforms: { type: 'array', items: { type: 'string' }, description: 'taobao | pdd | jd | 1688 | xhs | booth | x | bilibili' },
        query: { type: 'string', description: '搜索关键词' },
        media: { type: 'string', description: 'all | image | video，默认 all' },
        framing: { type: 'array', items: { type: 'string' }, description: '边爬边滤目标景别：["full_body", "three_quarter", "half_body"]' },
        model_only: { type: 'boolean', description: '电商/穿搭爬图时仅保留真实人物模特图（自动滤掉平铺/尺码表），默认 false' },
        limit: { type: 'number', description: '目标数量，默认 15' },
        login_platform: { type: 'string', description: 'action=login 时指定平台：taobao | pdd | jd | 1688 | xhs' },
      },
      execute: wrap((a) => {
        const act = a.action || 'crawl'
        if (act === 'login_status') return bridge.api('/explorer/login/status')
        if (act === 'jobs') return bridge.api('/explorer/jobs')
        if (act === 'login') {
          if (!a.login_platform) throw new Error('action=login 时必须指定 login_platform（taobao|pdd|jd|1688|xhs）')
          return bridge.api(`/explorer/login/${a.login_platform}`, { method: 'POST', body: {} })
        }
        if (act === 'parse') return bridge.api('/explorer/crawl/parse-prompt', { method: 'POST', body: { prompt: a.prompt || '' } })
        return bridge.api('/explorer/crawl/start', {
          method: 'POST',
          body: {
            prompt: a.prompt || '',
            urls: Array.isArray(a.urls) ? a.urls : [],
            platforms: Array.isArray(a.platforms) ? a.platforms : [],
            query: a.query || '',
            media: a.media || 'all',
            limit: a.limit ?? 15,
            framing: Array.isArray(a.framing) ? a.framing : [],
            model_only: Boolean(a.model_only),
            classify: true,
          },
        })
      }),
    },
    {
      name: 'atelier_crawl_dances',
      description: '【专项舞蹈补充】异步爬取 B 站全新单人竖屏舞蹈视频并自动纯 CPU 质检去重（自动避开本地全部已下载 BV）。',
      parameters: {
        queries: { type: 'array', required: true, items: { type: 'string' }, description: '搜索关键词列表' },
        target: { type: 'number', description: '目标通过条数，默认 10' },
        tag: { type: 'string', description: '标签，默认 dsh_dance' },
        folder: { type: 'string', description: '保存子目录名，如 spicy_fresh_b5' },
      },
      execute: wrap((a) => bridge.api('/atelier/crawl/dances', { method: 'POST', body: a })),
    },
    {
      name: 'atelier_crawl_outfits',
      description: '按提示词异步采集国内外女性全身穿搭图并执行纯 CPU 骨骼审核与无头裁切入库。',
      parameters: {
        prompt: { type: 'string', required: true, description: '穿搭描述，如 学院风针织开衫 百褶裙' },
        region: { type: 'string', description: 'all | domestic | intl' },
        count: { type: 'number', description: '目标张数，默认 8' },
        exclude_words: { type: 'array', items: { type: 'string' } },
      },
      execute: wrap((a) => bridge.api('/crawl/images', { method: 'POST', body: a })),
    },
    {
      name: 'atelier_crawl_anime',
      description: '异步爬取高质量二次元角色设计图（design 模式白底正面全身，或 fanart 模式高画质全身图）。',
      parameters: {
        character: { type: 'string', required: true, description: '中文/英文角色名，如 千夏 / 南宫羽 / 爱芮 / 雷电将军' },
        mode: { type: 'string', description: 'design（推荐白底设计图）| fanart' },
        target: { type: 'number', description: '目标张数，默认 6' },
        full_body: { type: 'boolean', description: '默认 true' },
      },
      execute: wrap((a) => bridge.api('/atelier/crawl/anime', { method: 'POST', body: a })),
    },
    {
      name: 'atelier_crawl_x',
      description: '爬取 X（Twitter）上的高清原图与最高码率 MP4 视频：传 urls 可免登录批量下载公开推文图片/视频；传 user（@博主）或 query（关键词）可抓取主页媒体/搜索结果（首次需先 action="login" 弹出本机 Chrome 手动登录并加密保存）。下载到 data/library/x_media/ 并自动去重。',
      parameters: {
        action: { type: 'string', description: 'crawl（默认）| login（弹出Chrome登录X）| status（查询X登录态）' },
        urls: { type: 'array', items: { type: 'string' }, description: 'X/Twitter 推文链接或推文 ID 列表（免登录直接爬图和视频）' },
        user: { type: 'string', description: '要抓取媒体页的博主 @username（需已登录 X）' },
        query: { type: 'string', description: '要搜索的关键词（需已登录 X）' },
        media_type: { type: 'string', description: 'all（默认，图片+视频）| image | video' },
        max: { type: 'number', description: '最多采集条数，默认 20' },
        folder: { type: 'string', description: '保存子目录名，位于 data/library/x_media/<folder>/' },
        qc: { type: 'boolean', description: '是否对下载的视频执行纯 CPU 舞蹈质检，默认 false' },
      },
      execute: wrap((a) => {
        const act = a.action || 'crawl'
        if (act === 'status') return bridge.api('/atelier/x/status')
        if (act === 'login') return bridge.api('/atelier/x/login', { method: 'POST', body: {} })
        const body = {
          urls: Array.isArray(a.urls) ? a.urls : [],
          user: a.user || '',
          query: a.query || '',
          media_type: a.media_type || 'all',
          max: a.max ?? 20,
          folder: a.folder || '',
          qc: Boolean(a.qc),
        }
        return bridge.api('/atelier/crawl/x', { method: 'POST', body })
      }),
    },
    {
      name: 'atelier_catalog_list',
      description: '查看结构化素材库（characters/outfits/scenes/dances）或最近生成的成品视频列表。',
      parameters: {
        scope: { type: 'string', description: 'catalog | recent_outputs，默认 recent_outputs' },
        category: { type: 'string', description: 'scope=catalog 时：characters | outfits | scenes | dances' },
        limit: { type: 'number', description: '返回条数，默认 18' },
      },
      execute: wrap((a) => {
        if (a.scope === 'catalog') {
          return bridge.api(`/catalog/${a.category || 'dances'}`)
        }
        return bridge.api('/atelier/outputs/recent', { query: { limit: a.limit ?? 18 } })
      }),
    },

    // ── 4. RunningHub Pipelines & Background Jobs ──────────────────────────
    {
      name: 'atelier_rh_balance',
      description: '查询 RunningHub 国际站实时会员积分余额与总览状态。',
      parameters: {},
      execute: wrap(async () => {
        const [bal, ov] = await Promise.all([
          bridge.api('/atelier/runninghub-balance'),
          bridge.api('/atelier/overview'),
        ])
        return { runninghub_points: bal?.balance ?? null, overview: ov }
      }),
    },
    {
      name: 'atelier_run_pipeline',
      description: '后台异步启动视频生成产线（自带记忆库防重校验）：支持 anime_to_real / account1_real / account2_dance / custom_script。',
      parameters: {
        pipeline: { type: 'string', required: true, description: 'anime_to_real | account1_real | account2_dance | custom_script' },
        account_id: { type: 'string', description: 'account1_college | account2_dance | account3_anime' },
        name: { type: 'string', description: 'anime_to_real 时的角色名' },
        design_image: { type: 'string', description: 'anime_to_real 时的设计图路径' },
        ref_video: { type: 'string', description: '参考舞蹈 MP4 路径' },
        scene: { type: 'string', description: 'park | bedroom | campus_street' },
        skip_bg_swap: { type: 'boolean', description: 'anime_to_real 是否省略换背景直出，默认 true' },
        denoise: { type: 'number', description: '默认 0.55' },
        bounce: { type: 'number', description: 'SCAIL2 动感幅度 0.35~0.85' },
        script_name: { type: 'string', description: 'scripts/ 下的 .py 文件名，如 run_account2_spicy_batch4_10.py' },
        script_args: { type: 'array', items: { type: 'string' }, description: '传给脚本的参数列表' },
        allow_duplicate: { type: 'boolean', description: '是否强制跳过防重拦截，默认 false' },
      },
      execute: wrap((a) => bridge.api('/atelier/pipelines/run', { method: 'POST', body: a })),
    },
    {
      name: 'atelier_job_status',
      description: '查看或中止后台爬取/生成任务进度与最新日志尾部。',
      parameters: {
        action: { type: 'string', description: 'list | get | stop，默认 list' },
        job_id: { type: 'string', description: 'action=get/stop 时必填' },
      },
      execute: wrap((a) => {
        const act = a.action || (a.job_id ? 'get' : 'list')
        if (act === 'stop') return bridge.api(`/atelier/pipelines/jobs/${a.job_id}/stop`, { method: 'POST', body: {} })
        if (act === 'get') return bridge.api(`/atelier/pipelines/jobs/${a.job_id}`)
        return bridge.api('/atelier/pipelines/jobs')
      }),
    },

    // ── 5. Douyin / Kuaishou / Xiaohongshu Creator Ops ─────────────────────
    {
      name: 'atelier_accounts',
      description: '管理抖音/快手/小红书创作者账号与人设卡：查看列表、新建账号、拉起可见二维码窗口扫码登录、检查登录态、保存并绑定人设卡。',
      parameters: {
        action: { type: 'string', required: true, description: 'list | create | login | status | logout | list_personas | save_persona | bind_persona' },
        account_id: { type: 'string' },
        name: { type: 'string', description: 'create 时的账号名' },
        platform: { type: 'string', description: 'douyin | kuaishou | xiaohongshu' },
        persona_id: { type: 'string', description: 'bind_persona 或更新人设时使用' },
        persona: {
          type: 'object',
          description: 'save_persona 时的人设配置',
          properties: {
            persona_name: { type: 'string' },
            age_style: { type: 'string' },
            tone: { type: 'string' },
            catchphrases: { type: 'array', items: { type: 'string' } },
            banned_words: { type: 'array', items: { type: 'string' } },
            disclosure_mode: { type: 'string', description: 'off | aigc' },
            reply_boundaries: { type: 'string' },
          },
          additionalProperties: false,
        },
      },
      execute: wrap((a) => {
        switch (a.action) {
          case 'list': return bridge.api('/accounts')
          case 'create': return bridge.api('/accounts', { method: 'POST', body: { name: a.name || '我的抖音号', platform: a.platform || 'douyin' } })
          case 'login': return bridge.api(`/accounts/${a.account_id}/login`, { method: 'POST', body: {} })
          case 'status': return bridge.api(`/accounts/${a.account_id}/status`)
          case 'logout': return bridge.api(`/accounts/${a.account_id}/logout`, { method: 'POST', body: {} })
          case 'list_personas': return bridge.api('/personas')
          case 'save_persona':
            return a.persona_id
              ? bridge.api(`/personas/${a.persona_id}`, { method: 'PUT', body: a.persona })
              : bridge.api('/personas', { method: 'POST', body: a.persona })
          case 'bind_persona':
            return bridge.api(`/accounts/${a.account_id}/persona`, { method: 'PUT', body: { persona_id: a.persona_id ?? null } })
          default:
            throw new Error(`未知 action: ${a.action}`)
        }
      }),
    },
    {
      name: 'atelier_comments',
      description: '抖音/快手评论运营：同步最新作品评论、筛选列表、按绑定人设起草候选回复、确认发送回复、忽略或配置白名单自动回复规则。',
      parameters: {
        action: { type: 'string', required: true, description: 'sync | list | draft | reply | ignore | get_policy | set_policy' },
        account_id: { type: 'string' },
        platform: { type: 'string', description: 'douyin | kuaishou' },
        aweme_ids: { type: 'array', items: { type: 'string' } },
        comment_id: { type: 'string' },
        status: { type: 'string', description: 'pending | drafted | replied | ignored | review' },
        tone: { type: 'string' },
        text: { type: 'string', description: 'reply 时发送的回复文案' },
        confirm: { type: 'boolean', description: '真实发送 reply 前必须经用户确认传 true' },
        request_id: { type: 'string', description: '同一回复重试复用稳定 ID' },
        limit: { type: 'number' },
        draft_pending: { type: 'boolean' },
        policy: {
          type: 'object',
          properties: {
            enabled: { type: 'boolean' },
            intents: { type: 'array', items: { type: 'string' } },
            hourly_limit: { type: 'number' },
            daily_limit: { type: 'number' },
            blocked_words: { type: 'array', items: { type: 'string' } },
          },
          additionalProperties: false,
        },
      },
      execute: wrap((a) => {
        switch (a.action) {
          case 'sync':
            return bridge.api('/comments/sync', {
              method: 'POST',
              body: {
                account_id: a.account_id,
                platform: a.platform || 'douyin',
                aweme_ids: a.aweme_ids || [],
                limit: a.limit ?? 30,
                draft_pending: Boolean(a.draft_pending),
              },
            })
          case 'list':
            return bridge.api('/comments', {
              query: { account_id: a.account_id, platform: a.platform, status: a.status, limit: a.limit ?? 30 },
            })
          case 'draft':
            return bridge.api(`/comments/${a.comment_id}/draft`, { method: 'POST', body: { tone: a.tone || '' } })
          case 'reply':
            return bridge.api(`/comments/${a.comment_id}/reply`, {
              method: 'POST',
              body: { text: a.text, confirm: a.confirm === true, request_id: a.request_id || crypto.randomUUID() },
            })
          case 'ignore':
            return bridge.api(`/comments/${a.comment_id}/ignore`, { method: 'POST', body: {} })
          case 'get_policy':
            return bridge.api(`/comments/auto-policy/${a.account_id}`)
          case 'set_policy':
            return bridge.api(`/comments/auto-policy/${a.account_id}`, { method: 'PUT', body: a.policy || {} })
          default:
            throw new Error(`未知 action: ${a.action}`)
        }
      }),
    },
    {
      name: 'atelier_publish',
      description: '抖音/快手/小红书视频发布：自动将本地成品注册为资产、创建模拟或真实定时排期、立即执行或查看排期回执。真实发布必须 confirm=true。',
      parameters: {
        action: { type: 'string', required: true, description: 'register_output | list | create | run_now | delete' },
        output_path: { type: 'string', description: 'register_output 或 create 时直接传本地成品 MP4 路径（自动转 asset_id）' },
        schedule_id: { type: 'string' },
        account_ids: { type: 'array', items: { type: 'string' } },
        asset_id: { type: 'string' },
        title: { type: 'string' },
        caption: { type: 'string' },
        tags: { type: 'array', items: { type: 'string' } },
        cover_seconds: { type: 'number' },
        aigc: { type: 'boolean', description: '是否勾选平台 AI 生成标识' },
        publish_at: { type: 'string', description: 'ISO8601 带时区时间，留空默认为当前+2分钟' },
        dry_run: { type: 'boolean', description: '默认 true（先模拟校验）；真实发布传 false 且 confirm=true' },
        confirm: { type: 'boolean' },
      },
      execute: wrap(async (a) => {
        if (a.action === 'register_output') {
          return bridge.api('/atelier/outputs/register-asset', { method: 'POST', query: { path: a.output_path } })
        }
        if (a.action === 'list') return bridge.api('/publish/schedule')
        if (a.action === 'run_now') return bridge.api(`/publish/schedule/${a.schedule_id}/run-now`, { method: 'POST', body: {} })
        if (a.action === 'delete') return bridge.api(`/publish/schedule/${a.schedule_id}`, { method: 'DELETE' })
        if (a.action === 'create') {
          let assetId = a.asset_id
          if (!assetId && a.output_path) {
            const reg = await bridge.api('/atelier/outputs/register-asset', { method: 'POST', query: { path: a.output_path } })
            assetId = reg.asset_id
          }
          const dry = a.dry_run !== false
          const publishAt = a.publish_at || new Date(Date.now() + 2 * 60 * 1000).toISOString()
          const body = {
            account_ids: a.account_ids || [],
            asset_id: assetId,
            title: a.title || '日常分享',
            caption: a.caption || '',
            tags: a.tags || [],
            aigc: Boolean(a.aigc),
            publish_at: publishAt,
            dry_run: dry,
          }
          if (a.cover_seconds !== undefined) body.cover_seconds = a.cover_seconds
          if (!dry && a.confirm === true) body.confirm = true
          return bridge.api('/publish/schedule', { method: 'POST', body })
        }
        throw new Error(`未知 action: ${a.action}`)
      }),
    },
    {
      name: 'atelier_emergency_pause',
      description: '一键急停或恢复所有自动化（停止待发排期、评论自动回复与采集任务）。',
      parameters: {
        paused: { type: 'boolean', required: true, description: 'true=立即急停，false=恢复' },
      },
      execute: wrap((a) => bridge.api('/automation/pause', { method: 'POST', body: { paused: Boolean(a.paused) } })),
    },
  ]
}

export function apply(ctx, config = {}) {
  const defineToolRaw = loadDefineTool()
  const bridge = getBridge(config)

  for (const spec of buildToolSpecs(bridge)) {
    const sealedParams = {}
    for (const [k, v] of Object.entries(spec.parameters || {})) {
      sealedParams[k] = sealObjectSchemas(structuredClone(v))
    }
    const tool = defineToolRaw({
      name: spec.name,
      description: spec.description,
      parameters: sealedParams,
      output: {
        schema: { type: 'string' },
        render: (_args, value) => asText(value),
      },
      execute: spec.execute,
    })
    ctx.tools.register({
      ...tool,
      parameters: { ...tool.parameters, additionalProperties: false },
    })
  }
}
