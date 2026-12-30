import assert from 'node:assert/strict'
import { test } from 'node:test'
import { isAlreadyUpscaled } from '../../../src/features/logs/records.ts'

test('test_should_prevent_duplicate_upscale_when_inferred_from_output', () => {
  assert.equal(isAlreadyUpscaled({ final_fields: { resolution: '2k' } }), true)
  assert.equal(isAlreadyUpscaled({ input: { metadata: { action: 'upscale_2k' } } }), true)
  assert.equal(isAlreadyUpscaled({ final_fields: { resolution: '720P' } }), false)
})
