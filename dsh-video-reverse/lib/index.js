/**
 * dsh-video-reverse main Cordis plugin entry (v3.0 fast single-output edition).
 * 1. Syncs bundled `video-prompt-reverse` skill into $DSH_HOME/skills/
 * 2. Registers a concise, non-bloated systemPrompt hint that respects user
 *    single-block / single-version output preferences.
 */
import { existsSync, mkdirSync, readdirSync, readFileSync, writeFileSync } from 'node:fs'
import { homedir } from 'node:os'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'

export const name = 'dsh-video-reverse'
export const inject = []

function dshHome() {
  return process.env.DSH_HOME || join(homedir(), '.dsh')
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
    if (prev !== content) writeFileSync(dstFile, content, 'utf8')
    synced.push(entry.name)
  }
  return synced
}

const CAPABILITY_HINT = [
  '## 本地图片与视频逆向',
  '- 素材逆向调用一次 vrev_reverse_pipeline，同时读取 timeline_by_second、带时间的全画面与眼嘴局部、服装细节图及 prompt_references。视频默认一条海螺词，每 1–2 秒推进并对齐源片，从 0 秒连续写到末尾。写实六维包括肢体轨迹与重心、眼神眨眼与眉唇、前中后景与光影、机位景别与运镜速度、画面方位与幅度、具体衣料和受力回弹。用户确认的款式优先，局部像素色只用于核对颜色。',
  '- 图片仅采服装、发型发饰、场景光影与镜头，形象按永久记忆。若要海螺图生视频，传 image_to_video=true，沿首帧的支撑、姿态与方向续写动作。',
  '- 海螺 02/2.3 命令按官网写，例如 [Static shot]、[Push in]、[Pull out]、[Pan left]、[Tilt down]、[Tracking shot]、[Zoom in]、[Shake]。同括号为并行，最多推荐三个，固定与移动、同轴反向应分拍。H3 视频编辑用明确素材职责与自然语言。',
  '- 默认表情克制，眉眼自然、嘴唇轻合，只有用户明确要求才写大笑、张嘴露齿或夸张挑眉瞪眼。中文建议 240–480 字，按证据密度详写。正面、秒段和末尾完整否定句同一段同一 text 代码块。按用户参考版式仅改指定细节。',
].join('\n')

export function apply(ctx, config = {}) {
  if (config && config.enabled === false) return
  try { syncBundledSkills() } catch { /* non-fatal */ }

  const registerPrompt = (host) => {
    const sp = host && host.systemPrompt
    if (!sp) return
    try {
      if (typeof sp.register === 'function') {
        ctx.effect(() => sp.register({
          id: 'dsh-video-reverse-capabilities',
          order: 5250,
          render: () => CAPABILITY_HINT,
        }))
      } else if (typeof sp.section === 'function') {
        sp.section({ name: 'dsh-video-reverse-capabilities', order: 5250, text: () => CAPABILITY_HINT })
      }
    } catch { /* host API varies across minor versions */ }
  }

  try {
    if (typeof ctx.inject === 'function') {
      ctx.inject(['systemPrompt'], registerPrompt)
    } else if (ctx.systemPrompt) {
      registerPrompt(ctx)
    }
  } catch { /* ignore */ }
}
