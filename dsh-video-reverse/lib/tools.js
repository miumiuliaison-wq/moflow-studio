/**
 * Native DSH Toolset for dsh-video-reverse v2.0 (6 tools).
 * Multi-scale visual forensics + local ONNX/MediaPipe reuse + lightweight local VLM +
 * GitHub prompt lexicon + physical contradiction self-audit gate + DeepSeek ImageBlocks.
 */
import { renderMultimodalResult, resolveHostPackage, saveImagesToAttachments } from './attachments.js'
import { runPythonCli } from './runner.js'

export const name = 'dsh-video-reverse-tools'
export const inject = ['tools']

export function loadDefineTool() {
  const mod = resolveHostPackage('@deepseek-ai/dsh-tools')
  const fn = mod && (mod.defineTool || (mod.default && mod.default.defineTool))
  if (typeof fn === 'function') return fn
  throw new Error('dsh-video-reverse/tools: cannot resolve @deepseek-ai/dsh-tools from host')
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

const MULTIMODAL_OUTPUT_SCHEMA = {
  type: 'object',
  properties: {
    text: { type: 'string', required: true },
    images: {
      type: 'array',
      items: {
        type: 'object',
        properties: {
          attachmentId: { type: 'string', required: true },
          mediaType: { type: 'string', required: true },
          bytes: { type: 'number', required: true },
          width: { type: 'number', required: true },
          height: { type: 'number', required: true },
          name: { type: 'string' },
        },
        additionalProperties: false,
      },
    },
  },
  additionalProperties: false,
}

function defaultOpt(config, key, fallback) {
  return config && config[key] !== undefined && config[key] !== '' ? config[key] : fallback
}

export function buildToolSpecs(ctx, config = {}) {
  const modelsDir = defaultOpt(config, 'modelsDir', 'd:\\末流\\data\\cache\\models')
  const ollamaUrl = defaultOpt(config, 'ollamaUrl', 'http://127.0.0.1:11434')
  const defaultOllamaModel = defaultOpt(config, 'ollamaModel', '')
  const defaultTimeoutSec = Number(defaultOpt(config, 'vlmTimeoutSec', 600))
  const workDir = defaultOpt(config, 'workDir', 'd:\\末流\\data\\cache\\video_reverse')
  const outputDir = defaultOpt(config, 'outputDir', 'd:\\末流\\data\\outputs\\video_reverse')

  return [
    {
      name: 'vrev_check_env',
      description: '检查本地视频逆向插件 v2.0 环境：Python/OpenCV/MediaPipe/ONNXRuntime、本机已有 5 个视觉权重、本地 GitHub 5 大开源提示词库以及 Ollama/LM Studio/llama-server 已安装的轻量视觉模型（零自动下载）。',
      parameters: {
        ollama_url: { type: 'string', description: '可选，覆盖默认 Ollama 地址（默认 http://127.0.0.1:11434）' },
        models_dir: { type: 'string', description: '可选，覆盖本地 CV/ONNX 模型目录' },
      },
      multimodal: false,
      async execute(args, exec) {
        const res = await runPythonCli('check-env', [
          '--models-dir', args.models_dir || modelsDir,
          '--ollama-url', args.ollama_url || ollamaUrl,
        ], { config, timeoutMs: 30_000, signal: exec && exec.signal })
        return JSON.stringify(res, null, 2)
      },
    },
    {
      name: 'vrev_extract_video',
      description: '【Layer 1 多尺度物理取证】纯 CPU 提取镜头切点、锐度优选帧、光流运镜、Pose 景别/朝向/留白、景深虚化、主光方向、ONNX 实拍/AI 域判定、SFace 跨镜锁脸与 PNG/MP4 隐含元数据，并生成分镜总览图 + 人脸/服装局部高清放大拼图（detail_sheet.jpg）作为原生 ImageBlock 返回给 DeepSeek。',
      parameters: {
        media_path: { type: 'string', required: true, description: '本地视频（mp4/mov/mkv/webm）或图片（jpg/png/webp）绝对路径' },
        max_shots: { type: 'number', description: '最多切分镜头数（默认 8，范围 1-12）' },
        max_hero_frames: { type: 'number', description: '额外附带的高清关键帧张数（默认 2）' },
        attach_images: { type: 'boolean', description: '是否将分镜图、局部放大图和关键帧以原生 ImageBlock 附给 DeepSeek 查看，默认 true' },
      },
      multimodal: true,
      async execute(args, exec) {
        const cliArgs = [
          '--media-path', args.media_path,
          '--work-dir', workDir,
          '--models-dir', modelsDir,
          '--max-shots', String(args.max_shots ?? 8),
          '--max-hero-frames', String(args.max_hero_frames ?? 2),
        ]
        const res = await runPythonCli('extract', cliArgs, { config, timeoutMs: 120_000, signal: exec && exec.signal })
        const phys = res.physical || {}
        const candidates = []
        for (const key of ['contact_sheet_path', 'detail_sheet_path']) {
          if (phys[key] && !candidates.includes(phys[key])) candidates.push(phys[key])
        }
        for (const hp of phys.hero_frame_paths || []) {
          if (!candidates.includes(hp)) candidates.push(hp)
        }
        const attached = args.attach_images === false
          ? { images: [], note: 'disabled_by_arg' }
          : await saveImagesToAttachments(ctx, candidates, 4)

        return {
          text: JSON.stringify({
            ok: true,
            physical: phys,
            runninghub_advice: res.runninghub_advice,
            image_attachment_status: attached.note,
          }, null, 2),
          images: attached.images,
        }
      },
    },
    {
      name: 'vrev_local_vlm_analyze',
      description: '【Layer 2 轻量本地侦察】调用本机 Ollama（或 LM Studio / llama-server）已安装的轻量视觉模型（优先 2B-4B，绝不自动下载），对分镜图/局部放大图输出简洁客观事实清单 JSON，供 DeepSeek 交叉复核。',
      parameters: {
        image_paths: { type: 'array', required: true, items: { type: 'string' }, description: '本地图片路径列表（最多 4 张）' },
        media_type: { type: 'string', description: 'video | image，默认 video' },
        ollama_model: { type: 'string', description: '可选，显式指定本机已安装的视觉模型名' },
        timeout_sec: { type: 'number', description: 'CPU 推理超时秒数，默认 600' },
      },
      multimodal: false,
      async execute(args, exec) {
        const tSec = Number(args.timeout_sec ?? defaultTimeoutSec)
        const cliArgs = [
          '--images', ...(args.image_paths || []).slice(0, 4),
          '--media-type', args.media_type || 'video',
          '--ollama-url', ollamaUrl,
          '--ollama-model', args.ollama_model || defaultOllamaModel,
          '--timeout-sec', String(tSec),
        ]
        const res = await runPythonCli('vlm-analyze', cliArgs, {
          config,
          timeoutMs: (tSec + 30) * 1000,
          signal: exec && exec.signal,
        })
        return JSON.stringify(res, null, 2)
      },
    },
    {
      name: 'vrev_reverse_pipeline',
      description: '【图片/视频快速取证入口】提取带时间的关键帧与局部细节图，视频提示词同时检索本地提示词库。默认精简返回，按证据和目标秒数写一条单段提示词。',
      parameters: {
        media_path: { type: 'string', required: true, description: '本地视频或图片绝对路径' },
        max_shots: { type: 'number', description: '最多取证镜头数，默认 6' },
        max_hero_frames: { type: 'number', description: '附带高清关键帧数量，默认 1' },
        ollama_model: { type: 'string', description: '可选，指定本机已安装的 Ollama/本地视觉模型' },
        skip_local_vlm: { type: 'boolean', description: '为 true 时跳过本地 VLM，直接由物理取证 + DeepSeek 原生看图完成（最快）' },
        image_to_video: { type: 'boolean', description: '成片会使用实际参考首帧，需写成海螺 I2V 时传 true' },
        visual_notes: { type: 'string', description: '用户已确认的服装等画面事实，例如下装为黑色裤袜' },
        prompt_query: { type: 'string', description: '可选，已知的动作、镜头关键词，如「穿搭 拎衣摆 固定机位」' },
        duration_sec: { type: 'number', description: '静图转视频目标时长，默认 6 秒。视频逆向固定按原素材时长' },
        compact: { type: 'boolean', description: '默认 true，精简时间线与两张证据图；完整分析传 false' },
        timeout_sec: { type: 'number', description: '本地 VLM 超时秒数，默认 4（compact）或 90（详版）' },
      },
      multimodal: true,
      async execute(args, exec) {
        const isCompact = args.compact !== false
        const tSec = Number(args.timeout_sec ?? Math.min(defaultTimeoutSec, isCompact ? 4 : 90))
        const cliArgs = [
          '--media-path', args.media_path,
          '--work-dir', workDir,
          '--models-dir', modelsDir,
          '--max-shots', String(args.max_shots ?? 6),
          '--max-hero-frames', String(args.max_hero_frames ?? 1),
          '--ollama-url', ollamaUrl,
          '--ollama-model', args.ollama_model || defaultOllamaModel,
          '--timeout-sec', String(tSec),
        ]
        if (args.skip_local_vlm) cliArgs.push('--skip-local-vlm')
        if (!isCompact) cliArgs.push('--full')
        if (args.image_to_video) cliArgs.push('--image-to-video')
        if (args.visual_notes) cliArgs.push(`--visual-notes=${args.visual_notes}`)
        if (args.prompt_query) cliArgs.push(`--prompt-query=${args.prompt_query}`)
        if (args.duration_sec != null) cliArgs.push('--duration-sec', String(args.duration_sec))

        const res = await runPythonCli('pipeline', cliArgs, {
          config,
          timeoutMs: (tSec + 30) * 1000,
          signal: exec && exec.signal,
        })
        const maxImgs = isCompact ? 2 : 4
        const attached = await saveImagesToAttachments(ctx, res.attach_images || [], maxImgs)
        const promptContext = {
          prompt_mode: res.prompt_mode,
          prompt_duration_sec: res.prompt_duration_sec,
          prompt_references: res.prompt_references,
          next_step_hint: res.prompt_mode === 'image'
            ? '按证据写一段，只用服装、发型发饰、场景光影和镜头。'
            : '读 timeline_by_second、局部图和用户已确认的细节。按源片每 1–2 秒写到最后，详写肢体、眨眼视线眉唇、场景光影、机位运镜、方位幅度和衣料受力。默认唇轻合、表情微动，按眼嘴局部核对。中文约 240–480 字，正面和末尾否定句合在一个单段 text 块。',
        }
        const payload = isCompact
          ? {
              ok: true,
              physical_brief: res.physical_brief || res.physical,
              local_vlm: res.local_vlm,
              ...promptContext,
              evidence_elapsed_sec: res.elapsed_sec,
              ...(attached.images.length < 2 ? { evidence_paths: res.attach_images } : {}),
              attached_count: attached.images.length,
            }
          : {
              ok: true,
              physical: res.physical,
              ...promptContext,
              local_vlm: res.local_vlm,
              vqa_checklist: res.vqa_checklist,
              lexicon_hints: res.lexicon_hints,
              github_prompt_references: res.github_prompt_references,
              runninghub_advice: res.runninghub_advice,
              image_attachment_status: attached.note,
              attached_count: attached.images.length,
            }
        return {
          text: isCompact ? JSON.stringify(payload) : JSON.stringify(payload, null, 2),
          images: attached.images,
        }
      },
    },
    {
      name: 'vrev_verify_prompt',
      description: '【按需可选】将逆向草稿与物理实测数据做矛盾校验。日常快速逆向无需每次强制调用，仅在用户要求严格核验或复杂视频复刻时使用。',
      parameters: {
        prompt: { type: 'string', description: '单条待核对的草稿，传入即可直接使用单语言校验' },
        model: { type: 'string', description: 'hailuo_i2v、hailuo_t2v 或 hailuo_video_edit' },
        duration_sec: { type: 'number', description: '无源视频时的目标成片秒数，默认为 6' },
        allow_exaggerated_expression: { type: 'boolean', description: '用户明确要求大笑等夸张表情时传 true' },
        first_frame_pose: { type: 'string', description: '已知首帧姿态，如 seated' },
        physical: { type: 'object', required: true, description: '上一步 vrev_reverse_pipeline / vrev_extract_video 返回的 physical 对象' },
        image_prompt_zh: { type: 'string', description: '起草的中文首帧/生图提示词' },
        image_prompt_en: { type: 'string', description: '起草的英文首帧/生图提示词' },
        video_prompt_zh: { type: 'string', description: '可选的中文视频草稿，默认用 prompt 传一条即可' },
        video_prompt_en: { type: 'string', description: '可选的英文视频草稿，默认用 prompt 传一条即可' },
        negative_prompt: { type: 'string', description: '起草的负向提示词' },
      },
      multimodal: false,
      async execute(args, exec) {
        const res = await runPythonCli('verify-prompt', [], {
          config,
          stdinJson: args,
          timeoutMs: 30_000,
          signal: exec && exec.signal,
        })
        return JSON.stringify(res, null, 2)
      },
    },
    {
      name: 'vrev_compile_models',
      description: '【仅在用户明确要求“多模型版本”时调用！平时严禁自动调用】将逆向提示词同时编译为 Wan 2.2 / Hailuo / Kling / Flux 多套专属语法版本。',
      parameters: {
        physical: { type: 'object', required: true, description: 'vrev_reverse_pipeline 返回的 physical 对象' },
        image_prompt_zh: { type: 'string', required: true },
        image_prompt_en: { type: 'string', required: true },
        video_prompt_zh: { type: 'string' },
        video_prompt_en: { type: 'string' },
        negative_prompt: { type: 'string' },
      },
      multimodal: false,
      async execute(args, exec) {
        const res = await runPythonCli('compile-models', [], {
          config,
          stdinJson: args,
          timeoutMs: 30_000,
          signal: exec && exec.signal,
        })
        return JSON.stringify(res, null, 2)
      },
    },
    {
      name: 'vrev_save_result',
      description: '将最终通过自检门禁的分镜脚本、中英双语生图/视频提示词、负向词与双眼纠偏记录保存为本地 Markdown 与 JSON 文件。',
      parameters: {
        source_path: { type: 'string', required: true, description: '原视频或图片路径' },
        title: { type: 'string', description: '报告标题' },
        storyboard: { type: 'string', description: '逐镜分镜脚本 Markdown' },
        image_prompt_zh: { type: 'string', description: '中文首帧/生图提示词' },
        image_prompt_en: { type: 'string', description: '英文首帧/生图提示词' },
        video_prompt_zh: { type: 'string', description: '中文视频生成提示词' },
        video_prompt_en: { type: 'string', description: '英文视频生成提示词' },
        negative_prompt: { type: 'string', description: '负向提示词' },
        cross_check_notes: { type: 'string', description: '本地模型与 DeepSeek 视觉复核及自检纠偏记录' },
        markdown: { type: 'string', description: '可选，完整自定义 Markdown 正文（若传则优先使用）' },
        output_dir: { type: 'string', description: '可选，自定义保存目录' },
      },
      multimodal: false,
      async execute(args, exec) {
        const res = await runPythonCli('save', ['--output-dir', args.output_dir || outputDir], {
          config,
          stdinJson: args,
          timeoutMs: 30_000,
          signal: exec && exec.signal,
        })
        return JSON.stringify(res, null, 2)
      },
    },
  ]
}

export function apply(ctx, config = {}) {
  const defineToolRaw = loadDefineTool()

  for (const spec of buildToolSpecs(ctx, config)) {
    const sealedParams = {}
    for (const [k, v] of Object.entries(spec.parameters || {})) {
      sealedParams[k] = sealObjectSchemas(structuredClone(v))
    }
    const outputDef = spec.multimodal
      ? {
          schema: sealObjectSchemas(structuredClone(MULTIMODAL_OUTPUT_SCHEMA)),
          render: (_args, value) => renderMultimodalResult(value),
        }
      : {
          schema: { type: 'string' },
          render: (_args, value) => [{ type: 'text', text: String(value) }],
        }

    const tool = defineToolRaw({
      name: spec.name,
      description: spec.description,
      parameters: sealedParams,
      output: outputDef,
      execute: spec.execute,
    })
    ctx.tools.register({
      ...tool,
      parameters: { ...tool.parameters, additionalProperties: false },
    })
  }
}
