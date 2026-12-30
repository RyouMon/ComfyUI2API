import assert from 'node:assert/strict'
import { test } from 'node:test'
import { chatRequest } from '../../src/lib/chat-remote.ts'

test('test_should_preserve_raw_snapshot_when_server_returns_json', async (t) => {
  const text = '{ "version": 2 }'
  const request = t.mock.method(globalThis, 'fetch', async () => new Response(text))
  assert.deepEqual(await chatRequest('/admin/chat'), { text, payload: { version: 2 } })
  assert.equal(request.mock.calls[0].arguments[1].credentials, 'same-origin')
})
