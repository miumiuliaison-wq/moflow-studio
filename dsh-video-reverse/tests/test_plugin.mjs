import assert from 'node:assert/strict'
import { existsSync } from 'node:fs'
import test from 'node:test'
import { renderMultimodalResult, saveImagesToAttachments } from '../lib/attachments.js'
import { buildToolSpecs, sealObjectSchemas } from '../lib/tools.js'

test('all 7 v3.0 tool specs seal cleanly with explicit additionalProperties', () => {
  const specs = buildToolSpecs({}, {})
  assert.equal(specs.length, 7)
  const names = specs.map((s) => s.name)
  assert.deepEqual(names, [
    'vrev_check_env',
    'vrev_extract_video',
    'vrev_local_vlm_analyze',
    'vrev_reverse_pipeline',
    'vrev_verify_prompt',
    'vrev_compile_models',
    'vrev_save_result',
  ])

  for (const spec of specs) {
    const sealed = sealObjectSchemas(structuredClone(spec.parameters))
    assert.ok(sealed && typeof sealed === 'object')
  }
})

test('vrev_check_env, vrev_verify_prompt, and vrev_compile_models run end-to-end', async () => {
  const specs = buildToolSpecs({}, { ollamaUrl: 'http://127.0.0.1:19998' })
  const checkEnv = specs.find((s) => s.name === 'vrev_check_env')
  const parsed = JSON.parse(await checkEnv.execute({}, {}))
  assert.equal(parsed.ok, true)
  assert.equal(parsed.version, '3.0.0')
  assert.equal(parsed.zero_auto_download, true)

  const phys = {
    media_type: 'image',
    source_domain: { domain_hint: 'real_camera_footage' },
    shot_scale: 'full_body',
    lighting_color: { color_temperature: 'neutral' },
  }
  const verify = specs.find((s) => s.name === 'vrev_verify_prompt')
  const vRes = JSON.parse(await verify.execute({
    physical: phys,
    image_prompt_zh: '全身平视站姿，年轻女性长黑发微笑，身穿白色棉质衬衫与深色牛仔裤，室内自然窗光与木质墙面背景，真实手机实拍质感。',
    image_prompt_en: 'Full-body eye-level portrait of a young woman with long black hair smiling, wearing a white cotton shirt and dark jeans, indoor natural window light and wooden wall background, candid smartphone texture.',
  }, {}))
  assert.equal(vRes.ok, true)
  assert.equal(vRes.verification.passed, true)
  assert.ok(vRes.verification.precision_score >= 90)

  const compile = specs.find((s) => s.name === 'vrev_compile_models')
  const cRes = JSON.parse(await compile.execute({
    physical: phys,
    image_prompt_zh: '全身平视站姿，年轻女性身穿白色棉质衬衫。',
    image_prompt_en: 'Full-body eye-level portrait of a young woman in a white cotton shirt.',
  }, {}))
  assert.equal(cRes.ok, true)
  assert.ok(cRes.compiled.wan22_i2v.prompt_en.includes('real-time natural speed'))
  assert.ok(cRes.compiled.hailuo_i2v.prompt_en.includes('[Static shot]'))
})

test('saveImagesToAttachments & renderMultimodalResult produce native DSH ImageBlocks', async () => {
  const sampleImg = 'd:\\末流\\data\\character_anchor_v3_realface.jpg'
  if (!existsSync(sampleImg)) return

  const fakeCtx = {
    get(key) {
      if (key !== 'attachments') return null
      return {
        async saveImage({ data, mediaType, name }) {
          return { attachmentId: 'att_v2_001', mediaType, bytes: data.length, width: 512, height: 768, name }
        },
      }
    },
  }

  const res = await saveImagesToAttachments(fakeCtx, [sampleImg], 4)
  assert.equal(res.note, 'attached_as_image_blocks')
  const blocks = renderMultimodalResult({ text: '{"ok":true}', images: res.images })
  assert.equal(blocks.length, 2)
  assert.equal(blocks[1].type, 'image')
})
