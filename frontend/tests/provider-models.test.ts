import { test } from 'node:test'
import assert from 'node:assert/strict'
import {
  buildProviderSaveRequest,
  buildProviderTestPayload,
  normalizeProviderModels,
  providerModelsForSave,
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
