import assert from 'node:assert/strict'
import { test } from 'node:test'
import { api } from '../../src/lib/api.ts'

test('test_should_show_validation_details_when_api_rejects_request', async (t) => {
  t.mock.method(globalThis, 'fetch', async () =>
    Response.json({ detail: [{ msg: 'invalid name' }, { msg: 'missing id' }] }, { status: 422 }),
  )
  await assert.rejects(api('/admin/models'), /invalid name；missing id/)
})
