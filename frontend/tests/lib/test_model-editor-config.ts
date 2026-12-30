import assert from 'node:assert/strict'
import { test } from 'node:test'
import { buildModelSavePayload } from '../../src/lib/model-editor-config.ts'

const model = {
  id: 'demo', name: 'Demo', comfyui_instance_id: 'gpu',
  workflows: [{ id: 'main', path: 'workflow.json' }],
  config_json: { guide_id: 'guide', default_context_ir: false },
}

test('test_should_retain_providers_when_ir_is_disabled', () => {
  const edited = buildModelSavePayload({
    ...model, name: 'Renamed', config_json: {}, context_ir_enabled: false,
    ir_provider_ids: ['secondary', 'primary'],
  })
  assert.equal(edited.name, 'Renamed')
  assert.equal(edited.context_ir_enabled, false)
  assert.equal(edited.ir_use_all, false)
  assert.deepEqual(edited.ir_provider_ids, ['secondary', 'primary'])
  assert.deepEqual(edited.config_json, {})
})

test('test_should_preserve_order_when_default_is_direct', () => {
  const edited = buildModelSavePayload({
    ...model, context_ir_enabled: true, ir_provider_id: 'b', ir_provider_ids: ['b', 'a'],
  })
  assert.equal(edited.context_ir_enabled, true)
  assert.equal(edited.ir_use_all, false)
  assert.deepEqual(edited.ir_provider_ids, ['b', 'a'])
  assert.deepEqual(edited.config_json, model.config_json)
})

test('test_should_keep_scope_when_legacy_provider_is_set', () => {
  const edited = buildModelSavePayload({ ...model, context_ir_enabled: true, ir_provider_id: 'single' })
  assert.equal(edited.ir_use_all, false)
  assert.deepEqual(edited.ir_provider_ids, ['single'])
})

test('test_should_ignore_ir_overrides_when_restoring_draft', () => {
  const draft = { ...model, context_ir_enabled: true, ir_provider_ids: ['stale'], ir_use_all: true }
  const saved = { id: model.id, context_ir_enabled: false, ir_provider_ids: ['local', 'online'] }
  const payload = buildModelSavePayload(draft, saved)
  for (const field of ['context_ir_enabled','ir_use_all','ir_provider_id','ir_provider_ids','ir_provider_ids_json']) {
    assert.equal(field in payload, false)
  }
  const snapshot = { ...draft, updated_at: 'original' }
  assert.equal(buildModelSavePayload(snapshot,{...saved,updated_at:'newer'}).if_updated_at,'original')
})

test('test_should_require_guide_when_creating_ir_model', () => {
  const draft = { ...model, ir_provider_ids: [] }
  const payload = buildModelSavePayload(draft)
  assert.equal(payload.context_ir_enabled, true)
  assert.equal(payload.ir_use_all, true)
  assert.deepEqual(payload.ir_provider_ids, [])
  assert.throws(() => buildModelSavePayload({ ...draft, config_json: {} }), /模型指南/)
})

test('test_should_omit_blank_secrets_when_saving_workflows', () => {
  const workflows_json = [
    { id: 'first', path: 'one.json', comfyui_token: '' },
    { id: 'second', path: 'two.json', comfyui_token: 'legacy-fixture' },
  ]
  const draft = { ...model, workflows: undefined, workflows_json }
  const original = structuredClone(draft)
  const payload = buildModelSavePayload(draft)
  assert.deepEqual(payload.workflows_json, [{ id: 'first', path: 'one.json' }, workflows_json[1]])
  assert.deepEqual(draft, original)
})
