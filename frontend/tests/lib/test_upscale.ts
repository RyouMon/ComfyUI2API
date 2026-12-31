import assert from 'node:assert/strict'
import { test } from 'node:test'
import { regularVideo, upscaleModel } from '../support/models.ts'
import { currentStrategy, upscaleStrategies, upscaleTargets, withDefaultStrategy } from '../../src/lib/upscale.ts'
import { buildDirectUpscaleRequest, buildUpscaleSubmission, generationBody } from '../../src/lib/chat-generation.ts'

test('test_should_select_only_usable_schemes_when_opening_a_video_result', () => {
  const targets = upscaleTargets([regularVideo, upscaleModel, { ...upscaleModel, enabled: false }, { ...upscaleModel, capabilities: undefined }])
  assert.equal(targets.length, 1)
  assert.deepEqual(targets[0].resolutions, ['1080P', '2K'])
  assert.equal(targets[0].strategy, 'fidelity')
  assert.deepEqual(upscaleStrategies({}), [])
  assert.deepEqual(upscaleStrategies({ parameters_schema: { properties: { steps: { enum: ['3'] }, sharp_curve: { type: 'boolean' } } } }), [])
  assert.equal(currentStrategy(upscaleModel.config_json, { steps: '2', sharp_curve: true }), undefined)
})

test('test_should_use_the_same_strategy_when_submitting_from_chat_and_logs', () => {
  const config = withDefaultStrategy(upscaleModel.config_json!, 'realistic')
  const model = { ...upscaleModel, config_json: config }
  const target = upscaleTargets([model])[0]
  assert.equal(currentStrategy(upscaleModel.config_json)?.value, 'fidelity')
  assert.equal(target.strategy, 'realistic')
  const options = {
    model, sourceTaskId: 'old', sourceVideoUrl: 'https://gateway.test/result.mp4',
    sourceVideoName: 'source.mp4', resolution: '1080P', parameters: target.strategies[1].parameters,
  }
  const submission = buildUpscaleSubmission({ ...options, threadId: 'demo' })
  const message = generationBody(submission.user, submission.config, [model], 1000000) as any
  const { body } = buildDirectUpscaleRequest(options)
  assert.match(JSON.stringify(submission.user.content), /1080P（3 步 · 增强锐度）/)
  for (const request of [message, body]) {
    assert.equal(request.resolution, '1080P')
    assert.equal(request.metadata.source_task_id, 'old')
    assert.deepEqual(request.parameters, { steps: '3', sharp_curve: true })
  }
})

test('test_should_use_the_selected_resolution_when_the_upscale_prompt_is_empty', () => {
  const model = { ...upscaleModel, config_json: { ...upscaleModel.config_json, default_prompt: '' } }
  const options = { model, sourceVideoUrl: 'https://gateway.test/result.mp4', sourceVideoName: 'source.mp4', resolution: '1080P' }
  const submission = buildUpscaleSubmission({ ...options, threadId: 'demo' })
  const message = generationBody(submission.user, submission.config, [model], 1000000) as any
  const { body } = buildDirectUpscaleRequest(options)
  assert.match(message.content[0].text, /1080P/)
  assert.deepEqual(message.content, body.content)
})

test('test_should_keep_workflow_names_when_several_comfyui_workflows_are_enabled', () => {
  const plans = upscaleTargets(['ComfyUI 本地', 'Open H3', '动画增强'].map((name, i) => ({ ...upscaleModel, id: String(i), name })))
  assert.deepEqual(plans.map((plan) => plan.name), ['ComfyUI 本地', 'Open H3', '动画增强'])
  assert.deepEqual(plans.map((plan) => plan.id), ['0', '1', '2'])
})
