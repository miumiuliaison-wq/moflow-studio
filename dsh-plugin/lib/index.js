/**
 * dsh-atelier-bleu main Cordis plugin entry (v4.0).
 * 1. Syncs bundled Atelier Bleu skills into $DSH_HOME/skills/atelier-bleu-*
 * 2. Dynamically injects durable user rules from d:\末流\data\dsh_user_memory.json
 *    into the host systemPrompt on EVERY turn (mtime-cached, 0ms overhead, immune
 *    to context compaction & multi-turn drift).
 */
import { existsSync, mkdirSync, readdirSync, readFileSync, statSync, writeFileSync } from 'node:fs'
import { homedir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { getBridge } from './bridge.js'

export const name = 'dsh-atelier-bleu'
export const inject = []

const DEFAULT_MEMORY_PATH = 'd:\\末流\\data\\dsh_user_memory.json'

const _memoryCache = {
  path: '',
  mtimeMs: -1,
  limit: 0,
  rendered: '',
}

function dshHome() {
  return process.env.DSH_HOME || join(homedir(), '.dsh')
}

export function resolveMemoryPath(config = {}) {
  if (config && config.memoryPath) return String(config.memoryPath)
  if (process.env.ATELIER_USER_MEMORY_PATH) return String(process.env.ATELIER_USER_MEMORY_PATH)
  const localCandidate = join(fileURLToPath(new URL('..', import.meta.url)), '..', 'data', 'dsh_user_memory.json')
  if (existsSync(localCandidate)) return localCandidate
  return DEFAULT_MEMORY_PATH
}

/**
 * Synchronously reads durable user rules with mtime caching (<0.1ms hot path).
 * Whenever atelier_user_memory(remember/forget) writes the JSON, the very next
 * turn automatically sees the updated rules in systemPrompt with zero tool calls.
 */
export function loadPinnedMemoryBrief(config = {}, maxItems = 18) {
  const memPath = resolveMemoryPath(config)
  try {
    if (!existsSync(memPath)) return ''
    const st = statSync(memPath)
    if (_memoryCache.path === memPath && _memoryCache.mtimeMs === st.mtimeMs && _memoryCache.limit === maxItems) {
      return _memoryCache.rendered
    }
    const raw = JSON.parse(readFileSync(memPath, 'utf8'))
    const items = (Array.isArray(raw.items) ? raw.items : [])
      .filter((x) => x && x.active !== false && Number(x.importance ?? 3) >= 3 && String(x.rule || '').trim())
      .sort((a, b) => {
        const imp = Number(b.importance ?? 3) - Number(a.importance ?? 3)
        if (imp !== 0) return imp
        const men = Number(b.mentions ?? 1) - Number(a.mentions ?? 1)
        if (men !== 0) return men
        return String(b.updated_at || '').localeCompare(String(a.updated_at || ''))
      })
      .slice(0, maxItems)

    const rendered = items.map((x, idx) => `${idx + 1}. ${String(x.rule).trim()}`).join('\n')
    _memoryCache.path = memPath
    _memoryCache.mtimeMs = st.mtimeMs
    _memoryCache.limit = maxItems
    _memoryCache.rendered = rendered
    return rendered
  } catch {
    return _memoryCache.path === memPath ? _memoryCache.rendered : ''
  }
}

export function syncBundledSkills() {
  const pkgRoot = fileURLToPath(new URL('..', import.meta.url))
  const srcRoot = join(pkgRoot, 'skills')
  const dstRoot = join(dshHome(), 'skills')
  if (!existsSync(srcRoot)) return []
  mkdirSync(dstRoot, { recursive: true })
  const synced = []
  for (const entry of readdirSync(srcRoot, { withFileTypes: true })) {
    if (!entry.isDirectory()) continue
    const srcFile = join(srcRoot, entry.name, 'SKILL.md')
    if (!existsSync(srcFile)) continue
    const dstDir = join(dstRoot, entry.name)
    const dstFile = join(dstDir, 'SKILL.md')
    mkdirSync(dstDir, { recursive: true })
    const content = readFileSync(srcFile, 'utf8')
    const prev = existsSync(dstFile) ? readFileSync(dstFile, 'utf8') : ''
    if (prev !== content) {
      writeFileSync(dstFile, content, 'utf8')
    }
    synced.push(entry.name)
  }
  return synced
}

const CORE_BEHAVIOR_HINT = [
  '## Atelier Bleu 创作插件（v4.0 极速直出 + 永久记忆）',
  '### 五条最高优先级行为铁律（每轮生效，优先于任何技能默认模板）',
  '1. **单段单代码块一键复制**：写提示词时，正文必须是一整段连贯自然句，放在**单个 ` ```text ` 代码块**里方便一键复制；严禁拆成多段、加小标题、编号或项目符号。正向描述、按秒动态与末尾明确否定句合写在同一段；用户有原版式就保留。',
  '2. **要 1 条只给 1 条**：严禁擅自生成 3 个版本、中英双语对照、分镜脚本、或 Wan/Hailuo/Kling/Flux 多模型提示词包，除非用户明确点名要多个。默认按用户提问语言输出（中文需求直接给中文）。',
  '3. **按用户版式保真改写**：只要用户提供了参考版式、模板或现有提示词要求修改/仿写，**严禁调用 `atelier_prompt_compile` 覆盖，也严禁把整个提示词全换掉**；必须完整保留用户原有版式、语序和骨架，只精准替换或细化用户要求改动的部分。',
  '4. **视频写词先查词库**：新写视频词时先调用一次 `atelier_prompt_search`，按 I2V/T2V/Video Edit 选模型，用 2–4 个动作、机位或场景关键词检索 1–2 条。参考命中里的动词和镜头写法，按本次人物、动作与证据成稿。素材逆向直接用 `vrev_reverse_pipeline` 返回的 `prompt_references`。参考局部改写保留原骨架，常规图片写词一轮直出。',
  '5. **长期规则自动沉淀**：下方 `<USER_PERMANENT_RULES>` 已实时加载自本机记忆库（无需再调 `recall`）；若用户本轮新强调了长期规则或纠正了错误，顺手调一次 `atelier_user_memory(action="remember")` 写入，下一轮即自动置顶生效。',
  '- **视频默认 MiniMax，每 1–2 秒写实质变化**。连续从 0 秒写到目标时长；视频逆向严格对齐源片秒数。开场建立人物、具体穿搭、前中后景、光向、机位高度、焦段感与景别；逐段写透六维：肢体起止与承重、视线与眨眼及眉唇、空间透视与光影、运镜方向速度、画面内方位与幅度、领袖衣摆及面料受力回落。固定机位和稳定背景也写明。默认表情克制，唇轻合或嘴角极微扬，默认禁止大笑、张嘴露齿、瞪眼挑眉；只有用户明确要求才放开。中文建议 240–480 字，细节多可扩写。用时序局部图核对衣物品类及微表情，用户确认细节优先。',
  '- **静默纠偏**：同拍只留兼容机位；动作遵循坐→起→迈、低头→抬眼，发丝动要有转身或气流来源。闭唇写嘴角浅笑，手有接触和完整指形，门框与衣物配色版型保持。检查正负语义一致。融图按输入顺序钉住各图职责，人物主光及接触投影与场景一致。',
  '- **硬性防重与安全**：跑 RunningHub 视频产线前用 `atelier_memory_check_dedup` 防重；抖音/快手真实发布或回复评论前先征得用户确认再传 `confirm: true`。',
].join('\n')

export function buildDynamicSystemPrompt(config = {}) {
  const memBrief = loadPinnedMemoryBrief(config)
  if (!memBrief) return CORE_BEHAVIOR_HINT
  return [
    CORE_BEHAVIOR_HINT,
    '',
    '<USER_PERMANENT_RULES>',
    '以下为用户反复强调的永久规则（每轮自动置顶注入，绝不遗忘，严格遵守但保持灵活自然表达）：',
    memBrief,
    '</USER_PERMANENT_RULES>',
  ].join('\n')
}

export function apply(ctx, config = {}) {
  if (config && config.enabled === false) return
  try { syncBundledSkills() } catch { /* non-fatal */ }

  // Warm bridge lazily without blocking DSH startup
  const bridge = getBridge(config)
  bridge.health(800).catch(() => {})

  // Dynamically inject behavior rules + live user memory on EVERY turn
  const registerPrompt = (host) => {
    const sp = host && host.systemPrompt
    if (!sp) return
    try {
      if (typeof sp.register === 'function') {
        ctx.effect(() => sp.register({
          id: 'atelier-bleu-capabilities',
          order: 5200,
          render: () => buildDynamicSystemPrompt(config),
        }))
      } else if (typeof sp.section === 'function') {
        sp.section({
          name: 'atelier-bleu-capabilities',
          order: 5200,
          text: () => buildDynamicSystemPrompt(config),
        })
      }
    } catch { /* host API differs across minor versions; skills remain discoverable */ }
  }

  try {
    if (typeof ctx.inject === 'function') {
      ctx.inject(['systemPrompt'], registerPrompt)
    } else if (ctx.systemPrompt) {
      registerPrompt(ctx)
    }
  } catch { /* ignore */ }
}
