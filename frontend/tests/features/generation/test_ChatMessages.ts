import assert from 'node:assert/strict'
import { test } from 'node:test'
import { load } from '../../support/view.ts'

test('test_should_pad_seconds_when_duration_crosses_one_minute', async () => {
  const { formatElapsed } = await load('features/generation/ChatMessages.tsx')
  assert.equal(formatElapsed(59999), '59秒')
  assert.equal(formatElapsed(62999), '1分 02秒')
})
