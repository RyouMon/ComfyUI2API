import assert from 'node:assert/strict'
import { test } from 'node:test'
import { buildModelSavePayload } from '../src/lib/model-editor-config.ts'

const model = {
  id: 'demo', name: 'Demo', comfyui_instance_id: 'gpu',
  workflows: [{ id: 'main', path: 'workflow.json' }],
  config_json: { guide_id: 'guide', default_context_ir: false },
}

test('editing a direct model keeps IR off and its saved provider selection without requiring a guide', () => {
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

test('an enabled model keeps the ordered providers independently of its default request setting', () => {
  const edited = buildModelSavePayload({
    ...model, context_ir_enabled: true, ir_provider_id: 'b', ir_provider_ids: ['b', 'a'],
  })
  assert.equal(edited.context_ir_enabled, true)
  assert.equal(edited.ir_use_all, false)
  assert.deepEqual(edited.ir_provider_ids, ['b', 'a'])
  assert.deepEqual(edited.config_json, model.config_json)
})

test('a legacy selection of one provider does not turn into all providers', () => {
  const edited = buildModelSavePayload({ ...model, context_ir_enabled: true, ir_provider_id: 'single' })
  assert.equal(edited.ir_use_all, false)
  assert.deepEqual(edited.ir_provider_ids, ['single'])
})

test('a restored draft cannot re-enable IR or replace the saved provider list', () => {
  const draft = { ...model, context_ir_enabled: true, ir_provider_ids: ['stale'], ir_use_all: true }
  const saved = { id: model.id, context_ir_enabled: false, ir_provider_ids: ['local', 'online'] }
  const payload = buildModelSavePayload(draft, saved)
  for (const field of ['context_ir_enabled','ir_use_all','ir_provider_id','ir_provider_ids','ir_provider_ids_json']) {
    assert.equal(field in payload, false)
  }
  const snapshot = { ...draft, updated_at: 'original' }
  assert.equal(buildModelSavePayload(snapshot,{...saved,updated_at:'newer'}).if_updated_at,'original')
})

test('a new model defaults to all providers and requires a guide while IR is enabled', () => {
  const draft = { ...model, ir_provider_ids: [] }
  const payload = buildModelSavePayload(draft)
  assert.equal(payload.context_ir_enabled, true)
  assert.equal(payload.ir_use_all, true)
  assert.deepEqual(payload.ir_provider_ids, [])
  assert.throws(() => buildModelSavePayload({ ...draft, config_json: {} }), /模型指南/)
})

test('saving omits blank workflow tokens, keeps explicit legacy credentials and leaves the draft intact', () => {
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
