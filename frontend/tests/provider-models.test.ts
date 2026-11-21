import { test } from 'node:test'
import assert from 'node:assert/strict'
import { normalizeProviderModels, providerModelsForSave } from '../src/lib/provider-models.ts'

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
