import { test } from 'node:test'
import assert from 'node:assert/strict'
import { regularVideo, upscaleModel } from '../support/models.ts'
import type { ChatConfig, ChatMessage } from '../../src/lib/chat-store.ts'
import { buildDirectUpscaleRequest, buildUpscaleSubmission, generationBody } from '../../src/lib/chat-generation.ts'
import { findVideoUpscaleModel, isVideoUpscaleModel, modelMediaAccept, reconcileGenerationConfig, validateGenerationMedia } from '../../src/lib/generation-input.ts'
test('test_should_restrict_inputs_when_upscaling', () => {
  assert.equal(isVideoUpscaleModel(regularVideo), false)
  assert.equal(isVideoUpscaleModel(upscaleModel), true)
  assert.equal(findVideoUpscaleModel([regularVideo, { ...upscaleModel, enabled: false }]), undefined)
  assert.equal(findVideoUpscaleModel([regularVideo, upscaleModel])?.id, 'minimax-h3-upscale-2k')
  assert.equal(modelMediaAccept(upscaleModel), 'video/*')
})

test('test_should_reset_parameters_when_leaving_upscale', () => {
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

test('test_should_require_one_video_when_upscaling', () => {
  assert.equal(validateGenerationMedia(upscaleModel, 'reference', []), '请添加需要超分的视频。')
  assert.match(validateGenerationMedia(upscaleModel, 'reference', [{ kind: 'image', name: 'a.png', size: 100 }])!, /不支持图片素材/)
  assert.match(validateGenerationMedia(upscaleModel, 'reference', [
    { kind: 'video', name: 'a.mp4', size: 100 },
    { kind: 'video', name: 'b.mp4', size: 100 },
  ])!, /最多支持 1 个视频/)
  assert.equal(validateGenerationMedia(upscaleModel, 'reference', [{ kind: 'video', name: 'a.mp4', size: 100 }]), undefined)
})

test('test_should_reference_gateway_output_when_creating_upscale', () => {
  const { user, assistant, config } = buildUpscaleSubmission({
    threadId: 'chat_1',
    sourceVideoUrl: '/v1/tasks/tsk_src/outputs/output-1',
    sourceVideoName: 'tsk_src-output-1.mp4',
    sourceTaskId: 'tsk_src',
    model: upscaleModel,
    parameters: { steps: '2', sharp_curve: false },
  })
  assert.equal(user.role, 'user')
  assert.equal(user.content[0].text, '超分至 2K（2 步 · 不锐化）')
  assert.equal(assistant.metadata.custom.requestConfig?.extraMetadata?.action, 'upscale_2k')
  assert.equal(assistant.metadata.custom.requestConfig?.extraMetadata?.source_task_id, 'tsk_src')

  const body = generationBody(user, config, [regularVideo, upscaleModel], 50_000_000) as any
  assert.equal(body.model, 'minimax-h3-upscale-2k')
  assert.equal(body.context_ir, false)
  assert.equal(body.ratio, 'auto')
  assert.equal(body.resolution, '2K')
  assert.equal('generate_audio' in body, false)
  assert.deepEqual(body.parameters, { steps: '2', sharp_curve: false })
  assert.equal(body.metadata.action, 'upscale_2k')
  assert.equal(body.metadata.source_task_id, 'tsk_src')
  assert.equal(body.content[0].text, '<Video 1> is the exact reference video. Faithfully upscale to 2K.')
  assert.equal(body.content[1].type, 'video_url')
  assert.equal(body.content[1].role, 'reference_video')
  assert.equal(body.content[1].video_url.url, '/v1/tasks/tsk_src/outputs/output-1')
})

test('test_should_use_default_prompt_when_video_prompt_empty', () => {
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
    parameters: { steps: '3', unknown_key: 'ignored' },
  }
  const body = generationBody(user, config, [upscaleModel], 50_000_000) as any
  assert.equal(body.content[0].text, '<Video 1> is the exact reference video. Faithfully upscale to 2K.')
  assert.deepEqual(body.parameters, { steps: '3' })
})

test('test_should_resolve_origin_when_upscaling_from_logs', () => {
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
  assert.equal('generate_audio' in body, false)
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
