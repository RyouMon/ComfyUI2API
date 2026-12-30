import { test } from 'node:test'
import assert from 'node:assert/strict'
import type { GenerationModel, Mode } from '../src/lib/api.ts'
import type { ChatConfig, ChatMessage } from '../src/lib/chat-store.ts'
import { buildDirectUpscaleRequest, buildUpscaleSubmission, generationBody } from '../src/lib/chat-generation.ts'
import { submissionFromRequestDetail } from '../src/lib/request-restore.ts'
import { findVideoUpscaleModel, isVideoUpscaleModel, modelMediaAccept, reconcileGenerationConfig, validateGenerationMedia } from '../src/lib/generation-input.ts'

const textMode: Mode = { id: 'text', label: '文本生成', request_mode: 'text', images: 0, videos: 0, audios: 0 }
const refMode: Mode = { id: 'reference', label: '全能参考', request_mode: 'reference', images: 9, videos: 3, audios: 3, requires_visual: true }
const upscaleMode: Mode = { id: 'reference', label: '视频超分', request_mode: 'reference', images: 0, videos: 1, audios: 0, requires_visual: true }

const regularVideo: GenerationModel = {
  id: 'minimaxh3',
  name: 'MiniMax H3',
  enabled: true,
  context_ir_enabled: true,
  ir_llms: [{ id: 'local', name: '本地', model: 'llm', api_model_id: 'minimaxh3:ir:local' }],
  capabilities: {
    modes: [textMode, refMode],
    ratios: ['auto', '16:9', '9:16', '3:4'],
    resolutions: ['480P', '720P', '1080P', 'custom'],
    duration: { min: 1, max: 15, step: 1 },
    audio: { toggle: false, default: true, description: '' },
    defaults: { mode: 'text', ratio: '16:9', resolution: '480P', duration: 5 },
    custom_dimensions: { min: 32, max: 4096, step: 32 },
  },
}

const upscaleModel: GenerationModel = {
  id: 'minimax-h3-upscale-2k',
  name: 'MiniMax H3 · 超分 2K',
  enabled: true,
  context_ir_enabled: true,
  ir_llms: [{ id: 'local', name: '本地', model: 'llm', api_model_id: 'minimax-h3-upscale-2k:ir:local' }],
  config_json: {
    media_type: 'video',
    role: 'video_upscale',
    default_context_ir: false,
    max_input_duration: 6,
    ensure_audio_track: true,
    default_prompt: '<Video 1> is the exact reference video. Faithfully upscale to 2K.',
    parameters_schema: {
      type: 'object',
      properties: {
        steps: { type: 'string', enum: ['2', '3'], default: '2' },
        sharp_curve: { type: 'boolean', default: false },
        strength: { type: 'number', default: 1.0 },
      },
    },
  },
  capabilities: {
    modes: [upscaleMode],
    ratios: ['auto', '16:9', '9:16', '3:4'],
    resolutions: ['1080P', '2K', 'custom'],
    duration: { min: 1, max: 6, step: 1 },
    audio: { toggle: false, default: true, description: '默认保留输入视频原始音轨' },
    defaults: { mode: 'reference', ratio: 'auto', resolution: '2K', duration: 5 },
    custom_dimensions: { min: 32, max: 4096, step: 32 },
  },
}

test('identifies enabled video upscale model and restricts media picker to video/*', () => {
  assert.equal(isVideoUpscaleModel(regularVideo), false)
  assert.equal(isVideoUpscaleModel(upscaleModel), true)
  assert.equal(findVideoUpscaleModel([regularVideo, { ...upscaleModel, enabled: false }]), undefined)
  assert.equal(findVideoUpscaleModel([regularVideo, upscaleModel])?.id, 'minimax-h3-upscale-2k')
  assert.equal(modelMediaAccept(upscaleModel), 'video/*')
})

test('switching to upscale model defaults to direct mode and clears stale params on switch back', () => {
  const baseConfig: ChatConfig = {
    modelId: regularVideo.id,
    irProviderId: 'local',
    contextIR: true,
    modeId: 'text',
    ratio: '16:9',
    resolution: '720P',
    duration: 10,
    width: 1280,
    height: 720,
    audio: true,
  }
  const switched = reconcileGenerationConfig({ ...baseConfig, modelId: upscaleModel.id }, upscaleModel, regularVideo)
  assert.equal(switched.modelId, 'minimax-h3-upscale-2k')
  assert.equal(switched.modeId, 'reference')
  assert.equal(switched.resolution, '2K')
  assert.equal(switched.duration, 5)
  assert.equal(switched.contextIR, false)
  assert.equal(switched.parameters, undefined)

  const switchedBack = reconcileGenerationConfig(
    { ...switched, modelId: regularVideo.id, parameters: { steps: '3' }, promptOverride: 'custom' },
    regularVideo,
    upscaleModel,
  )
  assert.equal(switchedBack.contextIR, true)
  assert.equal(switchedBack.parameters, undefined)
  assert.equal(switchedBack.promptOverride, undefined)
  assert.equal(switchedBack.resolution, '480P')
})

test('validateGenerationMedia enforces single-video input for upscale model', () => {
  assert.equal(validateGenerationMedia(upscaleModel, 'reference', []), '请添加需要超分的视频。')
  assert.match(validateGenerationMedia(upscaleModel, 'reference', [{ kind: 'image', name: 'a.png', size: 100 }])!, /不支持图片素材/)
  assert.match(validateGenerationMedia(upscaleModel, 'reference', [
    { kind: 'video', name: 'a.mp4', size: 100 },
    { kind: 'video', name: 'b.mp4', size: 100 },
  ])!, /最多支持 1 个视频/)
  assert.equal(validateGenerationMedia(upscaleModel, 'reference', [{ kind: 'video', name: 'a.mp4', size: 100 }]), undefined)
})

test('one-click buildUpscaleSubmission builds direct 2K request referencing gateway output URL', () => {
  const { user, assistant, config } = buildUpscaleSubmission({
    threadId: 'chat_1',
    sourceVideoUrl: '/v1/tasks/tsk_src/outputs/output-1',
    sourceVideoName: 'tsk_src-output-1.mp4',
    sourceTaskId: 'tsk_src',
    model: upscaleModel,
    parameters: { steps: '2', sharp_curve: false },
  })
  assert.equal(user.role, 'user')
  assert.equal(user.content[0].text, '超分至 2K（原画保真）')
  assert.equal(assistant.metadata.custom.requestConfig?.extraMetadata?.action, 'upscale_2k')
  assert.equal(assistant.metadata.custom.requestConfig?.extraMetadata?.source_task_id, 'tsk_src')

  const body = generationBody(user, config, [regularVideo, upscaleModel], 50_000_000) as any
  assert.equal(body.model, 'minimax-h3-upscale-2k')
  assert.equal(body.context_ir, false)
  assert.equal(body.ratio, 'auto')
  assert.equal(body.resolution, '2K')
  assert.deepEqual(body.parameters, { steps: '2', sharp_curve: false })
  assert.equal(body.metadata.action, 'upscale_2k')
  assert.equal(body.metadata.source_task_id, 'tsk_src')
  assert.equal(body.content[0].text, '<Video 1> is the exact reference video. Faithfully upscale to 2K.')
  assert.equal(body.content[1].type, 'video_url')
  assert.equal(body.content[1].role, 'reference_video')
  assert.equal(body.content[1].video_url.url, '/v1/tasks/tsk_src/outputs/output-1')
})

test('manual local video upload with empty prompt uses upscale model default_prompt and filters unknown params', () => {
  const user: ChatMessage = {
    id: 'msg_local',
    threadId: 'chat_2',
    role: 'user',
    createdAt: '2026-12-06T10:00:00Z',
    content: [],
    attachments: [{
      id: 'att_1',
      type: 'file',
      name: 'old_clip.mp4',
      contentType: 'video/mp4',
      status: { type: 'complete' },
      content: [{ type: 'file', data: 'data:video/mp4;base64,AAAA', mimeType: 'video/mp4', filename: 'old_clip.mp4' }],
    }],
    metadata: { custom: {} },
  }
  const config: ChatConfig = {
    modelId: upscaleModel.id,
    contextIR: false,
    modeId: 'reference',
    ratio: 'auto',
    resolution: '2K',
    duration: 5,
    width: 2560,
    height: 1440,
    audio: true,
    parameters: { steps: '3', unknown_key: 'ignored' },
  }
  const body = generationBody(user, config, [upscaleModel], 50_000_000) as any
  assert.equal(body.content[0].text, '<Video 1> is the exact reference video. Faithfully upscale to 2K.')
  assert.deepEqual(body.parameters, { steps: '3' })
})

test('buildDirectUpscaleRequest builds RequestLogs POST payload with origin-resolved video URL and metadata', () => {
  const { body, idempotencyKey, resolution } = buildDirectUpscaleRequest({
    sourceVideoUrl: '/v1/tasks/tsk_hist/outputs/output-1',
    sourceVideoName: 'tsk_hist-output-1.mp4',
    sourceTaskId: 'tsk_hist',
    model: upscaleModel,
    parameters: { steps: '3', sharp_curve: true, ignored: 123 },
    clientId: 'comfyui2api-logs',
    origin: 'http://127.0.0.1:18889',
  })
  assert.equal(resolution, '2K')
  assert.match(idempotencyKey, /^upscale_/)
  assert.equal(body.model, 'minimax-h3-upscale-2k')
  assert.equal(body.context_ir, false)
  assert.equal(body.ratio, 'auto')
  assert.equal(body.resolution, '2K')
  assert.deepEqual(body.parameters, { steps: '3', sharp_curve: true })
  assert.deepEqual(body.metadata, {
    client_id: 'comfyui2api-logs',
    action: 'upscale_2k',
    source_task_id: 'tsk_hist',
  })
  const content = body.content as any[]
  assert.equal(content[0].text, '<Video 1> is the exact reference video. Faithfully upscale to 2K.')
  assert.equal(content[1].type, 'video_url')
  assert.equal(content[1].video_url.url, 'http://127.0.0.1:18889/v1/tasks/tsk_hist/outputs/output-1')
})

test('submissionFromRequestDetail restores original video prompt, auto ratio, IR mode, session, and attachments', () => {
  const restored = submissionFromRequestDetail({
    id: 'req_1',
    model_id: 'minimaxh3:ir:local',
    mode: 'context-ir',
    input: {
      model: 'minimaxh3:ir:local',
      context_ir: true,
      ratio: 'auto',
      resolution: '720P',
      duration: 5,
      refresh_media_understanding: true,
      metadata: { session_id: 'chat_origin' },
      content: [
        { type: 'text', text: '蓝发少女在雨中回眸微笑' },
        { type: 'image_url', image_url: { url: 'http://example/img.png', name: 'hero.png' }, role: 'reference_image' },
      ],
    },
    normalized: {
      base_model_id: 'minimaxh3',
      requested_ratio: 'auto',
      ratio: '3:4',
      resolution: '720P',
      generation_mode: 'reference',
    },
    final_fields: {
      prompt: 'Rewritten long English IR prompt that should NOT replace original user prompt',
      ratio: '3:4',
      resolution: '720P',
      seconds: 5,
    },
    media: [
      { id: 'in-1', kind: 'image', index: 1, role: 'reference', name: 'hero.png', mime_type: 'image/png', url: '/v1/tasks/tsk_1/inputs/in-1' },
    ],
  }, [regularVideo, upscaleModel])

  assert.equal(restored.modelAvailable, true)
  assert.equal(restored.prompt, '蓝发少女在雨中回眸微笑')
  assert.equal(restored.sessionId, 'chat_origin')
  assert.equal(restored.missingMediaCount, 0)
  assert.equal(restored.config.modelId, 'minimaxh3')
  assert.equal(restored.config.irProviderId, 'local')
  assert.equal(restored.config.contextIR, true)
  assert.equal(restored.config.refreshMediaUnderstanding, true)
  assert.equal(restored.config.modeId, 'reference')
  assert.equal(restored.config.ratio, 'auto')
  assert.equal(restored.config.resolution, '720P')
  assert.equal(restored.config.duration, 5)
  assert.equal(restored.attachments.length, 1)
  assert.equal(restored.attachments[0].name, 'hero.png')
})

test('submissionFromRequestDetail restores 2K upscale parameters, image options, and flags unavailable models or missing media', () => {
  const restoredUpscale = submissionFromRequestDetail({
    id: 'req_up',
    model_id: 'minimax-h3-upscale-2k',
    mode: 'direct',
    input: {
      model: 'minimax-h3-upscale-2k',
      context_ir: false,
      ratio: 'auto',
      resolution: '2K',
      parameters: { steps: '3', sharp_curve: true, ignored: 'x' },
      metadata: { action: 'upscale_2k' },
      content: [
        { type: 'text', text: '<Video 1> is the exact reference video. Faithfully upscale to 2K.' },
      ],
    },
    media: [
      { id: 'v-1', kind: 'video', index: 1, role: 'reference', name: 'clip.mp4', mime_type: 'video/mp4', url: '/v1/tasks/tsk_up/inputs/v-1' },
    ],
  }, [regularVideo, upscaleModel])

  assert.equal(restoredUpscale.modelAvailable, true)
  assert.equal(restoredUpscale.prompt, '')
  assert.equal(restoredUpscale.config.contextIR, false)
  assert.equal(restoredUpscale.config.resolution, '2K')
  assert.deepEqual(restoredUpscale.config.parameters, { steps: '3', sharp_curve: true })

  const restoredMissing = submissionFromRequestDetail({
    id: 'req_old',
    model_id: 'removed-image-model',
    mode: 'direct',
    input: {
      model: 'removed-image-model',
      prompt: 'neon street',
      negative_prompt: 'blurry',
      n: 3,
      output_format: 'webp',
      resolution: '1MP',
      ratio: '16:9',
    },
    media: [
      { id: 'img-1', kind: 'image', index: 1, role: 'reference', name: 'gone.png', mime_type: 'image/png', url: null },
    ],
  }, [regularVideo, upscaleModel])

  assert.equal(restoredMissing.modelAvailable, false)
  assert.equal(restoredMissing.requestedModelId, 'removed-image-model')
  assert.equal(restoredMissing.missingMediaCount, 1)
  assert.equal(restoredMissing.prompt, 'neon street')
  assert.equal(restoredMissing.config.negativePrompt, 'blurry')
  assert.equal(restoredMissing.config.n, 3)
  assert.equal(restoredMissing.config.outputFormat, 'webp')
})
