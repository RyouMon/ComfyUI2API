import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load } from '../../support/view.ts'

test('test_should_select_instance_when_only_one_is_enabled', async () => {
  const { newModel } = await load('features/models/model-defaults.ts')
  const active = { id: 'active', enabled: true }
  const inactive = { id: 'off', enabled: false }
  assert.equal(newModel([inactive, active]).comfyui_instance_id, 'active')
  assert.equal(newModel([active, { ...active, id: 'another' }]).comfyui_instance_id, '')
})

test('test_should_drop_workflow_fields_when_selecting_a_tela_backend', async () => {
  const { newModel, selectBackend } = await load('features/models/model-defaults.ts')
  const { buildModelSavePayload } = await load('lib/model-editor-config.ts')
  const node = { id: 'gpu', enabled: true, kind: 'tela' }
  const original = { ...newModel([]), id: 'example', name: 'Example' }
  const current = { ...original, ...selectBackend(original, node) }
  assert.equal(current.config_json.generation.negative_prompt, false)
  assert.throws(() => buildModelSavePayload(current), /权重/)
  current.plans[0].upstream_model = 'image.safetensors'
  const payload = buildModelSavePayload(current)
  assert.equal(payload.plans[0].backend_id, 'gpu')
  assert.equal(payload.context_ir_enabled, false)
  assert.equal('workflows_json' in payload, false)
  assert.equal('comfyui_instance_id' in payload, false)
  const saved = buildModelSavePayload(current, { ...current, updated_at: 'timestamp' })
  assert.equal(saved.if_updated_at, 'timestamp')
  assert.equal('id' in saved, false)
})

test('test_should_use_a_blank_comfyui_canvas_when_creating_a_custom_upscale_workflow', async () => {
  const { newUpscaleWorkflow } = await load('features/models/model-defaults.ts')
  const workflow = newUpscaleWorkflow([{ id: 't', kind: 'tela', enabled: true }, { id: 'c', kind: 'comfyui', enabled: true }])
  assert.equal(workflow.comfyui_instance_id, 'c')
  assert.equal(workflow.config_json.role, 'video_upscale')
  assert.deepEqual(workflow.config_json.generation.modes, ['reference'])
  assert.equal(workflow.workflows[0].api_json, '')
  assert.equal(workflow.config_json.parameters_schema, undefined)
})
