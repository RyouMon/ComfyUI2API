import { test } from 'node:test'
import assert from 'node:assert/strict'
import { regularVideo, upscaleModel } from '../support/models.ts'
import { submissionFromRequestDetail } from '../../src/lib/request-restore.ts'
test('test_should_restore_inputs_when_reopening_video', () => {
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

test('test_should_restore_options_when_model_or_media_is_missing', () => {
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
