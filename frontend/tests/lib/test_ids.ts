import assert from 'node:assert/strict'
import { test } from 'node:test'
import { stub } from '../support/view.ts'
import { createId } from '../../src/lib/ids.ts'

test('test_should_use_random_bytes_when_uuid_api_is_unavailable', (t) => {
  stub(t, 'crypto', { getRandomValues: (bytes: Uint8Array) => bytes.fill(0) })
  assert.equal(createId(), '00000000-0000-4000-8000-000000000000')
})
