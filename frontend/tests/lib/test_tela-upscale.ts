import assert from 'node:assert/strict'
import test from 'node:test'
import { latentPresets, nativeAction, nativeChoices, sourceModel, telaVideoPlan, videoSourceId } from '../../src/lib/tela-upscale.ts'
import { generationBody, buildDirectUpscaleRequest, buildUpscaleSubmission } from '../../src/lib/chat-generation.ts'
import { configDefaults } from '../../src/lib/generation-input.ts'
import { submissionFromRequestDetail } from '../../src/lib/request-restore.ts'
import { regularVideo } from '../support/models.ts'

const plan = { kind: 'tela', backend_id: 't1', upscaler: 'relayvsr_x4_int8_convrot.safetensors:x4' }
const tela = { ...regularVideo, id: 'h3/tela', plans: [plan] }

test('test_should_resolve_the_source_backend_when_opening_video_results', () => {
  const id = videoSourceId({ model_id: 'old', normalized: { base_model_id: tela.id } })
  const models = [regularVideo, tela]
  const action = nativeAction(sourceModel(models, id))
  assert.equal(action?.upscaler, 'RelayVSR x4')
  assert.equal(action?.href, '#models/edit/h3%2Ftela?tab=workflows')
  assert.equal(nativeAction(regularVideo), undefined)
  assert.equal(telaVideoPlan({ ...tela, config_json: { media_type: 'image' } }), undefined)
})

test('test_should_offer_only_configured_native_methods_when_using_tela', () => {
  assert.deepEqual(nativeChoices({}).map((item) => item.value), ['off'])
  assert.deepEqual(nativeChoices(plan).map((item) => item.value), ['off', 'upscaler'])
  assert.deepEqual(nativeChoices({ ...plan, latent_upscaler: 'h3.safetensors:6+2:x2' }).map((item) => item.value),
    ['off', 'upscaler', 'latent-upscaler'])
})

test('test_should_omit_generator_fields_when_submitting_existing_videos_from_chat_or_logs', () => {
  const options = { model: tela, sourceTaskId: 'task', sourceVideoUrl: 'http://localhost/clip.mp4', sourceVideoName: 'clip.mp4' }
  const submission = buildUpscaleSubmission({ ...options, threadId: 'chat' })
  const fromChat = generationBody(submission.user, submission.config, [tela], 100000) as any
  const direct = buildDirectUpscaleRequest(options)
  for (const body of [fromChat, direct.body]) {
    assert.deepEqual(Object.keys(body).sort(), ['content', 'context_ir', 'metadata', 'model', 'parameters'])
    assert.deepEqual(body.parameters, { tela_upscale: 'standalone' })
    assert.equal(body.metadata.action, 'tela_upscale')
    assert.equal(body.metadata.source_task_id, 'task')
    assert.equal(body.context_ir, false)
    assert.equal(body.model, tela.id)
    assert.equal(body.content[1].video_url.url, options.sourceVideoUrl)
    assert.equal(body.content[1].role, 'reference_video')
  }
  assert.equal(direct.resolution, 'x4')
  const restored = submissionFromRequestDetail({ input: fromChat }, [tela])
  assert.equal(restored.config.parameters?.tela_upscale, 'standalone')
  assert.equal(restored.config.resolution, 'x4')
  assert.equal(restored.prompt, '')
  const removed = { ...tela, plans: [{ ...plan, upscaler: undefined }] }
  assert.equal(submissionFromRequestDetail({ input: fromChat }, [removed]).modelAvailable, false)
  assert.throws(() => generationBody(submission.user, submission.config, [removed], 100000), /Upscaler/)
  assert.throws(() => generationBody({ ...submission.user, attachments: [] }, submission.config, [tela], 100000), /视频/)
})

test('test_should_apply_or_override_model_defaults_when_generating_with_tela', () => {
  const model = { ...tela, plans: [{ ...plan, latent_upscaler: 'h3.safetensors:6+2:x2', default_upscale: 'upscaler' }] }
  const user = { content: [{ type: 'text', text: 'a fox' }] } as any
  const send = (parameters?: any) => generationBody(user, { ...configDefaults(model), parameters }, [model], 100000) as any
  assert.deepEqual(send().parameters, { tela_upscale: 'upscaler' })
  assert.deepEqual(send({ tela_upscale: 'off' }).parameters, { tela_upscale: 'off' })
  assert.deepEqual(send({ tela_upscale: 'latent-upscaler', steps: '3' }).parameters, { tela_upscale: 'latent-upscaler' })
  assert.throws(() => send({ tela_upscale: 'unknown' }), /不可用/)
})

test('test_should_offer_step_splits_only_when_all_sampling_profiles_match', () => {
  const weight = 'minimax_h3_latent_upscaler_3d_conv_v1_bf16.safetensors'
  const options = latentPresets({ silent: { steps: 25 }, audio: { steps: 25 } })
  assert.deepEqual(options.map((item) => item.value), [weight + ':x2', weight + ':23+2:x2'])
  assert.equal(options[1].label, 'MiniMax H3 x2 · 23 + 2 步')
  assert.equal(latentPresets({ short: { steps: 8 } })[1].value, weight + ':6+2:x2')
  assert.equal(latentPresets({ short: { steps: 2 } })[1].value, weight + ':1+1:x2')
  for (const profiles of [{}, { a: {} }, { a: { steps: 1 } }, { a: { steps: 25 }, b: { steps: 8 } }]) {
    assert.deepEqual(latentPresets(profiles).map((item) => item.value), [weight + ':x2'])
  }
})
