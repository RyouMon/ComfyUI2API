import { test } from 'node:test'
import assert from 'node:assert/strict'
import {
  buildProviderSaveRequest,
  buildProviderTestPayload,
  normalizeProviderModels,
  providerEditorFields,
  providerModelsForSave,
  validateProviderModels,
} from '../src/lib/provider-models.ts'

test('adding an empty provider model keeps the editor row visible', () => {
  const models = normalizeProviderModels([
    { model: 'existing-model', name: '现有模型' },
    { model: '', name: '' },
  ])

  assert.deepEqual(models, [
    { model: 'existing-model', name: '现有模型' },
    { model: '', name: '' },
  ])
})

test('only fully blank extra provider rows may be omitted on save', () => {
  const valid = { model: 'model-a', name: 'A' }
  const blank = { model: '   ', name: '' }
  assert.equal(validateProviderModels([blank])?.index, 0)
  assert.equal(validateProviderModels([valid, blank]), null)
  for (const patch of [{ name: 'Model B' }, { max_tokens: 128 }, { context_length: 2048 }]) {
    const issue = validateProviderModels([valid, { ...blank, ...patch }])
    assert.equal(issue?.index, 1)
    assert.match(issue!.message, /第 2 行的模型 ID/)
  }
})

test('duplicate model IDs are checked after trimming and point to the first model row', () => {
  const models = normalizeProviderModels([' model-a', 'Model-A', 'model-a '])
  const issue = validateProviderModels(models)
  assert.equal(issue?.index, 2)
  assert.match(issue!.message, /第 1 行重复/)
  assert.equal(validateProviderModels(models.slice(0, 2)), null)
})

test('saving and testing both use edited provider rows, overriding the old default and mirrored models', () => {
  const current = {
    id: 'renamed', _savedId: 'existing', model: 'original', models: ['model-a', 'model-b'],
    config_json: { models: ['original'], tls_verify: false },
  }
  const models = providerModelsForSave(providerEditorFields(current).models)
  const save = buildProviderSaveRequest(current, models)
  const test = buildProviderTestPayload(current, models)
  assert.equal(save.targetId, 'existing')
  assert.equal(test.id, 'existing')
  for (const payload of [save.payload, test]) {
    assert.equal(payload.model, 'model-a')
    assert.deepEqual(payload.config_json, { models, tls_verify: false })
  }
})

test('clearing optional fields and restoring defaults matches the initial provider editor state', () => {
  const initial = { id: 'provider', api_key_configured: true, model: 'model-a' }
  const models = [{ model: 'model-a', name: 'model-a' }]
  const restored = { ...initial, api_key: '', enabled: true, models, config_json: { models, proxy_url: '', tls_verify: true } }
  assert.deepEqual(providerEditorFields(initial), providerEditorFields(restored))
  for (const change of [
    { id: 'renamed' }, { api_key: 'changed' }, { config_json: { tls_verify: false } },
    { config_json: { proxy_url: 'http://localhost:7890' } }, { models: [...models, { name: 'incomplete' }] },
  ]) {
    assert.notDeepEqual(providerEditorFields(initial), providerEditorFields({ ...restored, ...change }))
  }
})

test('provider model text is preserved while editing and normalized only for save', () => {
  const models = normalizeProviderModels([
    { model: ' model-a ', name: ' New name ' },
    { model: '   ', name: '未填写 ID' },
    { model: 'model-b', name: '' },
  ])

  assert.deepEqual(models, [
    { model: ' model-a ', name: ' New name ' },
    { model: '   ', name: '未填写 ID' },
    { model: 'model-b', name: '' },
  ])
  assert.deepEqual(providerModelsForSave(models), [
    { model: 'model-a', name: 'New name' },
    { model: 'model-b', name: 'model-b' },
  ])
})

test('model limits are preserved and normalized for save', () => {
  const models = normalizeProviderModels([
    { model: 'deepseek-chat', name: 'DeepSeek Chat', max_tokens: 8192, context_length: 32768 },
    { model: 'legacy-model', name: 'Legacy', max_tokens: 0, context_length: 'not-a-number' },
  ])

  assert.deepEqual(providerModelsForSave(models), [
    { model: 'deepseek-chat', name: 'DeepSeek Chat', max_tokens: 8192, context_length: 32768 },
    { model: 'legacy-model', name: 'Legacy' },
  ])
})

test('creating a new provider with a custom ID uses POST instead of PATCH', () => {
  const models = providerModelsForSave([{ model: 'qwen4-35b-a3b', name: 'Qwen4 35B' }])
  const request = buildProviderSaveRequest(
    {
      id: ' mbp-m5max-localai ',
      _savedId: '',
      name: 'MacBook Pro M5 Max',
      base_url: 'http://100.69.95.109:14000/v1',
      api_key: '',
      config_json: {},
    },
    models,
  )

  assert.equal(request.method, 'POST')
  assert.equal(request.targetId, undefined)
  assert.equal(request.payload.id, 'mbp-m5max-localai')
  assert.equal('_savedId' in request.payload, false)
})

test('renaming an existing provider sends PATCH to original ID and preserves secret lookup for test', () => {
  const models = providerModelsForSave([{ model: 'qwen4-35b-a3b', name: 'Qwen4 35B' }])
  const current = {
    id: 'mbp-m5max-localai',
    _savedId: 'huihui-27b-q4',
    name: 'MacBook Pro M5 Max',
    base_url: 'http://100.69.95.109:14000/v1',
    api_key: '',
    api_key_configured: true,
    config_json: { source: 'LocalAI' },
  }

  const request = buildProviderSaveRequest(current, models)
  assert.equal(request.method, 'PATCH')
  assert.equal(request.targetId, 'huihui-27b-q4')
  assert.equal(request.payload.id, 'mbp-m5max-localai')
  assert.equal('api_key' in request.payload, false)
  assert.equal('_savedId' in request.payload, false)

  const testPayload = buildProviderTestPayload(current, models)
  assert.equal(testPayload.id, 'huihui-27b-q4')
  assert.equal('_savedId' in testPayload, false)
})
