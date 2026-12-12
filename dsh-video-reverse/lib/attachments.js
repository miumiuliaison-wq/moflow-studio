/**
 * Safe bridge to DSH host's durable attachment store (`ctx.attachments.saveImage`)
 * so reverse-engineering tools can inject Contact Sheets & high-res keyframes directly
 * into DeepSeek's native multimodal vision context as `ImageBlock`s.
 */
import { createRequire } from 'node:module'
import { existsSync, readFileSync, realpathSync } from 'node:fs'
import { homedir } from 'node:os'
import { basename, dirname, extname, join } from 'node:path'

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

export function resolveHostPackage(pkgName) {
  const candidates = []
  try {
    return createRequire(import.meta.url)(pkgName)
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
      return createRequire(pkg)(pkgName)
    } catch { /* next */ }
  }
  return null
}

let cachedAttachmentIdFn = undefined
function getAttachmentIdBrand() {
  if (cachedAttachmentIdFn !== undefined) return cachedAttachmentIdFn
  const mod = resolveHostPackage('@deepseek-ai/dsh-attachment')
  cachedAttachmentIdFn = (mod && typeof mod.AttachmentId === 'function') ? mod.AttachmentId : (v) => v
  return cachedAttachmentIdFn
}

function mediaTypeFor(filePath) {
  const ext = extname(filePath).toLowerCase()
  if (ext === '.png') return 'image/png'
  if (ext === '.webp') return 'image/webp'
  if (ext === '.gif') return 'image/gif'
  return 'image/jpeg'
}

export async function saveImagesToAttachments(ctx, filePaths = [], maxImages = 4) {
  const attachments = ctx && (typeof ctx.get === 'function' ? ctx.get('attachments') : ctx.attachments)
  if (!attachments || typeof attachments.saveImage !== 'function') {
    return { images: [], note: 'attachments_unavailable_fallback_to_paths' }
  }

  const saved = []
  for (const fp of (filePaths || []).slice(0, maxImages)) {
    if (!fp || !existsSync(fp)) continue
    try {
      const data = readFileSync(fp)
      const mediaType = mediaTypeFor(fp)
      const ref = await attachments.saveImage({
        data,
        mediaType,
        name: basename(fp),
      })
      saved.push({
        attachmentId: String(ref.attachmentId),
        mediaType: ref.mediaType,
        bytes: ref.bytes,
        width: ref.width,
        height: ref.height,
        name: ref.name || basename(fp),
      })
    } catch {
      // Skip individual failed image without breaking the whole reverse tool
    }
  }
  return { images: saved, note: saved.length > 0 ? 'attached_as_image_blocks' : 'no_images_attached' }
}

export function renderMultimodalResult(value) {
  const blocks = [{ type: 'text', text: value.text }]
  const brandId = getAttachmentIdBrand()
  for (const img of value.images || []) {
    blocks.push({
      type: 'image',
      attachment: {
        attachmentId: brandId(img.attachmentId),
        mediaType: img.mediaType,
        bytes: img.bytes,
        width: img.width,
        height: img.height,
        ...(img.name ? { name: img.name } : {}),
      },
    })
  }
  return blocks
}
