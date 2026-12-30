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
