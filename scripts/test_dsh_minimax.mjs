import assert from 'node:assert/strict'
import { existsSync, mkdtempSync, rmdirSync, statSync, unlinkSync, utimesSync, writeFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { homedir, tmpdir } from 'node:os'
import { join } from 'node:path'
import { pathToFileURL } from 'node:url'
import { setTimeout } from 'node:timers/promises'

const desktop = process.env.DSH_DESKTOP_RUNTIME || 'D:/app/deepseek/resources/app/dsh'
const profile = join(process.env.DSH_HOME || join(homedir(), '.dsh'), 'profiles', 'desktop')
const host = createRequire(join(desktop, 'package.json'))
const { Context } = host('@deepseek-ai/cordis')
const { SystemPrompt } = host('@deepseek-ai/dsh-system-prompt')
const { ToolRuntime, assertObjectJsonSchema } = host('@deepseek-ai/dsh-tools')
const importPlugin = (name, file) => import(pathToFileURL(join(profile, 'node_modules', name, 'lib', file)).href)
const atelier = await importPlugin('dsh-atelier-bleu', 'index.js')
const atelierTools = await importPlugin('dsh-atelier-bleu', 'tools.js')
const { AtelierBridge } = await importPlugin('dsh-atelier-bleu', 'bridge.js')
const reverse = await importPlugin('dsh-video-reverse', 'index.js')
const reverseTools = await importPlugin('dsh-video-reverse', 'tools.js')

const target = mkdtempSync(join(tmpdir(), 'dsh-minimax-test-'))
const memoryPath = join(target, 'memory.json')
const writeRule = (rule, epoch) => {
  writeFileSync(memoryPath, JSON.stringify({ items: [{ rule, importance: 5 }] }), 'utf8')
  utimesSync(memoryPath, epoch, epoch)
}

try {
  writeRule('dsh-minimax-smoke-before', 1_700_000_000)
  const ctx = new Context()
  ctx.plugin(SystemPrompt)
  ctx.plugin(ToolRuntime)
  ctx.plugin(atelier, { memoryPath })
  ctx.plugin(reverse)
  ctx.plugin(atelierTools)
  ctx.plugin(reverseTools)
  let initial
  for (let attempt = 0; attempt < 50; attempt++) {
    if (ctx.systemPrompt && ctx.tools) {
      initial = await ctx.systemPrompt.assemble()
      if (initial.tools.length === 32 && initial.sections.some(s => s.name === 'dsh-video-reverse-capabilities')) break
    }
    await setTimeout(20)
  }
  assert.ok(initial, 'Cordis services initialized')
  assert.equal(initial.tools.length, 32)
  const atelierSection = initial.sections.find(s => s.name === 'atelier-bleu-capabilities')
  const reverseSection = initial.sections.find(s => s.name === 'dsh-video-reverse-capabilities')
  assert.match(atelierSection.text, /<USER_PERMANENT_RULES>[\s\S]*dsh-minimax-smoke-before/)
  assert.match(atelierSection.text, /atelier_prompt_search[\s\S]*每 1–2 秒/)
  for (const term of ['肢体', '眨眼', '光影', '运镜', '方位', '面料', '克制', '同一段']) {
    assert.ok(atelierSection.text.includes(term), term)
    assert.ok(reverseSection.text.includes(term) || term === '面料', term)
  }
  assert.doesNotMatch(atelierSection.text + reverseSection.text + atelier.loadPinnedMemoryBrief(), /第\s*2\s*个|负向词按需另起|负向词则单独/)
  assert.match(reverseSection.text, /海螺[\s\S]*\[Shake\]/)
  assert.match(reverseSection.text, /prompt_references/)

  writeRule('dsh-minimax-smoke-after', 1_700_000_010)
  const after = await ctx.systemPrompt.assemble()
  const updated = after.sections.find(s => s.name === atelierSection.name).text
  assert.match(updated, /dsh-minimax-smoke-after/)
  assert.doesNotMatch(updated, /dsh-minimax-smoke-before/)
  assert.ok(atelier.loadPinnedMemoryBrief().includes('图片逆向'))

  for (const tool of after.tools) {
    assertObjectJsonSchema(tool.parameters)
    assert.equal(tool.parameters.additionalProperties, false, tool.name)
  }

  const sections = new Map()
  const registerHost = {
    systemPrompt: { register: ({ id, render }) => sections.set(id, render) },
    effect: fn => fn(),
  }
  atelier.apply(registerHost, { memoryPath })
  reverse.apply(registerHost)
  assert.equal(sections.size, 2)
  writeRule('dsh-minimax-register-refresh', 1_700_000_020)
  assert.match(sections.get(atelierSection.name)(), /dsh-minimax-register-refresh/)
  assert.match(sections.get(reverseSection.name)(), /image_to_video/)

  const health = await fetch('http://127.0.0.1:7861/api/v1/health')
  assert.equal(health.status, 200)
  assert.equal((await health.json()).status, 'ready')
  const backendUrl = process.env.DSH_TEST_BACKEND_URL || 'http://127.0.0.1:7861'
  const bridge = new AtelierBridge()
  const promptTools = atelierTools.buildToolSpecs({
    searchVideoPrompts: args => bridge.searchVideoPrompts(args),
    async api(route, { body }) {
      const response = await fetch(backendUrl + '/')
      const cookie = response.headers.get('set-cookie').split(';')[0]
      const result = await fetch(backendUrl + '/api/v1' + route, {
        method: 'POST', headers: { 'content-type': 'application/json', cookie },
        body: JSON.stringify(body),
      })
      assert.equal(result.status, 200)
      return result.json()
    },
  })
  const searchSpec = promptTools.find(tool => tool.name === 'atelier_prompt_search')
  const search = JSON.parse(await searchSpec.execute({ model: 'hailuo_t2v', query: '舞蹈 手势' }))
  assert.ok(search.ok, search.error)
  assert.ok(search.data.items.length > 0 && search.data.items.length <= 2)
  assert.ok(search.data.items.every(item => item.model === 'hailuo_t2v'))
  assert.match(search.data.items[0].prompt, /0–2秒/)
  const localTools = atelierTools.buildToolSpecs(bridge)
  const lintSpec = localTools.find(tool => tool.name === 'atelier_prompt_lint')
  const lint = JSON.parse(await lintSpec.execute({
    model: 'hailuo_i2v', prompt: '她抬手，[Handheld]。', duration_sec: 6,
  }))
  assert.ok(lint.ok, lint.error)
  assert.equal(lint.data.corrected_prompt, '她抬手，[Shake]。')
  assert.ok(lint.data.issues.some(issue => issue.code === 'missing_video_timeline'))
  assert.ok(lint.data.issues.some(issue => issue.code === 'missing_inline_negative'))
  const compiled = JSON.parse(await localTools.find(tool => tool.name === 'atelier_prompt_compile').execute({ model: 'hailuo_i2v' }))
  assert.ok(compiled.ok, compiled.error)
  assert.ok(compiled.data.lint.passed, JSON.stringify(compiled.data.lint.issues))
  assert.match(compiled.data.prompt, /4–6秒[\s\S]*不出现多指/)
  assert.doesNotMatch(compiled.data.prompt, /\r|\n/)
  console.log(JSON.stringify({ injected: 2, hotReload: true, registerCompatibility: true, schemas: after.tools.length, health: 200 }))

  for (const [index, mediaPath] of process.argv.slice(2).entries()) {
    let attachmentBytes = 0
    const evidence = []
    const attachmentCtx = {
      attachments: { async saveImage({ data, mediaType, name }) {
        attachmentBytes += data.length
        evidence.push({ name, bytes: data.length })
        return { attachmentId: name, mediaType, bytes: data.length, width: 1, height: 1, name }
      } },
    }
    const spec = reverseTools.buildToolSpecs(attachmentCtx).find(tool => tool.name === 'vrev_reverse_pipeline')
    const began = performance.now()
    const result = await spec.execute({ media_path: mediaPath, image_to_video: index > 0 }, {})
    const elapsedSec = (performance.now() - began) / 1000
    const payload = JSON.parse(result.text)
    assert.equal(payload.ok, true)
    assert.equal(result.images.length, 2)
    assert.equal(payload.prompt_mode, index === 0 ? 'hailuo_t2v' : 'hailuo_i2v')
    assert.equal(payload.prompt_duration_sec, index === 0 ? payload.physical_brief.duration_sec : 6)
    assert.ok(payload.prompt_references.some(ref => ref.model === payload.prompt_mode && /0–2秒/.test(ref.prompt_excerpt)))
    const brief = payload.physical_brief
    if (index === 0) assert.ok(brief.timeline_by_second.every(beat => beat.camera_motion && beat.subject_position_and_shift))
    if (brief.shot_count === 1 && brief.duration_sec >= 3 && brief.duration_sec <= 10 && brief.fps >= 2) {
      assert.ok(brief.contact_sheet_times_sec.length >= 4)
      assert.ok(Math.abs(brief.contact_sheet_times_sec[1] - 1) <= 1 / brief.fps)
    }
    if (payload.local_vlm.reason === 'local_vlm_offline') assert.ok(payload.local_vlm.probe_sec <= 0.6)
    console.log(JSON.stringify({
      elapsedSec, jsonBytes: Buffer.byteLength(result.text), attachmentBytes,
      mediaBytes: statSync(mediaPath).size, evidence, ...payload,
    }))
  }
} finally {
  if (existsSync(memoryPath)) unlinkSync(memoryPath)
  rmdirSync(target)
}
